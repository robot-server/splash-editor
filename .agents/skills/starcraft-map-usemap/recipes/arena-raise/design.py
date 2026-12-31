"""설계 파일을 읽고, 놀이가 성립하지 않는 설계를 이유와 함께 거절한다."""
import copy
import json
import math
import os
import re

import scmap

HERE = os.path.dirname(os.path.realpath(__file__))
SIZES = (64, 96, 128, 192, 256)                # 표준 맵 크기
FLAG, ORE, NEAR = "Flag", "Mineral Field (Type 1)", 6           # 남은 도전 횟수, 값을 보이는 미네랄(남은 양이 값이다)과 비콘에서 떨어져도 되는 칸 수
STYLE = {"beacon": "Terran Beacon", "gate": "Protoss Beacon"}
QUIET_TEXTS = ("title", "description", "kills", "objectives")      # 강조한 글을 셀 때 빼는 것. 임무 목표는 따로 본다
SECONDS = re.compile(r"(\d+(?:\.\d+)?)\s*초")
LEVELS = {"쉬움": (.75, 1.0), "보통": (.45, .9), "어려움": (.2, .62), "아주 어려움": (.04, .35)}      # 설계한 인원이 잘 키웠을 때 이기는 비율의 띠
BEND = {"similar": "예시와 비슷해도 만든다", "reveal": "맵 전체를 처음부터 밝힌다", "repeats": "재도전을 상대 수의 절반 넘게 준다", "frail": "첫 병사가 금방 죽어도 된다",
        "mindless": "아무나 고르거나 쉬운 상대만 되풀이해도 이길 수 있다", "quick": "보스가 금방 끝나도 된다"}
# 칸 → (가장 작은 값, 가장 큰 값). 놀 수 없거나 게임이 못 받는 값만 막는다
RULES = {"time": (15, 400), "ready": (2, 10), "prep_time": (0, 600), "start_minerals": (0, 100000), "start_soldiers": (1, 6), "cap": (1, 16), "revives": (0, 9), "repeats": (0, 30)}
BOSS_RULES = {"boss_time": (60, 1200), "boss_bonus": (0, 1000000)}
SOFT = {"retries": 0, "chooser": "first", "share": "last_hit", "heal_price": 0, "boss_order": "together", "repeat_each": 1, "repeat_pay": 100, "scale": None, "needs": None}
SAID = {"retries": "모두 쓰러지면 바로 진다", "chooser": "가장 앞자리 한 명이 끝까지 고른다", "share": "마지막에 때린 사람이 돈을 받는다", "heal_price": "회복은 공짜다",
        "boss_order": "보스는 한꺼번에 나온다", "repeat_each": "한 상대와 다시 싸우는 것은 한 번까지다", "repeat_pay": "재도전도 한 마리 값을 그대로 준다", "needs": "상대를 모두 이겨야 한다"}
FIELDS = {
    "": "concept map seats rules soldier hire classes foes minions bosses boss_waves picker places texts tech decor bend",
    "map": "width height tileset base terrain race foe_race doodads", "soldier": "unit name price hp shields armor damage", "hire": "who price",
    "class": "name tip tiers fuse", "tier": "unit name price hp shields armor damage", "minion": "unit name hp shields armor damage", "boss": "unit name hp shields armor damage",
    "foe": "name tip unit hp shields armor damage count gap gates waves time goal reward bonus left fixed", "wave": "who count gap from to times gates",
    "picker": "unit name", "places": "prep yard fresh recruit heal heal_unit hire classes fuse pickroom pick foes boss arena ring gates boss_gates reveal style",
    "style": "beacon gate", "scale": "count foe_hp boss_hp boss_sets"}
STEPS = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

정할 것(차례대로):
  1. concept   어떤 투기장인지 한 문장과 플레이어가 계속 할 고민 두세 가지
  2. rules     몇 명(party)에게 얼마나 어렵게(difficulty) 몇 분짜리로(minutes) 만들지, 지면 어떻게 되는지, 누가 고르는지
  3. 끝맺음    보스 없이 몇을 이기면 끝(needs), 보스 하나, 여럿이 한꺼번에, 하나씩 차례로
  4. classes   어떻게 세지나: 갈래 1~4개, 단계 1~8, 둘을 합치기(있어도 없어도 된다)      5. soldier, hire  돈으로 사는 병사
  6. foes      상대마다 무엇이 어떻게 나오나(waves), 얼마나 버티나(time), 버티기인가 다 잡기인가(goal)
  7. map, places   크기, 타일셋, 지형을 그리는 파이썬 파일(붓으로, 네모 칸으로, 섞어서), 방과 비콘의 자리, 처음부터 밝힐 곳
  8. texts     맵에 나오는 글 전부
무엇을 보고 정하는지는 NOTES.md 의 "새 맵을 설계하는 순서" 에 있습니다. examples/ 는 보고 배우는 것이지 고쳐 쓰는 틀이 아닙니다."""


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


def number(v, low, high, whole=True):
    return isinstance(v, int if whole else (int, float)) and not isinstance(v, bool) and low <= v <= high


class Design:
    """설계 하나. 파일(또는 dict)과 설치본 유닛표를 받는다. notes 에는 거절할 일은 아니지만 알려 줄 것이 쌓인다."""

    def __init__(self, source, stats, folder=None, swaps=None, extra=None, extra_triggers=""):
        self.source = os.path.realpath(source) if isinstance(source, str) else None
        self.data = d = read_json(source) if isinstance(source, str) else copy.deepcopy(source)
        self.folder = folder or (os.path.dirname(self.source) if self.source else HERE)
        self.stats, self.ids, self.notes = stats, {s["name"]: int(i) for i, s in stats.items()}, []
        lack = [k for k in ("concept", "map", "seats", "rules", "soldier", "classes", "foes", "bosses", "picker", "places", "texts") if k not in d]
        if lack:
            raise RecipeError("설계에 빠진 항목이 있습니다: " + ", ".join(lack) + "\n\n" + STEPS)
        self.map, self.places, self.texts, self.bend = d["map"], d["places"], d["texts"], d.get("bend", {})
        self.rules = {**SOFT, **d["rules"]}
        self.soldier, self.classes, self.foes, self.bosses, self.picker = d["soldier"], d["classes"], d["foes"], d["bosses"], d["picker"]
        self.minions, self.hire, self.tech, self.decor = d.get("minions", []), d.get("hire", []), d.get("tech", []), d.get("decor", [])
        self.style = {**STYLE, **self.places.get("style", {})}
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

    @staticmethod
    def ladder(c):
        """갈래의 단계들. 앞은 돈으로 오르고, 합치기가 있으면 맨 뒤는 둘을 합쳐 만든 병사다."""
        return [*c["tiers"], *([c["fuse"]] if c.get("fuse") else [])]

    def fusing(self):
        return [c for c in self.classes if c.get("fuse")]

    def ours(self):
        return [self.soldier, *(t for c in self.classes for t in self.ladder(c))]

    def theirs(self):
        """상대 쪽 유닛 줄: 상대의 유닛, 곁다리(minions), 보스."""
        return [*(f for f in self.foes if "unit" in f), *self.minions, *self.bosses]

    def rows(self):
        """능력치를 정하는 모든 유닛."""
        return [*self.ours(), *self.theirs()]

    def named(self, name):
        return next(r for r in [*self.theirs(), *self.ours()] if r["name"] == name)

    def recruits(self):
        """돈으로 사는 병사: [(로케이션, 유닛 줄, 값)]. 첫 병사와 hire 에 적은 것이다."""
        return [("recruit", self.soldier, self.soldier["price"])] + [(f"hire{i}", self.named(h["who"]), h["price"]) for i, h in enumerate(self.hire, 1)]

    def parts(self, unit):
        """몸통과 포탑의 유닛 번호."""
        n = self.ids[unit]
        sub = self.stats[str(n)]["subunit1"]
        return [n] + ([sub] if sub != 228 else [])

    def guns(self, unit):
        return {self.stats[str(i)][k] for i in self.parts(unit) for k in ("ground_weapon", "air_weapon")} - {130}

    def gun(self, unit, kind="ground"):
        """땅(ground)이나 하늘(air)을 때리는 무기가 달린 유닛 줄. 없으면 None."""
        return next((self.stats[str(i)] for i in self.parts(unit) if self.stats[str(i)][kind + "_weapon"] != 130), None)

    def flies(self, unit):
        return self.stats[str(self.ids[unit])]["flyer"]

    def score(self, unit):
        """한 마리를 잡으면 게임이 주는 킬 점수."""
        return self.stats[str(self.ids[unit])]["destroy_score"]

    # --- 싸움의 차례 ---

    def clock(self, n):
        """n 번째 상대(0부터, 맨 뒤 다음은 보스)의 화면 시계."""
        return self.rules["boss_time"] if n == len(self.foes) else self.foes[n].get("time", self.rules["time"])

    def goal(self, n):
        return self.foes[n].get("goal", "hold")

    def waves(self, n):
        """n 번째 싸움에 나오는 것: [{row, count, gap, start, times, gates}]. 시간은 실제 초이고 start 는 준비 시간이 지난 뒤부터다."""
        boss = n == len(self.foes)
        f, end = {} if boss else self.foes[n], self.clock(n) * scmap.GAME_TIME_UNIT - self.rules["ready"]
        out = []
        for w in self.data.get("boss_waves", []) if boss else f.get("waves") or [f]:
            row = self.named(w["who"]) if "who" in w else f
            start, gap = w.get("from", 0), w.get("gap")
            times = w.get("times") or (1 if gap is None else max(1, math.ceil((min(end, w.get("to", end)) - start) / gap - 1e-6)))
            out.append({"row": row, "count": w.get("count", 1), "gap": gap or 1, "start": start, "times": times, "gates": w.get("gates", "all")})
        return out

    def lead(self, n):
        """표시로 세우고 값을 적는 유닛 줄. 자기 유닛이 없는 상대는 맨 먼저 적은 것이다."""
        return self.foes[n] if "unit" in self.foes[n] else self.waves(n)[0]["row"]

    def step(self, n):
        """그 싸움에 나오는 유닛들의 킬 점수의 최대공약수. 섞여 나와도 점수만 보고 돈을 줄 수 있게 이 단위로 센다."""
        return math.gcd(*(self.score(w["row"]["unit"]) for w in self.waves(n))) or 1

    def tries(self):
        """한 상대와 싸울 수 있는 횟수."""
        return 1 + (self.rules["repeat_each"] if self.rules["repeats"] else 0)

    def rate(self, n, turn=1):
        """킬 점수 한 단위의 값. turn 2 부터는 재도전이라 repeat_pay 만큼만 준다. 목록이면 되풀이할수록 바뀐다."""
        one = max(1, round(self.foes[n]["reward"] * self.step(n) / self.score(self.lead(n)["unit"])))
        if turn == 1:
            return one
        part = self.rules["repeat_pay"]
        return max(1, round(one * (part[min(turn - 2, len(part) - 1)] if isinstance(part, list) else part) / 100))

    def pay(self, n, turn=1, row=None):
        """한 마리 값. 섞여 나오는 유닛은 킬 점수에 비례한다."""
        return self.rate(n, turn) * self.score((row or self.lead(n))["unit"]) // self.step(n)

    def scaled(self, kind, heads):
        """사람 수에 따른 보정. 적지 않으면 없다: count 는 1벌, foe_hp 와 boss_hp 는 100%, boss_sets 는 1벌."""
        scale = self.rules["scale"] or {}
        if kind == "count":
            return heads if scale.get("count") else 1
        return scale[kind][heads - 1] if kind in scale else 1 if kind == "boss_sets" else 100

    def needs(self):
        """이 수만큼 이기면 보스가 열린다. 보스가 없으면 이긴다."""
        return self.rules["needs"] or len(self.foes)

    def split(self, n, gates):
        """n 마리를 문마다 나눈다."""
        return [n // len(gates) + (i < n % len(gates)) for i in range(len(gates))]

    # --- 검사 ---

    def _check(self):
        said = []
        for title, look in (("칸", self._check_fields), ("규칙", self._check_rules), ("싸움", self._check_fights), ("유닛", self._check_units), ("자리", self._check_places),
                            ("값", self._check_prices), ("글", self._check_texts)):
            self.wrong = []
            try:
                look()
            except RecipeError as e:
                self.wrong.append(str(e))
            except (KeyError, IndexError, TypeError, ValueError, AttributeError, StopIteration) as e:
                if not self.wrong and not said:
                    self.wrong.append(f"빠졌거나 꼴이 다른 칸이 있습니다: {type(e).__name__} {e}. NOTES.md 의 표와 견주어 보세요.")
            if self.wrong:
                said.append(f"[{title}]\n" + "\n".join("  - " + w for w in dict.fromkeys(self.wrong)))
        if said:
            raise RecipeError("설계를 고쳐야 합니다.\n" + "\n".join(said))

    def _check_fields(self):
        """모르는 칸은 조용히 버리지 않고 알려 준다."""
        def look(kind, row, name):
            odd = sorted(set(row) - set(FIELDS[kind].split()))
            if odd:
                self.wrong.append(f"{name} 에 모르는 칸이 있습니다: {', '.join(odd)}. 쓸 수 있는 것: {FIELDS[kind].replace(' ', ', ')}")
        d = self.data
        look("", d, "설계")
        for kind, row in (("map", self.map), ("soldier", self.soldier), ("picker", self.picker), ("places", self.places), ("style", self.places.get("style", {})),
                          ("scale", self.rules["scale"] or {})):
            look(kind, row, kind)
        for kind, rows in (("class", self.classes), ("tier", [t for c in self.classes for t in self.ladder(c)]), ("foe", self.foes), ("minion", self.minions), ("boss", self.bosses),
                           ("hire", self.hire), ("wave", [w for f in self.foes for w in f.get("waves", [])] + d.get("boss_waves", []))):
            for i, row in enumerate(rows, 1):
                look(kind, row, f"{kind} {row.get('name', i)}")
        known = set(RULES) | set(BOSS_RULES) | set(SOFT) | {"party", "difficulty", "minutes"}
        if set(d["rules"]) - known:
            self.wrong.append(f"rules 에 모르는 칸이 있습니다: {', '.join(sorted(set(d['rules']) - known))}. 쓸 수 있는 것: {', '.join(sorted(known))}")
        for key, why in self.bend.items():
            if key not in BEND or not isinstance(why, str) or len(why.strip()) < 2:
                self.wrong.append(f"bend.{key}: 풀 수 있는 것은 {', '.join(f'{k}({v})' for k, v in BEND.items())} 이고, 사용자가 한 말을 까닭으로 적습니다.")

    def _check_rules(self):
        bad, r, n = self.wrong.append, self.rules, len(self.seats)
        if self.width not in SIZES or self.height not in SIZES:
            bad(f"map 의 크기 {self.width}×{self.height} 는 표준이 아닙니다. 가로와 세로는 {', '.join(map(str, SIZES))} 가운데서 고르세요.")
        if not 1 <= n <= 6:
            bad("seats 는 1~6 입니다. 8번 자리는 컴퓨터가 씁니다.")
        for key, (low, high) in {**RULES, **(BOSS_RULES if self.bosses else {})}.items():
            if not number(r.get(key), low, high, key != "ready"):
                bad(f"rules.{key} 를 {low}~{high} 사이의 {'수' if key == 'ready' else '정수'}로 적으세요(지금 {r.get(key)}).")
        if not self.bosses and (set(BOSS_RULES) | {"boss_order"}) & set(self.data["rules"]):
            bad("보스가 없으면 rules 의 boss_time, boss_bonus, boss_order 를 지우세요.")
        if not number(r.get("party"), 1, n):
            bad(f"rules.party 에 난이도를 맞출 사람 수를 1~{n} 사이로 적으세요. 적의 수와 세기는 몇 명이 하든 같습니다.")
        if r.get("difficulty") not in LEVELS:
            bad(f"rules.difficulty 는 {', '.join(LEVELS)} 가운데서 고르세요.")
        span = r.get("minutes")
        if not isinstance(span, list) or len(span) != 2 or not all(number(v, 1, 180, False) for v in span) or span[0] > span[1]:
            bad("rules.minutes 에 바라는 한 판의 길이를 [가장 짧게, 가장 길게] 로 적으세요(분).")
        if 0 < r["prep_time"] < 30:
            bad("rules.prep_time 은 0(재촉 없음)이나 30 이상입니다. 짧으면 병사를 키우기 전에 싸움이 시작됩니다.")
        if not 3 <= len(self.foes) <= 15:
            bad(f"상대(foes)가 {len(self.foes)}개입니다. 고를 것이 있으려면 3개는 있어야 하고, 15개까지 놓을 수 있습니다.")
        for key, picks in (("chooser", ("first", "turns")), ("share", ("last_hit", "even")), ("boss_order", ("together", "in_turn"))):
            if r[key] not in picks:
                bad(f"rules.{key} 는 {', '.join(picks)} 가운데 하나입니다.")
        for key, low, high in (("retries", 0, 9), ("heal_price", 0, 100000), ("repeat_each", 1, 5)):
            if not number(r[key], low, high):
                bad(f"rules.{key} 는 {low}~{high} 사이의 정수입니다: {r[key]}")
        if r["needs"] is not None and not number(r["needs"], 1, len(self.foes)):
            bad(f"rules.needs 는 1~{len(self.foes)} 입니다.")
        if not all(number(p, 1, 200) for p in (r["repeat_pay"] if isinstance(r["repeat_pay"], list) and r["repeat_pay"] else [r["repeat_pay"]])):
            bad("rules.repeat_pay 는 재도전에서 한 마리 값의 % 입니다(1~200). 되풀이할수록 바꾸려면 [80, 50, 20] 처럼 적습니다.")
        if r["repeats"] > len(self.foes) // 2 and "repeats" not in self.bend:
            bad(f"rules.repeats 가 {r['repeats']} 입니다. 상대 수의 절반({len(self.foes) // 2})을 넘으면 쉬운 상대만 되풀이하는 것이 정답이 되기 쉽습니다. "
                "줄이거나, 사용자가 바란 것이면 그 말을 bend.repeats 에 적으세요.")
        scale = r["scale"] or {}
        for key in ("foe_hp", "boss_hp", "boss_sets"):
            v = scale.get(key)
            if key in scale and (not isinstance(v, list) or len(v) != n or not all(number(p, *((1, 4) if key == "boss_sets" else (5, 100))) for p in v)):
                bad(f"rules.scale.{key} 는 1명부터 {n}명까지의 {'벌 수(1~4)' if key == 'boss_sets' else '체력(%, 5~100)'} {n}개입니다: {v}")
        if scale:
            self.notes.append("사람 수에 따라 적을 바꾸는 보정(rules.scale)이 켜져 있습니다. 사용자가 바란 것이 아니면 지우세요.")
        if not 1 <= len(self.classes) <= 4:
            bad("갈래(classes)는 1~4개입니다.")
        for c in self.classes:
            if not 1 <= len(c["tiers"]) <= 8:
                bad(f"갈래 {c['name']}: 돈으로 오르는 단계(tiers)는 1~8개입니다. 합친 병사(fuse)는 따로 적습니다.")
        if len(self.bosses) > 3:
            bad("보스(bosses)는 0~3 입니다. 0 이면 상대를 needs 만큼 이겨서 끝납니다.")
        if self.data.get("boss_waves") and not self.bosses:
            bad("boss_waves 는 보스가 있을 때만 씁니다.")
        if len(self.hire) > 4:
            bad("hire 는 4개까지입니다.")
        silent = [k for k, said in SAID.items() if k not in self.data["rules"] and (self.bosses or k != "boss_order") and (r["repeats"] or not k.startswith("repeat_"))]
        if silent:
            self.notes.append("안 적어서 이렇게 정했습니다: " + "; ".join(f"{SAID[k]}(rules.{k})" for k in silent))

    def _check_fights(self):
        bad, gates = self.wrong.append, len(self.places["gates"])
        names = {r["name"] for r in self.theirs()}
        for n in range(len(self.foes) + bool(self.bosses)):
            boss = n == len(self.foes)
            f = {"name": "보스", "waves": self.data.get("boss_waves", [])} if boss else self.foes[n]
            if not boss:
                if not number(f.get("time", 60), *RULES["time"]) or f.get("goal", "hold") not in ("hold", "clear"):
                    bad(f"상대 {f['name']}: time 은 {RULES['time'][0]}~{RULES['time'][1]}, goal 은 hold(시계가 0이 될 때까지 버티기)나 clear(정한 수를 시간 안에 다 잡기)입니다.")
                if not number(f.get("reward"), 1, 100000) or not number(f.get("bonus"), 0, 1000000):
                    bad(f"상대 {f['name']}: reward 는 1 이상, bonus 는 0 이상의 정수입니다.")
                if "waves" in f and {"count", "gap", "gates"} & set(f):
                    bad(f"상대 {f['name']}: waves 를 적었으면 count, gap, gates 는 waves 안에만 적습니다.")
                if "unit" not in f and not f.get("waves"):
                    bad(f"상대 {f['name']}: unit 이 없으면 waves 에 무엇이 나오는지(who) 적으세요.")
                if not number(f.get("left", .5), .02, .98, False):
                    bad(f"상대 {f['name']}: left(이기고 남길 체력)는 0.02~0.98 입니다.")
            rows = f.get("waves", [f])
            if len(rows) > 4:
                bad(f"{f['name']}: waves 는 4개까지입니다.")
            for w in rows:
                at = w.get("gates", "all")
                if "who" in w and w["who"] not in names or "who" not in w and "unit" not in f:
                    bad(f"{f['name']}: waves 의 who 는 상대, minions, 보스의 name 입니다: {w.get('who')}. 쓸 수 있는 것: {', '.join(sorted(names))}")
                if not number(w.get("count", 1 if "who" in w or w is not f else None), 1, 60) or "gap" in w and not number(w["gap"], .5, 60, False):
                    bad(f"{f['name']}: count(한 번에 나오는 수)는 1~60, gap(나오는 간격, 초)은 0.5~60 입니다. gap 을 빼면 한 번만 나옵니다.")
                if at not in ("all", "turns") and not (isinstance(at, list) and at and all(number(g, 1, gates) for g in at)):
                    bad(f"{f['name']}: gates 는 all(모든 문에 나눠), turns(문 하나씩 돌아가며), [1, 3] 처럼 정한 문입니다. 문은 {gates}개입니다.")
                if "times" in w and (not number(w["times"], 1, 500) or "to" in w) or "times" in w and w["times"] > 1 and "gap" not in w:
                    bad(f"{f['name']}: times(몇 번 나오나)는 gap 과 함께 적고 to 와 함께 적지 않습니다.")
            if self.wrong:
                continue
            end = self.clock(n) * scmap.GAME_TIME_UNIT - self.rules["ready"]
            for w in self.waves(n):
                last = w["start"] + (w["times"] - 1) * w["gap"]
                if last >= end:
                    bad(f"{f['name']}: {w['row']['name']} 이 {last:.0f}초에도 나오게 되어 있는데 싸움은 {end:.0f}초(실제 시간)에 끝납니다. from, times, time 을 맞추세요.")
            if not boss and self.goal(n) == "clear" and any(not ({"times", "to"} & set(w)) and "gap" in w for w in f.get("waves") or [f]):
                bad(f"상대 {f['name']}: 다 잡기(clear)면 몇 번 나오는지 waves 의 times 나 to 로 적으세요. 안 그러면 시계가 끝날 때까지 나와서 다 잡을 수 없습니다.")

    def _check_units(self):
        bad, ours = self.wrong.append, [u["unit"] for u in self.ours()]
        blocked = {n: (b.get("roles", ["ours", "foe"]), b["why"]) for b in KNOW["blocked"] for n in b["names"]}
        for row in self.rows():
            u, side = row["unit"], "ours" if any(row is x for x in self.ours()) else "foe"
            if u not in self.ids:
                bad(f"{row.get('name')}: 모르는 유닛입니다: {u}")
                continue
            if u in blocked and side in blocked[u][0]:
                bad(f"{row['name']}: {u} 은 쓸 수 없습니다. {blocked[u][1]}.")
            elif self.flies(u) and side == "ours":
                bad(f"{row['name']}: {u} 은 하늘을 납니다. 내 병사가 날면 방을 넘어 다녀서 트리거가 어느 방인지 못 가립니다. 땅 유닛으로 바꾸세요.")
            elif not self.gun(u) or u not in KNOW["speeds"]:
                bad(f"{row['name']}: {u} 은 땅을 때리는 유닛이 아니거나 data/units.json 의 speeds 에 없습니다.")
            for key, low, high in (("hp", 1, 80000), ("damage", 1, 5000), ("armor", 0, 200), ("shields", 0, 20000)):
                if not number(row.get(key, 0 if key == "shields" else None), low, high):
                    bad(f"{row['name']}: {key} 는 {low}~{high} 사이의 정수입니다: {row.get(key)}")
        if self.wrong:
            return
        for n, f in enumerate(self.foes):
            for w in self.waves(n):
                if not self.score(w["row"]["unit"]):
                    bad(f"{f['name']}: {w['row']['unit']} 은 킬 점수가 0 이라 잡아도 돈이 안 들어옵니다.")
        used = [r["unit"] for r in self.rows()] + [self.picker["unit"]]
        twice = sorted({u for u in used if used.count(u) > 1})
        if twice:
            bad(f"한 유닛을 두 곳에 썼습니다: {', '.join(twice)}. 이름과 능력치는 종류마다 하나뿐입니다. 같은 유닛을 다른 상대에도 내보내려면 waves 의 who 로 부르세요.")
        if self.picker["unit"] not in self.ids or self.gun(self.picker["unit"]) or self.flies(self.picker["unit"]) or self.stats[str(self.ids[self.picker["unit"]])]["staredit_group"] & 128:
            bad(f"picker.unit 은 제자리에 가만히 있는 공격 못 하는 유닛이어야 합니다(기본 Terran Civilian): {self.picker['unit']}")
        damage = {}
        for row in self.rows():
            for g in self.guns(row["unit"]):
                who, value = damage.setdefault(g, (row["unit"], row["damage"]))
                if value != row["damage"]:
                    bad(f"{who} 와 {row['unit']} 는 무기가 같아서 한 값만 맵에 남습니다. 둘의 damage 를 같게 하거나 유닛을 바꾸세요.")
        mine = {r["name"] for r in self.ours()}
        for h in self.hire:
            if h["who"] not in mine:
                bad(f"hire 의 who 는 내 병사의 name 입니다: {h['who']}. 쓸 수 있는 것: {', '.join(sorted(mine))}")
        prices = [("새 병사", self.soldier["price"])] + [(t["name"], t["price"]) for c in self.classes for t in c["tiers"]] + [(h["who"], h["price"]) for h in self.hire]
        for name, p in prices + [(c["fuse"]["name"], c["fuse"].get("price", 0)) for c in self.fusing()]:
            if not number(p, 0, 1000000):
                bad(f"{name}: price 는 0 이상의 정수입니다: {p}")
        for t in self.tech:
            if t not in KNOW["tech"]:
                bad(f"tech 에 적을 수 있는 것은 {', '.join(KNOW['tech'])} 입니다: {t}")
        if self.tech:
            self.notes.append(f"기술({', '.join(self.tech)})은 모의가 모릅니다. 표보다 쉽게 느껴집니다.")
        if len(set(ours)) != len(ours):
            return
        first = [w["row"] for w in self.waves(0)]
        stand = min(self.soldier["hp"] / max(1, r["damage"] - self.soldier["armor"]) for r in first)
        if stand < 40 and "frail" not in self.bend:
            bad(f"첫 병사가 약합니다. 첫 상대에게 {stand:.0f}대 맞으면 죽습니다. 40대는 버티게 체력을 올리세요(때리는 힘은 약해도 됩니다). 사용자가 약하게 해 달라고 했으면 bend.frail 에 적으세요.")
        fliers = [r["name"] for r in self.theirs() if self.flies(r["unit"])]
        if fliers:
            blind = [c["name"] for c in self.classes if not any(self.gun(t["unit"], "air") for t in self.ladder(c))]
            if len(blind) == len(self.classes) and not self.gun(self.soldier["unit"], "air"):
                bad(f"하늘을 나는 상대({', '.join(fliers)})를 때릴 수 있는 병사가 하나도 없습니다.")
            elif blind:
                self.notes.append(f"하늘을 나는 상대({', '.join(fliers)})를 못 때리는 갈래: {', '.join(blind)}. tip 에 적어 주세요.")

    # --- 자리 ---

    @staticmethod
    def box(at):
        """[가운데 x, y, 가로, 세로] 타일 → 픽셀 상자."""
        x, y, w, h = at
        return tuple(round(v * 32) for v in (x - w / 2, y - h / 2, x + w / 2, y + h / 2))

    def stalls(self):
        """준비실의 비콘: [(로케이션, 다가가면 알리는 자리의 이름, 자리)]."""
        p = self.places
        return [("recruit", "recruit_talk", p["recruit"]), ("heal", "heal_talk", p["heal"])] + [(f"hire{i}", f"hire{i}_talk", at) for i, at in enumerate(p.get("hire", []), 1)] \
            + [(f"up{i}", f"talk{i}", at) for i, at in enumerate(p["classes"], 1)]

    def locations(self):
        """이름 → 픽셀 상자."""
        p, out = self.places, {}
        for key in ("prep", "yard", "fresh", "pickroom", "arena", "ring"):
            out[key] = self.box(p[key])
        out["pick"] = self.box([*p["pick"], 3, 3])
        for name, talk, at in self.stalls():
            out[name], out[talk] = self.box([*at, 3, 2]), self.box([*at, 7, 6])
        if self.fusing():
            for i, at in enumerate(p["fuse"], 1):
                out[f"fuse{i}"] = self.box([*at, 3, 2])
            (ax, ay), (bx, by) = p["fuse"]
            out["fuse_talk"] = self.box([(ax + bx) / 2, (ay + by) / 2, abs(ax - bx) + 7, abs(ay - by) + 6])
        for i, at in enumerate(p["foes"], 1):
            out[f"foe{i}"], out[f"look{i}"] = self.box([*at, 2, 1]), self.box([at[0], at[1], 5, 5])
        if self.bosses:
            out["boss"], out["boss_look"] = self.box([*p["boss"], 2, 1]), self.box([*p["boss"], 6, 6])
        for i, at in enumerate(p["gates"], 1):
            out[f"gate{i}"] = self.box(at)
        for i, at in enumerate(p.get("boss_gates", []) if self.bosses else [], 1):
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

    def eyes(self):
        """처음부터 밝힐 자리마다 리빌러를 놓을 곳(타일). places.reveal 은 로케이션 이름이나 [x, y] 의 목록이고, all 이면 맵 전체다."""
        want, boxes, out = self.places["reveal"], self.locations(), []
        for one in [[0, 0, self.width * 32, self.height * 32]] if want == "all" else [boxes[w] if isinstance(w, str) else self.box([*w, 1, 1]) for w in want]:
            x0, y0, x1, y1 = (v / 32 for v in one)
            across, down = (max(1, math.ceil(v / 14 - .3)) for v in (x1 - x0, y1 - y0))
            out += [(x0 + (i + .5) * (x1 - x0) / across, y0 + (j + .5) * (y1 - y0) / down) for i in range(across) for j in range(down)]
        return out

    def _check_places(self):
        bad, p, n = self.wrong.append, self.places, len(self.seats)
        shapes = {**{k: 4 for k in ("prep", "pickroom", "arena", "yard", "fresh", "ring")}, **{k: 2 for k in ("recruit", "heal", "pick", *(["boss"] if self.bosses else []))}}
        lists = {"classes": 2, "foes": 2, "gates": 4, **({"fuse": 2} if self.fusing() else {}), **({"boss_gates": 4} if self.bosses else {}), **({"hire": 2} if self.hire else {})}
        for key, size in [*shapes.items(), *lists.items()]:
            rows = p.get(key) if key in lists else [p.get(key)]
            if not isinstance(rows, list) or not rows or any(not isinstance(v, list) or len(v) != size or not all(number(k, -999, 999, False) for k in v) for v in rows):
                form = "[x, y]" if size == 2 else "[x, y, 가로, 세로]"
                bad(f"places.{key} 는 {form} {'의 목록' if key in lists else '하나'}입니다: {p.get(key)}")
        spare = [k for k, use in (("fuse", self.fusing()), ("boss", self.bosses), ("boss_gates", self.bosses), ("hire", self.hire)) if k in p and not use]
        if spare:
            bad(f"쓰지 않는 자리를 지우세요: places.{', places.'.join(spare)}")
        if self.wrong:
            return
        for key, want in (("classes", len(self.classes)), ("foes", len(self.foes)), ("fuse", 2 if self.fusing() else 0), ("boss_gates", len(self.bosses)), ("hire", len(self.hire))):
            if len(p.get(key, [])) != want:
                bad(f"자리 수가 다릅니다. places.{key} 는 {want}개여야 합니다(지금 {len(p.get(key, []))}개).")
        if not 1 <= len(p["gates"]) <= 8:
            bad("적이 나오는 문(places.gates)은 1~8개입니다.")
        if self.wrong:
            return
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
        shops = [talk for _n, talk, _at in self.stalls()] + (["fuse_talk"] if self.fusing() else [])
        boards = [f"look{i}" for i in range(1, len(self.foes) + 1)] + (["boss_look"] if self.bosses else [])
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
        want = p.get("reveal")
        if want == "all":
            if "reveal" not in self.bend:
                bad("맵 전체를 밝히는 것(reveal: all)은 꼭 다 보여야 하는 놀이일 때만 합니다. 밝힐 방이나 자리만 적거나, 까닭을 bend.reveal 에 적으세요.")
        elif not isinstance(want, list) or any(w not in boxes if isinstance(w, str) else not (isinstance(w, list) and len(w) == 2) for w in want):
            bad("places.reveal 에 처음부터 밝힐 곳을 적으세요. 방(prep, pickroom, arena)이나 로케이션 이름, [x, y] 의 목록입니다. 나머지는 유닛이 가 봐야 보입니다.")
        elif not any(w == "pickroom" or isinstance(w, str) and w.startswith("look") for w in want):
            self.notes.append("상대 고르는 방을 안 밝혔습니다. 고르는 사람만 상대를 볼 수 있습니다(reveal 에 pickroom).")
        for key in ("beacon", "gate"):
            if self.style[key] not in self.ids or not 106 <= self.ids[self.style[key]] < 202:
                bad(f"places.style.{key} 는 비콘이나 건물 유닛의 영문 이름입니다: {self.style[key]}")

    # --- 놓는 유닛 ---

    def units(self):
        """처음부터 놓는 유닛: (번호, x, y, 주인, 무적, 미네랄의 남은 양). 좌표는 픽셀이다. 표시 유닛은 모두 중립(12)이다."""
        p, out = self.places, []
        def put(unit, x, y, owner=12, safe=True, amount=0):
            out.append((self.ids[unit], round(x * 32), round(y * 32), owner, safe, amount))
        def shelf(line, x, y):
            """견본을 작은 것부터 몸이 안 겹치게 세우고, 값이 있으면 바로 뒤에 남은 양이 값과 같은 미네랄을 놓는다. 넷이 넘으면 뒤에 한 줄 더 세운다."""
            for k in range(0, len(line), 4):
                row = line[k:k + 4]
                half = [max(max(self.stats[str(self.ids[t["unit"]])]["body"][:3:2]) / 32 + .35, bool(t.get("price"))) for t in row]
                at = round(x - sum(half) + half[0]) - half[0]
                for t, w in zip(row, half):
                    put(t["unit"], at + w, y)
                    if t.get("price"):
                        put(ORE, round(at + w), math.floor(y - 1.5) + .5, safe=False, amount=t["price"])
                    at += 2 * w
                y -= 3
        for i in self.seats:
            put("Start Location", p["yard"][0] + (i - 1 - (len(self.seats) - 1) / 2) * .5, p["yard"][1], i, False)
        put("Start Location", p["ring"][0], p["ring"][1], 8, False)
        for at in [*(at for _n, _t, at in self.stalls()), *(p["fuse"] if self.fusing() else []), *p["foes"], *([p["boss"]] if self.bosses else [])]:
            put(self.style["beacon"], *at)
        for (_name, row, price), at in zip(self.recruits(), [p["recruit"], *p.get("hire", [])]):
            shelf([{**row, "price": price}], at[0], at[1] - 2.2)
        shelf([{"unit": p.get("heal_unit", "Terran Medic"), "price": self.rules["heal_price"]}], p["heal"][0], p["heal"][1] - 2.2)
        for c, (x, y) in zip(self.classes, p["classes"]):
            shelf([*c["tiers"], *([{**c["fuse"], "price": 0}] if c.get("fuse") else [])], x, y - 2.2)      # 합치는 값은 합치기 자리에서 보인다
        if self.fusing():                        # 끝 단계 둘과 합친 하나를 세워 무엇을 하는 곳인지 보인다
            (ax, ay), (bx, by), c = *p["fuse"], self.fusing()[0]
            put(c["tiers"][-1]["unit"], ax, ay - 2.2)
            put(c["tiers"][-1]["unit"], bx, by - 2.2)
            paid = [c["fuse"] for c in self.fusing() if c["fuse"].get("price")]
            if paid:                             # 합치는 데 돈이 들면 무엇이 얼마인지 한 줄 뒤에 세운다
                shelf(paid, (ax + bx) / 2, min(ay, by) - 4.4)
            else:
                put(c["fuse"]["unit"], (ax + bx) / 2, min(ay, by) - 2.2)
        for x, y, _w, _h in p["gates"]:          # 상대가 나오는 문
            put(self.style["gate"], x, y)
        for n, (x, y) in enumerate(p["foes"]):
            put(self.lead(n)["unit"], x, y - 1.5)
            for i in range(self.tries()):        # 깃발은 남은 도전 횟수다. 이길 때마다 하나씩 없앤다
                put(FLAG, x + (i - (self.tries() - 1) / 2) * min(1.6, 4 / self.tries()), y + 1.4)
        for i, b in enumerate(self.bosses):
            put(b["unit"], p["boss"][0] + (i - (len(self.bosses) - 1) / 2) * 2, p["boss"][1] - 2)
        for i in self.seats:
            for x, y in self.eyes():
                put("Map Revealer", x, y, i, False)
        for row in [*([*r[:3], 12, True] for r in self.decor), *self.extra["units"]]:       # [이름, x, y, 주인, 무적, 미네랄의 남은 양(빼도 됨)]
            if row[0] not in self.ids:
                raise RecipeError(f"decor 나 얹은 유닛에 모르는 이름이 있습니다: {row[0]}")
            put(*row)
        return out

    def shops(self):
        """돈을 받는 비콘 → 그 자리에서 보여야 하는 값들."""
        out = {**{name: {price} for name, _row, price in self.recruits()}, "heal": {self.rules["heal_price"]}, **{f"up{i}": {t["price"] for t in c["tiers"]} for i, c in enumerate(self.classes, 1)}}
        if self.fusing():
            out.update(dict.fromkeys(("fuse1", "fuse2"), {c["fuse"].get("price", 0) for c in self.fusing()}))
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
        boxes, ore, beacon = self.locations(), self.ids[ORE], self.ids[self.style["beacon"]]
        ores = [(x - 32, y - 16, x + 32, y + 16) for u, x, y, *_ in self.units() if u == ore]
        solid = [("비콘", (x - 48, y - 32, x + 48, y + 32)) for u, x, y, *_ in self.units() if u == beacon] + [(k, boxes[k]) for k in ("yard", "fresh")]
        cross = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
        for i, a in enumerate(ores):
            for name, b in solid + [("다른 미네랄", b) for b in ores[:i]]:
                if cross(a, b):
                    self.wrong.append(f"값을 보이는 미네랄(타일 {a[0] / 32 + 1:g}, {a[1] / 32 + .5:g})이 {name} 자리와 겹칩니다. 가게 비콘의 위쪽을 4칸(단계가 다섯 넘으면 7칸) 넘게 비우고, "
                                      "단계가 셋인 갈래끼리는 가로로 9칸 넘게 벌리세요.")
        for shop, prices in self.unseen([(x, y, n) for u, x, y, _o, _s, n in self.units() if u == ore]):
            self.wrong.append(f"{shop} 비콘 둘레에 값이 안 보입니다: {', '.join(map(str, prices))}")

    # --- 글 ---

    def values(self):
        r = self.rules
        return {**{k: r[k] for k in ("time", "cap", "repeats", "prep_time", "retries", "heal_price", "party")}, "boss_time": r.get("boss_time", 0), "boss_bonus": r.get("boss_bonus", 0),
                "needs": self.needs(), "foes": len(self.foes), "seats": len(self.seats), "bosses": ", ".join(b["name"] for b in self.bosses), "soldier": self.soldier["name"],
                "classes": len(self.classes), "picker": self.picker["name"]}

    def shown(self, rule):
        """이 설계에서 나올 수 있는 글인지."""
        r = self.rules
        return {"boss": bool(self.bosses), "in_turn": len(self.bosses) > 1 and r["boss_order"] == "in_turn", "no_boss": not self.bosses, "fuse": bool(self.fusing()),
                "no_fuse": len(self.fusing()) < len(self.classes), "repeats": r["repeats"] > 0, "retries": r["retries"] > 0, "auto": r["prep_time"] > 0, "revives": r["revives"] > 0,
                "hold": any(self.goal(n) == "hold" for n in range(len(self.foes))), "clear": any(self.goal(n) == "clear" for n in range(len(self.foes))), None: True}[rule.get("if")]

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
            if not self.shown(rule):
                if text:
                    self.notes.append(f"texts.{key} 는 이 설계에서 안 나옵니다. 지워도 됩니다.")
                continue
            if not isinstance(text, str) or not text.strip():
                if not rule.get("blank"):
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
            self.notes.append(f"노랑, 빨강, 초록으로 강조한 글이 {len(shown)}개 가운데 {len(shown) - len(dull)}개뿐입니다. 절반은 넘게, 눈에 띌 낱말 하나를 칠해 주세요: {', '.join(dull)}")
        whole = json.dumps([self.texts, names, tips], ensure_ascii=False)
        both = re.findall(r".{0,8}(?:을\(를\)|이\(가\)|은\(는\)|와\(과\)|\(으\)로).{0,4}", whole)
        if both:
            bad(f"조사를 둘 다 적은 글이 있습니다: {both[0]}. 받침에 맞춰 하나만 쓰거나 조사가 필요 없게 고치세요.")
