"""눈 덮인 고원에 파인 협곡. 길은 낮고 유닛이 서는 언덕은 높다. 비탈은 없다.

왼쪽 위 레인(48x64) 하나만 정하고 좌우로 뒤집고 아래로 내려 네 레인을 만든다. 가운데 기둥은 코인을 놓는 뜰이다.
"""
import math

LANE_HIGH = 64
CARVE = 1.3                  # 길 가운데 선에서 이만큼 안의 마름모를 판다. 걷는 폭은 4~6칸이 된다
ROAD = [(-2, 5), (40, 5), (40, 12), (21, 12), (21, 19), (40, 19), (40, 29), (21, 29), (21, 36), (40, 36),
        (40, 46), (21, 46), (21, 53), (40, 53), (40, 60), (-2, 60)]
PLAZA = (52, 38, 76, 90)     # 뜰
POOLS = [(64, 28), (64, 100)]


def away(x, y, line):
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def draw(cli, design):
    wide, high = design.wide, design.high
    # ISOM 마름모의 중심. x 는 짝수이고 x/2+y 도 짝수다
    spots = [(x, y) for y in range(high + 1) for x in range(0, wide + 1, 2) if (x // 2 + y) % 2 == 0]
    far = {(x, y): away(min(x, wide - x), y % LANE_HIGH, ROAD) if y < high else 9 for x, y in spots}
    x0, y0, x1, y1 = PLAZA

    def side(x):
        return min(x, wide - x)
    layers = [
        ("High Dirt", [c for c in spots if side(c[0]) < 42 and far[c] >= 4.6]),
        ("High Grass", [c for c in spots if side(c[0]) < 42 and far[c] >= 7]),
        ("High Dirt", [(x, y) for x, y in spots if x0 <= x <= x1 and y0 <= y <= y1]),
        ("High Grass", [(x, y) for x, y in spots if x0 + 6 <= x <= x1 - 6 and y0 + 5 <= y <= y1 - 5]),
        ("High Water", [(x, y) for x, y in spots for a, b in POOLS if abs(x - a) / 2 + abs(y - b) <= 5]),
        ("Snow", [c for c in spots if far[c] <= CARVE]),          # 길을 마지막에 파야 폭이 고르다
    ]
    kinds = cli.terrain_types()
    cli.isom_batch([(x, y, kinds[name], 1) for name, cells in layers for x, y in cells])
