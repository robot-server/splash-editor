"""설계 파일을 읽어 모양을 검사하고, 사람 수마다 라운드의 대진을 정한다. 놀이 규칙은 여기 있고 내용은 모두 설계에서 온다."""
import json
import math
import os
import re

HERE = os.path.dirname(os.path.realpath(__file__))
SIZES = (64, 96, 128, 192, 256)
TILESETS = {"badlands": 0, "space": 1, "installation": 2, "ashworld": 3, "jungle": 4, "desert": 5, "ice": 6, "twilight": 7}
MOST = 90                                # 한 판에 나오는 적의 한계
BLOCK = 3                                # 컨트롤 세 판, 디펜스 세 판을 번갈아 한다
KINDS = ("field", "hold")
SHAPES = ("oval", "round", "octagon", "leaf", "hourglass", "box")
FULL = 95                                # 체력이 이 비율을 넘으면 온전한 것으로 친다

with open(os.path.join(HERE, "data", "units.json"), encoding="utf-8") as f:
    FACTS = json.load(f)
FIGHTERS, REFUSED = FACTS["fighters"], FACTS["refused"]

# 글 칸: (언제 나오나, 꼭 있어야 하는 자리표시, 최대 길이)
TEXTS = {
    "title": ("방 목록의 맵 이름", (), 40), "description": ("방 목록의 설명. 어떤 놀이인지 짧게", (), 200),
    "objectives": ("임무 목표. 게임 중 다시 본다", (), 300), "start": ("시작하자마자", (), 300),
    "round": ("라운드가 시작될 때", ("{n}", "{kind}", "{mine}", "{foes}", "{tip}"), 160), "final": ("마지막 라운드가 시작될 때", ("{mine}", "{foes}", "{tip}"), 200),
    "clear": ("라운드를 깼을 때", (), 80), "line": ("라인 밖으로 나가 유닛을 잃었을 때", (), 80),
    "victory": ("모두 깼을 때", (), 120), "defeat": ("모두 죽었을 때", (), 120), "timeout": ("시간이 다 됐을 때", (), 120),
    "kills": ("킬 순위판의 제목", (), 20), "control": ("{kind} 에 들어가는 컨트롤 판의 이름", (), 12), "defense": ("{kind} 에 들어가는 디펜스 판의 이름", (), 12)}

STEPS = """설계가 필요합니다. 이 레시피에는 정해진 맵이 없습니다.
NOTES.md 의 '새 맵을 설계하는 순서' 대로 JSON 파일 하나를 새로 쓰세요.
  1. 컨셉 한 문장과 고민 두세 가지          concept, worries
  2. 사람 수와 적어도 나눠 줄 몫            people, least
  3. 맵 크기, 타일셋, 두 판의 구도와 지형   map, field, hold
  4. 라운드 12~39개와 마지막 라운드         rounds, final
  5. 유닛 능력치와 업, 시계                 units, faster, clock
  6. 글                                     text
그다음: python3 recipe.py --design 설계.json --tune 맞춘설계.json   (적의 수를 사람 수마다 맞춘다)
        python3 recipe.py --design 맞춘설계.json out.scx"""


class Refused(ValueError):
    """설계가 최소 품질에 못 미친다. 까닭을 한꺼번에 담는다."""

    def __init__(self, reasons):
        self.reasons = [reasons] if isinstance(reasons, str) else list(dict.fromkeys(reasons))
        super().__init__(f"고칠 것 {len(self.reasons)}가지\n" + "\n".join("  - " + r for r in self.reasons))


def plain(text):
    return re.sub(r"[\x01-\x1f]", "", re.sub(r"\\x[0-9A-Fa-f]{2}", "", text))


def read(path):
    def once(pairs):
        names = [k for k, _v in pairs]
        twice = [k for k in names if names.count(k) > 1]
        if twice:
            raise Refused(f"{os.path.basename(path)}: 같은 이름을 두 번 적었습니다: {', '.join(dict.fromkeys(twice))}")
        return dict(pairs)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=once)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise Refused(f"{path} 를 읽지 못했습니다: {e}") from None


def number(v, low, high, whole=True):
    return not isinstance(v, bool) and isinstance(v, int if whole else (int, float)) and low <= v <= high


class Plan:
    def __init__(self, raw, stats):
        self.raw, self.stats = raw, stats
        self.ids = {r["name"]: int(i) for i, r in stats.items() if int(i) < 228}
        self.bad = []
        self.shape()
        if self.bad:
            raise Refused(self.bad)
        self.people, self.least, self.clock, self.text = raw["people"], raw["least"], raw["clock"], raw["text"]
        self.size, self.tileset, self.base = raw["map"]["size"], TILESETS[raw["map"]["tileset"]], raw["map"]["base"]
        self.rounds = [dict(r, kind=KINDS[i // BLOCK % 2]) for i, r in enumerate(raw["rounds"])]
        self.rounds.append(dict(raw["final"], kind=raw["final"]["where"]))
        self.used = list(dict.fromkeys(u for r in self.rounds for group in (*r["mine"], r["foes"]) for u in group))
        self.specs = {u: self.spec(u) for u in self.used}
        self.rules()
        if self.bad:
            raise Refused(self.bad)

    # --- 모양 ---

    def keys(self, where, value, need, may=()):
        if not isinstance(value, dict):
            self.bad.append(f"{where} 은(는) {{ }} 꼴이어야 합니다".replace("은(는)", ":"))
            return False
        self.bad += [f"{where}.{k}: 빠졌습니다" for k in need if k not in value]
        self.bad += [f"{where}.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join([*need, *may])}" for k in value if k not in need and k not in may]
        return all(k in value for k in need)

    def group(self, where, value, side):
        """유닛 이름과 수."""
        if not isinstance(value, dict) or not value:
            self.bad.append(f"{where}: {{\"벌처\": 1}} 처럼 유닛 이름과 수를 적으세요")
            return
        for u, n in value.items():
            if u in REFUSED:
                self.bad.append(f"{where}: {u} 는 쓸 수 없습니다. {REFUSED[u]}")
            elif u not in FIGHTERS:
                self.bad.append(f"{where}: 모르는 유닛입니다: {u}. --list-units 로 이름을 보세요")
            elif not FIGHTERS[u].get(side, True):
                self.bad.append(f"{where}: {u} 는 {'적으로' if side == 'foe' else '우리 유닛으로'} 쓸 수 없습니다")
            if not number(n, 1, 6 if side == "mine" else 90):
                self.bad.append(f"{where}.{u}: 수는 1~{6 if side == 'mine' else 90} 의 정수여야 합니다")

    def shape(self):
        raw, bad = self.raw, self.bad
        if not self.keys("설계", raw, ("concept", "worries", "people", "least", "map", "field", "hold", "clock", "rounds", "final", "text"), ("units", "faster")):
            return
        if not isinstance(raw["concept"], str) or len(raw["concept"]) < 10:
            bad.append("concept: 어떤 맵인지 한 문장으로 적으세요")
        if not isinstance(raw["worries"], list) or not 2 <= len(raw["worries"]) <= 4 or not all(isinstance(w, str) and w for w in raw["worries"]):
            bad.append("worries: 플레이어가 계속 할 고민을 두세 가지 적으세요")
        if not number(raw["people"], 1, 6):
            bad.append("people: 1~6 의 정수여야 합니다")
            return
        if not number(raw["least"], 1, 3):
            bad.append("least: 1~3 의 정수여야 합니다. 사람이 적어도 이만큼의 몫은 나눠 받습니다")
        if self.keys("map", raw["map"], ("size", "tileset", "base"), ("seed", "dress")):
            m = raw["map"]
            if not (isinstance(m["size"], list) and len(m["size"]) == 2 and all(v in SIZES for v in m["size"])):
                bad.append(f"map.size: [너비, 높이] 를 {SIZES} 에서 고르세요")
                return
            if m["tileset"] not in TILESETS:
                bad.append(f"map.tileset: {', '.join(TILESETS)} 가운데 하나여야 합니다")
        else:
            return
        self.place("field", raw["field"], ())
        self.place("hold", raw["hold"], ("wall", "gaps"))
        c = raw["clock"]
        if self.keys("clock", c, ("first", "gap", "ready", "limit")):
            for k, (low, high) in {"first": (10, 60), "gap": (3, 20), "ready": (0, 15), "limit": (90, 400)}.items():
                if not number(c[k], low, high):
                    bad.append(f"clock.{k}: {low}~{high} 의 정수여야 합니다(화면 시계의 숫자)")
        rows = raw["rounds"]
        if not isinstance(rows, list) or not 12 <= len(rows) <= 39 or len(rows) % BLOCK:
            bad.append(f"rounds: 12~39개이고 {BLOCK}의 배수여야 합니다. 앞에서부터 {BLOCK}판씩 컨트롤과 디펜스를 번갈아 합니다")
            return
        for name, r in [(f"rounds {i}번째", r) for i, r in enumerate(rows, 1)] + [("final", raw["final"])]:
            need = ("mine", "foes", "tip") + (("where",) if name == "final" else ())
            if not self.keys(name, r, need, ("share", "limit")):
                continue
            if name == "final" and r["where"] not in KINDS:
                bad.append("final.where: field(컨트롤 자리) 나 hold(디펜스 자리) 를 적으세요")
            if not isinstance(r["mine"], list) or not 1 <= len(r["mine"]) <= 6:
                bad.append(f"{name}.mine: 한 사람 몫을 [{{\"벌처\": 1}}] 처럼 적으세요. 여럿이면 사람 차례대로 돌아가며 받습니다")
                continue
            for k, kit in enumerate(r["mine"], 1):
                self.group(f"{name}.mine[{k}]", kit, "mine")
            self.group(f"{name}.foes", r["foes"], "foe")
            if not isinstance(r["tip"], str) or not 4 <= len(plain(r["tip"])) <= 60:
                bad.append(f"{name}.tip: 이번 판을 어떻게 하는지 4~60자로 적으세요")
            if "limit" in r and not number(r["limit"], 60, 600):
                bad.append(f"{name}.limit: 60~600 의 정수여야 합니다")
            s = r.get("share")
            if s is not None and not (isinstance(s, list) and len(s) == raw["people"] and all(number(v, .01, 6, False) for v in s)):
                bad.append(f"{name}.share: 1명일 때부터 {raw['people']}명일 때까지 적의 배수 {raw['people']}개를 0.01~6 으로 적으세요. --tune 이 적어 줍니다")
        self.numbers()
        self.words()

    def place(self, name, p, more):
        """구역 하나: 네모, 모양, 바닥, 양쪽 자리."""
        if not self.keys(name, p, ("box", "shape", "floor", "mine", "foe", *more), ("patch", "inner", "seed")):
            return
        w, h = self.raw["map"]["size"]
        b = p["box"]
        if not (isinstance(b, list) and len(b) == 4 and all(number(v, 0, 256) for v in b) and b[0] < b[2] and b[1] < b[3]):
            self.bad.append(f"{name}.box: [왼쪽, 위, 오른쪽, 아래] 타일이어야 합니다")
            return
        if b[0] < 6 or b[1] < 6 or b[2] > w - 6 or b[3] > h - 6:
            self.bad.append(f"{name}.box: 맵 끝에서 6타일 넘게 띄우세요. 둘레에 라인이 들어갑니다")
        if not 24 <= b[2] - b[0] <= 80 or not 16 <= b[3] - b[1] <= 80:
            if not (24 <= b[3] - b[1] <= 80 and 16 <= b[2] - b[0] <= 80):
                self.bad.append(f"{name}.box: 긴 쪽 24~80, 짧은 쪽 16~80 타일이어야 합니다")
        if p["shape"] not in SHAPES:
            self.bad.append(f"{name}.shape: {', '.join(SHAPES)} 가운데 하나여야 합니다")
        dot = lambda q: isinstance(q, list) and len(q) == 2 and all(number(v, 0, 256, False) for v in q)
        for k in ("mine", "foe"):
            if not dot(p[k]) or not (b[0] + 3 <= p[k][0] <= b[2] - 3 and b[1] + 3 <= p[k][1] <= b[3] - 3):
                self.bad.append(f"{name}.{k}: box 안쪽으로 3타일 넘게 들어온 [x, y] 여야 합니다")
                return
        if math.dist(p["mine"], p["foe"]) < 16:
            self.bad.append(f"{name}: mine 과 foe 가 {math.dist(p['mine'], p['foe']):.0f}타일밖에 안 떨어졌습니다. 16타일 넘게 띄우세요. 나오자마자 붙습니다")
        if "wall" in p:
            wall = p["wall"]
            if self.keys(f"{name}.wall", wall, ("line", "width")):
                if not isinstance(wall["line"], list) or len(wall["line"]) < 2 or not all(map(dot, wall["line"])):
                    self.bad.append(f"{name}.wall.line: 벽이 지나는 점을 둘 이상 적으세요")
                if not number(wall["width"], 4, 14, False):
                    self.bad.append(f"{name}.wall.width: 4~14 타일이어야 합니다")
            gaps = p.get("gaps")
            if not isinstance(gaps, list) or not 1 <= len(gaps) <= 3 or not all(
                    isinstance(g, dict) and set(g) == {"at", "width"} and dot(g["at"]) and number(g["width"], 7, 20, False) for g in gaps):
                self.bad.append(f"{name}.gaps: 길목 1~3개를 {{\"at\": [x, y], \"width\": 7~20}} 로 적으세요")

    def numbers(self):
        """units 와 faster."""
        for u, row in self.raw.get("units", {}).items():
            if u not in FIGHTERS:
                self.bad.append(f"units.{u}: 모르는 유닛입니다")
                continue
            if self.keys(f"units.{u}", row, (), ("name", "hp", "shields", "armor", "damage", "air_damage", "dig_damage")):
                for k, v in row.items():
                    if k == "name":
                        if not isinstance(v, str) or not 1 <= len(v) <= 14:
                            self.bad.append(f"units.{u}.name: 1~14자로 적으세요")
                    elif not number(v, {"hp": 1, "damage": 1, "dig_damage": 1, "air_damage": 1}.get(k, 0), 255 if k == "armor" else 9999):
                        self.bad.append(f"units.{u}.{k}: 값이 폭을 벗어났습니다")
        for u in self.raw.get("faster", []):
            if u not in FIGHTERS or not FIGHTERS[u].get("up"):
                self.bad.append(f"faster: {u} 에게는 켤 업그레이드가 없습니다. 켤 수 있는 것: {', '.join(k for k, v in FIGHTERS.items() if v.get('up'))}")

    def words(self):
        t = self.raw["text"]
        if not self.keys("text", t, (*TEXTS, "briefing", "forces")):
            return
        for k, (_when, marks, most) in TEXTS.items():
            if not isinstance(t[k], str) or not plain(t[k]).strip():
                self.bad.append(f"text.{k}: 비어 있습니다")
                continue
            self.bad += [f"text.{k}: {m} 가 들어가야 합니다" for m in marks if m not in t[k]]
            if len(plain(t[k])) > most:
                self.bad.append(f"text.{k}: {len(plain(t[k]))}자입니다. {most}자까지입니다")
        if not all(c in str(t["objectives"]) for c in ("\\x07", "\\x06")):
            self.bad.append("text.objectives: 이기는 조건에 \\x07(초록), 지는 조건에 \\x06(빨강)을 넣고 뒤에서 \\x02 로 돌아오세요")
        if not isinstance(t["briefing"], list) or not 2 <= len(t["briefing"]) <= 8:
            self.bad.append("text.briefing: 두세 줄로 나눠 2~8개 적으세요")
        if not isinstance(t["forces"], list) or len(t["forces"]) != 3:
            self.bad.append("text.forces: 세력 이름 셋(사람, 진행, 적)을 적으세요")
        every = [v for v in t.values() if isinstance(v, str)] + [x for v in t.values() if isinstance(v, list) for x in v] + [
            r.get("tip", "") for r in [*self.raw["rounds"], self.raw["final"]] if isinstance(r, dict)]
        for s in every:
            if '"' in str(s) or "\n" in str(s):
                self.bad.append(f"글에 큰따옴표나 줄바꿈 글자를 쓸 수 없습니다(줄바꿈은 \\\\r\\\\n): {str(s)[:30]}")
            if re.search(r"[을를이가은는]\([을를이가은는]\)", str(s)):
                self.bad.append(f"을(를), 이(가) 를 화면에 내지 않습니다: {plain(str(s))[:30]}")

    # --- 능력치 ---

    def body(self, unit):
        """무기가 달린 항목. 골리앗과 탱크는 포탑에 있다."""
        row = self.stats[str(self.ids[unit])]
        sub = self.stats.get(str(row["subunit1"]))
        armed = row["ground_weapon"] != 130 or row["air_weapon"] != 130
        return row if armed or not sub else sub

    def spec(self, label, dug=False):
        fact, mine = FIGHTERS[label], self.raw.get("units", {}).get(label, {})
        unit = fact["dig"] if dug else fact["unit"]
        row, gun = self.stats[str(self.ids[unit])], self.body(fact.get("gun", unit))
        up = label in self.raw.get("faster", [])
        from fight import FACTOR
        out = {"label": label, "unit": unit, "hp": mine.get("hp", row["hp"]), "shields": mine.get("shields", row["shields"]),
               "armor": mine.get("armor", row["armor"]), "size": row["size"], "body": fact["body"], "fly": row["flyer"], "organic": row["organic"],
               "speed": fact.get("fast", fact["speed"]) if up else fact["speed"], "splash": fact.get("splash"), "once": fact.get("once", False),
               "heals": label == "메딕", "storms": label == "하이 템플러", "stims": 0 in fact.get("tech", ()), "dig": None}
        for kind in ("ground", "air"):
            if gun[f"{kind}_weapon"] >= 130 or not gun[f"{kind}_damage"]:
                out[kind] = None
                continue
            key = "dig_damage" if dug and label == "탱크" else "damage" if kind == "ground" or gun["ground_weapon"] == gun["air_weapon"] else "air_damage"
            hits = 2 if unit in ("Terran Firebat", "Gui Montag (Firebat)") else max(1, gun[f"{kind}_hits"])    # 파이어뱃은 두 번 맞는 값이 알려진 피해(16)다
            cool = fact.get("cooldown") or (fact.get("air_cooldown") if kind == "air" else None) or gun["ground_cooldown"] or 30
            reach = fact.get("range") or gun[f"{kind}_range"]
            reach += (fact.get("reach", 0) if up else 0) + (fact.get("air_reach", 0) if up and kind == "air" else 0)
            out[kind] = (mine.get(key, gun[f"{kind}_damage"]), hits, FACTOR[gun[f"{kind}_dmg_type"]], cool, reach)
        if fact.get("dig") and not dug:
            out["dig"] = self.spec(label, True)
            if label == "러커":
                out["ground"] = None                        # 땅에 들어가야 쏜다
        return out

    def guns(self, label):
        """무기 번호 → 설계가 정한 피해(안 정했으면 None)."""
        fact, mine, out = FIGHTERS[label], self.raw.get("units", {}).get(label, {}), {}
        for unit in dict.fromkeys([fact.get("gun", fact["unit"]), fact.get("dig", fact["unit"])]):
            gun = self.body(unit)
            for kind in ("ground", "air"):
                n = gun[f"{kind}_weapon"]
                if n < 130:
                    siege = unit == fact.get("dig") and label == "탱크"
                    key = "dig_damage" if siege else "damage" if kind == "ground" or gun["ground_weapon"] == gun["air_weapon"] else "air_damage"
                    out.setdefault(n, mine.get(key))
        return out

    def name(self, label):
        return self.raw.get("units", {}).get(label, {}).get("name", label)

    # --- 대진 ---

    def kits(self, r, heads):
        """[(들어온 차례 0부터, 몫)]. 사람이 least 보다 적으면 남는 몫을 차례대로 더 받는다."""
        return [(i % heads, r["mine"][i % len(r["mine"])]) for i in range(max(heads, self.least))]

    def crowd(self, r, heads, share=None):
        """그 인원일 때 나오는 적 [(유닛, 수, 체력 %)]. 나누어떨어지지 않는 몫은 체력으로 맞춘다. 마지막 판의 보스는 적은 수보다 늘지 않는다."""
        if share is None:
            share = r["share"][heads - 1] if "share" in r else heads / self.people
        out = []
        for u, n in r["foes"].items():
            want = n * share
            count = max(1, math.ceil(want - .25))
            if "where" in r:
                count = min(count, n)
            hp = max(10, min(100, round(want / count * 20) * 5))
            out.append((u, count, 100 if hp >= FULL else hp))
        return out

    def limit(self, r):
        return r.get("limit", self.clock["limit"])

    def ours(self, r, heads):
        total = {}
        for _who, kit in self.kits(r, heads):
            for u, n in kit.items():
                total[u] = total.get(u, 0) + n
        return total

    def line(self, i, heads):
        """라운드 안내 글."""
        r, t = self.rounds[i], self.text
        mine = ", ".join(f"{self.name(u)} {n}" for u, n in self.ours(r, heads).items())
        foes = ", ".join(f"{self.name(u)} {n}" + (f"(체력 {hp}%)" if hp < 100 else "") for u, n, hp in self.crowd(r, heads))
        form = t["final"] if i == len(self.rounds) - 1 else t["round"]
        for k, v in {"n": i + 1, "kind": t["control"] if r["kind"] == "field" else t["defense"], "mine": mine, "foes": foes, "tip": r["tip"]}.items():
            form = form.replace("{" + k + "}", str(v))
        return form

    # --- 이 놀이가 되는 조건 ---

    def rules(self):
        bad, last = self.bad, len(self.rounds) - 1
        label = lambda i: "final" if i == last else f"rounds {i + 1}번째"
        sign = {}
        air = teams = few = many = 0
        for i, r in enumerate(self.rounds):
            foes = [self.specs[u] for u in r["foes"]]
            for k, kit in enumerate(r["mine"], 1):
                if sum(kit.values()) > 6:
                    bad.append(f"{label(i)}.mine[{k}]: 한 사람이 {sum(kit.values())}기를 맡습니다. 6기까지입니다. 적게 받아 컨트롤하는 맵입니다")
            solo = [self.specs[u] for _who, kit in self.kits(r, 1) for u in kit]
            can = lambda a, b: (a["dig"] or a)["air" if b["fly"] else "ground"] or a["air" if b["fly"] else "ground"] or a["storms"]
            for f in foes:
                if not any(can(m, f) for m in solo):
                    bad.append(f"{label(i)}: 혼자 할 때 받는 유닛({', '.join(s['label'] for s in solo)})은 적({f['label']})을 못 때립니다. 때릴 수 있는 몫을 앞에 적으세요")
            every = [self.specs[u] for kit in r["mine"] for u in kit]
            if not any(can(f, m) for f in foes for m in every):
                bad.append(f"{label(i)}.foes: 적({', '.join(f['label'] for f in foes)})이 우리 유닛을 하나도 못 때립니다. 질 수가 없습니다")
            key = (frozenset(u for kit in r["mine"] for u in kit), frozenset(r["foes"]))
            if key in sign:
                bad.append(f"{label(i)}: {label(sign[key])} 과 같은 대진입니다. 다른 유닛을 섞으세요")
            sign.setdefault(key, i)
            if i and key[0] == frozenset(u for kit in self.rounds[i - 1]["mine"] for u in kit):
                bad.append(f"{label(i)}.mine: 바로 앞 판과 같은 유닛입니다. 판마다 다른 유닛을 줘야 합니다")
            total = sum(n for _u, n, _hp in self.crowd(r, self.people))
            air += any(s["fly"] for s in every + foes)
            teams += len(r["mine"]) > 1
            few += total <= self.people
            many += total >= 3 * self.people
            if total > MOST:
                bad.append(f"{label(i)}.foes: 모두 {total}마리입니다. {MOST}마리까지입니다")
        mine = {u for r in self.rounds for kit in r["mine"] for u in kit}
        foes = {u for r in self.rounds for u in r["foes"]}
        for ok, text in ((len(mine) >= 8, f"rounds: 우리 유닛이 {len(mine)}가지뿐입니다. 8가지 넘게 섞으세요"),
                         (len(foes) >= 7, f"rounds: 적이 {len(foes)}가지뿐입니다. 7가지 넘게 섞으세요"),
                         (air >= 2, f"rounds: 하늘 유닛이 나오는 판이 {air}개입니다. 둘 넘게 넣으세요"),
                         (teams >= 1, "rounds: 사람마다 다른 유닛을 받는 판이 없습니다. mine 에 몫을 둘 이상 적은 판을 하나 넘게 넣으세요"),
                         (few >= 2, f"rounds: 센 적 몇 기와 싸우는 판이 {few}개입니다. 적의 수가 사람 수보다 많지 않은 판을 둘 넘게 넣으세요"),
                         (many >= 3, f"rounds: 떼와 싸우는 판이 {many}개입니다. 적이 사람의 세 배가 넘는 판을 셋 넘게 넣으세요"),
                         (sum(n for _u, n, _hp in self.crowd(self.rounds[-1], self.people)) <= max(3, self.people), "final.foes: 마지막은 보스 몇 기와 싸웁니다. 사람 수보다 많으면 안 됩니다")):
            if not ok:
                bad.append(text)
        for u in [*self.raw.get("units", {}), *self.raw.get("faster", [])]:
            if u not in self.used:
                bad.append(f"units/faster 의 {u}: 라운드에 안 나오는 유닛입니다. 지우세요")
        owner = {}
        for u in self.used:                                 # 능력치와 피해는 맵에 하나씩뿐이다
            for gun, damage in self.guns(u).items():
                if gun in owner and owner[gun][1] != damage:
                    bad.append(f"units: {u} 와 {owner[gun][0]} 는 같은 무기를 씁니다. 피해를 똑같이 적으세요")
                owner.setdefault(gun, (u, damage))
        names = [self.name(u) for u in self.used]
        bad += [f"units: {n} 라는 이름이 둘입니다" for n in dict.fromkeys(names) if names.count(n) > 1]


def similar(plan, other):
    """다른 설계와 겹치는 정도: (같은 대진의 비율, 똑같은 글)."""
    pairs = lambda raw: {(frozenset(u for kit in r["mine"] for u in kit), frozenset(r["foes"])) for r in [*raw["rounds"], raw["final"]]}
    words = lambda raw: {plain(s).strip() for v in raw["text"].values() for s in (v if isinstance(v, list) else [v]) if len(plain(s)) > 14} | {
        plain(r["tip"]) for r in [*raw["rounds"], raw["final"]]}
    a, b = pairs(plan.raw), pairs(other)
    return len(a & b) / len(a), sorted(words(plan.raw) & words(other))
