"""우주 정거장. 네 구역이 우주로 갈려 있고 가운데 세로 광장이 있다."""
import math


def paint(kit):
    # 구역과 광장 사이, 구역과 구역 사이는 우주다
    def void(x, y):
        side = abs(x - 64)
        if side <= 16:
            return y < 9 + 3 * math.sin(x / 4) or y > 66 + 3 * math.sin(x / 3)
        return side < 21 or abs(y - 48) < 3
    kit.map("Space", void)
    # 우주에 떠 있는 조각
    for cx, cy, r in ((58, 76, 4), (69, 84, 5), (57, 90, 3)):
        kit.map("Platform", lambda x, y, cx=cx, cy=cy, r=r: abs(x - cx) / 2 + abs(y - cy) < r)
    kit.lane("Low Platform", 2)
    # 단 가운데는 결이 다른 바닥. 높이가 같아 걷는 데 지장이 없다
    kit.zone("Plating", lambda x, y: abs(x - 23) / 2 + abs(y - 21) < 3.5)
    kit.zone("Dark Platform", lambda x, y: abs(x - 23) / 2 + abs(y - 28) < 2.5)
    kit.map("Plating", lambda x, y: abs(x - 64) / 1.3 + abs(y - 29) < 9)
    kit.map("Dark Platform", lambda x, y: abs(x - 64) + abs(y - 55) * 2 < 13)
    kit.map("Solar Array", lambda x, y: abs(x - 54) + abs(y - 20) < 3 or abs(x - 74) + abs(y - 20) < 3)
    kit.flush()
    kit.pads("Dark Platform", "Solar Array", "Plating")
    kit.decorate()
