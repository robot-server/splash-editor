"""자리와 땅. 설계의 방(마을·야영지·구역·고르는 방)을 길로 이어 바닥을 만들고, 건물과 로케이션을 놓는다.

바탕은 막는 땅이고 방과 길만 파낸다. 그래서 문을 닫으면 다음 구역으로 새는 길이 없다. 좌표는 모두 타일이다.
"""
from __future__ import annotations

import math
import os
import random
from collections import deque

import design as D

BODY = 5                      # 길을 잴 때의 몸집(8픽셀 칸). 울트라가 지나갈 만큼
KEEP, HELPER, FOE = 12, 7, 8


# --- 그리기 ---

def wobble(seed, low=.12, high=.42):
    rng = random.Random(seed)
    waves = [(rng.uniform(low, high), rng.uniform(low, high) * rng.choice((1, -1)), rng.uniform(0, 6.3)) for _ in range(6)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 6


def radii(room):
    r = room["radius"]
    return (r, r) if isinstance(r, (int, float)) else tuple(r)


def rooms(design) -> dict:
    out = {"choose": design["choose"], "town": design["town"], "camp": design["camp"], "rift": {"at": design["raids"]["from"], "radius": 6.5}}
    out.update({f"zone {k}": z for k, z in enumerate(design["zones"], 1)})
    return out


def links(design) -> dict:
    """이어야 할 두 방과 길의 점들. 휘는 곳은 terrain.roads 에 {"town-zone 1": [[x, y]]} 처럼 적는다."""
    way, n = design["terrain"].get("roads", {}), len(design["zones"])
    pairs = [("town", "zone 1"), ("camp", "zone 1"), ("town", "camp"), ("rift", "zone 1")] + [(f"zone {k}", f"zone {k + 1}") for k in range(1, n)]
    all_ = rooms(design)
    out = {}
    for a, b in pairs:
        key = f"{a}-{b}"
        if key == "town-camp" and way.get(key) is False:
            continue
        line = [tuple(all_[a]["at"]), *map(tuple, way.get(key, [])), tuple(all_[b]["at"])]
        out[key] = bent(line, design["terrain"].get("bend", 2.5), f"{key} {design['terrain'].get('seed', 1)}")
    return out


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


def depth(room, x, y):
    (cx, cy), (rx, ry) = room["at"], radii(room)
    return (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry)


def floor(design) -> list:
    """걸을 땅의 밑그림: [y][x] -> 방 이름, "road", None."""
    (wide, high), ground = design["size"], design["terrain"]
    wave, rough = wobble(ground.get("seed", 1)), ground.get("rough", 1.6)
    all_, ways = rooms(design), links(design)
    width = ground.get("road", 3.2)
    out = [[None] * wide for _ in range(high)]
    bars = ground.get("bars", [])
    for y in range(3, high - 3):
        for x in range(3, wide - 3):
            w = wave(x, y) * rough
            name = next((n for n, r in all_.items() if depth(r, x, y) + (w if n != "choose" else 0) > 0), None)
            if not name and any(line_gap(x, y, line) < width + .55 * w for line in ways.values()):
                name = "road"
            # 구역 안의 가림막. 길과 방 가운데는 비킨다
            if name and any(line_gap(x, y, b["line"]) < b["wide"] for b in bars) \
                    and not any(line_gap(x, y, line) < width + 1.5 for line in ways.values()):
                name = None
            out[y][x] = name
    return out


# 둘레에 턱이 생겨 걸어 들어가지 못하는 바닥(칠해 보고 쟀다). 구역 안에서 엄폐물이 된다
BLOCKS = {"Ice", "Outpost", "Compound", "Sandy Sunken Pit", "Raised Jungle", "Temple", "Sunken Ground", "Basilica", "Structure", "Water", "Tar", "Magma"}


def draw(cli, design):
    ground, plan = design["terrain"], floor(design)
    ways, clear = list(links(design).values()), ground.get("road", 3.2) + 1.5
    types = cli.terrain_types()
    paints = [ground["ground"], *[p["paint"] for p in ground.get("paint", [])]]
    for name in [ground["base"], *paints]:
        if name not in types:
            raise ValueError(f"terrain: 이 타일셋에 없는 지형입니다: {name}. 쓸 수 있는 것: {', '.join(types)}")
    spot = lambda cells, name: cli.isom_batch([(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                                               if x % 2 == 0 and (x // 2 + y) % 2 == 0])
    wide, high = design["size"]
    n = ground.get("inset", 0)                    # 물가처럼 붓이 바깥으로 번지는 바탕에서는 그만큼 안쪽만 칠한다
    ring = [(i, j) for i in (-n, 0, n) for j in (-n, 0, n)]
    spot([(x, y) for y in range(high) for x in range(wide)
          if all(0 <= y + j < high and 0 <= x + i < wide and plan[y + j][x + i] for i, j in ring)], ground["ground"])
    n_in = n
    for n, lay in enumerate(ground.get("paint", [])):
        wave = wobble(ground.get("seed", 1) * 31 + n, *lay.get("grain", (.12, .42)))
        where, edge = lay.get("where", ["all"]), lay.get("edge", 2) + n_in
        if "wall" in where and not ground["base"].startswith("High"):
            edge = max(edge, 7)                  # 물이나 용암 위에 땅을 칠하면 둘레에 걸을 수 있는 턱이 생겨 방과 이어진다
        cells = []
        for y in range(3, high - 3):
            for x in range(3, wide - 3):
                here = plan[y][x]
                on_wall = "wall" in where
                if on_wall != (here is None) or not on_wall and "all" not in where and here not in where:
                    continue
                if not on_wall and (lay["paint"] in BLOCKS or lay["paint"].startswith("High")) \
                        and (not (here or "").startswith("zone") or any(line_gap(x, y, line) < clear for line in ways)):
                    continue                     # 막는 무늬는 구역 안에서 길을 비켜 칠한다
                if wave(x, y) <= .62 * (1 - 2 * lay.get("patches", .5)):
                    continue
                around = [plan[y + j][x + i] if 0 <= y + j < high and 0 <= x + i < wide else None
                          for i, j in ((edge, 0), (-edge, 0), (0, edge), (0, -edge), (edge, edge), (-edge, -edge), (edge, -edge), (-edge, edge))]
                if all((a is None) == on_wall for a in around):
                    cells.append((x, y))
        spot(cells, lay["paint"])


# --- 재기 ---

def build_grid(cli, tileset, size):
    """타일마다 지을 수 있으면 높이, 아니면 None."""
    import scmap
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

def layout(design, stats, grid, build) -> dict:
    """설계의 자리를 실제 땅에 놓는다. 못 놓거나 못 가는 자리는 모두 모아 알린다."""
    (wide, high), bad, units, boxes = design["size"], [], [], {}
    # 절벽 위도 평평하고 지을 수 있는 땅이다. 마을에서 걸어서 닿는 땅에만 짓는다
    dry = {(x // 4, y // 4) for x, y in reach_map(grid, design["town"]["at"], (), 2)}
    build = [[v if (x, y) in dry else None for x, v in enumerate(row)] for y, row in enumerate(build)]
    yard, zones = Yard(build, stats), design["zones"]
    town, camp, ways = design["town"], design["camp"], links(design)
    rng = random.Random(design["terrain"].get("seed", 1))
    px = lambda t: (int(t[0] * 32 + 16), int(t[1] * 32 + 16))

    def box(at, w, h=None):
        (x, y), h = px(at), h or w
        return tuple(int(v) for v in (max(0, x - w * 16), max(0, y - h * 16), min(wide * 32, x + w * 16), min(high * 32, y + h * 16)))

    def attempt(what, make):
        try:
            return make()
        except ValueError as e:
            bad.append(f"{what}: {e}")

    def toward(a, line, far):
        """a 에서 길을 따라 far 칸 나간 자리."""
        line = line if line[0] == tuple(a) else line[::-1]
        for p, q in zip(line, line[1:]):
            d = math.dist(p, q)
            if far <= d:
                return p[0] + (q[0] - p[0]) * far / d, p[1] + (q[1] - p[1]) * far / d
            far -= d
        return line[-1]

    # 고르는 방: 비콘을 둥글게 두고 안쪽에서 시작한다
    room = design["choose"]
    (cx, cy), (rx, ry) = room["at"], radii(room)
    boxes["choose"] = box(room["at"], 3)
    picks = [(f"pad {c['id']}", c["unit"]) for c in design["heroes"]["classes"]]
    picks += [("pad town", town["leader"]["unit"]), ("pad camp", camp["chief"]["unit"])]
    inner = reach_map(grid, room["at"], (), 3)
    stands = lambda x, y, w, h: all((4 * x + i, 4 * y + j) in inner for i in range(-2 * w + 2, 2 * w + 2) for j in range(-2 * h + 2, 2 * h + 2))
    for n, (key, unit) in enumerate(picks):
        a = -math.pi / 2 + 2 * math.pi * (n + .5) / len(picks)
        # 벽에 걸리지 않는 가장 바깥 자리. 절벽은 밑그림보다 안쪽까지 들어온다
        spot = next(((x, y) for k in range(0, 7) for x, y in [(round(cx + (rx - 3.4 - k * .6) * math.cos(a)), round(cy + (ry - 3 - k * .4) * math.sin(a)))]
                     if stands(x, y, 3, 2)), None)
        if not spot:
            bad.append(f"choose.radius: 고르는 방이 좁아 {key} 비콘에 걸어갈 수 없습니다. 반지름을 1~2 키우세요")
            continue
        boxes[key] = box(spot, 3, 2)
        units.append((D.BEACON, *px(spot), KEEP, False))
        side = (spot[0] + (2.2 if math.cos(a) > 0 else -2.2), spot[1]) if stands(spot[0] + (2 if math.cos(a) > 0 else -2), spot[1], 1, 1) else (spot[0], spot[1] + (-1.6 if math.sin(a) < 0 else 1.6))
        units.append((unit, *px(side), KEEP, True))
    pads = [b for key, b in boxes.items() if key.startswith("pad")]
    if any(p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3] for i, p in enumerate(pads) for q in pads[i + 1:]) \
            or any(p[0] < boxes["choose"][2] and boxes["choose"][0] < p[2] and p[1] < boxes["choose"][3] and boxes["choose"][1] < p[3] for p in pads):
        bad.append("choose.radius: 비콘이 서로 붙거나 시작하는 자리와 겹칩니다. 반지름을 1~2 키우세요")

    # 마을: 회관, 자원, 여관, 강화소, 뽑는 건물
    kit = D.TOWNS[town["kit"]]
    at, r = tuple(town["at"]), min(radii(town))
    way = ways["town-zone 1"]
    out_dir = toward(at, way, 4)
    yard_at = toward(at, way, r * .62)
    for p in (yard_at,):
        yard.reserve(p[0] - 2, p[1] - 2, 5, 5)
    for far in range(3, int(r) + 2):                 # 나가는 길에는 건물을 두지 않는다
        for line in (way, ways.get("town-camp", way)):
            p = toward(at, line, far)
            yard.reserve(p[0] - 1, p[1] - 1, 3, 3)
    hall = attempt("town.at", lambda: yard.near(kit["hall"], spiral(at, 3)))
    if hall:
        units.append((kit["hall"], *hall, HELPER, False))
        hx, hy = hall[0] / 32, hall[1] / 32
        yard.reserve(hx - 2, hy + 2, 5, 3)
        boxes["hall"] = box((hx - .5, hy + 2.5), 5, 3)
        side = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}[town["mine"]]
        count, half = town["patches"], town["patches"] // 2
        spots = []
        for n in range(count):
            if side[0]:
                row = n - count / 2
                spots.append((hx + side[0] * (6 + (1 if abs(row + .5) > half * .5 else 2)) + (0 if side[0] < 0 else 0), hy + row))
            else:
                row, col = divmod(n, half + count % 2)
                spots.append((hx + (col - half / 2) * 2 + 1, hy + side[1] * (5.5 + row)))
        for n, (x, y) in enumerate(spots):
            def ore(x=x, y=y):
                return yard.near("Mineral Field (Type 1)", spiral((x, y), 2), 0)
            put = attempt(f"town.patches {n + 1}번째 미네랄", ore)
            if put:
                units.append(("Mineral Field (Type 1)", *put, KEEP, False))
                yard.reserve(put[0] / 32 - 1 - 2 * side[0], put[1] / 32 - 1 - 2 * side[1], 2, 1)
        if town["gas_income"]:
            x, y = (hx + side[0] * 1, hy - 7) if side[0] else (hx - 8, hy + side[1] * 2)
            put = attempt("town 가스", lambda: yard.near("Vespene Geyser", spiral((x, y), 5)))
            if put:
                units.append(("Vespene Geyser", *put, KEEP, False))
        for n in range(town["workers"]):
            a = 2 * math.pi * n / town["workers"]
            units.append((kit["worker"], int(hall[0] + side[0] * 100 + 26 * math.cos(a) * 2), int(hall[1] + 100 * (side[1] or .2) + 26 * math.sin(a)), HELPER, False))

    def inn(key, home, line, owner):
        def make():
            spec = design["inns"][key]
            p = yard.near(spec["unit"], spiral(spec.get("at") or toward(home, line, 7), 8))
            units.append((spec["unit"], *p, owner, True))
            boxes[f"inn {key}"] = (p[0] - 112, p[1] - 96, p[0] + 112, p[1] + 128)
            yard.reserve(p[0] // 32 - 3, p[1] // 32 + 1, 7, 2)
        attempt(f"inns.{key}", make)

    inn("town", at, [at, (2 * at[0] - out_dir[0], 2 * at[1] - out_dir[1])], KEEP)

    def houses(rows, home, limit, what, owner=HELPER, face=None):
        """[[건물, 개수]] 를 가까운 데부터 흩어 놓는다. 전기가 드는 건물은 파일런 둘레에 둔다."""
        pylons = []
        for name, count in sorted(rows, key=lambda x: x[0] != "Protoss Pylon"):
            for _ in range(count):
                def make(name=name):
                    spots = spiral(face or home, limit, rng, 6)
                    if name in POWERED:
                        spots = [s for s in spots if any(abs(s[0] - p[0]) <= 5 and abs(s[1] - p[1]) <= 3 for p in pylons)]
                    x, y = yard.near(name, spots)
                    if name == "Protoss Pylon":
                        pylons.append((x // 32, y // 32))
                    units.append((name, x, y, owner, False))
                    return x, y
                attempt(what, make)

    # 강화소는 마을 안쪽에 둔다
    for n, c in enumerate(design["heroes"]["classes"]):
        names, spread = D.labs_of(stats, c), len(design["heroes"]["classes"])
        def lab(c=c, n=n, names=names):
            a = math.atan2(at[1] - out_dir[1], at[0] - out_dir[0]) + (n - (spread - 1) / 2) * 2.0 * math.pi / (spread + 1.2)
            away = lambda s: math.dist(s, (sum(boxes["inn town"][::2]) / 64, sum(boxes["inn town"][1::2]) / 64)) > 7      # 강화하면서 낫지 않게
            want = c.get("lab") or (at[0] + .66 * r * math.cos(a), at[1] + .66 * r * math.sin(a))
            put = [(u, *yard.near(u, [s for s in spiral(want, 11) if away(s)])) for u in names]
            if any(u in POWERED for u in names):
                p = put[0]
                around = [s for s in spiral((p[1] / 32, p[2] / 32), 5) if abs(s[0] - p[1] / 32) <= 5 and abs(s[1] - p[2] / 32) <= 3]
                put.append(("Protoss Pylon", *yard.near("Protoss Pylon", around)))
            for k, (u, x, y) in enumerate(put):
                units.append((u, x, y, HELPER, True))
            x, y = put[0][1:]
            # 파일런은 주인이 같아야 전기를 준다. 강화소와 함께 넘어가게 같은 상자에 넣는다
            boxes[f"lab {c['id']}"] = (min([x - 80] + [q[1] - 8 for q in put]), min([y - 64] + [q[2] - 8 for q in put]),
                                       max([x + 80] + [q[1] + 8 for q in put]), max([y + 112] + [q[2] + 8 for q in put]))
            yard.reserve(x // 32 - 2, y // 32 + 1, 5, 2)
        attempt(f"heroes.classes {c['id']} 의 강화소", lab)
    houses(town["start"], at, int(r) + 1, "town.start")
    if town.get("bunker"):
        for n in range(town["bunker"]):
            gate = toward(at, way, r * .9)
            attempt("town.bunker", lambda: units.append((kit["guard"], *yard.near(kit["guard"], spiral(gate, 7)), HELPER, False)))
    boxes["town"] = box(at, 2 * radii(town)[0] + 4, 2 * radii(town)[1] + 4)
    boxes["yard"] = box(yard_at, 4)
    n = 0
    for unit, count in town["guards"].items():
        for _ in range(count):
            units.append((unit, px(yard_at)[0] + (n % 4 - 2) * 36, px(yard_at)[1] + (n // 4 - 1) * 36, HELPER, False))
            n += 1

    # 야영지
    home, cr = tuple(camp["at"]), min(radii(camp))
    line = ways["camp-zone 1"]
    yard.reserve(home[0] - 2, home[1] - 2, 5, 5)
    boxes["tent"] = box(home, 4)
    for far in range(2, int(cr) + 2):
        for l in (line, ways.get("town-camp", line)):
            p = toward(home, l, far)
            yard.reserve(p[0] - 1, p[1] - 1, 3, 3)
    inn("camp", home, line, KEEP)
    ground_houses = [x for x in camp["start"] if x[0] != "Zerg Overlord"]
    houses(ground_houses, home, int(cr) + 1, "camp.start")
    for name, count in camp["start"]:
        if name == "Zerg Overlord":
            for i in range(count):
                a = 2 * math.pi * i / count
                units.append((name, int(px(home)[0] + 150 * math.cos(a)), int(px(home)[1] + 120 * math.sin(a)), HELPER, False))
    boxes["camp"] = box(home, 2 * radii(camp)[0] + 4, 2 * radii(camp)[1] + 4)
    n = 0
    for unit, count in camp["guards"].items():
        for _ in range(count):
            units.append((unit, px(home)[0] + (n % 4 - 2) * 34, px(home)[1] + (n // 4 - 1) * 34, HELPER, False))
            n += 1
    ours = list(yard.blocks)
    if bad:
        raise D.Rejected(bad)

    # 대행 부대가 나오는 자리. 지키는 병사까지 데려가지 않게 터 가장자리에 따로 둔다
    boxes["muster town"] = box(toward(at, way, r + 1), 4)
    boxes["muster camp"] = box(toward(home, line, cr + 1), 4)

    # 문: 두 구역 사이의 좁은 길을 통째로 막는다
    gates, start = {}, (px(yard_at)[0] / 32, px(yard_at)[1] / 32)
    # 절벽 위도 걸을 수 있는 칸이라, 마을에서 정말 닿는 칸만 길로 본다
    ground = {(x // 4, y // 4) for x, y in reach_map(grid, start, (), 2)}
    for k, z in enumerate(zones[:-1], 1):
        name = z["gate"]["unit"]
        cells = None
        for row in gate_cells(design, ground, k, ways[f"zone {k}-zone {k + 1}"])[:12]:      # 좁은 자리부터, 정말 막히는 첫 자리
            shut = reach_map(grid, z["at"], [(x * 32, y * 32, x * 32 + 64, y * 32 + 64) for x, y in row], 2)
            bx, by = zones[k]["at"]
            if shut and not any((int(bx * 4) + i, int(by * 4) + j) in shut for i in range(-20, 21, 2) for j in range(-20, 21, 2)):
                cells = row
                break
        if not cells:
            bad.append(f"zones {z['id']}.gate: 두 구역 사이에 문을 둘 좁은 길이 없습니다. 두 구역을 6칸 넘게 떼세요")
            continue
        gates[k] = [(x * 32, y * 32, x * 32 + 64, y * 32 + 64) for x, y in cells]
        units += [(name, x * 32 + 32, y * 32 + 32, FOE, True) for x, y in cells]
        boxes[f"gate {k}"] = (min(c[0] for c in cells) * 32 - 16, min(c[1] for c in cells) * 32 - 16,
                              max(c[0] for c in cells) * 32 + 80, max(c[1] for c in cells) * 32 + 80)
        yard.reserve(min(c[0] for c in cells) - 1, min(c[1] for c in cells) - 1, max(c[0] for c in cells) - min(c[0] for c in cells) + 4,
                     max(c[1] for c in cells) - min(c[1] for c in cells) + 4)
    if bad:
        raise D.Rejected(bad)

    # 구역: 적이 나오는 자리를 비워 두고 건물을 흩는다
    whole = reach_map(grid, start, ours)
    if not whole:
        raise D.Rejected(["town.at: 병사가 모이는 자리에 설 수 없습니다. 마을을 넓히세요"])
    nearest = lambda want, limit=6: min((c for c in whole if math.dist(c, (want[0] * 4 + 2, want[1] * 4 + 2)) < limit * 4),
                                        key=lambda c: math.dist(c, (want[0] * 4 + 2, want[1] * 4 + 2)), default=None)

    def stand(what, want, limit=6):
        c = nearest(want, limit)
        if not c:
            bad.append(f"{what}: {[round(v) for v in want]} 둘레에 마을에서 걸어갈 수 있는 땅이 없습니다. 길이 끊겼는지 렌더로 보세요")
            return want
        return c[0] / 4 - .375, c[1] / 4 - .375

    for k, z in enumerate(zones, 1):
        zx, zy = radii(z)
        boxes[f"zone {k}"] = box(z["at"], 2 * zx + 1, 2 * zy + 1)
        spot = stand(f"zones {z['id']}.boss", z["boss"].get("at") or z["at"])
        boxes[f"boss {k}"] = box(spot, 4)
        yard.reserve(spot[0] - 2, spot[1] - 2, 5, 5)
        units.append((z["boss"]["unit"], *px(spot), FOE, False))
        nests = []
        for n in range(z["spawns"] if isinstance(z["spawns"], int) else len(z["spawns"])):
            a = 2 * math.pi * n / (z["spawns"] if isinstance(z["spawns"], int) else 1) + k
            want = z["spawns"][n] if not isinstance(z["spawns"], int) else (z["at"][0] + .6 * zx * math.cos(a), z["at"][1] + .6 * zy * math.sin(a))
            p = stand(f"zones {z['id']}.spawns {n + 1}", want, 7)
            boxes[f"nest {k} {n + 1}"] = box(p, 4)
            yard.reserve(p[0] - 2, p[1] - 2, 5, 5)
            nests.append(p)
        for link in [l for key, l in ways.items() if f"zone {k}" in key.split("-")]:      # 지나갈 길은 비운다
            for far in range(2, int(max(zx, zy)) + 2):
                p = toward(z["at"], link, far)
                yard.reserve(p[0] - 1, p[1] - 1, 3, 3)
        for name, count, *where in z["buildings"]:
            for _ in range(count):
                spots = spiral(where[0], 5, rng, 2) if where else spiral(z["at"], int(min(zx, zy)), rng)
                put = attempt(f"zones {z['id']}.buildings", lambda: yard.near(name, spots))
                if put:
                    units.append((name, *put, FOE, False))
        for n, (foe, count) in enumerate(z["guards"].items()):
            for i in range(count):
                p = nests[(n + i) % len(nests)] if n % 2 else spot
                a = 2 * math.pi * i / count + n
                gx, gy = px(p)[0] + 64 * math.cos(a), px(p)[1] + 64 * math.sin(a)
                if (int(gx) // 8, int(gy) // 8) not in whole:      # 벽이나 물에 걸리면 가장 가까운 설 땅으로
                    c = nearest((gx / 32 - .5, gy / 32 - .5)) or (int(p[0] * 4), int(p[1] * 4))
                    gx, gy = c[0] * 8 + 4, c[1] * 8 + 4
                units.append((design["foes"][foe]["unit"], int(gx), int(gy), FOE, False))
    boxes["lead"] = box(zones[0]["at"], 3)          # 사람을 따라다니는 자리
    rift = stand("raids.from", design["raids"]["from"])
    boxes["rift"] = box(rift, 4)
    for key, b in boxes.items():
        r = boxes["rift"]
        if (key.startswith("zone") or key in ("town", "camp")) and b[0] < r[2] and r[0] < b[2] and b[1] < r[3] and r[1] < b[3]:
            bad.append(f"raids.from: 틈이 {key} 안에 있습니다. 습격대를 보낼 때 그곳의 적까지 따라 나옵니다. 상자 밖으로 옮기세요")
    sign = attempt("raids.rift: 틈의 방(반지름 6.5)에 세울 땅이 모자랍니다. road 에 칠한 못 짓는 바닥이 여기까지 덮었는지 보거나 더 작은 것을 고르세요",
                   lambda: yard.near(design["raids"]["rift"], [s for s in spiral(rift, 7) if math.dist(s, rift) > 4]))
    if sign:
        units.append((design["raids"]["rift"], *sign, KEEP, True))

    # 걸어갈 수 있나: 문이 닫혔을 때와 열렸을 때
    full = reach_map(grid, start, yard.blocks)
    walk = [[False] * wide for _ in range(high)]
    for x, y in full:
        if 0 <= x < wide * 4 and 0 <= y < high * 4:
            walk[y // 4][x // 4] = True
    inside = lambda key, area: any((x, y) in area for x in range(int(boxes[key][0]) // 8 + 1, int(boxes[key][2]) // 8) for y in range(int(boxes[key][1]) // 8 + 1, int(boxes[key][3]) // 8))
    for key in boxes:
        if not key.startswith(("choose", "pad", "gate")) and not inside(key, full):
            bad.append(f"{key} 자리에 마을에서 걸어갈 수 없습니다. 둘레의 건물이나 막는 땅을 줄이세요")
    for k in gates:
        shut = reach_map(grid, start, yard.blocks + [b for j in gates if j >= k for b in gates[j]], 2)      # 작은 유닛도 못 새야 한다
        if inside(f"boss {k + 1}", shut):
            bad.append(f"zones {zones[k - 1]['id']}.gate: 문이 닫혀 있어도 다음 구역으로 갈 수 있습니다. 구역 사이를 6칸 넘게 떼거나 길을 옮기세요")
        if not inside(f"boss {k}", reach_map(grid, start, yard.blocks + [b for j in gates if j >= k for b in gates[j]])):
            bad.append(f"zones {zones[k - 1]['id']}: 문에 막혀 우두머리에게 갈 수 없습니다. 길을 옮기세요")
    if any(v for key in boxes if key.startswith("pad") for v in [inside(key, full)]) or inside("choose", full):
        bad.append("choose.at: 고르는 방이 바깥과 이어져 있습니다. 다른 방과 길에서 5칸 넘게 떼세요")

    # 밑그림 밖으로 새어 나가는 땅. 바탕에 칠한 무늬가 방과 이어지면 생긴다
    plan_ = floor(design)
    near = {(x + i, y + j) for y in range(high) for x in range(wide) if plan_[y][x] for i in range(-5, 6) for j in range(-5, 6)}
    out_ = {(x // 4, y // 4) for area in (full, inner) for x, y in area} - near
    if len(out_) > 30:                           # 붓이 번지는 만큼은 봐준다
        bad.append(f"terrain.paint: 방과 길 밖으로 걸어 나갈 수 있는 땅이 {len(out_)}칸 있습니다({min(out_)} 둘레). where 가 wall 인 무늬의 edge 를 올리거나 빼세요")
    for n, b in enumerate(design["terrain"].get("bars", []), 1):
        spots = [(x, y) for y in range(high) for x in range(wide) if line_gap(x, y, b["line"]) < b["wide"]]
        if not any(0 <= 4 * y + 1 < len(grid) and not all(grid[4 * y + j][4 * x + i] for i in range(4) for j in range(4)) for x, y in spots):
            bad.append(f"terrain.bars {n}번째: 가림막이 길에 비켜 사라졌거나 너무 가늘어 안 그려졌습니다. 길에서 떨어뜨리거나 wide 를 올리거나 빼세요")

    # 대행 부대가 모이는 어귀: 구역 상자 바로 바깥의 길
    for k in range(1, len(zones) + 1):
        far = {c: d for c, d in full.items()}
        b, c = boxes[f"zone {k}"], ((boxes[f"boss {k}"][0] + boxes[f"boss {k}"][2]) // 16, (boxes[f"boss {k}"][1] + boxes[f"boss {k}"][3]) // 16)
        c = min((q for q in full if math.dist(q, c) < 24), key=lambda q: math.dist(q, c), default=None)
        while c and far[c]:
            if not (b[0] - 72 <= c[0] * 8 <= b[2] + 72 and b[1] - 72 <= c[1] * 8 <= b[3] + 72):
                break
            c = next(q for q in ((c[0] + 1, c[1]), (c[0] - 1, c[1]), (c[0], c[1] + 1), (c[0], c[1] - 1)) if far.get(q, 1e9) == far[c] - 1)
        if not c or not far[c]:
            bad.append(f"zones {zones[k - 1]['id']}: 구역이 마을과 너무 가까워 대행 부대가 모일 어귀가 없습니다. 더 떼어 놓으세요")
            continue
        boxes[f"rally {k}"] = (c[0] * 8 - 60, c[1] * 8 - 60, c[0] * 8 + 68, c[1] * 8 + 68)
    if bad:
        raise D.Rejected(bad)
    pads = {b for key, b in boxes.items() if key.startswith("pad")}
    busy = set(yard.used)
    for b in list(pads) + [boxes[k] for k in boxes if k.startswith(("inn", "gate", "rally", "boss", "nest", "lab", "rift", "choose"))]:
        busy |= {(x, y) for x in range(int(b[0]) // 32 - 1, int(b[2]) // 32 + 2) for y in range(int(b[1]) // 32 - 1, int(b[3]) // 32 + 2)}
    first = tuple(room["at"])
    units += [("Start Location", *px((first[0] + i % 3 - 1, first[1] + i // 3 - 1)), p, False) for i, p in enumerate([*range(1, design["players"] + 1), HELPER, FOE])]
    return {"boxes": boxes, "units": units, "walk": walk, "area": full, "busy": busy, "blocks": yard.blocks, "start": start}


def gate_cells(design, ground, k, line):
    """두 구역 사이에서 길이 가장 좁은 자리를 두 칸 두께로 막는 2x2 건물 자리들."""
    a, b = design["zones"][k - 1], design["zones"][k]
    points = []
    for p, q in zip(line, line[1:]):
        d = math.dist(p, q)
        for i in range(int(d)):
            points.append((p[0] + (q[0] - p[0]) * i / d, p[1] + (q[1] - p[1]) * i / d, abs(q[0] - p[0]) >= abs(q[1] - p[1])))
    walks = lambda x, y: (x, y) in ground
    want = design["zones"][k - 1]["gate"].get("at")
    found = []
    for x, y, flat_way in points:
        if depth(a, x, y) > -2.5 or depth(b, x, y) > -2.5:
            continue
        x, y = round(x), round(y)
        # 길은 밑그림의 선에서 몇 칸 비켜나기도 한다. 선을 가로지르는 줄에서 이어진 토막마다 후보로 삼는다
        at = lambda n: (x, y + n) if flat_way else (x + n, y)
        more = lambda n: (x + 1, y + n) if flat_way else (x + n, y + 1)
        open_ = [n for n in range(-20, 21) if walks(*at(n)) or walks(*more(n))]
        runs = []
        for n in open_:                          # 세 칸 안의 틈은 같은 길의 턱으로 본다
            if runs and n - runs[-1][-1] <= 3:
                runs[-1].append(n)
            else:
                runs.append([n])
        for run in runs:
            if run[0] == -20 or run[-1] == 20 or len(run) > 18 or min(map(abs, run)) > 10:
                continue
            low = (y if flat_way else x) + run[0] - 1
            top = (y if flat_way else x) + run[-1] + 1
            cells = [(x, v) if flat_way else (v, y) for v in range(low, top + 1, 2)]
            found.append((len(cells) + (math.dist((x, y), want) if want else 0), cells))
    return [cells for _, cells in sorted(found)]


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
    import scmap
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


def looks(design, cli, area, busy):
    """빈 벌판뿐이거나 한 가지 바닥뿐인 지형을 거른다."""
    import scmap
    wide, high = design["size"]
    names = scmap.group_terrain_name(design["terrain"]["tileset"])
    kind = [[names.get(v >> 4) for v in row] for row in cli.tiles(0, 0, wide, high)]
    count, bad = {}, []
    for row in kind:
        for k in row:
            count[k] = count.get(k, 0) + 1
    real = [k for k, n in count.items() if k and n >= wide * high * .015]
    if len(real) < 4:
        few = ", ".join(f"{k} {n * 100 / (wide * high):.1f}%" for k, n in sorted(count.items(), key=lambda x: -x[1]) if k)
        bad.append(f"terrain.paint: 맵의 1.5% 를 넘는 지형이 {len(real)}가지뿐입니다({few}). 4가지 이상이 되게 patches 를 올리거나 무늬를 더하고, 막는 땅에도 칠하세요(where: wall)")
    walked = {(x // 4, y // 4) for x, y in area}
    if not .22 <= len(walked) / (wide * high) <= .8:
        bad.append(f"terrain: 걸어 다닐 땅이 {len(walked) * 100 // (wide * high)}% 입니다. 22~80% 로 맞추세요")
    far, line = [[None] * wide for _ in range(high)], deque()
    for y in range(high):
        for x in range(wide):
            if (x, y) in busy or any(0 <= y + j < high and 0 <= x + i < wide and kind[y + j][x + i] != kind[y][x] for i, j in ((1, 0), (0, 1), (-1, 0), (0, -1))):
                far[y][x] = 0
                line.append((x, y))
    while line:
        x, y = line.popleft()
        for i, j in ((1, 0), (0, 1), (-1, 0), (0, -1)):
            if 0 <= y + j < high and 0 <= x + i < wide and far[y + j][x + i] is None:
                far[y + j][x + i] = far[y][x] + 1
                line.append((x + i, y + j))
    worst = max((far[y][x] or 0, (x, y)) for x, y in walked) if walked else (0, None)
    if worst[0] > 11:
        bad.append(f"terrain.paint: {worst[1]} 둘레가 빈 벌판입니다(볼거리까지 {worst[0]}칸). 무늬를 더하세요")
    return bad
