"""맵에 넣는 트리거 글을 그대로 돌리면서 유닛이 실제 지형을 걷고 싸우는 작은 엔진. 게임이 아니라 어림이다.

규칙을 따로 흉내 내지 않으므로 트리거를 잘못 적으면 여기서도 잘못 돈다. 모르는 조건이나 동작을 만나면 멈춘다.
게임이 무시하는 것은 여기서도 무시한다: P9~P12, 아무도 없는 자리, 나갔거나 진 자리의 Set Deaths 와 Create Unit.
반 초(박자 하나)에 트리거를 TICK 바퀴 돌리고 싸움을 한 번 셈한다. 빼놓은 것: 마법, 언덕에서 빗나감, 시야, 유닛 관성.
"""
from __future__ import annotations

import collections
import heapq
import math
import random
import re

from design import BEAT, BY_HAND, FPS, WALKER_FIX, gun, stats

FACTOR = ((0, 0, 0, 0), (0, .5, .75, 1.0), (0, 1.0, .5, .25), (0, 1, 1, 1), (0, 1, 1, 1))      # 독립, 폭발형, 진동형, 일반형, 방어 무시 x 소·중·대형
# 걷는 속도(프레임당 픽셀). 속업이 끝난 값이다. 표에 없으면 4
SPEED = {"Zergling": 8.2, "Hydralisk": 5.5, "Dragoon": 5.0, "Ultralisk": 7.0, "Zealot": 6.0, "Goliath": 4.6, "Vulture": 9.6, "Mutalisk": 6.7, "Scout": 6.7, "Corsair": 6.7, "Wraith": 6.7,
         "Battlecruiser": 2.5, "Carrier": 3.3, "Reaver": 3.0, "High Templar": 3.2, "Dark Templar": 4.9, "Lurker": 5.8, "Archon": 5.0, "Guardian": 2.5, "Devourer": 5.0, "Observer": 5.0,
         "Overlord": 3.3, "Scourge": 6.7, "Valkyrie": 6.6, "Infested Terran": 5.8, "Arbiter": 5.0, "Shuttle": 6.7, "Marine": 4.0, "Firebat": 4.0, "Medic": 4.0, "Tank": 4.0, "Ghost": 4.0}
STOP, MOVE, ATTACK = 0, 1, 2
TICK = 3                           # 박자 하나에 트리거를 도는 횟수. 게임은 여섯 번쯤이다
CELL = 224                         # 가까운 적을 찾을 때 쓰는 칸의 크기 (픽셀)


class Unit:
    __slots__ = ("name x y hp sh maxhp maxsh armor size speed fly own gun flak melee ready building safe goal mode heal detect hidden alive radius value charges target think armed reach").split()


def speed_of(name):
    return next((v for k, v in SPEED.items() if k in name), 4.0)


_BODY = {}


def body_of(name, over=None, hand=False):
    """유닛 한 종류의 능력치. hand 는 사람이 손으로 다루는가(탱크는 시즈, 마법 유닛은 기술을 쓴다).

    gun 과 flak 은 (피해, 몇 번, 간격 초, 사거리, 꼴, 폭발 반지름, 가장 가까운 거리) 나 None 이다."""
    key = name, tuple(sorted((over or {}).items())), hand
    if key in _BODY:
        return _BODY[key]
    s, over, siege = stats()[name], over or {}, hand and name in WALKER_FIX
    arms = []
    for air in (False, True):
        g = gun(name, air, siege)
        if not g:
            arms.append(None)
            continue
        dmg = over.get("damage", g[0]) * (7 / 3 if siege and "damage" in over else 1) * (.65 if siege else 1)      # 시즈를 켜고 끄는 동안 못 쏘는 몫 (어림값)
        reach, cool = max(g[4], 20), g[3] / FPS
        reach += 32 * (name in ("Terran Marine", "Zerg Hydralisk")) + 64 * (name == "Protoss Dragoon") + 96 * (air and name == "Terran Goliath")
        if "Marine" in name:
            cool /= 1.5                                                      # 스팀팩을 쓴다고 친다 (어림값)
        if "Vulture" in name and hand:
            dmg *= 1.2                                                       # 마인과 치고 빠지기 몫 (어림값)
        arms.append((dmg, g[2], cool, reach, g[5], g[7][2] * .6, 64 if siege else 0))
    charges = 1 << 30
    if "Carrier" in name:                                                    # 인터셉터 여덟이 6 씩 친다
        arms = [(6, 8, 1.6, 256, 3, 0, 0)] * 2
    if "Reaver" in name and hand:
        arms = [(100, 1, 2.6, 256, 3, 40, 0), None]
    if "Templar" in name and s["spellcaster"] and hand:                      # 폭풍 세 번
        arms, charges = [(90, 1, 3.0, 280, 4, 44, 0)] * 2, 3
    if name == "Zerg Lurker" and hand and arms[0]:
        arms[0] = arms[0][:5] + (40, 0)
    if not hand and name in BY_HAND:
        arms = [None, None]
    if name in ("Infested Terran", "Zerg Scourge"):
        charges = 1
    building = bool(s["flags"] & 1)
    _BODY[key] = dict(maxhp=over.get("hp", s["hp"]), maxsh=over.get("shields", s["shields"]), armor=over.get("armor", s["armor"]), size=s["size"], fly=s["flyer"],
                      speed=0.0 if building else speed_of(name) * FPS, building=building, detect=s["detector"], radius=max(s["body"]) + 1,
                      hidden=(s["permanent_cloak"] and not s["detector"]) or (name == "Zerg Lurker" and hand), charges=charges, gun=arms[0], flak=arms[1],
                      melee=bool(arms[0] and arms[0][3] <= 40), heal=12.0 if "Medic" in name else 0.0, value=0 if building else max(.5, s["supply"] / 2),
                      armed=any(arms), reach=max((a[3] for a in arms if a), default=0))
    return _BODY[key]


class Force:
    """싸움터의 유닛들. 반의반 초마다 걷고 표적을 고르고 쏜다."""

    def __init__(self, enemy, rng):
        self.units, self.rng, self.enemy = [], rng, enemy                     # enemy[주인][주인]
        self.dead = []                                                        # [(이름, 주인, 죽인 주인)]
        self.time = 0.0

    def add(self, name, own, x, y, body, safe=False, goal=None, mode=STOP):
        u = Unit()
        for k, v in body.items():
            setattr(u, k, v)
        u.name, u.own, u.x, u.y, u.safe, u.goal, u.mode, u.hp, u.sh = name, own, x, y, safe, goal, mode, body["maxhp"], body["maxsh"]
        u.ready, u.alive, u.target, u.think = self.rng.random() * .3, True, None, self.rng.random() * .5
        self.units.append(u)
        return u

    def seen(self, u, eyes):
        """숨은 유닛은 적의 디텍터가 열 칸 안에 있어야 맞는다."""
        return any(e.alive and self.enemy[u.own][e.own] and abs(e.x - u.x) < 320 and abs(e.y - u.y) < 320 for e in eyes)

    def step(self, dt, walkto, idle=False):
        """walkto(유닛, 걸음) → (dx, dy)."""
        units = [u for u in self.units if u.alive]
        self.units = units
        live = [u for u in units if u.armed or u.speed or not u.safe]
        grid = collections.defaultdict(list)
        for u in live:
            grid[int(u.x) // CELL, int(u.y) // CELL].append(u)
        eyes = [u for u in live if u.detect]
        dim = {id(u): self.seen(u, eyes) for u in live if u.hidden}
        crowd = collections.Counter(id(u.target) for u in live if u.melee and u.target is not None)
        for u in live:
            u.ready -= dt
            u.think -= dt
            if not u.armed and not u.heal and not u.speed:
                continue
            t, foes = u.target, self.enemy[u.own]
            if t is not None and (not t.alive or t.safe or (t.hidden and not dim.get(id(t)))):
                t = u.target = None
            if (u.armed or u.heal) and u.mode != MOVE and u.charges > 0 and (t is None or u.think <= 0):
                u.think = .8 + self.rng.random() * .3
                t = self.choose(u, foes, grid, dim, crowd)
                if t is not u.target and u.melee:
                    if u.target is not None:
                        crowd[id(u.target)] -= 1
                    if t is not None:
                        crowd[id(t)] += 1
                u.target = t
            dx = dy = 0.0
            if t is not None and u.mode != MOVE:
                arm = u.flak if t.fly else u.gun
                gx, gy = t.x - u.x, t.y - u.y
                far = math.hypot(gx, gy) or 1.0
                reach = arm[3] if arm else 60
                gap = far - t.radius - u.radius * .5
                if gap <= reach + 6:
                    if u.ready <= 0:
                        self.shoot(u, t, arm, dt, grid, dim)
                elif u.speed:
                    s = min(u.speed * dt, gap - reach * .9)
                    dx, dy = gx / far * s, gy / far * s
                    if not idle:
                        bx, by = walkto(u, u.speed * dt, (t.x, t.y)) if not u.fly and far > 90 else (dx, dy)
                        dx, dy = bx, by
            elif u.speed and (u.goal is not None or idle):
                dx, dy = walkto(u, u.speed * dt, None)
            if u.speed:                                                       # 겹치면 서로 민다
                for o in grid[int(u.x) // CELL, int(u.y) // CELL]:
                    if o is not u and o.fly == u.fly and not o.building:
                        ox, oy = u.x - o.x, u.y - o.y
                        touch = (u.radius + o.radius) * .72
                        if -touch < ox < touch and -touch < oy < touch:
                            far = math.hypot(ox, oy)
                            if far < touch:
                                k = (touch - far) * .3 / (far or 1)
                                dx += ox * k + self.rng.random() - .5
                                dy += oy * k + self.rng.random() - .5
                self.shift(u, dx, dy)
        for u in live:
            if u.alive and u.sh < u.maxsh:
                u.sh = min(u.maxsh, u.sh + .3 * dt)

    def shift(self, u, dx, dy):
        u.x += dx
        u.y += dy

    def choose(self, u, foes, grid, dim, crowd):
        """위협이 되는 것부터, 그다음 가까운 것. 근접 유닛은 한 표적에 붙을 수 있는 수가 정해져 있다."""
        best, low, far = None, 1e9, max(u.reach, 0) + 170
        r = int(far // CELL) + 1
        cx, cy = int(u.x) // CELL, int(u.y) // CELL
        for gx in range(cx - r, cx + r + 1):
            for gy in range(cy - r, cy + r + 1):
                for t in grid.get((gx, gy), ()):
                    if u.heal:
                        if t.own == u.own and t is not u and t.size == 1 and 0 < t.hp < t.maxhp and not t.building:
                            d = abs(t.x - u.x) + abs(t.y - u.y)
                            if d < low:
                                best, low = t, d
                        continue
                    if not foes[t.own] or t.safe or not t.alive:
                        continue
                    arm = u.flak if t.fly else u.gun
                    if arm is None or (t.hidden and not dim.get(id(t))):
                        continue
                    d = math.hypot(t.x - u.x, t.y - u.y) - t.radius
                    if d > far or d < arm[6]:
                        continue
                    if not t.armed:
                        d += 560 if t.building else 160
                    if u.melee and t is not u.target and crowd[id(t)] >= (24 if t.building else (0, 5, 7, 10)[t.size]):
                        continue
                    if d < low:
                        best, low = t, d
        return best

    def shoot(self, u, t, arm, dt, grid, dim):
        if u.heal:
            t.hp = min(t.maxhp, t.hp + u.heal * dt)
            u.ready = 0
            return
        if u.charges <= 0:
            u.target = None
            return
        dmg, times, cool, _, kind, wide, _ = arm
        shots = 1 + int(-u.ready / cool) if cool < dt else 1
        shots = min(shots, u.charges)
        u.ready = max(u.ready, -dt) + shots * cool
        u.charges -= shots
        self.hit(t, dmg, times * shots, kind, u.own)
        if wide:
            n, foes = 0, self.enemy[u.own]
            cx, cy = int(t.x) // CELL, int(t.y) // CELL
            for gx in (cx - 1, cx, cx + 1):
                for gy in (cy - 1, cy, cy + 1):
                    for o in grid.get((gx, gy), ()):
                        if n < 8 and o is not t and o.alive and o.fly == t.fly and foes[o.own] and not o.safe and math.hypot(o.x - t.x, o.y - t.y) < wide + o.radius:
                            self.hit(o, dmg * .6, times * shots, kind, u.own)
                            n += 1
        if u.charges <= 0 and u.name in ("Infested Terran", "Zerg Scourge"):
            self.fall(u, -1)

    def hit(self, t, dmg, times, kind, by):
        if not t.alive or t.safe:
            return
        whole = dmg * times
        shield = min(t.sh, whole)
        t.sh -= shield
        left = (whole - shield) / times
        if left > 0:
            t.hp -= max(.5, (left - (0 if kind == 4 else t.armor)) * FACTOR[kind][t.size]) * times
        if t.hp <= 0:
            self.fall(t, by)

    def fall(self, u, by):
        u.alive = False
        self.dead.append((u.name, u.own, by))


def duel(one, two, seed=0, limit=60.0, over=None, hand=(True, True), gap=420, eyes=True):
    """부대 둘을 벌판에서 붙인다. eyes 면 둘 다 디텍터가 있다고 친다. 앞이 이기면 1 쪽, 지면 0 쪽이고 남긴 몫이 클수록 끝에 가깝다. one, two 는 {유닛: 수} 나 그 목록."""
    rng = random.Random(seed)
    f = Force([[False, True], [True, False]], rng)
    whole = [0.0, 0.0]
    for own, side in enumerate((one, two)):
        for units in [side] if isinstance(side, dict) else side:
            for name, n in units.items():
                body = body_of(name, (over or {}).get(name), hand[own])
                whole[own] += body["value"] * n
                if eyes:
                    body = {**body, "hidden": False}
                back = 60 if body["reach"] > 80 else 0
                for _ in range(n):
                    f.add(name, own, (gap + back) * own + (-back if not own else 0) + rng.uniform(-40, 40), rng.uniform(-130, 130), body, mode=ATTACK)

    def ahead(u, step, to):
        if to is None:                                                        # 적이 안 보이면 가운데로 모인다
            dx, dy = gap / 2 - u.x + (120 if not u.own else -120), -u.y
        else:
            dx, dy = to[0] - u.x, to[1] - u.y
        far = math.hypot(dx, dy) or 1
        return dx / far * min(step, far), dy / far * min(step, far)
    left = [1, 1]
    while f.time < limit and all(left):
        f.step(.25, ahead, idle=True)
        f.time += .25
        left = [sum(u.alive and u.armed and u.charges > 0 and u.own == o for u in f.units) for o in (0, 1)]
    rest = [sum(u.value * max(0, u.hp) / u.maxhp for u in f.units if u.alive and u.own == o) / max(1, whole[o]) for o in (0, 1)]
    if bool(left[0]) == bool(left[1]):
        return .5 + (rest[0] - rest[1]) / 4
    return .5 + .5 * min(1, .4 + rest[0]) if left[0] else .5 - .5 * min(1, .4 + rest[1])


# ------------------------------------------------------------------ 길

class Maze:
    """걸을 수 있는 칸에서 목적지마다 다음 걸음의 방향표. 판마다 다시 쓴다."""

    NEXT = ((1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1), (1, 1, 1.4), (1, -1, 1.4), (-1, 1, 1.4), (-1, -1, 1.4))

    def __init__(self, ground):
        self.wide, self.walk, self.w, self.h = ground.wide, ground.walk, ground.w, ground.h
        self.made = {}

    def ok(self, x, y):
        return 0 <= x < self.w and 0 <= y < self.h and self.walk[y][x]

    def to(self, spot):
        key = int(spot[0]), int(spot[1])
        got = self.made.get(key)
        if got is None:
            start = min(((x - key[0]) ** 2 + (y - key[1]) ** 2, x, y) for y in range(max(0, key[1] - 12), min(self.h, key[1] + 13))
                        for x in range(max(0, key[0] - 12), min(self.w, key[0] + 13)) if self.walk[y][x])[1:]
            far, got, heap = {start: 0.0}, {start: (0, 0)}, [(0.0, *start)]
            while heap:
                c, x, y = heapq.heappop(heap)
                if c > far[x, y]:
                    continue
                for i, j, k in self.NEXT:
                    p = x + i, y + j
                    if self.ok(*p) and (k == 1 or self.ok(x + i, y) and self.ok(x, y + j)):
                        n = c + k * (1 if self.wide[p[1]][p[0]] else 2.5)
                        if n < far.get(p, 1e9):
                            far[p], got[p] = n, (-i / k, -j / k)
                            heapq.heappush(heap, (n, *p))
            self.made[key] = got
        return got


# ------------------------------------------------------------------ 트리거

def split_args(text):
    return [a.strip().strip('"') for a in re.findall(r'"(?:[^"\\]|\\.)*"|[^,]+', text)]


def parse(text):
    """트리거 글 → [(플레이어들, 조건들, 동작들, 되풀이하는가)]."""
    out = []
    for block in re.split(r"//-+//", text):
        head = re.search(r"Trigger\((.*?)\)\{", block)
        if not head:
            continue
        conds, acts = re.search(r"Conditions:(.*?)Actions:(.*)\}", block, re.S).groups()
        call = lambda part: [(m[1].strip(), split_args(m[2])) for line in part.splitlines() if (m := re.match(r"\s*([^(;]+)\((.*)\);\s*$", line))]
        a = call(acts)
        if any(x[0] == "Wait" for x in a):                                    # 하이퍼 트리거
            continue
        out.append(([int(n) for n in re.findall(r"Player (\d+)", head[1])], call(conds), [x for x in a if x[0] != "Preserve Trigger"], any(x[0] == "Preserve Trigger" for x in a)))
    return out


FIT = {"At least": lambda a, n: a >= n, "At most": lambda a, n: a <= n, "Exactly": lambda a, n: a == n}
SILENT = {"Play WAV", "Center View", "Minimap Ping", "Set Mission Objectives", "Leader Board Points", "Leaderboard Computer Players", "Set Alliance Status", "Run AI Script"}


class World:
    def __init__(self, text, places, maze, team, people, preplaced, seed=0, over=None, bots=()):
        """places: 이름 → [왼, 위, 오른, 아래](타일), team: 자리 → 팀, people: 앉은 사람 자리들, preplaced: [(유닛, 주인, x, y, 무적)] 타일"""
        self.rng, self.maze, self.team, self.over = random.Random(seed), maze, team, over or {}
        self.box = {k: [v * 32 for v in b] for k, b in places.items()}
        self.box["Anywhere"] = [0, 0, maze.w * 32, maze.h * 32]
        self.active = {*people, *bots}
        self.people, self.bots = set(people), set(bots)
        size = 13
        # 중립(12)에 놓인 건물은 아무 팀이나 칠 수 있다고 본다. 게임에서는 어택으로 직접 찍어야 한다
        self.f = Force([[a in team and (b == 12 or b in team and team[a] != team[b]) for b in range(size)] for a in range(size)], self.rng)
        self.f.shift = self.shift
        self.deaths, self.switch = collections.Counter(), collections.defaultdict(bool)
        self.ore, self.gas, self.score, self.custom, self.kills = [0] * size, [0] * size, [0.0] * size, [0] * size, collections.Counter()
        self.result, self.said, self.first, self.time = {}, collections.Counter(), {}, 0.0
        self.count_cache = {}
        for u, own, x, y, safe in preplaced:
            if own in self.active or own > 8:
                self.make(u, own, x * 32, y * 32, safe)
        self.rows = {n: [] for n in range(1, 9)}
        for who, conds, acts, keep in parse(text):
            for n in who:
                if n in self.active:
                    self.rows[n].append([[self.cond(c, n) for c in conds if c[0] != "Always"], [x for x in (self.act(a, n) for a in acts if a[0] not in SILENT) if x], keep, True])
        self.lost = 0

    # ---- 유닛
    def make(self, unit, own, x, y, safe=False):
        body = body_of(unit, self.over.get(unit), own in self.people)
        off = 24 if body["speed"] else 0
        self.count_cache.clear()
        return self.f.add(unit, own, x + self.rng.uniform(-off, off), y + self.rng.uniform(-off, off), body, safe)

    def pick(self, unit, own, box=None):
        """조건에 맞는 유닛들."""
        if not self.count_cache:
            for u in self.f.units:
                if u.alive:
                    for k in (u.name, "Buildings" if u.building else "Men", "Any unit"):
                        self.count_cache.setdefault((k, u.own), []).append(u)
            self.count_cache["", 0] = []
        got = self.count_cache.get((unit, own), ())
        if box is None or not got:
            return got
        l, t, r, b = box
        return [u for u in got if l <= u.x <= r and t <= u.y <= b]

    def who(self, name, me):
        if name == "Current Player":
            return [me]
        if name == "Foes":
            return [n for n in self.active if self.team[n] != self.team[me]]
        return [int(name.split()[1])]

    def cond(self, c, me):
        k, a = c
        if k == "Deaths":
            who, unit, fit, n = self.who(a[0], me)[0], a[1], FIT[a[2]], int(a[3])
            return lambda: fit(self.deaths.get((who, unit), 0) if who in self.active else 0, n)
        if k == "Switch":
            name, want = a[0], a[1] == "set"
            return lambda: self.switch[name] == want
        if k == "Bring":
            unit, box, fit, n = a[1], self.box[a[2]], FIT[a[3]], int(a[4])
            return lambda: fit(sum(len(self.pick(unit, p, box)) for p in self.who(a[0], me)), n)
        if k == "Command":
            unit, fit, n = a[1], FIT[a[2]], int(a[3])
            return lambda: fit(sum(len(self.pick(unit, p)) for p in self.who(a[0], me)), n)
        if k == "Elapsed Time":
            fit, n = FIT[a[0]], int(a[1])
            return lambda: fit(self.time / .672, n)
        if k == "Score":
            fit, n = FIT[a[2]], int(a[3])
            return lambda: fit(self.score[me], n)
        if k == "Accumulate":
            fit, n, box = FIT[a[1]], int(a[2]), self.gas if a[3] == "gas" else self.ore
            return lambda: fit(box[me], n)
        if k == "Kill":
            unit, fit, n = a[1], FIT[a[2]], int(a[3])
            return lambda: fit(self.kills[me, unit], n)
        raise ValueError(f"모르는 조건: {c}")

    @staticmethod
    def change(old, how, n):
        return n if how == "Set To" else old + n if how == "Add" else max(0, old - n)

    def act(self, c, me):
        k, a = c
        if k == "Display Text Message":
            line = a[1]

            def say():
                self.said[me, line] += 1
                self.first.setdefault(line, self.time)
            return say
        if k == "Set Deaths":
            who, unit, how, n = self.who(a[0], me)[0], a[1], a[2], int(a[3])

            def put():
                if who in self.active:
                    self.deaths[who, unit] = self.change(self.deaths[who, unit], how, n)
            return put
        if k == "Set Switch":
            name, how = a[0], a[1]
            return lambda: self.switch.__setitem__(name, self.rng.random() < .5 if how == "randomize" else how == "set")
        if k in ("Create Unit", "Create Unit with Properties"):
            unit, n, box = a[1], int(a[2]), self.box[a[3]]
            if me not in self.active:
                return None
            return lambda: [self.make(unit, me, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2) for _ in range(n)] and None
        if k in ("Kill Unit At Location", "Remove Unit At Location"):
            unit, n, box = a[1], a[2], self.box[a[3]]

            def gone():
                for u in self.pick(unit, me, box)[:None if n == "All" else int(n)]:
                    u.alive = False
                self.count_cache.clear()
            return gone
        if k in ("Kill Unit", "Remove Unit"):
            def fell():
                for u in self.pick(a[1], self.who(a[0], me)[0]):
                    u.alive = False
                self.count_cache.clear()
            return fell
        if k == "Move Unit":
            unit, n, src, to = a[1], a[2], self.box[a[3]], self.box[a[4]]

            def move():
                for u in list(self.pick(unit, me, src))[:None if n == "All" else int(n)]:
                    u.x, u.y, u.goal, u.target = (to[0] + to[2]) / 2 + self.rng.uniform(-50, 50), (to[1] + to[3]) / 2 + self.rng.uniform(-50, 50), None, None
            return move
        if k == "Order":
            unit, src, to, how = a[1], self.box[a[2]], self.box[a[3]], a[4]
            goal = (to[0] + to[2]) / 2, (to[1] + to[3]) / 2

            def order():
                for u in self.pick(unit, me, src):
                    if how != "attack" or u.armed or u.heal:
                        u.goal, u.mode = goal, ATTACK if how == "attack" else MOVE
            return order
        if k == "Set Score":
            how, n, kind = a[1], int(a[2]), a[3]
            box = self.custom if kind == "Custom" else self.score
            return lambda: box.__setitem__(me, self.change(box[me], how, n))
        if k == "Set Resources":
            how, n, box = a[1], int(a[2]), self.gas if a[3] == "gas" else self.ore
            return lambda: box.__setitem__(me, self.change(box[me], how, n))
        if k == "Modify Unit Hit Points":
            who, unit, pct, box = self.who(a[0], me)[0], a[1], int(a[2]), self.box[a[4]]

            def mend():
                for u in self.pick(unit, who, box):
                    u.hp = u.maxhp * pct / 100
            return mend
        if k == "Set Invincibility":
            who, unit, box, on = self.who(a[0], me)[0], a[1], self.box[a[2]], a[3].startswith("enable")

            def shell():
                for u in self.pick(unit, who, box):
                    u.safe = on
            return shell
        if k == "Give Units to Player":
            src, unit, n, box = self.who(a[0], me)[0], a[2], a[3], self.box[a[4]]

            def give():
                got = list(self.pick(unit, src, box))[:None if n == "All" else int(n)]
                for u in got:
                    u.own = me
                if got:
                    self.count_cache.clear()
            return give
        if k in ("Victory", "Defeat"):
            return lambda: self.result.setdefault(me, (k, self.time))
        raise ValueError(f"모르는 동작: {c}")

    # ---- 한 바퀴
    def shift(self, u, dx, dy):
        """벽으로는 못 간다. 비스듬히 막히면 옆으로 미끄러진다."""
        x, y = u.x + dx, u.y + dy
        if u.fly or self.maze.ok(int(x) // 32, int(y) // 32):
            u.x, u.y = min(max(x, 8), self.maze.w * 32 - 8), min(max(y, 8), self.maze.h * 32 - 40)
        elif self.maze.ok(int(x) // 32, int(u.y) // 32):
            u.x = x
        elif self.maze.ok(int(u.x) // 32, int(y) // 32):
            u.y = y

    def walkto(self, u, step, to):
        goal = to or u.goal
        dx, dy = goal[0] - u.x, goal[1] - u.y
        far = math.hypot(dx, dy)
        if far < 40:
            return 0.0, 0.0
        if not u.fly and far > 90 and not to:                                 # 눈앞의 적은 곧장 쫓는다. 벽은 옆으로 미끄러져 돈다
            way = self.maze.to((goal[0] // 32, goal[1] // 32)).get((int(u.x) // 32, int(u.y) // 32))
            if way and way != (0, 0):
                # 칸 가운데로 조금씩 당겨야 모서리에 안 걸린다
                cx, cy = (int(u.x) // 32 + way[0] * 1.2 + .5) * 32 - u.x, (int(u.y) // 32 + way[1] * 1.2 + .5) * 32 - u.y
                n = math.hypot(cx, cy) or 1
                return cx / n * step, cy / n * step
        step = min(step, far)
        return dx / far * step, dy / far * step

    def turn(self):
        """반 초: 트리거 몇 바퀴와 싸움."""
        for n in [*range(1, 9)] * TICK:
            if n not in self.active:
                continue
            for row in self.rows[n]:
                if row[3]:
                    for c in row[0]:
                        if not c():
                            break
                    else:
                        row[3] = row[2]
                        for a in row[1]:
                            a()
        for n, (how, _) in self.result.items():
            if n in self.active and how == "Defeat":
                self.leave(n)
        for _ in range(2):
            self.f.step(BEAT / 2, self.walkto)
        for name, own, by in self.f.dead:
            if by in self.active:
                self.score[by] += stats()[name]["destroy_score"]
                self.kills[by, name] += 1
            self.lost += 1
        self.f.dead.clear()
        self.count_cache.clear()
        self.time += BEAT

    def leave(self, n):
        """사람이 나간다. 유닛은 중립이 되고(움직이는 것은 안 싸우니 없앤다) 칸은 읽어도 0 이다."""
        for u in self.pick("Any unit", n):
            if u.building:
                u.own = 12
            else:
                u.alive = False
        self.active.discard(n)
        self.count_cache.clear()
