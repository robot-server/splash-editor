"""설계에 적힌 도형으로 구역을 파고, 시야를 가리는 벽을 세우고, 다 된 땅을 다시 재서 돌려준다.

스타는 높은 땅이 그 너머를 가린다. 그래서 벽 뒤에 서면 경비병에게 안 보이고, 경비병도 안 보인다. 숨는 놀이는 이 높낮이로 된다.
구역마다 두 가지로 그린다(style):
    붓    맵을 높은 지형으로 덮고 ISOM 붓으로 낮은 바닥을 파낸다. 비스듬하고 두꺼운 벼랑
    네모  타일을 하나씩 놓는다. 반듯한 방과 얇은 벽. 벽 타일은 바닥보다 높고 못 걷는 것만 쓴다

도형 (구역 왼쪽 위에서 잰 타일):
    ["b", x, y, 너비, 높이]            네모. 붓으로 그리면 모서리를 깎는다
    ["o", x, y, 가로반지름, 세로반지름]  둥근 방
    ["r", 반폭, x1, y1, x2, y2, ...]    꺾이는 복도
cover 의 [x, y, 너비, 높이] 는 바닥에 세우는 벽 조각이다. pit 의 [x, y, 너비, 높이] 는 못 걷지만 너머가 보이는 낮은 곳(물, 구덩이)이다.
"""
from __future__ import annotations

import math
import os
import random
import tempfile

# 네모 벽: (앞면 왼쪽, 앞면 오른쪽, 아래 받침 왼쪽, 받침 오른쪽) 타일 그룹과 쓸 변종. 받침이 0 이면 앞면을 되풀이한다.
# 모두 바닥보다 높고 못 걷는 타일이다(엔진의 reveal_sight_at 은 높은 칸 너머를 안 밝힌다). Ash 에는 맞는 것이 없다.
WALLS = {0: (377, 370, 379, 372, None), **{n: (433, 426, 435, 428, None) for n in (4, 5, 6, 7)}, 1: (288, 289, 0, 0, (0, 1, 2, 3)), 2: (130, 137, 0, 0, (0, 1, 2, 3))}
PITS = {0: "Water", 1: "Space", 2: "Bottomless Pit", 3: "Magma", 4: "Water", 5: "Tar", 6: "Water", 7: "Water"}     # 못 걷지만 눈은 안 가리는 지형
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


def square(d: dict, a: dict) -> bool:
    return a.get("style", d["map"]["style"]) == "네모"


def depth(s, x: float, y: float, sharp=False) -> float:
    """도형 안쪽이면 양수. 대략 가장자리까지의 타일 수. sharp 면 모서리를 안 깎는다."""
    if s[0] == "o":
        return (1 - math.hypot((x - s[1]) / s[3], (y - s[2]) / s[4])) * min(s[3], s[4])
    if s[0] == "b":
        dx, dy = s[3] / 2 - abs(x - s[1] - s[3] / 2), s[4] / 2 - abs(y - s[2] - s[4] / 2)
        cut = min(s[3] / 2, s[4]) * .35
        return min(dx, dy) if sharp else min(dx, dy, dx / 2 + dy - cut / 2)
    best, pts = -99.0, list(zip(s[2::2], s[3::2]))
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        off = abs(x - ax - t * dx), abs(y - ay - t * dy)
        best = max(best, s[1] - (max(off) if sharp else math.hypot(*off)))
    return best


def inside(a: dict, x: float, y: float, sharp=False) -> float:
    return max((depth(s, x, y, sharp) for s in a["floor"]), default=-99.0)


def dug(a: dict, x: float, y: float) -> bool:
    """이 점에 바닥 붓을 찍는가. x, y 는 구역 안 타일."""
    sx, sy = SPREAD
    if min(inside(a, x + i, y + j) for i, j in ((sx, 0), (-sx, 0), (0, sy), (0, -sy))) <= -.2:
        return False
    return not any(cx - GROW[0] <= x <= cx + w + GROW[0] and cy - GROW[1] <= y <= cy + h + GROW[1] for cx, cy, w, h in [*a.get("cover", []), *a.get("pit", [])])


def paint(cli, scmap, d: dict) -> None:
    m = d["map"]
    (w, h), seed = m["size"], m.get("seed", 1)
    _n, _wall, floor, _soft, _top = SETS[m["tileset"]]
    ids, strokes, dig = cli.terrain_types(), {}, set()
    spots = [(x, y) for x in range(0, w, 2) for y in range(1, h) if (x // 2 + y) % 2 == 0]     # ISOM 마름모의 가운데
    soft = [a for a in d["areas"] if not square(d, a)]
    for a in soft:
        ox, oy = a["at"]
        dig |= {(x, y) for x, y in spots if ox <= x < ox + a["size"][0] and oy <= y < oy + a["size"][1] and dug(a, x - ox, y - oy)}
    strokes[floor] = sorted(dig)
    for a in soft:                              # 낮은 곳. 붓이 번지므로 상자 안쪽에만 찍는다
        ox, oy = a["at"]
        for px, py, pw, ph in a.get("pit", []):
            strokes.setdefault(PITS[m["tileset"]], []).extend((x, y) for x, y in spots if px + SPREAD[0] <= x - ox <= px + pw - SPREAD[0] and py + SPREAD[1] <= y - oy <= py + ph - SPREAD[1])
    for a in soft:                              # 바닥 무늬. 벽에서 떨어진 안쪽에만 얹는다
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
        if strokes[name]:
            cli.isom_batch([(x, y, ids[name], 1) for x, y in strokes[name]])
    scmap.settle_tile_variants(cli, m["tileset"], seed)
    if len(soft) < len(d["areas"]):
        stamp(cli, scmap, d)


def cells(a: dict) -> tuple[set, set, set]:
    """네모 구역의 (바닥, 벽, 구덩이) 칸. 구역 안 타일. 타일 그림은 가로 두 칸이 한 짝이라 짝을 함께 정한다."""
    boxes = lambda key: {(x, y) for bx, by, w, h in a.get(key, []) for x in range(int(bx) // 2 * 2, int(bx + w + 1) // 2 * 2) for y in range(int(by), int(by + h))}
    ground = {(x + k, y) for x in range(0, int(a["size"][0]), 2) for y in range(int(a["size"][1])) if inside(a, x + 1, y + .5, True) > 0 for k in (0, 1)}
    block, pit = boxes("cover") & ground, boxes("pit") & ground
    ground -= block | pit
    open_ = ground | pit
    wall = block | {(x + i, y + j) for x, y in open_ for i in (-1, 0, 1) for j in (-1, 0, 1)} - open_
    return ground, wall, pit


def stamp(cli, scmap, d: dict) -> None:
    """네모 구역을 타일로 바로 놓는다."""
    m, t = d["map"], d["map"]["tileset"]
    (w, h), seed = m["size"], m.get("seed", 1)
    tiles, flat = scmap.tileset_tiles(cli, t), {}
    for group, name in sorted(scmap.group_terrain_name(t).items()):
        flat.setdefault(name, []).append(group)
    grid, L = cli.tiles(0, 0, w, h), WALLS[t]
    left, right, low_left, low_right, only = L
    blind = lambda g, v: tiles.get(g << 4 | v) and not tiles[g << 4 | v][4]
    looks = list(only or [v for v in range(16) if blind(left, v) and blind(right, v) and tiles.get(low_left << 4 | v) and tiles.get(low_right << 4 | v)][:4])
    dice = lambda *k: random.Random(":".join(map(str, (seed, *k))))

    def plain(name, x, y):
        groups = flat[name]
        pool = scmap._pair_variants(tiles, groups[0], groups[1])
        rng = dice(x // 2, y, name)
        return groups[x % 2] << 4 | rng.choice([v for v in pool if v < 5] if rng.random() < .94 and any(v < 5 for v in pool) else pool)
    if m.get("outside") == "검정":
        soft = [a for a in d["areas"] if not square(d, a)]
        for y in range(h):
            for x in range(w):
                if not any(a["at"][0] - 6 <= x < a["at"][0] + a["size"][0] + 6 and a["at"][1] - 4 <= y < a["at"][1] + a["size"][1] + 4 for a in soft):
                    grid[y][x] = 0
    rooms = [(a, *map(int, a["at"]), *cells(a)) for a in d["areas"] if square(d, a)]
    taken = {(ox + x, oy + y) for _a, ox, oy, ground, _w, pit in rooms for x, y in ground | pit}          # 문으로 이어진 옆 구역의 바닥에는 벽을 안 세운다
    for a, ox, oy, ground, wall, pit in rooms:
        base = a.get("tile", SETS[t][2])
        for x, y in ground:
            name = base
            for i, (other, low) in enumerate(a.get("ground", m["ground"])):          # 무늬는 네모 조각보로 섞는다
                if (1 if i % 2 == 0 else -1) * wave((ox + x) // 6 * 1.2 + 7, (oy + y) // 4 * .9, seed + i) > low:
                    name = other
                    break
            grid[oy + y][ox + x] = plain(name, ox + x, oy + y)
        for x, y in pit:
            grid[oy + y][ox + x] = plain(PITS[t], ox + x, oy + y)
        put = lambda x, y, g: grid[oy + y].__setitem__(ox + x, g[(ox + x) % 2] << 4 | looks[dice((ox + x) // 2, (oy + y) if not low_left else 0).randrange(len(looks))]) if 0 <= oy + y < h and 0 <= ox + x < w else None
        for x, y in wall:
            if (ox + x, oy + y) in taken:
                continue
            put(x, y, (left, right))
            if low_left and (ox + x, oy + y + 1) not in taken and (x, y + 1) not in wall | ground | pit and (x, y - 1) in ground | pit | wall:
                put(x, y + 1, (low_left, low_right))
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


def decorate(cli, scmap, d: dict, keep) -> int:
    """걷기와 높이를 안 바꾸는 작은 장식을 흩는다. keep 은 비워 둘 상자들."""
    (w, h), t, seed = d["map"]["size"], d["map"]["tileset"], d["map"].get("seed", 1)
    thick = d["map"].get("doodads", 1)
    if thick <= 0:
        return 0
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
            if not pool or pick % max(1, round((9 if kind in low else 6) / thick)):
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

    def pool(self, x: int, y: int, shut=(), box=None) -> set:
        """(x, y) 타일에서 걸어서 닿는 타일. shut 은 막힌 타일, box 는 벗어나지 않을 상자 (x, y, 너비, 높이)."""
        x0, y0, x1, y1 = (0, 0, self.w, self.h) if box is None else (box[0], box[1], box[0] + box[2], box[1] + box[3])
        if not (x0 <= x < x1 and y0 <= y < y1 and self.free[y][x]) or (x, y) in shut:
            return set()
        out, todo = {(x, y)}, [(x, y)]
        while todo:
            x, y = todo.pop()
            for p in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if p not in out and p not in shut and x0 <= p[0] < x1 and y0 <= p[1] < y1 and self.free[p[1]][p[0]]:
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
