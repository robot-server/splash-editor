"""지형과 자리. 한 사람 몫(64x48 칸)을 한 번 그리고 네 곳에 옮겨 찍는다.

언덕은 말굽 꼴이고 적은 그 둘레를 돈다. 길은 말굽 안쪽 골짜기로도 들어갔다 나온다.
그래서 가늘고 긴 두 다리에서는 바깥 길과 골짜기 길이 함께 닿고, 넓은 위쪽에서는
위쪽 길 하나만 닿는다.
좌표는 모두 타일이고, 오른쪽 두 사람은 좌우로 뒤집는다.
"""
from __future__ import annotations

import os
import random
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "..", "scripts")))
import scmap  # noqa: E402

WIDTH, HEIGHT, TILESET = 128, 96, 5          # Desert
PLOT_W, PLOT_H = 64, 48
HUMANS = 4

# 위에서 아래로 덧칠한다. 지형 사이의 절벽과 가장자리는 ISOM 붓이 잇는다.
# 길(Rocky Ground)은 걸을 수 있지만 지을 수 없어, 띄운 건물로 막지 못한다.
PAINT = [
    ("Dirt", [(3, 3, 46, 33), (3, 3, 33, 43)]),
    ("High Dirt", [(14, 9, 36, 13), (14, 9, 16, 32), (36, 9, 36, 27)]),
    ("High Sand Dunes", [(16, 11, 36, 11), (16, 11, 16, 30), (36, 11, 36, 24)]),
    ("High Dirt", [(54, 5, 64, 43)]),
    ("High Crags", [(60, 26, 64, 28)]),
    ("Rocky Ground", [(5, 5, 45, 5), (45, 5, 45, 32), (28, 32, 45, 32), (26, 20, 28, 40),
                      (5, 41, 28, 42), (5, 5, 5, 42)]),
]

# 적이 도는 길. 오른쪽 위에서 나와 시계 방향으로 돈다. 마지막 다음은 처음이다.
# 언덕 쪽으로 붙여 두어야 사거리가 짧은 유닛도 닿는다.
WAY = [(45.3, 7), (45.3, 29.5), (32.5, 30.5), (32.5, 21), (22.6, 21), (22.6, 35), (7, 35), (7, 7)]

# 방어 유닛이 설 수 있는 언덕. 칸의 가장자리까지다(검사가 실제 지형과 맞는지 본다).
HILL = [(12, 12, 42, 13), (12, 13, 22, 18), (12, 18, 16, 30),
        (34, 13, 42, 18), (36, 18, 42, 19), (38, 19, 42, 20)]

# 이름표가 붙는 자리. (왼쪽, 위, 오른쪽, 아래)
BOXES = {f"way{i}": (x - 2, y - 2, x + 2, y + 2) for i, (x, y) in enumerate(WAY)}
BOXES |= {
    "enlist": (16, 11.5, 20, 14),       # 산 유닛이 나오는 곳
    "retire": (36, 12, 39, 14),        # 되파는 곳
    "home": (58, 12, 61, 14),          # 심부름꾼이 서는 곳
    "shop1": (55, 8, 58, 10), "shop2": (60, 8, 63, 10),
    "shop3": (55, 17, 58, 19), "shop4": (60, 17, 63, 19),
    "luck": (58, 21.5, 61, 23.5),
}
REVEAL = [(8, 9), (26, 6), (45, 8), (45, 27), (28, 23), (28, 36), (9, 35), (58, 14), (58, 35)]


def yard(n: int) -> list[tuple[float, float]]:
    """강화 건물 n채(여덟까지)의 자리. 두 줄로 세우고 적으면 넉넉히 벌린다."""
    step = 3 if n > 6 else 4.5
    return [((56, 61)[i % 2], 31.5 + step * (i // 2)) for i in range(n)]


def origin(p: int) -> tuple[int, int]:
    return (p - 1) % 2 * PLOT_W, (p - 1) // 2 * PLOT_H


def spot(p: int, x: float, y: float) -> tuple[float, float]:
    """사람 p 의 칸 좌표 → 맵 좌표. 짝수 번호는 좌우를 뒤집는다."""
    ox, oy = origin(p)
    return (WIDTH - x if p % 2 == 0 else ox + x), oy + y


def box(p: int, rect) -> tuple[float, float, float, float]:
    x0, y0 = spot(p, rect[0], rect[1])
    x1, y1 = spot(p, rect[2], rect[3])
    return min(x0, x1), y0, max(x0, x1), y1


def paint(cli) -> None:
    ids = cli.terrain_types()
    for name, rects in PAINT:
        cells = {}
        for p in range(1, HUMANS + 1):
            for x0, y0, x1, y1 in rects:
                for y in range(y0, y1 + 1):
                    for x in range(x0 + x0 % 2, x1 + 1, 2):   # ISOM 은 가로 두 칸이 한 걸음
                        X, Y = spot(p, x, y)
                        # 붓의 중심이 오른쪽으로 한 걸음 치우쳐, 뒤집을 때는 두 칸을 당겨야 좌우가 맞는다.
                        cells[X - 2 * (p % 2 == 0), Y] = None
        cli.isom_batch([(x, y, ids[name], 1) for x, y in cells])


# 언덕에는 한 귀퉁이도 걷기를 막지 않는 두대드만 놓는다. 빈 땅에 하나씩 놓아 보고 골랐다.
FLAT = {138, 139, 147, 149, 151, 152, 154, 157}


def dress(cli, want=420, seed=7) -> int:
    """걷기를 막지 않는 두대드를 흩는다. 밑의 지형이 모두 같은 종류인 자리에만 놓아 절벽을 뚫지 않는다."""
    rng = random.Random(seed)
    walk = scmap.doodad_walk_table(TILESET)
    names = scmap.group_terrain_name(TILESET)
    tiles, props = cli.tiles(0, 0, WIDTH, HEIGHT), scmap.tileset_tiles(cli, TILESET)
    pool = {}
    for d in cli.doodad_catalogue():
        if d["w"] * d["h"] <= 12 and walk.get(d["id"], {}).get("walk"):
            pool.setdefault(d["kind"], []).append(d)
    taken = set()
    for p in range(1, HUMANS + 1):
        for key, rect in BOXES.items():
            if not key.startswith("way"):
                l, t, r, b = box(p, rect)
                taken |= {(x, y) for x in range(int(l) - 1, int(r) + 2) for y in range(int(t) - 3, int(b) + 1)}
        for x, y in yard(8):
            X, Y = spot(p, x, y)
            taken |= {(int(X) + i, int(Y) + j) for i in range(-4, 5) for j in range(-3, 4)}
    hill = {tuple(int(v) for v in spot(p, x + .5, y + .5)) for p in range(1, HUMANS + 1)
            for l, t, r, b in HILL for x in range(l, r) for y in range(t, b)}
    kind = [[names.get(v >> 4) if props.get(v, (0,) * 5)[4] == 0xFFFF else None for v in row] for row in tiles]
    spots = [(x, y) for y in range(HEIGHT) for x in range(WIDTH) if pool.get(kind[y][x] or "")]
    rng.shuffle(spots)
    area = 0
    for x, y in spots:
        if area >= want:
            break
        d = rng.choice(pool[kind[y][x]])
        cells = {(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])}
        if cells & taken or any(X >= WIDTH or Y >= HEIGHT or kind[Y][X] != kind[y][x] for X, Y in cells):
            continue
        if d["id"] not in FLAT and cells & hill:
            continue
        try:
            scmap.place_doodad(cli, d["id"], x, y, d["w"], d["h"])
        except scmap.CliError:
            continue
        # 한 칸씩 띄워 뭉치지 않게 한다.
        taken |= {(X + i, Y + j) for X, Y in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
        area += len(cells)
    cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    return area
