"""폐허가 된 사원. ㄱ 자로 꺾인 구역 셋이 지그재그로 놓이고, 방은 호수 위의 섬이다."""
import math


def paint(kit):
    wave = lambda t, a, b: a * math.sin(t / b)
    # 구역과 방이 아닌 곳은 물이다
    kit.outside("Water", room_pad=1.5, wave=2)
    # 적이 도는 길은 땅보다 한 단 낮다
    kit.lane("Sunken Ground", 2, down=1)
    # 단 바닥. 높이가 같아 걷는 데 지장이 없다
    kit.zone("Crushed Rock", lambda x, y: abs(x - 24) / 2 + abs(y - 27) < 1.5)
    # 보스 방: 보스 터는 깔린 돌, 들어오는 곳은 부서진 돌
    kit.map("Flagstones", lambda x, y: math.hypot((x - 24) / 1.8, y - 59) < 5)
    kit.map("Crushed Rock", lambda x, y: math.hypot((x - 25) / 2.4, y - 72) < 4 + wave(x, .8, 3))
    kit.map("High Dirt", lambda x, y: math.hypot((x - 39) / 1.4, y - 55) < 3)
    # 뽑는 섬과 고르는 섬, 선물 섬의 마당
    kit.map("Crushed Rock", lambda x, y: math.hypot((x - 73) / 2.2, y - 10.5) < 3)
    kit.map("Flagstones", lambda x, y: math.hypot((x - 74) / 2.6, y - 30) < 3)
    kit.map("Crushed Rock", lambda x, y: math.hypot((x - 76) / 2.4, y - 115) < 3.5)
    kit.flush()
    kit.pads("Flagstones", "Crushed Rock", "Crushed Rock")
    kit.decorate()
