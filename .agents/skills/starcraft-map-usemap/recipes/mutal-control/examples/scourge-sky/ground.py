"""넓은 용암 하늘. 네 귀퉁이에 작은 섬이 있고 가운데 섬에서 나온다. 적은 귀퉁이 섬과 네 끝에서 온다."""
from kit import blob, both, cut, diamond, inside, join, patches, rough

TILESET, BASE, BORDER = "Ash World", "Magma", "Shale"
ARENA, COLUMNS, GAP = (76, 60), 3, 4
START, HOME = (38, 25), (35, 29)
SPOTS = {"nw": (15, 13), "ne": (60, 14), "sw": (16, 45), "se": (59, 46), "n": (38, 5), "s": (38, 54), "w": (5, 29), "e": (70, 30)}


def layers():
    isles = join(diamond(15, 13, 11, 9), blob(60, 14, 9, 7), blob(16, 45, 9, 7.5), diamond(59, 46, 12, 9))
    home = diamond(38, 30, 12, 8)
    land = rough(join(isles, home), .9, seed=7)
    nests = [blob(x, y, 5, 4) for x, y in [*(SPOTS[k] for k in ("nw", "ne", "sw", "se")), (37, 31)]]     # 포자와 하이브가 서는 흙. 셰일에는 못 짓는다
    return [("Dirt", land), ("Shale", cut(both(inside(land, 1), patches(3, .75)), *nests)), ("Broken Rock", cut(both(inside(isles, 1.2), patches(8, .7)), *nests))]
