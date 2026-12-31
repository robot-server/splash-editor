"""호수를 두른 고리 땅. 편대는 호수 가운데 섬에서 나오고 적은 사방에 있다."""
from kit import blob, both, inside, join, patches, ring, rough

TILESET, BASE, BORDER = "Twilight", "Water", "Flagstones"
ARENA, COLUMNS, GAP = (60, 44), 2, 4        # 가로로 긴 싸움터를 2칸씩 두 줄
START, HOME = (30, 20), (24, 21)
SPOTS = {"n": (30, 7), "ne": (48, 12), "se": (49, 33), "s": (30, 37), "sw": (13, 32), "nw": (11, 11)}


def layers():
    land = rough(ring(30, 22, 21.5, 15, 9), 1.3, seed=7)
    home = rough(blob(30, 22.5, 9, 3.6), .4, seed=1)
    return [("Dirt", join(land, home)),
            ("Crushed Rock", both(inside(land, 2.2), patches(3, .55))),
            ("Flagstones", join(blob(14, 12, 3.5, 3), blob(46, 32, 3.5, 3), blob(30, 37, 3, 2.4))),
            ("Mud", both(inside(land, 2), patches(12, .42)))]
