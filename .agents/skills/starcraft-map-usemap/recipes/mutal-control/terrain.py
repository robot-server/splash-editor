"""강으로 갈라진 지형과 그 위의 자리들.

땅 유닛은 강을 못 건너고 날개 유닛은 건넌다. 그래서 물 위가 곧 숨 돌릴 자리다.
싸움터 셋은 물이 놓인 모양이 달라서 치고 빠지는 길도 다르다.

  isles  작은 섬 다섯. 한 섬씩 떼어 칠 수 있다.
  gorge  골짜기를 낀 두 능선. 골짜기가 길고 좁아 양쪽에서 맞기 쉽다.
  lake   호수를 두른 고리 땅. 가운데로 들어가면 사방에서 맞는다.
"""
from __future__ import annotations

import math

SIZE = 96
TILESET = 5                                  # Desert. 강은 타르다
DIRT, MUD, DUNE, STONE = 2, 4, 8, 11

HUB = (48, 47)                               # 추첨 섬의 가운데
HUB_BOX = (37, 38, 22, 18)
PADS = (39, 45, 18, 3)                       # 추첨 발판을 늘어놓는 띠
REST = (43, 49, 8, 5)                        # 다음 판을 기다리는 자리
SPIN = (54, 49, 3, 3)                        # 다시 뽑기 비콘. REST 에 나온 편대가 저절로 닿지 않게 뗀다

# 싸움터: 상자(타일 x, y, 너비, 높이), 들어오는 자리, 적이 나오는 자리(가운데 점)
FIELDS = {
    "isles": {"box": (0, 0, 46, 42), "enter": (40, 38),
              "spots": {"near": (30, 24), "left": (7, 25), "right": (37, 8), "back": (11, 8),
                        "front": (22, 37)}},
    "gorge": {"box": (50, 0, 46, 42), "enter": (56, 38),
              "spots": {"near": (58, 25), "left": (62, 9), "right": (86, 31), "back": (88, 15)}},
    "lake": {"box": (4, 56, 88, 40), "enter": (48, 60),
             "spots": {"near": (48, 88), "left": (24, 76), "right": (72, 76), "back": (62, 89)}},
}
SPOT = 5                                     # 적이 나오는 자리의 한 변(타일)


def _wave(x: float, y: float) -> float:
    """해안선을 구불구불하게 하는 잔물결. 씨앗이 없어 늘 같은 땅이 나온다."""
    return (1.3 * math.sin(x * .55 + y * .21) + 1.1 * math.sin(y * .63 - x * .17)
            + .7 * math.sin((x + y) * .9))


def _blob(x, y, cx, cy, rx, ry) -> float:
    """안쪽이면 양수. 단위는 대략 타일."""
    return (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry)


def land(x: int, y: int) -> bool:
    w = _wave(x, y)
    if _blob(x, y, *HUB, 11, 8.5) + .25 * w > 0:
        return True
    if math.hypot((x - HUB[0]) / 1.2, y - HUB[1]) < 13:
        return False                         # 추첨 섬은 언제나 물로 둘러싸인다
    if x < 48 and y < 44:                    # 섬무리
        isles = ((31, 23, 8.5, 6.5), (7, 25, 8, 7.5), (35, 7, 9.5, 6.5), (10, 7, 8.5, 6.5), (22, 37, 8, 5.5))
        return any(_blob(x, y, *i) + .5 * w > 0 for i in isles)
    if y < 44:                               # 골짜기: 비스듬한 물길이 능선 둘을 가른다
        mid = 74 + 5 * math.sin(y * .15)
        inside = min(x - 53, 93 - x, y - 2.5, 37 - y) + .5 * w
        return inside > 0 and abs(x - mid) > 5.5 + .2 * w
    ring = _blob(x, y, 48, 78, 40, 17)       # 고리 호수
    hole = _blob(x, y, 48, 76, 20, 8)
    gap = abs(x - 48 - (y - 60) * .3) < 5 and y < 74
    return ring + .5 * w > 0 and hole + .3 * w < 0 and not gap


def paint(cli) -> None:
    # 붓 한 점이 사방으로 두 칸쯤 번진다. 그만큼 안쪽만 칠해야 물길이 메워지지 않는다.
    cells = [(x, y) for y in range(SIZE) for x in range(0, SIZE, 2)
             if land(x, y) and land(x - 2, y) and land(x + 2, y) and land(x, y - 1) and land(x, y + 1)]
    cli.isom_batch([(x, y, DIRT, 1) for x, y in cells])

    def deep(x, y, by):                      # 물가에서 by 타일 넘게 들어온 땅
        return all(land(min(max(x + dx, 0), SIZE - 1), min(max(y + dy, 0), SIZE - 1))
                   for dx, dy in ((by, 0), (-by, 0), (0, by), (0, -by)))

    # 바닥 결. 한 가지 흙이면 넓은 땅이 비어 보인다.
    patches = []
    for x, y in cells:
        n = math.sin(x * .23 + 1.7) + math.sin(y * .29 + x * .11)
        if deep(x, y, 3) and not in_box(x, y, HUB_BOX):
            if n > .9:
                patches.append((x, y, DUNE, 1))
            elif n < -1.0:
                patches.append((x, y, MUD, 1))
    patches += [(x, y, STONE, 1) for y in range(PADS[1] - 1, PADS[1] + PADS[3] + 1)
                for x in range(PADS[0], PADS[0] + PADS[2], 2) if deep(x, y, 2)]
    cli.isom_batch(patches)


def in_box(x, y, box) -> bool:
    return box[0] <= x < box[0] + box[2] and box[1] <= y < box[1] + box[3]


def spot_box(centre) -> tuple[int, int, int, int]:
    return centre[0] - SPOT // 2, centre[1] - SPOT // 2, SPOT, SPOT


def decorate(cli, scmap) -> int:
    """땅 종류에 맞는 작은 장식을 드문드문 놓는다. 걷기를 막는 것은 쓰지 않는다."""
    safe = scmap.doodad_walk_table(TILESET)
    kinds: dict[str, list[dict]] = {}
    for d in cli.doodad_catalogue():
        info = safe.get(d["id"], {})
        if info.get("walk") and info.get("tiles") and d["w"] * d["h"] <= 12:
            kinds.setdefault(d["kind"], []).append(d)
    name = scmap.group_terrain_name(TILESET)
    rows = cli.tiles(0, 0, SIZE, SIZE)
    keep = [HUB_BOX] + [spot_box(p) for f in FIELDS.values() for p in f["spots"].values()]
    used: set[tuple[int, int]] = set()
    placed = 0
    for y in range(2, SIZE - 5):
        for x in range(2, SIZE - 5):
            pick = (x * 7919 + y * 104729) % 1009          # 씨앗 없이 고르게 흩어지는 수
            pool = kinds.get(name.get(rows[y][x] >> 4) or "", [])
            if not pool or pick % 9:
                continue
            d = pool[pick % len(pool)]
            cells = [(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])]
            if (any(name.get(rows[b][a] >> 4) != d["kind"] or (a, b) in used for a, b in cells)
                    or any(in_box(a, b, box) for box in keep for a, b in cells)):
                continue
            try:
                scmap.place_doodad(cli, d["id"], x, y, d["w"], d["h"])
            except scmap.CliError:
                continue                                    # 그 결에는 못 놓는 장식이다
            used.update((a + i, b + j) for a, b in cells for i in range(-2, 3) for j in range(-2, 3))
            placed += 1
    if placed:
        cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    return placed
