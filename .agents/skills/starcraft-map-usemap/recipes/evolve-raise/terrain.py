"""지형: 아래에서 위로 물가, 풀밭, 바위터. 사이는 물이고 건널목이 두 곳씩 있다.

세 땅의 바닥이 달라서 어디까지 올라왔는지 눈으로 안다. 좌표는 타일이다.
"""
from __future__ import annotations

import math

SIZE = 96
TILESET = 0                                   # Badlands
SHORE = (48, 80, 42, 13)                      # 가운데 x, y, 가로 반지름, 세로 반지름
MEADOW = (48, 50, 43, 13)
ROCKS = (48, 18, 41, 13)
PONDS = ((48, 49.5, 8.5, 4), (32, 21, 4.5, 2.2), (66, 21, 4.5, 2.2), (20, 87, 3.5, 1.6), (77, 87, 3.5, 1.6))
FORDS = ((26, 58, 73), (70, 58, 73), (16, 23, 46), (80, 23, 46))   # x, 위, 아래


def _wave(x: float, y: float) -> float:
    return (1.2 * math.sin(x * .41 + y * .23) + math.sin(y * .61 - x * .19)
            + .6 * math.sin((x + y) * .83)) / 2.2


def _blob(x, y, cx, cy, rx, ry) -> float:
    """안쪽이면 양수. 납작한 네모에 가까운 둥근 모양이다."""
    return (1 - (abs((x - cx) / rx) ** 3 + abs((y - cy) / ry) ** 3) ** (1 / 3)) * min(rx, ry)


def land(x: int, y: int) -> bool:
    w = _wave(x, y)
    if any(_blob(x, y, *p) + .5 * w > 0 for p in PONDS):
        return False
    if any(_blob(x, y, *z) + 1.1 * w > 0 for z in (SHORE, MEADOW, ROCKS)):
        return True
    return any(top <= y <= low and abs(x - fx) < 4.6 + .6 * w for fx, top, low in FORDS)


def floor(x: int, y: int) -> str:
    """걷는 땅의 바닥 이름."""
    n = math.sin(x * .27 + 1.3) + math.sin(y * .33 + x * .13)
    if y >= 66:
        return "Mud" if n > -.35 else "Dirt"
    if y >= 34:
        return "Grass" if n > -.75 else "Dirt"
    return "Rocky Ground" if n > -.45 else "Dirt"


def paint(cli) -> None:
    types = cli.terrain_types()

    def ok(x, y, by):
        return all(land(min(max(x + dx, 0), SIZE - 1), min(max(y + dy, 0), SIZE - 1))
                   for dx, dy in ((0, 0), (by, 0), (-by, 0), (0, by), (0, -by)))

    # ISOM 붓의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
    dots = [(x, y) for y in range(SIZE) for x in range(0, SIZE, 2) if (x // 2 + y) % 2 == 0]
    cli.isom_batch([(x, y, types["Dirt"], 1) for x, y in dots if ok(x, y, 1)])
    cli.isom_batch([(x, y, types[floor(x, y)], 1) for x, y in dots
                    if ok(x, y, 3) and floor(x, y) != "Dirt"])
