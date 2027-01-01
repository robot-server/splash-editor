"""말굽 모양 섬. 적은 안쪽 깊은 곳에 뭉쳐 있고, 아래로 열린 물길로 들어가면 가깝지만 양팔에서도 맞는다."""
from kit import blob, both, cut, inside, join, patches, rough

TILESET, BASE, BORDER = "Twilight", "Water", "Flagstones"
ARENA, COLUMNS, GAP = (60, 44), 4, 4        # 가로로 긴 싸움터를 4칸씩 두 줄
START, HOME = (45, 37), (8, 36)
SPOTS = {"back": (30, 13), "west": (20, 15), "east": (40, 15), "warm": (17, 21), "earm": (43, 21)}          # 맨 앞이 적이 뭉치는 곳


def layers():
    land = rough(cut(blob(30, 17, 19, 11), blob(30, 27, 7.5, 10)), 1.1, seed=7)
    home = rough(blob(12.5, 37.3, 9, 4), .4, seed=1)
    return [("Dirt", join(land, home)),
            ("Crushed Rock", both(inside(land, 2.2), patches(3, .55))),
            ("Mud", both(inside(land, 2), patches(12, .42)))]
