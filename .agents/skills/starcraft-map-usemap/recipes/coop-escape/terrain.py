"""용암 바다에 뜬 섬들. 섬 하나가 42x32 타일 한 칸을 차지한다.

섬 모양은 data/stages.json 의 도형으로 정한다. ["o", x, y, rx, ry] 는 타원,
["r", 반폭, x1, y1, x2, y2, ...] 는 길이고 좌표는 칸 안에서 잰다. 가장자리는 잔물결로
흔든다. 붓질은 모두 ISOM 이라 해안이 저절로 이어진다.
"""
from __future__ import annotations

import math

import rules

TILESET = 3                                  # Ash. Magma 는 못 걷고 Lava(식은 용암)는 걷는다
CELL_W, CELL_H, COLS = 42, 32, 3
WIDTH = 128
# 셋째 줄까지는 가운데 선착장을 한 바퀴 돈다. 섬을 더하면 그 아래 줄에 차례로 놓인다.
RING = [(0, 0), (1, 0), (2, 0), (2, 1), (2, 2), (1, 2), (0, 2), (0, 1)]
CAMP = (1, 1)
LAYERS = (("shale", "Shale"), ("rock", "Broken Rock"), ("crack", "Lava"))


def size(count: int) -> tuple[int, int]:
    rows = 3 + max(0, math.ceil((count - len(RING)) / COLS))
    need = rows * CELL_H
    return WIDTH, next(h for h in (96, 128, 192, 256) if h >= need)


def cell(index: int) -> tuple[int, int]:
    if index < len(RING):
        c, r = RING[index]
    else:
        r, c = divmod(index - len(RING), COLS)
        r += 3
    return c * CELL_W, r * CELL_H


def camp_cell() -> tuple[int, int]:
    return CAMP[0] * CELL_W, CAMP[1] * CELL_H


def _wave(x: float, y: float) -> float:
    """씨앗 없는 잔물결. 늘 같은 땅이 나온다."""
    return (.45 * math.sin(x * .61 + y * .23) + .4 * math.sin(y * .71 - x * .19)
            + .25 * math.sin((x + y) * 1.1))


def inside(shapes, x: float, y: float) -> float:
    """도형 안쪽이면 양수. 단위는 대략 타일."""
    best = -99.0
    for s in shapes:
        if s[0] == "o":
            _, cx, cy, rx, ry = s
            best = max(best, (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry))
        else:
            half, pts = s[1], list(zip(s[2::2], s[3::2]))
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                dx, dy = bx - ax, by - ay
                t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
                best = max(best, half - math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def _core(shapes, x, y, wave) -> bool:
    """붓 한 점이 옆으로 세 칸, 위아래로 한 칸 반쯤 번진다. 그만큼 안쪽만 칠한다.
    좁은 길과 작은 섬은 안쪽이 남지 않으므로 가운데는 언제나 칠한다."""
    if min(inside(shapes, x + dx, y + dy) for dx, dy in ((3, 0), (-3, 0), (0, 1.6), (0, -1.6))) + wave > 0:
        return True
    for s in shapes:
        if s[0] == "r" and inside([s], x, y) > s[1] - 1.05:
            return True
        if s[0] == "o" and math.hypot((x - s[1]) / max(s[3] - 3, 2.1), (y - s[2]) / max(s[4] - 1.6, 1.1)) <= 1:
            return True
    return False


def places(game: dict):
    """(왼쪽 위, 섬 설정) 을 모두 낸다."""
    for i, stage in enumerate(game["stages"]):
        yield cell(i), stage
    yield camp_cell(), game["camp"]


def buildings(spot: dict) -> list:
    """2x2 건물의 왼쪽 위 자리. 트리거가 다시 짓기도 하므로 지을 수 있는 바닥이어야 한다."""
    out = [spot[k] for k in ("sensor", "aa", "lone") if k in spot]
    return out + [p for k in ("guards", "targets", "more_targets", "power") for p in spot.get(k, [])]


def islet_box(p) -> tuple[int, int, int, int]:
    """작은 섬을 통째로 덮는 상자. 좁으면 물가로 비켜선 사람이 가라앉아도 산다.
    유닛이 상자 한가운데에 생기므로 칸 끝에서는 한쪽만 자르지 않고 양쪽을 함께 줄인다."""
    a, b = min(9, p[0], CELL_W - p[0]), min(5, p[1], CELL_H - p[1])
    return p[0] - a, p[1] - b, 2 * a, 2 * b


def paint(cli, game: dict, w: int, h: int) -> None:
    ids = cli.terrain_types()
    strokes: dict[str, list] = {}

    def stroke(name, x, y):
        # ISOM 마름모의 가운데는 (짝수 x, y) 이고 x/2+y 가 짝수인 곳이다
        if x % 2 == 0 and (x // 2 + y) % 2 == 0:
            strokes.setdefault(name, []).append((x, y, ids[name], 1))

    for (ox, oy), spot in places(game):
        solid = buildings(spot)
        for ly in range(1, CELL_H):
            for lx in range(CELL_W):
                x, y = ox + lx, oy + ly
                if not (0 <= x < w and 0 <= y < h):
                    continue
                deep = inside(spot["land"], lx, ly) + .6 * _wave(x, y)
                if not (_core(spot["land"], lx, ly, .6 * _wave(x, y))):
                    continue
                stroke("Dirt", x, y)
                if spot.get("pond") and inside(spot["pond"], lx, ly) > .6:
                    stroke("Magma", x, y)
                    continue
                if any(abs(lx - bx - 1) < 5 and abs(ly - by - 1) < 3.5 for bx, by in solid):
                    continue                 # 건물은 맨흙에만 설 수 있다
                for key, name in LAYERS:
                    if spot.get(key) and deep > 2.4 and inside(spot[key], lx, ly) + .5 * _wave(y, x) > .4:
                        stroke(name, x, y)
                        break
                else:
                    if deep < 3.4 and _wave(x * 1.7, y * 1.3) > .45:
                        stroke("Lava", x, y)     # 물가의 식어 가는 용암
    for name in ("Dirt", "Shale", "Broken Rock", "Lava", "Magma"):
        cli.isom_batch(strokes.get(name, []))


def pure_tiles(scmap, name: str) -> list[int]:
    """경계가 아닌 바닥 타일 번호."""
    groups = [g for g, n in sorted(scmap.group_terrain_name(TILESET).items()) if n == name]
    return [groups[0] << 4 | v for v in range(4)]


def board(cli, scmap, boxes) -> None:
    """낙하 칸처럼 자로 잰 바닥을 두 가지 돌로 번갈아 깐다. boxes: (x, y, w, h, 짝홀)."""
    a, b = pure_tiles(scmap, "Shale"), pure_tiles(scmap, "Broken Rock")
    for x, y, w, h, odd in boxes:
        pool = a if odd else b
        cli.paste_tiles(x, y, [[pool[(i * 7 + j * 3 + x) % len(pool)] for i in range(w)] for j in range(h)])


def decorate(cli, scmap, w: int, h: int, keep) -> int:
    """걷기를 막지 않는 작은 장식을 흩는다. keep 은 비워 둘 상자들."""
    import os
    import tempfile
    walk = scmap.doodad_walk_table(TILESET)
    kinds: dict[str, list[dict]] = {}
    for d in cli.doodad_catalogue():
        info = walk.get(d["id"], {})
        if info.get("walk") and info.get("tiles") and d["w"] * d["h"] <= 12:
            kinds.setdefault(d["kind"], []).append(d)
    name = scmap.group_terrain_name(TILESET)
    rows = [[name.get(v >> 4) for v in row] for row in cli.tiles(0, 0, w, h)]
    used: set[tuple[int, int]] = set()
    lines = []
    for y in range(2, h - 5):
        for x in range(2, w - 5):
            pool = kinds.get(rows[y][x] or "", [])
            pick = (x * 7919 + y * 104729) % 1009
            if not pool or pick % 7:
                continue
            d = pool[pick % len(pool)]
            cells = [(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])]
            if any(rows[b][a] != d["kind"] or (a, b) in used for a, b in cells):
                continue
            if any(bx <= a < bx + bw and by <= b < by + bh for bx, by, bw, bh in keep for a, b in cells):
                continue
            lines.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 11 1")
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


def islands(grid) -> list[list[int]]:
    """미니타일 걷기 격자를 이어진 땅마다 번호로 바꾼다. 0 은 못 걷는 곳이다."""
    h, w = len(grid), len(grid[0])
    out = [[0] * w for _ in range(h)]
    n = 0
    for sy in range(h):
        for sx in range(w):
            if not grid[sy][sx] or out[sy][sx]:
                continue
            n += 1
            out[sy][sx] = n
            stack = [(sx, sy)]
            while stack:
                x, y = stack.pop()
                for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= a < w and 0 <= b < h and grid[b][a] and not out[b][a]:
                        out[b][a] = n
                        stack.append((a, b))
    return out


def spots(stage: dict) -> tuple[list, list]:
    """(걸어서 이어져야 하는 자리, 따로 떨어져 있어야 하는 자리). 칸 안 좌표."""
    k = stage["kind"]
    if k == "ferry":
        return [stage["start"], stage["deck"]], stage["islets"] + [stage["aa"]]   # 상자는 aa 바위에 함께 있다
    out = [stage["start"], stage["crate"]]
    out += [stage[key] for key in ("goal", "den") if key in stage]
    for key in ("pads", "gates", "traps", "levers", "chargers"):
        out += stage.get(key, [])
    return out, []


def check(cli, scmap, game: dict, w: int, h: int) -> list[str]:
    """섬 안은 이어지고 섬끼리는 떨어졌는지 본다. 어긋난 것을 글로 낸다."""
    grid = [list(row) for row in scmap.walk_grid(cli, TILESET, 0, 0, w, h)]
    label = islands(grid)
    bad, owner = [], {}
    props, tiles = scmap.tileset_tiles(cli, TILESET), cli.tiles(0, 0, w, h)
    for (ox, oy), spot in places(game):
        for bx, by in buildings(spot):
            if not all(props[tiles[oy + by + j][ox + bx + i]][2] for i in (0, 1) for j in (0, 1)):
                bad.append(f"{spot.get('id', 'camp')}: ({bx}, {by}) 에는 건물을 지을 수 없습니다")

    def at(o, p):
        return label[(o[1] + int(p[1])) * 4 + 2][(o[0] + int(p[0])) * 4 + 2]
    for i, s in enumerate(game["stages"]):
        if s["kind"] != "bombs":
            continue
        ox, oy = cell(i)
        cut = [row[ox * 4:(ox + CELL_W) * 4] for row in grid[oy * 4:(oy + CELL_H) * 4]]
        for x, y, a, b in rules.bomb_reach(s):
            for j in range(max(0, y) * 4, min(CELL_H, y + b) * 4):
                cut[j][x * 4:(x + a) * 4] = [False] * (a * 4)
        part = islands(cut)
        if part[s["start"][1] * 4 + 2][s["start"][0] * 4 + 2] == part[s["goal"][1] * 4 + 2][s["goal"][0] * 4 + 2]:
            bad.append(f"{s['id']}: 낙하 칸을 밟지 않고 출구까지 돌아가는 길이 있습니다")
    for i, s in enumerate(game["stages"]):
        ox, oy = cell(i)
        for p in s.get("islets", []):
            mine = label[(oy + p[1]) * 4 + 2][(ox + p[0]) * 4 + 2]
            x0, y0, a, b = islet_box(p)
            out = [(x // 4 - ox, y // 4 - oy) for y, row in enumerate(label) for x, v in enumerate(row)
                   if v == mine and not (x0 <= x / 4 - ox < x0 + a and y0 <= y / 4 - oy < y0 + b)]
            if mine and out:
                bad.append(f"{s['id']}: 섬 {p} 이 로케이션보다 큽니다. 삐져나온 곳 {out[0]}")
    todo = [(cell(i), s["id"], *spots(s)) for i, s in enumerate(game["stages"])]
    camp = game["camp"]
    todo.append((camp_cell(), "camp", [camp[k] for k in ("radio", "refill", "time")], []))
    for o, name, joined, apart in todo:
        home = at(o, joined[0])
        for p in joined:
            if not at(o, p) or at(o, p) != home:
                bad.append(f"{name}: {p} 이 못 걷는 땅이거나 시작 자리와 끊겼습니다")
        seen = {home}
        for p in apart:
            if not at(o, p) or at(o, p) in seen:
                bad.append(f"{name}: 섬 {p} 이 없거나 다른 섬과 붙었습니다")
            seen.add(at(o, p))
        for lab in seen:
            if owner.setdefault(lab, name) != name:
                bad.append(f"{name} 과 {owner[lab]} 이 땅으로 이어졌습니다")
    return bad
