"""늪: 큰 호수를 빙 두른 고리 땅에 네 구역이 있고, 호수 한가운데 섬에 주인이 산다. 오른쪽 띠는 대기실이다."""
import math

from terrain import blob, road, wave

TILESET = 0                                   # Badlands
SIZE = (128, 128)
VOID, RIM = "Water", "Dirt"

LOBES = ((50, 19, 34, 15), (84, 64, 12.5, 27), (50, 109, 34, 15), (15.5, 64, 12.5, 27))    # 북 동 남 서
PASSES = (((72, 26), (85, 46)), ((85, 82), (72, 102)), ((28, 102), (15, 82)), ((15, 46), (28, 26)))
PONDS = ((52, 15, 6, 2.6), (32, 27, 3, 2), (70, 12, 3.4, 2), (88, 66, 2.4, 6), (84, 47, 2, 1.8),
         (47, 113, 6, 2.6), (66, 104, 3.2, 2), (29, 112, 3, 2), (13, 61, 2.2, 5), (16, 80, 2.2, 1.8))
ISLAND = (50, 64, 11.5, 13)
ROOMS = ((117, 35, 12, 42), (117, 101, 12, 27))


def land(x, y):
    if x > 102:
        return any(blob(x, y, *r, 5) + 1.3 * wave(x, y) > 0 for r in ROOMS)
    if any(blob(x, y, *p) + .5 * wave(x, y, 2) > 0 for p in PONDS):
        return False
    w = wave(x, y)
    return (blob(x, y, *ISLAND) + .9 * w > 0 or any(blob(x, y, *z) + 1.6 * w > 0 for z in LOBES)
            or any(road(x, y, p, 5) + w > 0 for p in PASSES))


def floor(x, y):
    n, m = math.sin(x * .27 + 1.3) + math.sin(y * .33 + x * .13), wave(x * .7, y * .7, 5)
    if x > 102:
        return "Rocky Ground" if n > .5 else "Dirt"
    if blob(x, y, *ISLAND) > -2:
        return "Rocky Ground" if n > -.6 else "Mud" if m > .2 else "Dirt"
    best = max(range(4), key=lambda k: blob(x, y, *LOBES[k]))
    main, spot = (("Rocky Ground", "Grass"), ("Grass", "Mud"), ("Mud", "Grass"), ("Mud", "Rocky Ground"))[best]
    return spot if m > .38 else main if n > -.7 else "Dirt"


def density(x, y):
    if x > 102:
        return .05
    edge = any(not land(x + i, y + j) for i, j in ((4, 0), (-4, 0), (0, 4), (0, -4)))
    return .5 if edge else .16
