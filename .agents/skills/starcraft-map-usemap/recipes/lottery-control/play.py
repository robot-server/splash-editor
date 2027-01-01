"""저장한 맵의 트리거 글을 그대로 돌려 한 판의 흐름을 따라가 본다. test_recipe.py 가 쓴다.

싸움은 없다. 단계마다 이기는지 지는지는 부르는 쪽이 정하고, 유닛은 "어느 로케이션에 있나" 만 안다. 게임처럼 사람
P1 부터 P8 까지, 저마다 위에서 아래로 트리거를 돌린다.
"""
from __future__ import annotations

import collections
import functools
import random
import re

import fight

CYCLE = 31 / 23.8                               # 트리거가 한 바퀴 도는 초


@functools.lru_cache(maxsize=1)
def never() -> set[str]:
    """트리거로 만들어도 안 나오는 유닛."""
    return {u for u, row in fight.dat().items() if not row["staredit_avail"] & 2}


def inside(spot: str, where: str) -> bool:
    """spot 이 where 안인가. "arena 2" 는 "start 2", "foe 2-1", "gate 2-1" 을 덮는다."""
    if where == "Anywhere" or spot == where:
        return True
    kind, _, k = where.partition(" ")
    return kind == "arena" and spot.partition(" ")[0] in ("start", "foe", "gate") and spot.partition(" ")[2].split("-")[0] == k


DO_NOTHING = {"Display Text Message", "Play WAV", "Minimap Ping", "Center View", "Set Mission Objectives", "Leader Board Kills", "Leader Board Control", "Order",
              "Leaderboard Computer Players", "Set Alliance Status", "Run AI Script", "Modify Unit Energy", "Modify Unit Hangar Count",
              "Modify Unit Hanger Count", "Modify Unit Hit Points", "Modify Unit Shield Points", "Preserve Trigger", "Comment"}


def parse(text: str) -> list[tuple[list[int], list, list]]:
    out = []
    for block in re.split(r"(?m)^(?=Trigger\()", text)[1:]:
        head, rest = block.split("{", 1)
        rows = []
        for part in rest.split("Actions:", 1):
            lines = re.findall(r"^\s*(\w[\w ]*)\((.*)\);\s*$", part, re.M)
            rows.append([(name, [a.strip().strip('"') for a in re.findall(r'"(?:[^"\\]|\\.)*"|[^,\s][^,]*', args)]) for name, args in lines])
        out.append(([int(n) for n in re.findall(r'"Player (\d+)"', head)], *rows))
    return out


class World:
    def __init__(self, text: str, humans, seed: int = 1, buildings=(), lanes: bool = False):
        self.rows, self.rng, self.humans = parse(text), random.Random(seed), list(humans)
        self.units = collections.defaultdict(list)          # 플레이어 → [[유닛, 자리], ...]
        self.deaths, self.kills, self.ore = collections.Counter(), collections.Counter(), collections.Counter()
        self.switches, self.spent, self.done = {}, set(), {}
        self.now, self.timer, self.says, self.goal = 0., 0, [], {}
        self.order = [*self.humans, 8]
        self.buildings = {*buildings, "Map Revealer", "Protoss Pylon", "Protoss Photon Cannon", "Terran Bunker", "Terran Missile Turret", "Zerg Creep Colony", "Zerg Sunken Colony"}       # "Men" 에 안 드는 것
        for p in self.humans:
            self.units[p].append(["Map Revealer", f"start {p if lanes else 1}"])

    # --- 보기 ---
    def who(self, name, me) -> list[int]:
        """동작이 먹히는 플레이어. 게임은 P9~P12, 비어 있는 자리, 나간 사람을 건너뛴다."""
        return [p for p in self.named(name, me) if p in self.order and p not in self.done]

    def named(self, name, me) -> list[int]:
        return [me] if name == "Current Player" else [int(name.split()[1])] if re.fullmatch(r"Player \d+", name) else list(self.humans)

    def match(self, p, unit, where) -> list:
        fits = lambda u: unit in ("Any unit", "Men") and not (unit == "Men" and u in self.buildings) or u == unit
        return [x for x in self.units[p] if fits(x[0]) and inside(x[1], where)]

    def count(self, p, unit) -> int:
        return len(self.match(p, unit, "Anywhere"))

    def var(self, who: int, unit: str) -> int:
        return self.deaths[who, unit]

    def true(self, name, a, me) -> bool:
        fits = lambda how, n, want: {"At least": n >= want, "At most": n <= want, "Exactly": n == want}[how]
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return fits(a[0], self.now / .672, int(a[1]))
        if name == "Countdown Timer":
            return fits(a[0], self.timer, int(a[1]))
        if name == "Accumulate":
            return fits(a[1], sum(self.ore[p] for p in self.who(a[0], me)), int(a[2]))
        if name == "Switch":
            return self.switches.get(a[0], False) == (a[1].lower() == "set")
        if name == "Bring":
            return fits(a[3], sum(len(self.match(p, a[1], a[2])) for p in self.who(a[0], me)), int(a[4]))
        n = {"Deaths": lambda p: self.deaths[p, a[1]], "Command": lambda p: self.count(p, a[1]), "Kill": lambda p: self.kills[p]}.get(name)
        if n is None:
            raise ValueError(f"모르는 조건: {name}")
        return fits(a[2], sum(map(n, self.who(a[0], me))), int(a[3]))

    # --- 하기 ---
    def do(self, name, a, me) -> None:
        change = lambda old, how, n: max(0, {"Set To": n, "Add": old + n, "Subtract": old - n}[how])
        if name.startswith("Create Unit") and a[1] in never():
            return                              # 게임은 이런 유닛을 만들라는 동작을 그냥 넘긴다
        if name in ("Create Unit", "Create Unit with Properties"):
            for p in self.who(a[0], me):
                self.units[p] += [[a[1], a[3]] for _ in range(int(a[2]))]
        elif name in ("Remove Unit At Location", "Kill Unit At Location"):
            for p in self.who(a[0], me):
                hit = self.match(p, a[1], a[3])
                for x in hit if a[2].lower() in ("all", "0") else hit[:int(a[2])]:
                    self.units[p].remove(x)
        elif name in ("Remove Unit", "Kill Unit"):
            for p in self.who(a[0], me):
                self.units[p] = [x for x in self.units[p] if x not in self.match(p, a[1], "Anywhere")]
        elif name == "Move Unit":
            for p in self.who(a[0], me):
                for x in self.match(p, a[1], a[3]):
                    x[1] = a[4]
        elif name == "Set Deaths":
            for p in self.who(a[0], me):
                self.deaths[p, a[1]] = change(self.deaths[p, a[1]], a[2], int(a[3]))
        elif name == "Set Resources":
            self.ore[me] = change(self.ore[me], a[1], int(a[2]))
        elif name == "Set Switch":
            self.switches[a[0]] = self.rng.random() < .5 if a[1].startswith("random") else a[1] == "set"
        elif name == "Set Countdown Timer":
            self.timer = change(self.timer, a[0], int(a[1]))
        elif name in ("Victory", "Defeat"):
            self.done[me] = name
        elif name not in DO_NOTHING:
            raise ValueError(f"모르는 동작: {name}")
        if name == "Display Text Message":
            self.says.append((round(self.now), me, a[-1]))
        if name == "Set Mission Objectives":
            self.goal[me] = a[0]

    def turn(self) -> None:
        """트리거 한 바퀴."""
        self.now += CYCLE
        self.timer = max(0, self.timer - 2)
        for me in list(self.order):
            for i, (owners, conditions, actions) in enumerate(self.rows):
                if me not in owners or (i, me) in self.spent or me in self.done or not all(self.true(n, a, me) for n, a in conditions):
                    continue
                if not any(n == "Preserve Trigger" for n, _ in actions):
                    self.spent.add((i, me))
                for name, a in actions:
                    self.do(name, a, me)

    def leave(self, p: int) -> None:
        """나간 사람의 유닛은 중립으로 남는다."""
        self.humans.remove(p)
        self.order.remove(p)
        self.units[12] += self.units.pop(p, [])
