"""화산. 비스듬한 능선을 파서 낸 마름모 소용돌이 길이 가운데 바위를 두 바퀴 감아 돈다.

96x96칸에 레인이 하나다. 길은 붓의 결(가로 2칸에 세로 1칸)을 따라 비스듬히 흐르고, 유닛은 가운데 높은 바위에 선다.
아래쪽 평지가 코인을 놓는 뜰이다.
"""
from brush import Land, away

MID = (48, 34)
# 왼쪽에서 들어와 바깥 고리를 돌고, 안쪽 고리를 돌아 가운데 바위 앞에서 끝난다. 나란한 길은 세로로 9칸 떨어져 있다
ROAD = [(0, 13), (24, 25), (48, 13), (90, 34), (48, 55), (15, 38.5), (48, 22), (72, 34), (48, 46), (33, 38.5)]
REEF = [(12, 3, 9, 4), (88, 9, 9, 6), (6, 56, 8, 5), (90, 58, 7, 5)]          # 귀퉁이에 드러난 땅
YARD = [(48, 81, 42, 13)]              # 뜰: 가운데 x, y 와 반쪽 가로·세로


def ring(x, y, r):
    """가운데에서 마름모 거리로 r 안."""
    return abs(x - MID[0]) / 2 + abs(y - MID[1]) <= r


def draw(cli, design):
    land = Land(cli, design)
    ridge = [(x, y) for x, y in land.spots if (ring(x, y, 26) or away(x, y, ROAD[:2]) < 5) and y < 63]
    land.paint("High Dirt", ridge)
    land.paint("High Shale", [(x, y) for x, y in ridge if not ring(x, y, 22)])
    land.paint("High Lava", [(x, y) for x, y in ridge if ring(x, y, 18) and not ring(x, y, 16)])
    land.paint("High Shale", [(x, y) for x, y in ridge if ring(x, y, 6)])
    land.paint("Dirt", land.ovals(REEF))
    land.paint("Shale", land.ovals(REEF, 3))
    land.paint("Magma", land.box(0, 25, 9, 48))          # 왼쪽 끝을 끊어 유닛이 바깥 능선으로 나가지 못하게 한다
    land.paint("Dirt", land.ovals(YARD))
    land.paint("Shale", [(x, y) for x, y in land.ovals(YARD, 5) if x > 36])          # 왼쪽은 건물이 서는 흙으로 남긴다
    land.paint("Dirt", land.near(ROAD, 1.5))
    land.done()
