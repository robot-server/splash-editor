"""지형과 자리: 설계의 도형 목록으로 땅을 칠하고, 건물과 길이 맞는지 잰다. 좌표는 모두 타일이다.

어떤 모양을 그릴지는 설계가 정한다. 여기에는 그리는 법과 재는 법만 있다.
"""
from __future__ import annotations

import math
import os
import random
from collections import deque


# --- 칠하기 ---

def line_gap(x, y, line):
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def wobble(seed, low=.12, high=.42):
    rng = random.Random(seed)
    waves = [(rng.uniform(low, high), rng.uniform(low, high) * rng.choice((1, -1)), rng.uniform(0, 6.3)) for _ in range(6)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 6


def inside(shape, x, y):
    """도형 안으로 얼마나 들어왔나(타일). 음수면 밖이다."""
    if "circle" in shape:
        cx, cy, r = shape["circle"]
        return r - math.hypot(x - cx, y - cy)
    if "oval" in shape:
        cx, cy, rx, ry = shape["oval"]
        return (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry)
    if "ring" in shape:
        cx, cy, r, wide = shape["ring"]
        return wide - abs(math.hypot(x - cx, y - cy) - r)
    if "line" in shape:
        return shape["wide"] - line_gap(x, y, shape["line"])
    if "box" in shape:
        cx, cy, wx, wy = shape["box"]
        return min(wx - abs(x - cx), wy - abs(y - cy))
    raise ValueError(f"모르는 도형입니다: {shape}. circle, oval, ring, line, box 를 씁니다")


def curves(design):
    """roads 를 휜 선으로 푼다: (자리, 자리) -> 꺾인 점들. 길 모양과 걷는 시간이 같은 것을 본다."""
    from design import places
    where, out = places(design), {}
    for a, b, *bend in design["roads"]:
        (ax, ay), (bx, by) = where[a], where[b]
        far, side = math.dist(where[a], where[b]) or 1, (bend or [0])[0]
        out[a, b] = [[(ax + (bx - ax) * f) - (by - ay) / far * side * w, (ay + (by - ay) * f) + (bx - ax) / far * side * w]
                     for f, w in ((0, 0), (.2, .64), (.4, .96), (.6, .96), (.8, .64), (1, 0))]
    return out


def spread(design, shape, seed):
    """자리를 따라가는 도형을 원과 선으로 푼다. 자리를 옮기면 지형도 따라온다.

    {"roads": 반폭}     roads 에 적은 모든 길       {"places": 더할 칸}  마을·지역·출구마다 둥근 터
    {"halls": 더할 칸}  싸움터·대기실 같은 네모 방   {"villages": 더할 칸}  마을 터만   {"zones": 더할 칸}  싸움 지역만
    halls 에 "only": ["final"] 을 붙이면 그 방만 칠한다(arena, final, hall, room)
    직접 그린 길은 {"line": ..., "wide": 반폭, "road": true} 로 적어야 막는 땅이 비켜 간다
    """
    from design import halls
    towns = [design["home"], *design["villages"]]
    if "roads" in shape:
        return [{"line": line, "wide": shape["roads"], "road": True} for line in curves(design).values()]
    if "places" in shape:
        return [{"circle": [*p["at"], p["radius"] + shape["places"]]} for p in towns + design["zones"]] \
            + [{"circle": [*design["final"]["portal"], 4 + shape["places"]]}]
    if "villages" in shape:
        return [{"circle": [*p["at"], p["radius"] + shape["villages"]]} for p in towns]
    if "zones" in shape:
        return [{"circle": [*p["at"], p["radius"] + shape["zones"]]} for p in design["zones"]]
    if "halls" in shape:
        return [{"box": [*at, w / 2 + shape["halls"], h / 2 + shape["halls"]]} for name, at, (w, h) in halls(design)
                if name.split()[0] in shape.get("only", ("arena", "final", "hall", "room"))]
    return [shape]


def layers(design):
    """칠할 차례대로 (지형 이름, 칸 집합).

    층마다 shapes(도형들) 또는 patches(무늬: 0~1, 클수록 많이)를 준다. rough 는 가장자리 물결,
    on 은 앞에서 칠한 어느 지형 위에만 칠할지, edge 는 그 지형의 가장자리에서 띄울 칸이다.
    """
    from design import halls
    ground, size = design["terrain"], design["size"]
    kind = [[ground["base"]] * size[0] for _ in range(size[1])]
    out = []
    keep = [(p["at"], p["radius"]) for p in [design["home"], *design["villages"]]]
    keep += [(z["at"], 2.5) for z in design["zones"]] + [(design["final"]["portal"], 4)]
    boxes = [{"box": [*at, w / 2, h / 2]} for _, at, (w, h) in halls(design)]
    drawn = [[p for s in lay.get("shapes", []) for p in spread(design, s, ground.get("seed", 1))] for lay in ground["layers"]]
    roads = [s for shapes in drawn for s in shapes if s.get("road")]
    for n, lay in enumerate(ground["layers"]):
        wave = wobble(ground.get("seed", 1) * 31 + n, *lay.get("grain", (.12, .42)))
        cells = set()
        for y in range(2, size[1] - 3):
            for x in range(2, size[0] - 2):
                if "on" in lay and kind[y][x] not in lay["on"]:
                    continue
                if "patches" in lay:
                    ok = wave(x, y) > .62 * (1 - 2 * lay["patches"])
                else:
                    ok = max(inside(s, x, y) for s in drawn[n]) + lay.get("rough", 0) * wave(x, y) > 0
                if ok and lay.get("clear"):
                    # 막는 땅은 마을·지역 한가운데·방·길에서 비켜 놓는다
                    gap = lay["clear"]
                    ok = (all(math.dist((x, y), at) > r + gap for at, r in keep)
                          and all(inside(s, x, y) < -gap for s in roads + boxes))
                if ok and lay.get("edge"):
                    e = lay["edge"]
                    ok = all(0 <= y + j < size[1] and 0 <= x + i < size[0] and kind[y + j][x + i] == kind[y][x]
                             for i, j in ((e, 0), (-e, 0), (0, e), (0, -e)))
                if ok:
                    cells.add((x, y))
        for x, y in cells:
            kind[y][x] = lay["paint"]
        out.append((lay["paint"], cells))
    return out


def draw(cli, design):
    types = cli.terrain_types()
    for name in {design["terrain"]["base"]} | {lay["paint"] for lay in design["terrain"]["layers"]}:
        if name not in types:
            raise ValueError(f"이 타일셋에 없는 지형입니다: {name}. 쓸 수 있는 것: {', '.join(types)}")
    for name, cells in layers(design):
        # ISOM 마름모의 중심은 x 가 짝수이고 (x/2 + y) 가 짝수인 곳이다
        cli.isom_batch([(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                        if x % 2 == 0 and (x // 2 + y) % 2 == 0])


# --- 재기 ---

def build_grid(cli, tileset, size):
    """타일마다 지을 수 있으면 높이, 아니면 None."""
    import scmap
    props = scmap.tileset_tiles(cli, tileset)
    rows = cli.tiles(0, 0, *size)
    return [[(props[v][0] if v in props and props[v][1] and props[v][2] else None) for v in row] for row in rows]


def flat(build, x, y, wide, high):
    """왼쪽 위 타일이 (x, y) 인 네모가 한 높이의 지을 수 있는 땅인가."""
    if x < 0 or y < 0 or y + high > len(build) or x + wide > len(build[0]):
        return False
    seen = {build[y + j][x + i] for j in range(high) for i in range(wide)}
    return len(seen) == 1 and None not in seen


def reach_map(grid, start, blocks=(), body=4):
    """body x body 미니타일(8픽셀) 몸집이 start(타일)에서 갈 수 있는 칸들. blocks 는 픽셀 네모다."""
    high, wide = len(grid), len(grid[0])
    free = [bytearray(1 if v else 0 for v in row) for row in grid]
    for left, top, right, bottom in blocks:
        for y in range(max(0, top // 8), min(high, (bottom + 7) // 8)):
            for x in range(max(0, left // 8), min(wide, (right + 7) // 8)):
                free[y][x] = 0
    # 몸집만큼 줄여 두면 한 칸씩만 보면 된다
    across = [bytearray(wide) for _ in range(high)]
    for y in range(high):
        run = 0
        for x in range(wide):
            run = run + 1 if free[y][x] else 0
            across[y][x] = run >= body
    fit = [bytearray(wide) for _ in range(high)]
    for x in range(wide):
        run = 0
        for y in range(high):
            run = run + 1 if across[y][x] else 0
            fit[y][x] = run >= body
    first = (start[0] * 4 + 2 + body // 2, start[1] * 4 + 2 + body // 2)
    near = [(first[0] + i, first[1] + j) for j in range(-8, 9) for i in range(-8, 9)]
    near = [c for c in near if 0 <= c[0] < wide and 0 <= c[1] < high and fit[c[1]][c[0]]]
    if not near:
        return {}
    first = min(near, key=lambda c: math.dist(c, first))
    half, seen, line = body // 2, {first: 0}, deque([first])
    while line:
        x, y = line.popleft()
        d = seen[x, y] + 1
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < wide and 0 <= ny < high and fit[ny][nx] and (nx, ny) not in seen:
                seen[nx, ny] = d
                line.append((nx, ny))
    # 몸집의 오른쪽 아래 모서리로 셌으니 가운데로 옮긴다
    return {(x - half, y - half): d for (x, y), d in seen.items()}


def settle(area, at, room, limit=9, away=()):
    """at 가까이에서 room x room 타일이 통째로 닿는 곳의 가운데 타일."""
    best = None
    for dy in range(-limit, limit + 1):
        for dx in range(-limit, limit + 1):
            far = math.hypot(dx, dy)
            x, y = at[0] + dx, at[1] + dy
            if (best and far >= best[0]) or any(math.dist((x, y), a) < gap for a, gap in away):
                continue
            left, top = int(4 * (x + .5 - room / 2)), int(4 * (y + .5 - room / 2))
            if all((left + i, top + j) in area for j in range(2, 4 * room - 1) for i in range(2, 4 * room - 1)):
                best = (far, [x, y])
    if not best:
        raise ValueError(f"{at} 둘레에 {room}x{room} 타일만큼 걸어갈 수 있는 빈 땅이 없습니다")
    return best[1]


class Yard:
    """건물을 겹치지 않게 놓는다. 건물 사이는 한 칸 넘게 띄워 큰 유닛도 지나가게 한다."""

    def __init__(self, build, stats):
        self.build, self.stats, self.used, self.blocks = build, stats, set(), []

    def reserve(self, x, y, wide, high):
        self.used |= {(x + i, y + j) for j in range(high) for i in range(wide)}

    def fits(self, name, x, y, gap=1):
        row = self.stats[name]
        w, h = row["place_w"], row["place_h"]
        left, top = x - w // 2, y - h // 2
        return flat(self.build, left, top, w, h) and not any(
            (left + i, top + j) in self.used for j in range(-gap, h + gap) for i in range(-gap, w + gap))

    def put(self, name, x, y):
        """가운데 타일 (x, y) 에 놓고 유닛 좌표(픽셀)를 준다."""
        row = self.stats[name]
        w, h = row["place_w"], row["place_h"]
        left, top = x - w // 2, y - h // 2
        self.reserve(left, top, w, h)
        self.blocks.append((left * 32 + 4, top * 32 + 4, (left + w) * 32 - 4, (top + h) * 32 - 4))
        return left * 32 + w * 16, top * 32 + h * 16

    def near(self, name, spots, gap=1):
        for x, y in spots:
            if self.fits(name, x, y, gap):
                return self.put(name, x, y)
        raise ValueError(f"평평한 땅이 모자라 {name} 자리가 없습니다. "
                         "못 짓는 바닥(NOTES.md 의 타일 표)을 칠했는지 보고, radius 를 넓히거나 건물을 줄이세요")


def spiral(at, limit, rng=None, loose=None):
    """at 가까운 데부터의 자리들. rng 를 주면 고르게 섞고, loose 도 주면 그만큼만 흩뜨린다."""
    spots = [(at[0] + i, at[1] + j) for j in range(-limit, limit + 1) for i in range(-limit, limit + 1)
             if math.hypot(i, j) <= limit]
    if rng and loose is None:
        rng.shuffle(spots)
        return spots
    return sorted(spots, key=lambda c: math.dist(c, at) + (rng.uniform(0, loose) if rng else 0))


def looks(design, cli, area, busy):
    """빈 벌판이나 네모 칸만으로 된 지형을 거른다. 문제를 글로 돌려준다."""
    import scmap
    wide, high = design["size"]
    names = scmap.group_terrain_name(design["terrain"]["tileset"])
    rows = cli.tiles(0, 0, wide, high)
    kind = [[names.get(v >> 4) for v in row] for row in rows]
    count = {}
    for row in kind:
        for k in row:
            count[k] = count.get(k, 0) + 1
    total, bad = wide * high, []
    base = design["terrain"]["base"]
    land = sum(n for k, n in count.items() if k and k != base)      # 바탕과 경계 타일을 뺀 땅에서 눈에 띄는 것만 센다
    real = [k for k, n in count.items() if k and (k == base or n >= land * .025)]
    if len(real) < 4:
        bad.append(f"terrain.layers: 지형 종류가 {len(real)}가지뿐입니다. 바닥 무늬나 막는 땅을 더해 4가지 이상으로 하세요")
    walked = len({(x // 4, y // 4) for x, y in area})
    if not .15 <= walked / total <= .70:
        bad.append(f"terrain.layers: 걸어 다닐 수 있는 땅이 {walked * 100 // total}% 입니다. 15~70% 로 맞추세요")
    # 어디를 봐도 똑같은 바닥만 보이는 곳: 지형 경계나 건물에서 가장 먼 칸
    far = [[None] * wide for _ in range(high)]
    line = deque()
    for y in range(high):
        for x in range(wide):
            edge = (x, y) in busy or any(0 <= y + j < high and 0 <= x + i < wide and kind[y + j][x + i] != kind[y][x]
                                         for i, j in ((1, 0), (0, 1), (-1, 0), (0, -1)))
            if edge:
                far[y][x] = 0
                line.append((x, y))
    while line:
        x, y = line.popleft()
        for i, j in ((1, 0), (0, 1), (-1, 0), (0, -1)):
            if 0 <= y + j < high and 0 <= x + i < wide and far[y + j][x + i] is None:
                far[y + j][x + i] = far[y][x] + 1
                line.append((x + i, y + j))
    worst = max((far[y][x] or 0, (x, y)) for x, y in {(x // 4, y // 4) for x, y in area})
    if worst[0] > 11:
        bad.append(f"terrain.layers: {worst[1]} 둘레가 빈 벌판입니다(가장 가까운 볼거리까지 {worst[0]}칸). 바닥 무늬나 기지를 더하세요")
    return bad


# --- 한 번에 놓기 ---

def paste(cli, lines):
    """유닛·두대드·로케이션을 한 번에 붙인다. 하나씩 부르면 맵을 백 번 넘게 여닫는다."""
    path = cli.path + ".objects"
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"splash-objects 1\n{cli.info()['width']} {cli.info()['height']}\n" + "\n".join(lines) + "\n")
        cli.edit("object", "paste", cli.path, "0", "0", path, "--install", cli.install)
    finally:
        if os.path.exists(path):
            os.unlink(path)


PALE = {4: {188, 189, 190}}      # 바탕 풀빛이 밝아 네모로 떠 보이는 정글의 해골 장식(렌더로 확인)


def decorate(cli, design, busy, want):
    """바닥과 같은 갈래의 잔해를 흩는다. 걷기를 막지 않는 것만 쓴다."""
    import scmap
    wide, high = design["size"]
    tileset, rng = design["terrain"]["tileset"], random.Random(design["terrain"].get("seed", 1))
    names, safe = scmap.group_terrain_name(tileset), scmap.doodad_walk_table(tileset)
    rows = cli.tiles(0, 0, wide, high)
    kinds = {}
    for d in cli.doodad_catalogue():
        if d["id"] not in PALE.get(tileset, ()) and safe.get(d["id"], {}).get("walk") and safe[d["id"]].get("tiles", 0) > 0 and d["h"] <= 3:      # 다섯 칸 높이는 절벽에 붙는 조각이다
            kinds.setdefault(d["kind"], []).append(d)
    taken, out, area = set(busy), [], 0
    cells = [(x, y) for y in range(3, high - 3) for x in range(3, wide - 3)]
    rng.shuffle(cells)
    for x, y in cells:
        kind = names.get(rows[y][x] >> 4)
        # 못 가는 높은 땅에는 성기게 놓아 다니는 길이 먼저 눈에 띄게 한다
        if not kinds.get(kind) or (kind.startswith("High") and rng.random() < .8):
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
