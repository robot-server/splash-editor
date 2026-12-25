"""해 질 녘 야영지: 두 길이 물가 들판에서 만나고, 남쪽의 좁은 목을 지나면 진지다. 북쪽 절벽 안에 뽑는 방이 있다."""
from land import block, join, patches, road, rough, shore, where, yard

ROOMS = [12, 36, 60, 84]                             # 방 가운데의 x


def layers(w, h):
    rooms = join(*[join(yard(c, 13, 6.8, 4), block(c, 6.5, 13.2, 8)) for c in ROOMS])
    hall, camp = yard(48, 28, 10, 6), yard(48, 98, 14, 9.5)
    gates = join(yard(13, 48, 8, 6), yard(83, 48, 8, 6))
    roads = join(road([(13, 48), (20, 58), (34, 66), (48, 74)], 6), road([(83, 48), (78, 60), (64, 66), (48, 74)], 6))
    plain = rough(join(roads, yard(48, 72, 21, 9), road([(48, 74), (45, 84), (48, 96)], 6.5)), 4, 2)
    fight = join(plain, gates, camp)
    walk = join(fight, rooms, hall)
    river = shore(w, h, fight, 0, 5, 4)
    towers = where(w, h, lambda x, y: any(a - 1 <= x <= a + 11 for a in (3, 17, 67, 81)) and 21 <= y <= 30 and walk(x, y) < 0)
    return [("High Crushed Rock", patches(w, h, lambda x, y: -walk(x, y), 5, 13)), ("High Flagstones", towers),
            ("Water", {c for c in river if 54 < c[1] < 92}), ("Dirt", where(w, h, walk)), ("Crushed Rock", patches(w, h, fight, 2, 13)),
            ("Mud", where(w, h, lambda x, y: gates(x, y) > 2.4 or rooms(x, y) > 1.8 and y < 10)),
            ("Flagstones", where(w, h, lambda x, y: hall(x, y) > 2.7 or camp(x, y) > 2.8))]
