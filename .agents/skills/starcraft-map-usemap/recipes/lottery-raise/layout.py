"""맵의 땅: 가운데 마을, 뽑기 무대, 강화 작업장, 그리고 사냥터나 보스가 들어갈 섬 여섯.

섬끼리는 타르로 끊겨 있고 비콘으로만 오간다. 그래서 몬스터가 마을로 새지 않고, 길을 잃거나
끼는 일이 없다. 좌표는 모두 타일이다. 섬 5·6 은 여분이라 단계가 그 섬을 쓸 때만 땅이 생기고,
그때 맵 높이가 96 에서 128 로 늘어난다.
"""
from __future__ import annotations

import math
import random

W = 128
TILESET = 5                                     # 사막
DIRT, HIGH, MUD, TAR, DUNES, CRAGS, ROCKY, COMPOUND = 2, 3, 4, 5, 8, 11, 15, 16
SEA = "Tar"                                     # 걸을 수 없는 지형이어야 한다

# 섬 하나 = 타원 여러 개의 합집합 (중심 x, y, 반지름 x, y)
HOME = {
    "village": [(64, 48, 23, 13), (51, 42, 10, 8), (78, 42, 10, 8), (64, 39, 18, 7), (48, 55, 7, 5), (80, 55, 7, 5)],
    "stage": [(51, 19, 5, 4), (59, 18, 6, 4), (67, 18, 6, 4), (74, 19, 6, 5)],
}
SHOP_LAND = (48, 73, 32, 15)
# 사람마다 한 칸. 왼쪽 위 모서리이고 걸어갈 일 없이 건물만 누른다.
SHOP_SIZE = (14, 6)
SHOPS = [(49, 74), (65, 74), (49, 81), (65, 81)]
STAGE = (46, 13, 36, 12)                        # 단상 넷을 모두 덮는다

# 섬 안의 다른 지형 (지형, x, y, 반지름 x, y). 뒤에 적은 것이 위에 얹힌다.
HOME_PATCHES = [
    # 마을: 가운데 모래 광장과 뽑기 앞마당, 양옆 바위 뜰, 언덕 둘
    (DUNES, 64, 48, 10, 5), (DUNES, 64, 36, 9, 3), (ROCKY, 48, 54, 6, 3), (ROCKY, 81, 54, 6, 3),
    (HIGH, 43, 45, 3, 2), (HIGH, 86, 45, 3, 2),
    # 무대: 등급이 오를수록 바닥이 달라진다 (맨땅, 바위, 모래, 기지)
    (ROCKY, 59, 19, 2, 2), (DUNES, 67, 19, 2, 2), (COMPOUND, 74, 19, 3, 2),
]
# 이름 -> (x, y, w, h). 트리거의 로케이션이자, 놓을 자리를 찾는 기준이다.
HOME_PLACES = {
    "village": (38, 31, 52, 37),
    "plaza": (58, 45, 12, 7),
    "helper": (57, 38, 4, 3),
    "draw": (57, 34, 3, 3),
    "premium": (68, 34, 3, 3),
    "merge": (48, 38, 5, 4),
    "stage1": (49, 18, 4, 3), "stage2": (57, 18, 4, 3),
    "stage3": (65, 17, 4, 4), "stage4": (72, 17, 5, 4),
}

# 섬. gate 는 마을에 있는 비콘, 나머지는 섬 안의 자리다. a b c 는 몬스터와 자폭병이 나오는 곳,
# 도착하자마자 되돌아가지 않도록 back 은 arrive 에서 다섯 타일 넘게 뗀다. lair 는 대장이나 보스가 서는 곳. sign 은 비콘 옆 표지를 어느 쪽에 세우는가(-1 왼쪽, 1 오른쪽).
SITES = {
    1: {"blobs": [(17, 16, 13, 10), (28, 24, 9, 7), (12, 27, 8, 6)],            # 모래 언덕
        "patches": [(DUNES, 12, 14, 7, 5), (DUNES, 12, 28, 6, 3), (ROCKY, 28, 25, 4, 3), (HIGH, 21, 11, 4, 3)],
        "zone": (2, 3, 38, 32), "gate": (47, 54, 3, 3), "sign": -1, "arrive": (26, 21, 5, 4), "back": (34, 23, 3, 3),
        "a": (8, 10, 5, 4), "b": (19, 17, 5, 4), "c": (8, 25, 5, 4), "lair": (12, 18, 4, 3)},
    2: {"blobs": [(16, 77, 12, 11), (27, 68, 8, 6), (29, 83, 8, 6)],            # 갈라진 진흙과 기름 못
        "patches": [(MUD, 14, 80, 7, 5), (MUD, 28, 67, 5, 2), (ROCKY, 29, 84, 5, 3), (HIGH, 20, 73, 3, 2),
                    (TAR, 9, 72, 2, 1)],
        "zone": (2, 58, 39, 34), "gate": (55, 56, 3, 3), "sign": -1, "arrive": (25, 68, 5, 4), "back": (33, 66, 3, 3),
        "a": (9, 76, 5, 4), "b": (18, 82, 5, 4), "c": (29, 82, 5, 4), "lair": (10, 82, 4, 3)},
    3: {"blobs": [(112, 16, 11, 11), (103, 23, 7, 7), (115, 29, 8, 7)],         # 바위산
        "patches": [(CRAGS, 113, 13, 6, 4), (ROCKY, 102, 25, 3, 2), (CRAGS, 116, 30, 4, 2), (HIGH, 107, 21, 3, 2)],
        "zone": (89, 3, 37, 35), "gate": (71, 56, 3, 3), "sign": 1, "arrive": (100, 25, 5, 4), "back": (108, 27, 3, 3),
        "a": (102, 10, 5, 4), "b": (112, 12, 5, 4), "c": (114, 28, 5, 4), "lair": (116, 19, 4, 3)},
    4: {"blobs": [(109, 73, 14, 13), (99, 82, 7, 6), (116, 82, 7, 7)],          # 투기장. 언덕 넷은 돌며 피하는 기둥이다
        "patches": [(ROCKY, 109, 73, 11, 9), (DUNES, 109, 73, 8, 5),
                    (HIGH, 101, 67, 2, 1), (HIGH, 117, 67, 2, 1), (HIGH, 103, 80, 2, 1), (HIGH, 117, 80, 2, 1)],
        "zone": (88, 56, 38, 36), "gate": (79, 54, 3, 3), "sign": 1, "arrive": (96, 83, 5, 3), "back": (97, 75, 3, 3),
        "a": (112, 61, 5, 4), "b": (118, 72, 5, 4), "c": (109, 83, 5, 3), "lair": (105, 70, 7, 5)},
    5: {"blobs": [(24, 111, 14, 11), (39, 107, 9, 7), (40, 116, 8, 6)],         # 여분: 자갈 골짜기
        "patches": [(MUD, 18, 108, 6, 4), (CRAGS, 24, 118, 5, 2), (ROCKY, 40, 107, 5, 3), (HIGH, 28, 107, 3, 2)],
        "zone": (4, 97, 48, 30), "gate": (63, 57, 3, 3), "sign": -1, "arrive": (37, 105, 5, 4), "back": (45, 105, 3, 3),
        "a": (14, 103, 5, 4), "b": (14, 113, 5, 4), "c": (37, 114, 5, 4), "lair": (24, 112, 6, 4)},
    6: {"blobs": [(100, 111, 17, 12), (82, 108, 9, 7), (84, 116, 7, 6)],        # 여분: 둘째 투기장
        "patches": [(MUD, 100, 111, 12, 8), (DUNES, 101, 111, 7, 4),
                    (HIGH, 92, 105, 2, 1), (HIGH, 109, 105, 2, 1), (HIGH, 92, 118, 2, 1), (HIGH, 109, 118, 2, 1)],
        "zone": (70, 97, 54, 30), "gate": (40, 52, 3, 3), "sign": -1, "arrive": (80, 106, 5, 4), "back": (86, 113, 3, 3),
        "a": (98, 101, 5, 4), "b": (111, 109, 5, 4), "c": (98, 114, 5, 3), "lair": (98, 109, 6, 4)},
}


def height(sites) -> int:
    return 128 if max(sites) > 4 else 96


def gate_area(box) -> tuple[int, int, int, int]:
    """비콘에 한 명만 올라서도 둘레 네 칸 안의 일행이 함께 간다."""
    x, y, w, h = box
    return x - 4, y - 3, w + 8, h + 6


def places(sites) -> dict[str, tuple[int, int, int, int]]:
    """땅이 비어 있어야 하는 자리. 섬 자리에는 섬 번호가 붙는다: zone1, gate1, arrive1, a1, lair1 ..."""
    out = dict(HOME_PLACES)
    for i in sorted(sites):
        out.update({f"{key}{i}": box for key, box in SITES[i].items() if key not in ("blobs", "patches", "sign")})
    return out


def locations(sites) -> dict[str, tuple[int, int, int, int]]:
    """맵에 넣는 구역 전부. gate 는 비콘 자체, area 와 exit 는 함께 데려갈 둘레다."""
    out = dict(places(sites), stage=STAGE)
    for i in sorted(sites):
        out[f"area{i}"], out[f"exit{i}"] = gate_area(SITES[i]["gate"]), gate_area(SITES[i]["back"])
    return out


def land(sites) -> set[tuple[int, int]]:
    """타르 위에 솟은 칸. 가장자리를 조금씩 흔들어 해안선이 매끈하지 않게 한다."""
    rng = random.Random(20)
    waves = [(rng.uniform(.15, .5), rng.uniform(.15, .5), rng.uniform(0, 6)) for _ in range(5)]
    cells = set()
    for blobs in [*HOME.values(), *(SITES[i]["blobs"] for i in sites)]:
        for y in range(2, height(sites) - 2):
            for x in range(2, W - 2):
                wobble = sum(math.sin(a * x + b * y + c) for a, b, c in waves) * .035
                if any(((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 + wobble < 1 for cx, cy, rx, ry in blobs):
                    cells.add((x, y))
    x0, y0, w, h = SHOP_LAND
    return cells | {(x, y) for y in range(y0, y0 + h) for x in range(x0, x0 + w)}


def strokes(sites) -> list[tuple[int, int, int, int]]:
    out = [(x, y, DIRT, 1) for (x, y) in sorted(land(sites)) if x % 2 == 0]
    for terrain, cx, cy, rx, ry in HOME_PATCHES + [p for i in sorted(sites) for p in SITES[i]["patches"]]:
        out += [(x, y, terrain, 1) for y in range(cy - ry, cy + ry + 1) for x in range(cx - rx, cx + rx + 1)
                if x % 2 == 0 and ((x - cx) / (rx + .3)) ** 2 + ((y - cy) / (ry + .3)) ** 2 <= 1]
    return out
