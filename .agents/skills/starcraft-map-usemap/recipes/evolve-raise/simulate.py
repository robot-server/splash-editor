#!/usr/bin/env python3
"""설계의 난이도 모의. 게임을 돌리는 것이 아니라 규칙과 수치만 거칠게 흉내 낸다.

    python3 simulate.py examples/swamp/design.json --games 10

사람마다 무리 하나가 먹이를 골라 다니며 먹고, 번식하고, 진화한다. 길이는 지형 파일에서 잰다.
유닛끼리 길을 막는 것, 물러나며 때리는 조작, 유닛이 멈칫하는 것은 없다. 무기 자료는 설치본에서 읽고,
이동 속도만 알려진 값(SPEED)을 쓴다. 사거리는 선택 항목 eud_forms 를 켰을 때만 센다.
"""
from __future__ import annotations

import argparse
import math
import os
import random
import statistics
from collections import deque

import recipe

FPS = 23.8
# 한 프레임에 가는 픽셀. 설치본 표로는 걸음 애니메이션으로 움직이는 유닛의 속도를 알 수 없어 BWAPI 의 속도 표에서 읽었다. 속도 업그레이드를
# 타고난 것은 OpenBW 의 update_unit_speed_upgrades 를 따른다: 헌터 킬러와 피닉스 질럿은 1.5배, 디바우링 원과 토라스크는 아니다
SPEED = {"Terran Vulture": 6.4, "Jim Raynor (Vulture)": 6.4, "Terran Goliath": 4.6, "Alan Schezar (Goliath)": 4.6,
         "Zerg Zergling": 5.5, "Devouring One (Zergling)": 5.5, "Zerg Ultralisk": 5.1, "Torrasque (Ultralisk)": 5.1,
         "Fenix (Zealot)": 6.0,
         "Zerg Hydralisk": 3.7, "Hunter Killer (Hydralisk)": 5.5, "Protoss Dragoon": 5.0, "Fenix (Dragoon)": 5.0,
         "Protoss Archon": 5.0, "Tassadar/Zeratul (Archon)": 5.0}
LIMIT = 60 * 60                               # 이때까지 안 끝나면 "안 끝남"
MEET = 1 / 55                                 # 무서운 동물 한 마리가 돌아다니다 1초에 나를 찾아낼 확률


class Map:
    """걷는 땅에서 두 자리 사이의 길이. 자리마다 한 번만 잰다."""

    def __init__(self, land):
        self.w, self.h = land.SIZE
        self.ok = [[bool(land.land(x, y)) for x in range(self.w)] for y in range(self.h)]
        self.memo: dict[tuple[int, int], dict] = {}

    def field(self, spot):
        spot = (int(spot[0]), int(spot[1]))
        if spot not in self.memo:
            seen, line = {spot: 0.0}, deque([spot])
            while line:
                x, y = line.popleft()
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    n = (x + dx, y + dy)
                    if 0 <= n[0] < self.w and 0 <= n[1] < self.h and n not in seen and self.ok[n[1]][n[0]]:
                        seen[n] = seen[(x, y)] + 1
                        line.append(n)
            self.memo[spot] = seen
        return self.memo[spot]

    def dist(self, a, b):
        """네 방향으로 센 걸음을 비스듬히 걷는 것에 맞춰 줄인다."""
        return self.field(b).get((int(a[0]), int(a[1])), 9999) * .8


class Kind:
    """한 종류의 능력치. 사람 것은 업그레이드만큼 더 세다."""

    def __init__(self, stats, spec):
        row = recipe.find_unit(stats, spec["unit"])
        gun = row if row["ground_weapon"] < 130 else {r["id"]: r for r in stats.values()}.get(row["subunit1"], row)
        self.id, self.hp, self.armor = spec["id"], spec["hp"], spec.get("armor", 0)
        self.damage, self.bonus = spec.get("damage", 0), spec.get("bonus", 0)
        self.food, self.size = spec.get("food", 0), row["size"]
        self.cool = max(1, gun["ground_cooldown"]) / FPS
        self.range, self.type = spec.get("range", gun["ground_range"] / 32), gun["ground_dmg_type"]
        self.hits = max(1, gun["ground_dmg_factor"] * gun["ground_hits"]) if self.damage else 1
        self.many = 2 if gun["splash_outer"] > 20 else 1
        self.speed = spec.get("speed", SPEED.get(row["name"], 4.0) * FPS / 32)

    def dps(self, foe, attack=0, guard=0):
        if not self.damage:
            return 0
        mult = {1: (0, .5, .75, 1), 2: (0, 1, .5, .25)}.get(self.type, (0, 1, 1, 1))[min(3, max(1, foe.size))]
        return self.hits * max(.5, (self.damage + attack * self.bonus - foe.armor - guard) * mult) / self.cool


def clash(mine, foes, attack, guard, seconds=90, reach=False):
    """두 무리가 끝까지 싸운다. [종류, 체력] 목록을 고치고 걸린 시간을 돌려준다.

    reach 면 멀리 쏘는 쪽이 상대가 걸어오는 동안 먼저 때린다. 선택 항목 eud_forms 를 켰을 때만 센다."""
    t, step = 0.0, .5
    if reach and mine and foes:
        first = []
        for side, other, a, g in ((mine, foes, attack, 0), (foes, mine, 0, guard)):
            far, pace = max(k.range for k, _ in other), max(k.speed for k, _ in other)
            first.append((other[0], sum(k.dps(other[0][0], a, g) * max(0, k.range - far) / pace for k, _ in side)))
        for target, hurt in first:
            target[1] -= hurt
        mine[:], foes[:] = [u for u in mine if u[1] > 0], [u for u in foes if u[1] > 0]
    while mine and foes and t < seconds:
        for side, other, a, g in ((mine, foes, attack, 0), (foes, mine, 0, guard)):
            target = max(mine, key=lambda u: u[1]) if other is mine else other[0]    # 다친 것은 뒤로 뺀다
            target[1] -= sum(k.dps(target[0], a, g) for k, _ in side) * step
            for extra in [u for u in other if u is not target][:1]:
                extra[1] -= sum(k.dps(extra[0], a, g) for k, _ in side if k.many > 1) * step * .5
        mine[:], foes[:] = [u for u in mine if u[1] > 0], [u for u in foes if u[1] > 0]
        t += step
    return t


def edge(mine, foe, count, attack, guard):
    """1보다 크면 이길 싸움."""
    if not mine:
        return 0
    ours = sum(k.dps(foe, attack) for k, _ in mine) * sum(hp for _, hp in mine)
    theirs = sum(foe.dps(k, 0, guard) for k, _ in mine) / len(mine) * count * foe.hp * count
    return ours / max(theirs, .01)


# 노는 방식. pups: 진화하기 전에 갖출 새끼, line: 고를 갈래(None 이면 아무거나)
PLANS = {
    "상식대로": {"pups": 2, "breed": True, "evolve": True, "upgrade": True, "clone": True, "care": .85},
    "처음 하는 사람": {"pups": 1, "breed": True, "evolve": True, "upgrade": True, "clone": True, "care": .55},
    "막 하기": {"pups": 1, "breed": True, "evolve": True, "upgrade": False, "clone": True, "care": .1, "rash": True},
    "새끼만 늘리기": {"pups": 99, "breed": True, "evolve": False, "upgrade": True, "clone": True, "care": .85},
    "세포로 버티기": {"pups": 0, "breed": False, "evolve": False, "upgrade": False, "clone": False, "care": .85},
    "업그레이드만": {"pups": 1, "breed": False, "evolve": False, "upgrade": True, "clone": True, "care": .85},
}


class Game:
    def __init__(self, design, ground, stats, plans, seed, lines=None):
        self.d, self.ground, self.rng, self.t = design, ground, random.Random(seed), 0.0
        self.n = len(plans)
        known = recipe.forms(design)
        self.kinds = {k: Kind(stats, f) for k, f in known.items()}
        self.forms = known
        self.cell = Kind(stats, {**design["cell"], "unit": recipe.CELL, "id": "cell"})
        self.boss = Kind(stats, {**design["boss"], "id": "boss"})
        self.plankton = Kind(stats, {**design["plankton"], "id": "plankton"})
        self.guards = [Kind(stats, {**design["boss"]["guards"], "id": "guard"}) for _ in
                       design["boss"]["guards"]["at"]] if design["boss"].get("guards") else []
        used = recipe.used_upgrades(design, stats)
        self.free = {"cell": (3 if 11 in used else 0, 3 if 3 in used else 0)}
        self.wild = [{"row": r, "n": r["count"][self.n - 1] if r.get("from", "start") == "start" else 0, "clock": 0.0,
                      "kind": self.kinds[r["form"]], "zone": next(z for z in design["zones"] if z["id"] == r["zone"])}
                     for r in design["wild"]]
        self.food_left = float(design["plankton"]["count"][self.n - 1])
        self.boss_hp = self.boss.hp * design["boss"]["percent"][self.n - 1] / 100
        self.guard_left = [[g, g.hp] for g in self.guards]
        self.stage, self.over, self.reach = 0, None, bool(design.get("options", {}).get("eud_forms"))
        homes, self.fixed = recipe.births(design), bool(lines)
        self.men = []
        for i, name in enumerate(plans):
            line = lines[i] if lines else self.rng.randrange(len(design["lines"])) + 1
            home = next((z for z in homes if z["line"] == line), homes[i % len(homes)])
            pos = home["births"][i % len(home["births"])]
            self.men.append({"plan": PLANS[name], "want": line, "line": home["line"], "pos": pos, "home": pos,
                             "pack": [[self.cell, self.cell.hp]], "eggs": [], "births": 0, "grown": False,
                             "food": design["cell"]["start_food"], "levels": [0, 0], "at": 2.0 + i, "eaten": 0,
                             "last_meal": 0.0, "gap": 0.0, "dead": False, "log": {}, "falls": 0})

    # --- 야생 ---
    def grow_wild(self, dt):
        p = self.d["plankton"]
        most = p["count"][self.n - 1]
        self.food_left = min(most, self.food_left + dt / (p["every"] * p["count"][0] / most))
        have = {k.id for m in self.men for k, _ in m["pack"]}
        for w in self.wild:
            r, when = w["row"], w["row"].get("from", "start")
            on = when == "start" or ("stage" in when and self.stage >= when["stage"]) or \
                ("seconds" in when and self.t >= when["seconds"])
            w["clock"] += dt
            if on and not (r.get("yields") and r["form"] in have) and w["n"] < r["count"][self.n - 1] \
                    and w["clock"] >= r["every"]:
                w["n"], w["clock"] = w["n"] + 1, 0.0

    def level(self, m, grown=None):
        if not m["grown"]:
            return self.free["cell"]
        return tuple(recipe.START_LEVEL + v for v in m["levels"])

    # --- 사람 ---
    def spend(self, m):
        plan, prices, line = m["plan"], self.d["prices"], self.d["lines"][m["line"] - 1]
        count = lambda f: sum(k.id == f for k, _ in m["pack"])
        while m["grown"]:
            ids, moved = [s["id"] for s in line["stages"]], False
            hero = line.get("fuse")
            goal = 0                           # 모으는 중인 큰돈. 있으면 싼 업그레이드만 한다
            if plan["evolve"]:
                have = [count(i) for i in ids]
                if hero and all(h >= n for h, n in zip(have, hero["needs"])):
                    goal = prices["fuse"]
                    if m["food"] >= goal:
                        for i, n in zip(ids, hero["needs"]):
                            for _ in range(n):
                                m["pack"].remove(next(u for u in m["pack"] if u[0].id == i))
                        moved = self.gain(m, hero["id"], goal)
                for s in range(len(ids) - 2, -1, -1):
                    keep = (plan["pups"] if s == 0 and len(m["pack"]) < 5 else 1, 3)[s > 0]
                    if moved or goal or have[s] < keep:
                        continue
                    if s > 0:
                        goal = prices["evolve"][s]
                    if m["food"] >= prices["evolve"][s]:
                        m["pack"].remove(next(u for u in m["pack"] if u[0].id == ids[s]))
                        moved = self.gain(m, ids[s + 1], prices["evolve"][s])
            grown_up = sum(self.forms[k.id]["stage"] > 0 for k, _ in m["pack"])
            if not moved and not goal and plan["breed"] and m["food"] >= prices["breed"] and len(m["pack"]) < 10 \
                    and count(ids[0]) < max(plan["pups"], 2 if grown_up else 1):
                moved = self.gain(m, ids[0], prices["breed"])
            if not moved and plan["upgrade"]:
                k = m["levels"].index(min(m["levels"]))
                cost = prices["upgrade"] + prices["upgrade_step"] * m["levels"][k]
                saving = (goal or prices["evolve"][0]) if plan["evolve"] else 1e9
                if m["levels"][k] < prices["upgrade_levels"] and m["food"] >= cost and cost < .4 * saving:
                    m["food"] -= cost
                    m["levels"][k] += 1
                    moved = True
            if not moved:
                return
        if plan["clone"]:
            while m["food"] >= self.d["cell"]["clone_food"] and any(k.id == "cell" for k, _ in m["pack"]):
                if len(m["pack"]) == 1 and m["eggs"]:
                    break
                m["pack"].pop()
                m["food"] -= self.d["cell"]["clone_food"]
                m["eggs"].append(self.t + self.d["cell"]["clone_seconds"])
                if m["births"] + len(m["eggs"]) >= self.d["cell"]["clones"]:
                    break

    def gain(self, m, form, price):
        m["food"] -= price
        m["pack"].append([self.kinds[form], self.kinds[form].hp])
        m["pack"].sort(key=lambda u: -u[0].hp)
        stage = self.forms[form]["stage"] + 1
        self.stage = max(self.stage, stage)
        m["log"].setdefault(stage, self.t)
        return True

    def hatch(self, m):
        ready = [e for e in m["eggs"] if e <= self.t]
        m["eggs"] = [e for e in m["eggs"] if e > self.t]
        for _ in ready:
            m["births"] += 1
            m["pack"] += [[self.cell, self.cell.hp], [self.cell, self.cell.hp]]
        if not m["grown"] and m["births"] >= self.d["cell"]["clones"] and m["pack"]:
            m["pack"], m["eggs"], m["grown"] = [], [], True
            m["line"] = m["want"] if self.fixed else m["line"]     # 갈래를 재는 판에서는 그 갈래로만 간다
            self.gain(m, self.d["lines"][m["line"] - 1]["stages"][0]["id"], 0)

    def ready_for_boss(self, team):
        """모두 함께 덤벼서 이길 만한가. 막 하는 사람은 일찍 간다."""
        packs = [u for m in team for u in m["pack"]]
        ours = theirs = 0
        for m in team:
            a, g = self.level(m)
            ours += sum(k.dps(self.boss, a) for k, _ in m["pack"])
            theirs += sum(self.boss.dps(k, 0, g) for k, _ in m["pack"])
        if not packs or not ours:
            return False
        theirs /= len(packs)
        stay = sum(hp for _, hp in packs) / max(theirs, .1)
        need = self.boss_hp / ours + sum(g.hp for g, _ in self.guard_left) / max(1, ours)
        return stay > need * (.5 if any(m["plan"].get("rash") for m in team) else 1.5)

    def turn(self, m):
        """한 사람의 다음 할 일 하나. 걸린 시간을 돌려준다."""
        self.hatch(m)
        self.spend(m)
        if not m["pack"]:
            if m["eggs"]:
                return max(.5, min(m["eggs"]) - self.t)
            m["dead"] = True
            m["falls"] += 1
            return 3
        a, g = self.level(m)
        full = sum(k.hp for k, _ in m["pack"])
        slow = min(k.speed for k, _ in m["pack"])
        if m["grown"] and sum(hp for _, hp in m["pack"]) < .55 * full and self.rng.random() < m["plan"]["care"]:
            go = self.ground.dist(m["pos"], self.d["spring"]) / slow
            m["pos"] = self.d["spring"]
            for u in m["pack"]:
                u[1] = u[0].hp
            return go + 5
        best, value = None, 0
        for w in [None, *self.wild]:
            kind = w["kind"] if w else self.plankton
            left = self.food_left if w is None else w["n"]
            if left < 1:
                continue
            spots = self.d["plankton"]["spots"] if w is None else w["zone"]["dens"]
            spot = min(spots, key=lambda s: self.ground.dist(m["pos"], s) + self.rng.random() * 12)
            odds = edge(m["pack"], kind, min(2, left), a, g)
            if odds < (.7 if m["plan"].get("rash") else 2):
                continue
            hit = sum(k.dps(kind, a) for k, _ in m["pack"])
            cost = self.ground.dist(m["pos"], spot) / slow + kind.hp / max(hit, .01) + 4
            worth = kind.food / cost
            if not m["grown"] and w and self.forms[kind.id]["line"] == m["want"]:
                worth *= 3
            if worth > value:
                best, value = (w, kind, spot, cost), worth
        if not best:
            return 4 + self.meet(m, m["pos"], 4)
        w, kind, spot, cost = best
        go = self.ground.dist(m["pos"], spot) / slow
        m["pos"] = spot
        spent = go + 3 + self.meet(m, spot, go + 3)
        if not m["pack"]:
            return spent
        if w is None:
            bites = min(int(self.food_left), 3 + len(m["pack"]))
            self.food_left -= bites
            m["food"] += bites * kind.food
            spent += bites * (1.2 + kind.hp / max(.01, sum(k.dps(kind, a) for k, _ in m["pack"])))
        else:
            many = min(w["n"], 1 + (self.rng.random() < .35))
            foes = [[kind, kind.hp] for _ in range(many)]
            spent += clash(m["pack"], foes, a, g, reach=self.reach)
            down = many - len(foes)
            w["n"] -= down
            if not down:
                return spent
            m["food"] += down * kind.food
            if not m["grown"]:
                m["line"] = self.forms[kind.id]["line"]
        now = self.t + spent
        m["gap"], m["last_meal"] = max(m["gap"], now - m["last_meal"]), now
        return spent

    def meet(self, m, spot, seconds):
        """가는 길에 센 동물이 덤빈다. 조심하면 피한다."""
        a, g = self.level(m)
        for w in self.wild:
            x, y, bw, bh = w["zone"]["box"]
            if w["n"] < 1 or not (x <= spot[0] <= x + bw and y <= spot[1] <= y + bh):
                continue
            if edge(m["pack"], w["kind"], 1, a, g) > 1.2 or not w["kind"].damage:
                continue
            if self.rng.random() < 1 - math.exp(-MEET * w["n"] * seconds) and self.rng.random() > m["plan"]["care"]:
                foes = [[w["kind"], w["kind"].hp]]
                # 도망치므로 다 죽지는 않을 때가 많다. 속도를 정했으면 상대가 빠를수록 오래 쫓긴다
                chased = 3 * min(2, max(.5, w["kind"].speed / min(k.speed for k, _ in m["pack"]))) if self.reach and m["pack"] else 3
                clash(m["pack"], foes, a, g, chased if self.rng.random() < .6 else 60, self.reach)
                if not foes:
                    w["n"] -= 1
        return 2

    def assault(self, team):
        for m in team:                         # 다 함께 샘에서 회복하고 들어간다
            for u in m["pack"]:
                u[1] = u[0].hp
        spent = 20 + self.ground.dist(self.d["spring"], self.d["gate"]["in"]) / 3
        while self.guard_left and any(m["pack"] for m in team):
            for m in team:
                if self.guard_left and m["pack"]:
                    spent += clash(m["pack"], self.guard_left, *self.level(m), reach=self.reach) / len(team)
        while self.boss_hp > 0 and any(m["pack"] for m in team):
            ours = sum(k.dps(self.boss, self.level(m)[0]) for m in team for k, _ in m["pack"])
            if ours <= 0:
                break
            self.boss_hp -= ours * .5
            spent += .5
            live = [m for m in team if m["pack"]]
            m = live[int(spent) % len(live)]
            hit = max(m["pack"], key=lambda u: u[1])
            hit[1] -= self.boss.dps(hit[0], 0, self.level(m)[1]) * .5
            m["pack"] = [u for u in m["pack"] if u[1] > 0]
            if spent > 900:
                break
        for m in team:
            m["at"] = self.t + spent
        if self.boss_hp <= 0:
            self.over, self.t = "win", self.t + spent
        else:
            self.guard_left = self.guard_left or []

    def run(self):
        while self.over is None and self.t < LIMIT:
            step = max(.5, min(m["at"] for m in self.men) - self.t)
            step = min(step, 10)
            self.t += step
            self.grow_wild(step)
            live = [m for m in self.men if not m["dead"]]
            if not live:
                self.over = "lose"
                break
            for m in live:
                if m["at"] <= self.t and self.over is None:
                    if m["grown"] and (len(live) == self.n or self.t > 1200) and self.ready_for_boss(live):
                        self.assault(live)
                        break
                    m["at"] = self.t + self.turn(m)
            price = self.d["prices"]["revive"]
            for m in self.men:                 # 동료가 먹이를 내고 되살린다
                payer = next((p for p in self.men if not p["dead"] and p["food"] >= price), None)
                if m["dead"] and payer and self.n > 1:
                    payer["food"] -= price
                    m.update(dead=False, eggs=[], pos=m["home"], at=self.t + 8)
                    pup = self.d["lines"][m["line"] - 1]["stages"][0]["id"]
                    kind = self.kinds[pup] if m["grown"] else self.cell
                    m["pack"] = [[kind, kind.hp]]
        return {"end": self.over or "late", "time": self.t, "log": self.men[0]["log"],
                "gap": max(m["gap"] for m in self.men), "falls": sum(m["falls"] for m in self.men)}


def play(design, ground, stats, plans, games, lines=None, seed=0):
    runs = [Game(design, ground, stats, plans, seed + i, lines).run() for i in range(games)]
    won = [r for r in runs if r["end"] == "win"]
    times, top = [r["time"] / 60 for r in (won or runs)], len(recipe.forms(design)) // len(design["lines"])
    steps = []                                 # 새끼가 될 때까지, 단계마다, 마지막 단계에서 끝까지 걸린 시간
    for r in won or runs:
        marks = [0, *(r["log"].get(s, r["time"]) for s in range(1, top + 1)), r["time"]]
        steps.append([(b - a) / 60 for a, b in zip(marks, marks[1:])])
    return {"steps": [statistics.median(s) for s in zip(*steps)],
            "win": len(won) / games, "lose": sum(r["end"] == "lose" for r in runs) / games,
            "late": sum(r["end"] == "late" for r in runs) / games, "minutes": statistics.median(times),
            "gap": statistics.median(r["gap"] for r in runs), "falls": statistics.mean(r["falls"] for r in runs),
            "first": statistics.median([r["log"].get(1, LIMIT) for r in runs]) / 60}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--games", type=int, default=8)
    args = ap.parse_args()
    design, where = recipe.load_json(args.design), os.path.dirname(os.path.abspath(args.design))
    stats, ground = recipe.unit_stats(), Map(recipe.load_land(design, where))
    show = lambda label, r: print(f"{label:22} 승 {r['win']:4.0%} 패 {r['lose']:4.0%} 안 끝남 {r['late']:4.0%} "
                                  f"{r['minutes']:5.1f}분  첫 진화 {r['first']:4.1f}분  먹이 공백 {r['gap']:4.0f}초  "
                                  f"전멸 {r['falls']:.1f}")
    for k, line in enumerate(design["lines"], 1):
        show(f"혼자, {design['theme']['names'][line['stages'][0]['id']]}",
             play(design, ground, stats, ["상식대로"], args.games, [k]))
    for name in PLANS:
        show(f"혼자, {name}", play(design, ground, stats, [name], args.games))
    for n in range(2, design["seats"] + 1):
        show(f"{n}명, 상식대로", play(design, ground, stats, ["상식대로"] * n, args.games))


if __name__ == "__main__":
    main()
