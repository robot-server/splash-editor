"""양쪽 강둑을 다리 둘로 이은 땅. 가운데 웅덩이 둘과 아래쪽 물이 쉬는 자리다."""
from kit import blob, both, cut, inside, join, patches, path, rough

TILESET, BASE, BORDER = "Desert", "Tar", "Crags"
ARENA, COLUMNS, GAP = (40, 60), 3, 4        # 세로로 긴 싸움터를 3칸씩 두 줄
START, HOME = (27, 54), (6, 52)
SPOTS = {"nw": (10, 9), "ne": (30, 10), "w": (8, 24), "e": (30, 25), "sw": (9, 39), "se": (30, 38)}


def layers():
    banks = join(path([(10, 9), (9, 24), (9, 40)], 9), path([(30, 10), (30, 25), (29, 39)], 9),
                 path([(10, 8), (30, 9)], 7), path([(8, 24), (20, 27), (30, 25)], 6), blob(9, 39, 7, 6), blob(29.5, 38, 6.5, 6))
    land = rough(banks, 1.2, seed=2)
    home = rough(blob(10.5, 53.2, 9, 4.6), .4, seed=5)
    return [("Dirt", join(land, home)),
            ("Sand Dunes", both(inside(land, 2), patches(4, .6))),
            ("Dried Mud", both(inside(land, 2), patches(9, .35))),
            ("Crags", join(blob(13, 25, 3.4, 2.8), blob(26, 26, 3.4, 2.8)))]
