"""연못 두 개를 도는 8자 길. 적은 길이 만나는 가운데에 뭉쳐 있고, 벌처는 왼쪽 끝에서 나와 어느 쪽으로든 돈다."""
from kit import blob, both, eight, inside, join, patches, rough

TILESET, BASE, BORDER = "Jungle", "Water", "Ruins"
ARENA, COLUMNS, GAP = (60, 52), 4, 4
START, HOME = (10, 21), (24, 44)
SPOTS = {"cross": (30, 21), "top": (40, 10), "bottom": (36, 33), "far": (46, 30)}      # 맨 앞이 적이 뭉치는 곳


def layers():
    road = rough(join(eight(30, 21, 10.5, 12.5, 7), blob(30, 21, 5.5, 7)), .4, seed=4)
    home = rough(blob(29.5, 46.2, 9.5, 4), .4, seed=3)
    return [("Dirt", join(road, home)),
            ("Jungle", both(inside(road, 1), patches(6, .55))),
            ("Mud", both(inside(road, .8), patches(13, .4)))]
