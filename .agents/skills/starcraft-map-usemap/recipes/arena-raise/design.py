"""설계 파일을 읽고, 놀이가 성립하지 않는 설계를 이유와 함께 거절한다."""
import copy
import json
import math
import os
import re

HERE = os.path.dirname(os.path.realpath(__file__))
SIZES = (64, 96, 128, 192, 256)                # 표준 맵 크기
BEACON, FLAG, GATE = "Terran Beacon", "Flag", "Protoss Beacon"
ORE, NEAR = "Mineral Field (Type 1)", 6           # 값을 보이는 미네랄(남은 양이 값이다). 가게 비콘에서 이 칸 수 안에 있어야 한다
QUIET_TEXTS = ("title", "description", "kills", "objectives")      # 강조한 글을 셀 때 빼는 것. 임무 목표는 따로 본다
SECONDS = re.compile(r"(\d+(?:\.\d+)?)\s*초")
LACK = ("concept", "map", "seats", "rules", "soldier", "classes", "foes", "bosses", "picker", "places", "texts")
RULES = {                                      # 칸 → (가장 작은 값, 가장 큰 값). 근거는 NOTES.md
    "time": (45, 90), "ready": (2, 8), "prep_time": (0, 300), "boss_time": (150, 600), "start_minerals": (0, 100000),
    "start_soldiers": (1, 4), "cap": (6, 16), "revives": (0, 9), "repeats": (0, 12), "repeat_pay": (10, 100), "boss_bonus": (0, 1000000)}
STEPS = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

정할 것(차례대로):
  1. concept   어떤 투기장인지 한 문장과 플레이어가 계속 할 고민 두세 가지
  2. map       크기, 타일셋, 바탕 지형, 지형을 그리는 파이썬 파일
  3. places    준비실(회복, 새 병사, 갈래, 합치기), 상대 고르는 방, 투기장과 적이 나오는 문
  4. soldier   첫 병사(튼튼하고 약하게 때린다)   5. classes  갈래마다 단계와 합친 병사
  6. foes      상대 6~10종(쉬운 것부터)          7. bosses   한꺼번에 나오는 보스 2~3
  8. rules     버티는 시간, 재도전, 돈, 사람 수에 따른 체력
  9. texts     맵에 나오는 글 전부
고를 수 있는 폭과 꼭 지킬 조건은 NOTES.md 의 "새 맵을 설계하는 순서" 에 있습니다. examples/ 는 보고 배우는 것이지 고쳐 쓰는 틀이 아닙니다."""


class RecipeError(Exception):
    pass


def plain(text):
    """색 코드와 줄 바꿈을 뺀 글."""
    return re.sub(r"\\+x[0-9a-fA-F]{2}|\\+n|[\x00-\x1f]", " ", text)


def bare(text):
    """색 코드만 뺀 글. 브리핑에 쓴다."""
    return re.sub(r"\\x[0-9a-fA-F]{2}", "", text)


def once(pairs):
    names = [k for k, _v in pairs]
    twice = sorted({k for k in names if names.count(k) > 1})
    if twice:
        raise ValueError(f"한 묶음 안에 같은 칸을 두 번 적었습니다: {', '.join(twice)}. 하나만 남기세요")
    return dict(pairs)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=once)
    except (OSError, ValueError) as e:
        raise RecipeError(f"{path} 를 읽지 못했습니다: {e}") from None


KNOW, TEXTS = read_json(os.path.join(HERE, "data", "units.json")), read_json(os.path.join(HERE, "data", "texts.json"))


class Design:
    """설계 하나. 파일(또는 dict)과 설치본 유닛표를 받는다."""

    def __init__(self, source, stats, folder=None, swaps=None, extra=None, extra_triggers=""):
        self.data = d = read_json(source) if isinstance(source, str) else copy.deepcopy(source)
        self.folder = folder or (os.path.dirname(os.path.realpath(source)) if isinstance(source, str) else HERE)
        self.stats, self.ids = stats, {s["name"]: int(i) for i, s in stats.items()}
        lack = [k for k in LACK if k not in d]
        if lack:
            raise RecipeError("설계에 빠진 항목이 있습니다: " + ", ".join(lack) + "\n\n" + STEPS)
        if d.get("options"):
            raise RecipeError("이 레시피에는 켤 선택 항목이 없습니다. options 를 지우세요. 더 넣을 것은 --extra-triggers 와 --extra-objects 로 얹습니다.")
        self.map, self.rules, self.places, self.texts = d["map"], d["rules"], d["places"], d["texts"]
        self.soldier, self.classes, self.foes, self.bosses, self.picker = d["soldier"], d["classes"], d["foes"], d["bosses"], d["picker"]
        self.width, self.height, self.seats = self.map["width"], self.map["height"], range(1, d["seats"] + 1)
        self.extra = {"locations": {}, "units": [], **(extra or {})}
        self.extra_triggers = extra_triggers
        for old, new in (swaps or {}).items():
            self.swap(old, new)
        self._check()

    # --- 유닛 ---

    def swap(self, old, new):
        """설계의 유닛 하나를 다른 유닛으로 바꾼다. 영문 이름이나 한국어 이름을 받는다. 이름과 수치는 그대로 간다."""
        def real(word):
            hit = [u for u in self.ids if u == word or KNOW["labels"].get(u) == word]
            if not hit:
                raise RecipeError(f"모르는 유닛입니다: {word}")
            return hit[0]
        old, new = real(old), real(new)
        rows = [r for r in self.rows() if r["unit"] == old]
        if not rows:
            raise RecipeError(f"설계에 {old} 이 없습니다. 바꿀 수 있는 유닛: {', '.join(r['unit'] for r in self.rows())}")
        for r in rows:
            r["unit"] = new

    def ladder(self, c):
        """갈래의 단계들. 앞은 돈으로 오르고 맨 뒤는 둘을 합쳐 만든 병사다."""
        return [*c["tiers"], c["fuse"]]

    def ours(self):
        return [self.soldier, *(t for c in self.classes for t in self.ladder(c))]

    def rows(self):
        """능력치를 정하는 모든 유닛."""
        return [*self.ours(), *self.foes, *self.bosses]

    def parts(self, unit):
        """몸통과 포탑의 유닛 번호."""
        n = self.ids[unit]
        sub = self.stats[str(n)]["subunit1"]
        return [n] + ([sub] if sub != 228 else [])

    def guns(self, unit):
        return {self.stats[str(i)][k] for i in self.parts(unit) for k in ("ground_weapon", "air_weapon")} - {130}

    def gun(self, unit):
        """땅을 때리는 무기가 달린 유닛 줄. 없으면 None."""
        return next((self.stats[str(i)] for i in self.parts(unit) if self.stats[str(i)]["ground_weapon"] != 130), None)

    def score(self, unit):
        """한 마리를 잡으면 게임이 주는 킬 점수."""
        return self.stats[str(self.ids[unit])]["destroy_score"]

    def pay(self, foe, turn):
        """한 마리 값. 재도전(turn 2)은 깎는다."""
        return foe["reward"] if turn == 1 else max(1, round(foe["reward"] * self.rules["repeat_pay"] / 100))

    def hp_part(self, kind, heads):
        """사람 수에 따른 체력(%). kind 는 foe_hp 나 boss_hp."""
        return self.rules[kind][heads - 1]

    def split(self, n):
        """n 마리를 문마다 나눈다."""
        gates = len(self.places["gates"])
        return [n // gates + (i < n % gates) for i in range(gates)]

    # --- 검사 ---

    def _check(self):
        said = []
        for title, look in (("목록", self._check_lists), ("유닛", self._check_units), ("자리", self._check_places), ("값", self._check_prices), ("글", self._check_texts)):
            self.wrong = []
            try:
                look()
            except RecipeError as e:
                self.wrong.append(str(e))
            except (KeyError, IndexError, TypeError, ValueError, AttributeError) as e:
                if not self.wrong and not said:
                    self.wrong.append(f"빠졌거나 꼴이 다른 칸이 있습니다: {type(e).__name__} {e}. NOTES.md 의 표와 견주어 보세요.")
            if self.wrong:
                said.append(f"[{title}]\n" + "\n".join("  - " + w for w in dict.fromkeys(self.wrong)))
        if said:
            raise RecipeError("설계를 고쳐야 합니다.\n" + "\n".join(said))

    def _check_lists(self):
        bad, r, n = self.wrong.append, self.rules, len(self.seats)
        if self.width not in SIZES or self.height not in SIZES:
            bad(f"map 의 크기 {self.width}×{self.height} 는 표준이 아닙니다. 가로와 세로는 {', '.join(map(str, SIZES))} 가운데서 고르세요.")
        if not 1 <= n <= 6:
            bad("seats 는 1~6 입니다. 8번 자리는 컴퓨터가 씁니다.")
        for key, (low, high) in RULES.items():
            v = r.get(key)
            if isinstance(v, bool) or not isinstance(v, int) and key != "ready" or not low <= v <= high:
                bad(f"rules.{key} 는 {low}~{high} 사이의 정수입니다: {v}")
        if set(r) - set(RULES) - {"foe_hp", "boss_hp", "boss_sets"}:
            bad(f"rules 에 모르는 칸이 있습니다: {', '.join(sorted(set(r) - set(RULES) - {'foe_hp', 'boss_hp', 'boss_sets'}))}")
        if 0 < r["prep_time"] < 60:
            bad("rules.prep_time 은 0(재촉 없음)이나 60 이상입니다. 짧으면 병사를 키우기 전에 싸움이 시작됩니다.")
        for key in ("foe_hp", "boss_hp"):
            v = r.get(key)
            if not isinstance(v, list) or len(v) != n or any(not isinstance(p, int) or not 5 <= p <= 100 for p in v) or max(v) != 100:
                bad(f"rules.{key} 는 1명부터 {n}명까지의 체력(%) {n}개입니다. 5~100 이고 가장 큰 것이 100 이어야 합니다: {v}")
        v = r.get("boss_sets")
        if not isinstance(v, list) or len(v) != n or any(isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= 4 for k in v) or v != sorted(v):
            bad(f"rules.boss_sets 는 1명부터 {n}명까지 보스가 몇 벌씩 나오는지 적은 {n}개의 수(1~4)입니다. 작아지지 않아야 합니다: {v}")
        if r["repeats"] > len(self.foes) // 2:
            bad(f"rules.repeats 가 {r['repeats']} 입니다. 상대 수의 절반({len(self.foes) // 2})까지입니다. 더 많으면 쉬운 상대만 되풀이해 돈을 다 벌 수 있습니다.")
        if not 6 <= len(self.foes) <= 10:
            bad(f"상대(foes)가 {len(self.foes)}종입니다. 6~10종이어야 고를 것이 있고 한 판이 너무 길지 않습니다.")
        if not 2 <= len(self.classes) <= 4:
            bad("갈래(classes)는 2~4개입니다.")
        for c in self.classes:
            if not 2 <= len(c["tiers"]) <= 3:
                bad(f"갈래 {c['name']}: 돈으로 오르는 단계(tiers)는 2~3개입니다. 합친 병사(fuse)는 따로 적습니다.")
        if not 2 <= len(self.bosses) <= 3:
            bad("보스(bosses)는 2~3 입니다. 한꺼번에 나옵니다.")
        for f in self.foes:
            if not isinstance(f["count"], int) or not 1 <= f["count"] <= 12 or not 1 <= f["gap"] <= 8:
                bad(f"상대 {f['name']}: count(한 사람 몫으로 한 번에 나오는 수)는 1~12, gap(나오는 간격, 초)은 1~8 입니다.")
            if not isinstance(f["reward"], int) or f["reward"] < 1 or not isinstance(f["bonus"], int) or f["bonus"] < 0:
                bad(f"상대 {f['name']}: reward 는 1 이상, bonus 는 0 이상의 정수입니다.")

    def _check_units(self):
        bad, ours = self.wrong.append, [u["unit"] for u in self.ours()]
        blocked = {n: (b.get("roles", ["ours", "foe"]), b["why"]) for b in KNOW["blocked"] for n in b["names"]}
        for row in self.rows():
            u, side = row["unit"], "ours" if row in self.ours() else "foe"
            if u not in self.ids:
                bad(f"{row.get('name')}: 모르는 유닛입니다: {u}")
                continue
            s = self.stats[str(self.ids[u])]
            if u in blocked and side in blocked[u][0]:
                bad(f"{row['name']}: {u} 은 쓸 수 없습니다. {blocked[u][1]}.")
            elif s["flyer"]:
                bad(f"{row['name']}: {u} 은 하늘을 납니다. 칼을 쓰는 쪽이 못 때려서 싸움이 한쪽으로 끝납니다. 땅 유닛으로 바꾸세요.")
            elif not self.gun(u) or u not in KNOW["speeds"]:
                bad(f"{row['name']}: {u} 은 싸우는 유닛이 아니거나 data/units.json 의 speeds 에 없습니다.")
            for key, low, high in (("hp", 1, 80000), ("damage", 1, 5000), ("armor", 0, 200), ("shields", 0, 20000)):
                v = row.get(key, 0 if key == "shields" else None)
                if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
                    bad(f"{row['name']}: {key} 는 {low}~{high} 사이의 정수입니다: {v}")
            if side == "foe" and row in self.foes and not self.score(u):
                bad(f"{row['name']}: {u} 은 킬 점수가 0 이라 잡아도 돈이 안 들어옵니다.")
        used = [r["unit"] for r in self.rows()] + [self.picker["unit"]]
        twice = sorted({u for u in used if used.count(u) > 1})
        if twice:
            bad(f"한 유닛을 두 곳에 썼습니다: {', '.join(twice)}. 이름과 능력치는 종류마다 하나뿐이라 한쪽을 바꾸어야 합니다.")
        if self.picker["unit"] not in self.ids or self.gun(self.picker["unit"]) or self.stats[str(self.ids[self.picker["unit"]])]["flyer"] or \
                self.stats[str(self.ids[self.picker["unit"]])]["staredit_group"] & 128:
            bad(f"picker.unit 은 제자리에 가만히 있는 공격 못 하는 유닛이어야 합니다(기본 Terran Civilian): {self.picker['unit']}")
        damage = {}
        for row in self.rows():
            for g in self.guns(row["unit"]) if row["unit"] in self.ids else ():
                who, value = damage.setdefault(g, (row["unit"], row["damage"]))
                if value != row["damage"]:
                    bad(f"{who} 와 {row['unit']} 는 무기가 같아서 한 값만 맵에 남습니다. 둘의 damage 를 같게 하거나 유닛을 바꾸세요.")
        prices = [("새 병사", self.soldier["price"])] + [(t["name"], t["price"]) for c in self.classes for t in c["tiers"]]
        for name, p in prices + [(c["fuse"]["name"], c["fuse"].get("price", 0)) for c in self.classes]:
            if isinstance(p, bool) or not isinstance(p, int) or p < 0:
                bad(f"{name}: price 는 0 이상의 정수입니다: {p}")
        for c in self.classes:
            if any(a["price"] >= b["price"] for a, b in zip(c["tiers"], c["tiers"][1:])):
                bad(f"갈래 {c['name']}: 뒤 단계가 앞 단계보다 비싸야 합니다.")
        if len(set(ours)) == len(ours) and self.score(self.foes[0]["unit"]) and self.soldier["hp"] / max(1, self.foes[0]["damage"] - self.soldier["armor"]) < 40:
            bad(f"첫 병사가 약합니다. 첫 상대에게 {self.soldier['hp'] / max(1, self.foes[0]['damage'] - self.soldier['armor']):.0f}대 맞으면 죽습니다. "
                "40대는 버티게 체력을 올리세요. 때리는 힘은 약해도 됩니다.")

    # --- 자리 ---

    @staticmethod
    def box(at):
        """[가운데 x, y, 가로, 세로] 타일 → 픽셀 상자."""
        x, y, w, h = at
        return tuple(round(v * 32) for v in (x - w / 2, y - h / 2, x + w / 2, y + h / 2))

    def locations(self):
        """이름 → 픽셀 상자."""
        p, out = self.places, {}
        for key in ("prep", "yard", "fresh", "pickroom", "arena", "ring"):
            out[key] = self.box(p[key])
        out["pick"] = self.box([*p["pick"], 3, 3])
        for key in ("recruit", "heal"):
            out[key], out[key + "_talk"] = self.box([*p[key], 3, 2]), self.box([*p[key], 7, 6])
        for i, at in enumerate(p["classes"], 1):
            out[f"up{i}"], out[f"talk{i}"] = self.box([*at, 3, 2]), self.box([*at, 7, 6])
        for i, at in enumerate(p["fuse"], 1):
            out[f"fuse{i}"] = self.box([*at, 3, 2])
        (ax, ay), (bx, by) = p["fuse"]
        out["fuse_talk"] = self.box([(ax + bx) / 2, (ay + by) / 2, abs(ax - bx) + 7, abs(ay - by) + 6])
        for i, at in enumerate(p["foes"], 1):
            out[f"foe{i}"], out[f"look{i}"] = self.box([*at, 2, 1]), self.box([at[0], at[1], 5, 5])
        out["boss"], out["boss_look"] = self.box([*p["boss"], 2, 1]), self.box([*p["boss"], 6, 6])
        for i, at in enumerate(p["gates"], 1):
            out[f"gate{i}"] = self.box(at)
        for i, at in enumerate(p["boss_gates"], 1):
            out[f"bossgate{i}"] = self.box(at)
        for i in self.seats:
            out[f"stand{i}"] = self.box([*self.stand(i), 4, 4])
        for name, at in self.extra["locations"].items():
            out[name] = self.box(at)
        return out

    def stand(self, seat):
        """그 자리 사람의 병사가 서는 곳. ring 안에 둥글게 나눈다."""
        x, y, w, h = self.places["ring"]
        n = len(self.seats)
        if n == 1:
            return x, y
        a = 2 * math.pi * (seat - 1) / n - math.pi / 2
        return x + math.cos(a) * w / 4, y + math.sin(a) * h / 4

    def _check_places(self):
        bad, p, n = self.wrong.append, self.places, len(self.seats)
        number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
        shapes = {**{k: 4 for k in ("prep", "pickroom", "arena", "yard", "fresh", "ring")}, **{k: 2 for k in ("recruit", "heal", "pick", "boss")}}
        lists = {"classes": 2, "fuse": 2, "foes": 2, "gates": 4, "boss_gates": 4}
        for key, size in [*shapes.items(), *lists.items()]:
            rows = p.get(key) if key in lists else [p.get(key)]
            if not isinstance(rows, list) or not rows or any(not isinstance(v, list) or len(v) != size or not all(map(number, v)) for v in rows):
                form = "[x, y]" if size == 2 else "[x, y, 가로, 세로]"
                bad(f"places.{key} 는 {form} {'의 목록' if key in lists else '하나'}입니다: {p.get(key)}")
        if self.wrong:
            return
        if len(p["classes"]) != len(self.classes) or len(p["foes"]) != len(self.foes) or len(p["fuse"]) != 2 or len(p["boss_gates"]) != len(self.bosses):
            bad(f"자리 수가 다릅니다. places.classes {len(self.classes)}개, foes {len(self.foes)}개, fuse 2개, boss_gates {len(self.bosses)}개가 있어야 합니다.")
            return
        if not 2 <= len(p["gates"]) <= 6:
            bad("적이 나오는 문(places.gates)은 2~6개입니다.")
        boxes = self.locations()
        for name, (x0, y0, x1, y1) in boxes.items():
            if not (0 <= x0 < x1 <= self.width * 32 and 0 <= y0 < y1 <= self.height * 32):
                bad(f"{name} 자리가 맵 밖으로 나갑니다.")
        def cross(a, b):
            a, b = boxes[a], boxes[b]
            return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
        for a, b in (("prep", "arena"), ("prep", "pickroom"), ("pickroom", "arena")):
            if cross(a, b):
                bad(f"places.{a} 와 places.{b} 가 겹칩니다. 트리거가 어느 방의 유닛인지 가리지 못합니다.")
        shops = ["recruit_talk", "heal_talk", "fuse_talk"] + [f"talk{i}" for i in range(1, len(self.classes) + 1)]
        boards = [f"look{i}" for i in range(1, len(self.foes) + 1)] + ["boss_look"]
        for group in (shops + ["fresh"], boards + ["pick"]):
            for i, a in enumerate(group):
                for b in group[:i]:
                    if cross(a, b):
                        bad(f"{a} 와 {b} 가 겹칩니다. 비콘 사이를 벌리세요(가게 비콘은 가로 7, 세로 6칸, 상대 비콘은 가로 5, 세로 5칸을 씁니다).")
        inside = lambda a, b: boxes[b][0] <= boxes[a][0] and boxes[a][2] <= boxes[b][2] and boxes[b][1] <= boxes[a][1] and boxes[a][3] <= boxes[b][3]
        for names, room in ((shops + ["yard", "fresh"], "prep"), (boards + ["pick"], "pickroom"),
                            (["ring"] + [k for k in boxes if re.fullmatch(r"(?:gate|bossgate|stand)\d", k)], "arena")):
            for a in names:
                if not inside(a, room):
                    bad(f"{a} 가 places.{room} 상자 밖에 있습니다. 방의 상자를 넓히거나 자리를 옮기세요.")
        if any(cross("yard", s) for s in shops):
            bad("places.yard 가 가게 비콘 둘레와 겹칩니다. 되돌아온 병사가 비콘을 밟지 않게 비운 자리로 옮기세요.")
        if len(set(self.extra["locations"]) & (set(boxes) - set(self.extra["locations"]))):
            bad("더 얹은 로케이션 이름이 이미 쓰는 이름과 같습니다.")

    # --- 놓는 유닛 ---

    def units(self):
        """처음부터 놓는 유닛: (번호, x, y, 주인, 무적, 미네랄의 남은 양). 좌표는 픽셀이다. 표시 유닛은 모두 중립(12)이다."""
        p, out = self.places, []
        def put(unit, x, y, owner=12, safe=True, amount=0):
            out.append((self.ids[unit], round(x * 32), round(y * 32), owner, safe, amount))
        def shelf(line, x, y):
            """견본을 작은 것부터 몸이 안 겹치게 한 줄로 세우고, 값이 있으면 바로 뒤에 남은 양이 값과 같은 미네랄을 놓는다."""
            half = [max(max(self.stats[str(self.ids[t["unit"]])]["body"][:3:2]) / 32 + .35, bool(t.get("price"))) for t in line]
            at = round(x - sum(half) + half[0]) - half[0]
            for t, w in zip(line, half):
                put(t["unit"], at + w, y)
                if t.get("price"):
                    put(ORE, round(at + w), math.floor(y - 1.5) + .5, safe=False, amount=t["price"])
                at += 2 * w
        for i in self.seats:
            x, y = p["yard"][0] + (i - 1 - (len(self.seats) - 1) / 2) * .5, p["yard"][1]
            put("Start Location", x, y, i, False)
        put("Start Location", p["ring"][0], p["ring"][1], 8, False)
        for at in [p["recruit"], p["heal"], *p["classes"], *p["fuse"], *p["foes"], p["boss"]]:
            put(BEACON, *at)
        shelf([self.soldier], p["recruit"][0], p["recruit"][1] - 2.2)
        put(p.get("heal_unit", "Terran Medic"), p["heal"][0], p["heal"][1] - 2.2)
        for c, (x, y) in zip(self.classes, p["classes"]):
            shelf([*c["tiers"], {**c["fuse"], "price": 0}], x, y - 2.2)      # 합치는 값은 합치기 자리에서 보인다
        (ax, ay), (bx, by) = p["fuse"]            # 끝 단계 둘과 합친 하나를 세워 무엇을 하는 곳인지 보인다
        top, new = self.classes[0]["tiers"][-1]["unit"], self.classes[0]["fuse"]["unit"]
        put(top, ax, ay - 2.2)
        put(top, bx, by - 2.2)
        paid = [c["fuse"] for c in self.classes if c["fuse"].get("price")]
        if paid:                                 # 합치는 데 돈이 들면 무엇이 얼마인지 한 줄 뒤에 세운다
            shelf(paid, (ax + bx) / 2, min(ay, by) - 4.4)
        else:
            put(new, (ax + bx) / 2, min(ay, by) - 2.2)
        for x, y, _w, _h in p["gates"]:          # 상대가 나오는 문
            put(GATE, x, y)
        for f, (x, y) in zip(self.foes, p["foes"]):
            put(f["unit"], x, y - 1.5)
            for i in range(2):                  # 깃발은 남은 도전 횟수다. 싸울 때마다 하나씩 없앤다
                put(FLAG, x - .8 + 1.6 * i, y + 1.4)
        for i, b in enumerate(self.bosses):
            put(b["unit"], p["boss"][0] + (i - (len(self.bosses) - 1) / 2) * 2, p["boss"][1] - 2)
        spread = lambda size: [size / 2 + (i - (size // 14) / 2 + .5) * 14 for i in range(size // 14)]       # 시야는 맵 가운데를 기준으로 고르게 연다
        eyes = [(x, y) for x in spread(self.width) for y in spread(self.height)]
        for i in self.seats:
            for x, y in eyes:
                put("Map Revealer", x, y, i, False)
        for row in self.extra["units"]:          # [이름, x, y, 주인, 무적, 미네랄의 남은 양(빼도 됨)]
            put(*row)
        return out

    def shops(self):
        """돈을 받는 비콘 → 그 자리에서 보여야 하는 값들."""
        out = {"recruit": {self.soldier["price"]}, **{f"up{i}": {t["price"] for t in c["tiers"]} for i, c in enumerate(self.classes, 1)}}
        out.update(dict.fromkeys(("fuse1", "fuse2"), {c["fuse"].get("price", 0) for c in self.classes}))
        return {k: v - {0} for k, v in out.items() if v - {0}}

    def unseen(self, ores):
        """ores([(x, y, 남은 양)], 픽셀)로 값이 안 보이는 가게: [(비콘, 안 보이는 값들)]."""
        boxes, out, r = self.locations(), [], NEAR * 32
        for shop, prices in self.shops().items():
            x0, y0, x1, y1 = boxes[shop]
            lack = prices - {n for x, y, n in ores if x0 - r <= x <= x1 + r and y0 - r <= y <= y1 + r}
            if lack:
                out.append((shop, sorted(lack)))
        return out

    def _check_prices(self):
        """값을 보이는 미네랄이 비콘이나 비워 둘 자리를 막지 않는지."""
        boxes, ore, beacon = self.locations(), self.ids[ORE], self.ids[BEACON]
        ores = [(x - 32, y - 16, x + 32, y + 16) for u, x, y, *_ in self.units() if u == ore]
        solid = [("비콘", (x - 48, y - 32, x + 48, y + 32)) for u, x, y, *_ in self.units() if u == beacon] + [(k, boxes[k]) for k in ("yard", "fresh")]
        cross = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
        for i, a in enumerate(ores):
            for name, b in solid + [("다른 미네랄", b) for b in ores[:i]]:
                if cross(a, b):
                    self.wrong.append(f"값을 보이는 미네랄(타일 {a[0] / 32 + 1:g}, {a[1] / 32 + .5:g})이 {name} 자리와 겹칩니다. 가게 비콘의 위쪽을 4칸 넘게 비우고, "
                                      "단계가 셋인 갈래끼리는 가로로 9칸 넘게 벌리세요.")
        for shop, prices in self.unseen([(x, y, n) for u, x, y, _o, _s, n in self.units() if u == ore]):
            self.wrong.append(f"{shop} 비콘 둘레에 값이 안 보입니다: {', '.join(map(str, prices))}")

    # --- 글 ---

    def values(self):
        r = self.rules
        return {**{k: r[k] for k in ("time", "boss_time", "cap", "repeats", "boss_bonus", "prep_time", "repeat_pay")}, "foes": len(self.foes),
                "seats": len(self.seats), "bosses": ", ".join(b["name"] for b in self.bosses), "soldier": self.soldier["name"],
                "classes": len(self.classes), "picker": self.picker["name"]}

    def fill(self, text, **extra):
        values = {**self.values(), **extra}

        def one(m):
            if m[1] not in values:
                raise RecipeError(f"모르는 자리표시입니다: {{{m[1]}}} (쓸 수 있는 것: {', '.join(values)})")
            return str(values[m[1]])
        out = re.sub(r"\{(\w+)\}", one, text)
        if '"' in out:
            raise RecipeError("글에는 큰따옴표를 쓸 수 없습니다: " + out[:30])
        return out

    def _check_texts(self):
        bad = self.wrong.append
        given = set(self.texts) - {"briefing", "forces"}
        if given - set(TEXTS):
            bad(f"texts 에 모르는 칸이 있습니다: {', '.join(sorted(given - set(TEXTS)))}")
        general = set(self.values())
        for key, rule in TEXTS.items():
            if key.startswith("_"):
                continue
            text = self.texts.get(key, "")
            if not isinstance(text, str) or not text.strip():
                bad(f"texts.{key} 가 비었습니다. 이 글은 '{rule['when']}' 나옵니다.")
                continue
            must, marks = rule.get("must", []), re.findall(r"\{(\w+)\}", text)
            lack = [m for m in must if m not in marks]
            if lack:
                bad(f"texts.{key} 에 {', '.join('{' + m + '}' for m in lack)} 를 넣어 주세요. 이 글은 '{rule['when']}' 나옵니다.")
            strange = set(marks) - set(must) - set(rule.get("may", [])) - general
            if strange:
                bad(f"texts.{key} 에 쓸 수 없는 자리표시가 있습니다: {', '.join(sorted(strange))}")
            if len(re.sub(r"\\x..|\\n|\{\w+\}|[\x00-\x1f]", "", text)) > rule["max"]:
                bad(f"texts.{key} 가 깁니다. {rule['max']}자 안으로 줄여 주세요.")
            if '"' in text:
                bad(f"texts.{key} 에 큰따옴표를 쓸 수 없습니다.")
        if len(self.texts.get("forces", [])) != 2 or not 3 <= len(self.texts.get("briefing", [])) <= 8:
            bad("texts.forces 는 2개(사람, 상대), texts.briefing 은 3~8줄입니다.")
        names = [r.get("name", "") for r in [*self.rows(), *self.classes, self.picker]]
        tips = [r.get("tip", "") for r in [*self.foes, *self.classes]]
        if not all(isinstance(n, str) and n.strip() for n in names + tips):
            bad("이름(name)이나 설명(tip)이 빈 항목이 있습니다. 병사, 갈래, 상대, 보스, picker 의 name 과 갈래, 상대의 tip 을 모두 적어 주세요.")
            return
        same = [r["name"] for r in [*self.rows(), self.picker]]
        if len(set(same)) != len(same):
            bad(f"다른 유닛에 같은 이름을 붙였습니다: {', '.join(sorted({n for n in same if same.count(n) > 1}))}")
        if any(len(plain(t)) > 45 for t in tips):
            bad("tip 은 45자까지입니다.")
        for key, text in self.texts.items():
            typed = SECONDS.findall(plain(json.dumps(text, ensure_ascii=False)))
            if typed:
                bad(f"texts.{key} 에 시간을 숫자로 적었습니다({typed[0]}초). 시계와 어긋나지 않게 {{time}}초, {{boss_time}}초 로 적으세요.")
        every = [t for v in [*self.texts.values(), names, tips] for t in (v if isinstance(v, list) else [v])]
        if any(re.search(r"[\x00-\x09\x0b-\x1f]", t) for t in every):
            bad("색 코드를 글자 그대로 넣었습니다. JSON 에는 \\\\x03 처럼 역슬래시 두 개로 적으세요(파이썬으로 쓸 때도 마찬가지입니다).")
        said = {k: {c.lower() for c in re.findall(r"\\x([0-9a-fA-F]{2})", t)} for k, t in self.texts.items() if isinstance(t, str)}
        odd = sorted({c for v in said.values() for c in v} - {"02", "03", "04", "06", "07"})
        if odd:
            bad(f"쓰지 않는 색 코드가 있습니다: {', '.join(odd)}. 02 기본, 03 노랑, 04 흰색, 06 빨강, 07 초록만 씁니다.")
        lack = [word for code, word in (("03", "제목은 노랑(\\x03)"), ("07", "이기는 조건은 초록(\\x07)"), ("06", "지는 조건은 빨강(\\x06)"))
                if code not in said.get("objectives", ())]
        if lack:
            bad(f"임무 목표(texts.objectives)에 색이 모자랍니다: {', '.join(lack)}. 숫자와 이름은 흰색(\\x04)으로 적으세요.")
        shown = [k for k in TEXTS if k in said and k not in QUIET_TEXTS]
        dull = [k for k in shown if not said[k] & {"03", "06", "07"}]
        if len(dull) * 2 > len(shown):
            bad(f"노랑, 빨강, 초록으로 강조한 글이 {len(shown)}개 가운데 {len(shown) - len(dull)}개뿐입니다. 절반은 넘게, 눈에 띌 낱말 하나를 칠해 주세요: {', '.join(dull)}")
        whole = json.dumps([self.texts, names, tips], ensure_ascii=False)
        both = re.findall(r".{0,8}(?:을\(를\)|이\(가\)|은\(는\)|와\(과\)|\(으\)로).{0,4}", whole)
        if both:
            bad(f"조사를 둘 다 적은 글이 있습니다: {both[0]}. 받침에 맞춰 하나만 쓰거나 조사가 필요 없게 고치세요.")
