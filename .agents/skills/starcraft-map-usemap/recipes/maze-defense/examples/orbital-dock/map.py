"""우주 정거장. 곧은 통로를 타일로 깔고, 사이의 빈 우주가 벽 노릇을 한다.

64x46칸 레인 둘을 나란히 놓는다. 레인마다 가운데 위에 문이 둘 있고, 두 통로가 양쪽 방벽을 돌아 내려와 아래에서 하나로 만난다.
유닛은 가운데 기둥과 양쪽으로 뻗은 네 팔 위에 선다. 팔 끝에 서면 위아래 통로가 모두 닿는다.
"""
from brush import Land

LANE = 64
# 레인 왼쪽 절반의 통로. 오른쪽 절반은 뒤집어 쓴다
HALF = [(2, 2, 25, 5), (2, 6, 5, 13), (2, 14, 25, 17), (22, 18, 25, 23), (2, 20, 25, 23), (2, 24, 5, 31), (2, 32, 31, 35)]
TAIL = [(30, 36, 33, 45)]                                    # 두 통로가 만나 나가는 곳
STAND = [(8, 8, 55, 11), (8, 26, 55, 29), (28, 8, 35, 29)]   # 유닛이 서는 팔과 기둥
DECK = [(40, 54, 87, 91), (8, 58, 39, 71), (88, 58, 119, 71)]        # 가운데 갑판과 양쪽 작업장
PANELS = [(44, 58, 49, 61), (78, 58, 83, 61), (44, 84, 49, 87), (78, 84, 83, 87)]
DRIFT = [(10, 78, 21, 83), (24, 86, 33, 91), (4, 88, 15, 91), (106, 78, 117, 83), (94, 86, 103, 91), (112, 88, 123, 91), (26, 76, 31, 79), (96, 76, 101, 79)]      # 떠다니는 태양판


def flip(box):
    x0, y0, x1, y1 = box
    return LANE - 1 - x1, y0, LANE - 1 - x0, y1


def draw(cli, design):
    land = Land(cli, design)

    def lanes(boxes):
        return [(x0 + ox, y0, x1 + ox, y1) for ox in (0, LANE) for x0, y0, x1, y1 in boxes]
    land.lay("Plating", lanes(HALF + [flip(b) for b in HALF] + TAIL))
    land.lay("Dark Platform", lanes(STAND))
    land.lay("Platform", DECK)
    land.lay("Plating", [(46, 66, 81, 81)])
    land.lay("Dark Platform", [(58, 54, 69, 91)])
    land.lay("Solar Array", PANELS + DRIFT)
