"""세 길이 만나는 오아시스: 타르 호수 가운데 섬이 진지고 흙길 셋이 서로 다른 쪽에서 들어온다. 동쪽 섬들이 뽑는 방이다."""
from land import block, join, patches, road, rough, where, yard

CAMP = (36, 48)
GATES = [(10, 14), (60, 17), (22, 85)]


def layers(w, h):
    roads = join(road([GATES[0], (21, 16), (24, 30), CAMP], 5.5), road([GATES[1], (57, 31), (48, 35), CAMP], 5.5),
                 road([GATES[2], (38, 82), (43, 68), CAMP], 5.5))
    gates, camp = join(*[yard(*g, 8, 6) for g in GATES]), yard(*CAMP, 15, 10)
    fight = join(rough(roads, 21, 1.6), gates, camp)
    rooms = join(*[block(110, y, 28, 13) for y in (12, 36, 84)])
    hall, shops = yard(108, 60, 11, 6), join(*[block(79, y, 12, 11) for y in (33.5, 55.5, 77.5)])
    walk = join(fight, rooms, hall, shops)
    mesa = rough(lambda x, y: min(-fight(x, y) - 8, -rooms(x, y) - 2, -hall(x, y) - 4, -shops(x, y) - 4), 8, 1.5)
    return [("High Dirt", where(w, h, mesa)), ("High Crags", patches(w, h, mesa, 1, 33)), ("Dirt", where(w, h, walk)),
            ("Sand Dunes", patches(w, h, fight, 2.2, 33) | where(w, h, lambda x, y: rooms(x, y) > 3)),
            ("Rocky Ground", where(w, h, lambda x, y: gates(x, y) > 2.4)),
            ("Dried Mud", where(w, h, lambda x, y: camp(x, y) > 4.5 or hall(x, y) > 2.4))]
