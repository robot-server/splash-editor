"""트리거 글을 그대로 읽어 돌려 보는 모의. 싸움은 흉내 내지 않고, 누가 깨고 누가 못 깨는지는 각본이 정한다.

보는 것: 판이 모두에게 똑같이 차려지는지, 목숨이 맞게 줄어드는지, 나간 사람과 빈자리가 있어도 멈추지 않는지,
누구도 어쩌지 못하는 상태에 갇히지 않고 반드시 끝나는지. 게임에서 확인한 것은 아니다.
"""
from __future__ import annotations

import collections
import functools
import random
import re

import ground
import rules
import unit_facts
from rules import HOST, KEEPER, LEFT

NUMBER = re.compile(r"^-?\d+$")


@functools.lru_cache(maxsize=None)
def split(line: str) -> tuple:
    name, rest = re.match(r'([^(]+)\((.*)\)$', line, re.S).groups()
    parts = [a or b for a, b in re.findall(r'"((?:[^"\\]|\\.)*)"|([^,"]+)', rest)]
    return name.strip(), tuple(p.strip() for p in parts if p.strip())


class Stuck(RuntimeError):
    """각본대로 했는데 놀이가 끝나지 않는다."""


class Broken(RuntimeError):
    """규칙이 틀린 상태가 됐다."""


class Game:
    """유닛은 (주인, 종류, x, y) 로만 다룬다. 로케이션은 진짜 네모를 쓴다."""

    def __init__(self, design: dict, facts: dict, units: dict, here, script: str | None = None):
        shop = ground.shop_of(design, facts, units["size"])
        self.slots, self.facts, self.switches, self.rng = rules.slots(design), facts, collections.Counter(), random.Random(5)
        self.design, self.shop = design, shop
        self.civ, self.mark = design["hall"]["picker"], design["hall"]["signs"].get("start_spot", rules.MARK)
        self.men = [f"Player {p}" for p in range(1, design["people"] + 1)]
        self.here = {f"Player {p}" for p in here}
        self.box = {k: list(v) for k, v in ground.boxes(design, facts, shop).items()} | {"Anywhere": [0, 0, *design["map"]["size"]]}
        self.solid = {b["unit"] for b in shop} | {b["addon"] for b in shop if b["addon"]} | {"Terran Supply Depot", "Protoss Pylon", design["goals"].get("raze", {}).get("unit")}
        self.units: list[list] = []
        for b in shop:
            self.units.append([KEEPER, b["unit"], b["x"] + b["w"] / 2, b["y"] + b["h"] / 2])
        for g in range(1, len(design["grounds"]) + 1):
            for p in range(1, design["people"] + 1):
                for side in ground.sides_of(design):
                    self.units.append([KEEPER, self.mark, *ground.start_spot(design, g, p, side)])
        for m in self.here:
            self.units.append([m, self.civ, *design["hall"]["seats"]])
        self.deaths, self.score, self.ore = collections.Counter(), collections.Counter(), collections.Counter()
        self.clock, self.elapsed, self.passes, self.ended, self.said = 0, 0, 0, {}, []
        self.alive_turn: list = []
        self.triggers = []
        text = script if script is not None else rules.Script(design, facts, shop).text()
        for block in re.split(r"^Trigger\(", text, flags=re.M)[1:]:
            owners = re.findall(r'"([^"]+)"', block.split("){", 1)[0])
            when, do = block.split("Conditions:", 1)[1].split("Actions:", 1)
            lines = lambda s: [split(x.strip().rstrip(";")) for x in s.split("\n") if x.strip().endswith(";")]
            acts = lines(do)
            if acts and acts[0][0] == "Wait":
                continue
            checks = lines(when)
            main = next((int(a[3]) for n, a in checks if n == "Deaths" and a[:2] == self.slots["main"] and a[2] == "Exactly"), None)
            self.triggers.append({"main": main, "owners": owners, "when": checks, "do": acts, "keep": ("Preserve Trigger", ()) in acts, "done": set()})
        self.lists = {who: [t for t in self.triggers if who in t["owners"]] for who in [*self.men, HOST]}

    # --- 값 읽기 ---

    def var(self, name: str, who: str | None = None) -> int:
        owner, unit = self.slots[f"{name} {who[-1]}" if who else name]
        return self.deaths[owner, unit]

    def state(self) -> int:
        return self.var("main")

    def inside(self, unit: list, at: str) -> bool:
        l, t, r, b = self.box[at]
        return l <= unit[2] <= r and t <= unit[3] <= b

    def match(self, unit: list, who: str, kind: str, at: str) -> bool:
        if unit[0] != who or not self.inside(unit, at):
            return False
        building = unit[1] in self.solid
        return kind == unit[1] or kind == "Any unit" or (kind == "Men" and not building and unit[1] != self.mark) or (kind == "Buildings" and building)

    def pick(self, who: str, kind: str, at: str) -> list:
        return [u for u in self.units if self.match(u, who, kind, at)]

    @staticmethod
    def compare(value: int, how: str, n: str) -> bool:
        return {"At least": value >= int(n), "At most": value <= int(n), "Exactly": value == int(n)}[how]

    def true(self, me: str, cond: tuple) -> bool:
        name, a = cond
        who = lambda x: me if x == rules.ME else x
        if name == "Always":
            return True
        if name == "Deaths":
            return self.compare(self.deaths[who(a[0]), a[1]], a[2], a[3])
        if name == "Score":
            return self.compare(self.score[who(a[0])], a[2], a[3])
        if name == "Bring":
            return self.compare(len(self.pick(who(a[0]), a[1], a[2])), a[3], a[4])
        if name == "Countdown Timer":
            return self.compare(self.clock, a[0], a[1])
        if name == "Accumulate":
            return self.compare(self.ore[who(a[0])], a[1], a[2])
        if name == "Switch":
            return bool(self.switches[a[0]]) == (a[1] == "set")
        if name == "Elapsed Time":
            return self.compare(self.elapsed, a[0], a[1])
        raise ValueError(f"모의가 모르는 조건: {name}")

    # --- 동작 ---

    def middle(self, at: str) -> tuple:
        l, t, r, b = self.box[at]
        return (l + r) / 2, (t + b) / 2

    def stands(self, kind: str, x: float, y: float) -> bool:
        """게임이 이 자리에 건물을 세워 주는가. 컴퓨터는 사람의 시야를 받고 사람은 공방이 늘 보이므로, 모두 보고 있는 땅이라고 본다.

        크립·파일런이 필요한 건물은 안 서고, 땅 유닛이나 다른 건물(비콘도)이 한 칸이라도 걸치면 안 선다(OpenBW can_place_building)."""
        row = unit_facts.table()[kind]
        if row["flags"] & (0x20000 | 0x80000) and kind not in self.solid - {self.design["goals"].get("raze", {}).get("unit")}:
            return False
        box = lambda w, h, x, y: (int(x - w / 2), int(y - h / 2), int(x - w / 2) + w, int(y - h / 2) + h)
        l, t, r, b = box(row["place_w"], row["place_h"], x, y)
        for _, other, i, j in self.units:
            it = unit_facts.table()[other]
            if it["flyer"]:
                continue
            p, q, m, n = box(it["place_w"], it["place_h"], i, j) if unit_facts.building(other) else (i - .2, j - .2, i + .2, j + .2)
            if l < m and p < r and t < n and q < b:
                return False
        return True

    def active(self, who: str) -> bool:
        """트리거가 값을 적고 유닛을 만들 수 있는 자리인가. P9~P12 와, 사람이 없거나 나간 자리는 게임이 무시한다."""
        return who in self.here or who == HOST

    def act(self, me: str, action: tuple) -> None:
        name, a = action
        who = lambda x: me if x == rules.ME else x
        if name in ("Set Deaths", "Set Score", "Set Resources", "Create Unit", "Remove Unit At Location", "Kill Unit At Location", "Move Unit") and not self.active(who(a[0])):
            return                                       # P12 것은 Give Units 로 넘겨줄 수만 있다
        if name == "Set Deaths":
            key = who(a[0]), a[1]
            self.deaths[key] = max(0, {"Set To": 0, "Add": self.deaths[key], "Subtract": self.deaths[key]}[a[2]] + (-1 if a[2] == "Subtract" else 1) * int(a[3]))
        elif name == "Set Score":
            key = who(a[0])
            self.score[key] = int(a[2]) if a[1] == "Set To" else self.score[key] + (-1 if a[1] == "Subtract" else 1) * int(a[2])
        elif name == "Set Resources":
            n = int(a[2])
            self.ore[who(a[0])] = n if a[1] == "Set To" else max(0, self.ore[who(a[0])] - n)
        elif name == "Set Switch":
            self.switches[a[0]] = self.rng.random() < .5
        elif name == "Create Unit":
            if unit_facts.building(a[1]) and not self.stands(a[1], *self.middle(a[3])):
                return
            self.units += [[who(a[0]), a[1], *self.middle(a[3])] for _ in range(int(a[2]))]
        elif name in ("Remove Unit At Location", "Kill Unit At Location"):
            hit = self.pick(who(a[0]), a[1], a[3])
            gone = {id(u) for u in (hit if a[2] == "All" else hit[:int(a[2])])}
            self.units = [u for u in self.units if id(u) not in gone]
        elif name == "Move Unit":
            for u in self.pick(who(a[0]), a[1], a[3])[:None if a[2] == "All" else int(a[2])]:
                u[2:] = self.middle(a[4])
        elif name == "Give Units to Player":
            for u in self.pick(who(a[0]), a[2], a[4]):
                u[0] = who(a[1])
        elif name == "Move Location":
            found = self.pick(who(a[0]), a[1], a[2]) if self.active(who(a[0])) else []
            x, y = (found[0][2], found[0][3]) if found else self.middle(a[2])
            l, t, r, b = self.box[a[3]]
            self.box[a[3]] = [x - (r - l) / 2, y - (b - t) / 2, x + (r - l) / 2, y + (b - t) / 2]
        elif name == "Set Countdown Timer":
            self.clock = int(a[1])
        elif name == "Display Text Message":
            self.said.append((me, a[1]))
        elif name in ("Victory", "Defeat", "Draw"):
            self.ended.setdefault(me, name)
        elif name not in ("Preserve Trigger", "Center View", "Set Alliance Status", "Set Mission Objectives", "Modify Unit Energy", "Order",
                          "Modify Unit Hanger Count", "Play WAV", "Run AI Script", "Leader Board Points", "Leaderboard Computer Players"):
            raise ValueError(f"모의가 모르는 동작: {name}")

    def leave(self, who: str) -> None:
        """게임에서 나간다. 유닛은 P12 것으로 남는다."""
        self.here.discard(who)
        for u in self.units:
            if u[0] == who:
                u[0] = LEFT

    def step(self) -> None:
        for me in [m for m in self.men if m in self.here] + [HOST]:
            for t in self.lists[me]:
                if t["main"] is not None and t["main"] != self.state():
                    continue
                if (t["keep"] or me not in t["done"]) and all(self.true(me, c) for c in t["when"]):
                    t["done"].add(me)
                    for a in t["do"]:
                        self.act(me, a)
        self.passes += 1
        if self.passes % 6 == 0:                         # 한 바퀴는 시계보다 훨씬 빠르다
            self.clock, self.elapsed = max(0, self.clock - 1), self.elapsed + 1

    # --- 사람이 하는 일 ---

    def civilian(self, who: str, at: str) -> None:
        for u in self.units:
            if u[0] == who and u[1] == self.civ:
                u[2:] = self.middle(at)

    def send(self, who: str, unit: str, pad: str, n: int = 1) -> None:
        self.units += [[who, unit, *self.middle(pad)] for _ in range(n)]

    def field(self, who: str) -> str:
        return ground.arena(self.var("ground"), int(who[-1]))


def inspect(game: Game) -> None:
    """상태가 바뀔 때마다 보는 것: 모두에게 같은 판이 차려졌나, 빈자리에 유닛이 없나, 다음 차례 전에 다 치웠나."""
    state, wrong = game.state(), []
    if state == rules.READY:
        g, seen = game.var("ground"), {}
        for p, m in enumerate(game.men, 1):
            where = ground.arena(g, p)
            seen[m] = [collections.Counter(u[1] for u in game.pick(who, "Any unit", where)) for who in (m, HOST)]
        boards = [seen[m] for m in game.men if m in game.here]
        later = game.var("pour")                         # 나누어 오는 판에서는 싸움이 시작돼야 적이 나온다
        want = sum(game.var(f"f{n}") for n in range(len(game.facts))) if later else 0
        if any(b != boards[0] for b in boards) or not boards[0][0] or not (boards[0][1] or want):
            wrong.append("사람마다 판이 다르거나 비었습니다")
        if any(any(v) for m, v in seen.items() if m not in game.here):
            wrong.append("빈자리에 유닛이 나왔습니다")
        if sum(sum(v[1].values()) for v in seen.values()) != len(game.pick(HOST, "Any unit", "Anywhere")):
            wrong.append("경기장 밖에 적이 있습니다")
    if state in (rules.PICK, rules.JUDGE):
        for g in range(1, len(game.design["grounds"]) + 1):
            for p in range(1, len(game.men) + 1):
                if any(game.pick(who, "Men", ground.arena(g, p)) for who in (*game.men, HOST, LEFT)):
                    wrong.append("지난 판의 유닛이 남아 있습니다")
        if any(game.pick(HOST, "Any unit", ground.arena(g, p)) for g in range(1, len(game.design["grounds"]) + 1) for p in range(1, len(game.men) + 1)):
            wrong.append("부술 건물이 남아 있습니다")
        if any(u[1] in game.solid and u[0] != KEEPER for u in game.units):
            wrong.append("공방이 돌아오지 않았습니다")
        if any(not game.pick(m, game.civ, "seats") for m in game.here):
            wrong.append("시민이 자리에 없습니다")
    if wrong:
        raise Broken(f"{rules.STATES[state]}, 차례 {game.var('turns')}: " + ", ".join(dict.fromkeys(wrong)))


def drive(game: Game, plan, limit: int = 60000) -> Game:
    """각본(plan)대로 끝날 때까지 돌린다. plan(game, 사람, 상태) 이 상태에 막 들어섰을 때 사람마다 불린다."""
    last, game.makers = None, {}
    while game.passes < limit:
        now = (game.state(), game.var("turns"))
        if now != last:
            inspect(game)
            if now[0] == rules.MAKE:
                game.makers[now[1]] = f"Player {game.var('maker')}"
            for who in sorted(game.here):
                plan(game, who, now[0])
            last = now
        if game.state() == rules.FIGHT:
            battle(game)
        game.step()
        if game.here <= set(game.ended):
            return game
    raise Stuck(f"{limit}바퀴를 돌아도 안 끝납니다 (상태 {rules.STATES[game.state()]}, 차례 {game.var('turns')})")


def script(game: Game, passes, *, idle=(), leave=None, choose=None):
    """보통 사람. passes(사람, 차례) 가 참이면 판을 깬다. idle 은 만들 차례에 아무것도 안 하는 사람, leave 는 {사람: (차례, 상태)}.

    choose(차례) 는 (목표 번호, 행동 번호, 맵 번호) 만큼 비콘을 밟게 한다. 깨는 방법은 목표마다 다르다.
    """
    d, facts = game.design, game.facts
    pick = lambda side: next(u for u, e in d["roster"].items() if e["side"] in ("both", side) and not facts[u].get("support")
                             and not facts[u].get("flyer") and facts[u]["from"] not in facts)
    mine, foe = pick("mine"), pick("foe")
    game.results, places = {}, d["hall"]["buttons"]

    def press(who: str, name: str) -> None:
        game.civilian(who, f"button {name}")
        game.step()

    def build(who: str, turn: int) -> None:
        if not game.var("fixed"):
            for name, times in zip(("goal", "order", "ground"), choose(turn) if choose else (0, 0, 0)):
                for _ in range(times if name in places else 0):
                    press(who, name)
            if "hold" in d["goals"] and "guard" in d["orders"] and (game.var("goal"), game.var("order")) == (list(d["goals"]).index("hold"), list(d["orders"]).index("guard")):
                press(who, "order")
            game.send(who, foe, "pad foe", 2)
        game.send(who, mine, "pad mine", 2)
        for _ in range(12):
            game.step()
        press(who, "start")

    def plan(game: Game, who: str, state: int) -> None:
        turn = game.var("turns")
        if leave and leave.get(who) and turn >= leave[who][0] and state == leave[who][1]:
            game.leave(who)
        elif state == rules.MAKE and game.var("my", who) and who not in idle:
            build(who, turn)
        elif state == rules.FIGHT:
            game.results.setdefault(turn, {}).setdefault(who, passes(who, turn))
    return plan


def battle(game: Game) -> None:
    """싸우는 동안 각본대로: 깰 사람은 목표를 이루고, 못 깰 사람은 전멸한다."""
    goal, turn = list(game.design["goals"])[game.var("goal")], game.var("turns")
    for who, wins in game.results.get(turn, {}).items():
        if who not in game.here or game.var("done", who):
            continue
        field, gone = game.field(who), None
        if not wins:
            gone = who
        elif goal in ("kill", "hold", "raze"):
            gone = HOST
        else:                                            # 적의 시작 자리까지 걸어간다
            spot = ground.start(game.var("ground"), int(who[-1]), ground.SIDES[1 - game.var("flip")])
            for u in game.pick(who, "Men", field)[:1]:
                u[2:] = game.middle(spot)
        if gone:
            game.units = [u for u in game.units if not game.match(u, gone, "Any unit", field)]


def recount(game: Game) -> dict[str, int]:
    """각본의 결과만 보고 규칙대로 따로 센 점수. 모든 사람이 끝까지 있었을 때만 쓴다."""
    r, order = game.design["rules"], sorted(game.here)
    win, pay, solo = r["win"], r["score"], game.var("fixed")
    have = dict.fromkeys(order, game.design["solo"]["lives"] if solo else win["start"])
    by_life = win["by"] == "lives"
    for turn in sorted(game.results):
        got, maker = game.results[turn], game.makers.get(turn)
        if solo:
            have = {w: max(0, n - (not got[w])) for w, n in have.items()}
            continue
        live = [w for w in order if have[w] or not by_life]
        lost, some = sum(not got[w] for w in live), any(got[w] for w in live)
        for w in live:
            if got[w]:
                n = have[w] + (pay["per_fail"] * lost if w == maker else 0)
                n = max(0, n + (pay["all_clear"] if w == maker and not lost and len(order) > 1 and pay["all_clear"] else pay["clear"]))
            else:
                n = max(0, have[w] + (pay["fail"] if some else pay["nobody"] if w == maker else pay["nobody_rest"]))
            have[w] = n
    return have


def rehearse(design: dict, facts: dict, units: dict) -> list[str]:
    """꼭 끝나야 하는 경우들을 돌려 보고 어긋난 것을 돌려준다. 설계가 고른 목표와 적의 행동을 돌아가며 쓴다."""
    text = rules.Script(design, facts, ground.shop_of(design, facts, units["size"])).text()
    bad, n, rng = [], design["people"], random.Random(3)
    everyone, lives, solo = range(1, n + 1), design["rules"]["win"]["by"] == "lives", "solo" in design
    top = lambda g: [w for w in g.here if g.score[w] == max(g.score[x] for x in g.here)]
    # 끝난 뒤의 승패가 점수와 맞는가
    fair = lambda g: all(g.ended[w] == ("Victory" if top(g) == [w] and g.score[w] else "Draw" if w in top(g) else "Defeat") for w in g.here)
    every = lambda turn: ((turn - 1) % len(design["goals"]), (turn - 1) // len(design["goals"]) % len(design["orders"]), turn % len(design["grounds"]))
    cases = {
        "혼자서 다 깬다": ([1], lambda w, t: True, {}, lambda g: g.ended == {"Player 1": "Victory"} or not solo),
        "혼자서 다 못 깬다": ([1], lambda w, t: False, {}, lambda g: g.ended == {"Player 1": "Defeat"} or not solo and not lives),
        "혼자서 아무것도 안 한다": ([n], lambda w, t: True, {"idle": (f"Player {n}",)}, lambda g: len(g.ended) == 1),
    }
    if n > 1:
        cases |= {
            "꽉 찬 방에서 한 명만 깬다": (everyone, lambda w, t: w == "Player 2", {}, lambda g: fair(g) and g.ended["Player 2"] != "Defeat"),
            "모두 늘 깬다": (everyone, lambda w, t: True, {}, fair),
            "아무도 못 깬다": (everyone, lambda w, t: False, {}, fair),
            "자리가 듬성듬성한 두 명": ((max(1, n - 2), n), lambda w, t: w == f"Player {n}", {}, fair),
            "만들다가 나간다": ((1, 2), lambda w, t: True, {"leave": {"Player 1": (1, rules.MAKE)}}, lambda g: g.ended == {"Player 2": "Victory"}),
            "싸우다가 나간다": ((1, 2), lambda w, t: True, {"leave": {"Player 2": (1, rules.FIGHT)}}, lambda g: g.ended == {"Player 1": "Victory"}),
            "아무렇게나": (everyone, lambda w, t: rng.random() < .5, {}, fair),
        }
    for name, (here, passes, more, good) in cases.items():
        game = Game(design, facts, units, here, text)
        try:
            drive(game, script(game, passes, choose=every, **more))
        except (Stuck, Broken) as e:
            bad.append(f"{name}: {e}")
            continue
        if not good(game):
            bad.append(f"{name}: 끝이 다릅니다 {game.ended} {dict(game.score)}")
        if not more and (have := {w: game.score[w] for w in game.here}) != recount(game):
            bad.append(f"{name}: 점수가 {have} 인데 규칙대로 세면 {recount(game)} 입니다")
    return bad
