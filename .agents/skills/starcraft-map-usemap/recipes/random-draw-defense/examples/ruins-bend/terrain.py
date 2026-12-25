"""폐허가 된 사원. ㄱ 자로 꺾인 구역 셋이 지그재그로 놓이고 그 사이에 광장과 호수가 있다."""
import math


def paint(kit):
    wave = lambda t, a, b: a * math.sin(t / b)
    # 비는 두 귀퉁이는 물이다. 둥글게 파이고 가운데 섬이 있다
    lakes = ((74, 20, 19, 15), (76, 108, 16, 15))
    kit.map("Water", lambda x, y: any(
        ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 < 1 + .18 * math.sin(3 * math.atan2(y - cy, x - cx))
        for cx, cy, rx, ry in lakes))
    kit.map("Dirt", lambda x, y: math.hypot((x - 70) / 1.5, y - 22) < 4 or math.hypot((x - 79) / 1.5, y - 106) < 4)
    # 적이 도는 길은 땅보다 한 단 낮다
    kit.lane("Sunken Ground", 2, down=1)
    # 단 바닥. 높이가 같아 걷는 데 지장이 없다
    kit.zone("Crushed Rock", lambda x, y: abs(x - 24) / 2 + abs(y - 27) < 1.5)
    # 광장: 보스 터와 둘레
    kit.map("Crushed Rock", lambda x, y: math.hypot((x - 25) / 1.7, y - 57) < 7 + wave(x, 1, 3))
    kit.map("Flagstones", lambda x, y: math.hypot((x - 25) / 1.9, y - 76) < 5)
    kit.map("High Dirt", lambda x, y: math.hypot((x - 5) / 1.4, y - 50) < 3.5 or math.hypot((x - 5) / 1.4, y - 78) < 4)
    kit.flush()
    kit.pads("Crushed Rock", "Flagstones", "Crushed Rock")
    kit.decorate()
