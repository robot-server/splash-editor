"""트리거 글을 읽어 규칙만 흉내 낸다. 혼자 어느 자리에 앉아도, 도중에 나가도 끝까지 가는지 시험이 여기서 따라가 본다.

유닛은 점이고 스스로 싸우지 않는다. 적은 명령받은 곳으로 곧게 걷고, 누가 무엇을 죽이는지는 시험이 정한다. 게임에서 돌려 본 것을 대신하지 못한다.
게임이 무시하는 것은 여기서도 무시한다: 빈자리, 나간 자리, 끝난 사람, P9~P12 의 죽음 수를 바꾸거나 그 자리로 유닛을 만드는 것.
"""
import collections
import math
import random
import re

import kit

HOST = 8


def split(text):
    out, now, quoted, skip = [], "", False, False
    for ch in text:
        if skip:
            now, skip = now + ch, False
        elif ch == "\\":
            now, skip = now + ch, True
        elif ch == '"':
            quoted = not quoted
        elif ch == "," and not quoted:
            out.append(now.strip())
            now = ""
        else:
            now += ch
    return out + [now.strip()] if now.strip() or out else []


def parse(text):
    out = []
    for m in re.finditer(r"Trigger\((.*?)\)\{\nConditions:\n(.*?)\nActions:\n(.*?)\n\}", text, re.S):
        rows = [[(k[1], split(k[2])) for k in re.finditer(r"\t([\w ]+)\((.*)\);", part)] for part in (m[2], m[3])]
        if rows[1] and rows[1][0][0] != "Wait":
            out.append({"who": [int(w.split()[1]) for w in split(m[1])], "if": rows[0], "do": rows[1], "gone": set()})
    return out


class Unit:
    __slots__ = ("owner", "name", "x", "y", "to")

    def __init__(self, owner, name, x, y):
        self.owner, self.name, self.x, self.y, self.to = owner, name, x, y, None


class Play:
    """here 는 앉은 자리들. script 는 script.Script."""

    def __init__(self, script, here, seed=0):
        d = script.d
        self.script, self.d, self.here, self.rng = script, d, set(here), random.Random(seed)
        self.boxes = {k: list(v) for k, v in script.boxes.items()}
        rows = parse(script.text())
        self.rows = {p: [r for r in rows if p in r["who"]] for p in range(1, 9)}
        self.houses = {s["name"] for s in kit.stats().values() if s["staredit_group"] & 16}
        self.units = [Unit(o, kit.name(n), x, y) for n, x, y, o, *_more in script.units() if n not in (101, 214) and (o in here or o > 7)]
        self.deaths, self.kills, self.score = collections.Counter(), collections.Counter(), collections.Counter()
        self.ore, self.gas, self.switch = collections.Counter(), collections.Counter(), collections.Counter()
        self.said, self.ended = collections.defaultdict(list), {}
        self.time, self.clock, self.turn = 0.0, 0.0, 0
        self.speed = {kit.name(f["id"]): f["speed"] * 32 for f in d.foes.values()}
        self.late = []
        self.eyes = collections.defaultdict(set, {p: {p - 1} for p in here})      # 누구의 시야를 받나(Player 번호 - 1)

    # --- 시험이 쓰는 것 ---

    def value(self, var, who=HOST):
        return self.deaths[who, self.script.cell(var)]

    def of(self, owner, name=None, where=None):
        return [u for u in self.units if u.owner == owner and (name is None or self.kind(u, name)) and (where is None or self.inside(u, where))]

    def foes(self):
        return self.of(HOST, "Men")

    def kill(self, unit, by):
        self.units.remove(unit)
        self.deaths[unit.owner, unit.name] += 1
        self.kills[by] += 1

    def leave(self, p):
        """나간다. 유닛은 중립이 되고 그 자리의 값은 더 안 바뀐다."""
        self.here.discard(p)
        for u in self.units:
            if u.owner == p:
                u.owner = 12

    def put(self, unit, where):
        l, t, r, b = self.boxes[where]
        unit.x, unit.y, unit.to = (l + r) / 2, (t + b) / 2, None

    def heard(self, p, key):
        """그 글을 들었나. 색과 자리표시를 뺀 앞머리로 본다."""
        head = max(re.split(r"\$\{[^}]*\}|\{[^}]*\}|\n", self.d.text[key]), key=len).strip()
        return any(head in re.sub(r"\\x[0-9A-F]{2}", "", s) for s in self.said[p])

    # --- 게임의 규칙 ---

    def live(self, p):
        return p == HOST or p in self.here and p not in self.ended

    def who(self, name, me):
        return range(1, 13) if name == "All players" else [me if name == "Current Player" else int(name.split()[1])]

    def kind(self, u, name):
        if name == "Any unit":
            return True
        house = u.name in self.houses
        return house if name == "Buildings" else not house and "Beacon" not in u.name and "Mineral" not in u.name if name == "Men" else u.name == name

    def inside(self, u, where):
        if where == "Anywhere":
            return True
        l, t, r, b = self.boxes[where]
        return l <= u.x <= r and t <= u.y <= b

    def count(self, who, name, where, me):
        return sum(len(self.of(p, name, where)) for p in self.who(who, me))

    def true(self, cond, me):
        kind, a = cond
        test = lambda have, how, want: have >= int(want) if how == "At least" else have <= int(want) if how == "At most" else have == int(want)
        if kind == "Always":
            return True
        if kind == "Deaths":
            return test(self.deaths[self.who(a[0], me)[0], a[1]], a[2], a[3])
        if kind == "Bring":
            return test(self.count(a[0], a[1], a[2], me), a[3], a[4])
        if kind == "Command":
            return test(self.count(a[0], a[1], None, me), a[2], a[3])
        if kind == "Kill":
            return test(self.kills[me], a[2], a[3])
        if kind == "Accumulate":
            return test({"ore": self.ore, "gas": self.gas}[a[3]][me], a[1], a[2])
        if kind == "Elapsed Time":
            return test(int(self.time / kit.CLOCK), a[0], a[1])
        if kind == "Countdown Timer":
            return test(math.ceil(self.clock), a[0], a[1])
        if kind == "Switch":
            return bool(self.switch[a[0]]) == (a[1] == "set")
        raise ValueError(f"흉내 낼 줄 모르는 조건: {kind}")

    def act(self, action, me):
        kind, a = action
        calc = lambda old, how, n: int(n) if how == "Set To" else old + int(n) if how == "Add" else max(0, old - int(n))
        middle = lambda n: ((self.boxes[n][0] + self.boxes[n][2]) / 2, (self.boxes[n][1] + self.boxes[n][3]) / 2)
        if kind == "Set Deaths":
            p = self.who(a[0], me)[0]
            if self.live(p):
                self.deaths[p, a[1]] = calc(self.deaths[p, a[1]], a[2], a[3])
        elif kind == "Set Resources":
            bag = {"ore": self.ore, "gas": self.gas}[a[3]]
            bag[me] = calc(bag[me], a[1], a[2])
        elif kind == "Set Score":
            p = self.who(a[0], me)[0]
            self.score[p] = calc(self.score[p], a[1], a[2])
        elif kind in ("Create Unit", "Create Unit with Properties"):
            p = self.who(a[0], me)[0]
            if self.live(p):
                self.units += [Unit(p, a[1], *middle(a[3])) for _ in range(int(a[2]))]
        elif kind in ("Remove Unit At Location", "Kill Unit At Location", "Move Unit"):
            where, some = a[3], [u for p in self.who(a[0], me) for u in self.of(p, a[1], a[3])]
            some = some if a[2] == "All" else some[:int(a[2])]
            for u in some:
                if kind == "Move Unit":
                    if middle(a[4])[0] < self.d.wide * 32:      # 맵 바깥으로는 못 옮기고 그 자리에 남는다
                        self.put(u, a[4])
                else:
                    self.units.remove(u)
        elif kind == "Move Location":
            some = self.of(me, a[1], None if a[2] == "Anywhere" else a[2])
            if some:
                l, t, r, b = self.boxes[a[3]]
                w, h = (r - l) / 2, (b - t) / 2
                self.boxes[a[3]] = [some[0].x - w, some[0].y - h, some[0].x + w, some[0].y + h]
        elif kind == "Order":
            for u in self.of(self.who(a[0], me)[0], a[1], a[2]):
                u.to = middle(a[3])
        elif kind == "Run AI Script" and a[0][1:3] == "Vi":
            (self.eyes[me].add if a[0][0] == "+" else self.eyes[me].discard)(int(a[0][3]))
        elif kind == "Set Countdown Timer":
            self.clock = float(a[1])
        elif kind == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5 if a[1] == "randomize" else a[1] == "set"
        elif kind == "Display Text Message":
            self.said[me].append(a[1])
        elif kind in ("Victory", "Defeat"):
            self.late.append((me, kind))

    def step(self, times=1):
        """트리거를 times 바퀴 돌리고 적을 그만큼 걷게 한다."""
        for _ in range(times):
            self.time += kit.CYCLE
            self.clock = max(0, self.clock - kit.CYCLE / kit.CLOCK)
            for u in self.units:
                if u.owner == HOST and u.to:
                    far, go = math.dist((u.x, u.y), u.to), self.speed.get(u.name, 0) * kit.CYCLE
                    if far <= go:
                        u.x, u.y = u.to
                    else:
                        u.x, u.y = u.x + (u.to[0] - u.x) * go / far, u.y + (u.to[1] - u.y) * go / far
            self.late = []
            for me in [*sorted(self.here), HOST]:
                if me in self.ended:
                    continue
                for row in self.rows[me]:
                    if me not in row["gone"] and all(self.true(c, me) for c in row["if"]):
                        for action in row["do"]:
                            self.act(action, me)
                        if ("Preserve Trigger", []) not in row["do"]:
                            row["gone"].add(me)
            # 한 바퀴에 이긴 사람이 있으면, 그 바퀴까지 승패가 없는 사람은 모두 진다(OpenBW)
            won = any(k == "Victory" for _p, k in self.late)
            for p, k in self.late:
                self.ended.setdefault(p, k)
            if won:
                for p in self.here:
                    self.ended.setdefault(p, "Defeat")
