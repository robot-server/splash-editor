"""트리거 글을 그대로 읽어 바퀴마다 돌려 본다. 지형과 전투는 없고 진행·승패·보급만 본다.

유닛은 (주인, 종류, 로케이션 이름) 으로만 안다. 싸우고 걷는 일은 PLAY 의 각본이 대신한다.
난이도는 balance.py 가 본다.
"""
from __future__ import annotations

import random
import re

import rules

COMPARE = {"Exactly": lambda a, b: a == b, "At least": lambda a, b: a >= b, "At most": lambda a, b: a <= b}
LINE = re.compile(r"^\t([A-Z][A-Za-z ]+?)\((.*)\);$", re.M)
QUIET = {"Center View", "Play WAV", "Minimap Ping", "Move Location", "Order", "Set Alliance Status", "Wait",
         "Set Mission Objectives", "Set Invincibility", "Preserve Trigger"}


def split_args(text: str) -> list[str]:
    """따옴표 안의 쉼표를 건드리지 않고 인자를 나눈다."""
    parts = re.findall(r'"(?:\\.|[^"\\])*"|[^,\s][^,"]*', text)
    return [p.strip().strip('"') for p in parts]


def parse(text: str) -> list[dict]:
    out = []
    for block in re.findall(r"^Trigger\(.*?^\}", text, re.M | re.S):
        conds, acts = block.split("\nActions:\n")
        acts = [(k, split_args(a)) for k, a in LINE.findall(acts)]
        out.append({"who": re.findall(r'"([^"]+)"', block[:block.index("{")]), "keep": ("Preserve Trigger", []) in acts,
                    "if": [(k, split_args(a)) for k, a in LINE.findall(conds)],
                    "do": [a for a in acts if a[0] not in QUIET]})
    return out


class World:
    def __init__(self, text: str, game: dict, present, seed=0):
        self.g, self.rng, self.present = game, random.Random(seed), [f"Player {p}" for p in present]
        self.unit = {r: s["unit"] for r, s in game["roles"].items()}
        order = {p: [] for p in [*self.present, rules.PROPS, rules.SYSTEM]}
        for t in parse(text):
            for p in t["who"]:
                if p in order:
                    order[p].append([t, True])
        self.order = order
        self.deaths, self.switch, self.stock, self.units = {}, {}, {}, []
        self.clock, self.t, self.ended, self.said = 0, 0, {}, []
        for p in self.present:
            self.units.append([p, self.unit["radio"], "radio"])
        for n, s in enumerate(game["stages"], 1):
            self.units.append([rules.PROPS, "Protoss Flag Beacon", f"s{n} crate"])
            if "sensor" in s:
                self.units.append([rules.SYSTEM, self.unit["sensor"], f"s{n} sensor"])
            if s["kind"] == "swarm":
                self.units += [[rules.SYSTEM, self.unit["battery"], f"s{n} gun{i}"]
                               for i, (_p, least) in enumerate(rules.batteries(s), 1) if least == 1]
        self.cores = {f"s{n} core": self.core(n, s) for n, s in enumerate(game["stages"], 1) if "core" in s}

    @staticmethod
    def core(n, s):
        x, y, w, h = s["core"]
        return {f"s{n} gun{i}" for i, (p, _l) in enumerate(rules.batteries(s), 1) if x <= p[0] < x + w and y <= p[1] < y + h}

    # --- 들여다보기 ---
    def var(self, name):
        return self.deaths.get((rules.SYSTEM, rules.VARS[name]), 0)

    def at(self, spot, where):
        return where == "Anywhere" or spot == where or (where.endswith(" zone") and spot.startswith(where[:-4])) \
            or spot in self.cores.get(where, ())

    def find(self, owner, unit, where="Anywhere"):
        return [u for u in self.units if u[0] == owner and unit in (u[1], "Any unit") and self.at(u[2], where)]

    def drop(self, owner, unit, where="Anywhere", n=None):
        for u in self.find(owner, unit, where)[:n]:
            self.units.remove(u)

    # --- 한 바퀴 ---
    def test(self, me, kind, a):
        if kind == "Always":
            return True
        if kind == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        if kind == "Countdown Timer":
            return COMPARE[a[0]](self.clock, int(a[1]))
        who = me if a[0] == "Current Player" else a[0]
        if kind == "Deaths":
            return COMPARE[a[2]](self.deaths.get((who, a[1]), 0), int(a[3]))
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
            self.switch[a[0]] = self.rng.random() < .5
        elif kind == "Set Countdown Timer":
            self.clock = self.change(self.clock, a[0], int(a[1]))
        elif kind in ("Victory", "Defeat"):
            self.ended[me] = kind
        elif kind == "Display Text Message":
            self.said.append((me, a[1]))
        else:
            who = me if a[0] == "Current Player" else a[0]
            if kind == "Set Deaths":
                self.deaths[who, a[1]] = self.change(self.deaths.get((who, a[1]), 0), a[2], int(a[3]))
            elif kind == "Set Resources":
                self.stock[who, a[3]] = self.change(self.stock.get((who, a[3]), 0), a[1], int(a[2]))
            elif kind == "Create Unit":
                self.units += [[who, a[1], a[3]] for _ in range(int(a[2]))]
            elif kind in ("Kill Unit", "Remove Unit"):
                self.drop(who, a[1])
            elif kind in ("Kill Unit At Location", "Remove Unit At Location"):
                self.drop(who, a[1], a[3], None if a[2] == "All" else int(a[2]))
            elif kind == "Move Unit":
                for u in self.find(who, a[1], a[3]):
                    u[2] = a[4]
            elif not kind.startswith("Modify Unit"):
                raise ValueError(f"모르는 동작 {kind}")

    def step(self):
        self.t += 1
        if self.t % 8 == 0 and self.clock:
            self.clock -= 1
        for who, items in self.order.items():
            for item in items:
                t, live = item
                if live and all(self.test(who, k, a) for k, a in t["if"]):
                    item[1] = t["keep"]
                    for k, a in t["do"]:
                        self.act(who, k, a)


# --- 각본: 섬 하나를 푸는 손놀림. 바퀴마다 불린다 ---

def _all(w, role, where):
    for u in w.units:
        if u[0] in w.present and u[1] == w.unit[role]:
            u[2] = where


def _bombs(w, n, s):
    if w.var("beat") > 20:
        _all(w, "runner", f"s{n} goal")


def _memory(w, n, s):
    if w.var("mode") == 3:
        want = w.var(rules.MEMO[w.var("step") - 1]) if 1 <= w.var("step") <= len(rules.MEMO) else 0
        if want:
            w.find(w.present[0], w.unit["crew"])[0][2] = f"s{n} pad{want}"


def _kite(w, n, s):
    if w.var("sub") > 60:
        w.drop(rules.SYSTEM, "Any unit", f"s{n} den", 1)


def _stealth(w, n, s):
    _all(w, "sneak", f"s{n} charger1" if w.var("beat") < 60 else f"s{n} goal")


def _hold(w, n, s):
    mine = [u for u in w.units if u[0] in w.present and u[1] == w.unit["holder"]]
    for i, u in enumerate(mine):
        u[2] = f"s{n} pad{i % len(s['pads']) + 1}"
    w.drop(rules.SYSTEM, w.unit["swarm"], f"s{n} zone", 1)


def _lure(w, n, s):
    beasts = w.find(rules.SYSTEM, w.unit["beast"])
    i = w.var("round") % len(s["traps"]) + 1
    _all(w, "bait", f"s{n} lever{i}")
    if beasts and w.var(rules.MEMO[i - 1]) > s["rest"] + 10:
        beasts[0][2] = f"s{n} trap{i}"


def _swarm(w, n, s):
    if w.var("beat") % 20 == 0:
        for spot in w.cores[f"s{n} core"]:
            if w.find(rules.SYSTEM, w.unit["battery"], spot):
                return w.drop(rules.SYSTEM, w.unit["battery"], spot)


def _ferry(w, n, s):
    if w.var("beat") % 6 == 0:
        for p in w.present:
            for u in w.find(p, w.unit["crew"]):
                if "islet" in u[2]:
                    u[2] = f"s{n} deck"
                    break


PLAY = {"bombs": _bombs, "memory": _memory, "kite": _kite, "stealth": _stealth,
        "hold": _hold, "lure": _lure, "swarm": _swarm, "ferry": _ferry}


def play(text, game, present=(1,), seed=0, clumsy=None, hook=None, limit=20000):
    """끝까지 돌린다. clumsy(w, 섬 번호) 가 참이면 그 바퀴에는 아무것도 안 한다."""
    w = World(text, game, present, seed)
    w.trail = []                             # (바퀴, 섬, 단계) 가 바뀐 기록
    while len(w.ended) < len(w.present) and w.t < limit:
        n = w.var("stage")
        if w.var("phase") == rules.FIGHT and not (clumsy and clumsy(w, n)):
            PLAY[game["stages"][n - 1]["kind"]](w, n, game["stages"][n - 1])
        if hook:
            hook(w)
        w.step()
        now = (w.var("stage"), w.var("phase"))
        if now[1] in (rules.FIGHT, rules.CLEARED, rules.FAILED, rules.WON, rules.LOST) and (not w.trail or w.trail[-1][1:] != now):
            w.trail.append((w.t, *now))
    return w
