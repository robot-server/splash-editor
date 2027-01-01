"""싸움 모의와 난이도 검사.

    python3 balance.py 설계.json                     recipe.py 와 같은 난이도 표
    python3 balance.py 설계.json --find 3 [--all]     3단계를 잘 막는 세트 조합을 찾는다(정답을 정할 때)
    python3 balance.py 설계.json --modes              난이도마다 이길 확률만 본다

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
LURKER, TEMPLAR, MEDIC = 103, (67, 79, 87), 34
SUICIDE = (50, 47)                                               # 때리면서 죽는 유닛
STIM = (0, 20, 32, 10)                                           # 스팀팩을 쓰는 유닛
INSIDE = 64                                                      # 벙커 안에서 늘어나는 사거리(픽셀). 벙커 가운데에서 잰다
SKILL = {"party": .8, "careless": .25}                           # 부대를 다루는 솜씨
AROUND = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
GIVE_UP = 600                                                    # 다 내보낸 뒤 이만큼(초) 지나면 모의를 그친다. rules.give_up 이 있으면 그것
CAP = 1.5                                                        # 라이프를 이만큼 잃으면 더 보지 않는다


class Unit:
    __slots__ = ("key", "id", "x", "y", "s", "hp", "top", "sh", "armor", "size", "speed", "go", "reach", "low", "cool", "dmg", "kind", "hits",
                 "splash", "ready", "target", "energy", "organic", "seat", "beat", "home", "idle", "hidden", "still", "gun", "inside", "cells", "crew", "air", "up", "lane", "leg")


class Field:
    """지형을 모의에 쓸 칸으로 바꿔 둔 것. 설계마다 한 번 만든다."""

    def __init__(self, design, grid):
        self.d, self.w, self.h = design, design.w * 2, design.h * 2
        w, h = self.w, self.h
        self.walk = [all(grid[y * 2 + b][x * 2 + a] for a in (0, 1) for b in (0, 1)) and 0 < x < w - 2 and 0 < y < h - 2 for y in range(h) for x in range(w)]
        size = design.stats[str(design.units["core"]["id"])]
        cw, ch = size["place_w"] * 2, size["place_h"] * 2
        self.cores, self.core_r = [], min(cw, ch) / 2                 # 지킬 곳마다 (건물 칸, 가운데)
        for x, y in design.cores:
            cx, cy = int(x * 2 - cw / 2), int(y * 2 - ch / 2)
            self.cores.append(([(a, b) for a in range(cx, cx + cw) for b in range(cy, cy + ch)], (cx + cw / 2, cy + ch / 2)))
        self.goals = {j: design.goals(j) for j in range(1, len(design.lanes) + 1)}
        self.near_via = design.place["width"] + 2
        # 갈 곳마다의 거리. 두 칸짜리 유닛은 좁은 틈에 끼므로 따로 잰다
        self.far, self.detours = self.fields(()), {}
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
        self.gates = {}
        for j, row in enumerate(design.lanes, 1):
            g, far = row["gate"], self.far[self.goals[j][0][0]][1]
            self.gates[j] = [(x, y) for x in range(int(g[0] * 2), int(g[2] * 2)) for y in range(int(g[1] * 2), int(g[3] * 2)) if self.walk[y * w + x] and far[y * w + x] < 1e9]
        self.kinds = {k: self.spec(k, u["id"]) for k, u in design.units.items() if k != "picker"}
        for k, u in design.units.items():
            if u["id"] in P.SIEGE:
                self.kinds[k + "+"] = {**self.spec(k, P.SIEGE[u["id"]]), "dmg": u.get("siege", round(u["hit"] * 7 / 3)), "low": 64, "speed": 0}

    def around(self, cells):
        """건물이 선 칸을 돌아서 라이프까지 가는 거리."""
        if cells not in self.detours:
            self.detours[cells] = self.fields(cells)
        return self.detours[cells]

    def fields(self, shut):
        out = {}
        for name, at in {name: at for goals in self.goals.values() for name, at in goals}.items():
            start = self.cores[int(name[4:]) - 1][0] if name.startswith("core") else [(int(at[0] * 2), int(at[1] * 2))]
            out[name] = [None, self.distance(1, start, shut), self.distance(2, start, shut)]
        return out

    def distance(self, size, start, shut=()):
        w, h, walk = self.w, self.h, self.walk
        if shut:
            walk = walk[:]
            for x, y in shut:
                walk[y * w + x] = False
        fits = walk if size == 1 else [walk[i] and i + w + 1 < w * h and walk[i + 1] and walk[i + w] and walk[i + w + 1] for i in range(w * h)]
        far, todo = [1e9] * (w * h), []
        for x, y in start:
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
        s, b, dark = d.stats[str(unit)], d.body(unit), d.roles.dark(unit)
        return dict(key=key, id=unit, hp=u["hp"], sh=u.get("shields", 0), armor=u["armor"], size=s["size"] or 3, organic=s["organic"],
                    speed=d.row(u["id"]).get("speed") or (s["speed"] / 256 if str(unit) in P.CATALOG["units"] else d.roles.pace(unit)), reach=b["ground_range"], cool=b["ground_cooldown"] or 30, dmg=u.get("hit", 0),
                    kind=b["ground_dmg_type"], hits=max(1, b["ground_hits"] * b["ground_dmg_factor"]), gun=b["ground_weapon"] != P.NONE and not dark,
                    splash=(b["splash_inner"], b["splash_medium"], b["splash_outer"]), low=0, s=2 if u["id"] in WIDE or str(unit) not in P.CATALOG["units"] and not s["flags"] & 1 and not s["flyer"] and sum(s["body"][::2]) > 28 else 1, air=bool(s["flyer"]),
                    up=(b["air_range"], u.get("hit_air", u.get("hit", 0)), b["air_dmg_type"], max(1, b["air_hits"] * b["air_dmg_factor"])) if b["air_weapon"] != P.NONE and not dark else None)


class Fight:
    """한 단계. picks 는 자리 1부터 차례로 놓이는 (세트, 그 세트를 고른 사람, 더 받은 유닛). 빈 자리는 None. mode 는 난이도 번호."""

    def __init__(self, field, stage, picks, skill, seed, mode=None, where=None, heads=None):
        d = field.d
        rule = d.modes[(mode or d.usual) - 1]
        self.f, self.rng, self.skill, self.far = field, random.Random(seed), skill, field.far
        self.w, self.occ = field.w, [None if ok else 1 for ok in field.walk]
        self.foes, self.ours, self.mines, self.time, self.hurt_core = [], [], [], 0, [0.0] * (1 if d.leaks else len(d.cores))
        usual = d.modes[d.usual - 1]["life"] / 100
        self.kills, self.life = [0] * len(picks), (d.leaks or d.units["core"]["hp"]) * usual
        self.cores = []
        for cells, at in field.cores:
            for x, y in cells:
                self.occ[y * self.w + x] = 1
            self.cores.append(self.make("core", 0, 0))
            self.cores[-1].x, self.cores[-1].y = at
        for n, wall in enumerate(d.place["walls"], 1):
            if n in rule["walls"]:
                for x, y in wall["at"]:
                    u = self.make("wall", int(x * 2), int(y * 2))
                    u.s, u.seat = 2, None
                    if self.free(u, u.x, u.y):
                        self.put(u)
                        self.ours.append(u)
        if where:
            self.construct(picks, where)
        for k, row in enumerate(picks):
            if row:
                self.troop(k, {key: n for part in (d.group(row[0]), row[2]) for key, n in part.items()} if not set(d.group(row[0])) & set(row[2]) else
                           {key: d.group(row[0]).get(key, 0) + row[2].get(key, 0) for key in {**d.group(row[0]), **row[2]}})
        self.waves, self.hold = d.beats(stage, rule.get("more", 1) * d.portion(heads or d.people)), stage.get("hold", 0) * P.FRAMES
        self.gap, self.next = stage["gap"] * P.FRAMES, 0

    def make(self, key, x, y):
        s, u = self.f.kinds[key], Unit()
        for name in ("key", "id", "hp", "sh", "armor", "size", "speed", "reach", "low", "cool", "dmg", "kind", "hits", "splash", "organic", "s", "gun", "air", "up"):
            setattr(u, name, s[name])
        u.x, u.y, u.top, u.go, u.ready, u.target, u.energy = x, y, s["hp"], 0, self.rng.randrange(12), None, 0
        u.seat, u.beat, u.home, u.idle, u.hidden, u.still = None, self.rng.randrange(6), (x, y), 0, False, False
        u.inside = u.cells = u.crew = None
        u.lane, u.leg = 1, 0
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
        if u.inside or u.air:
            return
        i = u.y * self.w + u.x
        for j in (i,) if u.s == 1 else (i, i + 1, i + self.w, i + self.w + 1):
            if self.occ[j] is u:
                self.occ[j] = None

    def construct(self, picks, where):
        """일꾼이 있는 자리에 건물을 놓는다. 한 사람이 짓는 수는 정해져 있어, 혼자면 여러 자리를 맡아도 그만큼만 짓는다."""
        d, job = self.f.d, self.f.d.build
        seats, jobs = [k for k, row in enumerate(picks) if row and "worker" in d.group(row[0])], []
        for who in sorted({picks[k][1] for k in seats}):              # 한도는 사람마다다
            mine = [k for k in seats if picks[k][1] == who]
            jobs += [mine[i % len(mine)] for i in range(job.limit)]
        taken = []
        for k in seats:
            (fx, fy), (dx, dy) = d.facing(k + 1)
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
        (fx, fy), (dx, dy) = d.facing(k + 1)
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
                want = -front if melee else front * .8 if u.id in P.SIEGE or u.id in (MEDIC, *TEMPLAR) or key == "worker" else 0
                careful = self.rng.random() < self.skill + .15
                want = want if careful else self.rng.uniform(-front, front)
                side = self.rng.uniform(-1, 1) * d.place["width"] * .35
                tx, ty = (fx + dx * want - dy * side) * 2, (fy + dy * want + dx * side) * 2
                best = min((c for c in region if (c[0], c[1]) and self.free(u, *c)), key=lambda c: abs(c[0] - tx) + abs(c[1] - ty), default=None)
                if best is None:
                    continue
                u.x, u.y = u.home = best
                if not u.air:
                    self.put(u)
                u.hidden = bool(d.rules.get("blind")) and bool(d.stats[str(u.id)]["permanent_cloak"])
                if u.id in P.SIEGE and careful:
                    v = self.f.kinds[key + "+"]
                    u.reach, u.low, u.cool, u.dmg, u.splash, u.kind, u.still = v["reach"], v["low"], v["cool"], v["dmg"], v["splash"], v["kind"], True
                    u.ready += round((1 - self.skill) * 100)
                elif u.id == LURKER:
                    u.hidden, u.still = bool(d.rules.get("blind")), True
                    u.ready += round((1 - self.skill) * 100)
                elif u.id in (MEDIC, *TEMPLAR):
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

    def gap_core(self, u, core):
        return max(0, math.hypot(u.x + u.s / 2 - core.x, u.y + u.s / 2 - core.y) - u.s / 2 - self.f.core_r) * 16

    def fly(self, u, tx=None, ty=None):
        """공중 유닛은 벽도 줄도 없이 갈 곳으로 곧장 간다. 적이면 길의 다음 점이 갈 곳이다."""
        gx, gy = self.f.goals[u.lane][u.leg][1] if tx is None else (tx / 2, ty / 2)
        u.go += u.speed * STEP / 16
        while u.go >= 1:
            dx, dy = gx * 2 - u.x, gy * 2 - u.y
            if abs(dx) < 1 and abs(dy) < 1:
                break
            u.x, u.y = u.x + (dx > .5) - (dx < -.5), u.y + (dy > .5) - (dy < -.5)
            u.go -= 1.4 if abs(dx) > .5 and abs(dy) > .5 else 1
        return True

    def walk(self, u, tx=None, ty=None, region=None):
        """목표 쪽(없으면 라이프 쪽)으로 speed 만큼 간다. 막히면 옆으로 비킨다."""
        u.go += u.speed * STEP / 16
        if u.go < 1:
            return False
        far, w, moved, dice, free = self.far[self.f.goals[u.lane][u.leg][0]][u.s], self.w, False, self.rng.random, self.free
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
        if u.id in SUICIDE:
            u.hp = 0
        if u.id == LURKER:                       # 가시가 한 줄로 뻗는다
            dx, dy = v.x - u.x, v.y - u.y
            size = math.hypot(dx, dy) or 1
            dx, dy, far = dx / size, dy / size, u.reach / 16 + 1
            for m in mates:
                a, b = m.x - u.x, m.y - u.y
                if not m.inside and not m.air and 0 <= a * dx + b * dy <= far and abs(a * dy - b * dx) < 1.3:
                    self.hurt(m, u.dmg, u.kind, 1)
            return
        dmg, kind, hits = u.up[1:] if v.air else (u.dmg, u.kind, u.hits)
        self.hurt(v, dmg, kind, hits)
        inner, mid, outer = u.splash
        if outer:
            r = outer / 16 + 1
            for m in mates:
                if m is not v and not m.inside and m.air == v.air and abs(m.x - v.x) < r and abs(m.y - v.y) < r:
                    d = (math.hypot(m.x - v.x, m.y - v.y) - .5) * 16
                    if d < outer:
                        self.hurt(m, dmg * (1 if d < inner else .5 if d < mid else .25), kind, hits)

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
            if n < top and n >= low and v.hp > 0 and (u.up if v.air else u.gun):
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
        for key, size, lane in self.waves[self.next % len(self.waves)]:
            cells = self.f.gates[lane][:]
            self.rng.shuffle(cells)
            u, far = self.make(key, 0, 0), self.far[self.f.goals[lane][0][0]]
            for c in cells:
                if u.air or far[u.s][c[1] * self.w + c[0]] < 1e9 and self.free(u, *c):
                    u.x, u.y, u.lane = *c, lane
                    if not u.air:
                        self.put(u)
                    self.foes.append(u)
                    size -= 1
                    if not size:
                        break
                    u = self.make(key, 0, 0)
        self.next += 1

    def arrive(self, u):
        """지킬 곳에 닿은 적: 건물을 때리거나(True), 지나간 수를 하나 올리고 사라진다."""
        goals = self.f.goals[u.lane]
        if u.leg < len(goals) - 1:
            x, y = goals[u.leg][1]
            if max(abs(u.x - x * 2), abs(u.y - y * 2)) <= self.f.near_via:
                u.leg += 1
            return False
        n = int(goals[-1][0][4:]) - 1
        core = self.cores[n]
        if self.f.d.leaks:
            if max(abs(u.x - core.x), abs(u.y - core.y)) <= 10:
                self.hurt_core[0] += 1
                u.hp, u.idle = 0, -9
            return False
        if self.gap_core(u, core) > u.reach + 10:
            return False
        if not u.gun:                                   # 때리지 못하는 적은 그 앞에 서 있다
            return True
        if self.hurt_core[n] >= self.life and self.f.d.lose == "all":       # 이미 부서진 곳. 그대로 지나간다
            u.hp, u.idle = 0, -9
        elif u.ready <= 0:
            u.ready += u.cool
            self.hurt_core[n] += max(.5, (u.dmg - core.armor) * MULT[u.kind][3]) * u.hits
            if u.id in SUICIDE:
                u.hp, u.idle = 0, -9
        return True

    def lost(self, by=1):
        return (all if self.f.d.lose == "all" else any)(h > self.life * by for h in self.hurt_core)

    def run(self):
        beat, due, last = 0, 0, 0
        while self.time < (self.hold or last + self.f.d.rules.get("give_up", GIVE_UP) * P.FRAMES):
            if (self.hold or self.next < len(self.waves)) and self.time >= due:
                self.spawn()
                due += self.gap
                last = self.time
            armed = self.by_seat([u for u in self.ours if (u.gun or u.up) and not u.hidden or u.id == MEDIC or u.crew and any(v.hp > 0 for v in u.crew)])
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
                if self.arrive(f) or f.hp <= 0:
                    continue
                if f.air:
                    self.fly(f)
                    continue
                f.idle = 0 if (self.walk(f, v.x, v.y) if v and f.idle < 4 else self.walk(f)) else f.idle + 1
            for u in self.ours:
                if not u.gun and not u.up and u.id not in (MEDIC, *TEMPLAR):
                    continue
                u.ready = max(u.ready - STEP, -STEP)
                if u.id == MEDIC:
                    self.heal(u)
                    continue
                if u.id in TEMPLAR:
                    self.storm(u)
                    continue
                if u.target is None or u.target.hp <= 0 or beat % 6 == u.beat:
                    u.target = self.near(u, self.foes, u.reach if u.still else max(u.reach + 40, 120 + 200 * self.skill), u.low)
                v = u.target
                if v and self.gap_to(u, v) <= (u.up[0] + (INSIDE if u.inside else 0) if v.air else u.reach) + 10:
                    if u.ready <= 0:
                        self.strike(u, v, self.foes)
                        self.count(u)
                elif u.air:
                    if v and (v.x, v.y) in self.f.region[u.seat]:
                        self.fly(u, v.x, v.y)
                elif not u.still and u.speed:
                    if v:
                        self.walk(u, v.x, v.y, self.f.region[u.seat])
                    elif abs(u.x - u.home[0]) + abs(u.y - u.home[1]) > 3:
                        self.walk(u, *u.home, self.f.region[u.seat])
            for m in self.mines[:]:
                if any(not f.air and abs(f.x - m[0]) < 3 and abs(f.y - m[1]) < 3 for f in self.foes):
                    self.mines.remove(m)
                    for f in self.foes:
                        d = math.hypot(f.x - m[0], f.y - m[1]) * 16
                        if d < 100 and not f.air:
                            self.hurt(f, 125 * (1 if d < 50 else .5 if d < 75 else .25), 1, 1)
                            self.kills[m[2]] += f.hp <= 0
            for n, core in enumerate(self.cores if not self.f.d.leaks else ()):
                if core.gun and self.hurt_core[n] < self.life:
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
            if not self.foes and not self.hold and self.next >= len(self.waves) or self.lost(CAP):
                break
        self.each = tuple(min(CAP, h / self.life) for h in self.hurt_core)
        self.loss = sum(self.each) / len(self.each) if self.f.d.lose == "all" else max(self.each)      # 표에 적는 값. 이기고 지는 것은 each 로 본다
        self.seconds = self.time / P.FRAMES
        return self

    def count(self, u):
        if u.seat is None:                              # 쏘는 바리케이드가 잡은 것은 어느 자리의 몫도 아니다
            return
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

def one(field, i, picks, skill, seed, mode=None, where="front"):
    """i 단계를 이 세트들로 한 번. 어느 자리에 설지, 어느 자리가 빌지는 씨앗이 뽑는다. mode 는 난이도 번호(없으면 usual).
    where 는 일꾼이 건물을 어디에 짓는지다(front, middle, back, any, 안 지으면 None). 선택 항목 build 를 켰을 때만 쓰인다."""
    d, rng = field.d, random.Random(seed * 1000 + i)
    spare = d.shop.spare(i) if d.shop else {}

    def drawn(s):
        s = d.outcomes(s)[rng.randrange(len(d.outcomes(s)))]
        return rng.choice([x for x in d.halls[int(s[1:]) - 1]["sets"] if "random" not in d.sets[x]]) if s.startswith(P.ROOMS) else s
    rows = [(drawn(s), n // d.picks, spare if n % d.picks == d.picks - 1 else {}) for n, s in enumerate(picks)]
    heads = -(-len(picks) // d.picks)                        # 고른 부대의 수로 몇 명이 왔는지 안다. 적의 수가 그것에 따른다
    rows += [None] * (d.n - len(rows))
    rng.shuffle(rows)
    return Fight(field, d.stages[i], rows, skill, seed * 77 + i, mode, where if d.build else None, heads).run()


def game(runs, lose="any", life=1.0, tries=4000):
    """단계마다 잰 피해에서 하나씩 뽑아 한 판을 이길 확률과 평균 피해. 피해는 지킬 곳마다 따로 쌓인다."""
    rng, wins = random.Random(5), 0
    for _ in range(tries):
        total = [sum(x) for x in zip(*(rng.choice(r).each for r in runs))]
        wins += not (all if lose == "all" else any)(x >= life for x in total)
    return wins / tries, sum(sum(x.loss for x in r) / len(r) for r in runs)


def budget(design, mode):
    """이 난이도의 버티는 양. usual 이 1.00 이다."""
    return design.modes[mode - 1]["life"] / design.modes[design.usual - 1]["life"]


def best(field, i, heads):
    """i 단계를 heads 명이 막을 때 고를 세트. answer 를 적은 인원이면 그것이고, 다르면 answer 를 늘이거나 줄인 것과 한 세트만 쓰는 것 가운데 덜 깎이는 것."""
    d, size = field.d, heads * field.d.picks
    st, tries = d.stages[i], []
    if heads == d.party:
        return st["answer"]
    for first in range(len(st["answer"]) if heads == 1 else 1):
        turn = st["answer"][first:] + st["answer"][:first]
        tries.append(tuple((turn * size)[:size]))
    for sid in d.halls[st["hall"] - 1]["sets"] if heads == 1 else dict.fromkeys(st["answer"]):
        if "random" not in d.sets[sid]:
            tries.append((sid,) * size)
    tries = list(dict.fromkeys(tries))
    return list(min(tries, key=lambda picks: sum(one(field, i, picks, SKILL["party"], s).loss for s in range(1, 7 if heads == 1 else 3)))) if len(tries) > 1 else list(tries[0])


def answers(field, mode, games, picks=None):
    """단계마다 games 판씩. picks 는 단계마다 고를 세트이고 빼면 정답이다."""
    return [[one(field, i, (picks or [st["answer"] for st in field.d.stages])[i], SKILL["party"], s, mode) for s in range(1, games + 1)] for i in range(len(field.d.stages))]


def heads(design):
    """난이도를 재는 인원: 혼자, 절반(answer 를 적은 인원), 가득. 인원 보정을 끈 맵은 answer 를 적은 인원만 잰다."""
    return list(dict.fromkeys([1, design.party, design.people])) if design.crowd else [design.party]


def crowds(field, games=10, modes=None):
    """{(난이도, 사람 수): 단계마다 잰 것}."""
    d = field.d
    picks = {c: [best(field, i, c) for i in range(len(d.stages))] for c in heads(d)}
    return {(m, c): answers(field, m, games if m == d.usual or c == 1 else max(4, games // 2), picks[c]) for m in modes or range(1, len(d.modes) + 1) for c in picks}


def judge(design, grid, faults, games=10):
    """난이도 검사. 설계가 고른 난이도(target)에 맞는지, 세트를 고를 까닭이 있는지만 거절한다. 나머지는 알린다."""
    f, L, d, usual = Field(design, grid), P.LIMITS, design, design.usual
    stages, mean = range(len(d.stages)), lambda r: sum(r) / len(r)
    halls = [d.halls[st["hall"] - 1]["sets"] for st in d.stages]
    runs_ = crowds(f, games)
    party = {m: runs_[m, d.party] for m in range(1, len(d.modes) + 1)}
    every = {key: game(rows, d.lose, budget(d, key[0])) for key, rows in runs_.items()}
    result = {m: every[m, d.party] for m in party}
    thing, who = "지나가도 되는 수" if d.leaks else "라이프", heads(d)
    lines = [f"통하는 세트를 골랐을 때 이길 확률(괄호는 깎이는 양. 버티는 양보다 많이 깎이면 진다. {thing} 기준)", "| 난이도 | " + " | ".join(f"{c}명" for c in who) + " | 맞아야 하는 폭 | 버티는 양 |", "|---|" + "---|" * (len(who) + 2)]
    for m, mode in enumerate(d.modes, 1):
        lo, hi = P.TARGETS[mode["target"]]
        lines.append(f"| {mode['name']} ({P.LEVELS[mode['target']]}) | " + " | ".join(f"{every[m, c][0] * 100:.0f}% ({every[m, c][1]:.2f})" for c in who) + f" | {lo * 100:.0f}~{hi * 100:.0f}% | {budget(d, m):.2f} |")
        for c in who:
            win, rows = every[m, c][0], runs_[m, c]
            least = max(.03, lo - L["solo_harder"]) if c == 1 else lo                 # 혼자는 조금 더 어려워도 된다
            worst = "가장 많이 깎이는 단계는 " + ", ".join(f"{i + 1}단계({mean([x.loss for x in rows[i]]):.2f})" for i in sorted(stages, key=lambda i: -mean([x.loss for x in rows[i]]))[:3])
            turn = "" if c == d.party else f" {c}명일 때만 그러면 rules.crowd 의 값을 고치세요."
            if win < least:
                faults.add("난이도", f"rules.modes.{m}", f"{P.LEVELS[mode['target']]} 으로 골랐는데 {c}명이 통하는 세트를 써도 이길 확률이 {win * 100:.0f}%입니다. {worst}. waves 를 줄이거나, balance.py --find 로 answer 를 다시 찾거나, "
                           f"life 를 올리거나 more 를 낮추세요.{turn} 이대로가 좋으면 target 을 더 어렵게 적으세요.", "difficulty" if win >= .03 else None)
            elif win > hi:
                faults.add("난이도", f"rules.modes.{m}", f"{P.LEVELS[mode['target']]} 으로 골랐는데 {c}명이 이길 확률이 {win * 100:.0f}%입니다. life 를 낮추거나 more 를 올리거나 waves 를 늘리세요.{turn} 이대로가 좋으면 target 을 더 쉽게 적으세요.", "difficulty")
        if len(who) > 1 and every[m, 1][0] > every[m, d.people][0] + L["solo_easier"]:
            faults.add("난이도", "rules.crowd", f"{mode['name']}: 혼자({every[m, 1][0] * 100:.0f}%)가 {d.people}명({every[m, d.people][0] * 100:.0f}%)보다 쉽습니다. crowd 의 첫 값을 올리거나 뒤의 값을 벌리세요", "difficulty")
    rnd = [[one(f, i, [random.Random(s * 31 + i + n).choice(halls[i]) for n in range(d.full)], SKILL["careless"], s) for s in (1, 2, 3, 4)] for i in stages]
    win, loss = game(rnd, d.lose)
    lines += ["", f"아무거나 고르면 이길 확률 {win * 100:.0f}%, 깎이는 양 {loss:.2f}."]
    if win > L["random_win"] and d.modes[usual - 1]["target"] != "easy":
        faults.add("고를 까닭", "stages", f"아무거나 골라도 이길 확률이 {win * 100:.0f}%입니다({L['random_win'] * 100:.0f}% 밑으로). 단계마다 통하는 세트가 갈리게 적의 종류를 바꾸거나 적을 늘리세요.", "choice")
    # 방마다 한 세트만 되풀이. 다른 방에서는 정답을 쓴 것으로 친다
    alone = [[] for _ in stages]
    for h, hall in enumerate(d.halls, 1):
        for sid in [s for s in hall["sets"] if "random" not in d.sets[s]]:
            rows = [[one(f, i, [sid] * d.full, SKILL["party"], s) for s in (1, 2, 3)] if d.stages[i]["hall"] == h else party[usual][i] for i in stages]
            for i in stages:
                if d.stages[i]["hall"] == h:
                    alone[i].append(f"{sid} {mean([x.loss for x in rows[i]]):.2f}")
            win, loss = game(rows, d.lose)
            lines.append(f"{h}번 방에서 늘 {P.plain(d.set_text(sid))}: 이길 확률 {win * 100:.0f}%, 깎이는 양 {loss:.2f}.")
            if win > L["single_win"] and sum(st["hall"] == h for st in d.stages) > 1:
                faults.add("고를 까닭", f"sets.{sid}", f"{h}번 방에서 이 세트만 골라도 이길 확률이 {win * 100:.0f}%입니다({L['single_win'] * 100:.0f}% 밑으로). 유닛 수를 줄이거나, 이 세트가 약한 적을 그 방의 단계에 넣으세요.", "choice")
    # 한 단계의 정답을 그 방의 다른 단계에 그대로 쓰면
    pairs = [(i, j) for i in stages for j in [j for j in stages if d.stages[j]["hall"] == d.stages[i]["hall"] and sorted(d.stages[j]["answer"]) != sorted(d.stages[i]["answer"])][:3]]
    if pairs:
        old, new = mean([one(f, i, d.stages[j]["answer"], SKILL["party"], 1).loss for i, j in pairs]), mean([mean([x.loss for x in party[usual][i]]) for i, _j in pairs])
        if old < max(.02, new) * L["stale_gain"]:
            faults.tell("stages.*.answer", f"다른 단계의 정답을 그대로 써도 비슷하게 막습니다(깎이는 양 {old:.2f}, 제 정답 {new:.2f}). 적의 종류를 더 다르게 하면 고르는 맛이 납니다")
    elif len(d.stages) > 1:
        faults.tell("stages.*.answer", "같은 방의 정답이 모두 같습니다. 적을 보고 고를 까닭이 적습니다")
    solo = runs_.get((usual, 1)) or answers(f, usual, 2, [st["answer"][:d.picks] for st in d.stages])
    lines += ["", f"단계마다({d.modes[usual - 1]['name']}, 정답 세트)", "| 단계 | 깎이는 양 (설계한 인원 / 아무거나 / 혼자) | 싸움 시간 | 자리마다 잡는 몫 | 한 세트만 쓰면 |", "|---|---|---|---|---|"]
    share, times = [0] * d.n, []
    for i in stages:
        runs = party[usual][i]
        kills = [sum(x.kills[k] for x in runs) for k in range(d.n)]
        share = [a + b for a, b in zip(share, kills)]
        times.append(mean([x.seconds for x in runs]))
        lines.append(f"| {i + 1} | {' / '.join(f'{mean([x.loss for x in row]):.2f}' for row in (runs, rnd[i], solo[i]))} | {times[-1]:.0f}초 | "
                     + " ".join(f"{x * 100 // max(1, sum(kills))}%" for x in kills) + " | " + ", ".join(alone[i]) + " |")
    r = d.rules
    minutes = [(r.get("lobby", 0) * part + sum(times) + (len(d.stages) - 1) * (r["rest"] + r.get("prep", 50) * part) + r.get("prep_first", 75) * part) / 60 for part in (.4, 1)]
    lines += ["", f"한 판 {minutes[0]:.0f}~{minutes[1]:.0f}분(준비를 빨리 끝낼 때와 시간을 다 쓸 때). 자리 전체 몫 " + " ".join(f"{x * 100 // max(1, sum(share))}%" for x in share)]
    for k in range(d.n):
        if share[k] < sum(share) * L["tell_seat_share"]:
            faults.tell(f"places.seats.{k + 1}", f"이 자리가 잡는 적이 {share[k] * 100 / max(1, sum(share)):.0f}%뿐입니다. 묶음 간격(gap)을 줄이거나 한 묶음을 키우면 뒤 자리까지 적이 옵니다")
    lo, hi = L["tell_fight_seconds"]
    for i, t in enumerate(times, 1):
        if not lo <= t <= hi:
            faults.tell(f"stages.{i}", f"싸움이 {t:.0f}초입니다. 너무 {'짧은' if t < lo else '긴'}지 보세요")
    if minutes[1] < L["tell_game_minutes"][0] or minutes[0] > L["tell_game_minutes"][1]:
        faults.tell("stages", f"한 판이 {minutes[0]:.0f}~{minutes[1]:.0f}분입니다. 바란 길이인지 보세요")
    table = "\n".join(lines)
    if d.shop:
        table += "\n\n상점은 받은 돈으로 가장 싼 부대를 그때그때 산다고 치고 셈했다. 다시 뽑기와 회복은 셈하지 않았다."
    if d.build:
        table += "\n\n" + building(f, faults, halls)
    if faults:
        faults.table = table
        print(table, file=sys.stderr)
    return {"table": table, "result": result, "minutes": minutes}


def building(f, faults, halls):
    """선택 항목 build: 지으면 나아지나, 어디에 짓느냐로 달라지나."""
    d, L, places = f.d, P.LIMITS, {"front": "길 앞쪽", "middle": "자리 가운데", "back": "길 뒤쪽", "any": "아무 데나", None: "안 지음"}
    lines = [f"일꾼이 든 세트만 골랐을 때({d.build.o['work']['name']} {d.build.limit}채씩, 깎이는 양)", "| 단계 | 세트 | " + " | ".join(places.values()) + " |", "|---|---|" + "---|" * len(places)]
    for sid in d.build.sets:
        gain = []
        for i, hall in enumerate(halls):
            if sid in hall:
                row = {w: sum(one(f, i, [sid] * d.full, SKILL["party"], s, where=w).loss for s in (1, 2, 3)) / 3 for w in places}
                gain.append(row[None] - min(row.values()))
                lines.append(f"| {i + 1} | {sid} | " + " | ".join(f"{v:.2f}" for v in row.values()) + " |")
        if max(gain, default=0) < L["build_gain"]:
            faults.add("선택 항목", f"options.build.sets.{sid}", f"건물을 지으나 안 지으나 비슷하게 막습니다(가장 나아진 단계가 {max(gain, default=0):.2f}, {L['build_gain']} 넘게). work.hp 나 limit 를 올리거나 이 세트의 유닛을 줄이세요")
    return "\n".join(lines)


def find(field, i, games=8, skill=SKILL["party"]):
    """i 단계를 막는 세트 조합을 견준다."""
    d = field.d
    sets = [s for s in d.halls[d.stages[i]["hall"] - 1]["sets"] if "random" not in d.sets[s]]
    # 두 번씩 모두 돌려 보고, 덜 깎인 열넷과 한 세트짜리만 여러 번 돌린다
    runs = lambda picks, seeds: [one(field, i, picks, skill, s).loss for s in seeds]
    every = list(itertools.combinations_with_replacement(sets, d.full))
    if len(every) > 100:                                  # 다 돌리면 오래 걸린다. 두 종류까지만 섞은 것에서 시작해 하나씩 바꿔 본다
        every = [p for p in every if len(set(p)) <= 2]
    tried = {picks: sum(runs(picks, (1, 2))) for picks in every}
    for _turn in range(2):
        for best in sorted(tried, key=tried.get)[:3]:
            for k, other in itertools.product(range(d.full), sets):
                near = tuple(sorted(best[:k] + (other,) + best[k + 1:], key=sets.index))
                if near not in tried:
                    tried[near] = sum(runs(near, (1, 2)))
    first = sorted((loss, picks) for picks, loss in tried.items())
    rows = [((loss + sum(runs(picks, range(3, games + 1)))) / games if n < 14 or len(set(picks)) == 1 else loss / 2, picks) for n, (loss, picks) in enumerate(first)]
    return sorted(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("design")
    p.add_argument("--add", action="append", default=[], metavar="조각", help="설계에 얹을 조각. 선택 항목을 켜고 잴 때 쓴다")
    p.add_argument("--find", type=int, action="append", default=[], metavar="단계")
    p.add_argument("--all", action="store_true", help="--find 에서 모든 조합을 보여 준다")
    p.add_argument("--modes", action="store_true")
    p.add_argument("--games", type=int, default=10, help="단계마다 몇 판씩 재나")
    a = p.parse_args()
    import recipe                                                # recipe 가 scmap 을 찾아 놓으므로 먼저
    import ground
    design = P.Design(a.design, recipe.unit_table(), None, a.add)
    faults = P.Faults(design.faults.bend)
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
        for (m, c), rows in crowds(field, a.games).items():
            mode, life = design.modes[m - 1], budget(design, m)
            win, loss = game(rows, design.lose, life)
            print(f"{mode['name']} ({P.LEVELS[mode['target']]}) {c}명: 이길 확률 {win * 100:.0f}%  깎이는 양 {loss:.2f} / 버티는 양 {life:.2f}  단계마다 " + " ".join(f"{sum(x.loss for x in r) / len(r):.2f}" for r in rows), flush=True)
    if not a.find and not a.modes:
        bad = P.Faults(design.faults.bend)
        report = judge(design, grid, bad, a.games)
        if not bad:
            print(report["table"])
        print("\n" + bad.told() + "\n" + (bad.text() or "난이도 검사를 모두 통과했습니다."))


def json_list(picks):
    return "[" + ", ".join(f'"{p}"' for p in picks) + "]"


if __name__ == "__main__":
    try:
        main()
    except P.RecipeError as e:
        sys.exit(f"오류: {e}")
