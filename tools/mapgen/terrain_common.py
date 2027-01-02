"""맵 레시피에서 같이 쓰는 지형 도형·배치·이동 검사."""
from __future__ import annotations

import math
import os
import random
import tempfile
from collections import deque

import scmap

VOID = "없음"
# 벽의 앞면 왼쪽·오른쪽과 받침 왼쪽·오른쪽 타일 그룹이다.
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}


# --- 도형과 칠하기 ---

def line_gap(x, y, line):
    """점에서 꺾은선까지의 거리. 길이가 0인 구간은 점으로 본다."""
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def wobble(seed, low=.12, high=.42):
    """가로·세로로 부드럽게 변하는 높낮이 함수."""
    rng = random.Random(seed)
    waves = [(rng.uniform(low, high), rng.uniform(low, high) * rng.choice((1, -1)), rng.uniform(0, 6.3)) for _ in range(6)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 6


def shape_piece_depth(s, x: float, y: float) -> float:
    """타원(o), 네모(b), 꺾은선 중 한 도형 안으로 들어온 깊이."""
    if s[0] == "o":
        return (1 - math.hypot((x - s[1]) / s[3], (y - s[2]) / s[4])) * min(s[3], s[4])
    if s[0] == "b":
        return min(x - s[1], s[1] + s[3] - x, y - s[2], s[2] + s[4] - y)
    half, best = s[1], -99.0
    pts = list(zip(s[2::2], s[3::2]))
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = max(best, half - math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def shape_depth(shapes, x: float, y: float) -> float:
    """도형 안쪽이면 양수. 단위는 대략 타일."""
    best = max((shape_piece_depth(s, x, y) for s in shapes if s[0] != "-"), default=-99.0)
    return min([best] + [-shape_piece_depth(s[1], x, y) for s in shapes if s[0] == "-"])


def terrain_names(tileset: int) -> list[str]:
    return list(scmap.terrain_types_table(tileset))


def shape_wave(seed):
    """-1~1 사이에서 부드럽게 흔들리는 함수."""
    rng = random.Random(seed)
    waves = [(rng.uniform(.15, .45), rng.uniform(.15, .45), rng.uniform(0, 6.3)) for _ in range(5)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 5


def ellipse(cx, cy, rx, ry):
    """타원. 둥근 투기장이나 마당."""
    return lambda x, y: (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry)


def rectangle(cx, cy, w, h):
    """네모 방."""
    return lambda x, y: min(w / 2 - abs(x - cx), h / 2 - abs(y - cy))


def union_shapes(*shapes):
    return lambda x, y: max(s(x, y) for s in shapes)


def rough(shape, seed, by=1.5):
    """가장자리를 by 타일까지 들쭉날쭉하게 흔든다."""
    wave = shape_wave(seed)
    return lambda x, y: shape(x, y) + by * wave(x, y)


def where(width, height, test):
    """0부터 width, height까지의 격자점 중 test 결과가 참이거나 양수인 점."""
    out = set()
    for y in range(height + 1):
        for x in range(width + 1):
            v = test(x, y)
            if v is True or v is not False and v > 0:
                out.add((x, y))
    return out


def patches(width, height, shape, deep, seed, more=0.0):
    """모양 안쪽 deep 타일보다 깊은 곳의 얼룩. more 를 올리면 늘어난다."""
    wave = shape_wave(seed)
    return where(width, height, lambda x, y: shape(x, y) > deep and wave(x, y) + more > .1)


def rect_cells(x, y, w, h):
    """네모 칸. 왼쪽 위 칸과 가로, 세로."""
    return {(i, j) for i in range(x, x + w) for j in range(y, y + h)}


def isom_strokes(cells, terrain):
    """주어진 순서대로 ISOM 마름모의 중심에 놓을 붓 좌표를 돌려준다."""
    return [(x, y, terrain, 1) for x, y in cells if x % 2 == 0 and (x // 2 + y) % 2 == 0]


def ordered_isom_strokes(cells, terrain):
    """집합에서 받은 붓 좌표는 위에서 아래, 왼쪽에서 오른쪽 순서로 맞춘다."""
    return isom_strokes(sorted(cells, key=lambda cell: (cell[1], cell[0])), terrain)


def paired_floor_tile(name, groups, pool, seed, x, y, plain_before, plain_rate):
    """가로로 붙은 두 타일에 같은 변종 번호를 쓴다."""
    rng = random.Random(f"{seed}:{x // 2}:{y}:{name}")
    plain = [variant for variant in pool if variant < plain_before] or pool
    return groups[x % 2] << 4 | rng.choice(plain if rng.random() < plain_rate else pool)


def wall_variants(tiles, wall_groups):
    """앞면은 막혀 있고 받침까지 이어지는 벽 변종을 최대 네 개 고른다."""
    left, right, foot_left, foot_right = wall_groups
    good = []
    for variant in range(16):
        face = [tiles.get(group << 4 | variant) for group in (left, right)]
        foot = [tiles.get(group << 4 | variant) for group in (foot_left, foot_right)]
        if all(tile and not tile[4] for tile in face) and all(foot):
            good.append(variant)
    return good[:4]


def paint_wall(grid, solid, wall_groups, variants, seed):
    """벽의 맨 아래 줄에 받침을 그리고 가로 두 칸의 변종을 맞춘다."""
    left, right, foot_left, foot_right = wall_groups
    for x, y in solid:
        variant = random.Random(f"{seed}:wall:{x // 2}").choice(variants)
        last = (x, y + 1) not in solid and (x, y - 1) in solid
        group = (foot_left, foot_right)[x % 2] if last else (left, right)[x % 2]
        grid[y][x] = group << 4 | variant


# --- 짓는 자리와 이동 ---

def build_grid(cli, tileset, size):
    """타일마다 지을 수 있으면 높이, 아니면 None."""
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
    """정사각형 몸이 갈 수 있는 미니타일 중심과 네 방향 거리.

    grid와 body는 8픽셀 미니타일 단위이고 start는 타일, blocks는 픽셀 네모다.
    시작점 주변 가로·세로 8미니타일 안에서 몸이 들어가는 가장 가까운 곳에서 센다.
    """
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
        self.used |= rect_cells(x, y, wide, high)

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


def flood_distances(open_, start):
    """네 방향 거리. 시작점은 거리 0으로 두고, 그다음부터 열린 칸만 지난다."""
    far, todo = {start: 0}, deque([start])
    while todo:
        c = todo.popleft()
        for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (c[0] + a, c[1] + b)
            if n in open_ and n not in far:
                far[n] = far[c] + 1
                todo.append(n)
    return far


def reachable_cells(open_cells, start, blocked=()):
    """지정한 칸을 닫은 뒤 start에서 네 방향으로 연결되는 칸 집합."""
    available = open_cells - set(blocked) if blocked else open_cells
    return set(flood_distances(available, start))


def ramp_footprint(placement, padding=0):
    """놓은 램프의 타일 칸과 둘레 padding칸을 돌려준다."""
    return rect_cells(placement["x"] - padding, placement["y"] - padding,
                      placement["w"] + 2 * padding, placement["h"] + 2 * padding)


def expand_cells(cells, padding):
    """각 타일에서 가로·세로 padding칸 이내에 들어오는 타일 집합."""
    offsets = range(-padding, padding + 1)
    return {(x + dx, y + dy) for x, y in cells for dx in offsets for dy in offsets}


def passage_routes(open_cells, start, footprints, goals):
    """길목을 다 닫았을 때 닿는 칸과, 각각 하나만 열었을 때 목표 도달 여부.

    footprints는 이동 격자와 같은 단위의 길목별 칸 집합 목록이다.
    """
    goals = set(goals)
    closed = reachable_cells(open_cells, start, set().union(*footprints))
    if not goals:
        return closed, (False,) * len(footprints)
    reaches = []
    for index in range(len(footprints)):
        others = set().union(*(cells for i, cells in enumerate(footprints) if i != index))
        reaches.append(not goals.isdisjoint(reachable_cells(open_cells, start, others)))
    return closed, tuple(reaches)


# --- 두대드 ---

def doodad_footprint(x, y, item):
    """두대드의 왼쪽 위 타일을 기준으로 가리는 칸들."""
    return rect_cells(x, y, item["w"], item["h"])


def doodad_fits(cells, width, height, terrain_at, kind, protected=()):
    """두대드가 맵 안의 같은 바닥에 들어가고 비워 둘 타일을 가리지 않는가."""
    return all(0 <= x < width and 0 <= y < height and (x, y) not in protected
               and terrain_at(x, y) == kind for x, y in cells)


def doodad_center_pixels(x, y, item):
    """두대드의 왼쪽 위 타일에서 배치 문법의 가운데 픽셀 좌표를 구한다."""
    return x * 32 + item["w"] * 16, y * 32 + item["h"] * 16


def paste_objects(cli, lines):
    """유닛·두대드·로케이션을 한 번에 붙인다. 하나씩 부르면 맵을 백 번 넘게 여닫는다."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "paste.objects")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"splash-objects 1\n{cli.info()['width']} {cli.info()['height']}\n" + "\n".join(lines) + "\n")
        cli.edit("object", "paste", cli.path, "0", "0", path, "--install", cli.install)


def decorate_and_flatten_all(cli, tileset, size, busy, want, seed, skip=()):
    """걷기를 막지 않는 장식을 더한 뒤 맵의 모든 두대드를 지형으로 합친다.

    DD2로 남겨야 할 기능성 두대드나 램프를 놓기 전에 부른다.
    """
    width, height = size
    rng = random.Random(seed)
    names = scmap.group_terrain_name(tileset)
    safe = scmap.doodad_walk_table(tileset)
    rows = cli.tiles(0, 0, width, height)

    def terrain_at(x, y):
        return names.get(rows[y][x] >> 4)

    kinds = {}
    for item in cli.doodad_catalogue():
        traits = safe.get(item["id"], {})
        # 높이가 다섯 칸인 두대드는 절벽에 붙는 조각이다.
        if item["id"] not in skip and traits.get("walk") and traits.get("tiles", 0) > 0 and item["h"] <= 3:
            kinds.setdefault(item["kind"], []).append(item)
    taken, out, area = set(busy), [], 0
    cells = [(x, y) for y in range(3, height - 3) for x in range(3, width - 3)]
    rng.shuffle(cells)
    for x, y in cells:
        kind = terrain_at(x, y)
        # 못 가는 높은 땅에는 성기게 놓아 걷는 길이 먼저 눈에 띄게 한다.
        if not kinds.get(kind) or (kind.startswith("High") and rng.random() < .8):
            continue
        item = rng.choice(kinds[kind])
        under = doodad_footprint(x, y, item)
        if not doodad_fits(under, width, height, terrain_at, kind, taken):
            continue
        taken |= under
        px, py = doodad_center_pixels(x, y, item)
        out.append(f"doodad {px} {py} {item['id']} 11 1")
        area += len(under)
        if area >= want:
            break
    if out:
        paste_objects(cli, out)
        cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    return len(out)
