#!/usr/bin/env python3
"""강화 순서와 사냥터 고르기를 흉내 내어 끝까지 깰 수 있는지 잰다.

    python3 balance.py [--tries 4] [--game 내판.json]

유닛은 점이고 길 막힘은 "한 번에 달라붙는 수" 로만 셈한다. 일행은 한 사냥터에 같이 다닌다.
실제 조작과 다르므로 숫자는 견주는 데만 쓴다.
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import os
import random
import statistics

HERE = os.path.dirname(os.path.realpath(__file__))
STEP = 4                     # 한 걸음의 프레임 수
FPS = 23.81                  # Fastest
START_LEVEL = 3              # 업그레이드가 시작하는 단계. 이만큼은 처음부터 더해져 있다
# 프레임마다 가는 픽셀. units.dat 에는 그림 스크립트로 움직이는 유닛의 속도가 없어 따로 적는다
SPEED = {"Protoss Zealot": 4.0, "Fenix (Zealot)": 6.0, "Protoss Dragoon": 5.0, "Fenix (Dragoon)": 5.0,
         "Protoss Archon": 5.0, "Zerg Zergling": 5.5, "Devouring One (Zergling)": 7.0,
         "Zerg Hydralisk": 3.7, "Hunter Killer (Hydralisk)": 5.2, "Zerg Ultralisk": 5.1,
         "Torrasque (Ultralisk)": 6.0, "Infested Kerrigan (Infested Terran)": 4.0, "Infested Duran": 4.0}
FACTOR = {1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1), 4: (1, 1, 1)}   # 폭발·진동·일반
SKILL = {"서툼": (.75, .30), "보통": (.9, .38), "능숙": (1.0, .45)}          # 때리는 몫, 물러나는 체력


class Fighter:
    __slots__ = ("role", "hp", "top", "sh", "stop", "armor", "dmg", "hits", "cd", "rng", "speed",
                 "size", "type", "x", "y", "wait", "splash", "aim", "who", "mark")

    def __init__(self, stats, spec, role, bonus=0, armor=0, scale=1.0):
        s = stats[spec["unit"]]
        gun = s
        self.role = role
        self.top = self.hp = spec["hp"] * scale
        self.stop = self.sh = spec.get("shields", 0)
        self.armor = spec["armor"] + armor
        self.dmg, self.hits = spec["damage"] + bonus, max(1, gun["ground_hits"])
        self.cd, self.rng = gun["ground_cooldown"], max(20, gun["ground_range"])
        self.speed = SPEED.get(spec["unit"], 4.5)
        self.size, self.type = max(1, s["size"]), gun["ground_dmg_type"] or 3
        self.splash = gun["splash_outer"]
        self.wait, self.aim, self.who, self.mark = 0, None, None, None

    def hit(self, dmg, hits, kind):
        for _ in range(hits):
            left = dmg
            if self.sh > 0:
                took = min(self.sh, left)
                self.sh -= took
                left -= took
            if left > 0:
                self.hp -= max(.5, (left - self.armor) * FACTOR[kind][self.size - 1])


def load_stats(raw):
    return {row["name"]: row for row in raw.values()}


def fight(heroes, foes, skill, rng, limit=240.0, flee=True):
    """(걸린 초, 물러난 사람들). 적은 사람마다 고르게 붙고, 다친 사람만 빠진다."""
    eff, low = SKILL[skill]
    fled = []
    for i, h in enumerate(heroes):
        h.x, h.y, h.wait = -230.0, 40.0 * i, 0
    for i, f in enumerate(foes):
        a = rng.uniform(0, 6.28)
        r = 24 * math.sqrt(i)
        f.x, f.y, f.wait = r * math.cos(a), r * math.sin(a), rng.randrange(8)
        f.mark = heroes[i % len(heroes)]
    t, slots = 0, {}
    while foes and heroes:
        t += STEP
        if t > limit * FPS:
            return t / FPS, fled + heroes
        for h in heroes:
            if h.sh < h.stop:
                h.sh = min(h.stop, h.sh + 7 / 256 * STEP)
        # 달라붙을 자리는 사람마다 하나씩 센다
        slots.clear()
        for f in foes:
            if f.mark not in heroes:
                f.mark = min(heroes, key=lambda q: (q.x - f.x) ** 2 + (q.y - f.y) ** 2)
            h = f.mark
            d = math.hypot(h.x - f.x, h.y - f.y)
            f.wait -= STEP
            reach = f.rng + 22
            if d > reach:
                k = min(1, f.speed * STEP / d)
                f.x += (h.x - f.x) * k
                f.y += (h.y - f.y) * k
                continue
            room = 1 if f.rng > 60 else (.17 if f.size == 1 else .34)
            used = slots.get(id(h), 0)
            if f.rng <= 60:
                if used + room > 1.05:
                    continue
                slots[id(h)] = used + room
            if f.wait <= 0:
                h.hit(f.dmg, f.hits, f.type)
                f.wait = f.cd
        for h in heroes:
            h.wait -= STEP
            if h.aim not in foes:
                h.aim = min(foes, key=lambda q: (q.x - h.x) ** 2 + (q.y - h.y) ** 2)
            f = h.aim
            d = math.hypot(f.x - h.x, f.y - h.y)
            if d > h.rng + 22:
                k = min(1, h.speed * STEP / d)
                h.x += (f.x - h.x) * k
                h.y += (f.y - h.y) * k
            elif h.wait <= 0:
                f.hit(h.dmg, h.hits, h.type)
                h.wait = h.cd / eff
                if h.splash:
                    for o in foes:
                        if o is not f:
                            q = math.hypot(o.x - f.x, o.y - f.y)
                            if q <= 30:
                                o.hit(h.dmg * (.5 if q <= 15 else .25), 1, h.type)
                f.who = h
        dead = [f for f in foes if f.hp <= 0]
        if dead:
            foes[:] = [f for f in foes if f.hp > 0]
            for f in dead:
                (f.who or heroes[0]).aim = None
                yield_kill(f, heroes)
        gone = [h for h in heroes if h.hp <= 0]
        if gone:
            heroes[:] = [h for h in heroes if h.hp > 0]
        for h in [h for h in heroes if flee and foes and h.hp < h.top * low]:
            # 물러나는 동안 등 뒤에서 맞는다
            mine = [f for f in foes if f.mark is h and (f.speed > h.speed or f.rng > 60)][:5]
            for f in mine:
                for _ in range(int(FPS * 1.2 / f.cd) or 1):
                    h.hit(f.dmg, f.hits, f.type)
            heroes.remove(h)
            if h.hp > 0:
                fled.append(h)
    return t / FPS, fled


def yield_kill(foe, heroes):
    who = foe.who or heroes[0]
    KILLS.append((foe.role, who))


KILLS: list = []


def roads(game):
    """길 위의 거리(타일)."""
    graph = {}
    for line in game["roads"]:
        for a, b in zip(line, line[1:]):
            d = math.dist(a, b)
            graph.setdefault(tuple(a), []).append((tuple(b), d))
            graph.setdefault(tuple(b), []).append((tuple(a), d))
    start = tuple(game["ship"]["at"])
    far, heap = {start: 0.0}, [(0.0, start)]
    while heap:
        d, n = heapq.heappop(heap)
        if d > far[n]:
            continue
        for m, w in graph[n]:
            if d + w < far.get(m, 1e9):
                far[m] = d + w
                heapq.heappush(heap, (d + w, m))
    return {z["id"]: far[tuple(z["at"])] for z in game["zones"]}


class Run:
    """한 판. plan 은 사냥터 순서와 돈 쓰는 버릇이다."""

    def __init__(self, game, stats, heads, skill, plan, seed):
        self.g, self.stats, self.n, self.skill, self.plan = game, stats, heads, skill, plan
        self.rng = random.Random(seed)
        self.t, self.lives = 0.0, game["lives"][heads - 1]
        self.limit = game["time_limit"][heads - 1]
        self.far = roads(game)
        self.level = [{"attack": 0, "armor": 0} for _ in range(heads)]
        self.ore = [float(game["start_ore"])] * heads
        self.body = [game["bodies"][0]] * heads
        self.zones = {z["id"]: z for z in game["zones"]}
        self.done, self.open = [], {z["id"] for z in game["zones"] if "wall" not in z}
        self.ready = {(z["id"], i): 0.0 for z in game["zones"] for i in range(len(z["camps"]))}
        self.boost, self.log, self.deaths = 1.0, [], 0
        self.heal_every, self.last_heal = 0, 0.0
        self.hp = [1.0] * heads
        self.earned = 0

    def hero(self, i):
        b, lv = self.body[i], self.level[i]
        h = Fighter(self.stats, b, i, b["bonus"] * lv["attack"], START_LEVEL + lv["armor"])
        h.hp = h.top * self.hp[i]
        return h

    def foe(self, name, boss=False):
        src = self.g["bosses" if boss else "foes"]
        return Fighter(self.stats, src[name], name,
                       scale=self.g["boss_hp"][self.n - 1] / 100 if boss else 1)

    def shop(self):
        for i in range(self.n):
            while self.buy(i):
                pass

    def buy(self, i):
        lv, plan = self.level[i], self.plan
        costs = {u["key"]: u["price"] + u["step"] * lv[u["key"]] for u in self.g["upgrades"]
                 if lv[u["key"]] < u["levels"]}
        nexts = [b for b in self.g["bodies"] if self.body[i]["id"] in b["from"]]
        want = None
        if plan["money"] != "stats" and nexts:
            likes = plan["bodies"]
            want = next((b for b in nexts if b["id"] in likes), nexts[i % len(nexts)])
        floor = {"mix": 3 if self.body[i] is self.g["bodies"][0] else 7, "body": 0}.get(plan["money"], 99)
        if want and lv["attack"] + lv["armor"] >= floor:
            if self.ore[i] >= want["price"]:
                self.ore[i] -= want["price"]
                self.body[i] = want
                self.log.append((round(self.t), i, want["id"]))
                return True
            return False
        keys = {"attack": ["attack"], "armor": ["armor"]}.get(plan["money"], sorted(costs, key=lambda k: lv[k]))
        for k in keys:
            if k in costs and self.ore[i] >= costs[k]:
                self.ore[i] -= costs[k]
                lv[k] += 1
                return True
        return False

    def home(self, zone):
        slow = min(SPEED.get(b["unit"], 4.5) for b in self.body)
        self.t += self.far[zone] * 32 / slow / FPS * 1.15 + self.g["ship"]["heal_wait"]
        self.hp = [1.0] * self.n
        self.shop()

    def go(self, zone):
        slow = min(SPEED.get(b["unit"], 4.5) for b in self.body)
        self.t += self.far[zone] * 32 / slow / FPS * 1.15

    def battle(self, foes, trial=False):
        heroes = [self.hero(i) for i in range(self.n)]
        KILLS.clear()
        took, fled = fight(heroes, foes, self.skill, self.rng)
        left = {h.role: max(0.0, h.hp / h.top) for h in heroes + fled}
        if trial:
            return took, (not foes and len(heroes) == self.n and min(left.values()))
        self.t += took
        for role, who in KILLS:
            if role in self.g["foes"]:
                gain = self.g["foes"][role]["pay"] * self.boost
                part = gain * self.g["share"] / 100
                self.ore = [o + part for o in self.ore]
                self.ore[who.role] += gain - part
                self.earned += gain + part * (self.n - 1)
        for i in range(self.n):
            if i in left:
                self.hp[i] = left[i]
            else:
                self.deaths += 1
                self.lives -= 1
                self.hp[i] = 0
        if self.heal_every and self.t - self.last_heal > self.heal_every:
            self.last_heal = self.t
            self.hp = [1.0 if v else 0 for v in self.hp]
        return bool(fled or len(left) < self.n)

    def pack(self, z):
        return [self.foe(z["foe"]) for _ in range(z["pack"] * self.n)]

    def can(self, foes_of, need):
        """몇 번 붙어 보고 얻는 감. 실제 사람은 부딪혀 보며 안다."""
        keep = self.hp
        self.hp = [1.0] * self.n
        ok = all((self.battle(foes_of(), trial=True)[1] or 0) > need for _ in range(2))
        self.hp = keep
        return ok

    def wall_time(self, z):
        w = z["wall"]
        rate = 0
        for i in range(self.n):
            h = self.hero(i)
            rate += max(.5, h.dmg - w["armor"]) * h.hits / h.cd * FPS
        return w["hp"] / rate

    def play(self):
        order = list(self.plan["order"])
        stay = self.plan.get("stay")
        spot = None
        while self.t < self.limit:
            if self.lives < 0:
                return self.end("전멸")
            left = [z for z in order if z not in self.done]
            if not left:
                return self.last_stand()
            # 목표 구역: 순서대로, 벽이 막고 있거나 아직 버거우면 쉬운 곳에서 번다
            goal = self.zones[left[0]]
            wall_ok = goal["id"] in self.open or self.wall_time(goal) < 45
            fit = wall_ok and self.can(lambda: self.pack(goal), .25)
            if stay and sum(sum(v.values()) for v in self.level) < stay * self.n:
                fit = False
            if fit:
                zone = goal
            else:
                pool = [self.zones[z] for z in self.plan.get("farm", list(self.zones)) if z in self.open]
                good = [z for z in pool if self.can(lambda: self.pack(z), .2)]
                pay = lambda z: self.g["foes"][z["foe"]]["pay"] * z["pack"]
                zone = max(good, key=pay) if good else min(pool, key=pay)
            if spot != zone["id"] or min(self.hp) == 0:
                self.home(spot or zone["id"])
                self.go(zone["id"])
                spot = zone["id"]
            if zone["id"] not in self.open:
                self.t += self.wall_time(zone)
                self.open.add(zone["id"])
                self.log.append((round(self.t), "벽", zone["id"]))
            back = False
            if fit and self.can(lambda: [self.foe(zone["boss"], True)], .05):
                self.home(spot)
                self.go(spot)
                back = self.battle([self.foe(zone["boss"], True)])
                if not back:
                    self.reward(zone)
                    self.home(spot)
                    spot = None
                    continue
            if not back:
                camps = [k for k in self.ready if k[0] == zone["id"]]
                camp = min(camps, key=lambda k: self.ready[k])
                if self.ready[camp] > self.t:
                    self.t = self.ready[camp]
                back = self.battle(self.pack(zone))
                self.ready[camp] = self.t + zone["respawn"]
                self.t += 6
            if back or min(self.hp) < .5 or self.rich():
                self.t += self.g["respawn"] if min(self.hp) == 0 else 0
                self.home(spot)
                self.go(spot)
        return self.end("시간 초과")

    def rich(self):
        """배에 들를 만큼 모았는가. 강화는 멀리서도 되므로 몸을 바꿀 돈만 본다."""
        self.shop_far()
        return any(self.ore[i] >= min([b["price"] for b in self.g["bodies"]
                                       if self.body[i]["id"] in b["from"]] or [1e9])
                   and self.plan["money"] in ("mix", "body") for i in range(self.n))

    def shop_far(self):
        bodies = self.body[:]
        for i in range(self.n):
            while self.buy(i):
                if self.body[i] is not bodies[i]:      # 몸은 배에서만 바꾼다
                    self.ore[i] += self.body[i]["price"]
                    self.body[i] = bodies[i]
                    self.log.pop()
                    break

    def reward(self, z):
        kind, v = z["reward"]["kind"], z["reward"]["value"]
        self.done.append(z["id"])
        self.log.append((round(self.t), "부품", z["id"]))
        self.ore = [o + self.g["bosses"][z["boss"]]["pay"] + (v if kind == "cash" else 0) for o in self.ore]
        if kind == "pay":
            self.boost += v / 100
        elif kind == "lives":
            self.lives += v
        elif kind == "heal":
            self.heal_every = v
        elif kind == "time":
            self.limit += v

    def last_stand(self):
        """배에 달라붙은 적이 배를 때리고, 일행은 가까운 적부터 잡는다."""
        self.found = self.t
        self.shop()
        ship, gates = self.g["ship"]["hp"], len(self.g["final"]["gates"])
        waves = sorted(self.g["final"]["waves"], key=lambda w: -w["left"])
        crowd, heroes, waiting = [], [self.hero(i) for i in range(self.n)], []
        for i, h in enumerate(heroes):
            h.hp, h.x, h.y = h.top, 60.0 * i, 0
        eff = SKILL[self.skill][0]
        end = self.g["final"]["seconds"]
        t = 0
        while t < end * FPS:
            t += STEP
            while waves and end - t / FPS <= waves[0]["left"]:
                w = waves.pop(0)
                a = 6.28 * list(self.g["final"]["gates"]).index(w["gate"]) / gates
                for _ in range(round(w["count"] * self.g["final"]["crowd"][self.n - 1])):
                    f = self.foe(w["foe"])
                    f.x = 450 * math.cos(a) + self.rng.uniform(-40, 40)
                    f.y = 450 * math.sin(a) + self.rng.uniform(-40, 40)
                    crowd.append(f)
            for item in [w for w in waiting if w[0] <= t]:
                waiting.remove(item)
                h = self.hero(item[1])
                h.hp, h.x, h.y = h.top, 0, 0
                heroes.append(h)
            stuck = {}
            for f in crowd:
                f.wait -= STEP
                near = min(heroes, key=lambda q: (q.x - f.x) ** 2 + (q.y - f.y) ** 2, default=None)
                d = math.hypot(near.x - f.x, near.y - f.y) if near else 1e9
                tx, ty, reach = (near.x, near.y, f.rng + 22) if d < 190 else (0, 0, f.rng + 60)
                room = 0 if f.rng > 60 else (.17 if f.size == 1 else .34)
                if d < 190 and stuck.get(id(near), 0) + room > 1.05:
                    d, tx, ty, reach = 1e9, 0, 0, f.rng + 60
                q = math.hypot(tx - f.x, ty - f.y)
                if q > reach:
                    k = min(1, f.speed * STEP / q)
                    f.x += (tx - f.x) * k
                    f.y += (ty - f.y) * k
                    continue
                if d < 190:
                    stuck[id(near)] = stuck.get(id(near), 0) + room
                if f.wait <= 0:
                    f.wait = f.cd
                    if d < 190:
                        near.hit(f.dmg, f.hits, f.type)
                    else:
                        ship -= f.dmg
            for h in heroes:
                h.wait -= STEP
                h.sh = min(h.stop, h.sh + 7 / 256 * STEP)
                if not crowd:
                    continue
                f = min(crowd, key=lambda q: (q.x - h.x) ** 2 + (q.y - h.y) ** 2)
                q = math.hypot(f.x - h.x, f.y - h.y)
                if q > h.rng + 22:
                    if math.hypot(f.x, f.y) < 330:
                        k = min(1, h.speed * STEP / q)
                        h.x += (f.x - h.x) * k
                        h.y += (f.y - h.y) * k
                elif h.wait <= 0:
                    f.hit(h.dmg, h.hits, h.type)
                    h.wait = h.cd / eff
                    if h.splash:
                        for o in crowd:
                            if o is not f and math.hypot(o.x - f.x, o.y - f.y) <= 30:
                                o.hit(h.dmg * .3, 1, h.type)
            crowd = [f for f in crowd if f.hp > 0]
            for h in [h for h in heroes if h.hp <= 0]:
                heroes.remove(h)
                self.deaths += 1
                if self.lives > 0:
                    self.lives -= 1
                    waiting.append((t + self.g["respawn"] * FPS, h.role))
            if ship <= 0:
                return self.end("배가 부서짐")
            if not heroes and not waiting:
                return self.end("전멸")
        self.t += end
        self.ship = ship
        return self.end("탈출")

    def end(self, how):
        self.how = how
        return self


ORDER = {"서쪽 먼저": ["west", "east", "northwest", "northeast"],
         "동쪽 먼저": ["east", "west", "northwest", "northeast"],
         "북동 먼저": ["west", "east", "northeast", "northwest"]}


def plans():
    mix = {"money": "mix", "bodies": []}
    out = {name: {**mix, "order": o} for name, o in ORDER.items()}
    out["질럿 길"] = {**mix, "order": ORDER["서쪽 먼저"], "bodies": ["guard", "storm"]}
    out["드라군 길"] = {**mix, "order": ORDER["서쪽 먼저"], "bodies": ["gunner", "cannon"]}
    out["공격만"] = {**mix, "money": "attack", "order": ORDER["서쪽 먼저"]}
    out["방어만"] = {**mix, "money": "armor", "order": ORDER["서쪽 먼저"]}
    out["몸 먼저"] = {**mix, "money": "body", "order": ORDER["서쪽 먼저"]}
    out["몸 안 바꿈"] = {**mix, "money": "stats", "order": ORDER["서쪽 먼저"]}
    out["서쪽에서만 벌기"] = {**mix, "order": ORDER["서쪽 먼저"], "farm": ["west"], "stay": 24}
    return out


def table(game, stats, tries, heads=(1, 2, 4), skills=("보통",), only=None):
    rows = []
    for name, plan in plans().items():
        if only and name not in only:
            continue
        for n in heads:
            for skill in skills:
                runs = [Run(game, stats, n, skill, plan, s).play() for s in range(tries)]
                won = [r for r in runs if r.how == "탈출"]
                rows.append({"plan": name, "heads": n, "skill": skill, "won": len(won), "tries": tries,
                             "minutes": statistics.mean(r.t for r in runs) / 60,
                             "deaths": statistics.mean(r.deaths for r in runs),
                             "parts": statistics.mean(len(r.done) for r in runs),
                             "ends": sorted({r.how for r in runs}), "run": runs[0]})
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--game", default=os.path.join(HERE, "data", "game.json"))
    ap.add_argument("--stats", help="unit-stats --json 결과 파일 (없으면 설치본에서 읽는다)")
    ap.add_argument("--tries", type=int, default=3)
    ap.add_argument("--heads", type=int, nargs="*", default=[1, 2, 4])
    ap.add_argument("--skill", nargs="*", default=["보통"], choices=list(SKILL))
    ap.add_argument("--plan", nargs="*")
    ap.add_argument("--log", action="store_true")
    args = ap.parse_args()
    with open(args.game, encoding="utf-8") as f:
        game = json.load(f)
    if args.stats:
        with open(args.stats, encoding="utf-8") as f:
            raw = json.load(f)
    else:
        import recipe
        raw = recipe.unit_stats()
    for r in table(game, load_stats(raw), args.tries, args.heads, args.skill, args.plan):
        print(f'{r["plan"]:<10} {r["heads"]}인 {r["skill"]}  {r["won"]}/{r["tries"]}  {r["minutes"]:5.1f}분 '
              f'죽음 {r["deaths"]:4.1f}  부품 {r["parts"]:.1f}  {",".join(r["ends"])}')
        if args.log:
            print("   ", r["run"].log, r["run"].level[0], round(r["run"].earned), "ship", getattr(r["run"], "ship", None))


if __name__ == "__main__":
    main()
