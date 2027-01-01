"""자리와 땅. 거점, 구역, 고르는 방, 습격이 나오는 틈을 방으로 파고 길로 잇고, 건물과 로케이션을 놓는다.

바탕은 막는 땅이고 방과 길만 판다. 그래서 문을 닫으면 다음 구역으로 새는 길이 없다. 땅은 붓(isom)으로 칠하거나 타일을 바로
깐다(rect). 섞으면(mix) 네모난 방만 타일로 벽을 세우고 나머지는 붓으로 칠한다. 좌표는 모두 타일이다.
"""
from __future__ import annotations

import math
import os
import random
from collections import deque

import design as D
import scmap
from spawn_spots import stands as fits_body

BODY = 5                      # 길을 잴 때의 몸집(8픽셀 칸). 울트라가 지나갈 만큼
KEEP, HELPER, FOE = 12, 7, 8
VOID = "없음"                 # 아무것도 없는 검은 칸. 못 걷는다
# 타일로 세우는 벽: 타일셋 -> (앞면 왼쪽, 앞면 오른쪽, 받침 왼쪽, 받침 오른쪽) 타일 그룹. zombie-survival/rooms.py 에서 옮겼다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}
# 둘레에 턱이 생겨 걸어 들어가지 못하는 바닥(칠해 보고 쟀다). 구역 안에서 엄폐물이 된다
BLOCKS = {"Ice", "Outpost", "Compound", "Sandy Sunken Pit", "Raised Jungle", "Temple", "Sunken Ground", "Basilica", "Structure", "Water", "Tar", "Magma", "Space"}


# --- 밑그림 ---

def wobble(seed, low=.12, high=.42):
    rng = random.Random(seed)
    waves = [(rng.uniform(low, high), rng.uniform(low, high) * rng.choice((1, -1)), rng.uniform(0, 6.3)) for _ in range(6)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 6


def rooms(design) -> dict:
    """방: 이름 -> 설계의 줄. 틈은 작은 둥근 방이다."""
    out = {"choose": design["choose"], **{r["id"]: r for r in [*D.bases(design), *design["zones"], *D.lairs(design), *[i for i in design["inns"] if set(i) & {"radius", "parts"}]]}}
    out.update({r["id"]: {"at": r["at"], "radius": 6.5, "shape": "rect" if design["terrain"]["how"] == "rect" else "oval"} for r in D.raids(design)["rifts"]})
    if "smith" in D.heroes(design):
        out["smith"] = D.heroes(design)["smith"]
    return out


def radii(room):
    r = room["radius"]
    return (r, r) if isinstance(r, (int, float)) else tuple(r)


def parts(room) -> list:
    """방을 이루는 도형. parts 를 적으면 그것들, 아니면 at 둘레의 타원이나 네모 하나."""
    if "parts" in room:
        return room["parts"]
    (x, y), (rx, ry) = room["at"], radii(room)
    return [{"rect": [x - rx, y - ry, x + rx, y + ry]}] if room.get("shape") == "rect" else [{"oval": [x, y, rx, ry]}]


def bounds(room) -> tuple:
    rows = [p["rect"] if "rect" in p else (p["oval"][0] - p["oval"][2], p["oval"][1] - p["oval"][3], p["oval"][0] + p["oval"][2], p["oval"][1] + p["oval"][3]) for p in parts(room)]
    return min(r[0] for r in rows), min(r[1] for r in rows), max(r[2] for r in rows), max(r[3] for r in rows)


def reach_of(room) -> float:
    x0, y0, x1, y1 = bounds(room)
    return min(x1 - x0, y1 - y0) / 2


def depth(room, x, y):
    """방 안으로 얼마나 들어왔나(타일). 음수면 밖이다."""
    best = -1e9
    for p in parts(room):
        if "rect" in p:
            x0, y0, x1, y1 = p["rect"]
            best = max(best, min(x - x0, x1 - x, y - y0, y1 - y) + 1)      # 끝 칸까지 방이다
        else:
            cx, cy, rx, ry = p["oval"]
            best = max(best, (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry))
    return best


def square(design, name) -> bool:
    """타일로 바로 깔고 벽을 세우는 방인가."""
    how, room = design["terrain"]["how"], rooms(design).get(name)
    if design["terrain"]["tileset"] not in WALLS or how == "isom":
        return False
    return how == "rect" or bool(room) and all("rect" in p for p in parts(room))


def links(design) -> list:
    """길: (한쪽 id, 다른 쪽 id, 지나는 점들). 붓으로 칠하는 길은 자로 그은 것처럼 보이지 않게 살짝 휜다."""
    all_, bend = rooms(design), 0 if design["terrain"]["how"] == "rect" else design["terrain"].get("bend", 2.5)
    return [(a, b, bent([tuple(all_[a]["at"]), *by, tuple(all_[b]["at"])], bend, f"{a} {b} {design['terrain'].get('seed', 1)}")) for a, b, by in D.ways(design)]


def bent(line, bend, seed):
    """곧은 길이 자로 그은 것처럼 보이지 않게 살짝 휜다."""
    rng, out = random.Random(seed), [line[0]]
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        far, side = math.dist((ax, ay), (bx, by)), rng.choice((-1, 1))
        for f in (.3, .5, .7) if far > 16 else ():
            off = side * bend * rng.uniform(.6, 1.3) * (1 if f != .5 else -.8)
            out.append((ax + (bx - ax) * f - (by - ay) / far * off, ay + (by - ay) * f + (bx - ax) / far * off))
        out.append((bx, by))
    return out


def line_gap(x, y, line):
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def floor(design) -> list:
    """걸을 땅의 밑그림: [y][x] -> 방 이름, "road", None."""
    (wide, high), ground = design["size"], design["terrain"]
    wave, rough = wobble(ground.get("seed", 1)), 0 if ground["how"] == "rect" else ground.get("rough", 1.6)
    all_, lines = rooms(design), [line for *_, line in links(design)]
    straight = {n: all("rect" in p for p in parts(r)) for n, r in all_.items()}
    width, out = ground.get("road", 3.2), [[None] * wide for _ in range(high)]
    for y in range(3, high - 3):
        for x in range(3, wide - 3):
            w = wave(x, y) * rough
            name = next((n for n, r in all_.items() if depth(r, x, y) + (0 if straight[n] or n == "choose" else w) > 0), None)
            if not name and any(line_gap(x, y, line) < width + .55 * w for line in lines):
                name = "road"
            # 가림막. 길은 비킨다
            if name and any(line_gap(x, y, b["line"]) < b["wide"] for b in ground.get("bars", [])) and not any(line_gap(x, y, line) < width + 1 for line in lines):
                name = None
            out[y][x] = name
    return out


def patterns(design, plan):
    """덧칠: (지형 이름, 칸들). 무늬는 물결로 정하고, 타일로 까는 방에서는 네 칸씩 묶어 얼룩이 아니라 판이 되게 한다."""
    ground, lines = design["terrain"], [line for *_, line in links(design)]
    wide, high, inset, clear = *design["size"], ground.get("inset", 0), ground.get("road", 3.2) + 1.5
    tiled = {n: square(design, n) for n in [*rooms(design), "road"]}
    for n, lay in enumerate(ground.get("paint", [])):
        wave = wobble(ground.get("seed", 1) * 31 + n, *lay.get("grain", (.12, .42)))
        where, edge = lay.get("where", ["all"]), lay.get("edge", 2) + inset
        on_wall, cells = "wall" in where, []
        if on_wall and not ground["base"].startswith("High"):
            edge = max(edge, 7)                  # 물이나 용암 위에 땅을 칠하면 둘레에 걸을 수 있는 턱이 생겨 방과 이어진다
        for y in range(3, high - 3):
            for x in range(3, wide - 3):
                here = plan[y][x]
                if on_wall != (here is None) or not on_wall and "all" not in where and here not in where:
                    continue
                if not on_wall and (lay["paint"] in BLOCKS or lay["paint"].startswith("High")) \
                        and (here not in [z["id"] for z in design["zones"]] or any(line_gap(x, y, line) < clear for line in lines)):
                    continue                     # 막는 무늬는 구역 안에서 길을 비켜 칠한다
                flat = here and tiled[here]
                if wave(*((x // 4 * 4, y // 4 * 4) if flat else (x, y))) <= .62 * (1 - 2 * lay.get("patches", .5)):
                    continue
                if not flat:
                    around = [plan[y + j][x + i] if 0 <= y + j < high and 0 <= x + i < wide else None
                              for i, j in ((edge, 0), (-edge, 0), (0, edge), (0, -edge), (edge, edge), (-edge, -edge), (edge, -edge), (-edge, edge))]
                    if any((a is None) != on_wall for a in around):
                        continue
                cells.append((x, y))
        yield lay["paint"], cells


def draw(cli, design):
    """땅을 칠한다: 붓으로 칠할 칸을 먼저, 타일로 깔 칸을 그 위에."""
    ground, plan, (wide, high) = design["terrain"], floor(design), design["size"]
    types, flats = cli.terrain_types(), set(scmap.group_terrain_name(ground["tileset"]).values())
    tiled = {n: square(design, n) for n in [*rooms(design), "road"]}
    paints = [ground["ground"], *[p["paint"] for p in ground.get("paint", [])]]
    know = flats if ground["how"] == "rect" and tiled["road"] else set(types)
    for name in [*([] if ground["base"] == VOID and tiled["road"] else [ground["base"]]), *paints]:
        if name not in know:
            raise ValueError(f"terrain: 이 타일셋에 없는 지형입니다: {name}. 쓸 수 있는 것: {', '.join(sorted(know))}")
    layers = list(patterns(design, plan))
    if ground["how"] != "rect" or not tiled["road"]:
        spot = lambda cells, name: cli.isom_batch([(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0])) if x % 2 == 0 and (x // 2 + y) % 2 == 0])
        n = ground.get("inset", 0)               # 물가처럼 붓이 바깥으로 번지는 바탕에서는 그만큼 안쪽만 칠한다
        ring = [(i, j) for i in (-n, 0, n) for j in (-n, 0, n)]
        spot([(x, y) for y in range(high) for x in range(wide) if all(0 <= y + j < high and 0 <= x + i < wide and plan[y + j][x + i] for i, j in ring)], ground["ground"])
        for name, cells in layers:
            if name in types:
                spot([c for c in cells if not (plan[c[1]][c[0]] and tiled[plan[c[1]][c[0]]])], name)
        scmap.settle_tile_variants(cli, ground["tileset"], ground.get("seed", 1))
    if any(tiled.values()):
        lay_tiles(cli, design, plan, tiled, layers)


def lay_tiles(cli, design, plan, tiled, layers):
    """네모난 방의 바닥과 벽을 타일로 바로 깐다. 가로 두 칸이 한 짝이라 짝수 칸과 홀수 칸이 다른 타일이다."""
    ground, (wide, high) = design["terrain"], design["size"]
    ts, seed, tiles = ground["tileset"], ground.get("seed", 1), scmap.tileset_tiles(cli, ground["tileset"])
    pair = {}
    for group, name in sorted(scmap.group_terrain_name(ts).items()):
        pair.setdefault(name, []).append(group)

    def flat(name, x, y):
        if name == VOID:
            return 0
        rng, pool = random.Random(f"{seed}:{x // 2}:{y}:{name}"), scmap._pair_variants(tiles, pair[name][0], pair[name][1])
        plain = [v for v in pool if v < 5] or pool       # 뒤 번호는 빗금이나 얼룩이 있는 무늬다. 많으면 어지럽다
        return pair[name][x % 2] << 4 | rng.choice(plain if rng.random() < .94 else pool)

    grid, mine = cli.tiles(0, 0, wide, high), {(x, y): ground["ground"] for y in range(high) for x in range(wide) if plan[y][x] and tiled[plan[y][x]]}
    for name, cells in layers:
        mine.update({c: name for c in cells if c in mine and name in pair})
    if tiled["road"]:
        for y in range(high):
            for x in range(wide):
                grid[y][x] = flat(ground["base"], x, y)
    left, right, low, lower = WALLS[ts]
    whole = lambda g, v: tiles.get(g << 4 | v) and not tiles[g << 4 | v][4]              # 조금도 못 걷는 그림만
    pool = [v for v in range(16) if whole(left, v) and whole(right, v) and tiles.get(low << 4 | v) and tiles.get(lower << 4 | v)][:4] or [0]
    look = {x: random.Random(f"{seed}:{x // 2}").choice(pool) for x in range(-1, wide + 1)}
    face, base = (lambda x: (right if x % 2 else left) << 4 | look[x]), (lambda x: (lower if x % 2 else low) << 4 | look[x])
    is_floor = lambda x, y: 0 <= x < wide and 0 <= y < high and bool(plan[y][x])
    for y in range(high):
        for x in range(wide):
            if (x, y) in mine:
                grid[y][x] = flat(mine[x, y], x, y)
            elif not is_floor(x, y) and any((x + i, y + j) in mine for i in (-1, 0, 1) for j in (-1, 0, 1)):
                grid[y][x] = face(x)
            elif not is_floor(x, y) and any((x + i, y - 2) in mine for i in (-1, 0, 1)):
                grid[y][x] = base(x)             # 아래쪽 벽의 받침
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


# --- 재기 ---

def build_grid(cli, tileset, size):
    """타일마다 지을 수 있으면 높이, 아니면 None."""
    props = scmap.tileset_tiles(cli, tileset)
    return [[(props[v][0] if v in props and props[v][1] and props[v][2] else None) for v in row] for row in cli.tiles(0, 0, *size)]


def flat(build, x, y, wide, high):
    if x < 0 or y < 0 or y + high > len(build) or x + wide > len(build[0]):
        return False
    seen = {build[y + j][x + i] for j in range(high) for i in range(wide)}
    return len(seen) == 1 and None not in seen


def reach_map(grid, start, blocks=(), body=BODY):
    """body x body 칸(8픽셀) 몸집이 start(타일)에서 갈 수 있는 칸 -> 거리. blocks 는 픽셀 네모다."""
    high, wide = len(grid), len(grid[0])
    free = [bytearray(1 if v else 0 for v in row) for row in grid]
    for left, top, right, bottom in blocks:
        for y in range(max(0, int(top) // 8), min(high, int(bottom + 7) // 8)):
            for x in range(max(0, int(left) // 8), min(wide, int(right + 7) // 8)):
                free[y][x] = 0
    fit = [bytearray(wide) for _ in range(high)]
    across = [bytearray(wide) for _ in range(high)]
    for y in range(high):
        run = 0
        for x in range(wide):
            run = run + 1 if free[y][x] else 0
            across[y][x] = run >= body
    for x in range(wide):
        run = 0
        for y in range(high):
            run = run + 1 if across[y][x] else 0
            fit[y][x] = run >= body
    want = (int(start[0] * 4) + 2 + body // 2, int(start[1] * 4) + 2 + body // 2)
    near = [(want[0] + i, want[1] + j) for j in range(-12, 13) for i in range(-12, 13)]
    near = [c for c in near if 0 <= c[0] < wide and 0 <= c[1] < high and fit[c[1]][c[0]]]
    if not near:
        return {}
    first, half = min(near, key=lambda c: math.dist(c, want)), body // 2
    seen, line = {first: 0}, deque([first])
    while line:
        x, y = line.popleft()
        d = seen[x, y] + 1
        for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= c[0] < wide and 0 <= c[1] < high and fit[c[1]][c[0]] and c not in seen:
                seen[c] = d
                line.append(c)
    return {(x - half, y - half): d for (x, y), d in seen.items()}


def spiral(at, limit, rng=None, loose=None):
    spots = [(int(at[0]) + i, int(at[1]) + j) for j in range(-limit, limit + 1) for i in range(-limit, limit + 1) if math.hypot(i, j) <= limit]
    if rng and loose is None:
        rng.shuffle(spots)
        return spots
    return sorted(spots, key=lambda c: math.dist(c, at) + (rng.uniform(0, loose) if rng else 0))


class Yard:
    """건물을 겹치지 않게 놓는다. 건물 사이는 한 칸 넘게 띄운다."""

    def __init__(self, build, stats):
        self.build, self.stats, self.used, self.blocks = build, stats, set(), []

    def reserve(self, x, y, wide, high):
        self.used |= {(int(x) + i, int(y) + j) for j in range(high) for i in range(wide)}

    def corner(self, name, x, y):
        w, h = max(1, self.stats[name]["place_w"]), max(1, self.stats[name]["place_h"])
        return x - w // 2, y - h // 2, w, h

    def fits(self, name, x, y, gap=1):
        left, top, w, h = self.corner(name, x, y)
        return flat(self.build, left, top, w, h) and not any(
            (left + i, top + j) in self.used for j in range(-gap, h + gap) for i in range(-gap, w + gap))

    def put(self, name, x, y):
        left, top, w, h = self.corner(name, x, y)
        self.reserve(left, top, w, h)
        self.blocks.append((left * 32 + 4, top * 32 + 4, (left + w) * 32 - 4, (top + h) * 32 - 4))
        return left * 32 + w * 16, top * 32 + h * 16

    def near(self, name, spots, gap=1):
        for x, y in spots:
            if self.fits(name, x, y, gap):
                return self.put(name, x, y)
        raise ValueError(f"평평한 땅이 모자라 {name} 자리가 없습니다. 반지름을 넓히거나, 못 짓는 바닥(NOTES.md)을 칠하지 않았는지 보세요")


POWERED = {"Protoss Photon Cannon", "Protoss Gateway", "Protoss Forge", "Protoss Cybernetics Core", "Protoss Robotics Facility",
           "Protoss Robotics Support Bay", "Protoss Citadel of Adun", "Protoss Templar Archives", "Protoss Stargate", "Protoss Shield Battery"}


# --- 배치 ---

def toward(line, a, far):
    """a 에서 길을 따라 far 칸 나간 자리."""
    line = line if math.dist(line[0], a) <= math.dist(line[-1], a) else line[::-1]
    for p, q in zip(line, line[1:]):
        d = math.dist(p, q)
        if far <= d:
            return p[0] + (q[0] - p[0]) * far / d, p[1] + (q[1] - p[1]) * far / d
        far -= d
    return line[-1]


class Layout:
    """설계의 자리를 실제 땅에 놓는다. 못 놓거나 못 가는 자리는 모두 모아 알린다."""

    def __init__(self, design, stats, grid, build):
        self.d, self.stats, self.grid = design, stats, grid
        self.wide, self.high = design["size"]
        self.bad, self.units, self.boxes, self.ore = [], [], {}, {}
        self.rooms, self.links = rooms(design), links(design)
        self.rng = random.Random(design["terrain"].get("seed", 1))
        # 절벽 위도 평평하고 지을 수 있는 땅이다. 걸어서 닿는 땅에만 짓는다
        first = (D.bases(design) or design["zones"])[0]["at"]
        self.dry = {(x // 4, y // 4) for x, y in reach_map(grid, first, (), 2)}
        self.yard = Yard([[v if (x, y) in self.dry else None for x, v in enumerate(row)] for y, row in enumerate(build)], stats)

    # -- 도구 ---------------------------------------------------------
    @staticmethod
    def px(t):
        return int(t[0] * 32 + 16), int(t[1] * 32 + 16)

    def box(self, at, w, h=None):
        (x, y), h = self.px(at), h or w
        return self.clip(x - w * 16, y - h * 16, x + w * 16, y + h * 16)

    def clip(self, x0, y0, x1, y1):
        return tuple(int(v) for v in (max(0, x0), max(0, y0), min(self.wide * 32, x1), min(self.high * 32, y1)))

    def room_box(self, room, more=0):
        x0, y0, x1, y1 = bounds(room)
        return self.clip((x0 - more) * 32, (y0 - more) * 32, (x1 + 1 + more) * 32, (y1 + 1 + more) * 32)

    def attempt(self, what, make):
        try:
            return make()
        except ValueError as e:
            self.bad.append(f"{what}: {e}")

    def lines(self, i):
        return [line for a, b, line in self.links if i in (a, b)]

    def walkers(self, unit, count, at, owner, step=36):
        """움직이는 유닛을 at(픽셀) 둘레에 늘어놓는다. 몸이 벽에 닿으면 시작할 때 안 나오므로 옆으로 옮긴다."""
        body, flyer = self.stats[unit]["body"], self.stats[unit]["flyer"]
        clear = lambda x, y: not any(x - body[0] <= b[2] and b[0] <= x + body[2] and y - body[1] <= b[3] and b[1] <= y + body[3] for b in self.yard.blocks)
        for n in range(count):
            wide = max(1, math.ceil(math.sqrt(count)))
            x, y = int(at[0] + (n % wide - (wide - 1) / 2) * step), int(at[1] + (n // wide - (wide - 1) / 2) * step)
            spots = sorted(((i, j) for i in range(-160, 161, 16) for j in range(-160, 161, 16)), key=lambda c: c[0] ** 2 + c[1] ** 2)
            spot = (x, y) if flyer else next(((x + i, y + j) for i, j in spots if ((x + i) // 32, (y + j) // 32) in self.dry and fits_body(self.grid, body, x + i, y + j) and clear(x + i, y + j)), None)
            if not spot:
                self.bad.append(f"{unit} 가 설 땅이 ({x // 32}, {y // 32}) 둘레에 없습니다")
                return
            self.units.append((unit, *spot, owner, False))

    # -- 고르는 방 ------------------------------------------------------
    def choose(self):
        d, room = self.d, self.d["choose"]
        (cx, cy), (x0, y0, x1, y1) = room["at"], bounds(room)
        rx, ry = (x1 - x0) / 2, (y1 - y0) / 2
        self.boxes["choose"] = self.box(room["at"], 3)
        self.inner = reach_map(self.grid, room["at"], (), 3)
        stands = lambda x, y, w, h: all((int(4 * x) + i, int(4 * y) + j) in self.inner for i in range(-2 * w + 2, 2 * w + 2) for j in range(-2 * h + 2, 2 * h + 2))
        picks = [(c["id"], c["unit"]) for c in D.heroes(d)["classes"]]
        picks += [(b["id"], b["leader"]["unit"] if "leader" in b else next(iter(b["troops"]))) for b in D.bases(d)]
        for n, (i, unit) in enumerate(picks):
            a = -math.pi / 2 + 2 * math.pi * (n + .5) / len(picks)
            # 벽에 걸리지 않는 가장 바깥 자리. 절벽은 밑그림보다 안쪽까지 들어온다
            ring = [(round(cx + (rx - 3.4 - k * .6) * math.cos(a)), round(cy + (ry - 3 - k * .4) * math.sin(a))) for k in range(7)]
            spot = next((tuple(p) for p in ([room["pads"][i]] if i in room.get("pads", {}) else ring) if stands(*p, 3, 2)), None)
            if not spot:
                self.bad.append(f"choose: {i} 비콘에 걸어갈 수 없습니다. " + ("choose.pads 의 자리를 옮기세요" if i in room.get("pads", {}) else "방을 1~2칸 키우세요"))
                continue
            self.boxes[f"pad {i}"] = self.box(spot, 3, 2)
            self.units.append((D.BEACON, *self.px(spot), KEEP, False))
            side = 2.2 if math.cos(a) > 0 else -2.2
            show = (spot[0] + side, spot[1]) if stands(spot[0] + side, spot[1], 1, 1) else (spot[0], spot[1] + (-1.7 if math.sin(a) < 0 else 1.7))
            self.units.append((unit, *self.px(show), KEEP, True))
        pads = [b for key, b in self.boxes.items() if key.startswith("pad")]
        cross = lambda p, q: p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3]
        if any(cross(p, q) for n, p in enumerate(pads) for q in pads[n + 1:]) or any(cross(p, self.boxes["choose"]) for p in pads):
            self.bad.append("choose: 비콘이 서로 붙거나 시작하는 자리와 겹칩니다. 방을 1~2칸 키우거나 pads 로 자리를 적으세요")
        for i in range(1, d["players"] + 1):     # 고르는 비콘은 처음부터 보인다. 나머지는 검게 가린다
            self.units.append(("Map Revealer", *self.px(room["at"]), i, False))

    # -- 거점 -----------------------------------------------------------
    def houses(self, rows, around, what, owner=HELPER):
        """[[건물, 개수, 자리]] 를 가까운 데부터 흩어 놓는다. 전기가 드는 건물은 파일런 둘레에 둔다."""
        pylons, todo = [], [(name, *at) for name, count, *at in rows for _ in range(count)]
        todo.sort(key=lambda t: (t[0] != "Protoss Pylon", t[0] not in POWERED))
        spare = [t for t in todo if t[0] == "Protoss Pylon"]
        if spare:                                # 파일런 하나, 전기가 드는 건물, 남은 파일런 차례. 몰아 놓은 파일런이 자리를 다 차지하지 않게
            todo = [spare.pop(0), *[t for t in todo if t[0] in POWERED], *spare, *[t for t in todo if t[0] not in POWERED | {"Protoss Pylon"}]]
        while todo:
            name, *at = todo.pop(0)
            spots = spiral(at[0], 5) if at else around()
            if name in POWERED:
                spots = [s for s in spots if any(abs(s[0] - p[0]) <= 6 and abs(s[1] - p[1]) <= 3 for p in pylons)]
                more = next((t for t in todo if t[0] == "Protoss Pylon"), None)
                if more and not any(self.yard.fits(name, *s) for s in spots):       # 둘레가 찼으면 파일런을 하나 더 세우고 다시 본다
                    todo.remove(more)
                    todo[:0] = [more, (name, *at)]
                    continue
            spot = self.attempt(what, lambda: self.yard.near(name, spots))
            if spot:
                self.units.append((name, *spot, owner, False))
                if name == "Protoss Pylon":
                    pylons.append((spot[0] // 32, spot[1] // 32))

    def exits(self, b):
        at, r, yard, lines = tuple(b["at"]), reach_of(b), self.yard, self.lines(b["id"])
        for line in lines:                       # 나가는 길에는 건물을 두지 않는다
            for far in range(5, int(r) + 2):
                p = toward(line, at, far)
                yard.reserve(p[0] - 1, p[1] - 1, 3, 3)
        p = toward(lines[0], at, r * .6)
        yard.reserve(p[0] - 2, p[1] - 2, 5, 5)

    def base(self, b):
        i, at, r = b["id"], tuple(b["at"]), reach_of(b)
        lines, yard = self.lines(i), self.yard
        way = lines[0]
        _, worker, house, *_ = D.RACES[b["race"]]
        self.boxes[f"base {i}"], self.boxes[f"yard {i}"] = self.room_box(b, 2), self.box(toward(way, at, r * .6), 4)
        self.boxes[f"muster {i}"] = self.box(toward(way, at, r + 1), 4)          # 지원군이 나오는 자리. 수비대까지 데려가지 않게 따로 둔다
        start = [list(row) for row in b["start"]]
        plaza = at
        if D.has_hall(b):
            spot = self.attempt(f"bases {i}.at", lambda: yard.near(D.hall(b), spiral(at, 4)))
            start = [[u, n - (u == D.hall(b)), *more] for u, n, *more in start]
            if spot:
                self.units.append((D.hall(b), *spot, HELPER, False))
                plaza = spot[0] / 32 - .5, spot[1] / 32 + 2.5
                if "mine" in b:
                    self.mine(f"bases {i}.mine", b["mine"], spot, worker)
        yard.reserve(plaza[0] - 2, plaza[1] - 1, 5, 3)
        self.boxes[f"hall {i}"] = self.box(plaza, 5, 3)
        self.quarters(b, [row for row in start if row[0] != "Zerg Overlord" and row[1] > 0], plaza)
        for name, count, *_ in b["start"]:
            if name == "Zerg Overlord":
                for n in range(count):
                    a = 2 * math.pi * n / count
                    self.units.append((name, *self.clip(self.px(at)[0] + 130 * math.cos(a), self.px(at)[1] + 100 * math.sin(a), 1e9, 1e9)[:2], HELPER, False))
        for unit, count in b["guards"].items():
            self.walkers(unit, count, self.px(toward(way, at, r * .6)), HELPER)

    def quarters(self, b, rows, plaza):
        """거점의 건물. 기술과 강화 건물은 한쪽 구석에 모으고, 뽑는 건물과 집은 다른 쪽에 둔다."""
        at, what, limit = tuple(b["at"]), f"bases {b['id']}.start", int(reach_of(b)) + 2
        x0, y0, x1, y1 = bounds(b)
        ring = [(at[0] + .3 * (x1 - x0) * math.cos(a), at[1] + .3 * (y1 - y0) * math.sin(a)) for a in (math.pi * k / 12 for k in range(24))]
        clear = lambda c: min(math.dist(c, p) for p in busy)
        busy = [plaza, *[toward(line, at, reach_of(b) * f) for line in self.lines(b["id"]) for f in (.5, 1)],
                *[(x / 32, y / 32) for u, x, y, *_ in self.units if u.startswith("Mineral") and math.dist((x / 32, y / 32), at) < 2 * limit]]
        makes = {D.maker(u) for u in b["troops"]} | {*D.RACES[b["race"]][:5]}
        tech = [row for row in rows if len(row) == 2 and row[0] not in makes and not D.weapons(self.stats, row[0])]
        rest, back = [row for row in rows if row not in tech], max(ring, key=clear)
        spare = next((row for row in rest if row[0] == "Protoss Pylon" and row[1] > 1 and len(row) == 2), None)
        if spare and any(u in POWERED for u, _ in tech):
            tech, rest = [[spare[0], 1], *tech], [[u, n - (u == spare[0]), *more] for u, n, *more in rest]
        elif any(u in POWERED for u, *_ in tech):        # 파일런이 하나뿐이면 나눌 수 없다
            tech, rest = [], tech + rest
        self.houses(tech, lambda: spiral(back, limit), what)
        fronts = sorted(ring, key=lambda c: -min(math.dist(c, back), 2 * clear(c))) if tech else [at]      # 기술 건물에서 먼 쪽부터
        before = len(self.units), len(self.bad), set(self.yard.used), list(self.yard.blocks)
        for front in fronts:                     # 다 들어가는 첫 자리
            self.houses(rest, lambda: spiral(front, limit + 4, self.rng, 3), what)
            if len(self.bad) == before[1] or front == fronts[-1]:
                return
            del self.units[before[0]:], self.bad[before[1]:]
            self.yard.used, self.yard.blocks = set(before[2]), list(before[3])

    def mine(self, what, m, hall, worker=None, owner=HELPER):
        """자원과 일꾼. hall 은 회관(또는 회관을 지을 자리)의 한가운데 픽셀이다."""
        yard, hx, hy = self.yard, hall[0] / 32, hall[1] / 32
        side = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}[m["side"]]
        count, spots = m["patches"], []
        for n in range(count):
            if side[0]:
                row = n - count / 2
                spots.append((hx + side[0] * (6 + (1 if abs(row + .5) > count // 2 * .5 else 2)), hy + row))
            else:
                row, col = divmod(n, count // 2 + count % 2)
                spots.append((hx + (col - count // 2 / 2) * 2 + 1, hy + side[1] * (5.5 + row)))
        kinds = [("Mineral Field (Type 1)", s, 2, 0) for s in spots]
        if m.get("gas"):
            kinds.append(("Vespene Geyser", (hx + side[0], hy - 7) if side[0] else (hx - 8, hy + side[1] * 2), 6, 1))
        for n, (kind, spot, far, gap) in enumerate(kinds, 1):
            put = self.attempt(f"{what}.{'gas' if gap else f'patches {n}번째'}", lambda: yard.near(kind, spiral(spot, far), gap))
            if put:
                self.units.append((kind, *put, KEEP, False))
                self.ore[put] = m["each"]
                if not gap:
                    yard.reserve(put[0] / 32 - 1 - 2 * side[0], put[1] / 32 - 1 - 2 * side[1], 2, 1)
        if worker:
            at = hall[0] + side[0] * 100, hall[1] + side[1] * 100 + 20
            self.walkers(worker, m["workers"], at, owner, 26)
            yard.reserve(at[0] // 32 - 1, at[1] // 32 - 1, 3, 4)

    def lair(self, x):
        """적의 본진: 회관과 자원, 건물, 일꾼. 깨어날 때까지 가만히 있다."""
        at, r, what = tuple(x["at"]), reach_of(x), f"lairs {x['id']}"
        hall, worker, *_ = D.RACES[x["race"]]
        self.boxes[f"lair {x['id']}"] = self.room_box(x)
        for line in self.lines(x["id"]):
            for far in range(4, int(r) + 2):
                p = toward(line, at, far)
                self.yard.reserve(p[0] - 1, p[1] - 1, 3, 3)
        spot = self.attempt(what, lambda: self.yard.near(hall, spiral(at, 4)))
        if not spot:
            return
        self.units.append((hall, *spot, FOE, False))
        self.mine(f"{what}.mine", x["mine"], spot, worker, FOE)
        rows = [[u, n - (u == hall), *more] for u, n, *more in x["start"]]
        self.houses([row for row in rows if row[0] != "Zerg Overlord" and row[1] > 0], lambda: spiral(at, int(r) + 2, self.rng, 6), what, FOE)
        for n in range(sum(row[1] for row in rows if row[0] == "Zerg Overlord")):
            self.units.append(("Zerg Overlord", *self.px((at[0] - 3 + 2 * n, at[1] - 2)), FOE, False))

    def fields(self):
        """새 거점을 세울 만한 자원 자리."""
        for n, f in enumerate(D.fields(self.d), 1):
            hall = self.px(f["at"])
            self.mine(f"fields {n}", f, hall)
            self.yard.reserve(f["at"][0] - 2, f["at"][1] - 1, 5, 4)      # 회관을 지을 자리는 비워 둔다

    def built_inns(self):
        """짓는 여관의 회복 자리. 트리거가 건물을 따라 옮기니 크기만 중요하다. 처음에 서 있으면 그 둘레다."""
        for inn in self.d["inns"]:
            if "base" in inn:
                x, y = next(((x, y) for u, x, y, owner, _ in self.units if u == inn["unit"] and owner == HELPER), self.px(next(b["at"] for b in D.bases(self.d) if b["id"] == inn["base"])))
                w, h = self.stats[inn["unit"]]["place_w"] * 16 + 48, self.stats[inn["unit"]]["place_h"] * 16 + 48
                self.boxes[f"inn {inn['id']}"] = self.clip(x - w, y - h, x + w, y + h)

    def home(self):
        """영웅이 나오는 자리. 거점 안, 나가는 길 가까이의 빈 땅이다."""
        b = next((b for b in D.bases(self.d) if b["id"] == D.heroes(self.d).get("home")), None)
        if not b:
            return
        at, used = toward(self.lines(b["id"])[0], b["at"], reach_of(b) * .35), self.yard.used
        spot = next((s for s in spiral(at, 9) if all((s[0] + i, s[1] + j) in self.dry and (s[0] + i, s[1] + j) not in used for i in range(-2, 3) for j in range(-1, 2))), None)
        if not spot:
            self.bad.append(f"heroes.home: {b['id']} 안에 영웅이 나올 빈 땅(5x3)이 없습니다. 방을 넓히세요")
            return
        self.yard.reserve(spot[0] - 2, spot[1] - 1, 5, 3)
        self.boxes["home"] = self.box(spot, 4, 2)

    def inns(self):
        """여관과 영웅이 나오는 자리."""
        d, h, yard = self.d, D.heroes(self.d), self.yard
        for inn in [i for i in d["inns"] if "base" not in i]:
            def make(inn=inn):
                p = yard.near(inn["unit"], spiral(inn["at"], 6))
                self.units.append((inn["unit"], *p, KEEP, True))
                low = p[1] + self.stats[inn["unit"]]["place_h"] * 16
                # 돈이 드는 여관은 문 앞 좁은 자리에 서야 한다. 지나가다 돈이 나가지 않게
                self.boxes[f"inn {inn['id']}"] = self.clip(p[0] - 64, low, p[0] + 64, low + 64) if inn.get("price") else self.clip(p[0] - 112, p[1] - 96, p[0] + 112, low + 80)
                yard.reserve(p[0] // 32 - 3, low // 32, 7, 4)
                if inn["id"] == h.get("home"):
                    self.boxes["home"] = self.clip(p[0] - 64, low + 72, p[0] + 64, low + 136) if inn.get("price") else self.clip(p[0] - 64, low, p[0] + 64, low + 64)
            self.attempt(f"inns {inn['id']}.at", make)

    def labs(self):
        """직업마다 강화소 한 벌. 거점과 떨어진 제 방에 모으고, 벌마다 그 직업의 견본을 세워 누구 것인지 보인다."""
        d, h, yard = self.d, D.heroes(self.d), self.yard
        if not h["classes"]:
            return
        name = "smith" if "smith" in h else (next((b for b in D.bases(d) if D.has_hall(b)), None) or (D.bases(d) or [{"id": h["home"]}])[0])["id"]
        room = self.rooms.get(name)
        if not room:
            self.bad.append("heroes.smith: 거점이 없는 맵에서는 강화소 방을 적으세요")
            return
        x0, y0, x1, y1 = bounds(room)
        mid, tall = ((x0 + x1) / 2, (y0 + y1) / 2), y1 - y0 > x1 - x0
        inns = [((b[0] + b[2]) / 64, (b[1] + b[3]) / 64) for k, b in self.boxes.items() if k.startswith("inn")]
        if name == "smith":                      # 들어오는 길은 비운다
            for line in self.lines(name):
                for far in range(int(reach_of(room)) + 1):
                    p = toward(line, room["at"], far)
                    yard.reserve(p[0] - 1, p[1] - 1, 3, 3)
            self.units += [("Map Revealer", *self.px(room["at"]), i, False) for i in range(1, d["players"] + 1)]
        done = []
        for c in h["classes"]:
            names = D.labs_of(self.stats, c["unit"])
            if any(u in POWERED for u in names):     # 파일런은 가운데. 두 건물 모두에 전기를 준다
                names.insert(1, "Protoss Pylon")
            size = {u: (self.stats[u]["place_w"], self.stats[u]["place_h"]) for u in names}
            # 한 벌: 건물을 한 줄로 놓고, 영웅이 설 두 칸을 붙인다. 세로로 긴 방에서는 세로줄이다
            long, deep = sum(size[u][tall] for u in names) + len(names) - 1, max(size[u][not tall] for u in names)
            w, hi = (deep + 2, long) if tall else (long, deep + 2)
            spots = []
            for y in range(int(y0), int(y1) - hi + 2):
                for x in range(int(x0), int(x1) - w + 2):
                    cells = [(x + i, y + j) for j in range(hi) for i in range(w)]
                    here = x + w / 2, y + hi / 2
                    if all(q in self.dry and q not in yard.used for q in cells) and flat(yard.build, x, y, w, hi) and all(depth(room, *q) > 0 for q in cells[::3]) \
                            and all(math.dist(here, i) > 7 for i in inns) and all(x >= q[2] + 2 or x + w + 2 <= q[0] or y >= q[3] + 2 or y + hi + 2 <= q[1] for q in done):
                        spots.append((x, y, here))
            if not spots:
                self.bad.append(f"heroes.classes {c['id']} 의 강화소: 강화소 방에 한 벌({w}x{hi}칸)을 더 놓을 평평한 땅이 없습니다. heroes.smith 를 넓히세요")
                continue
            if "lab" in c:
                x, y, here = min(spots, key=lambda s: math.dist(s[2], c["lab"]))
            else:                                # 벽 쪽으로 붙이고 서로 벌린다
                x, y, here = max(spots, key=lambda s: math.dist(s[2], mid) + min([math.dist(s[2], ((q[0] + q[2]) / 2, (q[1] + q[3]) / 2)) for q in done], default=0))
            done.append((x, y, x + w, y + hi))
            left, step = tall and here[0] > mid[0], 0        # 설 자리는 방 가운데 쪽
            for u in names:
                bw, bh = size[u]
                bx, by = (x + 2 + deep - bw if left else x, y + step) if tall else (x + step, y + deep - bh)
                self.units.append((u, *yard.put(u, bx + bw // 2, by + bh // 2), HELPER, True))
                step += size[u][tall] + 1
            stand = (x + .5 if left else x + w - 1.5, y + .2) if tall else (x + .2, y + hi - 1.5)
            self.units.append((c["unit"], *self.px(stand), KEEP, True))
            yard.reserve(x, y, w, hi)
            self.boxes[f"lab {c['id']}"] = self.clip(x * 32 - 16, y * 32 - 16, (x + w) * 32 + 16, (y + hi) * 32 + 16)

    # -- 구역과 문 -------------------------------------------------------
    def stand(self, what, want, limit=7):
        c = min((c for c in self.whole if math.dist(c, (want[0] * 4 + 2, want[1] * 4 + 2)) < limit * 4), key=lambda c: math.dist(c, (want[0] * 4 + 2, want[1] * 4 + 2)), default=None)
        if not c:
            self.bad.append(f"{what}: {[round(v) for v in want]} 둘레에 걸어갈 수 있는 땅이 없습니다. 길이 끊겼는지 렌더로 보세요")
            return want
        return c[0] / 4 - .375, c[1] / 4 - .375

    def gates(self):
        """나중에 열리는 구역으로 가는 길을 좁은 데서 통째로 막는다. 건물은 겹쳐 놓아도 되니 몸이 빈틈없이 닿게 놓는다."""
        rows, unit = {}, self.d.get("gate", {}).get("unit")
        left, top, right, low = self.stats[unit]["body"] if unit else (0, 0, 0, 0)

        def wall(flat, fixed, lo, hi):
            step = max(1, ((top + low) if flat else (left + right)) // 32)
            spots = [((fixed + 1) * 32, v * 32 + 16) if flat else (v * 32 + 16, (fixed + 1) * 32) for v in [*range(lo, hi + 1, step), hi]]
            return list(dict.fromkeys(spots)), [(x - left, y - top, x + right, y + low) for x, y in spots]

        for g in D.gates(self.d):
            line = next(line for x, y, line in self.links if (x, y) == g["link"])
            rows[g["n"]] = [wall(*row) for row in gate_rows(self.rooms[g["link"][0]], self.rooms[g["link"][1]], self.dry, line)[:16]]
        # 길이 둥글게 이어져 있을 수 있어 다른 문도 닫고 본다. 아직 못 정한 문은 후보를 모두 막아 둔다
        self.shut = {n: [b for _, blocks in r for b in blocks] for n, r in rows.items()}
        for g in D.gates(self.d):
            (a, b), n = g["link"], g["n"]
            others = [x for m, v in self.shut.items() if m != n for x in v]
            for spots, blocks in rows[n]:        # 좁은 자리부터, 정말 막히는 첫 자리
                closed = reach_map(self.grid, self.rooms[a]["at"], blocks + others, 2)      # 작은 유닛도 못 새야 한다
                bx, by = self.rooms[b]["at"]
                if closed and not any((int(bx * 4) + i, int(by * 4) + j) in closed for i in range(-16, 17, 2) for j in range(-16, 17, 2)):
                    self.shut[n] = blocks
                    self.units += [(unit, x, y, FOE, True) for x, y in spots]
                    x0, y0, x1, y1 = min(b[0] for b in blocks), min(b[1] for b in blocks), max(b[2] for b in blocks), max(b[3] for b in blocks)
                    self.boxes[f"gate {n}"] = self.clip(x0 - 16, y0 - 16, x1 + 16, y1 + 16)
                    self.yard.reserve(x0 // 32 - 1, y0 // 32 - 1, (x1 - x0) // 32 + 4, (y1 - y0) // 32 + 4)
                    break
            else:
                self.bad.append(f"gate: {a} 와 {b} 사이에 문으로 막을 좁은 길이 없습니다. 둘을 6칸 넘게 떼거나, 돌아가는 길이 있는지 terrain.ways 를 보세요")

    def zone(self, z):
        i, room, yard = z["id"], self.rooms[z["id"]], self.yard
        x0, y0, x1, y1 = bounds(room)
        self.boxes[f"zone {i}"] = self.room_box(room, .5)
        spot = self.stand(f"zones {i}", z.get("boss", {}).get("at") or z["at"])
        self.boxes[f"boss {i}"] = self.box(spot, 4)
        yard.reserve(spot[0] - 2, spot[1] - 2, 5, 5)
        if "boss" in z:
            self.walkers(z["boss"]["unit"], 1, self.px(spot), FOE)
        nests, count = [], D.spawns(z)
        for n in range(count):
            if isinstance(z["spawns"], int):     # 방 안에서 서로 가장 먼 자리들
                inside = [(x, y) for x in range(int(x0), int(x1) + 1, 2) for y in range(int(y0), int(y1) + 1, 2) if depth(room, x, y) > 2.2 and (x, y) in self.dry]
                want = max(inside, key=lambda c: min(math.dist(c, p) for p in [spot, *nests]), default=z["at"])
            else:
                want = z["spawns"][n]
            p = self.stand(f"zones {i}.spawns {n + 1}", want)
            self.boxes[f"nest {i} {n + 1}"] = self.box(p, 4)
            yard.reserve(p[0] - 2, p[1] - 2, 5, 5)
            nests.append(p)
        for line in self.lines(i):               # 지나갈 길은 비운다
            for far in range(2, int(max(x1 - x0, y1 - y0) / 2) + 2):
                p = toward(line, z["at"], far)
                yard.reserve(p[0] - 1, p[1] - 1, 3, 3)
        inside = [(x, y) for x in range(int(x0), int(x1) + 1) for y in range(int(y0), int(y1) + 1) if depth(room, x, y) > 1]
        self.houses(z["buildings"], lambda: self.rng.sample(inside, len(inside)), f"zones {i}.buildings", FOE)
        for n, (foe, count) in enumerate(z["guards"].items()):       # 혼자일 때의 수. 나머지는 시작할 때 사람 수를 세어 트리거가 더한다
            count = D.crowd(self.d, count, 1)
            for part, p in enumerate(nests if n % 2 else [spot]):
                share = count // len(nests) + (part < count % len(nests)) if n % 2 else count
                self.walkers(self.d["foes"][foe]["unit"], share, (self.px(p)[0], self.px(p)[1] + 48 * (n % 3)), FOE, 44)

    # -- 전체 ---------------------------------------------------------
    def stop(self):
        if self.bad:
            raise D.Rejected(self.bad)

    def build(self) -> dict:
        d, yard = self.d, self.yard
        self.choose()
        for b in D.bases(d):                     # 나가는 길, 여관, 거점, 강화소 차례로 자리를 잡는다
            self.exits(b)
        self.inns()
        for b in D.bases(d):
            self.base(b)
        self.built_inns()
        self.home()
        self.labs()
        ours = list(yard.blocks)
        self.stop()
        start = self.boxes[f"yard {D.bases(d)[0]['id']}"] if D.bases(d) else self.boxes["home"]
        start = (start[0] + start[2]) / 64 - .5, (start[1] + start[3]) / 64 - .5
        self.gates()
        self.stop()
        self.whole = reach_map(self.grid, start, ours)
        if not self.whole:
            raise D.Rejected(["처음 병사가 모이는 자리에 설 수 없습니다. 거점을 넓히세요"])
        self.fields()
        for z in d["zones"]:
            self.zone(z)
        for x in D.lairs(d):
            self.lair(x)
        for r in D.raids(d)["rifts"]:
            p = self.stand(f"raids.rifts {r['id']}", r["at"])
            self.boxes[f"rift {r['id']}"] = mine = self.box(p, 4)
            for key, b in self.boxes.items():
                if key.startswith(("zone", "base")) and b[0] < mine[2] and mine[0] < b[2] and b[1] < mine[3] and mine[1] < b[3]:
                    self.bad.append(f"raids.rifts {r['id']}: 틈이 {key} 의 네모 안에 있습니다. 습격대를 보낼 때 그곳의 적까지 따라 나옵니다. 밖으로 옮기세요")
            sign = self.attempt(f"raids.rifts {r['id']}: 틈의 방(반지름 6.5)에 {r['unit']} 를 세울 땅이 모자랍니다. 더 작은 건물을 고르세요",
                                lambda: yard.near(r["unit"], [s for s in spiral(p, 7) if math.dist(s, p) > 3.5]))
            if sign:
                self.units.append((r["unit"], *sign, KEEP, True))
        middle = self.box(d["zones"][0]["at"], 3)
        self.boxes.update({"lead": middle, "omen": middle})                       # 트리거가 옮기는 자리
        for n, (_, z, t) in enumerate(D.tricks(d), 1):
            if t["kind"] == "strike":
                self.boxes[f"omen {n}"] = self.box(z["at"], t["size"])
        return self.measure(start)

    def measure(self, start) -> dict:
        """걸어갈 수 있나, 문은 막히나, 새는 땅은 없나."""
        d, bad, boxes, grid = self.d, self.bad, self.boxes, self.grid
        full = reach_map(grid, start, self.yard.blocks)
        inside = lambda key, area: any((x, y) in area for x in range(int(boxes[key][0]) // 8 + 1, int(boxes[key][2]) // 8) for y in range(int(boxes[key][1]) // 8 + 1, int(boxes[key][3]) // 8))
        for key in boxes:
            if not key.startswith(("choose", "pad", "gate", "lair")) and not inside(key, full):
                bad.append(f"{key} 자리에 걸어갈 수 없습니다. 둘레의 건물이나 막는 땅을 줄이세요")
        for k, a in boxes.items():               # 구역의 네모 안에서 강화하면 싸우는 중으로 세고 우두머리의 재주도 맞는다
            for z in d["zones"] if k.startswith("lab") else ():
                b = boxes[f"zone {z['id']}"]
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    bad.append(f"{k}: 강화소가 {z['id']} 구역의 네모에 걸칩니다. heroes.smith 를 더 떼세요")
        done, left = set(), [z for z in d["zones"]]
        while left:                              # 열리는 차례대로, 아직 안 열린 구역에 못 가고 열린 구역에는 갈 수 있는지 본다
            blocks = [b for g in D.gates(d) if any(not set(next(z for z in d["zones"] if z["id"] == i)["after"]) <= done for i in g["locks"]) for b in self.shut[g["n"]]]
            area, thin = reach_map(grid, start, self.yard.blocks + blocks), reach_map(grid, start, self.yard.blocks + blocks, 2)
            now = [z for z in left if set(z["after"]) <= done]
            bad += [f"zones {z['id']}: 열린 뒤에도 걸어갈 수 없습니다. 다른 문 너머에 있습니다. after 나 terrain.ways 를 고치세요" for z in now if not inside(f"boss {z['id']}", area)]
            bad += [f"zones {z['id']}: 문이 닫혀 있어도 갈 수 있습니다. 구역 사이를 더 떼거나 길을 옮기세요" for z in left if z not in now and inside(f"boss {z['id']}", thin)]
            done |= {z["id"] for z in now}
            left = [z for z in left if z not in now]
        bad += [f"lairs {x['id']}: 걸어갈 수 없습니다. 땅으로 쳐들어오지 못합니다. terrain.ways 로 구역과 이으세요" for x in D.lairs(d) if not inside(f"lair {x['id']}", full)]
        if inside("choose", full) or any(inside(k, full) for k in boxes if k.startswith("pad")):
            bad.append("choose.at: 고르는 방이 바깥과 이어져 있습니다. 다른 방과 길에서 더 떼세요")
        plan = floor(d)
        near = {(x + i, y + j) for y in range(self.high) for x in range(self.wide) if plan[y][x] for i in range(-5, 6) for j in range(-5, 6)}
        out = {(x // 4, y // 4) for area in (full, self.inner) for x, y in area} - near
        if len(out) > 30:                        # 붓이 번지는 만큼은 봐준다
            bad.append(f"terrain.paint: 방과 길 밖으로 걸어 나갈 수 있는 땅이 {len(out)}칸 있습니다({min(out)} 둘레). where 가 wall 인 무늬의 edge 를 올리거나 빼세요")
        for n, b in enumerate(d["terrain"].get("bars", []), 1):
            spots = [(x, y) for y in range(self.high) for x in range(self.wide) if line_gap(x, y, b["line"]) < b["wide"]]
            if not any(not all(grid[4 * y + j][4 * x + i] for i in range(4) for j in range(4)) for x, y in spots):
                bad.append(f"terrain.bars {n}번째: 가림막이 길에 비켜 사라졌거나 너무 가늘어 안 그려졌습니다. 길에서 떨어뜨리거나 wide 를 올리거나 빼세요")
        for z in d["zones"]:                     # 컴퓨터 부대가 모이는 어귀: 구역 네모 바로 바깥의 길
            b, boss = boxes[f"zone {z['id']}"], boxes[f"boss {z['id']}"]
            c = min((q for q in full if math.dist(q, ((boss[0] + boss[2]) // 16, (boss[1] + boss[3]) // 16)) < 24), key=lambda q: math.dist(q, ((boss[0] + boss[2]) // 16, (boss[1] + boss[3]) // 16)), default=None)
            while c and full[c] and b[0] - 72 <= c[0] * 8 <= b[2] + 72 and b[1] - 72 <= c[1] * 8 <= b[3] + 72:
                c = next(q for q in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)) if full.get(q, 1e9) == full[c] - 1)
            if not c or not full[c]:
                bad.append(f"zones {z['id']}: 구역이 거점과 너무 가까워 컴퓨터 부대가 모일 어귀가 없습니다. 3칸 넘게 떼세요")
                continue
            boxes[f"rally {z['id']}"] = self.clip(c[0] * 8 - 60, c[1] * 8 - 60, c[0] * 8 + 68, c[1] * 8 + 68)
        self.stop()
        walk = [[False] * self.wide for _ in range(self.high)]
        for x, y in full:
            if 0 <= x < self.wide * 4 and 0 <= y < self.high * 4:
                walk[y // 4][x // 4] = True
        busy = set(self.yard.used)
        for k, b in boxes.items():
            if k.startswith(("pad", "inn", "gate", "rally", "boss", "nest", "lab", "rift", "choose", "home", "muster", "yard")):
                busy |= {(x, y) for x in range(int(b[0]) // 32 - 1, int(b[2]) // 32 + 2) for y in range(int(b[1]) // 32 - 1, int(b[3]) // 32 + 2)}
        at = d["choose"]["at"]
        self.units += [("Start Location", *self.px((at[0] + i % 3 - 1, at[1] + i // 3 - 1)), p, False) for i, p in enumerate([*range(1, d["players"] + 1), HELPER, FOE])]
        return {"boxes": boxes, "units": self.units, "ore": self.ore, "walk": walk, "area": full, "busy": busy, "blocks": self.yard.blocks, "start": start,
                "shut": [(min(b[0] for b in v) // 32, min(b[1] for b in v) // 32, max(b[2] for b in v) // 32, max(b[3] for b in v) // 32) for v in self.shut.values()]}


def layout(design, stats, grid, build) -> dict:
    return Layout(design, stats, grid, build).build()


def gate_rows(a, b, ground, line) -> list:
    """길을 가로지르는 줄들, 짧은 것부터: (길이 가로인가, 줄의 x 나 y, 줄의 처음과 끝 타일)."""
    points, found = [], []
    for p, q in zip(line, line[1:]):
        d = math.dist(p, q)
        points += [(p[0] + (q[0] - p[0]) * i / d, p[1] + (q[1] - p[1]) * i / d, abs(q[0] - p[0]) >= abs(q[1] - p[1])) for i in range(int(d))]
    for x, y, flat in points:
        if depth(a, x, y) > -2.5 or depth(b, x, y) > -2.5:
            continue
        x, y = round(x), round(y)
        # 길은 밑그림의 선에서 몇 칸 비켜나기도 한다. 선을 가로지르는 줄에서 이어진 토막마다 후보로 삼는다
        open_ = [n for n in range(-20, 21) if ((x, y + n) in ground or (x + 1, y + n) in ground if flat else (x + n, y) in ground or (x + n, y + 1) in ground)]
        runs = []
        for n in open_:                          # 세 칸 안의 틈은 같은 길의 턱으로 본다
            if runs and n - runs[-1][-1] <= 3:
                runs[-1].append(n)
            else:
                runs.append([n])
        for run in runs:
            if run[0] > -20 and run[-1] < 20 and len(run) <= 18 and min(map(abs, run)) <= 10:
                low = (y if flat else x) + run[0] - 1
                found.append((len(run), flat, x if flat else y, low, low + run[-1] - run[0] + 2))
    return [row[1:] for row in sorted(found)]


# --- 한 번에 놓기 ---

def paste(cli, lines):
    path = cli.path + ".objects"
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"splash-objects 1\n{cli.info()['width']} {cli.info()['height']}\n" + "\n".join(lines) + "\n")
        cli.edit("object", "paste", cli.path, "0", "0", path, "--install", cli.install)
    finally:
        if os.path.exists(path):
            os.unlink(path)


def decorate(cli, design, busy, want):
    """바닥과 같은 갈래의 장식을 흩는다. 걷기를 막지 않는 것만 쓴다."""
    wide, high = design["size"]
    tileset, rng = design["terrain"]["tileset"], random.Random(design["terrain"].get("seed", 1))
    names, safe = scmap.group_terrain_name(tileset), scmap.doodad_walk_table(tileset)
    rows, kinds = cli.tiles(0, 0, wide, high), {}
    for d in cli.doodad_catalogue():
        if safe.get(d["id"], {}).get("walk") and safe[d["id"]].get("tiles", 0) > 0 and d["h"] <= 3:
            kinds.setdefault(d["kind"], []).append(d)
    taken, out, area = set(busy), [], 0
    cells = [(x, y) for y in range(3, high - 3) for x in range(3, wide - 3)]
    rng.shuffle(cells)
    for x, y in cells:
        kind = names.get(rows[y][x] >> 4)
        if not kinds.get(kind):
            continue
        d = rng.choice(kinds[kind])
        under = [(x + i, y + j) for j in range(d["h"]) for i in range(d["w"])]
        if any(c in taken or c[0] >= wide or c[1] >= high or names.get(rows[c[1]][c[0]] >> 4) != kind for c in under):
            continue
        taken |= set(under)
        out.append(f"doodad {(2 * x + d['w']) * 16} {(2 * y + d['h']) * 16} {d['id']} 11 1")
        area += len(under)
        if area >= want:
            break
    if out:
        paste(cli, out)
        cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    return len(out)


def looks(design, cli, area, busy, notes) -> list:
    """텅 빈 벌판은 거르고, 지형 종류와 걷는 땅의 넓이는 알리기만 한다."""
    wide, high = design["size"]
    names = scmap.group_terrain_name(design["terrain"]["tileset"])
    kind = [[names.get(v >> 4) for v in row] for row in cli.tiles(0, 0, wide, high)]
    count = {}
    for row in kind:
        for k in row:
            count[k] = count.get(k, 0) + 1
    if len([k for k, n in count.items() if k and n >= wide * high * .015]) < 3:
        notes.append("terrain.paint: 눈에 띄는 바닥이 두 가지뿐입니다(" + ", ".join(f"{k} {n * 100 / (wide * high):.1f}%" for k, n in sorted(count.items(), key=lambda x: -x[1]) if k) + ")")
    walked = {(x // 4, y // 4) for x, y in area}
    if len(walked) < .15 * wide * high:
        notes.append(f"size: 걸어 다닐 땅이 맵의 {len(walked) * 100 // (wide * high)}% 뿐입니다. 맵을 줄이는 편이 낫습니다")
    far, line = {}, deque()
    for y in range(high):
        for x in range(wide):
            if (x, y) in busy or any(0 <= y + j < high and 0 <= x + i < wide and kind[y + j][x + i] != kind[y][x] for i, j in ((1, 0), (0, 1), (-1, 0), (0, -1))):
                far[x, y] = 0
                line.append((x, y))
    while line:
        x, y = line.popleft()
        for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= c[0] < wide and 0 <= c[1] < high and c not in far:
                far[c] = far[x, y] + 1
                line.append(c)
    worst = max(((far.get(c, 0), c) for c in walked), default=(0, None))
    if worst[0] > 11 and "terrain" not in design.get("bend", {}):
        return [f"terrain.paint: {worst[1]} 둘레가 텅 빈 벌판입니다(볼거리까지 {worst[0]}칸). 무늬나 가림막을 더하세요. 사용자가 벌판을 바랐으면 그 말을 bend.terrain 에 적으세요"]
    return []
