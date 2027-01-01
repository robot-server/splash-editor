"""설계의 terrain.py 가 쓰는 지형 함수. 좌표와 길이는 모두 타일이다.

모양(shape)은 (x, y) 를 받아 "가장자리에서 몇 타일 안쪽인가" 를 돌려주는 함수다. 안이면 +, 밖이면 - 다.
모양을 만들고(road, yard, block) 합치고(join) 가장자리를 흔든 뒤(rough), where 로 칸을 골라 지형 이름을 붙인다.

    길 = rough(road([(10, 40), (40, 44), (70, 30)], 6), seed=3)
    싸움터 = join(길, yard(70, 30, 14, 9))
    return [("Water", where(w, h, lambda x, y: -4 < 싸움터(x, y) <= 0)), ("Dirt", where(w, h, 싸움터)), ...]

방, 기지, 도시처럼 반듯한 곳은 tiles(w, h) 로 타일을 네모로 깐다. 붓은 두꺼운 절벽만 그리지만 타일은 얇은 벽도 된다.
    return {"floor": [("Asphalt", rect(10, 10, 30, 8)), ("Dirt", rect(16, 12, 4, 4))], "wall": True, "rest": VOID}
    wall 이 참이면 바닥 둘레에 두 칸짜리 벽을 두르고, rest 는 바닥도 벽도 아닌 칸(적지 않으면 붓 지형이 그대로 남는다)이다.

나중에 적은 지형이 앞의 것을 덮는다. 맵의 바탕(map.base)을 못 걷는 곳의 지형으로 두고 걷는 땅을 파내는 것이 쉽다.
"""
import math
import random

import scmap

VOID = "없음"                 # 아무것도 없는 검은 칸. 못 걷는다
# 타일셋마다 벽으로 쓰는 타일 그룹: (앞면 왼쪽, 앞면 오른쪽, 받침 왼쪽, 받침 오른쪽). 왼쪽은 짝수 칸, 오른쪽은 홀수 칸에 온다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}


def near(x, y, line):
    """점에서 꺾은선까지의 거리."""
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def wobble(seed):
    """-1~1 사이에서 부드럽게 흔들리는 함수."""
    rng = random.Random(seed)
    waves = [(rng.uniform(.15, .45), rng.uniform(.15, .45), rng.uniform(0, 6.3)) for _ in range(5)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 5


# --- 모양 ---

def road(line, half):
    """꺾은선을 따라가는 길. half 는 가운데에서 가장자리까지의 너비다."""
    return lambda x, y: half - near(x, y, line)


def yard(cx, cy, rx, ry):
    """타원 마당. 진지, 적이 나오는 곳, 모이는 곳에 쓴다."""
    return lambda x, y: (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry)


def block(cx, cy, w, h):
    """네모 땅. 뽑는 방이나 마법 건물 자리에 쓴다."""
    return lambda x, y: min(w / 2 - abs(x - cx), h / 2 - abs(y - cy))


def join(*shapes):
    return lambda x, y: max(s(x, y) for s in shapes)


def rough(shape, seed, by=1.5):
    """가장자리를 by 타일까지 들쭉날쭉하게 흔든다. 곧은 길이나 네모 칸으로 보이지 않게 한다."""
    wave = wobble(seed)
    return lambda x, y: shape(x, y) + by * wave(x, y)


# --- 칸 고르기 ---

def where(width, height, test):
    """test 가 참이거나 0 보다 큰 칸."""
    out = set()
    for y in range(height + 1):
        for x in range(width + 1):
            v = test(x, y)
            if v is True or v is not False and v > 0:
                out.add((x, y))
    return out


def shore(width, height, shape, start, end, seed):
    """모양 밖 start~end 타일 사이의 띠. 군데군데 끊어진다. 물가, 낭떠러지, 바위 띠에 쓴다."""
    wave = wobble(seed)
    return where(width, height, lambda x, y: start <= -shape(x, y) <= end and wave(x, y) > -.35)


def patches(width, height, shape, deep, seed, more=0.0):
    """모양 안쪽 deep 타일보다 깊은 곳의 얼룩. 넓은 땅이 한 가지 색으로 밋밋하지 않게 한다. more 를 올리면 얼룩이 늘어난다."""
    wave = wobble(seed)
    return where(width, height, lambda x, y: shape(x, y) > deep and wave(x, y) + more > .1)


def paint(cli, layers):
    """[(지형 이름, 칸 집합)] 을 차례대로 그린다."""
    types = cli.terrain_types()
    for name, cells in layers:
        if name not in types:
            raise ValueError(f"이 타일셋에 없는 지형입니다: {name}. 있는 지형: {', '.join(types)}")
        # ISOM 마름모의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
        cli.isom_batch([(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                        if x % 2 == 0 and (x // 2 + y) % 2 == 0])


def rect(x, y, w, h):
    """네모 칸들. 왼쪽 끝과 너비는 짝수로 적는다."""
    return {(i, j) for i in range(x, x + w) for j in range(y, y + h)}


def lay(cli, tileset, spec, width, height):
    """tiles 가 돌려준 것을 타일로 깐다. 바닥 그림은 가로 두 칸이 한 짝이라 짝수 칸부터 함께 바꾼다."""
    grid, groups, inside = cli.tiles(0, 0, width, height), {}, lambda x, y: 0 <= x < width and 0 <= y < height
    for group, name in sorted(scmap.group_terrain_name(tileset).items()):
        groups.setdefault(name, []).append(group)

    def fill(name, cells):
        if name != VOID and len(groups.get(name, [])) < 2:
            raise ValueError(f"타일셋 {tileset} 에 없는 지형입니다: {name}. 있는 지형: {', '.join(sorted(groups))}, 빈 칸은 {VOID}")
        for x, y in cells:
            for i in (0, 1):
                grid[y][x + i] = 0 if name == VOID else groups[name][i] << 4
    floors = [(name, {(x - x % 2, y) for x, y in cells if inside(x, y)}) for name, cells in spec["floor"]]
    ground = {c for _name, cells in floors for c in cells}                         # 가로 두 칸 짝의 왼쪽 칸들
    if "rest" in spec:
        fill(spec["rest"], {(x, y) for x in range(0, width, 2) for y in range(height)} - ground)
    if spec.get("wall"):
        if tileset not in WALLS:
            raise ValueError(f"타일셋 {tileset} 에는 벽으로 쓸 건물 지형이 없습니다. wall 을 빼고 바닥 둘레를 {VOID} 칸으로 비우세요. 벽이 되는 타일셋: {', '.join(map(str, WALLS))}")
        left, right, foot_left, foot_right = WALLS[tileset]
        tiles = scmap.tileset_tiles(cli, tileset)
        solid = [v for v in range(16) if all(tiles.get(g << 4 | v) for g in WALLS[tileset]) and not tiles[left << 4 | v][4] and not tiles[right << 4 | v][4]][:4]
        band = {(x + i * 2, y + j) for x, y in ground for i in (-1, 0, 1) for j in (-2, -1, 0, 1, 2)}
        for x, y in {c for c in band - ground if inside(*c)}:
            foot, v = (x, y + 1) in ground, random.Random(x).choice(solid)          # 바닥에 닿는 맨 아랫줄은 받침이다
            grid[y][x], grid[y][x + 1] = (foot_left if foot else left) << 4 | v, (foot_right if foot else right) << 4 | v
    for name, cells in floors:
        fill(name, cells)
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None
