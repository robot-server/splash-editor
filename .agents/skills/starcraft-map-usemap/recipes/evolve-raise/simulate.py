#!/usr/bin/env python3
"""설계의 난이도 모의. 게임을 돌리는 것이 아니라 규칙과 수치만 거칠게 흉내 낸다.

    python3 simulate.py examples/swamp/design.json --games 10

사람마다 무리 하나가 먹이를 골라 다니며 먹고, 번식하고, 진화한다. 주인이 쳐들어오면 셋에 하나꼴로 마주친다고 본다. 길이는 지형 파일에서 잰다.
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


def pace(name: str) -> float:
    """한 프레임에 가는 픽셀. 위 표에 없는 유닛은 함께 쓰는 표(scripts/unit_facts.py)에서 읽는다."""
    return SPEED.get(name) or recipe.unit_facts.pace(name) or 4.0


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
        if row["name"] in recipe.REAVERS:      # 스캐럽은 유닛 표에 없다
            self.cool, self.range, self.type, self.hits, self.many = 60 / FPS, 8, 0, 1, 2
        elif row["name"] in recipe.unit_facts.AMMO:      # 인터셉터 여덟이 번갈아 쏜다
            self.cool, self.range, self.type, self.hits, self.many = 40 / FPS, 8, 0, 8, 1
        self.down = recipe.gun_of(stats, row) is not None
        self.flies, self.up = row["flyer"], recipe.gun_of(stats, row, "air") is not None
        self.speed = spec.get("speed", pace(row["name"]) * FPS / 32)

    def dps(self, foe, attack=0, guard=0):
        if not self.damage or not (self.up if foe.flies else self.down):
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


# 노는 방식. pups: 진화하기 전에 갖출 새끼, care: 센 동물을 피하는 솜씨, rash: 덜 자라고 덤빔
PLANS = {
    "상식대로": {"pups": 2, "breed": True, "evolve": True, "upgrade": True, "clone": True, "care": .85},
    "처음 하는 사람": {"pups": 1, "breed": True, "evolve": True, "upgrade": True, "clone": True, "care": .55},
    "막 하기": {"pups": 1, "breed": True, "evolve": True, "upgrade": False, "clone": True, "care": .1, "rash": True},
    "새끼만 늘리기": {"pups": 99, "breed": True, "evolve": False, "upgrade": True, "clone": True, "care": .85},
    "처음 모습으로 버티기": {"pups": 0, "breed": False, "evolve": False, "upgrade": False, "clone": False, "care": .85},
    "업그레이드만": {"pups": 1, "breed": False, "evolve": False, "upgrade": True, "clone": True, "care": .85},
}


class Game:
    def __init__(self, design, ground, stats, plans, seed, lines=None):
        self.d, self.ground, self.rng, self.t = design, ground, random.Random(seed), 0.0
        self.n = len(plans)
        kind = lambda spec: Kind(stats, spec)
        self.forms = recipe.creatures(design)
        self.kinds = {k: kind(f) for k, f in self.forms.items()}
        self.cell = kind({**design["cell"], "id": "cell"})
        self.prey = [{"kind": kind(p), "row": p, "left": float(p["count"])} for p in design["prey"]]
        many = lambda row: recipe.row_count(design, row, self.n)
        for p in self.prey:
            p["most"] = p["left"] = float(many(p["row"]))
        self.wild = [{"row": r, "most": many(r), "clock": 0.0, "n": 0, "kind": self.kinds[r["form"]],
                      "zone": next(z for z in design["zones"] if z["id"] == r["zone"])} for r in design["wild"]]
        for w in self.wild:
            w["n"] = w["most"] if w["row"].get("from", "start") == "start" else 0
        self.bosses = [{"kind": kind(b), "hp": b["hp"], "row": b, "awake": False, "clock": 0.0,
                        "guards": [[g, g.hp] for g in [kind(b["guards"])] * recipe.guard_count(design, b["guards"], self.n)] if "guards" in b else []}
                       for b in design.get("bosses", [])]
        self.stage, self.over, self.reach, self.eaten = 0, None, bool(design.get("options", {}).get("eud_forms")), 0
        self.goal, self.end = design["goal"], design["goal"].get("seconds") or design.get("limit")
        homes, self.fixed, self.springs = recipe.births(design), bool(lines), design.get("springs", [])
        self.how, self.flew = design.get("revive", {}), -99
        self.field = [s for z in design["zones"] for s in z["dens"]]
        self.men = []
        for i, name in enumerate(plans):
            line = lines[i] if lines else self.rng.randrange(len(design["lines"])) + 1
            home = next((z for z in homes if z["line"] == line), homes[i % len(homes)])
            pos = home["births"][i % len(home["births"])]
            self.men.append({"plan": PLANS[name], "want": line, "line": home["line"], "pos": pos, "home": pos,
                             "pack": [[self.cell, self.cell.hp]], "eggs": [], "births": 0, "grown": False,
                             "food": design["cell"]["start_food"], "levels": [0, 0], "at": 2.0 + i, "lives": self.how.get("lives", 0),
                             "last_meal": 0.0, "on_ups": 0, "on_growth": 0, "gap": 0.0, "dead": False, "log": {}, "falls": 0})

    def due(self, when):
        return when == "start" or ("stage" in when and self.stage >= when["stage"]) or ("seconds" in when and self.t >= when["seconds"])

    # --- 야생 ---
    def grow_wild(self, dt):
        for p in self.prey:
            p["left"] = min(p["most"], p["left"] + dt / p["row"]["every"] * p["most"] / p["row"]["count"])
        have = {k.id for m in self.men for k, _ in m["pack"]}
        for w in self.wild:
            r = w["row"]
            w["clock"] += dt
            at_once = min(w["most"], r.get("pack", 1) * (len(w["zone"]["dens"]) if r.get("all_dens") else 1))
            if self.due(r.get("from", "start")) and not (r.get("yields") and r["form"] in have) and w["n"] + at_once <= w["most"] and w["clock"] >= r["every"]:
                w["n"], w["clock"] = w["n"] + at_once, 0.0

    def level(self, m):
        return tuple(m["levels"]) if m["grown"] else (0, 0)

    # --- 사람 ---
    def spend(self, m):
        plan, prices, line, more = m["plan"], self.d["prices"], self.d["lines"][m["line"] - 1], recipe.upgrades(self.d)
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
                    keep = plan["pups"] if s == 0 and len(m["pack"]) < 5 else 1 if s == 0 or not hero else 1 + hero["needs"][s]
                    if moved or goal or have[s] < keep:
                        continue
                    price = recipe.evolve_price(self.d, s)
                    if s > 0:
                        goal = price
                    if m["food"] >= price:
                        m["pack"].remove(next(u for u in m["pack"] if u[0].id == ids[s]))
                        moved = self.gain(m, ids[s + 1], price)
            grown_up = sum(self.forms[k.id]["stage"] > 0 for k, _ in m["pack"])
            enough = 6 if len(ids) == 1 else max(plan["pups"], 2 if grown_up else 1)
            if not moved and not goal and plan["breed"] and m["food"] >= prices["breed"] and len(m["pack"]) < 10 and count(ids[0]) < enough:
                moved = self.gain(m, ids[0], prices["breed"])
            if not moved and plan["upgrade"] and more:
                k = m["levels"].index(min(m["levels"]))
                cost = more["price"] + more["step"] * m["levels"][k]
                saving = goal or (recipe.evolve_price(self.d, 0) if plan["evolve"] and len(ids) > 1 else 1e9)
                if m["levels"][k] < more["levels"] and m["food"] >= cost and cost < .4 * saving \
                        and (not plan["evolve"] or m["on_ups"] + cost <= .6 * (m["on_growth"] + saving)):     # 진화할 먹이도 모은다
                    m["food"] -= cost
                    m["on_ups"] += cost
                    m["levels"][k] += 1
                    moved = True
            if not moved:
                return
        c = self.d["cell"]
        while plan["clone"] and m["food"] >= c["clone_food"] and m["births"] + len(m["eggs"]) < c["clones"] and m["pack"]:
            if c["clone_how"] == "morph":      # 알이 되는 동안 하나가 빠진다
                if len(m["pack"]) == 1 and m["eggs"]:
                    break
                m["pack"].pop()
                m["eggs"].append(self.t + c["clone_seconds"])
            else:                              # 쉬는 시간마다 하나씩 늘어난다
                m["eggs"].append(max([self.t, *m["eggs"]]) + c["clone_seconds"])
            m["food"] -= c["clone_food"]

    def gain(self, m, form, price):
        m["food"] -= price
        m["on_growth"] += price
        m["pack"].append([self.kinds[form], self.kinds[form].hp])
        m["pack"].sort(key=lambda u: -u[0].hp)
        stage = self.forms[form]["stage"] + 1
        if not self.forms[form]["fused"]:
            self.stage = max(self.stage, stage)
        m["log"].setdefault(stage, self.t)
        if self.goal["kind"] == "apex":
            line = self.d["lines"][m["line"] - 1]
            top = (line.get("fuse") or line["stages"][-1])["id"]
            if sum(k.id == top for k, _ in m["pack"]) >= self.goal["apex"]:
                self.over = "win"
        return True

    def hatch(self, m):
        ready = [e for e in m["eggs"] if e <= self.t]
        m["eggs"] = [e for e in m["eggs"] if e > self.t]
        for _ in ready:
            m["births"] += 1
            m["pack"] += [[self.cell, self.cell.hp] for _ in range(2 if self.d["cell"]["clone_how"] == "morph" else 1)]
        if not m["grown"] and m["births"] >= self.d["cell"]["clones"] and m["pack"]:
            m["pack"], m["eggs"], m["grown"] = [], [], True
            m["line"] = m["want"] if self.fixed else m["line"]     # 갈래를 재는 판에서는 그 갈래로만 간다
            self.gain(m, self.d["lines"][m["line"] - 1]["stages"][0]["id"], 0)

    def ready_for(self, boss, team):
        """모두 함께 덤벼서 이길 만한가. 막 하는 사람은 일찍 간다."""
        packs, ours, theirs = [u for m in team for u in m["pack"]], 0, 0
        for m in team:
            a, g = self.level(m)
            ours += sum(k.dps(boss["kind"], a) for k, _ in m["pack"])
            theirs += sum(boss["kind"].dps(k, 0, g) for k, _ in m["pack"])
        if not packs or not ours:
            return False
        stay = sum(hp for _, hp in packs) / max(theirs / len(packs), .1)
        need = boss["hp"] / ours + sum(g.hp for g, _ in boss["guards"]) / max(1, ours)
        return stay > need * (.5 if any(m["plan"].get("rash") for m in team) else 1.5)

    def fed(self, m, amount):
        m["food"] += amount
        self.eaten += amount
        m["ate"] = m.get("ate", 0) + amount
        if self.goal["kind"] == "food" and (self.eaten if self.d["sides"] == "together" else m["ate"]) >= self.goal["food"]:
            self.over = "win"

    def turn(self, m):
        """한 사람의 다음 할 일 하나. 걸린 시간을 돌려준다."""
        self.hatch(m)
        self.spend(m)
        if not m["pack"]:
            if m["eggs"]:
                return max(.5, min(m["eggs"]) - self.t)
            m["dead"], m["falls"], m["down"] = True, m["falls"] + 1, self.t
            return 3
        a, g = self.level(m)
        full, slow = sum(k.hp for k, _ in m["pack"]), min(k.speed for k, _ in m["pack"])
        if self.d.get("healer") and self.t - self.flew > 20:      # 회복하는 것은 여기저기 돌아다닌다
            self.flew, self.springs = self.t, [self.rng.choice(self.field)]
        if m["grown"] and self.springs and sum(hp for _, hp in m["pack"]) < .55 * full and m["food"] >= self.d.get("spring_price", 0) \
                and self.rng.random() < m["plan"]["care"]:
            spring = min(self.springs, key=lambda s: self.ground.dist(m["pos"], s))
            go = self.ground.dist(m["pos"], spring) / slow
            m["pos"], m["food"] = spring, m["food"] - self.d.get("spring_price", 0)
            for u in m["pack"]:
                u[1] = u[0].hp
            return go + 5
        best, value = None, 0
        for w in [*self.prey, *self.wild]:
            small, kind = "left" in w, w["kind"]
            left = w["left"] if small else w["n"]
            if left < 1:
                continue
            spots = w["row"]["spots"] if small else w["zone"]["dens"]
            spot = min(spots, key=lambda s: self.ground.dist(m["pos"], s) + self.rng.random() * 12)
            if edge(m["pack"], kind, min(2, left), a, g) < (.7 if m["plan"].get("rash") else 2):
                continue
            hit = sum(k.dps(kind, a) for k, _ in m["pack"])
            if hit <= 0:
                continue
            cost = self.ground.dist(m["pos"], spot) / slow + kind.hp / hit + 4
            worth = kind.food / cost * (3 if not m["grown"] and not small and self.forms[kind.id]["line"] == m["want"] else 1)
            if worth > value:
                best, value = (w, small, kind, spot), worth
        if not best:
            return 4 + self.meet(m, m["pos"], 4)
        w, small, kind, spot = best
        go = self.ground.dist(m["pos"], spot) / slow
        m["pos"] = spot
        spent = go + 3 + self.meet(m, spot, go + 3)
        if not m["pack"]:
            return spent
        if small:
            bites = min(int(w["left"]), 3 + len(m["pack"]))
            w["left"] -= bites
            self.fed(m, bites * kind.food)
            spent += bites * (1.2 + kind.hp / max(.01, sum(k.dps(kind, a) for k, _ in m["pack"])))
        else:
            many = min(w["n"], max(w["row"].get("pack", 1), 1 + (self.rng.random() < .35)))
            foes = [[kind, kind.hp] for _ in range(many)]
            spent += clash(m["pack"], foes, a, g, reach=self.reach)
            down = many - len(foes)
            w["n"] -= down
            if not down:
                return spent
            self.fed(m, down * kind.food)
            if not m["grown"] and self.forms[kind.id]["line"] and not self.forms[kind.id]["stage"]:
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

    def assault(self, boss, team, rested=True):
        """함께 주인과 싸운다. 찾아가면 샘에서 회복하고 가고, 쳐들어오면 있는 대로 싸운다."""
        spent = 5.0
        if rested:
            if self.springs:
                for m in team:
                    for u in m["pack"]:
                        u[1] = u[0].hp
            door = self.d["gate"]["in"] if self.d.get("gate") and not boss["awake"] else boss["row"]["at"]
            spent = 20 + min(999, self.ground.dist(team[0]["pos"], door)) / 3
        while boss["guards"] and any(m["pack"] for m in team):
            for m in team:
                if boss["guards"] and m["pack"]:
                    spent += clash(m["pack"], boss["guards"], *self.level(m), 900 if rested else 8, self.reach) / len(team)
            if spent > (900 if rested else 25):        # 쳐들어온 것이면 못 이길 때 흩어진다
                break
        if boss["guards"] and not rested:
            for m in team:
                m["at"] = self.t + spent
            return
        while boss["hp"] > 0 and any(m["pack"] for m in team) and spent < 900:
            ours = sum(k.dps(boss["kind"], self.level(m)[0]) for m in team for k, _ in m["pack"])
            if ours <= 0 and rested:
                break
            boss["hp"] -= ours * .5
            spent += .5
            live = [m for m in team if m["pack"]]
            m = live[int(spent) % len(live)]
            hit = max(m["pack"], key=lambda u: u[1])
            hit[1] -= boss["kind"].dps(hit[0], 0, self.level(m)[1]) * .5
            m["pack"] = [u for u in m["pack"] if u[1] > 0]
            if not rested and spent > 25:      # 못 이길 것 같으면 흩어진다
                break
        for m in team:
            m["at"] = self.t + spent
        if self.goal["kind"] == "boss" and all(b["hp"] <= 0 for b in self.bosses):
            self.over, self.t = "win", self.t + spent

    def raids(self, dt, live):
        """일어난 주인은 정한 간격으로 쳐들어온다. 셋에 하나는 마주친다."""
        for b in self.bosses:
            w = b["row"].get("wakes")
            if not w or b["hp"] <= 0:
                continue
            b["awake"] = b["awake"] or self.due(w["from"])
            b["clock"] += dt * b["awake"]
            if b["clock"] >= w["every"]:
                b["clock"] = 0.0
                near = [m for m in live if self.rng.random() < .34 and not (self.rng.random() < m["plan"]["care"] - .3)]
                if near and self.over is None:
                    self.assault(b, near, rested=False)

    def run(self):
        while self.over is None and self.t < LIMIT:
            step = min(max(.5, min((m["at"] for m in self.men), default=0) - self.t), 10)
            self.t += step
            self.grow_wild(step)
            if self.end and self.t >= self.end:
                self.over = "win" if self.goal["kind"] == "survive" else "lose"
                break
            for m in self.men:                 # 저절로, 또는 동료가 먹이를 내고 되살린다
                payer = next((p for p in self.men if not p["dead"] and p["food"] >= self.how.get("price", 1e9)), None)
                if m["dead"] and (m["lives"] or payer and self.n > 1):
                    if m["lives"]:
                        m["lives"] -= 1
                    else:
                        payer["food"] -= self.how["price"]
                        m["food"] += self.how["price"] if m["grown"] and self.d["grow"]["how"] == "button" else 0      # 먹이를 건네받아 새끼를 친다
                        m["food"] -= self.d["prices"]["breed"] if m["grown"] and self.d["grow"]["how"] == "button" else 0
                    m.update(dead=False, eggs=[], pos=m["home"], at=self.t + 8)
                    kind = self.kinds[self.d["lines"][m["line"] - 1]["stages"][0]["id"]] if m["grown"] else self.cell
                    m["pack"] = [[kind, kind.hp]]
            live = [m for m in self.men if not m["dead"]]
            if not live:
                self.over = "lose"
                break
            self.raids(step, live)
            for m in live:
                if m["at"] <= self.t and self.over is None:
                    left = [b for b in self.bosses if b["hp"] > 0] if self.goal["kind"] == "boss" else []
                    if m["grown"] and left and (len(live) == self.n or self.t > 1200) and self.ready_for(left[0], live):
                        self.assault(left[0], live)
                        break
                    m["at"] = self.t + self.turn(m)
        return {"end": self.over or "late", "time": self.t, "log": self.men[0]["log"],
                "gap": max(m["gap"] for m in self.men), "falls": sum(m["falls"] for m in self.men)}


def play(design, ground, stats, plans, games, lines=None, seed=0):
    runs = [Game(design, ground, stats, plans, seed + i, lines).run() for i in range(games)]
    won = [r for r in runs if r["end"] == "win"]
    times = [r["time"] / 60 for r in (won or runs)]
    return {"win": len(won) / games, "lose": sum(r["end"] == "lose" for r in runs) / games,
            "late": sum(r["end"] == "late" for r in runs) / games, "minutes": statistics.median(times),
            "gap": statistics.median(r["gap"] for r in runs), "falls": statistics.mean(r["falls"] for r in runs),
            "first": statistics.median([r["log"].get(1, LIMIT) for r in runs]) / 60,
            "steps": [statistics.median([r["log"].get(s, r["time"]) for r in won or runs]) / 60 for s in range(1, 7)
                      if any(s in r["log"] for r in won or runs)]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--patch", action="append", default=[], metavar="파일")
    ap.add_argument("--games", type=int, default=8)
    args = ap.parse_args()
    design, where = recipe.load_json(args.design), os.path.dirname(os.path.abspath(args.design))
    design.setdefault("seats", recipe.spec.SEATS)
    for path in args.patch:
        design = recipe.merge(design, recipe.load_json(path))
    stats, ground = recipe.unit_stats(), Map(recipe.load_land(design, where))
    show = lambda label, r: print(f"{label:22} 승 {r['win']:4.0%} 패 {r['lose']:4.0%} 안 끝남 {r['late']:4.0%} {r['minutes']:5.1f}분  "
                                  f"단계 {' '.join(f'{s:.1f}' for s in r['steps'])}  먹이 공백 {r['gap']:4.0f}초  전멸 {r['falls']:.1f}", flush=True)
    team = (design["seats"] + 1) // 2
    for k, line in enumerate(design["lines"], 1):
        show(f"{team}명, {design['theme']['names'][line['stages'][0]['id']]}", play(design, ground, stats, ["상식대로"] * team, args.games, [k] * team))
    for name in PLANS:
        show(f"{team}명, {name}", play(design, ground, stats, [name] * team, args.games))
    for n in range(1, design["seats"] + 1):
        show(f"{n}명, 상식대로", play(design, ground, stats, ["상식대로"] * n, args.games))


if __name__ == "__main__":
    main()
