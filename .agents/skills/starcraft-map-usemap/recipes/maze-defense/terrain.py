"""지형: 눈 덮인 언덕 사이로 난 낮은 길. 길에서 언덕으로 올라가는 비탈은 없다.

레인 하나(48x64)만 정하고 네 자리로 옮긴다. 오른쪽 두 레인은 좌우로 뒤집고 아래 두 레인은
그대로 내려서 네 사람의 조건을 같게 한다. 좌표는 타일이다.
"""
import math

WIDTH, HEIGHT = 96, 128
LANE = (48, 64)
TILESET = 6                  # Ice
ROAD_RADIUS = 1.3            # 가운데 선에서 이만큼 안의 마름모를 판다. 걷는 폭은 4~6칸이 된다
RIDGE = 44                   # 여기서부터는 두 레인을 가르는 능선이다. 눈으로만 덮고 나무와 바위를 놓는다
SEATS = range(1, 5)


def place(point, seat):
    """레인 안 좌표를 맵 좌표로 옮긴다. seat: 1 왼위, 2 오른위, 3 왼아래, 4 오른아래."""
    x, y = point
    return (WIDTH - x if seat in (2, 4) else x, y + LANE[1] * (seat > 2))


def distance(x, y, line):
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def lines(layout):
    """파야 할 길: 처음부터 쓰는 길과 돌아가는 골짜기."""
    return [layout["road"]] + [[lp["cut"][0], *lp["way"], lp["cut"][1]] for lp in layout["loops"]]


def diamonds():
    """ISOM 마름모의 중심. x 는 짝수이고 x/2+y 도 짝수다."""
    return [(x, y) for y in range(LANE[1] + 1) for x in range(0, LANE[0] + 1, 2) if (x // 2 + y) % 2 == 0]


def layers(layout):
    """그릴 차례대로 (지형 이름, 레인 안 칸). 길을 마지막에 파야 길 폭이 고르다."""
    ways = lines(layout)
    far = {c: min(distance(*c, w) for w in ways) for c in diamonds()}
    return [("High Dirt", [c for c in far if far[c] >= 4.6 and c[0] < RIDGE]),
            ("High Grass", [c for c in far if far[c] >= 7 and c[0] < RIDGE]),
            ("Snow", [c for c in far if far[c] <= ROAD_RADIUS])]


def draw(cli, layout):
    types = cli.terrain_types()
    strokes = []
    for name, cells in layers(layout):
        spots = {place(c, seat) for c in cells for seat in SEATS}
        strokes += [(x, y, types[name], 1) for x, y in sorted(spots, key=lambda c: (c[1], c[0]))
                    if x < WIDTH and y < HEIGHT]
    cli.isom_batch(strokes)
