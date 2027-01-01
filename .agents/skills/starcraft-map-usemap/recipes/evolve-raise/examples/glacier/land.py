"""빙하: 가운데 언 호수를 둘러싸고 눈밭 다섯 곳이 바퀴살처럼 이어진다. 아래 왼쪽과 오른쪽의 끊긴 땅이 대기실이다."""
import math

from terrain import blob, road, wave

TILESET = 6                                   # Ice
SIZE = (128, 128)
VOID, RIM = "Water", "Snow"

LAKE = (64, 56, 17, 13)
FIELDS = ((22, 19, 18, 12), (64, 15, 15, 9), (106, 19, 18, 12), (16, 62, 11, 14), (112, 62, 12, 14), (66.5, 101, 10, 13))
SPOKES = (((34, 26), (52, 46)), ((64, 22), (64, 46)), ((94, 26), (76, 46)), ((24, 60), (50, 57)), ((103, 60), (78, 57)), ((64, 66), (66, 90)),
          ((20, 30), (17, 50)), ((108, 30), (111, 50)))
HOLES = ((24, 15, 3.4, 2), (64, 58, 4, 2.6), (104, 23, 3, 2), (15, 66, 2.2, 3.4), (113, 58, 2.4, 3.2), (66, 100, 2.6, 1.8))
WAIT = ((19.5, 109.5, 20, 17.5), (108.5, 109, 18, 16))


def land(x, y):
    w = wave(x, y, .6)
    if y > 88 and (x < 44 or x > 84):
        return any(blob(x, y, *r, 6) + .8 * w > 0 for r in WAIT)
    if any(blob(x, y, *p) + .4 * w > 0 for p in HOLES):
        return False
    return (blob(x, y, *LAKE) + 1.2 * w > 0 or any(blob(x, y, *f) + 1.6 * w > 0 for f in FIELDS) or any(road(x, y, s, 4.4) + w > 0 for s in SPOKES))


def floor(x, y):
    n, m = math.sin(x * .31 - .8) + math.sin(y * .27 + x * .09), wave(x * .5, y * .5, 2)
    if y > 88 and (x < 44 or x > 84):
        return "Moguls" if x > 84 and n > .4 else "Snow"
    if blob(x, y, *LAKE) > -1:
        return "Ice" if n > -1.1 else "Snow"
    if x < 40:
        return "Rocky Snow" if n > -.2 else "Moguls" if m > .1 else "Snow"
    if x > 88:
        return "Dirt" if n > .2 else "Rocky Snow" if m > .2 else "Snow"
    return "Moguls" if n > -.1 else "Grass" if m > .35 else "Snow"


def density(x, y):
    return .05 if y > 88 and (x < 44 or x > 84) else .22
