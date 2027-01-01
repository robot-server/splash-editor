"""설계 파일을 읽어 모양을 검사하고, 판마다 누가 무엇을 받고 무엇이 어디서 언제 나오는지 정한다. 내용은 모두 설계에서 온다.

못 노는 설계는 Refused 로 멈추고, 취향이거나 안 적어서 들어간 값은 notes 에 모아 알려 주기만 한다.
"""
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
SIZES = (64, 96, 128, 192, 256)
TILESETS = {"badlands": 0, "space": 1, "installation": 2, "ashworld": 3, "jungle": 4, "desert": 5, "ice": 6, "twilight": 7}
MOST, MINES = 140, 300                    # 한 판에 나오는 적의 한계. 넘으면 유닛 수 한도와 자리 부족에 걸린다. 마인은 촘촘히 깔려서 더 된다
CLOCK = {"first": 20, "gap": 0, "ready": 0}       # 배운 맵: 13초쯤 뒤에 시작하고, 깨는 순간 다음 판이 시작되며 우리와 적이 함께 나온다
SHAPES = ("oval", "round", "octagon", "leaf", "hourglass", "box")
HOW = ("push", "roam", "stay")
WAYS = ("left", "right", "up_left", "up_right")
KINDS = ("kill", "survive", "target")
FULL = 95                                # 체력이 이 비율을 넘으면 온전한 것으로 친다
WIN = {"아주 쉬움": (.85, 1), "쉬움": (.6, .95), "보통": (.35, .8), "어려움": (.12, .45), "아주 어려움": (.03, .2), "극악": (0, .06)}
HARD = {"쉬움": .15, "보통": 0., "고비": -.15}     # 그 판이 끝났을 때 남길 우리 체력을 얼마나 더하고 뺄지
BEND = {"people": "자리를 남기는 것", "amove": "어택땅만 해도 깨지는 것", "similar": "예시나 앞서 만든 맵과 닮은 것"}

with open(os.path.join(HERE, "data", "units.json"), encoding="utf-8") as f:
    FACTS = json.load(f)
FIGHTERS, NAMES, LIKE, TECHS = FACTS["fighters"], FACTS["names"], FACTS["like"], FACTS["techs"]
KNOWN = {f["unit"]: label for label, f in FIGHTERS.items()}
# 저장한 트리거를 다시 읽으면 다르게 적혀 나오는 이름 → 능력치 표의 이름
SPELLED = {"Edmund Duke (Siege Tank)": "Edmund Duke (Tank Mode)", "Dark Templar (Hero)": "Protoss Dark Templar (Hero)", "Rhynadon (Badlands)": "Rhynadon (Badlands Critter)",
           "Bengalaas (Jungle)": "Bengalaas (Jungle Critter)", "Scantid (Desert)": "Scantid (Desert Critter)", "Kakaru (Twilight)": "Kakaru (Twilight Critter)",
           "Ragnasaur (Ash World)": "Ragnasaur (Ashworld Critter)", "Ursadon (Ice World)": "Ursadon (Ice World Critter)"}
# 본디 유닛에서 물려받는 것. 능력치와 속도는 그 유닛의 것을 쓴다
KIN = ("tech", "splash", "gun", "range", "cooldown", "air_cooldown", "hangar", "energy", "storms", "finish", "blind", "hidden", "once")


def describe(label, given=None):
    """유닛 하나의 사실. 표(data/units.json)에 있으면 그것을, 없으면 공용 표(unit_facts.py)에서 읽는다. 못 쓰는 유닛이면 까닭을 ValueError 로 낸다.
    이름은 표의 한글 이름, 게임의 영어 이름, 또는 설계가 units.<이름>.unit 에 영어 이름을 적은 것이면 된다."""
    unit = (given or {}).get("unit")
    if unit is None and label in FIGHTERS:
        return dict(FIGHTERS[label], kind=label)
    unit = unit or NAMES.get(label, label)
    unit = {"Spider Mine": "Vulture Spider Mine", **SPELLED}.get(unit, unit)
    if unit in KNOWN:
        return dict(FIGHTERS[KNOWN[unit]], kind=KNOWN[unit])
    sys.path[:0] = [p for p in [os.path.join(HERE, "..", "..", "scripts")] if p not in sys.path]
    import unit_facts as facts
    if unit not in facts.table():
        raise ValueError(f"모르는 유닛입니다: {label}. --list-units 로 이름을 보거나, units.{label}.unit 에 영어 이름을 적으세요")
    row, stop = facts.table()[unit], facts.limits(unit)
    if stop:
        raise ValueError(f"{label} 는 쓸 수 없습니다. {stop[0]}")
    if facts.building(unit):
        raise ValueError(f"{label} 는 쓸 수 없습니다. 건물은 한자리에 여러 채를 만들 수 없고 지을 수 있는 땅에만 생깁니다. 지킬 건물은 buildings 에 적으세요")
    if not row["staredit_group"] & 8 or facts.pace(unit) is None:
        raise ValueError(f"{label} 는 쓸 수 없습니다. 게임이 싸우는 유닛(Men)으로 세지 않아 판이 안 끝납니다")
    ground, air = facts.gun(unit), facts.gun(unit, "air")
    out = {"unit": unit, "kind": LIKE.get(unit, unit), "speed": facts.pace(unit), "body": round(sum(row["body"]) / 4), "needs": [n for n in facts.needs(unit) if unit not in facts.AMMO and not row["permanent_cloak"]]}
    if unit in facts.FASTER and unit not in facts.BORN_FAST:
        out.update(up=[facts.FASTER[unit]], fast=facts.pace(unit, True))
    if air and air["cooldown"] != (ground or air)["cooldown"]:
        out["air_cooldown"] = air["cooldown"]
    if unit in LIKE:
        out.update({k: v for k, v in FIGHTERS[LIKE[unit]].items() if k in KIN})
    else:
        if (ground or air or {}).get("splash"):
            out["splash"] = "near"
        if row["permanent_cloak"]:
            out["hidden"] = True
        if facts.rough(unit):
            out["blind"] = "both"
    return out

# 글 칸: (언제 나오나, 꼭 있어야 하는 자리표시, 최대 길이). MORE 는 그 장치를 쓸 때만 있으면 된다
TEXTS = {
    "title": ("방 목록의 맵 이름", (), 40), "description": ("방 목록의 설명. 어떤 놀이인지 짧게", (), 200),
    "objectives": ("임무 목표. 게임 중 다시 본다", (), 400), "start": ("시작하자마자", (), 300),
    "round": ("판이 시작될 때", ("{n}", "{mine}", "{foes}", "{tip}"), 200),
    "clear": ("판을 깼을 때", (), 80), "line": ("라인 밖으로 나가 유닛을 잃었을 때", (), 80),
    "victory": ("모두 깼을 때", (), 120), "defeat": ("모두 죽어서 졌을 때", (), 120)}
MORE = {
    "final": ("마지막 판이 시작될 때. 없으면 round 를 쓴다", ("{mine}", "{foes}", "{tip}"), 200), "kills": ("킬 순위판의 제목. 없으면 순위판을 안 띄운다", (), 20),
    "timeout": ("시간이 다 돼서 졌을 때(limit 을 쓰면 꼭)", (), 120),
    "retry": ("목숨을 하나 썼을 때(rules.lives 를 켜면 꼭)", ("{left}",), 120), "lost": ("지킬 건물이 부서져서 졌을 때(guard 를 쓰면 꼭)", (), 120)}
SOUNDS = {"round": "sound\\Misc\\TRescue.wav", "clear": "sound\\Misc\\PRescue.wav"}

STEPS = """설계가 필요합니다. 이 레시피에는 정해진 맵이 없습니다.
NOTES.md 의 '새 맵을 설계하는 순서' 대로 JSON 파일 하나를 새로 쓰세요.
  1. 컨셉 한 문장과 고민 두세 가지               concept, worries
  2. 몇 명이 하고 얼마나 어려운가                people, goal
  3. 맵 크기, 타일셋, 땅을 까는 법, 싸울 자리들  map, places
  4. 지면 어떻게 되나, 무엇을 켜나               rules, clock
  5. 판마다 자리, 우리 유닛, 적 떼, 목표         rounds
  6. 유닛 능력치와 지킬 건물                     units, faster, buildings
  7. 글과 소리                                   text, sounds
"""


def ease(heads, people):
    """사람 수에 따라 나오는 적의 비율. 여럿이면 화력이 모여서 사람 수보다 조금 더 가파르게 는다. --tune 은 재서 판마다 따로 적는다."""
    return (heads / people) ** 1.15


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


def groups(foes, gates, people):
    """설계의 foes 를 떼의 목록으로 편다: [{"units", "from", "after", "hp"}]. 한 줄로 적으면 한 떼다."""
    rows = foes if isinstance(foes, list) else [{"units": foes}]
    out = []
    for g in rows:
        hp = g.get("hp", {})
        units = {u: n[:people] if isinstance(n, list) else n for u, n in g["units"].items()}      # 자리가 줄면 목록의 뒤쪽은 안 쓴다
        out.append({"units": units, "from": g.get("from") or list(gates), "after": g.get("after", 0),
                    "hp": hp if isinstance(hp, dict) else dict.fromkeys(g["units"], hp)})
    return out


class Facts(dict):
    """이름 → 유닛의 사실. 처음 부를 때 찾는다."""

    def __init__(self, raw):
        self.units = raw.get("units", {})

    def __missing__(self, label):
        self[label] = describe(label, self.units.get(label))
        return self[label]


class Plan:
    def __init__(self, raw, stats):
        self.raw, self.stats = raw, stats
        self.ids = {r["name"]: int(i) for i, r in stats.items() if int(i) < 228} | {"Vulture Spider Mine": 13}      # 트리거가 부르는 이름
        self.bad, self.notes = [], []
        self.shape()
        if self.bad:
            raise Refused(self.bad)
        self.guarded = bool(raw.get("buildings"))           # 지킬 건물의 주인(P7)이 꼭 있어야 하는 맵
        self.people, self.clock, self.text = raw.get("people", seats(raw)), {**CLOCK, **raw.get("clock", {})}, raw["text"]
        self.crews = sorted({1, (self.people + 1) // 2, self.people})      # 난이도를 맞출 인원: 혼자, 절반, 가득
        win = raw["goal"]["win"]
        self.win = WIN[win] if isinstance(win, str) else tuple(win)
        rules = raw.get("rules", {})
        self.facts = Facts(raw)
        self.lives, self.retry = rules.get("lives", 0), rules.get("fail", "retry") == "retry"
        self.scale = rules.get("scale", True)
        self.sight, self.tech, self.prize = rules.get("sight", "arena"), [t for t in TECHS if t not in rules.get("shut", [])], rules.get("prize", {})
        self.size, self.tileset, self.base = raw["map"]["size"], TILESETS[raw["map"]["tileset"]], raw["map"]["base"]
        self.places = {n: dict(p, foe=p["foe"] if isinstance(p["foe"], dict) else {"foe": p["foe"]}, draw=p.get("draw", raw["map"]["draw"])) for n, p in raw["places"].items()}
        self.rounds = []
        for r in raw["rounds"]:
            p, goal = self.places[r["where"]], r.get("goal", {"kind": "kill"})
            self.rounds.append(dict(r, waves=groups(r["foes"], p["foe"], self.people), goal=goal, how=r.get("how", "stay" if {self.facts[u]["kind"] for u in units_of(r["foes"])} == {"마인"} else "push")))
        self.used = list(dict.fromkeys([u for r in self.rounds for group in (*r["mine"], *(g["units"] for g in r["waves"])) for u in group] + list(self.prize)))
        self.specs = {u: self.spec(u) for u in self.used}
        self.rules()
        if self.bad:
            raise Refused(self.bad)

    # --- 모양 ---

    def keys(self, where, value, need, may=()):
        if not isinstance(value, dict):
            self.bad.append(f"{where}: {{ }} 꼴이어야 합니다")
            return False
        self.bad += [f"{where}.{k}: 빠졌습니다" for k in need if k not in value]
        self.bad += [f"{where}.{k}: 모르는 칸입니다. 쓸 수 있는 칸: {', '.join([*need, *may])}" for k in value if k not in need and k not in may]
        return all(k in value for k in need)

    def group(self, where, value, side):
        """유닛 이름과 수. 적의 수는 가득 찼을 때의 수 하나나, 1명일 때부터 가득 찼을 때까지의 목록이다."""
        people = self.raw.get("people", seats(self.raw))
        if not isinstance(value, dict) or not value:
            self.bad.append(f"{where}: {{\"벌처\": 1}} 처럼 유닛 이름과 수를 적으세요")
            return
        for u, n in value.items():
            kind = None
            try:
                kind = self.describe(u)["kind"]
            except ValueError as e:
                self.bad.append(f"{where}: {e}")
            most = 12 if side == "mine" else MINES if kind == "마인" else MOST
            if side == "foe" and isinstance(n, list):
                if len(n) < people or not all(number(v, 0, most) for v in n) or n != sorted(n) or not n[-1]:
                    self.bad.append(f"{where}.{u}: 1명일 때부터 {people}명일 때까지 적의 수 {people}개를 줄지 않게 적으세요(0~{most})")
            elif not number(n, 1, most):
                self.bad.append(f"{where}.{u}: 수는 1~{most} 의 정수여야 합니다")

    def describe(self, u):
        given = self.raw.get("units", {}) if isinstance(self.raw.get("units", {}), dict) else {}
        return describe(u, given.get(u) if isinstance(given.get(u), dict) else None)

    def range(self, where, value, low, high):
        if not number(value, low, high):
            self.bad.append(f"{where}: {low}~{high} 의 정수여야 합니다")

    def shape(self):
        raw, bad = self.raw, self.bad
        if not self.keys("설계", raw, ("concept", "worries", "goal", "map", "places", "rounds", "text"),
                         ("people", "clock", "rules", "units", "faster", "buildings", "sounds", "bend")):
            return
        if not isinstance(raw["concept"], str) or len(raw["concept"]) < 10:
            bad.append("concept: 어떤 맵인지 한 문장으로 적으세요")
        if not isinstance(raw["worries"], list) or not 1 <= len(raw["worries"]) <= 5 or not all(isinstance(w, str) and w for w in raw["worries"]):
            bad.append("worries: 플레이어가 계속 할 고민을 두세 가지 적으세요")
        most = seats(raw)
        if not number(raw.get("people", most), 1, most):
            bad.append(f"people: 1~{most} 의 정수여야 합니다. " + ("지킬 건물(buildings)의 주인이 한 자리를 씁니다" if most == 6 else "적이 한 자리를 씁니다"))
            return
        if raw.get("people", most) < most and "people" not in raw.get("bend", {}):
            bad.append(f"people: {most}명까지 되는데 {raw['people']}명으로 줄였습니다. 지우면 {most}명이 됩니다. 사용자가 바랐거나 컨셉에 꼭 필요하면 bend.people 에 까닭을 적으세요")
        if self.keys("goal", raw["goal"], ("win",), ("minutes",)):
            g = raw["goal"]
            pair = lambda v, high: isinstance(v, list) and len(v) == 2 and all(number(x, 0, high, False) for x in v) and v[0] < v[1]
            if not (isinstance(g["win"], str) and g["win"] in WIN) and not pair(g["win"], 1):
                bad.append(f"goal.win: {', '.join(WIN)} 가운데 하나거나 [0.2, 0.5] 처럼 끝까지 깰 확률의 폭이어야 합니다")
            if "minutes" in g and not pair(g["minutes"], 180):
                bad.append("goal.minutes: [짧게, 길게] 를 분으로 적으세요")
        if not self.keys("map", raw["map"], ("size", "tileset", "base", "draw"), ("seed", "dress")):
            return
        m = raw["map"]
        if not (isinstance(m["size"], list) and len(m["size"]) == 2 and all(v in SIZES for v in m["size"])):
            bad.append(f"map.size: [너비, 높이] 를 {SIZES} 에서 고르세요")
            return
        if m["tileset"] not in TILESETS:
            bad.append(f"map.tileset: {', '.join(TILESETS)} 가운데 하나여야 합니다")
        if m["draw"] not in ("isom", "rect"):
            bad.append("map.draw: isom(지형 붓. 비스듬한 절벽과 물가) 이나 rect(타일을 네모로. 곧은 벽) 를 고르세요. 자리마다 places.<이름>.draw 로 바꿔 섞을 수 있습니다")
        self.notes += [f"map.{k}: 안 적어서 들어간 값: {v}" for k, v in (("seed", "1"), ("dress", f"장식 {m['size'][0] * m['size'][1] // 70}개")) if k not in m]
        if not isinstance(raw["places"], dict) or not 1 <= len(raw["places"]) <= 8:
            bad.append("places: 싸울 자리를 {\"이름\": {...}} 로 1~8곳 적으세요")
            return
        for name, p in raw["places"].items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,15}", name):
                bad.append(f"places.{name}: 자리의 이름은 영어 소문자, 숫자, _ 로 16자까지입니다. 화면에 나오는 이름은 name 칸에 적으세요")
            self.place(f"places.{name}", p)
        c = raw.get("clock", {})
        if self.keys("clock", c, (), (*CLOCK, "limit")):
            for k, (low, high) in {"first": (5, 120), "gap": (0, 120), "ready": (0, 60), "limit": (20, 900)}.items():
                if k in c:
                    self.range(f"clock.{k}(화면 시계의 숫자)", c[k], low, high)
        self.options()
        rows = raw["rounds"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 40:
            bad.append("rounds: 1~40개를 적으세요")
            return
        if bad:
            return
        for i, r in enumerate(rows, 1):
            self.round(f"rounds {i}번째", r)
        if not bad:
            self.numbers()
            self.words()

    def options(self):
        """rules, buildings, sounds, bend."""
        raw, bad, rules = self.raw, self.bad, self.raw.get("rules", {})
        if self.keys("rules", rules, (), ("lives", "fail", "sight", "shut", "prize", "scale")):
            self.range("rules.lives", rules.get("lives", 0), 0, 20)
            for k, may in (("fail", ("retry", "next")), ("sight", ("arena", "own")), ("scale", (True, False))):
                if k in rules and rules[k] not in may:
                    bad.append(f"rules.{k}: {', '.join(map(str, may))} 가운데 하나여야 합니다")
            if "fail" in rules and not rules.get("lives"):
                bad.append("rules.fail: 목숨(rules.lives)이 있어야 뜻이 있습니다")
            bad += [f"rules.shut: {t} 를 모릅니다. 닫을 수 있는 것: {', '.join(TECHS)}" for t in rules.get("shut", []) if t not in TECHS]
            if "prize" in rules:
                self.group("rules.prize", rules["prize"], "mine")
        for label, b in raw.get("buildings", {}).items():
            if self.keys(f"buildings.{label}", b, ("unit", "hp"), ("shields", "armor")):
                if b["unit"] not in self.ids or not self.stats[str(self.ids[b["unit"]])]["staredit_group"] & 16:
                    bad.append(f"buildings.{label}.unit: {b['unit']} 은 건물이 아닙니다. Power Generator, Terran Command Center, Protoss Nexus 처럼 영어 이름으로 적으세요")
                elif re.match(r"Zerg (?!Hatchery|Lair|Hive)|Protoss (?!Nexus|Pylon)", b["unit"]) or re.search(r"Comsat|Silo|Machine Shop|Control Tower|Physics Lab|Covert Ops|Refinery|Assimilator|Extractor|Trap|Door|Beacon|Mineral|Geyser|Flag", b["unit"]):
                    bad.append(f"buildings.{label}.unit: {b['unit']} 은 크립이나 파일런, 본체, 가스가 있어야 생깁니다. 혼자 설 수 있는 테란 건물, Power Generator, Protoss Nexus, Zerg Hatchery 따위를 쓰세요")
                self.range(f"buildings.{label}.hp", b["hp"], 1, 9999)
        for k, v in raw.get("sounds", {}).items():
            if k not in SOUNDS or v is not None and not isinstance(v, str):
                bad.append(f"sounds.{k}: {', '.join(SOUNDS)} 에 소리 경로나 null(소리 없음) 을 적으세요")
        self.notes += [f"sounds.{k}: 안 적어서 들어간 소리: {v}" for k, v in SOUNDS.items() if k not in raw.get("sounds", {})]
        for k, v in raw.get("bend", {}).items():
            if k not in BEND or not isinstance(v, str) or not v.strip():
                bad.append(f"bend.{k}: 풀 수 있는 것은 {', '.join(f'{a}({b})' for a, b in BEND.items())} 이고, 사용자가 한 말을 까닭으로 적습니다")

    def round(self, name, r):
        bad = self.bad
        if not self.keys(name, r, ("where", "mine", "foes", "tip"), ("goal", "how", "limit", "hard", "magic")):
            return
        place = self.raw["places"].get(r["where"]) if isinstance(r["where"], str) else None
        if place is None:
            bad.append(f"{name}.where: places 에 있는 자리를 적으세요: {', '.join(self.raw['places'])}")
            return
        if not isinstance(r["mine"], list) or not 1 <= len(r["mine"]) <= 7:
            bad.append(f"{name}.mine: 한 사람 몫을 [{{\"벌처\": 1}}] 처럼 적으세요. 여럿이면 사람 차례대로 돌아가며 받습니다")
            return
        for k, kit in enumerate(r["mine"], 1):
            self.group(f"{name}.mine[{k}]", kit, "mine")
        gates = place["foe"] if isinstance(place["foe"], dict) else {"foe": 0}
        rows = r["foes"] if isinstance(r["foes"], list) else [{"units": r["foes"]}]
        if not 1 <= len(rows) <= 12:
            bad.append(f"{name}.foes: 떼를 1~12개 적으세요")
        for k, g in enumerate(rows, 1):
            at = f"{name}.foes[{k}]"
            if not self.keys(at, g, ("units",), ("from", "after", "hp")):
                continue
            self.group(f"{at}.units", g["units"], "foe")
            if "from" in g and not (isinstance(g["from"], list) and g["from"] and all(x in gates for x in g["from"])):
                bad.append(f"{at}.from: 이 자리의 적 나오는 곳을 목록으로 적으세요: {', '.join(gates)}")
            after = g.get("after", 0)
            if not number(after, 0, 600) and not (isinstance(after, dict) and set(after) == {"left"} and number(after["left"], 0, 60)):
                bad.append(f"{at}.after: 싸움이 시작되고 몇(시계) 뒤인지 0~600, 또는 {{\"left\": 3}} 처럼 적이 그만큼 남았을 때를 적으세요")
            if k == 1 and after:
                bad.append(f"{at}.after: 첫 떼는 바로 나옵니다. 지우세요")
            hp = g.get("hp", 100)
            if not all(number(v, 5, 100) and v % 5 == 0 for v in (hp.values() if isinstance(hp, dict) else [hp])) or isinstance(hp, dict) and set(hp) - set(g["units"]):
                bad.append(f"{at}.hp: 나올 때의 체력을 5의 배수 5~100 % 로, 또는 {{\"울트라\": 75}} 처럼 유닛마다 적으세요")
        times = [g["after"] for g in rows[1:] if isinstance(g, dict) and number(g.get("after", 0), 1, 600)]
        if times != sorted(times):
            bad.append(f"{name}.foes: 떼는 적은 차례대로만 나옵니다. after 가 작은 것부터 적으세요")
        goal = r.get("goal", {"kind": "kill"})
        if self.keys(f"{name}.goal", goal, ("kind",), ("seconds", "units", "guard")):
            kind = goal["kind"]
            if kind not in KINDS:
                bad.append(f"{name}.goal.kind: kill(다 잡기), survive(시계가 0 이 될 때까지 버티기), target(정한 적만 잡기) 가운데 하나여야 합니다")
            if (kind == "survive") != ("seconds" in goal) or "seconds" in goal and not number(goal["seconds"], 10, 600):
                bad.append(f"{name}.goal.seconds: survive 에만, 버틸 시간을 10~600(시계의 숫자)으로 적으세요")
            all_foes = {u for g in rows if isinstance(g, dict) and isinstance(g.get("units"), dict) for u in g["units"]}
            if (kind == "target") != ("units" in goal) or "units" in goal and not (isinstance(goal["units"], list) and goal["units"] and set(goal["units"]) <= all_foes):
                bad.append(f"{name}.goal.units: target 에만, 잡아야 할 적의 이름을 이 판의 foes 에서 골라 목록으로 적으세요")
            if "guard" in goal:
                if goal["guard"] not in self.raw.get("buildings", {}):
                    bad.append(f"{name}.goal.guard: buildings 에 적은 건물의 이름이어야 합니다")
                if "guard" not in place:
                    bad.append(f"{name}.goal.guard: places.{r['where']}.guard 에 건물이 설 자리 [x, y] 를 적으세요")
        if r.get("how", "push") not in HOW:
            bad.append(f"{name}.how: push(우리 자리로 곧장), roam(우리 자리와 온 길을 오가며 찾아다님), stay(제자리를 지킴) 가운데 하나여야 합니다")
        if r.get("hard", "보통") not in HARD:
            bad.append(f"{name}.hard: {', '.join(HARD)} 가운데 하나여야 합니다. --tune 이 이 판을 얼마나 빠듯하게 맞출지입니다")
        if r.get("magic", False) not in (True, False):
            bad.append(f"{name}.magic: 마법으로 푸는 판이라 모의로 재지 않으려면 true 를 적으세요")
        if not isinstance(r["tip"], str) or not 4 <= len(plain(r["tip"])) <= 60:
            bad.append(f"{name}.tip: 이번 판을 어떻게 하는지 4~60자로 적으세요")
        if "limit" in r:
            self.range(f"{name}.limit", r["limit"], 20, 900)
        if isinstance(rows[0], dict) and isinstance(rows[0].get("units"), dict) and not any(v[0] if isinstance(v, list) and v else v for v in rows[0]["units"].values()):
            bad.append(f"{name}.foes: 혼자일 때도 첫 떼에는 적이 하나는 있어야 합니다")

    def place(self, name, p):
        """싸울 자리 하나: 네모, 모양, 바닥, 양쪽 자리."""
        if not self.keys(name, p, ("name", "box", "shape", "floor", "mine", "foe"), ("patch", "inner", "seed", "wall", "gaps", "hill", "holes", "guard", "draw", "edge")):
            return
        w, h = self.raw["map"]["size"]
        b = p["box"]
        if not isinstance(p["name"], str) or not 1 <= len(p["name"]) <= 12:
            self.bad.append(f"{name}.name: 화면에 나올 이름을 1~12자로 적으세요")
        if p.get("draw", "isom") not in ("isom", "rect"):
            self.bad.append(f"{name}.draw: isom 이나 rect 여야 합니다")
        if p.get("draw", self.raw["map"]["draw"]) == "rect" and "edge" not in p:
            self.bad.append(f"{name}.edge: 네모로 깔 때 둘레와 벽을 무엇으로 두를지 적으세요. building(건물 벽), void(검은 칸), 또는 못 걷는 지형 이름")
        if not (isinstance(b, list) and len(b) == 4 and all(number(v, 0, 256) for v in b) and b[0] < b[2] and b[1] < b[3]):
            self.bad.append(f"{name}.box: [왼쪽, 위, 오른쪽, 아래] 타일이어야 합니다")
            return
        if b[0] < 6 or b[1] < 6 or b[2] > w - 6 or b[3] > h - 6:
            self.bad.append(f"{name}.box: 맵 끝에서 6타일 넘게 띄우세요. 둘레에 라인이 들어갑니다")
        if min(b[2] - b[0], b[3] - b[1]) < 10 or max(b[2] - b[0], b[3] - b[1]) > 116:
            self.bad.append(f"{name}.box: 짧은 쪽은 10타일 넘게, 긴 쪽은 116타일까지입니다")
        if p["shape"] not in SHAPES:
            self.bad.append(f"{name}.shape: {', '.join(SHAPES)} 가운데 하나여야 합니다")
        dot = lambda q: isinstance(q, list) and len(q) == 2 and all(number(v, 0, 256, False) for v in q)
        foe = p["foe"] if isinstance(p["foe"], dict) else {"foe": p["foe"]}
        if not 1 <= len(foe) <= 6 or not all(re.fullmatch(r"[a-z][a-z0-9_]{0,15}", k) for k in foe):
            self.bad.append(f"{name}.foe: 적이 나오는 곳을 [x, y] 하나나 {{\"west\": [x, y], ...}} 로 6곳까지, 영어 소문자 이름으로 적으세요")
        for k, q in [("mine", p["mine"]), *((f"foe.{k}", q) for k, q in foe.items()), *([("guard", p["guard"])] if "guard" in p else [])]:
            if not dot(q) or not (b[0] + 3 <= q[0] <= b[2] - 3 and b[1] + 3 <= q[1] <= b[3] - 3):
                self.bad.append(f"{name}.{k}: box 안쪽으로 3타일 넘게 들어온 [x, y] 여야 합니다")
                return
            if k == "guard" and math.dist(p["mine"], q) < 6:
                self.bad.append(f"{name}.guard: mine 에서 6타일 넘게 띄우세요. 우리 유닛이 건물 자리를 막습니다")
            if k.startswith("foe"):
                far = math.dist(p["mine"], q)
                if far < 9:
                    self.bad.append(f"{name}.{k}: mine 에서 {far:.0f}타일밖에 안 떨어졌습니다. 나오자마자 붙습니다. 9타일 넘게 띄우세요")
                elif far < 16:
                    self.notes.append(f"{name}.{k}: mine 에서 {far:.0f}타일입니다. 사거리가 긴 유닛은 나오자마자 쏩니다")
        if "wall" in p and self.keys(f"{name}.wall", p["wall"], ("line", "width")):
            wall = p["wall"]
            if not isinstance(wall["line"], list) or len(wall["line"]) < 2 or not all(map(dot, wall["line"])):
                self.bad.append(f"{name}.wall.line: 벽이 지나는 점을 둘 이상 적으세요")
            if not number(wall["width"], 1, 20, False):
                self.bad.append(f"{name}.wall.width: 1~20 타일이어야 합니다")
        gaps = p.get("gaps")
        if ("wall" in p) != ("gaps" in p) or gaps is not None and (not isinstance(gaps, list) or not 1 <= len(gaps) <= 6 or not all(
                isinstance(g, dict) and set(g) == {"at", "width"} and dot(g["at"]) and number(g["width"], 3, 30, False) for g in gaps)):
            self.bad.append(f"{name}.gaps: 벽(wall)을 세웠으면 길목 1~6개를 {{\"at\": [x, y], \"width\": 3~30}} 로 적으세요")
        if "hill" in p and self.keys(f"{name}.hill", p["hill"], ("floor", "ramps"), ("top",)):
            ramps = p["hill"]["ramps"]
            if not isinstance(ramps, list) or not 1 <= len(ramps) <= 6 or not all(isinstance(r, dict) and set(r) == {"at", "down"} and dot(r["at"]) and r["down"] in WAYS for r in ramps):
                self.bad.append(f"{name}.hill.ramps: 램프 1~6개를 {{\"at\": [x, y], \"down\": {' | '.join(WAYS)}}} 로 적으세요. down 은 내려가는 쪽이고 벼랑이 그 점을 비스듬히 지납니다")
            if "wall" in p or p.get("draw", self.raw["map"]["draw"]) != "isom":
                self.bad.append(f"{name}.hill: 언덕은 isom 으로 까는 자리에만, 벽(wall) 없이 쓸 수 있습니다")
        holes = p.get("holes", [])
        if not isinstance(holes, list) or not all(isinstance(q, list) and len(q) == 4 and all(number(v, 0, 256, False) for v in q) and q[0] < q[2] and q[1] < q[3] for q in holes):
            self.bad.append(f"{name}.holes: 가운데 막힌 덩이를 [왼쪽, 위, 오른쪽, 아래] 의 목록으로 적으세요")
        if not any(k in p for k in ("patch", "inner", "holes", "hill")):
            self.notes.append(f"{name}: patch, inner, holes 가 모두 없습니다. 밋밋한 빈 벌판으로 보입니다")

    def numbers(self):
        """units 와 faster."""
        for u, row in self.raw.get("units", {}).items():
            try:
                self.describe(u)
            except ValueError as e:
                self.bad.append(f"units.{u}: {e}")
                continue
            if self.keys(f"units.{u}", row, (), ("unit", "name", "hp", "shields", "armor", "damage", "air_damage", "dig_damage")):
                for k, v in row.items():
                    if k == "unit":
                        continue
                    if k == "name":
                        if not isinstance(v, str) or not 1 <= len(v) <= 14:
                            self.bad.append(f"units.{u}.name: 1~14자로 적으세요")
                    elif not number(v, {"hp": 1, "damage": 1, "dig_damage": 1, "air_damage": 1}.get(k, 0), 255 if k == "armor" else 9999):
                        self.bad.append(f"units.{u}.{k}: 값이 폭을 벗어났습니다")
        for u in self.raw.get("faster", []):
            try:
                up = self.describe(u).get("up")
            except ValueError:
                up = None
            if not up:
                self.bad.append(f"faster: {u} 에게는 켤 업그레이드가 없습니다. 켤 수 있는 것: {', '.join(k for k, v in FIGHTERS.items() if v.get('up'))}")

    def words(self):
        t, raw = self.raw["text"], self.raw
        goals = [r.get("goal", {"kind": "kill"}) for r in raw["rounds"]]
        need = [*TEXTS, "briefing", "forces"] + ["retry"] * bool(raw.get("rules", {}).get("lives")) + ["lost"] * any("guard" in g for g in goals)
        need += ["timeout"] * ("limit" in raw.get("clock", {}) or any("limit" in r for r in raw["rounds"]))
        if not self.keys("text", t, need, [k for k in (*MORE, "goals") if k not in need]):
            return
        for k, (_when, marks, most) in {**TEXTS, **MORE}.items():
            if k not in t:
                continue
            if not isinstance(t[k], str) or not plain(t[k]).strip():
                self.bad.append(f"text.{k}: 비어 있습니다")
                continue
            self.bad += [f"text.{k}: {m} 가 들어가야 합니다" for m in marks if m not in t[k]]
            if len(plain(t[k])) > most:
                self.bad.append(f"text.{k}: {len(plain(t[k]))}자입니다. {most}자까지입니다")
        kinds = {k for g in goals for k in (g["kind"], *(["guard"] if "guard" in g else [])) if k != "kill"}
        said = t.get("goals", {})
        if self.keys("text.goals", said, sorted(kinds), ("kill",)) and kinds:
            self.bad += [f"text.goals.{k}: {{{m}}} 가 들어가야 합니다" for k, m in (("survive", "seconds"), ("target", "target"), ("guard", "guard")) if k in kinds and "{" + m + "}" not in str(said[k])]
            self.bad += [f"text.{k}: 다 잡기 말고 다른 목표가 있으니 {{goal}} 을 넣으세요" for k in ("round", "final") if k in t and "{goal}" not in t[k]]
        self.notes += [f"text.{k}: 안 적어서 쓰지 않습니다. {MORE[k][0]}" for k in ("final", "kills") if k not in t]
        if not all(c in str(t["objectives"]) for c in ("\\x07", "\\x06")):
            self.bad.append("text.objectives: 이기는 조건에 \\x07(초록), 지는 조건에 \\x06(빨강)을 넣고 뒤에서 \\x02 로 돌아오세요")
        if not isinstance(t["briefing"], list) or not 2 <= len(t["briefing"]) <= 8:
            self.bad.append("text.briefing: 두세 줄로 나눠 2~8개 적으세요")
        sides = 3 if raw.get("buildings") else 2
        if not isinstance(t["forces"], list) or len(t["forces"]) != sides:
            self.bad.append("text.forces: " + ("세력 이름 셋(사람, 지킬 건물, 적)을 적으세요" if sides == 3 else "세력 이름 둘(사람, 적)을 적으세요"))
        every = [v for v in t.values() if isinstance(v, str)] + [x for v in t.values() if isinstance(v, (list, dict)) for x in (v.values() if isinstance(v, dict) else v)] + [r["tip"] for r in raw["rounds"]]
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
        fact, mine = self.facts[label], self.raw.get("units", {}).get(label, {})
        unit = fact["dig"] if dug else fact["unit"]
        row, gun = self.stats[str(self.ids[unit])], self.body(fact.get("gun", unit))
        up = label in self.raw.get("faster", [])
        from fight import FACTOR
        out = {"label": label, "unit": unit, "hp": mine.get("hp", row["hp"]), "shields": mine.get("shields", row["shields"]),
               "armor": mine.get("armor", row["armor"]), "size": row["size"], "body": fact["body"], "fly": row["flyer"], "organic": row["organic"],
               "speed": fact.get("fast", fact["speed"]) if up else fact["speed"], "splash": fact.get("splash"), "once": fact.get("once", False),
               "heals": fact["kind"] == "메딕", "storms": fact.get("storms", False), "finish": fact.get("finish", ()), "stims": 0 in fact.get("tech", ()), "dig": None}
        for kind in ("ground", "air"):
            if gun[f"{kind}_weapon"] >= 130 or not gun[f"{kind}_damage"]:
                out[kind] = None
                continue
            key = "dig_damage" if dug and unit != fact["unit"] else "damage" if kind == "ground" or gun["ground_weapon"] == gun["air_weapon"] else "air_damage"
            hits = 2 if unit in ("Terran Firebat", "Gui Montag (Firebat)") else max(1, gun[f"{kind}_hits"], gun[f"{kind}_dmg_factor"])    # 파이어뱃은 두 번 맞는 값이 알려진 피해(16)다
            cool = fact.get("cooldown") or (fact.get("air_cooldown") if kind == "air" else None) or gun["ground_cooldown"] or 30
            reach = fact.get("range") or gun[f"{kind}_range"]
            reach += (fact.get("reach", 0) if up else 0) + (fact.get("air_reach", 0) if up and kind == "air" else 0)
            out[kind] = (mine.get(key, gun[f"{kind}_damage"]), hits, FACTOR[gun[f"{kind}_dmg_type"]], cool, reach)
        if fact.get("dig") and not dug:
            out["dig"] = self.spec(label, True)
            if fact["dig"] == fact["unit"]:
                out["ground"] = None                        # 땅에 들어가야 쏜다
        return out

    def guns(self, label):
        """무기 번호 → 설계가 정한 피해(안 정했으면 None)."""
        fact, mine, out = self.facts[label], self.raw.get("units", {}).get(label, {}), {}
        for unit in dict.fromkeys([fact.get("gun", fact["unit"]), fact.get("dig", fact["unit"])]):
            gun = self.body(unit)
            for kind in ("ground", "air"):
                n = gun[f"{kind}_weapon"]
                if n < 130:
                    siege = unit == fact.get("dig") != fact["unit"]
                    key = "dig_damage" if siege else "damage" if kind == "ground" or gun["ground_weapon"] == gun["air_weapon"] else "air_damage"
                    out.setdefault(n, mine.get(key))
        return out

    def building(self, label):
        """지킬 건물의 능력치."""
        b = self.raw["buildings"][label]
        row = self.stats[str(self.ids[b["unit"]])]
        return {"unit": b["unit"], "hp": b["hp"], "shields": b.get("shields", 0), "armor": b.get("armor", row["armor"])}

    def name(self, label):
        return self.raw.get("units", {}).get(label, {}).get("name", label)

    # --- 대진 ---

    def kits(self, r, heads):
        """[(들어온 차례 0부터, 몫)]. 사람이 적다고 더 받는 것은 없다."""
        return [(i, r["mine"][i % len(r["mine"])]) for i in range(heads)]

    def crowd(self, r, heads, k=None):
        """떼마다 나오는 적 [[(유닛, 수, 체력 %)]]. 사람 수에 따라 바뀌는 것은 수뿐이고 체력은 그대로다. 하나만 적은 적(대장)은 늘 하나다.
        k 는 --tune 이 쓰는 값으로, 가득 찼을 때의 수에 곱한다."""
        out = []
        for g in r["waves"]:
            row = []
            for u, n in g["units"].items():
                full = n[-1] if isinstance(n, list) else n
                if isinstance(n, list) and self.scale and not n[heads - 1]:
                    count = 0                                # 이 인원에서는 안 나온다고 적은 적
                elif k is not None:
                    count = max(1, round(full * k)) if full > 1 else 1
                elif not self.scale:
                    count = full
                else:
                    count = n[heads - 1] if isinstance(n, list) else max(1, round(n * ease(heads, self.people))) if n > 1 else 1
                if count:
                    row.append((u, count, 100 if g["hp"].get(u, 100) > FULL else g["hp"][u]))
            out.append(row)
        return out

    def total(self, r, heads, k=None):
        return sum(n for row in self.crowd(r, heads, k) for _u, n, _hp in row)

    def limit(self, r):
        """버티는 시간이나 시간 제한. 안 적었으면 None 이고, 배운 맵처럼 살아 있는 동안은 끝나지 않는다."""
        return r["goal"].get("seconds") or r.get("limit", self.clock.get("limit"))

    def blind(self, r):
        """모의가 못 재는 유닛. 있으면 그 판은 난이도를 재지 않고 설계가 적은 수를 그대로 쓴다."""
        mine, foes = [u for kit in r["mine"] for u in kit], [u for g in r["waves"] for u in g["units"]]
        return list(dict.fromkeys(["마법"] * bool(r.get("magic")) + [u for u in mine if self.facts[u].get("blind") in ("mine", "both")] + [u for u in foes if self.facts[u].get("blind") in ("foe", "both")]))

    def taught(self, u, tech):
        """그 유닛이 쓰는 마법인지. 영웅은 본디 유닛의 것을 쓴다."""
        return self.facts[u]["kind"] in TECHS[tech]["users"]

    def ours(self, r, heads):
        total = {}
        for _who, kit in self.kits(r, heads):
            for u, n in kit.items():
                total[u] = total.get(u, 0) + n
        return total

    def line(self, i, heads):
        """판이 시작될 때 나오는 글."""
        r, t, foes = self.rounds[i], self.text, {}
        for row in self.crowd(r, heads):
            for u, n, hp in row:
                foes[u, hp] = foes.get((u, hp), 0) + n
        goal = r["goal"]
        said = "".join(t.get("goals", {}).get(k, "") for k in (goal["kind"], *(["guard"] if "guard" in goal else [])))
        form = t["final"] if i == len(self.rounds) - 1 and "final" in t else t["round"]
        for k, v in {"goal": said, "n": i + 1, "rounds": len(self.rounds), "kind": self.places[r["where"]]["name"], "tip": r["tip"],
                     "mine": ", ".join(f"{self.name(u)} {n}" for u, n in self.ours(r, heads).items()),
                     "foes": ", ".join(f"{self.name(u)} {n}" + (f"(체력 {hp}%)" if hp < 100 else "") for (u, hp), n in foes.items()),
                     "seconds": goal.get("seconds", ""), "target": ", ".join(map(self.name, goal.get("units", []))), "guard": goal.get("guard", "")}.items():
            form = form.replace("{" + k + "}", str(v))
        return form

    # --- 놀 수 있는 조건 ---

    def rules(self):
        bad, notes = self.bad, self.notes
        label = lambda i: f"rounds {i + 1}번째"
        sign, parts = {}, lambda r: [u for g in r["waves"] for u in g["units"]]
        can = lambda a, b: (a["dig"] or a)["air" if b["fly"] else "ground"] or a["air" if b["fly"] else "ground"] or ("air" if b["fly"] else "ground") in a["finish"]
        for i, r in enumerate(self.rounds):
            foes, goal = [self.specs[u] for u in parts(r)], r["goal"]
            must = foes if goal["kind"] == "kill" else [self.specs[u] for u in goal.get("units", [])]
            solo = [self.specs[u] for _who, kit in self.kits(r, 1) for u in kit]
            for f in must:
                if not any(can(m, f) for m in solo):
                    bad.append(f"{label(i)}: 혼자 할 때 받는 유닛({', '.join(s['label'] for s in solo)})은 적({f['label']})을 못 때립니다. 때릴 수 있는 몫을 앞에 적으세요")
            every = [self.specs[u] for kit in r["mine"] for u in kit]
            if not any(can(f, m) for f in foes for m in every) and "guard" not in goal:
                bad.append(f"{label(i)}.foes: 적({', '.join(f['label'] for f in foes)})이 우리 유닛을 하나도 못 때립니다. 질 수가 없습니다")
            # 시간 제한이 없으면 서로 못 때리는 둘만 남았을 때 판이 끝나지 않는다. 나는 유닛은 라인 밖으로 나가 죽을 수 있다
            stuck = [(m, f) for m in every for f in must if not can(m, f) and not can(f, m)] if self.limit(r) is None and "guard" not in goal else []
            land = [(m["label"], f["label"]) for m, f in stuck if not m["fly"]]
            if land:
                bad.append(f"{label(i)}: 서로 못 때리는 둘(우리 {land[0][0]}, 적 {land[0][1]})만 남으면 게임이 멈춥니다. 대진을 바꾸거나 이 판에 limit 을 적으세요")
            elif stuck:
                notes.append(f"{label(i)}: 서로 못 때리는 둘(우리 {stuck[0][0]['label']}, 적 {stuck[0][1]['label']})만 남을 수 있습니다. 라인 밖으로 나가 죽어야 끝나니 tip 이나 시작 글로 알려 주세요")
            if "guard" in goal and not any(f["ground"] for f in foes):
                bad.append(f"{label(i)}.goal.guard: 땅을 때리는 적이 없어 건물이 부서질 일이 없습니다")
            if r["how"] == "stay" and goal["kind"] == "survive":
                bad.append(f"{label(i)}.how: stay 인 적은 안 다가옵니다. 버티기와 함께 쓸 수 없습니다")
            key = (frozenset(u for kit in r["mine"] for u in kit), frozenset(parts(r)))
            if key in sign:
                notes.append(f"{label(i)}: {label(sign[key])} 과 같은 대진입니다")
            sign.setdefault(key, i)
            most = MINES if {self.facts[u]["kind"] for u in parts(r)} == {"마인"} else MOST
            if all(self.facts[u]["kind"] == "마인" for u in r["mine"][0]):
                bad.append(f"{label(i)}.mine: 첫째 몫이 마인뿐입니다. 마인은 못 움직이고 산 것으로 안 쳐서 바로 집니다. 움직이는 유닛을 함께 적으세요")
            burst = sorted({u for kit in r["mine"] for u in kit if self.facts[u].get("once") and self.facts[u]["kind"] != "마인"})
            if burst:
                notes.append(f"{label(i)}.mine: 때리면 죽는 유닛입니다({', '.join(burst)}). 마지막 적과 같이 터지면 비긴 것이 되고, 비기면 집니다. 한 기는 남기라고 tip 에 적으세요")
            if self.total(r, self.people) > most:
                bad.append(f"{label(i)}.foes: 모두 {self.total(r, self.people)}마리입니다. {most}마리까지입니다")
            hands = max(sum(kit.values()) for kit in r["mine"])
            if hands > 6:
                notes.append(f"{label(i)}.mine: 한 사람이 {hands}기를 맡습니다. 여섯을 넘으면 컨트롤보다 부대 싸움에 가깝습니다")
            if len(plain(self.line(i, self.people))) > 230:
                bad.append(f"{label(i)}: 시작 글이 {len(plain(self.line(i, self.people)))}자입니다. 230자를 넘으면 화면에서 잘립니다. 적의 종류나 tip 을 줄이세요")
            if goal["kind"] != "survive" and self.limit(r) and any(isinstance(g["after"], int) and g["after"] >= self.limit(r) for g in r["waves"]):
                bad.append(f"{label(i)}: 시간이 다 된 뒤에 나오는 떼가 있습니다. after 를 줄이거나 limit 을 늘리세요")
        flat = lambda how: [i + 1 for i, r in enumerate(self.rounds) if "how" not in self.raw["rounds"][i] and r["how"] == how]
        for how, what in (("push", "배운 맵처럼 우리 자리로 곧장 옵니다"), ("stay", "마인이라 제자리에 있습니다")):
            if flat(how):
                notes.append(f"how 를 안 적은 {len(flat(how))}판의 적은 {what}({how})")
        if len(self.rounds) > 3 and len(self.places) < 2 and len({(r["where"], r["how"], r["goal"]["kind"], len(r["waves"]), "guard" in r["goal"]) for r in self.rounds}) < 3:
            notes.append("자리, 적이 오는 법, 목표가 거의 같은 판만 이어집니다. 일부러 그런 것이 아니면 섞으세요")
        notes.append("rules.scale: 인원 보정이 켜져 있습니다. 사람이 늘면 적의 수만 늡니다" if self.scale else "rules.scale: 인원 보정을 껐습니다. 몇 명이 하든 가득 찼을 때의 적이 나옵니다")
        dim = {i + 1: self.blind(r) for i, r in enumerate(self.rounds) if self.blind(r)}
        if dim:
            notes.append("난이도를 못 잰 판: " + ", ".join(f"{i}번째({', '.join(us)})" for i, us in dim.items()) + ". 마법과 수송은 모의가 모릅니다. 적의 수는 설계에 적은 그대로 나옵니다")
        ours = {u for i, r in enumerate(self.rounds, 1) if i not in dim for kit in r["mine"] for u in kit}
        known = [t for t in self.tech if any(self.taught(u, t) for u in ours) and t not in ("할루시네이션", "리스토레이션", "옵티컬 플레어")]
        if known:
            notes.append(f"{', '.join(known)}: 처음부터 열려 있지만 모의는 안 쓴다고 칩니다. 잘 쓰면 잰 것보다 쉽습니다. 닫으려면 rules.shut")
        if self.clock["gap"] == self.clock["ready"] == 0:
            notes.append("clock: 깨는 순간 다음 판이 시작되고 적도 함께 나옵니다(배운 맵의 방식). 쉬는 틈을 주려면 gap 과 ready 를 적으세요")
        spare = [n for n in self.places if n not in {r["where"] for r in self.rounds}]
        bad += [f"places.{n}: 어느 판도 쓰지 않습니다. 지우거나 rounds 의 where 에 적으세요" for n in spare]
        bad += [f"units/faster 의 {u}: 라운드에 안 나오는 유닛입니다. 지우세요" for u in [*self.raw.get("units", {}), *self.raw.get("faster", [])] if u not in self.used]
        guards = {r["goal"]["guard"] for r in self.rounds if "guard" in r["goal"]}
        bad += [f"buildings.{b}: 지키는 판이 없습니다. 지우거나 rounds 의 goal.guard 에 적으세요" for b in self.raw.get("buildings", {}) if b not in guards]
        twice = {}
        for u in self.used:                                 # 능력치와 이름은 유닛 종류마다 하나뿐이다
            twice.setdefault(self.facts[u]["unit"], []).append(u)
            notes += [f"{u}: {n}" for n in self.facts[u].get("needs", [])]
        bad += [f"units: {' 와 '.join(us)} 는 같은 유닛({unit})입니다. 한 이름으로 적으세요" for unit, us in twice.items() if len(us) > 1]
        owner = {}
        for u in self.used:                                 # 능력치와 피해는 맵에 하나씩뿐이다
            for gun, damage in self.guns(u).items():
                if gun in owner and owner[gun][1] != damage:
                    bad.append(f"units: {u} 와 {owner[gun][0]} 는 같은 무기를 씁니다. 피해를 똑같이 적으세요")
                owner.setdefault(gun, (u, damage))
        names = [self.name(u) for u in self.used]
        bad += [f"units: {n} 라는 이름이 둘입니다" for n in dict.fromkeys(names) if names.count(n) > 1]


def seats(raw):
    """앉을 수 있는 사람의 수. 적(P8)이 한 자리를 쓰고, 지킬 건물이 있으면 그 주인(P7)이 한 자리를 더 쓴다."""
    return 6 if raw.get("buildings") else 7


def units_of(foes):
    return [u for g in (foes if isinstance(foes, list) else [{"units": foes}]) for u in g["units"]]


def similar(plan, other):
    """다른 설계와 겹치는 정도: (같은 대진의 비율, 똑같은 글, 그대로 쓴 수치 칸)."""
    pairs = lambda raw: {(frozenset(u for kit in r["mine"] for u in kit), frozenset(units_of(r["foes"]))) for r in raw["rounds"]}
    flat = lambda v: v.values() if isinstance(v, dict) else v if isinstance(v, list) else [v]
    words = lambda raw: {plain(s).strip() for v in raw["text"].values() for s in flat(v) if len(plain(s)) > 14} | {plain(r["tip"]) for r in raw["rounds"]}
    a, b = pairs(plan.raw), pairs(other)
    same = [k for k in ("units", "clock") if plan.raw.get(k) and plan.raw.get(k) == other.get(k)]
    return len(a & b) / len(a), sorted(words(plan.raw) & words(other)), same
