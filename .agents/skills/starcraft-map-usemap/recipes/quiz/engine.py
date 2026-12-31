"""트리거 글을 그대로 읽어 바퀴마다 돌려 본다. 진행, 승패, 나간 사람, 안내 글을 본다. 이길 확률은 bank.py 가 따로 잰다.

게임이 말없이 무시하는 일은 여기서도 무시한다. 아무도 없는 자리, 나가거나 진 자리, P9~P12 의 Set Deaths 와 Create Unit 이다.
지형은 없다. 사람은 곧게 걷는다.
"""
from __future__ import annotations

import collections
import math
import random
import re

import bank
import rules

COMPARE = {"Exactly": lambda a, b: a == b, "At least": lambda a, b: a >= b, "At most": lambda a, b: a <= b}
LINE = re.compile(r"^\t([A-Z][A-Za-z ]+?)\((.*)\);$", re.M)
QUIET = {"Set Invincibility", "Set Alliance Status", "Wait", "Set Mission Objectives", "Preserve Trigger", "Leaderboard Computer Players", "Leader Board Points", "Leader Board Resources"}


def parse(text: str) -> list[dict]:
    split = lambda t: [p.strip().strip('"') for p in re.findall(r'"(?:\\.|[^"\\])*"|[^,\s][^,"]*', t)]
    out = []
    for block in re.findall(r"^Trigger\(.*?^\}", text, re.M | re.S):
        conds, acts = block.split("\nActions:\n")
        acts = [(k, split(a)) for k, a in LINE.findall(acts)]
        do = [a for a in acts if a[0] not in QUIET]
        if do:
            out.append({"who": re.findall(r'"([^"]+)"', block[:block.index("{")]), "keep": ("Preserve Trigger", []) in acts, "if": [(k, split(a)) for k, a in LINE.findall(conds)], "do": do})
    return out


class World:
    """boxes 는 recipe.locations 가 준 것. 좌표는 타일이다. 유닛은 [주인, 종류, x, y, 갈 곳]."""

    def __init__(self, d, stats, text, boxes, cell, present=(1,), seed=0):
        self.d, self.stats, self.rng, self.cell, self.ignored = d, stats, random.Random(seed), cell, []
        self.present = [f"Player {p}" for p in present]
        rows = parse(text)
        self.rows = {p: [[t, True] for t in rows if p in t["who"]] for p in [*self.present, rules.SYSTEM]}
        self.boxes = {k: list(v) for k, v in boxes.items()}
        self.units, self.deaths, self.stock, self.score = [], collections.Counter(), collections.Counter(), collections.Counter()
        self.switch, self.clock, self.t, self.ended, self.said, self.heard, self.trail = {}, 0, 0, {}, [], [], []
        self.phase = (rules.SYSTEM, cell["phase"])

    def var(self, name, who=rules.SYSTEM):
        return self.deaths[who, self.cell[name]]

    def alive(self, who):
        return who == rules.SYSTEM or who in self.present and who not in self.ended

    def find(self, who, unit, where="Anywhere"):
        x, y, a, b = (0, 0, 999, 999) if where == "Anywhere" else self.boxes[where]
        return [u for u in self.units if u[0] == who and unit == u[1] and x <= u[2] <= x + a and y <= u[3] <= y + b]

    def middle(self, where):
        x, y, a, b = self.boxes[where]
        return [x + a / 2, y + b / 2]

    def leave(self, who, stays=True):
        """도중에 나간다. 유닛은 중립으로 남거나 사라진다."""
        self.ended[who] = "Left"
        for u in [u for u in self.units if u[0] == who]:
            if stays:
                u[0] = rules.NOBODY
            else:
                self.units.remove(u)

    def test(self, me, kind, a):
        if kind == "Deaths":
            return COMPARE[a[2]](self.deaths[me if a[0] == rules.ME else a[0], a[1]], int(a[3]))
        if kind == "Always":
            return True
        if kind == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        who = me if a[0] == rules.ME else a[0]
        if kind == "Score":
            return COMPARE[a[2]](self.score[who], int(a[3]))
        if kind == "Bring":
            return COMPARE[a[3]](len(self.find(who, a[1], a[2])), int(a[4]))
        raise ValueError(f"모르는 조건 {kind}")

    @staticmethod
    def change(old, how, n):
        return n if how == "Set To" else old + n if how == "Add" else max(0, old - n)

    def act(self, me, kind, a):
        who = me if a and a[0] == rules.ME else a[0] if a else None
        if kind == "Set Deaths":
            if self.alive(who):
                self.deaths[who, a[1]] = self.change(self.deaths[who, a[1]], a[2], int(a[3]))
            else:
                self.ignored.append((self.t, kind, who, a[1]))
        elif kind == "Set Switch":
            self.switch[a[0]] = a[1] == "set" if a[1] != "randomize" else self.rng.random() < .5
        elif kind == "Display Text Message":
            self.said.append((self.t, me, a[1]))
        elif kind == "Play WAV":
            self.heard.append((self.t, me, a[0]))
        elif kind == "Set Countdown Timer":
            self.clock = int(a[1])
        elif kind in ("Victory", "Defeat"):
            self.leave(me, False)
            self.ended[me] = kind
        elif kind == "Set Score":
            self.score[who] = self.change(self.score[who], a[1], int(a[2]))
        elif kind == "Set Resources":
            self.stock[who, a[3]] = self.change(self.stock[who, a[3]], a[1], int(a[2]))
        elif kind == "Create Unit":
            if self.alive(who):
                self.units += [[who, a[1], *self.middle(a[3]), None] for _ in range(int(a[2]))]
            else:
                self.ignored.append((self.t, kind, who, a[1]))
        elif kind == "Remove Unit":
            self.units = [u for u in self.units if (u[0], u[1]) != (who, a[1])]
        elif kind in ("Kill Unit At Location", "Remove Unit At Location"):
            for u in self.find(who, a[1], a[3])[:None if a[2] == "All" else int(a[2])]:
                self.units.remove(u)
        elif kind == "Move Unit":
            for u in self.find(who, a[1], a[3])[:None if a[2] == "All" else int(a[2])]:
                u[2:] = [*self.middle(a[4]), None]
        elif kind == "Order":
            for u in self.find(who, a[1], a[2]):
                u[4] = self.middle(a[3])
        elif kind != "Center View":
            raise ValueError(f"모르는 동작 {kind}")

    def step(self):
        self.t += 1
        for u in self.units:
            if u[4]:
                v, gap = bank.pace(u[1], self.stats) / 16, math.dist(u[2:4], u[4])
                u[2:] = [*u[4], None] if gap <= v else [u[2] + (u[4][0] - u[2]) / gap * v, u[3] + (u[4][1] - u[3]) / gap * v, u[4]]
        for who, rows in self.rows.items():
            for row in rows:
                t = row[0]
                if row[1] and who not in self.ended and all(self.test(who, k, a) for k, a in t["if"]):
                    row[1] = t["keep"]
                    for k, a in t["do"]:
                        self.act(who, k, a)
        now = (self.var("phase"), self.var("slot"), self.var("q"))
        if not self.trail or self.trail[-1][1:] != now:
            self.trail.append((self.t, *now))


class Bot:
    """문제를 푸는 사람들. good 은 (사람, 문제 카드, 몇 번째 차례) → 맞힐지. None 이면 땅에 안 간다. 정한 땅까지 제 걸음으로 간다."""

    def __init__(self, w: World, R: rules.Rules, good, delay=2.0, bet=False):
        self.w, self.R, self.good, self.delay, self.bet, self.went = w, R, good, delay, bet, {}

    def play(self, limit=40000, each=None):
        w = self.w
        while len(w.ended) < len(w.present) and w.t < limit:
            if each:
                each(w)
            if w.var("phase") == rules.ASK:
                for who in [p for p in w.present if p not in w.ended]:
                    self.think(who)
            w.step()
        return w

    def think(self, who):
        w, slot, q = self.w, self.w.var("slot"), self.w.var("q")
        run = w.find(who, w.d["runner"])
        if not q or not run or not w.var("play", who) or self.went.get(who) == slot:
            return
        c = self.R.cards[q - 1]
        if c["kind"] == rules.BREAK or w.trail[-1][0] + self.delay * bank.TPS > w.t:
            return
        self.went[who] = slot
        ids = bank.lands(w.d, c["board"])
        ok = self.good(who, c, slot)
        if ok is None:
            return
        ans = w.var("ans") - 1 if c["kind"] == rules.QUIZ else 0
        land = ids[ans if ok else (ans + 1) % len(ids)]
        copy = 1 if len(w.d["boards"][c["board"]]["at"]) == 1 else int(who.split()[1])
        run[0][4] = w.middle(self.R.spot(c["board"], copy, land + (" inner" if self.bet else "")))


def run(d, stats, present=(1,), good=lambda who, c, slot: True, seed=0, limit=40000, each=None, extra="", bet=False, reach=None) -> tuple[World, rules.Rules]:
    import recipe
    R = rules.Rules(d, rules.Say(d), stats, {k: (reach or {}).get(k, 14) for k in d["boards"]})
    w = World(d, stats, R.build(extra), recipe.locations(d), R.cell, present, seed)
    return Bot(w, R, good, bet=bet).play(limit, each), R
