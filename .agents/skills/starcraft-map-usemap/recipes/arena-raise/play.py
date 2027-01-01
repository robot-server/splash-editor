"""맵에 넣는 트리거 글을 그대로 돌리는 작은 해석기. test_recipe.py 가 규칙이 맞물리는지 볼 때 쓴다.

싸움은 없다. 누가 어디에 서고, 누가 무엇을 잡고, 언제 나가는지는 시험이 정한다. 트리거는 게임과 같은 차례(플레이어 번호, 위에서 아래로)로
두 프레임에 한 바퀴 돈다(cycle 을 키우면 성기게 돌아 빠르다). 모르는 조건이나 액션이 나오면 넘어가지 않고 멈춘다.
게임이 무시하는 일은 여기서도 무시한다: 아무도 없는 자리(빈자리, 나간 사람, 진 사람, P9~P12)의 Set Deaths 와 P9~P12 로 하는 Create Unit.
"""
import re

import scmap
from triggers import CYCLE, Triggers

OPS = {"At least": lambda v, n: v >= n, "At most": lambda v, n: v <= n, "Exactly": lambda v, n: v == n}
QUIET = {"Set Alliance Status", "Run AI Script", "Set Mission Objectives", "Leader Board Kills", "Leaderboard Computer Players", "Minimap Ping", "Center View",
         "Preserve Trigger", "Modify Unit Hanger Count"}


class Unit:
    def __init__(self, kind, owner, x, y):
        self.kind, self.owner, self.x, self.y, self.hp, self.shield, self.order = kind, owner, x, y, 100, 100, None


def parse(text):
    out = []
    for block in text.split(scmap.TRIGGER_SEP):
        if "Wait(0)" in block:
            continue
        owners = [int(n) for n in re.findall(r"Player (\d+)", block[:block.index("{")])]
        head, body = block.split("Actions:")
        rows = []
        for part in (head, body):
            calls = re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M)
            rows.append([(n, [int(a) if re.fullmatch(r"\d+", a) else a for a in (a.strip().strip('"') for a in re.findall(r'\s*"[^"]*"|[^,]+', args))]) for n, args in calls])
        out.append((owners, [c for c in rows[0] if c[0] != "Always"], rows[1], any(n == "Preserve Trigger" for n, _a in rows[1])))
    return out


class World:
    def __init__(self, design, heads=(1,), cycle=CYCLE, neutral_stays=False):
        """neutral_stays 를 켜면 P12 유닛을 지우는 액션도 안 먹힌다. OpenBW 는 그렇게 하는데 게임에서는 확인하지 못했다."""
        self.neutral_stays = neutral_stays
        self.d, self.t, self.cycle = design, Triggers(design, cycle), cycle
        self.rows = parse(self.t.text())
        self.seats, self.plan = set(heads), {}
        self.box = {k: tuple(v) for k, v in design.locations().items()}
        self.names = {int(i): s["name"] for i, s in design.stats.items()}
        self.men = {s["name"] for s in design.stats.values() if s["staredit_group"] & 8 and not s["staredit_group"] & 16}
        self.deaths, self.ore, self.score, self.said, self.over = {}, dict.fromkeys(range(1, 9), 0), dict.fromkeys(range(1, 9), 0), [], {}
        self.clock, self.time, self.spent = 0.0, 0.0, set()
        skip = ("Map Revealer", "Start Location")
        self.units = [Unit(self.names[u], o, x, y) for u, x, y, o, *_ in design.units() if self.names[u] not in skip]

    # --- 시험이 쓰는 손 ---

    def var(self, who, purpose):
        return self.deaths.get((who, self.t.slot(purpose)), 0)

    def find(self, owner, kind="Any unit", place=None):
        out = [u for u in self.units if u.owner == owner and (kind in ("Any unit", u.kind) or kind == "Men" and u.kind in self.men)]
        if place:
            x0, y0, x1, y1 = self.box[place]
            out = [u for u in out if x0 <= u.x <= x1 and y0 <= u.y <= y1]
        return out

    def middle(self, place):
        x0, y0, x1, y1 = self.box[place]
        return (x0 + x1) // 2, (y0 + y1) // 2

    def put(self, unit, place):
        unit.x, unit.y = self.middle(place)

    def fall(self, u):
        """유닛이 죽는다. 그 주인의 죽음 수가 하나 는다."""
        self.units.remove(u)
        self.deaths[u.owner, u.kind] = self.deaths.get((u.owner, u.kind), 0) + 1

    def kill(self, killer, units):
        for u in units:
            self.fall(u)
            self.score[killer] += self.d.score(u.kind)

    def leave(self, seat):
        """사람이 나간다. 트리거가 멈추고 유닛은 중립이 된다."""
        self.seats.discard(seat)
        for u in self.find(seat):
            u.owner = 12

    def run(self, seconds=.1, each=None):
        end = self.time + seconds
        while self.time < end - 1e-9:
            self.time += self.cycle
            self.clock = max(0.0, self.clock - self.cycle / scmap.GAME_TIME_UNIT)
            for me in sorted(self.seats) + [8]:
                self.turn(me)
            if each:
                each(self)

    # --- 트리거 ---

    def turn(self, me):
        if me not in self.plan:                  # 싼 조건(죽음 수, 시계)부터 본다. 조건은 서로 영향을 안 주므로 차례를 바꿔도 결과가 같다
            cheap = {"Deaths": 0, "Countdown Timer": 0, "Elapsed Time": 0, "Accumulate": 0, "Score": 0}
            self.plan[me] = [(i, sorted(when, key=lambda c: cheap.get(c[0], 1)), do, keep) for i, (owners, when, do, keep) in enumerate(self.rows) if me in owners]
        for i, when, do, keep in self.plan[me]:
            if (i, me) in self.spent or me in self.over or not all(self.test(me, *c) for c in when):
                continue
            if not keep:
                self.spent.add((i, me))
            for a in do:
                self.act(me, *a)

    @staticmethod
    def who(word, me):
        return me if word == "Current Player" else int(word.split()[1])

    def active(self, who):
        """트리거가 값을 바꿀 수 있는 자리인지. 컴퓨터(P8)이거나 지금 판에 남아 있는 사람이다."""
        return who == 8 or who in self.seats and who not in self.over

    def test(self, me, name, a):
        if name == "Deaths":
            return OPS[a[2]](self.deaths.get((self.who(a[0], me), a[1]), 0), a[3])
        if name == "Command":
            return OPS[a[2]](len(self.find(self.who(a[0], me), a[1])), a[3])
        if name == "Bring":
            return OPS[a[3]](len(self.find(self.who(a[0], me), a[1], a[2])), a[4])
        if name == "Score":
            return OPS[a[2]](self.score[self.who(a[0], me)], a[3])
        if name == "Accumulate":
            return OPS[a[1]](self.ore[self.who(a[0], me)], a[2])
        if name == "Countdown Timer":
            return OPS[a[0]](int(self.clock + .999), a[1])
        if name == "Elapsed Time":
            return OPS[a[0]](self.time / scmap.GAME_TIME_UNIT, a[1])
        raise ValueError(f"모르는 조건: {name}")

    @staticmethod
    def change(table, key, how, n):
        old = table.get(key, 0)
        table[key] = max(0, {"Set To": n, "Add": old + n, "Subtract": old - n}[how])

    def act(self, me, name, a):
        if name in QUIET:
            return
        if name == "Set Deaths":
            if self.active(self.who(a[0], me)):
                self.change(self.deaths, (self.who(a[0], me), a[1]), a[2], a[3])
        elif name == "Set Resources":
            self.change(self.ore, self.who(a[0], me), a[1], a[2])
        elif name == "Set Score":
            self.change(self.score, self.who(a[0], me), a[1], a[2])
        elif name == "Set Countdown Timer":
            self.clock = float(a[1])
        elif name == "Display Text Message":
            self.said.append((round(self.time, 1), me, a[1]))
        elif name == "Create Unit":
            if self.who(a[0], me) <= 8:
                self.units += [Unit(a[1], self.who(a[0], me), *self.middle(a[3])) for _ in range(a[2])]
        elif self.neutral_stays and name.startswith(("Remove Unit", "Kill Unit")) and self.who(a[0], me) == 12:
            return
        elif name in ("Remove Unit", "Kill Unit"):
            for u in self.find(self.who(a[0], me), a[1]):
                (self.fall if name == "Kill Unit" else self.units.remove)(u)
        elif name in ("Remove Unit At Location", "Kill Unit At Location"):
            for u in self.find(self.who(a[0], me), a[1], a[3])[:None if a[2] == "All" else a[2]]:
                (self.fall if name.startswith("Kill") else self.units.remove)(u)
        elif name == "Move Unit":
            for u in self.find(self.who(a[0], me), a[1], a[3])[:None if a[2] == "All" else a[2]]:
                self.put(u, a[4])
        elif name == "Order":
            for u in self.find(self.who(a[0], me), a[1], a[2]):
                u.order = a[3]
        elif name.startswith("Modify Unit"):
            for u in self.find(self.who(a[0], me), a[1], a[4])[:a[3] or None]:
                setattr(u, "hp" if "Hit" in name else "shield", a[2])
        elif name in ("Victory", "Defeat"):
            self.over[me] = name
        else:
            raise ValueError(f"모르는 액션: {name}")
