"""맵의 땅: 가운데 마을, 뽑기 무대, 사냥 섬 셋, 보스 섬, 강화 작업장 넷.

섬끼리는 타르로 끊겨 있고 발판으로만 오간다. 그래서 몬스터가 마을로 새지 않고,
길을 잃거나 끼는 일이 없다. 좌표는 모두 타일이다.
"""
from __future__ import annotations

import math
import random

W, H = 128, 96
TILESET = 5                                     # 사막
DIRT, HIGH, MUD, TAR, DUNES, CRAGS, ROCKY, COMPOUND = 2, 3, 4, 5, 8, 11, 15, 16
SEA = "Tar"                                     # 걸을 수 없는 지형이어야 한다

# 섬 하나 = 타원 여러 개의 합집합 (중심 x, y, 반지름 x, y)
ISLANDS = {
    "village": [(64, 48, 23, 13), (51, 42, 10, 8), (78, 42, 10, 8), (64, 39, 18, 7), (48, 55, 7, 5), (80, 55, 7, 5)],
    "stage": [(51, 19, 5, 4), (59, 18, 6, 4), (67, 18, 6, 4), (74, 19, 6, 5)],
    "zone1": [(17, 16, 13, 10), (28, 24, 9, 7), (12, 27, 8, 6)],
    "zone2": [(16, 77, 12, 11), (27, 68, 8, 6), (29, 83, 8, 6)],
    "zone3": [(112, 16, 11, 11), (103, 23, 7, 7), (115, 29, 8, 7)],
    "boss": [(109, 73, 14, 13), (99, 82, 7, 6), (116, 82, 7, 7)],
}
SHOP_LAND = (48, 73, 32, 15)
# 사람마다 한 칸. 왼쪽 위 모서리이고 걸어갈 일 없이 건물만 누른다.
SHOP_SIZE = (14, 6)
SHOPS = [(49, 74), (65, 74), (49, 81), (65, 81)]

# 섬 안의 다른 지형 (지형, x, y, 반지름 x, y). 뒤에 적은 것이 위에 얹힌다.
PATCHES = [
    # 마을: 가운데 모래 광장과 뽑기 앞마당, 양옆 바위 뜰, 언덕 둘
    (DUNES, 64, 48, 10, 5), (DUNES, 64, 36, 9, 3), (ROCKY, 48, 54, 6, 3), (ROCKY, 81, 54, 6, 3),
    (HIGH, 43, 45, 3, 2), (HIGH, 86, 45, 3, 2),
    # 무대: 등급이 오를수록 바닥이 달라진다 (맨땅, 바위, 모래, 기지)
    (ROCKY, 59, 19, 2, 2), (DUNES, 67, 19, 2, 2), (COMPOUND, 74, 19, 3, 2),
    # 첫 섬: 모래 언덕
    (DUNES, 12, 14, 7, 5), (DUNES, 12, 28, 6, 3), (ROCKY, 28, 25, 4, 3), (HIGH, 21, 11, 4, 3),
    # 둘째 섬: 갈라진 진흙과 기름 못
    (MUD, 14, 80, 7, 5), (MUD, 28, 67, 5, 2), (ROCKY, 29, 84, 5, 3), (HIGH, 20, 73, 3, 2), (TAR, 9, 72, 2, 1),
    # 셋째 섬: 바위산
    (CRAGS, 113, 13, 6, 4), (ROCKY, 102, 25, 3, 2), (CRAGS, 116, 30, 4, 2), (HIGH, 107, 21, 3, 2),
    # 보스 섬: 모래 투기장. 언덕 넷은 자폭병을 피해 도는 기둥이다
    (ROCKY, 109, 73, 11, 9), (DUNES, 109, 73, 8, 5),
    (HIGH, 101, 67, 2, 1), (HIGH, 117, 67, 2, 1), (HIGH, 103, 80, 2, 1), (HIGH, 117, 80, 2, 1),
]

# 로케이션 (x, y, 너비, 높이)
STAGE = (46, 13, 36, 12)           # 단상 넷을 모두 덮는다
PLACES = {
    "village": (38, 31, 52, 37),
    "plaza": (58, 45, 12, 7),
    "helper": (57, 38, 4, 3),
    "draw": (57, 34, 3, 3),
    "premium": (68, 34, 3, 3),
    "merge": (48, 38, 5, 4),
    "stage1": (49, 18, 4, 3), "stage2": (57, 18, 4, 3),
    "stage3": (65, 17, 4, 4), "stage4": (72, 17, 5, 4),
    "gate1": (47, 54, 3, 3), "gate2": (55, 56, 3, 3),
    "gate3": (71, 56, 3, 3), "gate4": (79, 54, 3, 3),
    "arrive1": (26, 21, 5, 4), "back1": (32, 24, 3, 3),
    "arrive2": (25, 68, 5, 4), "back2": (31, 66, 3, 3),
    "arrive3": (100, 25, 5, 4), "back3": (99, 20, 3, 3),
    "arrive4": (96, 83, 5, 3), "back4": (94, 78, 3, 3),
    "spawn1a": (8, 10, 5, 4), "spawn1b": (19, 17, 5, 4), "spawn1c": (8, 25, 5, 4), "guard1": (12, 18, 4, 3),
    "spawn2a": (9, 76, 5, 4), "spawn2b": (18, 82, 5, 4), "spawn2c": (29, 82, 5, 4), "guard2": (10, 82, 4, 3),
    "spawn3a": (102, 10, 5, 4), "spawn3b": (112, 12, 5, 4), "spawn3c": (114, 28, 5, 4), "guard3": (116, 19, 4, 3),
    "lair": (105, 70, 7, 5), "hole_a": (112, 61, 5, 4), "hole_b": (118, 72, 5, 4), "hole_c": (109, 83, 5, 3),
    "zone1": (2, 3, 38, 32), "zone2": (2, 58, 39, 34), "zone3": (89, 3, 37, 35), "zone4": (88, 56, 38, 36),
}


def gate_area(name: str) -> tuple[int, int, int, int]:
    """발판에 한 명만 올라서도 둘레 네 칸 안의 일행이 함께 간다."""
    x, y, w, h = PLACES[name]
    return x - 4, y - 3, w + 8, h + 6


def locations() -> dict[str, tuple[int, int, int, int]]:
    """맵에 넣는 구역 전부. gate 는 발판 자체, area 와 exit 는 함께 데려갈 둘레다."""
    out = dict(PLACES, stage=STAGE)
    for z in (1, 2, 3, 4):
        out[f"area{z}"], out[f"exit{z}"] = gate_area(f"gate{z}"), gate_area(f"back{z}")
    return out


def land() -> dict[tuple[int, int], str]:
    """타르 위에 솟은 칸. 가장자리를 조금씩 흔들어 해안선이 매끈하지 않게 한다."""
    rng = random.Random(20)
    waves = [(rng.uniform(.15, .5), rng.uniform(.15, .5), rng.uniform(0, 6)) for _ in range(5)]
    cells = {}
    for name, blobs in ISLANDS.items():
        for y in range(2, H - 2):
            for x in range(2, W - 2):
                wobble = sum(math.sin(a * x + b * y + c) for a, b, c in waves) * .035
                if any(((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 + wobble < 1 for cx, cy, rx, ry in blobs):
                    cells[x, y] = name
    x0, y0, w, h = SHOP_LAND
    cells.update({(x, y): "shop" for y in range(y0, y0 + h) for x in range(x0, x0 + w)})
    return cells


def strokes() -> list[tuple[int, int, int, int]]:
    out = [(x, y, DIRT, 1) for (x, y) in sorted(land()) if x % 2 == 0]
    for terrain, cx, cy, rx, ry in PATCHES:
        out += [(x, y, terrain, 1) for y in range(cy - ry, cy + ry + 1) for x in range(cx - rx, cx + rx + 1)
                if x % 2 == 0 and ((x - cx) / (rx + .3)) ** 2 + ((y - cy) / (ry + .3)) ** 2 <= 1]
    return out
