"""해 질 녘 야영지: 두 길이 물가 들판에서 만나고, 남쪽의 좁은 목을 지나면 진지다. 북쪽 절벽 안에 뽑는 방이 있다."""
from land import block, join, patches, road, rough, shore, where, yard

ROOMS = [12, 36, 60, 84]                             # 방 가운데의 x


def layers(w, h):
    rooms = join(*[join(yard(c, 13, 6.8, 4), block(c, 6.5, 13.2, 8)) for c in ROOMS])
    hall, camp = yard(48, 28, 10, 6), yard(48, 108, 14, 9.5)
    gates = join(yard(13, 54, 8, 6), yard(83, 54, 8, 6))
    roads = join(road([(13, 54), (20, 64), (34, 72), (48, 80)], 6), road([(83, 54), (78, 66), (64, 72), (48, 80)], 6))
    plain = rough(join(roads, yard(48, 78, 21, 9), road([(48, 80), (44, 92), (48, 106)], 6.5)), 4, 2)
    fight = join(plain, gates, camp)
    walk = join(fight, rooms, hall)
    river = shore(w, h, fight, 0, 5, 4)
    towers = where(w, h, lambda x, y: any(a - 1 <= x <= a + 11 for a in (3, 17, 67, 81)) and 21 <= y <= 41 and walk(x, y) < -2)
    return [("High Crushed Rock", patches(w, h, lambda x, y: -walk(x, y), 5, 13)), ("High Flagstones", towers),
            ("Water", {c for c in river if 60 < c[1] < 102}), ("Dirt", where(w, h, walk)), ("Crushed Rock", patches(w, h, fight, 2, 13)),
            ("Mud", where(w, h, lambda x, y: gates(x, y) > 2.4 or rooms(x, y) > 1.8 and y < 10)),
            ("Flagstones", where(w, h, lambda x, y: hall(x, y) > 2.7 or camp(x, y) > 2.8))]
