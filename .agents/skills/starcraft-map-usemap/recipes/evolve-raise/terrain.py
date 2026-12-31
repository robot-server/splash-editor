"""설계의 지형 파일을 받아 땅을 칠하고 꾸민다. 구도와 좌표는 여기에 없다.

설계의 지형 파일이 내놓는 것:
    TILESET, SIZE = (가로, 세로)          타일셋 번호와 타일 단위 크기
    VOID, RIM                           못 걷는 바닥과, 그 가장자리에 닿는 땅의 이름 (splash-cli terrain types)
    land(x, y) -> bool                  걷는 땅인가
    floor(x, y) -> str                  그 자리의 바닥 이름
    density(x, y) -> float              풀과 돌을 놓을 확률 (없으면 .06)
    rect(x, y) -> bool                  타일을 네모로 바로 까는 자리인가 (없으면 모두 지형 붓). 두 방법을 섞을 수 있다
    wall(x, y) -> bool                  rect 자리에서 벽을 세울 칸 (없으면 벽 없이 검은 칸으로 끊는다)
"""
from __future__ import annotations

import math
import os
import random

import scmap


# 타일셋마다: 못 걷는 바닥, 물가에 닿는 땅, 건물을 지을 수 있는 바닥, 걷기만 되는 바닥. 하나씩 칠해 놓고 타일 속성을 읽어 확인했다.
# 지형 붓으로 칠할 때 쓰는 이름이다. 높은 땅(High ...)은 절벽이 생기고 바닥에 따라 길이 끊기기도 해서 뺐다. 네모로 까는 자리(rect)에는 그 타일셋의
# 걷는 바닥이면 무엇이든 쓰고 2번 Installation 도 된다.
FLOORS = {
    0: ("Water", ("Dirt",), ("Dirt", "Mud", "Grass", "Asphalt"), ("Rocky Ground",)),
    1: ("Space", ("Platform",), ("Platform", "Dark Platform", "Plating"), ("Solar Array",)),
    3: ("Magma", ("Dirt",), ("Dirt",), ("Lava", "Shale", "Broken Rock")),
    4: ("Water", ("Dirt",), ("Dirt", "Mud", "Jungle"), ("Rocky Ground", "Ruins")),
    5: ("Tar", ("Dirt",), ("Dirt", "Dried Mud", "Sand Dunes"), ("Rocky Ground", "Crags")),
    6: ("Water", ("Snow", "Dirt"), ("Snow", "Moguls", "Dirt", "Grass"), ("Ice", "Rocky Snow")),
    7: ("Water", ("Dirt",), ("Dirt", "Mud", "Crushed Rock", "Flagstones", "Sunken Ground"), ("Crevices",)),
}


def wave(x: float, y: float, seed: float = 0) -> float:
    """해안선을 흔드는 값. -1 에서 1 사이."""
    return (1.2 * math.sin(x * .41 + y * .23 + seed) + math.sin(y * .61 - x * .19 + 2 * seed)
            + .6 * math.sin((x + y) * .83 + 3 * seed)) / 2.8


def blob(x: float, y: float, cx: float, cy: float, rx: float, ry: float, power: float = 2.4) -> float:
    """둥근 모양의 안쪽이면 양수(가장자리까지의 타일 수), 바깥이면 음수."""
    return (1 - (abs((x - cx) / rx) ** power + abs((y - cy) / ry) ** power) ** (1 / power)) * min(rx, ry)


def road(x: float, y: float, points: list[tuple[float, float]], half: float) -> float:
    """꺾은선 길의 안쪽이면 양수."""
    best = 1e9
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / ((dx * dx + dy * dy) or 1)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return half - best


# 타일셋마다 벽으로 쓰는 타일 그룹: (앞면 왼쪽, 앞면 오른쪽, 그 아래 받침 왼쪽, 받침 오른쪽). 왼쪽 그림은 짝수 칸에 온다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}


def is_rect(land, x: int, y: int) -> bool:
    return bool(getattr(land, "rect", lambda x, y: False)(x, y))


def is_wall(land, x: int, y: int) -> bool:
    return bool(getattr(land, "wall", lambda x, y: False)(x, y))


def base(land) -> str:
    """빈 맵을 채울 지형. 모두 네모로 까는 맵이면 아무 지형이나 된다."""
    (w, h) = land.SIZE
    return land.RIM if all(is_rect(land, x, y) for x in range(w) for y in range(h)) else land.VOID


def paint(cli, land) -> None:
    """지형 붓으로 칠한 다음, rect 자리를 타일로 덮는다."""
    types, (w, h) = cli.terrain_types(), land.SIZE

    def ok(x, y, by):
        return all(land.land(min(max(x + dx, 0), w - 1), min(max(y + dy, 0), h - 1))
                   for dx, dy in ((0, 0), (by, 0), (-by, 0), (0, by), (0, -by)))

    # ISOM 붓의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
    dots = [(x, y) for y in range(h) for x in range(0, w, 2) if (x // 2 + y) % 2 == 0 and not is_rect(land, x, y)]
    if dots:
        cli.isom_batch([(x, y, types[land.RIM], 1) for x, y in dots if ok(x, y, 1)])
        cli.isom_batch([(x, y, types[land.floor(x, y)], 1) for x, y in dots if land.floor(x, y) != land.RIM and ok(x, y, 3)])
    if any(is_rect(land, x, y) for x in range(w) for y in range(h)):
        lay(cli, land)


def lay(cli, land) -> None:
    """네모로 까는 자리: 바닥, 벽, 검은 칸."""
    (w, h), tiles, flat, rng = land.SIZE, scmap.tileset_tiles(cli, land.TILESET), {}, random.Random(f"{land.TILESET}:{land.SIZE}")
    for group, name in sorted(scmap.group_terrain_name(land.TILESET).items()):
        flat.setdefault(name, []).append(group)
    pool, grid = {}, cli.tiles(0, 0, w, h)
    left, right, foot_l, foot_r = WALLS.get(land.TILESET, (0, 0, 0, 0))
    solid = lambda g, v: tiles.get(g << 4 | v) and not tiles[g << 4 | v][4]          # 조금도 못 걷는 그림만
    looks = [v for v in range(16) if left and solid(left, v) and solid(right, v) and tiles.get(foot_l << 4 | v) and tiles.get(foot_r << 4 | v)][:4]
    look = {x: rng.choice(looks) for x in range(w)} if looks else {}
    for y in range(h):
        for x in range(w):
            if not is_rect(land, x, y):
                continue
            if is_wall(land, x, y):
                last = not (y + 1 < h and is_wall(land, x, y + 1))
                grid[y][x] = ((foot_r if x % 2 else foot_l) if last else right if x % 2 else left) << 4 | look[x]
            elif not land.land(x, y):
                grid[y][x] = 0                 # 아무것도 없는 검은 칸. 못 걷는다
            else:
                name = land.floor(x, y)
                if name not in pool:           # 가로 두 칸이 한 짝이라 같은 번호를 쓴다. 뒤 번호는 얼룩이 있는 무늬라 드물게만
                    pool[name] = scmap._pair_variants(tiles, flat[name][0], flat[name][1])
                pick = random.Random(f"{x // 2}:{y}:{name}")
                plain = [v for v in pool[name] if v < 5] or pool[name]
                grid[y][x] = flat[name][x % 2] << 4 | pick.choice(plain if pick.random() < .94 else pool[name])
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


def decorate(cli, land, clear: list[tuple[float, float, float, float]], seed: str = "") -> int:
    """걷기를 막지 않는 풀과 돌을 흩는다. clear 는 비워 둘 칸(가운데 x, y, 가로, 세로)이다.

    하나씩 놓으면 맵을 수백 번 열고 닫으므로 자리를 모두 정한 뒤 한 번에 붙인다.
    """
    (w, h), rng = land.SIZE, random.Random(seed)
    safe, kind_of = scmap.doodad_walk_table(land.TILESET), scmap.group_terrain_name(land.TILESET)
    kind = [[kind_of.get(t >> 4) for t in row] for row in cli.tiles(0, 0, w, h)]
    pool: dict[str, list[dict]] = {}
    for d in cli.doodad_catalogue():
        info = safe.get(d["id"], {})
        if info.get("walk") and info.get("tiles") and d["w"] * d["h"] <= 12 and d["kind"] != "Ice":      # 얼음 것은 네모난 눈 바탕이 함께 붙는다
            pool.setdefault(d["kind"], []).append(d)
    used = {(x, y) for cx, cy, bw, bh in clear for x in range(int(cx - bw / 2), int(cx + bw / 2) + 1)
            for y in range(int(cy - bh / 2), int(cy + bh / 2) + 1)}
    density = getattr(land, "density", lambda x, y: .06)
    lines = []
    for y in range(2, h - 5):
        for x in range(2, w - 5):
            choices = pool.get(kind[y][x])
            if not choices or rng.random() > density(x, y):
                continue
            d = rng.choice(choices)
            cells = [(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])]
            if any(c in used or c[0] >= w or c[1] >= h or kind[c[1]][c[0]] != d["kind"] for c in cells):
                continue
            used.update(cells)
            ax, ay = scmap.doodad_anchor(x, y, d["w"], d["h"])
            lines.append((ax, ay, d["id"], d["w"], d["h"]))
    if not lines:
        return 0
    path = cli.path + ".objects"
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"splash-objects 1\n{w} {h}\n")
            for ax, ay, n, dw, dh in lines:
                f.write(f"doodad {ax * 32 + 16 * (dw % 2)} {ay * 32 + 16 * (dh % 2)} {n} 0 1\n")
        cli.edit("object", "paste", cli.path, "0", "0", path, "--install", cli.install)
        cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    finally:
        if os.path.exists(path):
            os.unlink(path)
    cli._tile_grid = None
    return len(lines)
