#!/usr/bin/env python3
"""감염 술래잡기 난이도를 재는 모의. 게임이 아니라 근사다.

    python3 simulate.py                    # 1명: 놀이 방법마다 이기는 비율
    python3 simulate.py --people 2,4,6     # 여럿일 때 대원이 이기는 비율과 살아남는 수
    python3 simulate.py --only 보통 --games 40 --rules 파일

맵을 실제로 만들어 걷는 칸을 얻고, 타일 한 칸을 단위로 대원과 감염자를 움직인다.
규칙은 recipe.py 의 트리거와 같게 적었다. 닿음은 1타일 안, 속도는 recipe.SPEED 값이다.
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import tempfile

import recipe

FPS = 1 / 0.042
STEP = 0.2
N = recipe.SIZE
FAR = 10 ** 6


class World:
    def __init__(self, rules, places):
        self.r, self.p = rules, places
        with tempfile.TemporaryDirectory() as d:
            b = recipe.Builder(os.path.join(d, "w.scx"), rules, places, recipe.load("theme.json"))
            b.terrain()
            seen = b.check_walk()
        ok = {(x, y) for x in range(N) for y in range(N) if (x * 4 + 2, y * 4 + 2) in seen}
        self.at = sorted(ok)
        self.id = {t: i for i, t in enumerate(self.at)}
        self.near = []
        for x, y in self.at:
            row = []
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if (dx or dy) and (x + dx, y + dy) in ok and (x + dx, y) in ok and (x, y + dy) in ok:
                        row.append((self.id[x + dx, y + dy], 14 if dx and dy else 10))
            self.near.append(row)
        self.memo = {}
        self.sample = [i for i, (x, y) in enumerate(self.at) if x % 3 == 0 and y % 3 == 0]
        node = lambda at: self.id[tuple(at)]
        self.start = [node(a) for a in places["start"]]
        self.nest = node(places["nest"])
        x, y = places["nest"]
        self.nest_area = [i for i, (u, v) in enumerate(self.at) if abs(u - x) <= 2 and abs(v - y) <= 1]
        self.radios = [node(s["pad"]) for s in places["radios"]]
        self.crates = [node(s["pad"]) for s in places["crates"]]
        self.holes = [[(node(t["a"]["pad"]), node(t["b"]["out"])), (node(t["b"]["pad"]), node(t["a"]["out"]))]
                      for t in places["tunnels"]]
        self.patrol = [node(a) for a in places["patrol"]]

    def dist(self, goal):
        """goal 까지의 길이(1/10 타일). 한 번 셈한 것은 남겨 둔다."""
        got = self.memo.get(goal)
        if got is None:
            got = [FAR] * len(self.at)
            got[goal] = 0
            ring, d = {0: [goal]}, 0
            while ring:
                while d not in ring:
                    d += 1
                for n in ring.pop(d):
                    if got[n] == d:
                        for m, c in self.near[n]:
                            if d + c < got[m]:
                                got[m] = d + c
                                ring.setdefault(d + c, []).append(m)
            self.memo[goal] = got
        return got

    def advance(self, node, goal, length):
        """node 에서 goal 쪽으로 length 만큼 간 자리."""
        field = self.dist(goal)
        while node != goal:
            n, c = min(self.near[node], key=lambda e: field[e[0]] + e[1])
            if c > length:
                break
            length -= c
            node = n
        return node

    def gap(self, a, b):
        (x, y), (u, v) = self.at[a], self.at[b]
        return max(abs(x - u), abs(y - v))


class Body:
    def __init__(self, node, speed):
        self.node, self.speed, self.left = node, speed * FPS / 32, 0.0

    def go(self, w, goal, speed=None):
        self.left = min(self.left + (speed or self.speed) * STEP * 10, 30)
        field = w.dist(goal)
        while self.node != goal:
            n, c = min(w.near[self.node], key=lambda e: field[e[0]] + e[1])
            if c > self.left:
                return
            self.left -= c
            self.node = n
        self.left = 0


# 실력: 보이는 거리(타일), 생각하는 간격(초), 울음소리 때를 셈하는지, 남기는 여유(초), 헛디딤 비율
SKILL = {
    "서투름": dict(sight=6, think=0.8, rhythm=False, spare=0.0, slip=0.25, picks=5),
    "보통": dict(sight=8, think=0.5, rhythm=True, spare=0.6, slip=0.08, picks=9),
    "잘함": dict(sight=11, think=0.4, rhythm=True, spare=1.0, slip=0.0, picks=16),
}
PLANS = ["가만히", "구석 숨기", "도망만", "무전기만", "상자 옆", *SKILL]


class Runner(Body):
    def __init__(self, node, plan, flares, rng):
        super().__init__(node, recipe.SPEED["runner"]["Terran Civilian"])
        self.plan, self.flares, self.rng = plan, flares, rng
        self.s = SKILL.get(plan, SKILL["보통"])
        self.goal, self.work, self.on, self.safe, self.next = node, 0.0, None, 0.0, 0.0
        self.seen, self.alive, self.catches = {}, True, 0
        self.corner = None

    def choose(self, g):
        w, plan = g.w, self.plan
        for z in g.zombies:
            if w.gap(self.node, z.node) <= self.s["sight"]:
                self.seen[z] = (z.node, g.t)
        self.seen = {z: v for z, v in self.seen.items() if g.t - v[1] < 6}
        fields = [w.dist(v[0]) for v in self.seen.values()]
        danger = lambda n: min((f[n] for f in fields), default=400)
        mine = w.dist(self.node)
        if plan == "가만히":
            return self.node
        if plan == "구석 숨기":            # 둥지에서 먼 구석 하나를 골라 끝까지 서 있는다
            if self.corner is None:
                far = sorted(w.sample, key=lambda n: -w.dist(w.nest)[n])[:40]
                self.corner = self.rng.choice(far)
            return self.corner
        if plan == "상자 옆":
            return min(w.crates, key=lambda n: mine[n])
        open_radios = [n for k, n in enumerate(w.radios) if k not in g.on]
        if plan == "무전기만" and open_radios:
            return min(open_radios, key=lambda n: mine[n])
        speed = self.speed * 10
        howl_gain = 0
        if self.s["rhythm"]:
            wait = g.rules["howl"]["every"] - (g.play_time % g.rules["howl"]["every"])
            rushing = g.rushing()
            howl_gain = 1.1 * 10 * g.rules["howl"]["lasts"]
        lead = danger(self.node)

        def fits(n, hold):
            """그곳에서 hold 초 서 있어도 잡히지 않는지."""
            total = mine[n] / speed + hold + self.s["spare"]
            bonus = howl_gain if self.s["rhythm"] and (rushing or wait < total) else 0
            return danger(n) - bonus > total * speed + 10
        if plan != "도망만":
            radio, crate = g.rules["radio"]["hold"], g.rules["crate"]["hold"]
            goals = [(mine[n], n) for n in open_radios if fits(n, radio - (self.work if self.node == n else 0))]
            if self.flares < g.rules["flares"]["max"]:
                goals += [(mine[n] - (60 if not self.flares else 0), n) for k, n in enumerate(w.crates)
                          if g.crate_wait[k] <= 0 and fits(n, crate - (self.work if self.node == n else 0))]
            if goals:
                return min(goals)[1]
            if lead < 70 + howl_gain * 0.5:
                holes = [(mine[a], a) for k, pair in enumerate(w.holes) if g.hole_wait[k] <= 0
                         for a, _ in pair if mine[a] + 10 < danger(a)]
                if holes:
                    return min(holes)[1]
        if lead > 160:
            return self.node
        if self.rng.random() < self.s["slip"]:
            return self.goal
        return self.flee(g)

    def flee(self, g):
        """몇 군데를 골라 8초쯤 앞을 그려 보고, 끝까지 가장 멀리 떨어져 있는 쪽으로 간다."""
        w = g.w
        mine = w.dist(self.node)
        ahead = [n for n in w.sample if 50 <= mine[n] <= 260]
        picks = self.rng.sample(ahead, min(len(ahead), self.s["picks"])) + [self.goal]
        fast = self.s["rhythm"] and g.howl_soon(4)
        chase = (5.2 if fast else 4.0) * FPS / 32 * 10
        best, best_score = self.goal, -FAR
        for goal in picks:
            me, zs, score = self.node, [v[0] for v in self.seen.values()], 0
            for step in range(8):
                me = w.advance(me, goal, self.speed * 10)
                zs = [w.advance(z, me, chase) for z in zs]
                lead = min((w.dist(me)[z] for z in zs), default=400)
                if lead <= 15:
                    score = -FAR + step
                    break
                score = lead
            if score > best_score:
                best, best_score = goal, score
        return best


class Zombie(Body):
    def __init__(self, node, person=None):
        super().__init__(node, recipe.SPEED["zombie"]["Protoss Zealot"])
        self.person, self.fast, self.goal, self.hungry = person, False, node, 0.0


class Game:
    def __init__(self, w, rules, people, plan, seed):
        self.w, self.rules, self.t, self.play_time = w, rules, 0.0, 0.0
        self.rng = random.Random(seed)
        plans = [plan] * people
        self.runners = [Runner(w.start[i], p, rules["flares"]["start"], self.rng) for i, p in enumerate(plans)]
        self.zombies, self.on, self.noise = [], set(), None
        self.crate_wait, self.hole_wait = [0.0] * len(w.crates), [0.0] * len(w.holes)
        self.left = rules["rescue"]
        self.waves = [(v["at"], v["crowd"][people - 1]) for v in rules["horde"]]
        self.people = people

    def rushing(self):
        h = self.rules["howl"]
        return self.play_time >= h["every"] and self.play_time % h["every"] < h["lasts"]

    def howl_soon(self, within):
        every = self.rules["howl"]["every"]
        return self.rushing() or every - self.play_time % every < within

    def alive(self):
        return [r for r in self.runners if r.alive]

    def catch(self, r, z):
        if r.flares and r.safe <= 0:
            r.flares -= 1
            r.safe = 1.0
            for o in self.zombies:
                if self.w.gap(o.node, r.node) <= 1:
                    o.node = o.goal = self.w.nest
            return
        if r.safe > 0:
            return
        r.alive = False
        for o in self.runners:             # 갓 감염된 사람이 곁까지 옮기지 않게 1초 틈이 있다
            o.safe = max(o.safe, 1.0)
        if z.person:
            z.person.catches += 1
            z.fast = True
        self.zombies.append(Zombie(r.node, r))

    def run(self):
        w, rules = self.w, self.rules
        head = rules["head_start"]
        while True:
            self.t += STEP
            playing = self.t >= head
            if playing:
                if not self.play_time:
                    for r in self.rng.sample(self.runners, rules["first_zombies"][self.people - 1]):
                        r.alive = False
                        self.zombies.append(Zombie(w.nest, r))
                self.play_time += STEP
                self.left -= STEP
                for at, count in [v for v in self.waves if v[0] <= self.play_time]:
                    self.zombies += [Zombie(self.rng.choice(w.nest_area)) for _ in range(count)]
                self.waves = [v for v in self.waves if v[0] > self.play_time]
            self.crate_wait = [v - STEP for v in self.crate_wait]
            self.hole_wait = [v - STEP for v in self.hole_wait]
            for r in self.alive():
                self.step_runner(r, playing)
            alive = self.alive()
            if playing:
                self.step_zombies(alive)
                alive = self.alive()
                if not alive:
                    return dict(win=False, time=self.play_time, radios=len(self.on), left=0)
                if self.left <= 0:
                    return dict(win=True, time=self.play_time, radios=len(self.on), left=len(alive))

    def step_runner(self, r, playing):
        w, rules = self.w, self.rules
        r.safe -= STEP
        if self.t >= r.next:
            r.next = self.t + r.s["think"]
            r.goal = r.choose(self)
        r.go(w, r.goal)
        pad = None
        for k, n in enumerate(w.radios):
            if k not in self.on and w.gap(n, r.node) <= 1:
                pad = ("r", k, rules["radio"]["hold"])
        for k, n in enumerate(w.crates):
            if self.crate_wait[k] <= 0 and w.gap(n, r.node) <= 1 and r.flares < rules["flares"]["max"]:
                pad = ("c", k, rules["crate"]["hold"])
        if not playing or pad is None:
            r.work = 0
        else:
            r.work += STEP
            if pad[0] == "r" and r.work < 1.5 * STEP:
                self.noise = w.radios[pad[1]]
            if r.work >= pad[2]:
                r.work = 0
                if pad[0] == "r":
                    self.on.add(pad[1])
                    self.left -= rules["radio"]["cut"]
                else:
                    self.crate_wait[pad[1]] = rules["crate"]["refill"]
                    r.flares += 1
        for k, pair in enumerate(w.holes):
            for a, out in pair:
                # 구멍을 목표로 삼았을 때만 들어간다. 지나가다 밟는 일은 셈하지 않는다.
                if self.hole_wait[k] <= 0 and r.goal == a and w.gap(a, r.node) <= 1:
                    r.node = r.goal = out
                    r.next = 0
                    self.hole_wait[k] = rules["tunnel_refill"]
                    return

    def step_zombies(self, alive):
        w, rules = self.w, self.rules
        tick = int(self.play_time) != int(self.play_time - STEP)
        turn = int(self.play_time / recipe.ROAM_STEP) != int((self.play_time - STEP) / recipe.ROAM_STEP)
        smell = int(self.play_time / rules["smell"]) != int((self.play_time - STEP) / rules["smell"])
        rush = self.rushing()
        for z in self.zombies:
            r = min(alive, key=lambda r: w.gap(r.node, z.node))
            gap = w.gap(r.node, z.node)
            if z.person:                       # 사람: 보이면 쫓고, 안 보이면 냄새 난 곳으로 간다
                z.hungry += STEP
                z.fast = z.fast or z.hungry >= rules["hungry"]
                if gap <= 8 or smell:
                    z.goal = r.node
                elif self.noise is not None:
                    z.goal = self.noise
            else:                              # 컴퓨터: recipe.Script.hunt 와 같은 차례
                x, y = w.at[z.node]
                q = {(0, 0): 0, (1, 0): 1, (1, 1): 2, (0, 1): 3}[x >= N // 2, y >= N // 2]
                if self.noise is not None:
                    z.goal = self.noise
                elif turn:
                    turned = recipe.ROAM[int(self.play_time / recipe.ROAM_STEP) % len(recipe.ROAM)]
                    z.goal = w.patrol[4 if turned is None else (q + turned) % 4]
                if gap <= 5 or tick and (rush or gap <= rules["chase_tiles"]):
                    z.goal = r.node
            fast = z.fast if z.person else rush
            speed = recipe.SPEED["fast_zombie"]["Zerg Zergling"] * FPS / 32 if fast else z.speed
            z.go(w, z.goal, speed)
            for r in alive:
                if r.alive and w.gap(r.node, z.node) <= 1:
                    self.catch(r, z)
                    alive = [a for a in alive if a.alive]
                    break
            if not alive:
                return
        self.noise = None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--people", default="1")
    ap.add_argument("--only", help="한 가지 방법만 (쉼표로 여럿)")
    ap.add_argument("--games", type=int, default=20)
    ap.add_argument("--rules")
    a = ap.parse_args()
    args = recipe.parser().parse_args(["x"] + (["--rules", a.rules] if a.rules else []))
    rules, places, _ = recipe.configure(args)
    w = World(rules, places)
    for people in map(int, a.people.split(",")):
        plans = a.only.split(",") if a.only else PLANS if people == 1 else list(SKILL)
        for plan in plans:
            got = [Game(w, rules, people, plan, s).run() for s in range(a.games)]
            wins = sum(g["win"] for g in got)
            avg = lambda k: sum(g[k] for g in got) / len(got)
            print(f"{people}명 {plan:<5} 대원 승 {wins * 100 // len(got):3d}%  시간 {avg('time'):5.0f}초  "
                  f"무전기 {avg('radios'):.1f}  남은 대원 {avg('left'):.1f}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
