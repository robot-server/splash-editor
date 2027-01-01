"""트리거 글을 그대로 읽어 바퀴마다 돌려 본다. 진행, 승패, 나간 사람, 안내 글이 도배되지 않는지를 본다.

게임이 말없이 무시하는 일은 여기서도 무시한다. 아무도 없는 자리, 나가거나 진 자리, P9~P12 의 Set Deaths 와 Create Unit 이다.
지형과 전투는 없다. 유닛은 곧게 움직이고, 싸우는 일은 bot 이 대신한다. 난이도는 skill.py 가 본다.
"""
from __future__ import annotations

import collections
import math
import random
import re

import rules
import skill
from kinds import NESTS, SIEGED, several

COMPARE = {"Exactly": lambda a, b: a == b, "At least": lambda a, b: a >= b, "At most": lambda a, b: a <= b}
LINE = re.compile(r"^\t([A-Z][A-Za-z ]+?)\((.*)\);$", re.M)
QUIET = {"Center View", "Set Invincibility", "Play WAV", "Set Alliance Status", "Wait", "Set Mission Objectives", "Preserve Trigger", "Leaderboard Computer Players", "Leader Board Points", "Leader Board Control", "Run AI Script", "Modify Unit Hanger Count"}


def parse(text: str) -> list[dict]:
    split = lambda t: [p.strip().strip('"') for p in re.findall(r'"(?:\\.|[^"\\])*"|[^,\s][^,"]*', t)]
    out = []
    for block in re.findall(r"^Trigger\(.*?^\}", text, re.M | re.S):
        conds, acts = block.split("\nActions:\n")
        acts = [(k, split(a)) for k, a in LINE.findall(acts)]
        out.append({"who": re.findall(r'"([^"]+)"', block[:block.index("{")]), "keep": ("Preserve Trigger", []) in acts,
                    "if": [(k, split(a)) for k, a in LINE.findall(conds)], "do": [a for a in acts if a[0] not in QUIET]})
    return out


class World:
    """boxes 는 recipe.locations, fixed 는 recipe.fixed_units 가 준 것. 좌표는 타일이다. 유닛은 [주인, 종류, x, y, 갈 곳].

    neutral 이 거짓이면 P12 의 유닛을 세거나 치우는 일도 무시한다. OpenBW 가 그렇다. 게임에서 확인하지 못해 두 쪽 모두 되어야 한다."""

    def __init__(self, d, stats, text, boxes, fixed, present=(1,), seed=0, neutral=True):
        self.neutral, self.ignored = neutral, []
        self.d, self.stats, self.rng = d, stats, random.Random(seed)
        import recipe
        self.vars = dict(rules.claim(recipe.cast(d), recipe.unit_stats()))
        self.present = [f"Player {p}" for p in present]
        self.rows = {p: [[t, True] for t in parse(text) if p in t["who"]] for p in [*self.present, rules.SYSTEM]}
        self.boxes = {k: list(v) for k, v in boxes.items()}
        self.units = [[f"Player {o}", n, x / 32, y / 32, None] for n, x, y, o, _ in fixed if o > 7 or o in present]
        self.deaths, self.score, self.stock = collections.Counter(), collections.Counter(), collections.Counter()
        self.switch, self.clock, self.t, self.ended, self.said, self.trail = {}, 0, 0, {}, [], []

    def var(self, name, who=rules.SYSTEM):
        return self.deaths[who, self.vars[name]]

    def owners(self, who):
        return [p for p in self.present if p not in self.ended] if who == rules.TEAM else [who]

    def alive(self, who):
        return who == rules.SYSTEM or who in self.present and who not in self.ended

    def find(self, who, unit, where="Anywhere"):
        if who == rules.NOBODY and not self.neutral:
            return []
        x, y, a, b = (0, 0, 999, 999) if where == "Anywhere" else self.boxes[where]
        if unit == "Map Revealer" and where != "Anywhere" or where.endswith(" air"):
            return []                        # 떠 있는 건물만 센다. 여기서는 아무도 안 띄운다
        own = self.owners(who)
        return [u for u in self.units if u[0] in own and unit in (u[1], "Any unit") and x <= u[2] <= x + a and y <= u[3] <= y + b]

    def middle(self, where):
        x, y, a, b = self.boxes[where]
        return [x + a / 2, y + b / 2]

    def drop(self, units):
        for u in units:
            self.units.remove(u)

    def leave(self, who, stays=True):
        """도중에 나간다. 유닛은 중립으로 남거나 사라진다."""
        self.ended[who] = "Left"
        for u in [u for u in self.units if u[0] == who]:
            if stays:
                u[0] = rules.NOBODY
            else:
                self.units.remove(u)

    def test(self, me, kind, a):
        if kind == "Always":
            return True
        if kind == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        if kind == "Countdown Timer":
            return COMPARE[a[0]](self.clock, int(a[1]))
        who = me if a[0] == rules.ME else a[0]
        if kind == "Deaths":
            return COMPARE[a[2]](self.deaths[who, a[1]], int(a[3]))
        if kind == "Score":
            return COMPARE[a[2]](self.score[who, a[1]], int(a[3]))
        if kind == "Bring":
            return COMPARE[a[3]](len(self.find(who, a[1], a[2])), int(a[4]))
        raise ValueError(f"모르는 조건 {kind}")

    @staticmethod
    def change(old, how, n):
        return n if how == "Set To" else old + n if how == "Add" else max(0, old - n)

    def act(self, me, kind, a):
        who = me if a and a[0] == rules.ME else a[0] if a else None
        if kind in ("Set Deaths", "Create Unit", "Create Unit with Properties") and not self.alive(who):
            self.ignored.append((self.t, kind, who, a[1]))
        elif kind == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5
        elif kind == "Set Countdown Timer":
            self.clock = self.change(self.clock, a[0], int(a[1]))
        elif kind in ("Victory", "Defeat"):
            self.leave(me, False)
            self.ended[me] = kind
        elif kind == "Display Text Message":
            self.said.append((self.t, me, a[1]))
        elif kind == "Set Deaths":
            self.deaths[who, a[1]] = self.change(self.deaths[who, a[1]], a[2], int(a[3]))
        elif kind == "Set Score":
            for p in self.owners(who):
                self.score[p, a[3]] = self.change(self.score[p, a[3]], a[1], int(a[2]))
        elif kind == "Set Resources":
            for p in self.owners(who):
                self.stock[p, a[3]] = self.change(self.stock[p, a[3]], a[1], int(a[2]))
        elif kind in ("Create Unit", "Create Unit with Properties"):
            self.units += [[who, a[1], *self.middle(a[3]), None] for _ in range(int(a[2]))]
        elif kind == "Give Units to Player":
            for u in self.find(who, a[2], a[4]):
                u[0] = me if a[1] == rules.ME else a[1]
        elif kind in ("Kill Unit", "Remove Unit"):
            self.drop(self.find(who, a[1]))
        elif kind in ("Kill Unit At Location", "Remove Unit At Location"):
            self.drop(self.find(who, a[1], a[3])[:None if a[2] == "All" else int(a[2])])
        elif kind == "Move Unit":
            for u in self.find(who, a[1], a[3])[:None if a[2] == "All" else int(a[2])]:
                u[2:] = [*self.middle(a[4]), None]
        elif kind == "Move Location":
            for u in self.find(who, a[1], a[2])[:1]:
                w, h = self.boxes[a[3]][2:]
                self.boxes[a[3]][:2] = u[2] - w / 2, u[3] - h / 2
        elif kind == "Order":
            for u in self.find(who, a[1], a[2]):
                u[4] = self.middle(a[3])
        else:
            raise ValueError(f"모르는 동작 {kind}")

    def step(self):
        self.t += 1
        if self.t % rules.CLOCK == 0 and self.clock:
            self.clock -= 1
        for u in self.units:
            if u[4]:
                v, gap = skill.pace(u[1], self.stats) / 16, math.dist(u[2:4], u[4])
                u[2:] = [*u[4], None] if gap <= v else [u[2] + (u[4][0] - u[2]) / gap * v, u[3] + (u[4][1] - u[3]) / gap * v, u[4]]
        if self.t % 20 == 0:                 # 둥지 하나에 라바가 셋까지 찬다. 게임보다 빨리 채운다
            nests = collections.Counter((u[0], u[2], u[3]) for u in self.units if u[1] in NESTS)
            for (who, x, y), n in nests.items():
                have = sum(u[1] == "Zerg Larva" and math.dist(u[2:4], (x, y)) < 5 for u in self.units)
                self.units += [[who, "Zerg Larva", x, y + 2, None] for _ in range(min(n, 3 * n - have))]
        for who, rows in self.rows.items():
            for row in rows:
                t, live = row
                if live and who not in self.ended and all(self.test(who, k, a) for k, a in t["if"]):
                    row[1] = t["keep"]
                    for k, a in t["do"]:
                        self.act(who, k, a)
        now = (self.var("stage"), self.var("phase"))
        if not self.trail or self.trail[-1][1:] != now:
            self.trail.append((self.t, *now))


class Bot:
    """정해진 대로 하는 사람들. mode 는 로비에서 고를 방식의 id(없으면 첫 방식), good 은 (사람, 방 번호, 몇 번째 해 보는지) → 깰지 말지."""

    def __init__(self, w: World, mode=None, good=lambda who, n, k: True):
        self.w, self.good, self.tried = w, good, collections.Counter()
        self.mode = 1 + next((i for i, m in enumerate(w.d["modes"]) if m["id"] == mode), 0)

    def go(self, who, where):
        for u in self.w.find(who, self.w.d["runner"]):
            u[2:] = [*self.w.middle(where), None]

    def play(self, limit=40000, each=None):
        w = self.w
        while len(w.ended) < len(w.present) and w.t < limit:
            if w.t % 3 == 0:
                for who in [p for p in w.present if p not in w.ended]:
                    self.think(who)
            if each:
                each(w)
            w.step()
        return w

    def think(self, who):
        w, n = self.w, self.w.var("stage")
        if w.var("phase") == rules.LOBBY:
            return self.go(who, f"lobby mode{self.mode}") if "lobby" in w.d else None
        if w.var("phase") != rules.PLAY or w.var("ok", who) or not w.find(who, w.d["runner"]):
            return None
        m, b = w.d["rooms"][n - 1], w.var("in", who)
        if m["kind"] == "bays":
            i = [p for p in w.present if p not in w.ended].index(who) + 1
            spot = f"r{n} bay{i}"
            hot = any(math.dist(u[2:4], w.middle(spot)) < 3 for u in w.find(rules.SYSTEM, m["units"]["raider"]))
            return self.go(who, f"r{n} back" if hot and self.good(who, n, 0) else spot)
        if m["kind"] == "raid" and not b:
            self.tried[who, n] += 1
            return self.go(who, f"r{n} door1")
        if not 1 <= b <= 7:
            for i in range(1, len(m["doors"]) + 1):
                if not w.var(f"busy{i}"):
                    self.tried[who, n] += b != rules.FALLEN
                    return self.go(who, f"r{n} door{i}")
            return None
        return getattr(self, m["kind"])(who, n, b, m, m["units"], self.good(who, n, self.tried[who, n]))

    def order(self, who, n, b, m, u, good):
        w, at = self.w, f"r{n}b{b} "
        if w.var("step", who) == 1 and w.find(who, u["maker"], at + "arena"):
            left = [t for t in several(u["types"]) if w.find(rules.SYSTEM, t, at + "board")]
            none = [t for t in several(u["types"]) if t not in left]
            if left and (good or none) and u["maker"] in NESTS:
                w.drop(w.find(who, "Zerg Larva", at + "yard")[:1])
            if left and (good or none):
                w.units.append([who, left[0] if good else none[0], *w.middle(at + "yard"), None])

    def pick(self, who, n, b, m, u, good):
        w = self.w
        if w.var("step", who) == 1:
            w.drop(w.find(rules.SYSTEM, u["target" if good else "decoy"], f"r{n}b{b} arena")[:1])

    def siege(self, who, n, b, m, u, good):
        w, at = self.w, f"r{n}b{b} "
        for t in w.find(who, u["hero"], at + "arena"):
            if good and w.var("clock", who) > 20:
                t[1], t[2:4] = SIEGED[u["hero"]], w.middle(at + "finish")
            elif not good:
                t[2:4] = w.middle(at + "zone1")

    def kite(self, who, n, b, m, u, good):
        w, arena = self.w, f"r{n}b{b} arena"
        if good:
            w.drop([x for f in several(u["foe"]) for x in w.find(rules.SYSTEM, f, arena)][:1])
        else:
            w.drop([x for h in several(u["hero"]) for x in w.find(who, h, arena)])

    raid = kite

    def gun(self, who, n, b, m, u, good):
        if good:
            self.w.drop([x for f in several(u["foe"]) for x in self.w.find(rules.SYSTEM, f, f"r{n}b{b} arena")][:2])

    def mine(self, who, n, b, m, u, good):
        w = self.w
        if w.var("clock", who) > m["calm"] + 1:
            if not good:                     # 마인이 터졌다
                w.drop(w.find(who, w.d["runner"]))
            elif w.var("aux", who):
                self.go(who, f"r{n}b{b} side{w.var('aux', who)}")

    def sync(self, who, n, b, m, u, good):
        if good:
            self.go(who, f"r{n}b{b} pad{self.w.var('aux', who)}")


def run(d, stats, present=(1,), mode=None, good=lambda who, n, k: True, seed=0, limit=40000, each=None, extra="", neutral=True) -> World:
    import recipe
    text = recipe.triggers(d, extra)
    w = World(d, stats, text, recipe.locations(d), recipe.fixed_units(d), present, seed, neutral)
    return Bot(w, mode, good).play(limit, each)
