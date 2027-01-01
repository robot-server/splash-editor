"""트리거 글을 읽어 규칙만 흉내 낸다. 시험에서 한 판의 흐름을 따라가는 데 쓴다.

유닛은 점이고 스스로 싸우거나 걷지 않는다. 시험이 유닛을 옮기고 죽인다. 게임에서 돌려 본 것을 대신하지 못한다.
게임이 무시하는 것은 여기서도 무시한다: P9~P12, 빈자리, 나갔거나 끝난 사람의 값을 바꾸거나 그 유닛을 만들고 지우고 옮기는 액션.
"""
from __future__ import annotations

import collections
import re

COMPUTERS = (7, 8)
FREE = ("Display Text Message", "Center View", "Victory", "Defeat", "Play WAV", "Set Countdown Timer", "Minimap Ping")      # 첫 인자가 플레이어가 아닌 액션


def split(text):
    """따옴표 안의 쉼표를 건드리지 않고 인자를 나눈다."""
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
        rows = []
        for part in (m[2], m[3]):
            rows.append([(k[1], split(k[2])) for k in re.finditer(r"\t([\w ]+)\((.*)\);", part)])
        out.append({"who": split(m[1]), "if": rows[0], "do": rows[1], "gone": set()})
    return out


class Game:
    def __init__(self, triggers, boxes, stats, players):
        self.rows, self.boxes, self.stats = parse(triggers), {k: list(v) for k, v in boxes.items()}, stats
        # 하이퍼 트리거(Wait 뿐)는 흉내 낼 것이 없다
        self.mine = {p: [r for r in self.rows if f"Player {p}" in r["who"] and r["do"][0][0] != "Wait"] for p in [*players, *COMPUTERS]}
        self.players, self.units = players, []              # units: [주인, 이름, x, y, 체력 %, 무적]
        self.deaths, self.score = collections.Counter(), collections.Counter()
        self.kills, self.fed = collections.Counter(), 0     # fed: 리버를 채운 횟수
        self.ore, self.gas = collections.Counter(), collections.Counter()
        self.log, self.ended, self.view, self.time = collections.defaultdict(list), {}, {}, 0
        self.clock = 0                                      # 화면 시계(초). 한 바퀴를 1/12초로 보고 1.49배 빨리 준다

    # --- 시험이 쓰는 것 ---
    def leave(self, p, forget=False):
        """p 가 나간다. 그 칸의 옛 값과 유닛이 남는지는 확실하지 않아 두 가지로 본다. forget 이면 값은 0 으로 읽히고 유닛은 중립이 된다."""
        self.players.remove(p)
        if forget:
            self.deaths = collections.Counter({k: v for k, v in self.deaths.items() if k[0] != p})
            for u in self.find(p):
                u[0] = 12

    def add(self, owner, name, x, y, hp=100):
        self.units.append([owner, name, x, y, hp, False])

    def find(self, owner=None, name=None, where=None):
        return [u for u in self.units if (owner is None or u[0] == owner) and (name is None or self.kind(u, name))
                and (where is None or self.inside(u, where))]

    def kill(self, unit, by=None):
        self.units.remove(unit)
        self.deaths[unit[0], unit[1]] += 1
        if by:
            self.kills[by] += bool(self.stats[unit[1]]["staredit_group"] & 8)
            self.score[by] += self.stats[unit[1]]["destroy_score"]

    def put(self, unit, where):
        b = self.boxes[where]
        unit[2], unit[3] = (b[0] + b[2]) // 2, (b[1] + b[3]) // 2

    def said(self, who, word):
        return any(word in line for line in self.log[who])

    # --- 규칙 ---
    def kind(self, u, name):
        if name == "Any unit":
            return True
        group = self.stats[u[1]]["staredit_group"] if u[1] in self.stats else 0
        return bool(group & 8) if name == "Men" else bool(group & 16) if name == "Buildings" else u[1] == name

    def inside(self, u, where):
        if where == "Anywhere":
            return True
        l, t, r, b = self.boxes[where]
        return l <= u[2] <= r and t <= u[3] <= b

    def who(self, name, me):
        return me if name == "Current Player" else int(name.split()[1])

    def live(self, n):
        return n in COMPUTERS or n in self.players and n not in self.ended

    def holds(self, cond, me):
        kind, a = cond
        test = lambda have, how, want: have >= want if how == "At least" else have <= want if how == "At most" else have == want
        if kind == "Always":
            return True
        if kind == "Deaths":
            return test(self.deaths[self.who(a[0], me), a[1]], a[2], int(a[3]))
        if kind == "Bring":
            return test(len(self.find(self.who(a[0], me), a[1], a[2])), a[3], int(a[4]))
        if kind == "Command":
            return test(len(self.find(self.who(a[0], me), a[1])), a[2], int(a[3]))
        if kind == "Kill":
            return test(self.kills[self.who(a[0], me)], a[2], int(a[3]))
        if kind == "Score":
            return test(self.score[self.who(a[0], me)], a[2], int(a[3]))
        if kind == "Countdown Timer":
            return test(self.clock, a[0], int(a[1]))
        if kind == "Accumulate":
            return test(self.ore[self.who(a[0], me)], a[1], int(a[2]))
        raise ValueError(f"흉내 낼 줄 모르는 조건: {kind}")

    def act(self, action, me):
        kind, a = action
        spot = lambda n: ((self.boxes[n][0] + self.boxes[n][2]) // 2, (self.boxes[n][1] + self.boxes[n][3]) // 2)
        calc = lambda old, how, n: n if how == "Set To" else old + n if how == "Add" else max(0, old - n)
        if a and kind not in FREE and re.match(r"Player \d|Current Player", a[0]) and not self.live(self.who(a[0], me)):
            return
        if kind == "Give Units to Player" and not self.live(self.who(a[1], me)):
            return
        if kind == "Set Deaths":
            key = self.who(a[0], me), a[1]
            self.deaths[key] = calc(self.deaths[key], a[2], int(a[3]))
        elif kind == "Create Unit" and a[1] in self.stats and not self.stats[a[1]]["staredit_avail"] & 2:
            pass                                            # 게임은 이런 유닛을 트리거로 만들지 않는다
        elif kind == "Create Unit":
            for _ in range(int(a[2])):
                self.add(self.who(a[0], me), a[1], *spot(a[3]))
        elif kind == "Remove Unit":
            gone = self.find(self.who(a[0], me), a[1])
            self.units = [u for u in self.units if u not in gone or all(u is not g for g in gone)]
        elif kind in ("Remove Unit At Location", "Give Units to Player", "Move Unit"):
            if kind == "Give Units to Player":
                owner, to, name, many, where = a
            elif kind == "Move Unit":
                owner, name, many, where, to = a
            else:
                owner, name, many, where = a
            some = self.find(self.who(owner, me), name, where)
            for u in some if many == "All" else some[:int(many)]:
                if kind == "Remove Unit At Location":
                    self.units = [o for o in self.units if o is not u]
                elif kind == "Move Unit":
                    u[2], u[3] = spot(to)
                else:
                    u[0] = self.who(to, me)
        elif kind == "Move Location":
            some = self.find(self.who(a[0], me), a[1], a[2])
            x, y = some[0][2:4] if some else spot(a[2]) if a[2] != "Anywhere" else spot(a[3])
            l, t, r, b = self.boxes[a[3]]
            w, h = (r - l) // 2, (b - t) // 2
            self.boxes[a[3]] = [x - w, y - h, x + w, y + h]
        elif kind == "Modify Unit Hit Points":
            for u in self.find(self.who(a[0], me), a[1], a[4]):
                u[4] = int(a[2])
        elif kind == "Modify Unit Hanger Count":
            self.fed += len(self.find(self.who(a[0], me), a[1], a[4]))
        elif kind == "Set Countdown Timer":
            self.clock = calc(self.clock, a[0], int(a[1]))
        elif kind == "Set Score":
            who = self.who(a[0], me)
            self.score[who] = calc(self.score[who], a[1], int(a[2]))
        elif kind == "Set Resources":
            who = self.who(a[0], me)
            for name, bag in (("ore", self.ore), ("gas", self.gas)):
                if name in a[3]:
                    bag[who] = calc(bag[who], a[1], int(a[2]))
        elif kind == "Set Invincibility":
            for u in self.find(self.who(a[0], me), a[1], a[2]):
                u[5] = a[3] == "enable"
        elif kind == "Display Text Message":
            self.log[me].append(a[1])
        elif kind == "Center View":
            self.view[me] = a[0]
        elif kind in ("Victory", "Defeat"):
            self.ended[me] = kind

    def step(self, cycles=1):
        """모든 사람의 트리거를 차례로 cycles 바퀴 돌린다. 나간 사람과 빈자리의 트리거는 안 돈다."""
        for _ in range(cycles):
            self.time += 1
            self.clock = max(0, self.clock - 1 / 12 / .672)
            for me in [*self.players, *COMPUTERS]:
                if me in self.ended:
                    continue
                for row in self.mine[me]:
                    if me in row["gone"]:
                        continue
                    if all(self.holds(c, me) for c in row["if"]):
                        keep = False
                        for action in row["do"]:
                            keep |= action[0] == "Preserve Trigger"
                            self.act(action, me)
                        if not keep:
                            row["gone"].add(me)
