"""트리거 글을 그대로 읽어 바퀴마다 돌려 본다. 진행, 승패, 점수, 안내가 도배되지 않는지를 본다.

게임이 무시하는 것도 따라 한다: 안 쓰는 자리, 빈 사람 자리, 나갔거나 끝난 사람, P9~P12 를 가리킨 동작은 아무 일도 하지
않고 읽으면 0 이다. 트리거로 못 만드는 유닛(unmade)은 안 나온다. 그런 줄은 lost 에 모은다. 지형과 전투는 없다. 유닛은 자리만 있고, 적을 잡는 일은 play 의 각본이 대신한다. 난이도는 balance.py 가 본다.
"""
from __future__ import annotations

import random
import re

import rules

COMPARE = {"Exactly": lambda a, b: a == b, "At least": lambda a, b: a >= b, "At most": lambda a, b: a <= b}
LINE = re.compile(r"^\t([A-Z][A-Za-z ]+?)\((.*)\);$", re.M)
QUIET = {"Center View", "Play WAV", "Minimap Ping", "Set Alliance Status", "Wait", "Set Mission Objectives", "Preserve Trigger",
         "Run AI Script", "Run AI Script At Location", "Leaderboard Computer Players", "Leader Board Points"}


def split_args(text: str) -> list[str]:
    """따옴표 안의 쉼표를 건드리지 않고 인자를 나눈다."""
    return [p.strip().strip('"') for p in re.findall(r'"(?:\\.|[^"\\])*"|[^,\s][^,"]*', text)]


def parse(text: str) -> list[dict]:
    out = []
    for block in re.findall(r"^Trigger\(.*?^\}", text, re.M | re.S):
        conds, acts = block.split("\nActions:\n")
        acts = [(k, split_args(a)) for k, a in LINE.findall(acts)]
        out.append({"who": re.findall(r'"([^"]+)"', block[:block.index("{")]), "keep": ("Preserve Trigger", []) in acts,
                    "if": [(k, split_args(a)) for k, a in LINE.findall(conds)], "do": [a for a in acts if a[0] not in QUIET]})
    return out


class World:
    """boxes 는 recipe.locations, fixed 는 recipe.fixed_units 가 준 것. 좌표는 타일이다."""

    def __init__(self, text, boxes, fixed, buildings, present=(1,), seed=0, unmade=()):
        self.rng, self.present = random.Random(seed), [f"Player {p}" for p in present]
        self.order = {p: [] for p in [*self.present, rules.PROPS, rules.SYSTEM]}
        for t in parse(text):
            for p in t["who"]:
                if p in self.order:
                    self.order[p].append([t, True])
        self.boxes = {k: list(v) for k, v in boxes.items()}
        self.buildings, self.unmade = buildings, unmade
        self.deaths, self.switch, self.score, self.stock = {}, {}, {}, {}
        self.memory = {}                     # EPD → 네 바이트. 적은 자리만 있다
        # [주인, 종류, x, y, 무적]
        self.units = [[f"Player {o}", n, x / 32, y / 32, s] for n, x, y, o, s in fixed if o > 6 or o in present]
        self.clock, self.t, self.ended, self.said, self.trail = 0, 0, {}, [], []
        self.gone, self.lost = [], set()     # 나간 사람, 게임이 무시한 (동작이나 조건, 자리, 유닛)

    def var(self, name):
        return self.deaths.get((rules.SYSTEM, rules.VARS[name]), 0)

    def leave(self, who):
        """도중에 나간다. 유닛은 중립이 되고 그 자리는 더 쓸 수 없다."""
        self.present.remove(who)
        self.gone.append(who)
        for u in self.units:
            if u[0] == who:
                u[0] = "Player 12"

    def live(self, who):
        return who in (rules.PROPS, rules.SYSTEM) or who in self.present and who not in self.ended

    def heeds(self, kind, a, who):
        """게임이 이 자리를 보는가. 세력은 살아 있는 사람만 센다."""
        if who == rules.TEAM or self.live(who):
            return True
        self.lost.add((kind, who, next((x for x in a[1:] if x[:1].isalpha()), "")))
        return False

    def inside(self, u, where):
        if where == "Anywhere":
            return True
        x, y, a, b = self.boxes[where]
        return x <= u[2] <= x + a and y <= u[3] <= y + b

    def find(self, who, unit, where="Anywhere"):
        owners = [p for p in self.present if p not in self.ended] if who == rules.TEAM else [who]
        return [u for u in self.units if u[0] in owners and (unit in (u[1], "Any unit") or unit == "Men" and u[1] not in self.buildings and u[1] != "Map Revealer")
                and self.inside(u, where)]

    def drop(self, *args, n=None):
        for u in self.find(*args)[:n]:
            self.units.remove(u)

    def put(self, units, where):
        x, y, a, b = self.boxes[where]
        for u in units:
            u[2:4] = x + a / 2, y + b / 2

    def test(self, me, kind, a):
        if kind == "Always":
            return True
        if kind == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        if kind == "Countdown Timer":
            return COMPARE[a[0]](self.clock, int(a[1]))
        who = me if a[0] == rules.ME else a[0]
        if not self.heeds(kind, a, who):
            n = {"Deaths": 2, "Score": 2, "Command": 2, "Bring": 3}[kind]
            return COMPARE[a[n]](0, int(a[n + 1]))
        if kind == "Deaths":
            return COMPARE[a[2]](self.deaths.get((who, a[1]), 0), int(a[3]))
        if kind == "Score":
            return COMPARE[a[2]](self.score.get((who, a[1]), 0), int(a[3]))
        if kind == "Command":
            return COMPARE[a[2]](len(self.find(who, a[1])), int(a[3]))
        if kind == "Bring":
            return COMPARE[a[3]](len(self.find(who, a[1], a[2])), int(a[4]))
        raise ValueError(f"모르는 조건 {kind}")

    @staticmethod
    def change(old, how, n):
        return n if how == "Set To" else old + n if how == "Add" else max(0, old - n)

    def act(self, me, kind, a):
        if kind == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5 if a[1] == "randomize" else a[1] == "set"
        elif kind == "Set Memory Masked":
            epd, value, mask = (int(a[i], 0) for i in (0, 2, 3))
            self.memory[epd] = self.memory.get(epd, 0) & ~mask | value & mask
        elif kind == "Set Countdown Timer":
            self.clock = self.change(self.clock, a[0], int(a[1]))
        elif kind in ("Victory", "Defeat"):
            self.ended[me] = kind
        elif kind == "Display Text Message":
            self.said.append((self.t, me, a[1]))
        else:
            who = me if a[0] == rules.ME else a[0]
            if not self.heeds(kind, a, who):
                return
            if kind == "Set Deaths":
                self.deaths[who, a[1]] = self.change(self.deaths.get((who, a[1]), 0), a[2], int(a[3]))
            elif kind == "Set Score":
                self.score[who, a[3]] = self.change(self.score.get((who, a[3]), 0), a[1], int(a[2]))
            elif kind == "Set Resources":
                self.stock[who, a[3]] = int(a[2])
            elif kind in ("Create Unit", "Create Unit with Properties"):
                if a[1] in self.unmade:      # 게임은 아무것도 안 만든다
                    self.lost.add((kind, who, a[1]))
                    return
                new = [[who, a[1], 0, 0, False] for _ in range(int(a[2]))]
                self.units += new
                self.put(new, a[3])
            elif kind in ("Kill Unit", "Remove Unit"):
                self.drop(who, a[1])
            elif kind in ("Kill Unit At Location", "Remove Unit At Location"):
                self.drop(who, a[1], a[3], n=None if a[2] == "All" else int(a[2]))
            elif kind == "Move Unit":
                self.put(self.find(who, a[1], a[3])[:None if a[2] == "All" else int(a[2])], a[4])
            elif kind == "Move Location":
                spot = self.find(who, a[1], a[2])
                if spot:
                    x, y, w, h = self.boxes[a[3]]
                    self.boxes[a[3]][:2] = spot[0][2] - w / 2, spot[0][3] - h / 2
            elif kind == "Set Invincibility":
                for u in self.find(who, a[1], a[2]):
                    u[4] = a[3] == "enabled"
            elif kind == "Order":
                pass                         # 걷는 데 걸리는 시간은 여기서 보지 않는다
            elif not kind.startswith("Modify Unit"):
                raise ValueError(f"모르는 동작 {kind}")

    def step(self):
        self.t += 1
        if self.t % rules.CLOCK == 0 and self.clock:
            self.clock -= 1
        for who, items in self.order.items():
            for item in items:
                t, live = item
                if live and who not in self.gone and who not in self.ended and all(self.test(who, k, a) for k, a in t["if"]):
                    item[1] = t["keep"]
                    for k, a in t["do"]:
                        self.act(who, k, a)
        now = (self.var("stage"), self.var("phase"))
        if not self.trail or self.trail[-1][1:] != now:
            self.trail.append((self.t, *now))


GOAL = {"barrage": "target", "bait": "target", "chase": "target", "unseen": "foe", "bomber": "boss", "kite": "foe", "raid": "gun", "storm": "foe",
        "minelay": "foe", "sweep": "foe", "towers": "boss", "brood": "boss", "recall": "target", "ace": "foe"}


def clear(w, m):
    """목표를 하나 이룬다. 무적인 적은 없애지 못한다. 버티는 섬은 폭격이 안 닿는 구석에 서고, 달리는 섬은 끝으로 간다."""
    if m["kind"] in ("shelling", "run"):
        men, spot = w.find(rules.TEAM, "Men", f"s{w.var('stage')} zone"), f"s{w.var('stage')} {'exit' if m['kind'] == 'run' else 'zone'}"
        x, y, *_ = w.boxes[spot]
        for u in men[:1] if m["kind"] == "run" else men:
            u[2:4] = x + .1, y + .1
        return
    owner = rules.PROPS if m["kind"] == "bait" else rules.SYSTEM
    left = [u for r in (GOAL[m["kind"]], "mix") if r in m["units"] for u in w.find(owner, m["units"][r], f"s{w.var('stage')} zone") if not u[4]]
    if left:
        w.units.remove(left[0])


def play(w: World, d: dict, move=clear, limit=60000) -> World:
    """끝까지 돌린다. 싸우는 동안 여섯 바퀴마다 move(w, 섬) 을 부른다."""
    while len(w.ended) < len(w.present) and w.t < limit:
        if w.var("phase") == rules.FIGHT and w.t % 6 == 0 and w.var("beat") > 12:
            move(w, d["missions"][w.var("stage") - 1])
        w.step()
    return w
