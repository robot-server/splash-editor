"""눈 덮인 고원에 파인 협곡. 길은 낮고 유닛이 서는 언덕은 높다. 비탈은 없다.

왼쪽 위 레인(48x64) 하나만 정하고 좌우로 뒤집고 아래로 내려 네 레인을 만든다. 가운데 기둥은 코인을 놓는 뜰이다.
"""
from brush import Land, mirror

LANE_HIGH = 64
CARVE = 1.3                  # 길 가운데 선에서 이만큼 안의 마름모를 판다. 걷는 폭은 4~6칸이 된다
ROAD = [(-2, 5), (40, 5), (40, 12), (21, 12), (21, 19), (40, 19), (40, 29), (21, 29), (21, 36), (40, 36),
        (40, 46), (21, 46), (21, 53), (40, 53), (40, 60), (-2, 60)]
PLAZA = (52, 38, 76, 90)     # 뜰
POOLS = [(64, 28), (64, 100)]


def draw(cli, design):
    land, fold = Land(cli, design), mirror(design.wide, LANE_HIGH)
    x0, y0, x1, y1 = PLAZA

    def lane(cells):
        return [(x, y) for x, y in cells if min(x, design.wide - x) < 42 and y < design.high]
    land.paint("High Dirt", lane(land.beyond(ROAD, 4.6, fold)))
    land.paint("High Grass", lane(land.beyond(ROAD, 7, fold)))
    land.paint("High Dirt", land.box(x0, y0, x1, y1))
    land.paint("High Grass", land.box(x0 + 6, y0 + 5, x1 - 6, y1 - 5))
    land.paint("High Water", [(x, y) for x, y in land.spots for a, b in POOLS if abs(x - a) / 2 + abs(y - b) <= 5])
    land.paint("Snow", [(x, y) for x, y in land.near(ROAD, CARVE, fold) if y < design.high])          # 길을 마지막에 파야 폭이 고르다
    land.done()
