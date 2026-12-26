"""화산: 아래쪽 골짜기 셋에서 태어나 산등성이를 지나 꼭대기로 오른다. 꼭대기 옆 끊긴 분화구에 주인이 산다. 맨 아래는 대기실이다."""
import math

from terrain import blob, road, wave

TILESET = 3                                   # Ashworld
SIZE = (128, 128)
VOID, RIM = "Magma", "Dirt"

VALLEYS = ((21, 79, 16, 15), (63, 81, 15, 13), (106, 79, 17, 15))
RIDGE = (63, 47, 57, 10)
PEAK = (40, 16, 34, 12)
CRATER = (104, 17, 14, 11)
TRAILS = (((24, 68), (20, 54)), ((60, 71), (68, 52)), ((108, 68), (100, 52)), ((22, 42), (16, 24)), ((66, 42), (60, 22)))
VENTS = ((38, 47, 4, 2), (84, 45, 5, 2.2), (55, 40, 2.6, 1.8), (18, 82, 3, 2), (64, 84, 3, 1.8), (110, 76, 3.4, 2),
         (30, 13, 3.4, 2), (48, 19, 3, 2), (104, 52, 2.4, 1.6))
ROOMS = ((31, 117.5, 34, 15.5), (98, 117, 29, 12))


def land(x, y):
    w = wave(x, y, 1.7)
    if y > 99:
        return any(blob(x, y, *r, 3.5) + 1.2 * w > 0 for r in ROOMS)
    if any(blob(x, y, *v) + .4 * w > 0 for v in VENTS):
        return False
    return (blob(x, y, *CRATER) + .8 * w > 0 or any(blob(x, y, *z) + 1.5 * w > 0 for z in (*VALLEYS, RIDGE, PEAK))
            or any(road(x, y, t, 4.6) + w > 0 for t in TRAILS))


def floor(x, y):
    n, m = math.sin(x * .23 + .4) + math.sin(y * .37 - x * .11), wave(x * .6, y * .6, 3)
    if y > 99:
        return "Broken Rock" if x > 66 and n > .3 else "Dirt"
    if blob(x, y, *CRATER) > -2:
        return "Lava" if n > -.2 else "Broken Rock"
    if y > 62:
        return "Shale" if n > -.5 else "Broken Rock" if m > .3 else "Dirt"
    if y > 32:
        return "Lava" if m > .45 else "Broken Rock" if n > -.6 else "Dirt"
    return "Lava" if n > .1 else "Shale" if m > .1 else "Dirt"


def density(x, y):
    return .04 if y > 100 else .3
