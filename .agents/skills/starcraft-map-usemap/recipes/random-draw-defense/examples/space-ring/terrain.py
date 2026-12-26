"""우주 정거장. 네 구역 사이로 방 다섯이 세로로 떠 있다."""
import math


def paint(kit):
    # 구역 둘레의 바깥 귀퉁이를 깎고, 방과 방 사이는 우주로 비운다
    kit.outside("Space", room_pad=2.5, zone_pad=-4, wave=.8)
    kit.lane("Low Platform", 2)
    # 단 가운데와 방 바닥은 결이 다르다. 높이가 같아 걷는 데 지장이 없다
    kit.zone("Plating", lambda x, y: abs(x - 23) / 2 + abs(y - 20) < 3.5)
    kit.zone("Dark Platform", lambda x, y: abs(x - 23) / 2 + abs(y - 28) < 2.5)
    kit.map("Plating", lambda x, y: abs(x - 64) / 1.3 + abs(y - 11) < 6)
    kit.map("Dark Platform", lambda x, y: abs(x - 65) / 2 + abs(y - 37) < 4)
    kit.map("Dark Platform", lambda x, y: abs(x - 64) / 2 + abs(y - 56) < 3)
    kit.map("Dark Platform", lambda x, y: abs(x - 64) / 2 + abs(y - 87) < 3)
    kit.flush()
    kit.pads("Solar Array", "Plating", "Plating")
    kit.decorate()
