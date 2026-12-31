"""우주 정거장: 네모난 방 여덟 개를 곧은 복도로 이었다. 모두 타일로 깔고 방 사이는 검은 우주다. 맨 아래 긴 방이 대기실이다."""
TILESET = 2                                   # Installation
SIZE = (96, 96)
VOID, RIM = "Bottomless Pit", "Substructure"

# 방: 왼쪽, 위, 가로, 세로, 바닥
ROOMS = {"cage": (4, 4, 24, 20, "Floor"), "samples": (36, 4, 22, 16, "Substructure Plating"), "cold": (66, 4, 26, 22, "Plating"),
         "hall": (34, 28, 26, 20, "Substructure"), "garden": (4, 32, 22, 22, "Substructure Panels"), "drain": (68, 34, 24, 20, "Floor"),
         "burner": (4, 62, 28, 14, "Substructure Plating"), "hangar": (40, 56, 34, 18, "Plating"), "waiting": (4, 82, 40, 12, "Floor")}
HALLS = ((28, 10, 8, 6), (58, 8, 8, 6), (12, 24, 6, 8), (44, 20, 6, 8), (78, 26, 6, 8), (26, 38, 8, 6), (60, 38, 8, 6), (12, 54, 6, 8),
         (32, 64, 8, 6), (48, 48, 6, 8), (68, 54, 6, 2))
# 방 안의 기계와 기둥
BLOCKS = ((12, 10, 2, 8), (20, 10, 2, 8), (42, 8, 4, 2), (50, 12, 4, 2), (74, 10, 4, 4), (82, 16, 4, 4), (42, 34, 4, 4), (50, 40, 4, 4),
          (10, 38, 8, 2), (10, 46, 8, 2), (76, 40, 2, 8), (84, 40, 2, 8), (12, 67, 4, 3), (22, 67, 4, 3), (48, 62, 8, 2), (60, 66, 8, 2))


def inside(x, y, box):
    return box[0] <= x < box[0] + box[2] and box[1] <= y < box[1] + box[3]


def land(x, y):
    return any(inside(x, y, b) for b in (*ROOMS.values(), *HALLS)) and not any(inside(x, y, b) for b in BLOCKS)


def floor(x, y):
    for x0, y0, w, h, name in ROOMS.values():
        if inside(x, y, (x0, y0, w, h)):       # 방 가장자리 한 줄은 다른 바닥이라 방의 모양이 보인다
            return name if inside(x, y, (x0 + 1, y0 + 1, w - 2, h - 2)) else "Substructure"
    return "Substructure"


def rect(x, y):
    return True


def density(x, y):
    return .05
