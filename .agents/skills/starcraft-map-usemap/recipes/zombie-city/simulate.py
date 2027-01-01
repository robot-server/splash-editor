"""만들어진 트리거 글을 그대로 읽어 바퀴마다 돌려 본다. 진행, 승패, 좀비가 되고 돌아오는 것, 나간 사람, 글이 도배되지 않는지를 본다.

    python3 simulate.py 설계.json [사람 수]

게임이 무시하는 일은 여기서도 무시한다(P9~P12, 빈 자리, 나갔거나 진 사람의 죽음 수 적기. P9~P12 의 유닛 만들고 지우기). ignored 에 남는다.
지형과 총질은 없다. 유닛은 곧장 걷고, 적을 잡는 일은 play 의 각본이 대신한다. 난이도는 balance.py 가 본다.
"""
from __future__ import annotations

import math
import random
import re

import rules

COMPARE = {"Exactly": lambda a, b: a == b, "At least": lambda a, b: a >= b, "At most": lambda a, b: a <= b}
LINE = re.compile(r"^\t([A-Z][A-Za-z ]+?)\((.*)\);$", re.M)
QUIET = {"Center View", "Play WAV", "Wait", "Set Mission Objectives", "Preserve Trigger", "Run AI Script", "Modify Unit Hanger Count",
         "Leaderboard Computer Players", "Leader Board Kills"}
STEP = 2 * 4 / 32                            # 한 바퀴에 걷는 타일


def split_args(text):
    return [p.strip().strip('"') for p in re.findall(r'"(?:\\.|[^"\\])*"|[^,\s][^,"]*', text)]


def parse(text):
    out = []
    for block in re.findall(r"^Trigger\(.*?^\}", text, re.M | re.S):
        conds, acts = block.split("\nActions:\n")
        acts = [(k, split_args(a)) for k, a in LINE.findall(acts)]
        out.append({"who": re.findall(r'"([^"]+)"', block[:block.index("{")]), "keep": ("Preserve Trigger", []) in acts,
                    "if": [(k, split_args(a)) for k, a in LINE.findall(conds)], "do": [a for a in acts if a[0] not in QUIET]})
    return out


class Unit:
    __slots__ = ("owner", "kind", "x", "y", "safe", "goal", "hp")

    def __init__(self, owner, kind, x, y, safe=False):
        self.owner, self.kind, self.x, self.y, self.safe, self.goal, self.hp = owner, kind, x, y, safe, None, 100


class World:
    """boxes 는 recipe.locations, fixed 는 recipe.fixed_units 가 준 것. 좌표는 타일이다. people 은 게임에 있는 사람 번호."""

    def __init__(self, text, boxes, fixed, buildings, people=(1,), seed=0, machines=(rules.ARMY, rules.HORDE), slots=None):
        self.rng, self.people = random.Random(seed), [f"Player {p}" for p in people]
        self.machines = machines
        self.triggers, self.shelf, self.slots = {}, {}, slots or rules.VARS
        stage, phase = self.slots["stage"], self.slots["phase"]
        for t in parse(text):
            key = [None, None]
            for k, a in t["if"]:
                if k == "Deaths" and a[0] == rules.HORDE and a[2] == "Exactly" and a[1] in (stage, phase):
                    key[a[1] == phase] = int(a[3])
            for p in t["who"]:
                if p in self.people or p in self.machines:
                    self.triggers.setdefault(p, []).append([t, True, tuple(key)])
        self.boxes = {k: list(v) for k, v in boxes.items()}
        self.buildings, self.deaths, self.killed, self.switch = set(buildings), {}, {}, {}
        self.units = [Unit(f"Player {o}", n, x / 32, y / 32, s) for n, x, y, o, s in fixed]
        self.ally, self.clock, self.t = {}, 0, 0
        self.ended, self.said, self.trail, self.made = {}, [], [], {}
        self.ignored, self.pings = [], []

    def var(self, name):
        return self.deaths.get((rules.HORDE, self.slots[name]), 0)

    def mine(self, p, name):
        return self.deaths.get((f"Player {p}", rules.MINE[name]), 0)

    def inside(self, u, where):
        if where == "Anywhere":
            return True
        x, y, a, b = self.boxes[where]
        return x - .4 <= u.x <= x + a + .4 and y - .4 <= u.y <= y + b + .4

    def find(self, who, kind, where="Anywhere"):
        men = kind == "Men"
        return [u for u in self.units if u.owner == who and (men and u.kind not in self.buildings or kind == u.kind or kind == "Any unit") and self.inside(u, where)]

    def die(self, u, by=None):
        self.units.remove(u)
        self.deaths[u.owner, u.kind] = self.deaths.get((u.owner, u.kind), 0) + 1
        if by:
            for k in (u.kind, "Men"):
                self.killed[by, k] = self.killed.get((by, k), 0) + 1

    def leave(self, p):
        """사람이 나간다. 유닛은 중립으로 남고 그 사람의 트리거는 더 안 돈다."""
        name = f"Player {p}"
        self.people.remove(name)
        for u in self.units:
            if u.owner == name:
                u.owner = "Player 12"

    def seated(self, who) -> bool:
        """게임이 살아 있다고 보는 자리인가. 앉아 있고 아직 안 끝난 사람과 컴퓨터뿐이다."""
        return who in self.machines or who in self.people and who not in self.ended

    def test(self, me, kind, a):
        if kind == "Always":
            return True
        if kind == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        if kind == "Countdown Timer":
            return COMPARE[a[0]](self.clock, int(a[1]))
        who = me if a[0] == rules.ME else a[0]
        if kind == "Deaths":
            return COMPARE[a[2]](self.deaths.get((who, a[1]), 0), int(a[3]))
        if kind == "Kill":
            return COMPARE[a[2]](self.killed.get((who, a[1]), 0), int(a[3]))
        if kind == "Command":
            return COMPARE[a[2]](len(self.find(who, a[1])), int(a[3]))
        if kind == "Bring":
            return COMPARE[a[3]](len(self.find(who, a[1], a[2])), int(a[4]))
        raise ValueError(f"모르는 조건 {kind}")

    def middle(self, where):
        x, y, a, b = self.boxes[where]
        return x + a / 2, y + b / 2

    def act(self, me, kind, a):
        if kind == "Set Switch":
            self.switch[a[0]] = a[1] == "set"
        elif kind == "Set Countdown Timer":
            self.clock = int(a[1])
        elif kind in ("Victory", "Defeat"):
            self.ended[me] = kind
        elif kind == "Display Text Message":
            self.said.append((self.t, me, a[1]))
        elif kind == "Minimap Ping":
            self.pings.append((self.t, me, a[0]))
        else:
            who = me if a[0] == rules.ME else a[0]
            if (kind == "Set Deaths" and not self.seated(who)
                    or kind.split(" ")[0] in ("Create", "Kill", "Remove") and who in ("Player 9", "Player 10", "Player 11", "Player 12")):
                self.ignored.append((self.t, me, kind, a))
            elif kind == "Set Deaths":
                old = self.deaths.get((who, a[1]), 0)
                self.deaths[who, a[1]] = int(a[3]) if a[2] == "Set To" else max(0, old - int(a[3])) if a[2] == "Subtract" else old + int(a[3])
            elif kind == "Set Alliance Status":
                for p in [f"Player {i}" for i in range(1, 8)] if who == "Force 1" else [who]:
                    self.ally[me, p] = a[1] != "Enemy"
            elif kind == "Create Unit":
                x, y = self.middle(a[3])
                self.units += [Unit(who, a[1], x + self.rng.uniform(-1, 1), y + self.rng.uniform(-1, 1)) for _ in range(int(a[2]))]
                self.made[who, a[1]] = self.made.get((who, a[1]), 0) + int(a[2])
            elif kind in ("Kill Unit", "Remove Unit", "Kill Unit At Location", "Remove Unit At Location"):
                spot, n = (a[3], a[2]) if "Location" in kind else ("Anywhere", "All")
                for u in self.find(who, a[1], spot)[:None if n == "All" else int(n)]:
                    self.die(u) if kind[0] == "K" else self.units.remove(u)
            elif kind == "Give Units to Player":
                to = me if a[1] == rules.ME else a[1]
                for u in self.find(who, a[2], a[4])[:None if a[3] == "All" else int(a[3])]:
                    u.owner = to
            elif kind == "Move Location":
                spot = self.find(who, a[1], a[2])
                x, y, w, h = self.boxes[a[3]]
                cx, cy = (spot[0].x, spot[0].y) if spot else (64, 64)      # 유닛이 없으면 맵 한가운데로 튄다
                self.boxes[a[3]][:2] = cx - w / 2, cy - h / 2
            elif kind == "Set Invincibility":
                for u in self.find(who, a[1], a[2]):
                    u.safe = a[3] == "enabled"
            elif kind == "Modify Unit Hit Points":
                for u in self.find(who, a[1], a[4]):
                    u.hp = int(a[2])
            elif kind == "Order":
                goal = self.middle(a[3])
                for u in self.find(who, a[1], a[2]):
                    u.goal = goal
            else:
                raise ValueError(f"모르는 동작 {kind}")

    def step(self):
        self.t += 1
        if self.t % rules.CLOCK == 0 and self.clock:
            self.clock -= 1
        for u in self.units:
            if u.goal and u.kind not in self.buildings:
                q = math.dist((u.x, u.y), u.goal)
                if q > .6:
                    u.x, u.y = u.x + (u.goal[0] - u.x) * min(1, STEP / q), u.y + (u.goal[1] - u.y) * min(1, STEP / q)
        for who in [*self.people, *self.machines]:
            if who in self.ended:
                continue
            here = (self.var("stage"), self.var("phase"))
            for item in self.triggers.get(who, []):
                t, live, key = item
                if not live or key[0] is not None and key[0] != here[0] or key[1] is not None and key[1] != here[1]:
                    continue
                if all(self.test(who, k, a) for k, a in t["if"]):
                    item[1] = t["keep"]
                    for k, a in t["do"]:
                        self.act(who, k, a)


def world(d, people=(1,), extra="", seed=0) -> World:
    import cast
    import recipe
    text = rules.Rules(d, recipe.Say(d)).build(extra)
    solid = set(rules.MARKS.values()) | {d["units"][k] for k in ("wall", "find", "kit", "barrel") if k in d["units"]}
    solid |= {t[0] for s in d["sections"] for t in s["targets"]} | {s["guard"]["unit"] for s in d["sections"] if "guard" in s} | set(cast.ITEMS)
    return World(text, recipe.locations(d), recipe.fixed_units(d), solid, people, seed, (rules.ARMY, rules.HORDE) if rules.helper(d) else (rules.HORDE,), rules.slots(d))


def ours(w, d, p):
    """그 사람이 움직이는 군인이나 차."""
    kinds = {h["unit"] for h in d["heroes"]} | {d["units"].get("vehicle"), rules.chooser(d)}
    return next((x for x in w.units if x.owner == p and x.kind in kinds), None)


def scout(w, d):
    """사람마다 할 일을 한다. 군인을 고르고, 구역의 할 일을 하고, 할 일이 없으면 부대 곁에 선다. 가까운 적을 잡는다."""
    n, phase = w.var("stage"), w.var("phase")
    me = {p: ours(w, d, p) for p in w.people}
    if d["crew"] == "pick" and phase == rules.INTRO:
        for i, p in enumerate(w.people):
            if me[p] and me[p].kind == rules.chooser(d):
                me[p].goal = w.middle(f"pad{i % len(d['pick']['pads'])}")
        return
    if not n or n > len(d["sections"]) or phase not in (rules.MOVE, rules.FIGHT, rules.DONE):
        return
    s, hq = d["sections"][n - 1], w.middle("hq")
    fighting = phase == rules.FIGHT
    marks = [m for m in w.find(rules.keeper(d, d["units"]["find"]), d["units"]["find"]) if any(w.inside(m, f"s{n} find{i}") for i in range(len(s["finds"])))] if s["finds"] and fighting else []
    walls = [x for i, t in enumerate(s["targets"]) for x in w.find(rules.HORDE, t[0], f"s{n} target{i}")] if fighting else []
    fork = next((f for f in d["options"]["forks"] if f["section"] == s["id"]), None)
    army = rules.helper(d) and any(u.owner == rules.ARMY and u.kind not in w.buildings for u in w.units)
    for i, p in enumerate(w.people):
        x = me[p]
        if not x:
            continue
        todo = marks or walls
        if fork and w.var("way") == 0 and phase == rules.MOVE:
            x.goal = tuple(fork["ways"]["a"]["sign"])
        elif todo:
            x.goal = (todo[i % len(todo)].x, todo[i % len(todo)].y)
        elif s["kind"] == "run" or not army:
            x.goal = w.middle(f"s{n} stop")
        elif "cargo" in s:
            x.goal = w.middle("cargo")
        else:
            x.goal = (hq[0] + 1, hq[1])
        for b in walls:
            if not b.safe and math.dist((x.x, x.y), (b.x, b.y)) < 4 and w.rng.random() < .02 and b in w.units:
                w.die(b, p)
    bosses = {d["foes"][b["foe"]] for b in s["bosses"]}
    spots = [hq] + [(x.x, x.y) for x in me.values() if x]
    for x in [x for x in w.units if x.owner == rules.HORDE and x.kind not in w.buildings]:
        if w.people and w.rng.random() < .12 and min(math.dist((x.x, x.y), q) for q in spots) < 7 and (x.kind not in bosses or w.var("beat") > 300):
            w.die(x, w.rng.choice(w.people))


def play(w, d, move=scout, limit=30000):
    """끝까지 돌린다. 바퀴마다 move(w, d) 를 부른다. 구역과 단계가 바뀐 때를 trail 에 적는다."""
    while w.people and len([p for p in w.people if p in w.ended]) < len(w.people) and w.t < limit:
        move(w, d)
        w.step()
        now = (w.var("stage"), w.var("phase"))
        if not w.trail or w.trail[-1][1:] != now:
            w.trail.append((w.t, *now))
    return w


def dead_end(d) -> list[str]:
    """맨 뒷자리에 혼자 앉아도 끝까지 이어지는지. 막히면 어느 구역인지 낸다."""
    w = play(world(d, (d["players"],)), d, limit=16000)
    if w.ignored:
        return [f"게임이 무시하는 자리에 값을 적습니다: {w.ignored[0][2:]}"]
    if list(w.ended.values()) == ["Victory"]:
        return []
    where = d["sections"][w.var("stage") - 1]["id"] if w.var("stage") else "시작"
    return [f"sections[{where}]: {d['players']}번 자리에 혼자 앉으면 여기서 진행이 멈추거나 집니다(단계 {w.var('phase')}, 까닭 {w.var('why')}). 끝나는 조건을 채울 수 있는지 보세요"]


def main():
    import sys

    import recipe
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    d, n = recipe.form.expand(recipe.form.load(sys.argv[1])), int(sys.argv[2]) if len(sys.argv) > 2 else 1
    w = play(world(d, range(1, n + 1)), d)
    names = {v: k for k, v in vars(rules).items() if k in ("INTRO", "MOVE", "FIGHT", "DONE", "WON", "LOST")}
    print(f"{n}명: {w.ended or '안 끝남'}  트리거 {len(parse(rules.Rules(d, recipe.Say(d)).build()))}개  무시된 것 {len(w.ignored)}개")
    for t, stage, phase in w.trail:
        print(f"  {t * rules.TICK:6.1f}초  구역 {stage}  {names.get(phase, phase)}")
    print(f"  1번에게 나온 글 {len([m for m in w.said if m[1] == 'Player 1'])}개")


if __name__ == "__main__":
    main()
