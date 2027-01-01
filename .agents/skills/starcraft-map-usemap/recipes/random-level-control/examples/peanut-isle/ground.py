"""가운데에 비스듬히 누운 땅콩 모양 섬 하나. 적은 그 허리에 뭉쳐 있고, 편대는 아래쪽 물 위에서 올라간다."""
from kit import blob, both, cut, inside, join, patches, rough

TILESET, BASE, BORDER = "Desert", "Tar", "Crags"
ARENA, COLUMNS, GAP = (40, 60), 4, 4        # 세로로 긴 싸움터를 4칸씩 두 줄
START, HOME = (27, 54), (6, 52)
SPOTS = {"mid": (20, 21), "nw": (13, 15), "n": (21, 15), "s": (21, 27), "se": (29, 24)}     # 맨 앞이 적이 뭉치는 곳


def layers():
    land = rough(cut(join(blob(14, 16, 9.5, 8), blob(26, 26, 9.5, 8), blob(20, 21, 8, 9)),
                     blob(8, 28, 4, 3), blob(33, 14, 4, 3)), 1.1, seed=2)
    home = rough(blob(10.5, 53.2, 9, 4.6), .4, seed=5)
    return [("Dirt", join(land, home)),
            ("Sand Dunes", both(inside(land, 2), patches(4, .6))),
            ("Dried Mud", both(inside(land, 2), patches(9, .35)))]
