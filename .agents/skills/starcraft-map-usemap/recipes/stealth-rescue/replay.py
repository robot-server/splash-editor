"""만든 트리거 글을 그대로 돌리는 작은 해석기. 싸움은 없다. 유닛은 점이고 명령을 받으면 곧장 걷는다.

게임처럼 빈자리, 나간 사람, P9~P12 에 하는 일은 모두 무시한다(OpenBW 의 player_slot_active). 그 자리를 읽으면 0 이다.
규칙이 이어지는지(줍기, 승강기, 인질, 문, 지뢰, 죽음, 승패)를 시험이 확인하는 데 쓴다. 게임과 똑같지는 않다.
"""
from __future__ import annotations

import collections
import math
import random
import re

HUMANS = [f"Player {n}" for n in range(1, 7)]
VOID = {f"Player {n}" for n in range(8, 13)}     # 중립과 빈 자리
STEP = 2 / 23.81                              # 한 바퀴의 초


def split(text: str) -> list[str]:
    """따옴표 안의 쉼표를 지키며 인자를 가른다."""
    out, now, quote, skip = [], "", False, False
    for c in text:
        if skip:
            now, skip = now + c, False
        elif c == "\\":
            now, skip = now + c, True
        elif c == '"':
            quote = not quote
        elif c == "," and not quote:
            out.append(now.strip())
            now = ""
        else:
            now += c
    return [*out, now.strip()] if now.strip() or out else []


def parse(text: str) -> list[tuple]:
    rows = []
    for block in re.split(r"\n//-+//\n", text):
        m = re.search(r"Trigger\((.*?)\)\{\s*Conditions:(.*?)\n\s*Actions:(.*)\}\s*$", block, re.S)
        if not m:
            continue
        calls = lambda part: [(name.strip(), split(args)) for name, args in re.findall(r"^\s*([A-Z][A-Za-z ()]*?)\((.*)\);\s*$", part, re.M)]
        rows.append((split(m[1]), calls(m[2]), calls(m[3])))
    return rows


class Unit:
    def __init__(self, who, kind, at, hp=100):
        self.who, self.kind, self.at, self.hp, self.goal = who, kind, at, hp, None


class World:
    def __init__(self, text: str, places: dict, people: "int | tuple" = 1, seed=1, speed=3.0, air=()):
        self.rows = parse(text)
        self.places = {k: list(v) for k, v in places.items()}
        self.places["Anywhere"] = [0, 0, 999, 999]
        self.present, self.rng, self.speed = [f"Player {n}" for n in (range(1, people + 1) if isinstance(people, int) else people)], random.Random(seed), speed
        self.units, self.deaths, self.switch, self.score = [], collections.Counter(), {}, {}
        self.mine, self.t, self.said, self.end = {}, 0.0, collections.defaultdict(list), {}
        self.pings, self.timer = collections.defaultdict(list), 0.0

    # -- 묶음과 자리 --
    def who(self, group, me):
        """게임이 보는 자리만 낸다. P7 은 컴퓨터, P8 은 중립이라 늘 있다."""
        seats = {me} if group == "Current Player" else {*HUMANS, "Player 8"} if group == "Force 1" else {*HUMANS, "Player 7", "Player 8"} if group == "All players" else {group}
        return {p for p in seats if p in ("Player 7", "Player 8") or p in self.present and p not in self.end}

    def inside(self, u, name):
        x, y, w, h = self.places[name]
        return x <= u.at[0] <= x + w and y <= u.at[1] <= y + h

    def middle(self, name):
        x, y, w, h = self.places[name]
        return x + w / 2, y + h / 2

    def find(self, group, kind, me, where="Anywhere"):
        crowd = self.who(group, me)
        return [u for u in self.units if u.who in crowd and (kind == "Any unit" or u.kind == kind or kind == "Men" and u.kind != "Map Revealer") and self.inside(u, where)]

    @staticmethod
    def test(have, how, n):
        n = int(n)
        return have >= n if how == "At least" else have <= n if how == "At most" else have == n

    def holds(self, name, a, me):
        if name == "Always":
            return True
        if name == "Deaths":
            return self.test(sum(self.deaths[p, a[1]] for p in self.who(a[0], me)), a[2], a[3])
        if name == "Command":
            return self.test(len(self.find(a[0], a[1], me)), a[2], a[3])
        if name == "Bring":
            return self.test(len(self.find(a[0], a[1], me, a[2])), a[3], a[4])
        if name == "Elapsed Time":
            return self.test(int(self.t / .672), a[0], a[1])
        if name == "Countdown Timer":
            return self.test(math.ceil(max(0, self.timer - self.t) / .672), a[0], a[1])
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        raise ValueError(f"모르는 조건 {name}")

    def ready(self, name, a, me):
        """조건 하나를 바로 부를 수 있게 만든다. 죽음 수가 대부분이라 그것만 따로 빠르게 한다."""
        if name == "Deaths" and a[0] in VOID:
            raise ValueError(f"{a[0]} 의 죽은 수를 변수로 읽습니다. 게임에서 확인된 칸(사람, P7)만 쓰세요: {a[1]}")
        if name == "Deaths" and a[0] in ("Current Player", "Player 7"):
            key, n, table = (*self.who(a[0], me), a[1]), int(a[3]), self.deaths
            return {"At least": lambda: table.get(key, 0) >= n, "At most": lambda: table.get(key, 0) <= n, "Exactly": lambda: table.get(key, 0) == n}[a[2]]
        return lambda: self.holds(name, a, me)

    def kill(self, rows):
        for u in rows:
            self.units.remove(u)
            self.deaths[u.who, u.kind] += 1

    def do(self, name, a, me):
        if name == "Set Deaths":
            for p in self.who(a[0], me):
                have, n = self.deaths[p, a[1]], int(a[3])
                self.deaths[p, a[1]] = n if a[2] == "Set To" else have + n if a[2] == "Add" else max(0, have - n)
        elif name == "Create Unit":
            for p in self.who(a[0], me):
                self.units += [Unit(p, a[1], self.middle(a[3])) for _ in range(int(a[2]))]
        elif name in ("Remove Unit", "Kill Unit"):
            rows = self.find(a[0], a[1], me)
            self.kill(rows) if name[0] == "K" else [self.units.remove(u) for u in rows]
        elif name in ("Remove Unit At Location", "Kill Unit At Location"):
            rows = self.find(a[0], a[1], me, a[3])[:None if a[2] == "All" else int(a[2])]
            self.kill(rows) if name[0] == "K" else [self.units.remove(u) for u in rows]
        elif name == "Move Unit":
            for u in self.find(a[0], a[1], me, a[3]):
                u.at, u.goal = self.middle(a[4]), None
        elif name == "Move Location":
            rows = self.find(a[0], a[1], me, a[2])
            x, y = rows[0].at if rows else self.middle(a[2])          # 없으면 그 로케이션의 가운데로 옮긴다
            box = self.places[a[3]]
            box[0], box[1] = x - box[2] / 2, y - box[3] / 2
        elif name == "Give Units to Player":
            for u in self.find(a[0], a[2], me, a[4]):
                u.who = me if a[1] == "Current Player" else a[1]
        elif name == "Order":
            for u in self.find(a[0], a[1], me, a[2]):
                u.goal = self.middle(a[3])
        elif name == "Modify Unit Hit Points":
            for u in self.find(a[0], a[1], me, a[4]):
                u.hp = int(a[2])
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5 if a[1] == "randomize" else a[1] == "set"
        elif name == "Display Text Message":
            self.said[me].append(a[1])
        elif name == "Minimap Ping":
            self.pings[me].append((round(self.t, 1), a[0]))
        elif name == "Set Score":
            self.score[me] = int(a[2]) + (self.score.get(me, 0) if a[1] == "Add" else 0)
        elif name == "Set Countdown Timer":
            self.timer = self.t + int(a[1]) * .672
        elif name in ("Victory", "Defeat"):
            self.end.setdefault(me, name)

    def cycle(self):
        for u in self.units:
            if u.goal:
                d, go = math.dist(u.at, u.goal), self.speed * STEP
                u.at = u.goal if d <= go else (u.at[0] + (u.goal[0] - u.at[0]) * go / d, u.at[1] + (u.goal[1] - u.at[1]) * go / d)
        for me in [*self.present, "Player 7"]:
            if me in self.end:
                continue
            if me not in self.mine:
                self.mine[me] = [(n, [self.ready(c, a, me) for c, a in conds], acts, any(name == "Preserve Trigger" for name, _ in acts))
                                 for n, (owners, conds, acts) in enumerate(self.rows) if me in owners and not (acts[0][0] == "Wait" and me == "Player 7")]
            once = []
            for row in self.mine[me]:
                for test in row[1]:
                    if not test():
                        break
                else:
                    for name, a in row[2]:
                        self.do(name, a, me)
                    if not row[3]:
                        once.append(row)
            for row in once:
                self.mine[me].remove(row)
        self.t += STEP

    def leave(self, who, keep=False):
        """게임에서 나간다. 유닛은 중립(P12)이 되거나(보통) 그대로 남는다(keep)."""
        self.present.remove(who)
        for u in self.units:
            if u.who == who and not keep:
                u.who = "Player 12"

    def run(self, seconds):
        for _ in range(round(seconds / STEP)):
            self.cycle()
