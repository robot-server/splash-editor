"""설계의 terrain.py 가 쓰는 지형 함수. 좌표와 길이는 모두 타일이다.

모양(shape)은 (x, y) 를 받아 "가장자리에서 몇 타일 안쪽인가" 를 돌려주는 함수다. 안이면 +, 밖이면 - 다.
모양을 만들고(disc, block, eight, road) 합치고(join) 파내고(cut) 가장자리를 흔든 뒤(rough), where 로 칸을 골라 지형 이름을 붙인다.

    모래판 = disc(64, 80, 22, 16)
    방 = eight(30, 24, 34, 22, 5)
    걷는땅 = join(모래판, 방)
    return [("High Dirt", where(w, h, lambda x, y: -걷는땅(x, y) - 3)), ("Dirt", where(w, h, 걷는땅))]

나중에 적은 지형이 앞의 것을 덮는다. 바탕(map.base)을 못 걷는 땅으로 두고 걷는 땅을 파내는 것이 쉽다.

위의 것은 지형 붓(ISOM)이라 가장자리가 비스듬하다. 이름 앞에 = 를 붙이면 타일을 네모 칸으로 바로 깐다. 붓으로 그린 뒤에 덮으므로 섞어 써도 된다.

    방 = cells(10, 10, 30, 16)                              # 왼쪽 위 칸 x, y 와 가로, 세로
    return [("=Plating", 방), ("=벽", frame(10, 10, 30, 16)), ("=벽", cells(24, 14, 2, 6)), ("=없음", cells(0, 40, 96, 4))]

=벽 은 건물 앞면 그림의 못 걷는 벽(Badlands, Jungle, Desert, Ice, Twilight), =없음 은 아무것도 없는 검은 칸이다.
Space Platform 과 Installation 에는 벽 그림이 없으니 바탕(Space, Bottomless Pit)이나 =없음 으로 방을 가른다.
"""
import math
import random

import scmap


def wobble(seed):
    """-1~1 사이에서 부드럽게 흔들리는 함수."""
    rng = random.Random(seed)
    waves = [(rng.uniform(.15, .45), rng.uniform(.15, .45), rng.uniform(0, 6.3)) for _ in range(5)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 5


def disc(cx, cy, rx, ry):
    """타원. 둥근 투기장이나 마당."""
    return lambda x, y: (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry)


def block(cx, cy, w, h):
    """네모 방."""
    return lambda x, y: min(w / 2 - abs(x - cx), h / 2 - abs(y - cy))


def eight(cx, cy, w, h, corner):
    """모서리를 비스듬히 자른 네모. 방이 딱딱한 네모로 보이지 않게 한다."""
    return lambda x, y: min(w / 2 - abs(x - cx), h / 2 - abs(y - cy), (w / 2 + h / 2 - corner - abs(x - cx) - abs(y - cy)) * .7)


def road(line, half):
    """꺾은선을 따라가는 길. half 는 가운데에서 가장자리까지의 너비다."""
    def near(x, y):
        best = 1e9
        for (ax, ay), (bx, by) in zip(line, line[1:]):
            dx, dy = bx - ax, by - ay
            t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
            best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
        return half - best
    return near


def join(*shapes):
    return lambda x, y: max(s(x, y) for s in shapes)


def cut(shape, *holes):
    """shape 에서 holes 를 파낸다. 기둥이나 웅덩이를 둘 때 쓴다."""
    return lambda x, y: min(shape(x, y), *(-h(x, y) for h in holes))


def rough(shape, seed, by=1.5):
    """가장자리를 by 타일까지 들쭉날쭉하게 흔든다."""
    wave = wobble(seed)
    return lambda x, y: shape(x, y) + by * wave(x, y)


def where(width, height, test):
    """test 가 참이거나 0 보다 큰 칸."""
    out = set()
    for y in range(height + 1):
        for x in range(width + 1):
            v = test(x, y)
            if v is True or v is not False and v > 0:
                out.add((x, y))
    return out


def ring(width, height, shape, start, end):
    """모양 가장자리에서 안쪽으로 start~end 타일인 띠. 관중석이나 모래판 테두리에 쓴다."""
    return where(width, height, lambda x, y: start < shape(x, y) <= end)


def patches(width, height, shape, deep, seed, more=0.0):
    """모양 안쪽 deep 타일보다 깊은 곳의 얼룩. more 를 올리면 늘어난다."""
    wave = wobble(seed)
    return where(width, height, lambda x, y: shape(x, y) > deep and wave(x, y) + more > .1)


def cells(x, y, w, h):
    """네모 칸. 왼쪽 위 칸과 가로, 세로."""
    return {(i, j) for i in range(x, x + w) for j in range(y, y + h)}


def frame(x, y, w, h, thick=2):
    """네모의 테두리. 벽을 두를 때 쓴다. 문을 내려면 그 칸을 빼면 된다."""
    return cells(x, y, w, h) - cells(x + thick, y + thick, w - 2 * thick, h - 2 * thick)


WALL, VOID = "벽", "없음"
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}      # 앞면 왼쪽, 앞면 오른쪽, 받침 왼쪽, 받침 오른쪽 타일 그룹(zombie-survival 의 rooms.py 와 같다)


def lay(cli, tileset, layers, seed, width, height):
    """이름 앞에 = 가 붙은 층을 타일로 바로 깐다. 바닥은 가로 두 칸이 한 짝이라 같은 번호를 쓴다."""
    layers = [(name[1:], spots) for name, spots in layers if name.startswith("=")]
    if not layers:
        return
    grid, tiles, flat = cli.tiles(0, 0, width, height), scmap.tileset_tiles(cli, tileset), {}
    for group, name in sorted(scmap.group_terrain_name(tileset).items()):
        flat.setdefault(name, []).append(group)
    odd = sorted({name for name, _s in layers} - set(flat) - {WALL, VOID})
    if odd:
        raise ValueError(f"이 타일셋에 없는 바닥입니다: {', '.join(odd)}. 쓸 수 있는 것: {', '.join(sorted(flat))}, {WALL}, {VOID}")
    if any(name == WALL for name, _s in layers) and tileset not in WALLS:
        raise ValueError(f"타일셋 {tileset} 에는 벽 그림이 없습니다. ={VOID} 이나 바탕 지형으로 방을 가르세요.")
    pool = {name: [v for v in scmap._pair_variants(tiles, g[0], g[1]) if v < 5] or [0] for name, g in flat.items() if len(g) > 1}
    if tileset in WALLS:
        front, side, low, down = WALLS[tileset]
        solid = lambda g, v: tiles.get(g << 4 | v) and not tiles[g << 4 | v][4]
        looks = [v for v in range(16) if all(solid(g, v) for g in (front, side)) and tiles.get(low << 4 | v) and tiles.get(down << 4 | v)][:4]
    for name, spots in layers:
        for x, y in spots:
            if not (0 <= x < width and 0 <= y < height):
                continue
            rng = random.Random(f"{seed}:{x // 2}:{y}:{name}")
            if name == VOID:
                grid[y][x] = 0
            elif name == WALL:                   # 맨 아래 줄은 받침 그림이라야 벽이 서 있는 것처럼 보인다
                foot = (x, y + 1) not in spots and (x, y - 1) in spots
                grid[y][x] = ((down if foot else side) if x % 2 else (low if foot else front)) << 4 | looks[random.Random(f"{seed}:{x // 2}").randrange(len(looks))]
            else:
                grid[y][x] = flat[name][x % 2] << 4 | rng.choice(pool.get(name, [0]))
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


def paint(cli, layers):
    """[(지형 이름, 칸 집합)] 을 차례대로 붓으로 그린다. = 가 붙은 것은 lay 가 깐다."""
    types = cli.terrain_types()
    for name, cells in layers:
        if name.startswith("="):
            continue
        if name not in types:
            raise ValueError(f"이 타일셋에 없는 지형입니다: {name}. 있는 지형: {', '.join(types)}")
        # ISOM 마름모의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
        cli.isom_batch([(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                        if x % 2 == 0 and (x // 2 + y) % 2 == 0])
