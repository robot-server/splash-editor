#!/usr/bin/env python3
"""난이도 모의. 게임을 돌리는 것이 아니라 규칙과 수치만 거칠게 흉내 낸다.

    python3 simulate.py                  # 방식별, 인원별 표
    python3 simulate.py --games 20 --boss-hp 120

플레이어마다 두 무리(세포 무리, 진화한 무리)가 한 점으로 움직인다. 유닛끼리 막는 것, 지형에 걸리는 것,
스플래시를 피하는 조작은 없다. 속도는 게임에서 알려진 값(Fastest)이고 피해는 데이터의 값이다.
"""
from __future__ import annotations

import argparse
import copy
import math
import random
import statistics

import recipe
import terrain

DT = .25
FPS = 23.8
AIR = "fly"
# 한 프레임에 가는 픽셀, 공격 간격(프레임), 사거리(타일), 피해 종류, 크기, 하늘을 때리나, 스플래시로 맞는 수
UNITS = {
    "Zerg Hydralisk": (3.7, 15, 4, "e", 2, 1, 1), "Zerg Zergling": (5.5, 8, .5, "n", 1, 0, 1),
    "Protoss Dragoon": (5.0, 30, 4, "e", 3, 1, 1), "Devouring One (Zergling)": (8.2, 8, .5, "n", 1, 0, 1),
    "Zerg Ultralisk": (5.1, 15, .8, "n", 3, 0, 1), "Fenix (Dragoon)": (5.0, 22, 6, "e", 3, 1, 1),
    "Protoss Archon": (5.0, 20, 2, "n", 3, 1, 2.2), "Torrasque (Ultralisk)": (7.7, 15, .8, "n", 3, 0, 1),
    "Scantid (Desert)": (1, 99, 0, "n", 1, 0, 1), "Zerg Broodling": (6, 15, .5, "n", 1, 0, 1),
    "Zerg Defiler": (4, 99, 0, "n", 2, 0, 1), "Zerg Drone": (5.0, 22, 1, "n", 1, 0, 1),
    "Hunter Killer (Hydralisk)": (5.5, 15, 5, "e", 2, 1, 1), "Zerg Mutalisk": (6.7, 30, 3, "n", 1, 1, 1.4),
    "Warbringer (Reaver)": (1.8, 60, 8, "n", 3, 0, 2.5),
    "Tassadar/Zeratul (Archon)": (5.0, 20, 2, "n", 3, 1, 2.2),
}
FLYERS = {"Zerg Mutalisk"}
FORDS = {("shore", "meadow"): ((26, 65), (70, 65)), ("meadow", "rocks"): ((16, 35), (80, 35))}
LEVEL = ("shore", "meadow", "rocks")

# 노는 방식: 처음 진화하기 전에 모을 세포, 남겨 둘 세포, 갖추고 싶은 것(앞에서부터), 매머드로 합칠 둘
BOTH = [("lizard", 3), ("spider", 1)]
PLANS = {
    "늘리기만": (24, 0, [], ()),
    "도마뱀만": (8, 4, [("lizard", 99)], ()),
    "가시거미만": (8, 4, [("spider", 99)], ()),
    "승냥이만": (8, 4, [("wolf", 99), ("lizard", 99)], ()),
    "해파리만": (8, 4, [("jelly", 99), ("spider", 99)], ()),
    "빠른 쪽만": (8, 4, [("lizard", 3), ("rhino", 1), ("wolf", 99), ("rhino", 99), ("lizard", 99)], ()),
    "먼 쪽만": (8, 4, [("spider", 2), ("venom", 1), ("jelly", 99), ("venom", 99), ("spider", 99)], ()),
    "두 갈래, 합치지 않음": (8, 4, [*BOTH, ("rhino", 1), ("venom", 99), ("rhino", 99), ("wolf", 99), ("jelly", 99),
                           ("lizard", 99), ("spider", 99)], ()),
    "두 갈래, 다 키우고 합침": (8, 4, [*BOTH, ("rhino", 1), ("venom", 99), ("rhino", 99), ("mammoth", 1), ("jelly", 99),
                             ("wolf", 99), ("mammoth", 99)], ("rhino", "venom")),
    "두 갈래, 보이는 대로 합침": (8, 4, [*BOTH, ("wolf", 3), ("jelly", 1), ("mammoth", 99)], ("wolf", "jelly")),
    "세포를 다 써서 빨리": (4, 0, [*BOTH, ("rhino", 1), ("venom", 99), ("rhino", 99), ("mammoth", 1), ("jelly", 99),
                          ("wolf", 99), ("mammoth", 99)], ("rhino", "venom")),
}


def level(y):
    return 0 if y >= 65 else 1 if y >= 35 else 2


def route(a, b):
    """물을 돌아가는 길. 건널목 가운데 가까운 쪽을 지난다."""
    points = [a]
    la, lb = level(a[1]), level(b[1])
    step = 1 if lb > la else -1
    for k in range(la, lb, step):
        gate = FORDS[(LEVEL[min(k, k + step)], LEVEL[max(k, k + step)])]
        points.append(min(gate, key=lambda g: math.dist(points[-1], g) + math.dist(g, b)))
    return points + [b]


def length(points):
    return sum(math.dist(p, q) for p, q in zip(points, points[1:]))


class Body:
    __slots__ = ("role", "hp", "sh", "max", "smax", "arm", "dmg", "spd", "cd", "rng", "kind", "size", "aa", "splash",
                 "fly", "food", "pos", "goal", "wait")

    def __init__(self, spec, food=0, pos=None):
        spd, cd, self.rng, self.kind, self.size, self.aa, self.splash = UNITS[spec["unit"]]
        self.role, self.food, self.pos, self.goal, self.wait = spec["id"], food, pos, 0, 0
        self.hp = self.max = spec["hp"]
        self.sh = self.smax = spec.get("shields", 0)
        self.arm, self.dmg = spec.get("armor", 0), spec.get("damage", 0)
        self.spd, self.cd = spd * FPS / 32, cd / FPS
        self.fly = spec["unit"] in FLYERS

    def dps(self, foe):
        if not self.dmg or (foe.fly and not self.aa):
            return 0
        mult = {1: .5, 2: .75, 3: 1}[foe.size] if self.kind == "e" else 1
        return max(.5, (self.dmg - foe.arm) * mult) / self.cd

    def hurt(self, amount):
        take = min(self.sh, amount)
        self.sh -= take
        self.hp -= amount - take


class Squad:
    def __init__(self, pos):
        self.pos, self.units, self.path, self.goal, self.hide = pos, [], [], None, 0
        self.prey, self.think = None, 0

    def go(self, target, dt):
        """길을 따라 간다. 닿으면 True."""
        if self.goal is None or math.dist(self.goal, target) > .7:
            self.goal, self.path = target, route(self.pos, target)[1:]
        left = min((u.spd for u in self.units), default=3) * dt
        while self.path and left > 0:
            d = math.dist(self.pos, self.path[0])
            if d <= left:
                self.pos, left = self.path.pop(0), left - d
            else:
                t = left / d
                self.pos = tuple(a + (b - a) * t for a, b in zip(self.pos, self.path[0]))
                left = 0
        return not self.path


class Game:
    def __init__(self, plans, seed, care=.85, tree=None, wild=None, rules=None):
        self.rng = random.Random(seed)
        self.tree = {n["id"]: n for n in (tree or recipe.data("tree.json"))}
        self.wild, self.rules = wild or recipe.data("creatures.json"), rules or recipe.data("rules.json")
        self.n, self.t, self.care = len(plans), 0.0, care
        self.foes, self.clock, self.spot = [], {}, {}
        self.players = [{"plan": PLANS[p], "made": {}, "food": self.rules["start_food"], "eggs": [], "ate": 0,
                         "cells": Squad(recipe.SPAWN), "army": Squad(recipe.SPAWN), "back": 0, "log": {}}
                        for p in plans]
        for p in self.players:
            p["cells"].units = [Body(self.tree["cell"])]
        for g in self.wild["prey"]:
            for s in g["spots"]:
                self.spawn(g, s)
        for h in self.wild["hunters"]:
            self.clock[h["id"]] = h["every"] - 15
        b = self.wild["boss"]
        self.king = Body(b, 0, tuple(b["den"]))
        self.king.hp = self.king.max = b["hp"] * b["percent"][self.n - 1] / 100
        self.wake = self.rules["wake_clock"] * recipe.scmap.GAME_TIME_UNIT
        self.nest = self.rules["nest_hp"]
        self.lost_units = 0

    def spawn(self, g, spot):
        stats = STATS[g["unit"]]
        self.foes.append(Body(g, recipe.food_of(stats), tuple(spot)))

    # --- 자연 ---

    def nature(self):
        for g in [*self.wild["prey"], *self.wild["hunters"]]:
            cap, gid = g["count"][self.n - 1], g["id"]
            self.clock[gid] = self.clock.get(gid, 0) + DT
            if self.clock[gid] >= g["every"] * g["count"][0] / cap and sum(f.role == gid for f in self.foes) < cap:
                self.clock[gid] = 0
                spots = g.get("spots") or [g["route"][0]]
                self.spot[gid] = (self.spot.get(gid, -1) + 1) % len(spots)
                self.spawn(g, spots[self.spot[gid]])
        routes = {h["id"]: h["route"] for h in self.wild["hunters"]}
        squads = [s for p in self.players for s in (p["cells"], p["army"]) if s.units]
        for f in self.foes:
            if f.role in routes:
                prey = [s for s in squads if not s.hide and math.dist(s.pos, f.pos) < 7]
                if prey:
                    s = min(prey, key=lambda q: math.dist(q.pos, f.pos))
                    self.chase(f, s)
                else:
                    f.pos, there = self.walk(f, tuple(routes[f.role][f.goal]))
                    if there:
                        f.goal = (f.goal + 1) % len(routes[f.role])
            elif f.dmg:
                near = [s for s in squads if not s.hide and math.dist(s.pos, f.pos) < 3]
                if near:
                    self.chase(f, near[0])

    def walk(self, f, to):
        d, step = math.dist(f.pos, to), f.spd * DT
        if d <= step:
            return to, True
        return tuple(a + (b - a) * step / d for a, b in zip(f.pos, to)), False

    def chase(self, f, squad):
        if math.dist(f.pos, squad.pos) > f.rng + 1:
            f.pos, _ = self.walk(f, squad.pos)
            return
        for _ in range(max(1, round(f.splash))):
            if squad.units:
                # 때리기 쉬운 앞쪽부터 맞는다
                u = max(self.rng.sample(squad.units, min(2, len(squad.units))), key=lambda q: q.hp + q.sh)
                u.hurt(f.dps(u) * DT * (f.splash / max(1, round(f.splash))))
        before = len(squad.units)
        squad.units = [u for u in squad.units if u.hp > 0]
        self.lost_units += before - len(squad.units)

    # --- 사람 ---

    def power(self, units, foe):
        return sum(u.dps(foe) for u in units)

    def fight(self, squad, foe, mates=()):
        """이 싸움에서 잃을 것(체력 비율)과 걸리는 시간."""
        mine = self.power(squad.units, foe)
        if not mine:
            return 9, 999
        near = [f for f in self.foes if f.dmg and f.food >= 5 and f is not foe and math.dist(f.pos, foe.pos) < 6]
        secs = (foe.hp + foe.sh) / mine + sum((f.hp + f.sh) / max(1, self.power(squad.units, f)) for f in near)
        body = sum(u.hp + u.sh for u in squad.units)
        taken = sum(statistics.fmean(f.dps(u) for u in squad.units) * min(f.splash, len(squad.units)) * secs
                    for f in [foe, *near])
        return taken / body, secs

    def flee(self, squad):
        """질 싸움이면 피한다. 작으면 수풀로, 크면 멀리."""
        for f in self.foes:
            if not f.dmg or f.food < 5 or math.dist(f.pos, squad.pos) >= 9:
                continue
            loss = self.fight(squad, f)[0]
            if loss == 9:                    # 못 때리는 것이면 맞기만 해도 버틸 만한지 본다
                loss = 20 * statistics.fmean(f.dps(u) for u in squad.units) / sum(u.hp + u.sh for u in squad.units)
            if loss > .55 and self.rng.random() < self.care:
                if all(self.tree[u.role].get("hides", u.role == "cell") for u in squad.units):
                    bush = min(recipe.BUSHES, key=lambda b: math.dist(b, squad.pos))
                    squad.hide = int(squad.go(bush, DT))
                else:
                    squad.go(min(((48, 78), (48, 57), (30, 47), (66, 47)),
                                 key=lambda q: math.dist(q, squad.pos) - 1.5 * math.dist(q, f.pos)), DT)
                return True
        squad.hide = 0
        return False

    def hunt(self, p, squad, reach):
        if not squad.units or self.flee(squad):
            return
        squad.think -= DT
        target = squad.prey if squad.think > 0 and squad.prey and squad.prey.hp > 0 else None
        best = 0
        for f in self.foes if target is None else ():
            lv = level(f.pos[1])
            if lv > reach:
                continue
            loss, secs = self.fight(squad, f)
            if loss > .5:
                continue
            travel = length(route(squad.pos, f.pos)) / min(u.spd for u in squad.units)
            worth = f.food * (1 - loss) / (travel + secs + .7)
            if worth > best:
                best, target = worth, f
        if squad.think <= 0:
            squad.think = 1.5
        squad.prey = target
        if target is None:
            squad.think = min(squad.think, .5)
            squad.go((48, 78) if reach == 0 else (48, 57), DT)
            return
        near = max(u.rng for u in squad.units) + .5
        if math.dist(squad.pos, target.pos) > near:
            squad.go(target.pos, DT)
            return
        self.strike(p, squad, target)

    def strike(self, p, squad, target):
        dealt = self.power(squad.units, target) * DT * EFFORT
        target.hurt(dealt)
        spill = sum(u.dps(target) * (u.splash - 1) for u in squad.units) * DT * EFFORT
        for f in self.foes:
            if spill > 0 and f is not target and math.dist(f.pos, target.pos) < 2:
                f.hurt(spill)
                spill = 0
        for f in [f for f in self.foes if f.hp <= 0]:
            self.foes.remove(f)
            p["food"] += f.food
            p["ate"] += f.food

    def next_node(self, p, target):
        """target 을 만들려면 지금 무엇부터 만들어야 하나."""
        node = self.tree[target]
        needs = node.get("needs") or {k: node["needs_two"][k] for k in p["plan"][3]}
        for k, n in needs.items():
            if k != "cell" and sum(u.role == k for u in p["army"].units) < n:
                return self.next_node(p, k)
        return node, needs

    def grow(self, p):
        """먹이를 어디에 쓸지 정한다. 갖추고 싶은 것 가운데 모자란 첫 번째를 향해 간다."""
        first, keep, order, _ = p["plan"]
        cells, army = p["cells"], p["army"]
        p["eggs"] = [e - DT for e in p["eggs"]]
        while p["eggs"] and p["eggs"][0] <= 0:
            p["eggs"].pop(0)
            cells.units += [Body(self.tree["cell"]), Body(self.tree["cell"])]
        total = len(cells.units) + 2 * len(p["eggs"])
        node, needs = None, {}
        made = p["made"]
        for want, n in order:
            have = sum(u.role == want for u in army.units)
            if have + self.tree[want].get("gives", 1) <= min(n, self.tree[want]["limit"]) and not (made.get(want) and want in ("lizard", "spider") and len(order) > 1):
                node, needs = self.next_node(p, want)
                break
        target = first if not p["log"] else keep + 4
        if total < target or not node:
            if p["food"] >= self.rules["clone_food"] and cells.units and total < 24:
                p["food"] -= self.rules["clone_food"]
                cells.units.pop()
                p["eggs"].append(self.rules["clone_seconds"] / 1.6 + .5)
        if not node or p["food"] < node["food"]:
            return None
        squad = cells if "cell" in needs else army
        if any(sum(u.role == k for u in squad.units) < n for k, n in needs.items()):
            return None
        if "cell" in needs and total < target:
            return None
        if self.flee(squad):
            return squad
        if squad.go(tuple(node["pad"]), DT):
            p["food"] -= node["food"]
            for k, n in needs.items():
                for u in [u for u in squad.units if u.role == k][:n]:
                    squad.units.remove(u)
            if not army.units:
                army.pos, army.goal = squad.pos, None
            army.units += [Body(node) for _ in range(node.get("gives", 1))]
            made[node["id"]] = made.get(node["id"], 0) + 1
            p["log"].setdefault(node["id"], self.t)
        return squad

    def step(self):
        self.t += DT
        awake = self.t >= self.wake
        self.nature()
        for p in self.players:
            if not p["cells"].units and not p["eggs"]:
                p["back"] += DT
                if p["back"] >= self.rules["rebirth_seconds"]:
                    p["cells"].units, p["cells"].pos, p["back"] = [Body(self.tree["cell"])], recipe.SPAWN, 0
                    p["cells"].goal = None
            else:
                p["back"] = 0
            busy = self.grow(p)
            stage = max((self.tree[u.role]["stage"] for u in p["army"].units), default=0)
            for squad, reach in ((p["cells"], 0), (p["army"], min(2, max(0, stage - 1)))):
                for u in squad.units:
                    if self.tree[u.role]["unit"].startswith("Zerg") or "Zergling" in self.tree[u.role]["unit"]:
                        u.hp = min(u.max, u.hp + .4 * DT)
                    u.sh = min(u.smax, u.sh + .7 * DT)
                if squad is busy or not squad.units:
                    continue
                if self.t >= self.wake - 25 and squad is p["army"]:
                    self.guard(p, squad)
                else:
                    self.hunt(p, squad, reach)
        if awake:
            self.advance_king()
        return self.nest > 0 and self.king.hp > 0

    def guard(self, p, squad):
        if math.dist(squad.pos, self.king.pos) < max(u.rng for u in squad.units) + 1.5 and self.t >= self.wake:
            self.king.hurt(self.power(squad.units, self.king) * DT * EFFORT)
        elif self.t >= self.wake and math.dist(squad.pos, self.king.pos) < 14:
            squad.go(self.king.pos, DT)
        else:
            squad.go((48, 80), DT)

    def advance_king(self):
        k = self.king
        near = [s for p in self.players for s in (p["army"], p["cells"])
                if s.units and math.dist(s.pos, k.pos) < 7]
        if near:
            self.chase(k, min(near, key=lambda s: math.dist(s.pos, k.pos)))
            return
        stops = self.wild["boss"]["route"]
        if k.goal < len(stops):
            k.pos, there = self.walk(k, tuple(stops[k.goal]))
            k.goal += there
        else:
            self.nest -= k.dmg / k.cd * DT

    def play(self):
        while self.step() and self.t < self.wake + 300:
            pass
        return self.king.hp <= 0


EFFORT = .8          # 때릴 수 있는 시간 가운데 실제로 때리는 비율
STATS: dict = {}


def load_stats():
    for name, row in recipe.unit_stats().items():
        STATS[name] = STATS[recipe.trigger_name(name)] = row


def report(plans, games, **kw):
    runs = []
    for seed in range(games):
        g = Game(plans, seed, **{k: copy.deepcopy(v) if k in ("tree", "wild", "rules") else v for k, v in kw.items()})
        g.won = g.play()
        runs.append(g)
    wins = sum(g.won for g in runs)
    firsts = {}
    for g in runs:
        for p in g.players:
            for k, v in p["log"].items():
                firsts.setdefault(k, []).append(v)
    mid = lambda v: statistics.median(v)
    log = " ".join(f"{k}{mid(v) / 60:.1f}" for k, v in sorted(firsts.items(), key=lambda kv: mid(kv[1])))
    king = mid([max(0, g.king.hp) / g.king.max for g in runs])
    return (f"{wins}/{games}", f"{king:.0%}", f"{mid([g.t for g in runs]) / 60:.1f}분",
            f"{mid([p['ate'] for g in runs for p in g.players]):.0f}", log)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--games", type=int, default=4)
    ap.add_argument("--boss-hp", type=int, default=100)
    ap.add_argument("--seats", type=int, choices=(1, 2, 3, 4), help="이 인원만")
    ap.add_argument("--plan", action="append", help="이 방식만 (혼자일 때)")
    ap.add_argument("--care", type=float, help="위험을 피할 확률 (0~1). 안 주면 .9 와 .5 를 본다")
    ap.add_argument("--wake", type=int, help="왕이 깨어나는 시계")
    args = ap.parse_args()
    load_stats()
    wild = recipe.data("creatures.json")
    wild["boss"]["hp"] = wild["boss"]["hp"] * args.boss_hp // 100
    rules = recipe.data("rules.json")
    rules["wake_clock"] = args.wake or rules["wake_clock"]
    print("인원 | 방식 | 피할 확률 | 이긴 판 | 왕 남은 체력 | 끝난 때 | 먹은 양 | 처음 진화한 때(분)", flush=True)
    if args.seats in (None, 1):
        for name in args.plan or PLANS:
            for care in [args.care] if args.care is not None else (.9, .5):
                print("1 |", name, "|", care, "|",
                      " | ".join(report([name], args.games, care=care, wild=wild, rules=rules)), flush=True)
    mix = ["두 갈래, 다 키우고 합침", "두 갈래, 보이는 대로 합침"] * 2
    for n in (2, 3, 4):
        if args.seats in (None, n):
            for label, team in (("모두 두 갈래로 합침", mix[:n]), ("모두 합치지 않음", ["두 갈래, 합치지 않음"] * n),
                                ("한 사람만 한 갈래", [*mix[:n - 1], "빠른 쪽만"])):
                for care in (.9, .5):
                    print(n, "|", label, "|", care, "|",
                          " | ".join(report(team, args.games, care=care, wild=wild, rules=rules)), flush=True)


if __name__ == "__main__":
    main()
