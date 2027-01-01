"""설계에 적힌 도형으로 도시를 그린다. 자리도 모양도 여기에는 없다. 좌표는 모두 타일이다.

도형:
    ["b", x, y, w, h]              네모 (왼쪽 위와 크기). 붓으로 그리면 모서리가 닳고, 타일로 깔면 반듯하다
    ["o", x, y, rx, ry]            타원 (가운데와 반지름)
    ["i", x, y, a, b]              비스듬한 네모. 가운데에서 좌우로 a+b, 위아래로 (a+b)/2 타일쯤 뻗는 마름모다. a 와 b 가 다르면 한쪽으로 길어진다
    ["r", 반폭, x1, y1, x2, y2...]  꺾이는 길

까는 법은 둘이고 한 맵에 섞어도 된다.
    rooms, streets      붓(isom)으로 그린다. 밖은 walls 의 지붕, 절벽, 물이 된다
    halls, corridors    타일(rect)을 하나씩 깐다. 둘레에 얇은 벽이 서고, 붓으로 그린 것이 하나도 없으면 밖은 검은 칸이다
도형 안은 걸을 수 있고 밖은 못 걷는다.
"""
from __future__ import annotations

import heapq
import math
import os
import random
import tempfile
from collections import deque

import scmap

# 타일셋마다: 이름, 바닥, 벽(위가 평평하지만 올라갈 길이 없는 지붕과 절벽, 물), 바닥에 얹는 무늬
SETS = {
    0: ("Badlands", ["Dirt", "Asphalt", "Grass"], ["Structure", "High Dirt", "Water"], ["Asphalt", "Dirt", "Mud", "Grass", "Rocky Ground"]),
    1: ("Space Platform", ["Platform", "Dark Platform", "Plating"], ["High Platform", "Space"], ["Dark Platform", "Platform", "Plating", "Solar Array"]),
    3: ("Ashworld", ["Dirt", "Shale"], ["High Dirt", "Magma"], ["Shale", "Dirt", "Broken Rock", "Lava"]),
    4: ("Jungle", ["Dirt", "Ruins", "Jungle"], ["Temple", "High Dirt", "Water"], ["Ruins", "Dirt", "Jungle", "Mud", "Rocky Ground"]),
    5: ("Desert", ["Dirt", "Crags", "Dried Mud"], ["Compound", "High Dirt", "Tar"], ["Dried Mud", "Sand Dunes", "Dirt", "Crags", "Rocky Ground"]),
    6: ("Ice", ["Snow", "Dirt"], ["Outpost", "High Snow", "Water"], ["Dirt", "Snow", "Moguls", "Grass", "Rocky Snow"]),
    7: ("Twilight", ["Dirt", "Crushed Rock", "Flagstones"], ["Basilica", "High Dirt", "Water"], ["Crushed Rock", "Flagstones", "Dirt", "Mud", "Crevices"]),
}
WET = ("Water", "Tar", "Magma", "Space")
ROOFS = ("Structure", "Temple", "Compound", "Outpost", "Basilica")      # 이 위의 큰 장식은 비탈 조각이라 안 쓴다
# 타일로 깔 때 벽으로 쓰는 타일 묶음: (앞면 짝수 칸, 앞면 홀수 칸, 받침 짝수 칸, 받침 홀수 칸). 나머지 타일셋은 벽 그림 없이 검은 칸으로 막는다
FACES = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}
SIZES = (64, 96, 128, 192, 256)
MARGIN = 1.6                      # 벽 붓 한 점이 번지는 만큼 물러나 칠한다


def wave(x, y, seed=0):
    s = seed * 1.7
    return .45 * math.sin(x * .41 + y * .23 + s) + .4 * math.sin(y * .57 - x * .19 + 2 * s) + .25 * math.sin((x + y) * .9 - s)


def depth(s, x, y) -> float:
    """도형 안으로 들어온 깊이(타일). 밖이면 음수다."""
    if s[0] == "b":
        a, b = s[3] / 2, s[4] / 2
        return min(a - abs(x - s[1] - a), b - abs(y - s[2] - b))
    if s[0] == "o":
        return (1 - math.hypot((x - s[1]) / s[3], (y - s[2]) / s[4])) * min(s[3], s[4])
    if s[0] == "i":                                  # 타일 그림의 비스듬한 선은 옆으로 2, 위아래로 1 이다
        u, v = (x - s[1]) / 2 + (y - s[2]), (x - s[1]) / 2 - (y - s[2])
        return min(s[3] - abs(u), s[4] - abs(v))
    pts, best = list(zip(s[2::2], s[3::2])), -99.0
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = max(best, s[1] - math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def inside(shapes, x, y) -> float:
    return max((depth(s, x, y) for s in shapes), default=-99.0)


def shapes(d) -> list:
    return brushed(d) + list(d["land"]["halls"].values()) + d["land"]["corridors"]


def brushed(d) -> list:
    return list(d["land"]["rooms"].values()) + d["land"]["streets"]


def diamonds(w, h):
    """ISOM 마름모의 가운데가 되는 칸"""
    return [(x, y) for y in range(h + 1) for x in range(0, w + 1, 2) if (x // 2 + y) % 2 == 0]


def paint(cli, d) -> None:
    w, h = d["map"]["size"]
    land, ids, seed = d["land"], cli.terrain_types(), d["map"]["seed"]
    town, cells = brushed(d), [c for c in diamonds(w, h) if c[0] < w and c[1] < h]
    if town:
        marks: dict[str, list] = {}
        for x, y in cells:                            # 무늬를 먼저, 벽을 나중에 그려 벽 모양이 안 망가지게 한다
            for name, shape in land["paint"]:
                if depth(shape, x, y) + .8 * wave(x, y, seed + 3) > 0:
                    marks.setdefault(name, []).append((x, y, ids[name], 1))
            for i, (name, low) in enumerate(land["marks"]):
                if inside(town, x, y) > 1 and wave(x * .6 + 7 * i, y * .9, seed + i) > low:
                    marks.setdefault(name, []).append((x, y, ids[name], 1))
                    break
        for name, strokes in marks.items():
            cli.isom_batch(strokes)
        out: dict[str, list] = {}
        for x, y in cells:
            if inside(town, x, y) < -MARGIN:
                name = next((n for n, s in land["walls"] if s is None or depth(s, x, y) > 0), land["walls"][-1][0])
                out.setdefault(name, []).append((x, y, ids[name], 1))
        for name, strokes in out.items():
            cli.isom_batch(strokes)
        scmap.settle_tile_variants(cli, d["map"]["tileset"], seed)
    if land["halls"] or land["corridors"]:
        tile(cli, d, town)


def square(d) -> dict[tuple[int, int], str]:
    """타일로 깔 칸 → 바닥 이름. 벽 그림이 두 칸 한 짝이라 홀수 칸에서 시작해 짝수 칸에서 끝나게 맞춘다."""
    w, h = d["map"]["size"]
    out: dict[tuple[int, int], str] = {}
    plain = d["map"]["floor"]
    for name, s in [(None, s) for s in d["land"]["corridors"]] + list(d["land"]["halls"].items()):
        for x in range(1, w - 2, 2):
            for y in range(1, h - 2):
                if square_in(s, x + 1, y + .5):
                    out[x, y] = out[x + 1, y] = d["land"]["floors"].get(name, plain)
    return out


def square_in(s, x, y) -> bool:
    if s[0] == "b":
        return s[1] < x < s[1] + s[3] and s[2] < y < s[2] + s[4]
    pts = list(zip(s[2::2], s[3::2]))
    return any(min(a, c) - s[1] < x < max(a, c) + s[1] and min(b, e) - s[1] < y < max(b, e) + s[1] for (a, b), (c, e) in zip(pts, pts[1:]))


def tile(cli, d, town) -> None:
    """반듯한 방과 복도를 타일로 깔고 둘레에 얇은 벽을 세운다. 벽은 건물 지형의 앞면 두 타일을 번갈아 놓은 것이다."""
    (w, h), ts, seed = d["map"]["size"], d["map"]["tileset"], d["map"]["seed"]
    props = scmap.tileset_tiles(cli, ts)
    grid = cli.tiles(0, 0, w, h) if town else [[0] * w for _ in range(h)]
    cells = square(d)
    flat, pools = {}, {}
    for group, name in sorted(scmap.group_terrain_name(ts).items()):
        flat.setdefault(name, []).append(group)
    extra = {}
    for name, shape in d["land"]["paint"]:            # 정한 자리의 바닥도 반듯하게
        extra.update({c: name for c in cells if depth(shape, c[0] // 2 * 2 + 1, c[1] + .5) > 0})
    for (x, y), base in cells.items():                # 바닥은 두 칸 한 짝으로 고른다. 얼룩도 두 칸 단위다
        a = x // 2
        name = extra.get((x, y)) or next((t for i, (t, low) in enumerate(d["land"]["marks"]) if t in flat and wave(a * 1.1 + 7 * i, y // 2 * 1.6, seed + i) > low), base)
        pool = pools.setdefault(name, [v for v in scmap._pair_variants(props, *flat[name][:2]) if v < 5] or [0])
        grid[y][x] = flat[name][x % 2] << 4 | random.Random(f"{seed}:{a}:{y}").choice(pool)
    wall = {(x + i, y + j) for x, y in cells for i in (-1, 0, 1) for j in (-1, 0, 1)} - set(cells)
    wall = {c for c in wall if 0 <= c[0] < w and 0 <= c[1] < h and inside(town, c[0] + .5, c[1] + .5) < .5}      # 붓으로 그린 길과 만나는 곳은 튼다
    if ts not in FACES:
        for x, y in wall:
            grid[y][x] = 0
    else:
        left, right, low, lower = FACES[ts]
        solid = [v for v in range(16) if all(props.get(g << 4 | v) for g in FACES[ts]) and not any(props[g << 4 | v][4] for g in (left, right))][:4]
        look = {k: random.Random(f"{seed}:벽:{k}").choice(solid) for k in range(w // 2 + 1)}
        for x, y in wall:
            grid[y][x] = (right if x % 2 else left) << 4 | look[x // 2]
        for x, y in wall:                             # 앞면 바로 밑에는 받침이 보인다
            if (x, y + 1) not in cells and (x, y + 1) not in wall and y + 1 < h and inside(town, x + .5, y + 1.5) < .5:
                grid[y + 1][x] = (lower if x % 2 else low) << 4 | look[x // 2]
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


def objects(cli, lines, w, h) -> None:
    """두대드 여러 개를 한 번에 놓는다."""
    if not lines:
        return
    with tempfile.NamedTemporaryFile("w", suffix=".objects", delete=False) as f:
        f.write(f"splash-objects 1\n{w} {h}\n" + "\n".join(lines) + "\n")
    try:
        cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
        cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    finally:
        os.unlink(f.name)
    cli._tile_grid = None


def decorate(cli, d, keep) -> int:
    """장식을 흩는다. 길에는 걷기를 막지 않는 것만, 못 올라가는 벽 위에는 아무거나 쓴다. keep 은 비워 둘 상자들."""
    w, h = d["map"]["size"]
    ts, rng = d["map"]["tileset"], random.Random(d["map"]["seed"] * 31 + 5)
    walk, name = scmap.doodad_walk_table(ts), scmap.group_terrain_name(ts)
    where = [[name.get(v >> 4) for v in row] for row in cli.tiles(0, 0, w, h)]
    town, high = shapes(d), {n for n, _s in d["land"]["walls"]}
    pool: dict[str, list] = {}
    for row in cli.doodad_catalogue():
        info = walk.get(row["id"], {})
        if info.get("tiles") and row["w"] * row["h"] <= 16 and row["h"] < (5 if row["kind"] not in ROOFS else 3) and info.get("walk"):
            pool.setdefault(row["kind"], []).append(row)
    cells = [(x, y) for y in range(1, h - 5) for x in range(1, w - 5)]
    rng.shuffle(cells)
    share = d["land"]["decor"]
    room = {k: int(sum(r.count(k) for r in where) * share) for k in pool}
    used, lines = set(), []
    for x, y in cells:
        k = where[y][x]
        if room.get(k, 0) <= 0:
            continue
        row = rng.choice(pool[k])
        spot = [(x + i, y + j) for i in range(row["w"]) for j in range(row["h"])]
        if any(c in used or where[c[1]][c[0]] != k for c in spot if c[0] < w and c[1] < h) or spot[-1][0] >= w or spot[-1][1] >= h:
            continue
        if any(a < bx + bw and bx < a + 1 and b < by + bh and by < b + 1 for a, b in spot for bx, by, bw, bh in keep):
            continue
        if k in high and inside(town, x + row["w"] / 2, y + row["h"] / 2) > -3:
            continue
        used.update((a + i, b + j) for a, b in spot for i in (-1, 0, 1) for j in (-1, 0, 1))
        room[k] -= len(spot)
        lines.append(f"doodad {x * 32 + row['w'] * 16} {y * 32 + row['h'] * 16} {row['id']} 11 1")
    size = {r["id"]: (r["w"], r["h"]) for r in cli.doodad_catalogue()}
    for n, x, y in d["land"]["doodads"]:               # 설계가 정한 자리
        a, b = size.get(n, (0, 0))
        if not a:
            raise scmap.CliError(f"land.doodads: 두대드 {n} 번이 이 타일셋에 없습니다")
        lines.append(f"doodad {x * 32 + a * 16} {y * 32 + b * 16} {n} 11 1")
    objects(cli, lines, w, h)
    return len(lines)


def ruins(cli, d, keep, stats) -> list[tuple]:
    """길가와 지붕 위에 폐건물을 세운다. 거리 한가운데와 쓰는 자리는 비운다. (이름, 픽셀 x, y, 너비, 높이 타일)"""
    want = d["land"]["ruins"]
    w, h = d["map"]["size"]
    props, rows = scmap.tileset_tiles(cli, d["map"]["tileset"]), cli.tiles(0, 0, w, h)
    town, rng = shapes(d), random.Random(d["map"]["seed"] * 17 + 3)
    lanes = [s for s in d["land"]["streets"] + d["land"]["corridors"] if s[0] == "r"]
    out, used = [], []
    for name, x, y in want["at"]:                      # 설계가 정한 자리. 가운데를 적는다
        a, b = stats[name]["place_w"], stats[name]["place_h"]
        used.append((x - a / 2, y - b / 2, a, b))
        out.append((name, round(x * 32), round(y * 32), a, b))

    def fill(count, low, high, roof):
        cells = [(x, y) for y in range(1, h - 4) for x in range(1, w - 5) if low < inside(town, x, y) < high]
        rng.shuffle(cells)
        n = 0
        for x, y in cells:
            if n >= count:
                break
            name = want["units"][n % len(want["units"])]
            a, b = stats[name]["place_w"], stats[name]["place_h"]
            spot = [(x + i, y + j) for i in range(a) for j in range(b)]
            if x + a > w - 1 or y + b > h - 1 or any(not props[rows[q][p]][2] for p, q in spot):
                continue
            if roof and any(inside(town, p, q) > -4.5 for p, q in spot) or not roof and any(inside(town, p + .5, q + .5) < 1 for p, q in spot):
                continue
            if not roof and any(depth(s, x + a / 2, y + b / 2) > min(-1.0, s[1] - 5) for s in lanes):    # 거리 가운데는 비운다
                continue
            if not roof and any(x < bx + bw + 1 and bx < x + a + 1 and y < by + bh + 1 and by < y + b + 1 for bx, by, bw, bh in keep):
                continue
            if any(x < bx + bw + 3 and bx < x + a + 3 and y < by + bh + 3 and by < y + b + 3 for bx, by, bw, bh in used):
                continue
            used.append((x, y, a, b))
            out.append((name, round((x + a / 2) * 32), round((y + b / 2) * 32), a, b))
            n += 1
    fill(want["count"], 1.5, 7, False)
    fill(want["roofs"], -40, -5, True)
    return out


# --- 재기 ---

def spread(grid, start):
    """걸어서 갈 수 있는 거리(타일). 8방향."""
    h, w = len(grid), len(grid[0])
    best = {start: 0.0}
    heap = [(0.0, start)]
    while heap:
        q, (x, y) = heapq.heappop(heap)
        if q > best[x, y]:
            continue
        for dx, dy, c in ((1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1), (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414)):
            a, b = x + dx, y + dy
            if not (0 <= a < w and 0 <= b < h and grid[b][a]) or dx and dy and not (grid[y][a] and grid[b][x]):    # 비스듬히 벽을 뛰어넘지 않는다
                continue
            if q + c < best.get((a, b), 1e9):
                best[a, b] = q + c
                heapq.heappush(heap, (q + c, (a, b)))
    return best


def body_grid(mini, w, h, blocks, half=2):
    """미니타일 걷기 격자를, 큰 유닛의 가운데가 설 수 있는 타일 격자로 줄인다. blocks 는 건물이 막는 픽셀 상자들."""
    fill = [row[:] for row in mini]
    for x0, y0, x1, y1 in blocks:
        for y in range(max(0, int(y0 // 8)), min(h * 4, int(y1 // 8) + 1)):
            for x in range(max(0, int(x0 // 8)), min(w * 4, int(x1 // 8) + 1)):
                fill[y][x] = 0
    total = [[0] * (w * 4 + 1) for _ in range(h * 4 + 1)]
    for y in range(h * 4):
        run, above, here = 0, total[y], total[y + 1]
        for x in range(w * 4):
            run += fill[y][x]
            here[x + 1] = above[x + 1] + run
    out = []
    for y in range(h):
        row = []
        for x in range(w):
            x0, y0, x1, y1 = x * 4 + 2 - half, y * 4 + 2 - half, x * 4 + 2 + half, y * 4 + 2 + half
            row.append(int(x0 >= 0 and y0 >= 0 and x1 <= w * 4 and y1 <= h * 4
                           and total[y1][x1] - total[y0][x1] - total[y1][x0] + total[y0][x0] == (2 * half) ** 2))
        out.append(row)
    return out


def leak(mini, w, h, blocks, start, goal):
    """바리케이드를 세운 채로 가장 작은 유닛(16픽셀)이 start 에서 goal 로 갈 수 있으면 지나는 타일 몇 곳을 낸다. 미니타일(8픽셀)로 잰다."""
    wide, high = w * 4, h * 4
    free = bytearray(wide * high)
    for y in range(high):
        free[y * wide:(y + 1) * wide] = bytes(1 if v else 0 for v in mini[y])
    for x0, y0, x1, y1 in blocks:
        for y in range(max(0, int(y0 // 8)), min(high, int(y1 // 8) + 1)):
            a, b = max(0, int(x0 // 8)), min(wide, int(x1 // 8) + 1)
            free[y * wide + a:y * wide + b] = bytes(max(0, b - a))

    def stands(i):
        return i % wide < wide - 1 and i + wide < len(free) and free[i] and free[i + 1] and free[i + wide] and free[i + wide + 1]
    first, last = (int(p[1]) * 4 * wide + wide + int(p[0]) * 4 + 1 for p in (start, goal))
    came, todo = {first: None}, deque([first])
    while todo:
        i = todo.popleft()
        if i == last:
            path = []
            while i is not None:
                path.append((i % wide // 4, i // wide // 4))
                i = came[i]
            path.reverse()
            return path[::max(1, len(path) // 7)]
        for j in (i + 1, i - 1, i + wide, i - wide):
            if 0 <= j < len(free) and j not in came and stands(j):
                came[j] = i
                todo.append(j)
    return None


def snap(grid, p, reach=2):
    """p 에서 가장 가까운, 설 수 있는 타일. 없으면 None."""
    x, y = int(p[0]), int(p[1])
    near = sorted(((dx * dx + dy * dy, x + dx, y + dy) for dx in range(-reach, reach + 1) for dy in range(-reach, reach + 1)))
    return next(((a, b) for _q, a, b in near if 0 <= b < len(grid) and 0 <= a < len(grid[0]) and grid[b][a]), None)


def check(cli, d, fixed, ruined, stats):
    """그린 땅을 다시 읽어 설계대로인지 본다. (못 노는 것, 잰 거리, 알려 줄 것)"""
    import recipe
    w, h = d["map"]["size"]
    mini = [list(map(int, row)) for row in scmap.walk_grid(cli, d["map"]["tileset"], 0, 0, w, h)]

    def shape(name, x, y):
        l, t, r, b = stats[name]["body"]
        return x - l, y - t, x + r, y + b

    def mid(p):
        return round((p[0] + .5) * 32), round((p[1] + .5) * 32)
    solid, secs = [shape(n, x, y) for n, x, y, *_ in ruined], d["sections"]
    gates = [[shape(d["units"]["wall"], *mid(p)) for p in recipe.gate_spots(s, d["units"]["wall"])] if "gate" in s else [] for s in secs]
    solid += [shape(s["guard"]["unit"], *mid(s["guard"]["at"])) for s in secs if "guard" in s]
    big = body_grid(mini, w, h, solid)
    bad, far = [], {"legs": [], "nests": [], "finds": [], "people": [], "targets": [], "vias": {}}

    def land_at(p, who, reach=2):
        got = snap(big, p, reach)
        if got is None:
            bad.append(f"{who}: {[round(v, 1) for v in p[:2]]} 둘레가 벽이나 건물입니다. 방 안쪽으로 3타일쯤 옮기거나 land 에서 방을 넓히세요")
        return got
    home, first = land_at(d["camp"]["army"], "camp.army"), land_at(d["camp"]["start"], "camp.start")
    for n, x, y, *_ in fixed:                             # 미리 놓는 유닛은 몸이 벽에 닿으면 게임이 못 놓는다
        row = stats[n]
        if row["id"] < 106 and not row["flyer"]:
            l, t, r, b = (int(v) // 8 for v in shape(n, x, y))
            if not (0 <= l and 0 <= t and r < w * 4 and b < h * 4 - 4 and all(mini[j][i] for j in range(t, b + 1) for i in range(l, r + 1))):
                bad.append(f"{n} ({x // 32}, {y // 32}): 처음부터 서 있을 자리가 벽에 닿습니다. 게임이 시작하자마자 못 놓는다고 합니다. 방을 넓히거나 자리를 옮기세요")
    if home is None or first is None:
        return bad, None, []
    at_home = spread(big, home)
    if first not in at_home:
        bad.append("camp.start: 부대 자리와 걸어서 이어지지 않습니다")
    spots = [(f"pick.pads[{i}]", p) for i, p in enumerate(d["pick"]["pads"])] if d["crew"] == "pick" else []
    spots += [(f"skills[{i}].by", s["by"].get("item") or s["by"]["at"]) for i, s in enumerate(d["skills"]) if "item" in s["by"] or "at" in s["by"]]
    for who, p in spots:
        got = land_at(p, who)
        if got is not None and got not in at_home:
            bad.append(f"{who}: {p} 이 걸어서 이어지지 않습니다")
    prev, carry = home, {}
    for i, s in enumerate(secs):
        who = f"sections[{s['id']}]"
        later = [b for g in gates[i:] for b in g]        # 이 구역을 하는 동안 서 있는 바리케이드
        stop, near = land_at(s["stop"], who + ".stop"), body_grid(mini, w, h, solid + later) if later else big
        if stop is None:
            far["legs"].append(30)
            far["nests"].append(dict.fromkeys(s["nests"], 20))
            for key in ("finds", "people", "targets"):
                far[key].append([20] * len(s[key]))
            continue
        here = spread(near, stop)
        if not near[stop[1]][stop[0]]:
            bad.append(f"{who}.stop: 바리케이드와 겹칩니다. 설 자리를 비우세요")
        elif prev not in here:
            if prev in spread(big, stop):
                bad.append(f"{who}.stop: 앞 구역과의 사이를 아직 안 열린 바리케이드가 막습니다. gate 는 이 구역의 stop 을 지난 곳에 두세요")
            else:
                bad.append(f"{who}.stop: 앞 구역에서 걸어서 갈 수 없습니다. 붓으로 그리면 land.streets 에, 타일로 깔면 land.corridors 에 [\"r\", 4, x1, y1, x2, y2...] 을 놓아 이으세요")
        far["legs"].append(here.get(prev, 30))
        dist = {}
        groups = [("nests", s["nests"])] + [(k, dict(enumerate(s[k]))) for k in ("kits", "barrels", "vehicles", "people", "finds")]
        groups += [("targets", {n: t[1:] for n, t in enumerate(s["targets"])}), ("bosses", {n: b["at"] for n, b in enumerate(s["bosses"])})]
        groups += [("trip", {0: s["trip"]} if "trip" in s else {}), ("cargo", {0: s["cargo"]["at"]} if "at" in s.get("cargo", {}) else {})]
        for key, items in groups:
            for n, p in items.items():
                got = land_at(p, f"{who}.{key}[{n}]", 4 if key == "targets" else 2)
                if got is not None and got not in here:
                    bad.append(f"{who}.{key}[{n}]: {p[:2]} 이 부대가 서는 곳과 걸어서 이어지지 않습니다. 길이 끊겼거나 바리케이드 너머입니다. 바리케이드의 부대 쪽에 두세요")
                dist[key, n] = here.get(got, math.dist(p[:2], s["stop"]))
        for n, (_f, _c, p) in enumerate(s["sleepers"]):
            land_at(p, f"{who}.sleepers[{n}]")
        if "cargo" in s:                                  # 짐이 갈 길의 길이
            start = snap(big, s["cargo"].get("at") or carry.get(s["cargo"]["unit"], d["camp"]["army"]))
            far.setdefault("cargo", {})[i] = here.get(start, 40)
            carry[s["cargo"]["unit"]] = s["stop"]
        far["nests"].append({n: dist["nests", n] for n in s["nests"]})
        for key in ("finds", "people", "targets"):
            far[key].append([dist[key, n] for n in range(len(s[key]))])
        if gates[i]:
            to = snap(big, secs[i + 1]["stop"]) if i + 1 < len(secs) else None
            path = leak(mini, w, h, solid + gates[i], stop, to) if to else None
            if path:
                bad.append(f"{who}.gate: 바리케이드를 돌아가는 길이 있습니다({' → '.join(map(str, path))}). 바리케이드 곁이면 양 끝을 1~2타일씩 늘리고, 먼 곳이면 그 골목을 짧게 하세요")
        prev = stop
    for i, f in enumerate(d["options"]["forks"]):
        n = next(k for k, s in enumerate(secs) if s["id"] == f["section"])
        a, b = (snap(big, secs[k]["stop"]) for k in (n - 1, n))
        for key, way in f["ways"].items():
            where = f"options.forks[{i}].ways.{key}"
            got, sign = land_at(way["via"], where + ".via"), land_at(way["sign"], where + ".sign")
            if got and a and b:
                reach_ = spread(big, got)
                if a not in reach_ or b not in reach_ or sign not in reach_:
                    bad.append(f"{where}: 앞 구역, 비콘, via, stop 이 걸어서 이어져야 합니다")
                far["vias"][f["section"], key] = reach_.get(a, 40) + reach_.get(b, 40)
            if sign and a and math.dist(sign, a) > 14:
                bad.append(f"{where}.sign: 앞 구역의 stop 에서 14타일 안에 두세요. 부대가 기다리는 동안 고릅니다")
    return bad, far, looks(cli, d, mini, bad)


def looks(cli, d, mini, bad) -> list[str]:
    """텅 빈 벌판은 거절하고, 밋밋해 보일 것은 알려 준다. 보기 좋은지는 렌더를 사람이 본다."""
    w, h = d["map"]["size"]
    name, note = scmap.group_terrain_name(d["map"]["tileset"]), []
    walls, town, rows = {n for n, _s in d["land"]["walls"]}, shapes(d), cli.tiles(0, 0, w, h)
    open_ = [(x, y) for y in range(h) for x in range(w) if mini[y * 4 + 2][x * 4 + 2] and name.get(rows[y][x] >> 4) not in walls]
    share = len(open_) / (w * h)
    flat = max((s[3] * s[4] if s[0] == "b" else math.pi * s[3] * s[4] if s[0] == "o" else 4 * s[3] * s[4] if s[0] == "i" else 0) for s in town)
    if share > .8 or flat > 2600:
        bad.append(f"land: 텅 빈 벌판입니다(걸을 수 있는 땅 {share:.0%}, 가장 큰 방 {flat:.0f}타일). 방과 길로 나누세요")
    elif share < .15:
        note.append(f"걸을 수 있는 땅이 {share:.0%} 뿐입니다. 맵을 작게 해도 됩니다")
    soft = sum(name.get(rows[y][x] >> 4) != d["map"]["floor"] for x, y in open_) / max(1, len(open_))
    if soft < .1:
        note.append(f"바닥이 거의 한 가지입니다(다른 바닥 {soft:.0%}). 밋밋하지 않은지 그림으로 보세요. marks, paint, floors 로 바꿉니다")
    return note


def tilesets() -> str:
    out = []
    for n, (name, floors, walls, soft) in SETS.items():
        out += [f"{n} {name}", f"    바닥(map.floor)   {', '.join(floors)}", f"    벽(land.walls)    {', '.join(walls)}", f"    타일로 깔 때의 벽  {'건물 벽 그림' if n in FACES else '그림 없이 검은 칸'}", f"    무늬(marks,paint) {', '.join(soft)}"]
    return "\n".join(out)
