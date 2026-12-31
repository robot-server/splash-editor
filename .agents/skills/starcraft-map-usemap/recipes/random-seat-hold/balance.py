"""싸움 모의와 난이도 검사.

    python3 balance.py 설계.json                     recipe.py 와 같은 난이도 표
    python3 balance.py 설계.json --find 3 [--all]     3단계를 잘 막는 세트 조합을 찾는다(정답을 정할 때)
    python3 balance.py 설계.json --modes              쉬움·보통·어려움을 견준다

StarCraft 를 돌리는 것이 아니라 units.dat 의 사거리·공격 주기·피해 꼴·범위 피해로 흉내 낸 어림값이다.
단계가 끝나면 부대를 모두 거두므로 단계끼리는 따로 돌리고, 라이프가 깎인 양만 더한다.
한 칸은 16픽셀, 한 걸음은 6프레임이다.
"""
import argparse
import heapq
import itertools
import math
import os
import random
import sys
import tempfile

import plan as P

STEP = 6
MULT = {1: {1: .5, 2: .75, 3: 1}, 2: {1: 1, 2: .5, 3: .25}, 3: {1: 1, 2: 1, 3: 1}, 4: {1: 1, 2: 1, 3: 1}, 0: {1: 1, 2: 1, 3: 1}}
WIDE = {2, 19, 3, 17, 5, 23, 66, 78, 68, 76, 103, 39, 48}       # 두 칸을 차지하는 유닛
LURKER, TEMPLAR, MEDIC = 103, 67, 34
STIM = (0, 20, 32, 10)                                           # 스팀팩을 쓰는 유닛
INSIDE = 64                                                      # 벙커 안에서 늘어나는 사거리(픽셀). 벙커 가운데에서 잰다
SKILL = {"solo": .45, "party": .8, "careless": .25}              # 부대를 다루는 솜씨. 혼자면 자리마다 손이 덜 간다
AROUND = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
CAP = 1.5                                                        # 라이프를 이만큼 잃으면 더 보지 않는다


class Unit:
    __slots__ = ("key", "id", "x", "y", "s", "hp", "top", "sh", "armor", "size", "speed", "go", "reach", "low", "cool", "dmg", "kind", "hits",
                 "splash", "ready", "target", "energy", "organic", "seat", "beat", "home", "idle", "hidden", "still", "gun", "inside", "cells", "crew")


class Field:
    """지형을 모의에 쓸 칸으로 바꿔 둔 것. 설계마다 한 번 만든다."""

    def __init__(self, design, grid):
        self.d, self.w, self.h = design, design.w * 2, design.h * 2
        w, h = self.w, self.h
        self.walk = [all(grid[y * 2 + b][x * 2 + a] for a in (0, 1) for b in (0, 1)) and 0 < x < w - 2 and 0 < y < h - 2 for y in range(h) for x in range(w)]
        core, p = design.units["core"], design.place
        size = design.stats[str(core["id"])]
        cw, ch = size["place_w"] * 2, size["place_h"] * 2
        cx, cy = int(p["core"][0] * 2 - cw / 2), int(p["core"][1] * 2 - ch / 2)
        self.core_cells = [(x, y) for x in range(cx, cx + cw) for y in range(cy, cy + ch)]
        self.core_at, self.core_r = (cx + cw / 2, cy + ch / 2), min(cw, ch) / 2
        # 라이프까지의 거리. 두 칸짜리 유닛은 좁은 틈에 끼므로 따로 잰다
        self.far, self.detours = [None, self.distance(1), self.distance(2)], {}
        # 자리마다 돌아다닐 수 있는 칸
        zones, self.region = design.zones(), []
        for k, seat in enumerate(design.seats, 1):
            blocks = [zones[f"front{k}"], zones[f"back{k}"]]
            shut = lambda x, y: any(z[0] * 2 <= x < z[2] * 2 and z[1] * 2 <= y < z[3] * 2 for z in blocks)
            start = (int(seat["at"][0] * 2), int(seat["at"][1] * 2))
            seen, line = {start}, [start]
            for x, y in line:
                for a, b in AROUND[:4]:
                    q = (x + a, y + b)
                    if q not in seen and self.walk[q[1] * w + q[0]] and not shut(*q):
                        seen.add(q)
                        line.append(q)
            self.region.append(seen)
        g = p["gate"]
        self.gate = [(x, y) for x in range(int(g[0] * 2), int(g[2] * 2)) for y in range(int(g[1] * 2), int(g[3] * 2)) if self.walk[y * w + x] and self.far[1][y * w + x] < 1e9]
        self.kinds = {k: self.spec(k, u["id"]) for k, u in design.units.items() if k != "picker"}
        for k, u in design.units.items():
            if u["id"] in P.SIEGE:
                self.kinds[k + "+"] = {**self.spec(k, P.SIEGE[u["id"]]), "dmg": round(u["hit"] * 7 / 3), "low": 64, "speed": 0}

    def around(self, cells):
        """건물이 선 칸을 돌아서 라이프까지 가는 거리."""
        if cells not in self.detours:
            self.detours[cells] = [None, self.distance(1, cells), self.distance(2, cells)]
        return self.detours[cells]

    def distance(self, size, shut=()):
        w, h, walk = self.w, self.h, self.walk
        if shut:
            walk = walk[:]
            for x, y in shut:
                walk[y * w + x] = False
        fits = walk if size == 1 else [walk[i] and i + w + 1 < w * h and walk[i + 1] and walk[i + w] and walk[i + w + 1] for i in range(w * h)]
        far, todo = [1e9] * (w * h), []
        for x, y in self.core_cells:
            far[y * w + x] = 0
            todo.append((0, x, y))
        while todo:
            n, x, y = heapq.heappop(todo)
            if n > far[y * w + x]:
                continue
            for a, b in AROUND:
                i, m = (y + b) * w + x + a, n + (1.4 if a and b else 1)
                if m < far[i] and fits[i] and (not (a and b) or fits[y * w + x + a] and fits[(y + b) * w + x]):
                    far[i] = m
                    heapq.heappush(todo, (m, x + a, y + b))
        return far

    def spec(self, key, unit):
        d, u = self.d, self.d.units[key]
        s, b = d.stats[str(unit)], d.body(unit)
        return dict(key=key, id=unit, hp=u["hp"], sh=u.get("shields", 0), armor=u["armor"], size=s["size"] or 3, organic=s["organic"],
                    speed=d.row(u["id"]).get("speed", 0), reach=b["ground_range"], cool=b["ground_cooldown"] or 30, dmg=u.get("hit", 0),
                    kind=b["ground_dmg_type"], hits=max(1, b["ground_hits"] * b["ground_dmg_factor"]), gun=b["ground_weapon"] != P.NONE,
                    splash=(b["splash_inner"], b["splash_medium"], b["splash_outer"]), low=0, s=2 if u["id"] in WIDE else 1)


class Fight:
    """한 단계. picks 는 자리 1부터 차례로 놓이는 세트."""

    def __init__(self, field, stage, picks, skill, seed, mode="normal", where=None):
        self.f, self.rng, self.skill, self.far = field, random.Random(seed), skill, field.far
        self.w, self.occ = field.w, [None if ok else 1 for ok in field.walk]
        self.foes, self.ours, self.mines, self.time, self.hurt_core = [], [], [], 0, 0.0
        self.kills, self.life = [0] * len(picks), field.d.units["core"]["hp"] * field.d.rules["normal_life"] / 100
        for x, y in field.core_cells:
            self.occ[y * self.w + x] = 1
        self.core = self.make("core", 0, 0)
        self.core.x, self.core.y = field.core_at
        for wall in field.d.place["walls"]:
            if mode == "easy" or mode == "normal" and wall["keep"] == "normal":
                for x, y in wall["at"]:
                    u = self.make("wall", int(x * 2), int(y * 2))
                    u.s, u.seat = 2, None
                    if self.free(u, u.x, u.y):
                        self.put(u)
                        self.ours.append(u)
        if where:
            self.construct(picks, where)
        for k, sid in enumerate(picks):
            self.troop(k, field.d.group(sid))
        self.waves = [(key, size) for key, size, times in stage["waves"] for _ in range(times)]
        self.gap, self.next = stage["gap"] * P.FRAMES, 0

    def make(self, key, x, y):
        s, u = self.f.kinds[key], Unit()
        for name in ("key", "id", "hp", "sh", "armor", "size", "speed", "reach", "low", "cool", "dmg", "kind", "hits", "splash", "organic", "s", "gun"):
            setattr(u, name, s[name])
        u.x, u.y, u.top, u.go, u.ready, u.target, u.energy = x, y, s["hp"], 0, self.rng.randrange(12), None, 0
        u.seat, u.beat, u.home, u.idle, u.hidden, u.still = None, self.rng.randrange(6), (x, y), 0, False, False
        u.inside = u.cells = u.crew = None
        return u

    # --- 칸 ---

    def free(self, u, x, y):
        occ, i = self.occ, y * self.w + x
        if u.s == 1:
            return occ[i] is None or occ[i] is u
        for j in (i, i + 1, i + self.w, i + self.w + 1):
            if occ[j] is not None and occ[j] is not u:
                return False
        return True

    def put(self, u, new=None):
        i = u.y * self.w + u.x
        for j in (i,) if u.s == 1 else (i, i + 1, i + self.w, i + self.w + 1):
            self.occ[j] = None
        if new:
            u.x, u.y = new
        i = u.y * self.w + u.x
        for j in (i,) if u.s == 1 else (i, i + 1, i + self.w, i + self.w + 1):
            self.occ[j] = u

    def drop(self, u):
        if u.cells:                                     # 건물. 벙커면 안에 있던 유닛이 나온다
            for x, y in u.cells:
                self.occ[y * self.w + x] = None
            left = frozenset(c for b in self.ours if b.cells and b.hp > 0 for c in b.cells)
            self.far = self.f.around(left) if left else self.f.far
            for v in u.crew:
                cell = min((c for c in self.f.region[v.seat] if self.free(v, *c)), key=lambda c: abs(c[0] - u.x) + abs(c[1] - u.y), default=None)
                v.inside, v.hidden, v.still, v.reach = None, False, False, v.reach - INSIDE
                if cell:
                    v.x, v.y = v.home = cell
                    self.put(v)
                else:
                    v.hp = 0
            return
        if u.inside:
            return
        i = u.y * self.w + u.x
        for j in (i,) if u.s == 1 else (i, i + 1, i + self.w, i + self.w + 1):
            if self.occ[j] is u:
                self.occ[j] = None

    def construct(self, picks, where):
        """일꾼이 있는 자리에 건물을 놓는다. 한 사람이 짓는 수는 정해져 있어, 혼자면 여러 자리를 맡아도 그만큼만 짓는다."""
        d, job, alone = self.f.d, self.f.d.build, self.skill == SKILL["solo"]
        seats = [k for k, sid in enumerate(picks) if "worker" in d.group(sid)]
        jobs = [seats[i % len(seats)] for i in range(job.limit)] if alone and seats else [k for k in seats for _ in range(job.limit)]
        taken = []
        for k in seats:
            (fx, fy), (dx, dy) = d.lane_point(d.arc(*d.seats[k]["at"])[0])
            want = {"front": -4, "middle": 0, "back": 4}.get(where)
            for i in range(jobs.count(k)):
                side = (-1) ** i * (job.w * abs(dy) + job.h * abs(dx) + 1) / 2
                x, y = fx + dx * (want or 0) - dy * side - job.w / 2, fy + dy * (want or 0) + dx * side - job.h / 2
                free = [c for c in job.spots[k] if not any(abs(c[0] - a) < job.w and abs(c[1] - b) < job.h for a, b in taken)]
                if not free:
                    break
                at = self.rng.choice(free) if where == "any" else min(free, key=lambda c: abs(c[0] - x) + abs(c[1] - y))
                taken.append(at)
                u = self.make("work", at[0] * 2 + job.w - 2, at[1] * 2 + job.h - 2)
                u.s, u.seat, u.crew = 4, k, []
                u.cells = [(a, b) for a in range(at[0] * 2, (at[0] + job.w) * 2) for b in range(at[1] * 2, (at[1] + job.h) * 2)]
                for a, b in u.cells:
                    self.occ[b * self.w + a] = u
                self.ours.append(u)
        if taken:
            self.far = self.f.around(frozenset(c for u in self.ours if u.cells for c in u.cells))

    def enter(self, u):
        """보병을 벙커에 넣는다. 안에서는 맞지 않고 더 멀리 쏜다."""
        job = self.f.d.build
        home = next((b for b in self.ours if b.cells and b.seat == u.seat and len(b.crew) < job.room), None) if job and u.id in job.holds else None
        if home:
            home.crew.append(u)
            u.x, u.y, u.inside, u.hidden, u.still = home.x + 1, home.y + 1, home, True, True
            u.reach += INSIDE
        return bool(home)

    def troop(self, k, group):
        """부대를 자리에 세운다. 솜씨가 좋으면 몸빵이 앞, 총과 포가 뒤에 선다."""
        d, region = self.f.d, self.f.region[k]
        (fx, fy), (dx, dy) = d.lane_point(d.arc(*d.seats[k]["at"])[0])
        front = min(3.0, d.reach(k + 1) - 1)
        for key, n in group.items():
            for _ in range(n):
                u = self.make(key, 0, 0)
                u.seat = k
                if key == "worker":                     # 수리는 셈하지 않는다. 뒤에서 자리만 차지한다
                    u.gun = False
                elif self.enter(u):
                    if u.id in STIM and self.skill > .4:
                        u.cool, u.hp = round(u.cool * (1 - .4 * self.skill)), u.hp - 10
                    self.ours.append(u)
                    continue
                melee = u.gun and u.reach < 48
                want = -front if melee else front * .8 if u.id in P.SIEGE or u.id in (MEDIC, TEMPLAR) or key == "worker" else 0
                careful = self.rng.random() < self.skill + .15
                want = want if careful else self.rng.uniform(-front, front)
                side = self.rng.uniform(-1, 1) * d.place["width"] * .35
                tx, ty = (fx + dx * want - dy * side) * 2, (fy + dy * want + dx * side) * 2
                best = min((c for c in region if (c[0], c[1]) and self.free(u, *c)), key=lambda c: abs(c[0] - tx) + abs(c[1] - ty), default=None)
                if best is None:
                    continue
                u.x, u.y = u.home = best
                self.put(u)
                if u.id in P.SIEGE and careful:
                    v = self.f.kinds[key + "+"]
                    u.reach, u.low, u.cool, u.dmg, u.splash, u.kind, u.still = v["reach"], v["low"], v["cool"], v["dmg"], v["splash"], v["kind"], True
                    u.ready += round((1 - self.skill) * 100)
                elif u.id == LURKER:
                    u.hidden = u.still = True
                    u.ready += round((1 - self.skill) * 100)
                elif u.id in (MEDIC, TEMPLAR):
                    u.energy = 200
                elif u.id in (2, 19):
                    self.mines += [((fx - dx * self.rng.uniform(1, 5)) * 2 + self.rng.uniform(-6, 6), (fy - dy * self.rng.uniform(1, 5)) * 2 + self.rng.uniform(-6, 6), k)
                                   for _i in range(round(3 * self.skill))]
                elif u.id in STIM and self.skill > .4:       # 스팀팩
                    u.cool, u.hp = round(u.cool * (1 - .4 * self.skill)), u.hp - 10
                self.ours.append(u)

    # --- 한 걸음 ---

    @staticmethod
    def gap_to(u, v):
        """몸 끝에서 끝까지의 픽셀."""
        a, b = u.s / 2, v.s / 2
        return max(0, math.hypot(u.x + a - v.x - b, u.y + a - v.y - b) - a - b) * 16

    def gap_core(self, u):
        return max(0, math.hypot(u.x + u.s / 2 - self.core.x, u.y + u.s / 2 - self.core.y) - u.s / 2 - self.f.core_r) * 16

    def walk(self, u, tx=None, ty=None, region=None):
        """목표 쪽(없으면 라이프 쪽)으로 speed 만큼 간다. 막히면 옆으로 비킨다."""
        u.go += u.speed * STEP / 16
        if u.go < 1:
            return False
        far, w, moved, dice, free = self.far[u.s], self.w, False, self.rng.random, self.free
        while u.go >= 1:
            x, y = u.x, u.y
            best, low = None, (abs(x - tx) + abs(y - ty) if tx is not None else far[y * w + x]) + .6
            for a, b in AROUND:
                nx, ny = x + a, y + b
                n = (abs(nx - tx) + abs(ny - ty) if tx is not None else far[ny * w + nx]) + dice() * .5
                if n < low and free(u, nx, ny) and (region is None or (nx, ny) in region):
                    best, low = (nx, ny), n
            if best is None:
                u.go = min(u.go, 1)
                break
            u.go -= 1.4 if best[0] != x and best[1] != y else 1
            self.put(u, best)
            moved = True
        return moved

    def hurt(self, v, dmg, kind, hits):
        for _ in range(hits):
            if v.sh > 0:
                cut = min(v.sh, dmg)
                v.sh -= cut
                if cut >= dmg:
                    continue
            v.hp -= max(.5, (dmg - v.armor) * MULT[kind][v.size])

    def strike(self, u, v, mates):
        u.ready += u.cool
        if u.id == LURKER:                       # 가시가 한 줄로 뻗는다
            dx, dy = v.x - u.x, v.y - u.y
            size = math.hypot(dx, dy) or 1
            dx, dy, far = dx / size, dy / size, u.reach / 16 + 1
            for m in mates:
                a, b = m.x - u.x, m.y - u.y
                if not m.inside and 0 <= a * dx + b * dy <= far and abs(a * dy - b * dx) < 1.3:
                    self.hurt(m, u.dmg, u.kind, 1)
            return
        self.hurt(v, u.dmg, u.kind, u.hits)
        inner, mid, outer = u.splash
        if outer:
            r = outer / 16 + 1
            for m in mates:
                if m is not v and not m.inside and abs(m.x - v.x) < r and abs(m.y - v.y) < r:
                    d = (math.hypot(m.x - v.x, m.y - v.y) - .5) * 16
                    if d < outer:
                        self.hurt(m, u.dmg * (1 if d < inner else .5 if d < mid else .25), u.kind, u.hits)

    @staticmethod
    def near(u, others, see, low=0):
        best, x, y = None, u.x, u.y
        far = see / 16 + 1.5
        top, low = far * far, (low / 16) ** 2
        for v in others:
            dx = v.x - x
            if dx > far or dx < -far:
                continue
            dy = v.y - y
            n = dx * dx + dy * dy
            if n < top and n >= low and v.hp > 0:
                best, top = v, n
        return best

    def by_seat(self, units):
        """(둘레 네모, 유닛들). 멀리 있는 자리를 통째로 건너뛰어 빨리 찾는다."""
        out = []
        for _k, team in itertools.groupby(units, key=lambda u: u.seat):
            team = list(team)
            xs, ys = [u.x for u in team], [u.y for u in team]
            out.append((min(xs), min(ys), max(xs), max(ys), team))
        return out

    def scan(self, u, teams, see):
        far, x, y = see / 16 + 1.5, u.x, u.y
        close = [team for a, b, c, d, team in teams if a - far <= x <= c + far and b - far <= y <= d + far]
        return self.near(u, [v for team in close for v in team] if len(close) > 1 else close[0], see) if close else None

    def spawn(self):
        key, size = self.waves[self.next]
        self.next += 1
        cells = self.f.gate[:]
        self.rng.shuffle(cells)
        u = self.make(key, *cells[0])
        for c in cells:
            u.x, u.y = c
            if self.f.far[u.s][c[1] * self.w + c[0]] < 1e9 and self.free(u, *c):
                self.put(u)
                self.foes.append(u)
                size -= 1
                if not size:
                    return
                u = self.make(key, 0, 0)

    def bite(self, u):
        """라이프를 때린다."""
        u.ready += u.cool
        self.hurt_core += max(.5, (u.dmg - self.core.armor) * MULT[u.kind][3]) * u.hits

    def run(self):
        beat, limit, due = 0, (P.LIMITS["fight_seconds"][1] + 170) * P.FRAMES, 0
        core = self.core
        while self.time < limit:
            if self.next < len(self.waves) and self.time >= due:
                self.spawn()
                due += self.gap
            armed = self.by_seat([u for u in self.ours if u.gun and not u.hidden or u.id == MEDIC or u.crew and any(v.hp > 0 for v in u.crew)])
            plain = self.by_seat([u for u in self.ours if not u.hidden])
            for f in self.foes:
                f.ready = max(f.ready - STEP, -STEP)
                if f.target is None or f.target.hp <= 0 or beat % 6 == f.beat:
                    f.target = self.scan(f, armed, max(170, f.reach + 32)) or self.scan(f, plain, 60)
                    if f.idle > 3:                   # 길이 막혔다. 앞의 것부터 부순다
                        f.target = self.scan(f, plain, max(40, f.reach)) or f.target
                v = f.target
                if v and self.gap_to(f, v) <= f.reach + 10:
                    f.idle = 0
                    if f.ready <= 0:
                        self.strike(f, v, self.ours)
                    continue
                if self.gap_core(f) <= f.reach + 10:
                    if f.ready <= 0:
                        self.bite(f)
                    continue
                f.idle = 0 if (self.walk(f, v.x, v.y) if v and f.idle < 4 else self.walk(f)) else f.idle + 1
            for u in self.ours:
                if not u.gun and u.id not in (MEDIC, TEMPLAR):
                    continue
                u.ready = max(u.ready - STEP, -STEP)
                if u.id == MEDIC:
                    self.heal(u)
                    continue
                if u.id == TEMPLAR:
                    self.storm(u)
                    continue
                if u.target is None or u.target.hp <= 0 or beat % 6 == u.beat:
                    u.target = self.near(u, self.foes, u.reach if u.still else max(u.reach + 40, 120 + 200 * self.skill), u.low)
                v = u.target
                if v and self.gap_to(u, v) <= u.reach + 10:
                    if u.ready <= 0:
                        self.strike(u, v, self.foes)
                        self.count(u)
                elif not u.still and u.speed:
                    if v:
                        self.walk(u, v.x, v.y, self.f.region[u.seat])
                    elif abs(u.x - u.home[0]) + abs(u.y - u.home[1]) > 3:
                        self.walk(u, *u.home, self.f.region[u.seat])
            for m in self.mines[:]:
                if any(abs(f.x - m[0]) < 3 and abs(f.y - m[1]) < 3 for f in self.foes):
                    self.mines.remove(m)
                    for f in self.foes:
                        d = math.hypot(f.x - m[0], f.y - m[1]) * 16
                        if d < 100:
                            self.hurt(f, 125 * (1 if d < 50 else .5 if d < 75 else .25), 1, 1)
                            self.kills[m[2]] += f.hp <= 0
            if core.gun and self.hurt_core < self.life:
                core.ready -= STEP
                if core.ready <= 0:
                    v = self.near(core, self.foes, core.reach)
                    if v:
                        self.strike(core, v, self.foes)
            for side in (self.foes, self.ours):
                if any(u.hp <= 0 for u in side):
                    for u in side:
                        if u.hp <= 0:
                            self.drop(u)
                    side[:] = [u for u in side if u.hp > 0]
            self.time += STEP
            beat += 1
            if not self.foes and self.next >= len(self.waves) or self.hurt_core > self.life * CAP:
                break
        self.loss = min(CAP, self.hurt_core / self.life) if not self.foes else CAP
        self.seconds = self.time / P.FRAMES
        return self

    def count(self, u):
        if u.splash[2] or u.id == LURKER:
            self.kills[u.seat] += sum(f.hp <= 0 and not f.idle == -9 for f in self.foes)
            for f in self.foes:
                if f.hp <= 0:
                    f.idle = -9
        elif u.target.hp <= 0 and u.target.idle != -9:
            u.target.idle = -9
            self.kills[u.seat] += 1

    def heal(self, u):
        if u.energy < 1:
            return
        hurt = [v for v in self.ours if v.organic and not v.inside and v is not u and v.hp < v.top - 4 and v.seat == u.seat]
        if not hurt:
            return
        v = min(hurt, key=lambda v: abs(v.x - u.x) + abs(v.y - u.y))
        if abs(v.x - u.x) + abs(v.y - u.y) <= 4:
            v.hp, u.energy = min(v.top, v.hp + .78 * STEP), u.energy - .39 * STEP
        else:
            self.walk(u, v.x, v.y, self.f.region[u.seat])

    def storm(self, u):
        if u.energy < 75 or u.ready > 0:
            return
        pack = [f for f in self.foes if abs(f.x - u.x) < 18 and abs(f.y - u.y) < 18]
        if len(pack) < 8:
            return
        v = max(self.rng.sample(pack, min(5, len(pack))), key=lambda v: sum(abs(f.x - v.x) < 3 and abs(f.y - v.y) < 3 for f in pack))
        u.energy, u.ready = u.energy - 75, 40 + 90 * (1 - self.skill)
        for f in pack:
            if abs(f.x - v.x) <= 3 and abs(f.y - v.y) <= 3:
                self.hurt(f, 112 * (.45 + .4 * self.skill), 4, 1)
                self.kills[u.seat] += f.hp <= 0 and f.idle != -9
                f.idle = -9 if f.hp <= 0 else f.idle


# --- 표와 검사 ---

def one(field, i, picks, skill, seed, mode="normal", where="front"):
    """i 단계를 이 세트들로 한 번. 어느 자리에 설지는 씨앗이 뽑는다.
    where 는 일꾼이 건물을 어디에 짓는지다(front, middle, back, any, 안 지으면 None). 선택 항목 build 를 켰을 때만 쓰인다."""
    d, rng = field.d, random.Random(seed * 1000 + i)
    order = [d.outcomes(s)[rng.randrange(len(d.outcomes(s)))] for s in picks]
    rng.shuffle(order)
    return Fight(field, d.stages[i], order, skill, seed * 77 + i, mode, where if d.build else None).run()


def game(rows, life=1.0, tries=4000):
    """단계마다 잰 피해에서 하나씩 뽑아 한 판을 이길 확률과 평균 피해."""
    rng = random.Random(5)
    wins = sum(sum(rng.choice(r) for r in rows) < life for _ in range(tries)) / tries
    return wins, sum(sum(r) / len(r) for r in rows)


def budget(design, mode):
    """이 난이도의 라이프 체력. 보통이 1.00 이다."""
    r = design.rules
    return {"easy": 100, "normal": r["normal_life"], "hard": r["hard_life"]}[mode] / r["normal_life"]


def answers(field, who, mode, games):
    return [[one(field, i, st["answer"], SKILL[who], s, mode).loss for s in range(1, games + 1)] for i, st in enumerate(field.d.stages)]


def judge(design, grid, faults, games=12):
    """난이도 검사. 기준에 어긋나면 faults 에 모은다."""
    f, L, n = Field(design, grid), P.LIMITS, design.n
    stages, seeds = range(len(design.stages)), range(1, games + 1)
    answer = {who: [[one(f, i, design.stages[i]["answer"], SKILL[who], s) for s in seeds] for i in stages] for who in ("solo", "party")}
    loss = {who: [[x.loss for x in r] for r in rows] for who, rows in answer.items()}
    halls = [design.halls[st["hall"] - 1]["sets"] for st in design.stages]

    def anything(i, seed):
        rng = random.Random(seed * 31 + i)
        return [rng.choice(halls[i]) for _ in range(n)]
    loss["random"] = [[one(f, i, anything(i, s), SKILL["careless"], s).loss for s in (1, 2, 3, 4)] for i in stages]
    lines = ["한 판 전체(보통 난이도, 라이프가 1.00 보다 많이 깎이면 진다)", "| 방법 | 이길 확률 | 깎이는 라이프 |", "|---|---|---|"]
    words = {"solo": "혼자, 정답 세트", "party": f"{n}명, 정답 세트", "random": "아무거나 고르기"}
    result = {who: game(rows) for who, rows in loss.items()}
    # 방마다 한 세트만 되풀이. 다른 방에서는 정답을 쓴 것으로 친다
    alone = [[] for _ in stages]
    for h, hall in enumerate(design.halls, 1):
        for sid in hall["sets"]:
            if "random" in design.sets[sid]:
                continue
            rows = [[one(f, i, [sid] * n, SKILL["party"], s).loss for s in (1, 2, 3)] if design.stages[i]["hall"] == h else loss["party"][i] for i in stages]
            for i in stages:
                if design.stages[i]["hall"] == h:
                    alone[i].append(f"{sid} {sum(rows[i]) / len(rows[i]):.2f}")
            result[f"{h}:{sid}"], words[f"{h}:{sid}"] = game(rows), f"{h}번 방에서 늘 {P.plain(design.set_text(sid))}"
    # 한 단계의 정답을 그 방 끝까지 되풀이
    stale = []
    for i in stages:
        others = [j for j in stages if j != i and design.stages[j]["hall"] == design.stages[i]["hall"] and sorted(design.stages[j]["answer"]) != sorted(design.stages[i]["answer"])]
        if others:
            stale.append([one(f, i, design.stages[j]["answer"], SKILL["party"], 1).loss for j in others[:3]])
    # 난이도 순서. 바리케이드는 떼를 뭉치게도 해서 늘 도움이 되지는 않는다
    modes = {(mode, who): game(answers(f, who, mode, n_), budget(design, mode)) for mode, who, n_ in (("easy", "solo", games), ("easy", "party", games // 2), ("hard", "solo", games // 2), ("hard", "party", games))}
    for (mode, who), row in modes.items():
        lines.append(f"| {'쉬움' if mode == 'easy' else '어려움'}, {words[who]} | {row[0] * 100:.0f}% | {row[1]:.2f} (버티는 양 {budget(design, mode):.2f}) |")
    lines += [f"| {words[k]} | {w * 100:.0f}% | {m:.2f} |" for k, (w, m) in result.items()]
    lines += ["", "단계마다(정답 세트, 여럿)", "| 단계 | 깎이는 라이프 (혼자 / 여럿 / 아무거나) | 싸움 시간 | 자리마다 잡는 몫 | 한 세트만 쓰면 |", "|---|---|---|---|---|"]
    mean, share, times = lambda r: sum(r) / len(r), [0] * n, []
    for i in stages:
        runs = answer["party"][i]
        kills = [sum(x.kills[k] for x in runs) for k in range(n)]
        share = [a + b for a, b in zip(share, kills)]
        times.append(mean([x.seconds for x in runs + answer["solo"][i]]))
        lines.append(f"| {i + 1} | {mean(loss['solo'][i]):.2f} / {mean(loss['party'][i]):.2f} / {mean(loss['random'][i]):.2f} | {times[-1]:.0f}초 | "
                     + " ".join(f"{x * 100 // max(1, sum(kills))}%" for x in kills) + " | " + ", ".join(alone[i]) + " |")
    r = design.rules
    minutes = [(r["lobby"] * share_ + sum(times) + (len(design.stages) - 1) * (r["rest"] + r["prep"] * share_) + r["prep_first"] * share_) / 60 for share_ in (.4, 1)]
    lines += ["", f"한 판 {minutes[0]:.0f}~{minutes[1]:.0f}분(준비를 빨리 끝낼 때와 시간을 다 쓸 때). 자리 전체 몫 " + " ".join(f"{x * 100 // max(1, sum(share))}%" for x in share)]
    table = "\n".join(lines)

    worst = lambda who: "가장 많이 깎이는 단계는 " + ", ".join(f"{i + 1}단계({mean(loss[who][i]):.2f})" for i in sorted(stages, key=lambda i: -mean(loss[who][i]))[:3])
    for who, name in (("solo", "혼자"), ("party", f"{n}명이")):
        win, total = result[who]
        if win < L["good_win"] or total > L["good_loss"][1]:
            faults.add("너무 어려움", "stages", f"{name} 정답 세트를 써도 이길 확률이 {win * 100:.0f}%, 라이프가 {total:.2f} 깎입니다. {worst(who)}. "
                       "그 단계의 waves 수를 줄이거나, balance.py --find 로 answer 를 다시 찾거나, 그 세트의 유닛 수를 늘리세요. 고르게 어려우면 units.core.hp 를 올리세요")
        elif total < L["good_loss"][0]:
            faults.add("너무 쉬움", "stages", f"{name} 정답 세트를 쓰면 라이프가 {total:.2f} 밖에 안 깎입니다({L['good_loss'][0]} 넘게). 뒤 단계의 waves 를 늘리거나 units.core.hp 를 낮추세요")
        if modes["easy", who][0] < result[who][0] - .1:
            faults.add("난이도 순서", "places.walls, rules.normal_life", f"{name} 할 때 쉬움({modes['easy', who][0] * 100:.0f}%)이 보통({result[who][0] * 100:.0f}%)보다 어렵습니다. easy 바리케이드를 자리에서 쏠 수 있는 곳(자리 바로 앞)으로 옮기거나 rules.normal_life 를 낮추고 units.core.hp 를 그만큼 올리세요")
        if modes["hard", who][0] > result[who][0] + .1:
            faults.add("난이도 순서", "rules.hard_life", f"{name} 할 때 어려움({modes['hard', who][0] * 100:.0f}%)이 보통({result[who][0] * 100:.0f}%)보다 쉽습니다. rules.hard_life 를 낮추세요")
    if modes["hard", "party"][0] < L["party_hard_win"]:
        faults.add("난이도 순서", "rules.hard_life", f"어려움은 {n}명이 정답을 써도 이길 확률이 {modes['hard', 'party'][0] * 100:.0f}%입니다. rules.hard_life 를 올리세요")
    if result["random"][0] > L["random_win"]:
        faults.add("너무 쉬움", "stages", f"아무거나 골라도 이길 확률이 {result['random'][0] * 100:.0f}%입니다({L['random_win'] * 100:.0f}% 밑으로). 적을 늘리거나, 단계마다 통하는 세트가 갈리게 적의 종류를 바꾸세요")
    for key, (win, _m) in result.items():
        if ":" in key and win > L["single_win"]:
            h, sid = key.split(":", 1)
            faults.add("한 세트로 됨", f"sets.{sid}", f"{h}번 방에서 이 세트만 골라도 이길 확률이 {win * 100:.0f}%입니다({L['single_win'] * 100:.0f}% 밑으로). 유닛 수를 줄이거나, 이 세트가 약한 적(탱크에는 울트라, 근접에는 총 쏘는 적)을 그 방의 단계에 넣으세요")
    if stale:
        old, new = sum(mean(s) for s in stale), sum(mean(loss["party"][i]) for i in stages if any(j != i and design.stages[j]["hall"] == design.stages[i]["hall"] and sorted(design.stages[j]["answer"]) != sorted(design.stages[i]["answer"]) for j in stages))
        if old < max(.1, new) * L["stale_gain"]:
            faults.add("한 세트로 됨", "stages.*.answer", f"다른 단계의 정답을 그대로 써도 비슷하게 막습니다(깎이는 라이프 {old:.2f}, 제 정답 {new:.2f}). 단계마다 적의 종류를 더 다르게 하세요")
    else:
        faults.add("한 세트로 됨", "stages.*.answer", "모든 단계의 정답이 같습니다. 적을 보고 고를 까닭이 없습니다")
    for k in range(n):
        if share[k] < sum(share) * L["seat_share"]:
            faults.add("노는 자리", f"places.seats.{k + 1}", f"이 자리가 잡는 적이 {share[k] * 100 / max(1, sum(share)):.0f}%뿐입니다({L['seat_share'] * 100:.0f}% 넘게). 묶음 간격(gap)을 줄이거나 한 묶음을 키우면 뒤 자리까지 적이 옵니다. 자리를 줄여도 됩니다")
    lo, hi = L["fight_seconds"]
    for i, t in enumerate(times, 1):
        if not lo <= t <= hi:
            faults.add("시간", f"stages.{i}", f"싸움이 {t:.0f}초입니다({lo}~{hi}초). " + ("waves 의 묶음 수를 늘리세요" if t < lo else "waves 의 묶음 수나 gap 을 줄이세요"))
    if max(times) > min(times) * L["stage_ratio"]:
        faults.add("시간", "stages", f"가장 긴 단계({times.index(max(times)) + 1}단계 {max(times):.0f}초)가 가장 짧은 단계({times.index(min(times)) + 1}단계 {min(times):.0f}초)의 {max(times) / min(times):.1f}배입니다. {L['stage_ratio']}배 밑으로 맞추세요")
    if minutes[1] < L["game_minutes"][0] or minutes[0] > L["game_minutes"][1]:
        faults.add("시간", "stages", f"한 판이 {minutes[0]:.0f}~{minutes[1]:.0f}분입니다. {L['game_minutes'][0]}~{L['game_minutes'][1]}분에 들어오게 단계 수나 준비 시간을 고치세요")
    if design.build:
        table += "\n\n" + building(f, faults, halls, games)
    if faults:
        faults.table = table
        print(table, file=sys.stderr)
    return {"table": table, "result": result}


def building(f, faults, halls, games):
    """선택 항목 build: 안 지어도 깨지나, 지으면 나아지나, 어디에 짓느냐로 달라지나."""
    d, L, places = f.d, P.LIMITS, {"front": "길 앞쪽", "middle": "자리 가운데", "back": "길 뒤쪽", "any": "아무 데나", None: "안 지음"}
    lines = [f"일꾼이 든 세트만 골랐을 때({d.build.o['work']['name']} {d.build.limit}채씩, 깎이는 라이프)", "| 단계 | 세트 | " + " | ".join(places.values()) + " |", "|---|---|" + "---|" * len(places)]
    for sid in d.build.sets:
        gain = []
        for i, hall in enumerate(halls):
            if sid in hall:
                row = {w: sum(one(f, i, [sid] * d.n, SKILL["party"], s, where=w).loss for s in (1, 2, 3)) / 3 for w in places}
                gain.append(row[None] - min(row.values()))
                lines.append(f"| {i + 1} | {sid} | " + " | ".join(f"{v:.2f}" for v in row.values()) + " |")
        if max(gain, default=0) < L["build_gain"]:
            faults.add("선택 항목", f"options.build.sets.{sid}", f"건물을 지으나 안 지으나 비슷하게 막습니다(가장 나아진 단계가 라이프 {max(gain, default=0):.2f}, {L['build_gain']} 넘게). work.hp 나 limit 를 올리거나 이 세트의 유닛을 줄이세요")
    for who, name in (("solo", "혼자"), ("party", f"{d.n}명이")):
        win, loss = game([[one(f, i, st["answer"], SKILL[who], s, where=None).loss for s in range(1, games // 2 + 1)] for i, st in enumerate(d.stages)])
        lines.append(f"{'' if who == 'party' else chr(10)}{name} 정답 세트를 쓰고 아무것도 안 지으면 이길 확률 {win * 100:.0f}%, 깎이는 라이프 {loss:.2f}.")
        if win < L["good_win"]:
            faults.add("선택 항목", "options.build", f"{name} 정답 세트를 써도 건물을 안 지으면 이길 확률이 {win * 100:.0f}%입니다({L['good_win'] * 100:.0f}% 넘게). 건물 없이도 깰 수 있게 일꾼이 든 세트의 유닛을 늘리거나 answer 를 바꾸세요")
    return "\n".join(lines)


def find(field, i, games=8, skill=SKILL["solo"]):
    """i 단계를 막는 세트 조합을 모두 견준다."""
    d = field.d
    sets = [s for s in d.halls[d.stages[i]["hall"] - 1]["sets"] if "random" not in d.sets[s]]
    # 두 번씩 모두 돌려 보고, 덜 깎인 열넷과 한 세트짜리만 여러 번 돌린다
    runs = lambda picks, seeds: [one(field, i, picks, skill, s).loss for s in seeds]
    first = sorted((sum(runs(picks, (1, 2))), picks) for picks in itertools.combinations_with_replacement(sets, d.n))
    rows = [((loss + sum(runs(picks, range(3, games + 1)))) / games if n < 14 or len(set(picks)) == 1 else loss / 2, picks) for n, (loss, picks) in enumerate(first)]
    return sorted(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("design")
    p.add_argument("--add", action="append", default=[], metavar="조각", help="설계에 얹을 조각. 선택 항목을 켜고 잴 때 쓴다")
    p.add_argument("--find", type=int, action="append", default=[], metavar="단계")
    p.add_argument("--all", action="store_true", help="--find 에서 모든 조합을 보여 준다")
    p.add_argument("--modes", action="store_true")
    p.add_argument("--games", type=int, default=12, help="단계마다 몇 판씩 재나")
    a = p.parse_args()
    import recipe                                                # recipe 가 scmap 을 찾아 놓으므로 먼저
    import ground
    design, faults = P.Design(a.design, recipe.unit_table(), None, a.add), P.Faults()
    with tempfile.TemporaryDirectory() as tmp:
        cli, trims = ground.build(design, os.path.join(tmp, "t.scx"), recipe.install())
        grid = ground.check(cli, design, trims, faults)
    faults.rows += design.faults.rows
    if faults:
        print("먼저 고칠 것(모의는 그대로 돌립니다)\n" + faults.text(), file=sys.stderr)
    field = Field(design, grid)
    for i in a.find:
        rows = find(field, i - 1)
        print(f"{i}단계: {P.plain(design.foe_text(design.stages[i - 1]))}")
        for loss, picks in rows if a.all else rows[:6] + rows[-2:]:
            print(f"  {loss:.2f}  {json_list(picks)}")
        sets = sorted({s for _l, p in rows for s in p})
        print("  한 세트만: " + ", ".join(f"{s} {next(l for l, p in rows if set(p) == {s}):.2f}" for s in sets))
    if a.modes:
        for mode in ("easy", "normal", "hard"):
            for who in ("solo", "party"):
                life = budget(design, mode)
                win, loss = game(answers(field, who, mode, a.games), life)
                print(f"{mode:7} {who:6} 이길 확률 {win * 100:.0f}%  깎이는 라이프 {loss:.2f} (버티는 양 {life:.2f})")
    if not a.find and not a.modes:
        bad = P.Faults()
        report = judge(design, grid, bad, a.games)
        if not bad:
            print(report["table"])
        print(bad.text() or "난이도 검사를 모두 통과했습니다.")


def json_list(picks):
    return "[" + ", ".join(f'"{p}"' for p in picks) + "]"


if __name__ == "__main__":
    try:
        main()
    except P.RecipeError as e:
        sys.exit(f"오류: {e}")
