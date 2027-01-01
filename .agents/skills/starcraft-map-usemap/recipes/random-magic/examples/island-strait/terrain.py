"""섬 사이 뱃길: 북쪽과 남쪽 해안에서 온 적이 가운데 모래톱을 지나 동쪽 나루로 빠져나간다. 동쪽 큰 섬이 부대를 고르는 마을이다."""
from land import block, join, patches, road, rough, where, yard

GATES = [(9, 14), (12, 83)]
CAMP, GOAL = (50, 47), (75, 40)


def layers(w, h):
    north = road([GATES[0], (24, 12), (34, 26), (30, 40), CAMP], 6)
    south = road([GATES[1], (26, 84), (32, 68), (42, 60), CAMP], 5.5)
    out = road([CAMP, (60, 56), (70, 50), GOAL], 5.5)
    fight = join(rough(join(north, south, out), 9, 1.4), yard(*GATES[0], 9, 7), yard(*GATES[1], 9, 7), yard(*CAMP, 14, 10), yard(*GOAL, 6, 5))
    town, docks = rough(yard(110, 27, 19, 23), 4, 1), join(block(97, 65, 14, 11), block(116, 65, 14, 11), block(97, 84, 14, 11), block(116, 84, 14, 11))
    walk = join(fight, town, docks)
    sea = lambda x, y: -walk(x, y)                                                       # 길에서 떨어진 만큼
    return [("Dirt", patches(w, h, sea, 9, 19)), ("Jungle", patches(w, h, sea, 10.5, 19)), ("Dirt", where(w, h, walk)),
            ("Jungle", patches(w, h, fight, 2.4, 12) | patches(w, h, town, 3, 5, .2)), ("Mud", where(w, h, lambda x, y: yard(*CAMP, 14, 10)(x, y) > 4)),
            ("Rocky Ground", where(w, h, lambda x, y: join(yard(*GATES[0], 9, 7), yard(*GATES[1], 9, 7))(x, y) > 3)),
            ("Ruins", where(w, h, lambda x, y: yard(*GOAL, 6, 5)(x, y) > 2))]
