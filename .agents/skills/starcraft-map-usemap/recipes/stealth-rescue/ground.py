"""설계에 적힌 도형으로 구역을 파고, 시야를 가리는 벽을 세우고, 다 된 땅을 다시 재서 돌려준다.

맵 전체를 높은 지형으로 덮고 낮은 바닥을 파낸다. 스타는 높은 땅이 그 너머를 가린다. 그래서 벽 뒤에 서면 경비병에게
안 보이고, 경비병도 안 보인다. 숨는 놀이는 이 높낮이로 된다. 높이가 같은 벽(물, 난간)은 눈을 가리지 못한다.

도형 (구역 왼쪽 위에서 잰 타일):
    ["b", x, y, 너비, 높이]            모서리를 깎은 네모
    ["o", x, y, 가로반지름, 세로반지름]  둥근 방
    ["r", 반폭, x1, y1, x2, y2, ...]    꺾이는 복도
cover 의 [x, y, 너비, 높이] 는 바닥에 세우는 벽 조각이다.
"""
from __future__ import annotations

import math
import os
import tempfile

# 타일셋: 이름, 벽(높은 지형), 바닥, 바닥에 얹는 것, 벽 위에 얹는 것.
# 방 셋과 벽 조각 셋을 파서 새지 않는지, 벽이 바닥보다 높은지 재고 골랐다.
SETS = {
    0: ("Badlands", "High Dirt", "Dirt", ("Asphalt", "Mud", "Grass", "Rocky Ground"), ("High Grass",)),
    1: ("Space", "High Platform", "Platform", ("Plating", "Dark Platform", "Solar Array"), ("High Plating",)),
    2: ("Installation", "Roof", "Floor", ("Plating",), ()),
    3: ("Ash", "High Dirt", "Dirt", ("Shale", "Broken Rock", "Lava"), ("High Shale", "High Lava")),
    4: ("Jungle", "High Dirt", "Dirt", ("Jungle", "Mud", "Ruins", "Rocky Ground"), ("High Jungle", "High Ruins")),
    5: ("Desert", "High Dirt", "Dirt", ("Sand Dunes", "Dried Mud", "Crags", "Rocky Ground"), ("High Sand Dunes", "High Crags")),
    6: ("Ice", "High Snow", "Snow", ("Moguls", "Rocky Snow"), ("High Grass",)),
    7: ("Twilight", "High Dirt", "Dirt", ("Crushed Rock", "Mud", "Flagstones", "Crevices"), ("High Crushed Rock", "High Flagstones")),
}
SIZES = (64, 96, 128, 192, 256)
SPREAD = (1.8, .9)                 # 붓 한 점이 옆과 위아래로 번지는 타일
GROW = (2.4, 1.0)                  # 벽 조각이 번지는 바닥에 먹히지 않게 비워 두는 폭


def wave(x: float, y: float, seed: float = 0) -> float:
    s = seed * 1.7
    return .45 * math.sin(x * .61 + y * .23 + s) + .4 * math.sin(y * .71 - x * .19 + 2 * s) + .25 * math.sin((x + y) * 1.1 - s)


def depth(s, x: float, y: float) -> float:
    """도형 안쪽이면 양수. 대략 가장자리까지의 타일 수."""
    if s[0] == "o":
        return (1 - math.hypot((x - s[1]) / s[3], (y - s[2]) / s[4])) * min(s[3], s[4])
    if s[0] == "b":
        dx, dy = s[3] / 2 - abs(x - s[1] - s[3] / 2), s[4] / 2 - abs(y - s[2] - s[4] / 2)
        cut = min(s[3] / 2, s[4]) * .35
        return min(dx, dy, dx / 2 + dy - cut / 2)
    best, pts = -99.0, list(zip(s[2::2], s[3::2]))
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = max(best, s[1] - math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def inside(a: dict, x: float, y: float) -> float:
    return max((depth(s, x, y) for s in a["floor"]), default=-99.0)


def dug(a: dict, x: float, y: float) -> bool:
    """이 점에 바닥 붓을 찍는가. x, y 는 구역 안 타일."""
    sx, sy = SPREAD
    if min(inside(a, x + i, y + j) for i, j in ((sx, 0), (-sx, 0), (0, sy), (0, -sy))) <= -.2:
        return False
    return not any(cx - GROW[0] <= x <= cx + w + GROW[0] and cy - GROW[1] <= y <= cy + h + GROW[1] for cx, cy, w, h in a.get("cover", []))


def paint(cli, scmap, d: dict) -> None:
    m = d["map"]
    (w, h), seed = m["size"], m.get("seed", 1)
    _n, _wall, floor, _soft, _top = SETS[m["tileset"]]
    ids, strokes, dig = cli.terrain_types(), {}, set()
    spots = [(x, y) for x in range(0, w, 2) for y in range(1, h) if (x // 2 + y) % 2 == 0]     # ISOM 마름모의 가운데
    for a in d["areas"]:
        ox, oy = a["at"]
        dig |= {(x, y) for x, y in spots if ox <= x < ox + a["size"][0] and oy <= y < oy + a["size"][1] and dug(a, x - ox, y - oy)}
    strokes[floor] = sorted(dig)
    for a in d["areas"]:                        # 바닥 무늬. 벽에서 떨어진 안쪽에만 얹는다
        ox, oy = a["at"]
        for x, y in sorted(dig):
            if ox <= x < ox + a["size"][0] and oy <= y < oy + a["size"][1] and all((x + i, y + j) in dig for i, j in ((4, 0), (-4, 0), (0, 2), (0, -2), (2, 1), (-2, 1), (2, -1), (-2, -1))):
                for i, (name, low) in enumerate(a.get("ground", m["ground"])):
                    if (1 if i % 2 == 0 else -1) * wave(x * .5 + 7, y * .8, seed + i) > low:
                        strokes.setdefault(name, []).append((x, y))
                        break
    for x, y in spots:                          # 벽 위 무늬. 절벽 그림을 건드리지 않게 바닥에서 떨어뜨린다
        if any((x + i, y + j) in dig for i in range(-8, 9, 2) for j in range(-5, 6) if (i // 2 + j) % 2 == 0):
            continue
        for i, (name, low) in enumerate(m.get("top", [])):
            if (1 if i % 2 == 0 else -1) * wave(x * .5, y * .7, seed + 5 + i) > low:
                strokes.setdefault(name, []).append((x, y))
                break
    for name in [floor] + sorted(set(strokes) - {floor}):
        cli.isom_batch([(x, y, ids[name], 1) for x, y in strokes[name]])
    scmap.settle_tile_variants(cli, m["tileset"], seed)


def decorate(cli, scmap, d: dict, keep) -> int:
    """걷기와 높이를 안 바꾸는 작은 장식을 흩는다. keep 은 비워 둘 상자들."""
    (w, h), t, seed = d["map"]["size"], d["map"]["tileset"], d["map"].get("seed", 1)
    walk, kinds = scmap.doodad_walk_table(t), {}
    for row in cli.doodad_catalogue():
        info = walk.get(row["id"], {})
        if info.get("tiles") and row["w"] * row["h"] <= 16:
            kinds.setdefault(row["kind"], []).append((row, bool(info.get("walk"))))
    name = scmap.group_terrain_name(t)
    rows = [[name.get(v >> 4) for v in row] for row in cli.tiles(0, 0, w, h)]
    floor, used, lines = SETS[t][2], set(), []
    low = {floor, *SETS[t][3]}
    for y in range(2, h - 5):
        for x in range(2, w - 5):
            kind = rows[y][x]
            pool = [r for r, ok in kinds.get(kind or "", []) if ok or kind not in low]
            pick = (x * 7919 + y * 104729 + seed * 31337) % 1009
            if not pool or pick % (9 if kind in low else 6):
                continue
            row = pool[pick % len(pool)]
            cells = [(x + i, y + j) for i in range(row["w"]) for j in range(row["h"])]
            if any(b >= h or a >= w or rows[b][a] != row["kind"] or (a, b) in used for a, b in cells):
                continue
            if any(bx <= a < bx + bw and by <= b < by + bh for bx, by, bw, bh in keep for a, b in cells):
                continue
            lines.append(f"doodad {x * 32 + row['w'] * 16} {y * 32 + row['h'] * 16} {row['id']} 11 1")
            used.update((a + i, b + j) for a, b in cells for i in range(-2, 3) for j in range(-2, 3))
    if lines:
        with tempfile.NamedTemporaryFile("w", suffix=".objects", delete=False) as f:
            f.write(f"splash-objects 1\n{w} {h}\n" + "\n".join(lines) + "\n")
        try:
            cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
        finally:
            os.unlink(f.name)
        cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
        cli._tile_grid = None
    return len(lines)


class Land:
    """다 만든 땅. 걸을 수 있는 칸, 높이, 구역마다 이어진 바닥, 서로 보이는지."""

    def __init__(self, cli, scmap, d: dict):
        (self.w, self.h), t = d["map"]["size"], d["map"]["tileset"]
        self.fine = [bytes(row) for row in scmap.walk_grid(cli, t, 0, 0, self.w, self.h)]
        props, tiles = scmap.tileset_tiles(cli, t), cli.tiles(0, 0, self.w, self.h)
        self.high = [[props[v][0] if v in props else 0 for v in row] for row in tiles]
        self.free = [[all(self.fine[y * 4 + j][x * 4 + i] for j in range(4) for i in range(4)) for x in range(self.w)] for y in range(self.h)]
        self.names, self.tiles, self.seen = scmap.group_terrain_name(t), tiles, {}

    def pool(self, x: int, y: int, shut=()) -> set:
        """(x, y) 타일에서 걸어서 닿는 타일. shut 은 막힌 타일."""
        if not (0 <= x < self.w and 0 <= y < self.h and self.free[y][x]):
            return set()
        out, todo = {(x, y)}, [(x, y)]
        while todo:
            x, y = todo.pop()
            for p in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if p not in out and p not in shut and 0 <= p[0] < self.w and 0 <= p[1] < self.h and self.free[p[1]][p[0]]:
                    out.add(p)
                    todo.append(p)
        return out

    def sees(self, a, b) -> bool:
        """a 칸의 지상 유닛에게 b 칸이 보이는가. 사이에 더 높은 칸이 있으면 가린다. 거리는 보지 않는다."""
        if (a, b) not in self.seen:
            (x, y), (p, q) = a, b
            top, n, ok = self.high[y][x], max(abs(p - x), abs(q - y)), True
            for i in range(1, n):
                if self.high[round(y + (q - y) * i / n)][round(x + (p - x) * i / n)] > top:
                    ok = False
                    break
            self.seen[a, b] = ok and self.high[q][p] <= top
        return self.seen[a, b]
