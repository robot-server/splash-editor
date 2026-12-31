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
from rules import CIV, HOST, KEEPER, LEFT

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

    def __init__(self, design: dict, units: dict, here, script: str | None = None):
        shop = ground.shop_of(design, units)
        self.design, self.shop = design, shop
        self.men = [f"Player {p}" for p in range(1, design["people"] + 1)]
        self.here = {f"Player {p}" for p in here}
        self.box = {k: list(v) for k, v in ground.boxes(design, shop).items()} | {"Anywhere": [0, 0, *design["map"]["size"]]}
        self.solid = {b["unit"] for b in shop} | {b["addon"] for b in shop if b["addon"]} | {"Terran Supply Depot", "Protoss Pylon"}
        self.units: list[list] = []
        for b in shop:
            self.units.append([KEEPER, b["unit"], b["x"] + b["w"] / 2, b["y"] + b["h"] / 2])
        for g in range(1, len(design["grounds"]) + 1):
            for p in range(1, design["people"] + 1):
                for side in ground.SIDES:
                    self.units.append([KEEPER, rules.MARK, *ground.start_spot(design, g, p, side)])
        for m in self.here:
            self.units.append([m, CIV, *design["hall"]["seats"]])
        self.deaths, self.score, self.ore = collections.Counter(), collections.Counter(), collections.Counter()
        self.clock, self.elapsed, self.passes, self.ended, self.said = 0, 0, 0, {}, []
        self.alive_turn: list = []
        self.triggers = []
        text = script if script is not None else rules.Script(design, units, shop).text()
        for block in re.split(r"^Trigger\(", text, flags=re.M)[1:]:
            owners = re.findall(r'"([^"]+)"', block.split("){", 1)[0])
            when, do = block.split("Conditions:", 1)[1].split("Actions:", 1)
            lines = lambda s: [split(x.strip().rstrip(";")) for x in s.split("\n") if x.strip().endswith(";")]
            acts = lines(do)
            if acts and acts[0][0] == "Wait":
                continue
            checks = lines(when)
            main = next((int(a[3]) for n, a in checks if n == "Deaths" and a[:2] == rules.slot("main") and a[2] == "Exactly"), None)
            self.triggers.append({"main": main, "owners": owners, "when": checks, "do": acts, "keep": ("Preserve Trigger", ()) in acts, "done": set()})
        self.lists = {who: [t for t in self.triggers if who in t["owners"]] for who in [*self.men, HOST]}

    # --- 값 읽기 ---

    def var(self, name: str, who: str | None = None) -> int:
        owner, unit = rules.slot(name, who)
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
        return kind == unit[1] or kind == "Any unit" or (kind == "Men" and not building and unit[1] != rules.MARK) or (kind == "Buildings" and building)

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
        if name == "Elapsed Time":
            return self.compare(self.elapsed, a[0], a[1])
        raise ValueError(f"모의가 모르는 조건: {name}")

    # --- 동작 ---

    def middle(self, at: str) -> tuple:
        l, t, r, b = self.box[at]
        return (l + r) / 2, (t + b) / 2

    def active(self, who: str) -> bool:
        """트리거가 값을 적고 유닛을 만들 수 있는 자리인가. P9~P12 와, 사람이 없거나 나간 자리는 게임이 무시한다."""
        return who in self.here or who in (KEEPER, HOST)

    def act(self, me: str, action: tuple) -> None:
        name, a = action
        who = lambda x: me if x == rules.ME else x
        if name in ("Set Deaths", "Set Score", "Set Resources", "Create Unit") and not self.active(who(a[0])):
            return
        if name == "Set Deaths":
            key = who(a[0]), a[1]
            self.deaths[key] = max(0, {"Set To": 0, "Add": self.deaths[key], "Subtract": self.deaths[key]}[a[2]] + (-1 if a[2] == "Subtract" else 1) * int(a[3]))
        elif name == "Set Score":
            key = who(a[0])
            self.score[key] = int(a[2]) if a[1] == "Set To" else self.score[key] + (-1 if a[1] == "Subtract" else 1) * int(a[2])
        elif name == "Set Resources":
            self.ore[who(a[0])] = int(a[2])
        elif name == "Create Unit":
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
            found = self.pick(who(a[0]), a[1], a[2])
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
                          "Modify Unit Hanger Count", "Leader Board Points", "Leaderboard Computer Players"):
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
            if u[0] == who and u[1] == CIV:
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
            seen[m] = [collections.Counter(u[1] for u in game.pick(who, "Men", where)) for who in (m, HOST)]
        boards = [seen[m] for m in game.men if m in game.here]
        if any(b != boards[0] for b in boards) or not all(boards[0]):
            wrong.append("사람마다 판이 다르거나 비었습니다")
        if any(any(v) for m, v in seen.items() if m not in game.here):
            wrong.append("빈자리에 유닛이 나왔습니다")
        if game.pick(HOST, "Men", "Anywhere") and sum(sum(v[1].values()) for v in seen.values()) != len(game.pick(HOST, "Men", "Anywhere")):
            wrong.append("경기장 밖에 적이 있습니다")
    if state in (rules.PICK, rules.JUDGE):
        for g in range(1, len(game.design["grounds"]) + 1):
            for p in range(1, len(game.men) + 1):
                if any(game.pick(who, "Men", ground.arena(g, p)) for who in (*game.men, HOST, KEEPER, LEFT)):
                    wrong.append("지난 판의 유닛이 남아 있습니다")
        if any(u[1] in game.solid and u[0] != KEEPER for u in game.units):
            wrong.append("공방이 돌아오지 않았습니다")
        if any(not game.pick(m, CIV, "seats") for m in game.here):
            wrong.append("시민이 자리에 없습니다")
    if wrong:
        raise Broken(f"{rules.STATES[state]}, 차례 {game.var('turns')}: " + ", ".join(dict.fromkeys(wrong)))


def drive(game: Game, plan, limit: int = 60000) -> Game:
    """각본(plan)대로 끝날 때까지 돌린다. plan(game, 사람, 상태) 이 상태에 막 들어섰을 때 사람마다 불린다."""
    last = None
    while game.passes < limit:
        now = (game.state(), game.var("turns"))
        if now != last:
            inspect(game)
            for who in sorted(game.here):
                plan(game, who, now[0])
            last = now
        game.step()
        if game.here <= set(game.ended):
            return game
    raise Stuck(f"{limit}바퀴를 돌아도 안 끝납니다 (상태 {rules.STATES[game.state()]}, 차례 {game.var('turns')})")


def script(design: dict, units: dict, passes, *, idle=(), leave=None):
    """보통 사람. passes(사람, 차례) 가 참이면 판을 깬다. idle 은 만들 차례에 아무것도 안 하는 사람, leave 는 {사람: (차례, 상태)}."""
    facts = units["units"]
    mine = next(u for u in design["roster"] if not facts[u].get("support") and facts[u]["from"] not in facts)
    foe = next(u for u in design["roster"] if facts[u]["foe"])

    def plan(game: Game, who: str, state: int) -> None:
        turn = game.var("turns")
        if leave and leave.get(who) and turn >= leave[who][0] and state == leave[who][1]:
            game.leave(who)
            return
        if state == rules.MAKE and game.var("my", who) and who not in idle:
            game.send(who, mine, "pad mine", 3)
            if not game.var("lone"):
                game.send(who, foe, "pad foe", 4)
            while game.pick(who, "Men", "pads"):         # 보낸 유닛이 다 들어갈 때까지
                game.step()
            game.civilian(who, "button start")
        if state == rules.FIGHT:
            game.results = getattr(game, "results", {})
            game.results.setdefault(turn, {})[who] = passes(who, turn) if turn not in game.results or who not in game.results[turn] else game.results[turn][who]
            loser = HOST if game.results[turn][who] else who
            game.units = [u for u in game.units if not (game.match(u, loser, "Men", game.field(who)))]
    return plan


def recount(game: Game) -> dict[str, int]:
    """각본의 결과만 보고 규칙대로 따로 센 목숨. 모든 사람이 끝까지 있었을 때만 쓴다."""
    many, lives = len(game.here) > 1, dict.fromkeys(sorted(game.here), game.design["rules"]["lives"])
    order, last = sorted(game.here), -1
    for turn in sorted(getattr(game, "results", {})):
        last = next(k % len(order) for k in range(last + 1, last + 1 + len(order)) if lives[order[k % len(order)]])
        got = game.results[turn]
        if not many or any(got[w] and lives[w] for w in order):
            lives = {w: max(0, n - (not got[w])) for w, n in lives.items()}
        else:
            lives[order[last]] -= 1
    return lives


def rehearse(design: dict, units: dict) -> list[str]:
    """꼭 끝나야 하는 경우들을 돌려 보고 어긋난 것을 돌려준다."""
    text = rules.Script(design, units, ground.shop_of(design, units)).text()
    bad, everyone = [], range(1, design["people"] + 1)
    rng = random.Random(3)
    cases = {
        "혼자서 다 깬다": ([1], lambda w, t: True, {}, lambda g: g.ended == {"Player 1": "Victory"}),
        "혼자서 다 못 깬다": ([1], lambda w, t: False, {}, lambda g: g.ended == {"Player 1": "Defeat"}),
        "혼자서 아무것도 안 한다": ([1], lambda w, t: True, {"idle": ("Player 1",)}, lambda g: g.ended == {"Player 1": "Defeat"}),
        "꽉 찬 방에서 한 명만 깬다": (everyone, lambda w, t: w == "Player 2", {}, lambda g: g.ended["Player 2"] == "Victory"
                            and list(g.ended.values()).count("Defeat") == design["people"] - 1),
        "모두 늘 깬다": (everyone, lambda w, t: True, {}, lambda g: set(g.ended.values()) == {"Draw"}),
        "아무도 못 깬다": (everyone, lambda w, t: False, {}, lambda g: len(g.ended) == design["people"] and "Victory" in g.ended.values()),
        "자리가 듬성듬성한 두 명": ((2, design["people"]), lambda w, t: w == "Player 2", {}, lambda g: g.ended["Player 2"] == "Victory"),
        "만들다가 나간다": ((1, 2), lambda w, t: True, {"leave": {"Player 1": (1, rules.MAKE)}}, lambda g: g.ended == {"Player 2": "Victory"}),
        "싸우다가 나간다": ((1, 2), lambda w, t: True, {"leave": {"Player 2": (2, rules.FIGHT)}}, lambda g: g.ended == {"Player 1": "Victory"}),
        "아무렇게나": (everyone, lambda w, t: rng.random() < .5, {}, lambda g: len(g.ended) == design["people"]),
    }
    for name, (here, passes, more, good) in cases.items():
        try:
            game = drive(Game(design, units, here, text), script(design, units, passes, **more))
        except (Stuck, Broken) as e:
            bad.append(f"{name}: {e}")
            continue
        if not good(game):
            bad.append(f"{name}: 끝이 다릅니다 {game.ended}")
        if not more and (lives := {w: game.score[w] for w in game.here}) != recount(game):
            bad.append(f"{name}: 목숨이 {lives} 인데 규칙대로 세면 {recount(game)} 입니다")
    return bad
