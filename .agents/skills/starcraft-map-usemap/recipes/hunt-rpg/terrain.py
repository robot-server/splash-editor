"""지형과 자리: 설계의 도형 목록으로 땅을 칠하고, 건물과 길이 맞는지 잰다. 좌표는 모두 타일이다.

어떤 모양을 그릴지는 설계가 정한다. 여기에는 그리는 법과 재는 법만 있다. 둥근 땅은 지형 붓(layers)으로, 네모난
방과 벽은 타일을 하나씩 놓아(rects) 그린다. 한 맵에 둘을 섞어도 된다.
"""
from __future__ import annotations

import math
import random
import sys
from collections import deque
from pathlib import Path

_SCRIPTS = str(Path(__file__).resolve().parents[2] / "scripts")
if _SCRIPTS not in sys.path:
    sys.path.append(_SCRIPTS)
from terrain_common import (  # noqa: E402
    WALLS, Yard as BuildingYard, build_grid, decorate_and_flatten_all,
    flat, line_gap, ordered_isom_strokes, paired_floor_tile, paste_objects as paste,
    reach_map, settle, spiral, wall_variants, wobble
)


# --- 칠하기 ---

def inside(shape, x, y):
    """도형 안으로 얼마나 들어왔나(타일). 음수면 밖이다."""
    if "circle" in shape:
        cx, cy, r = shape["circle"]
        return r - math.hypot(x - cx, y - cy)
    if "oval" in shape:
        cx, cy, rx, ry = shape["oval"]
        return (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry)
    if "ring" in shape:
        cx, cy, r, wide = shape["ring"]
        return wide - abs(math.hypot(x - cx, y - cy) - r)
    if "line" in shape:
        return shape["wide"] - line_gap(x, y, shape["line"])
    if "box" in shape:
        bx, by, w, h = shape["box"]
        return min(x - bx + 1, bx + w - x, y - by + 1, by + h - y)
    raise ValueError(f"모르는 도형입니다: {shape}. circle, oval, ring, line, box 를 씁니다")


def spread(design, shape, seed):
    """자리를 따라가는 도형을 원과 선으로 푼다. 자리를 옮기면 지형도 따라온다.

    {"roads": 폭, "bend": 휘는 칸}  배에서 모든 기지까지 휜 길
    {"bases": 더할 칸}  기지마다 둥근 터      {"disks": 반지름}  디스크 둘레
    {"ship": 반지름}    가운데 터      {"labs": 더할 칸}  강화 구역. 높은 지형을 칠하면 아무도 못 걸어 들어간다
    직접 그린 길은 {"line": ..., "wide": 폭, "road": true} 로 적어야 막는 땅이 비켜 간다
    """
    ship = design["ship"]["at"]
    if "roads" in shape:
        rng, out = random.Random(f"road {seed}"), []
        for b in design["bases"]:
            (ax, ay), (bx, by) = ship, b["at"]
            far, side = math.dist(ship, b["at"]), rng.choice((-1, 1)) * shape.get("bend", 0)
            mid = [((ax + (bx - ax) * f) - (by - ay) / far * side * w, (ay + (by - ay) * f) + (bx - ax) / far * side * w)
                   for f, w in ((.35, .9), (.65, .7))]
            out.append({"line": [ship, *mid, b["at"]], "wide": shape["roads"], "road": True})
        return out
    if "bases" in shape:
        return [{"circle": [*b["at"], b["radius"] + shape["bases"]]} for b in design["bases"]]
    if "disks" in shape:
        return [{"circle": [*d["at"], shape["disks"]]} for d in design["disks"]]
    if "ship" in shape:
        return [{"circle": [*ship, shape["ship"]]}]
    if "labs" in shape:
        (x, y, w, h), m = design["labs"], shape["labs"]
        return [{"box": [x - m, y - m, w + 2 * m, h + 2 * m], "rim": True}]
    return [shape]


def layers(design, seed=1):
    """칠할 차례대로 (지형 이름, 칸 집합).

    층마다 shapes(도형들) 또는 patches(무늬: 0~1, 클수록 많이)를 준다. rough 는 가장자리 물결,
    on 은 앞에서 칠한 어느 지형 위에만 칠할지, edge 는 그 지형의 가장자리에서 띄울 칸이다.
    """
    ground, size = design["terrain"], design["size"]
    kind = [[ground["base"]] * size[0] for _ in range(size[1])]
    out = []
    keep = [(design["ship"]["at"], design["ship"]["radius"])]
    keep += [(b["at"], b["radius"] - 1) for b in design["bases"]] + [(d["at"], 3) for d in design["disks"]]
    zone = spread(design, {"labs": 3}, seed)[0] if "labs" in design else None
    drawn = [[p for s in lay.get("shapes", []) for p in spread(design, s, seed)] for lay in ground.get("layers", [])]
    roads = [s for shapes in drawn for s in shapes if s.get("road")]
    for n, lay in enumerate(ground.get("layers", [])):
        # 강화 구역 층은 세지 않는다. 더하거나 빼도 나머지 무늬가 그대로다
        wave = wobble(seed * 31 + n - sum(any("labs" in s for s in low.get("shapes", [])) for low in ground["layers"][:n]), *lay.get("grain", (.12, .42)))
        cells = set()
        rim = any(s.get("rim") for s in drawn[n])       # 강화 구역은 맵 끝까지 칠해 뒤로 도는 길을 안 남긴다
        for y in range(size[1]) if rim else range(3, size[1] - 3):
            for x in range(size[0]) if rim else range(4, size[0] - 4):
                if "on" in lay and kind[y][x] not in lay["on"]:
                    continue
                if "patches" in lay:
                    ok = wave(x, y) > .62 * (1 - 2 * lay["patches"])
                else:
                    ok = max(inside(s, x, y) for s in drawn[n]) + lay.get("rough", 0) * wave(x, y) > 0
                if ok and lay.get("clear"):
                    # 막는 땅은 기지·배·디스크·길에서 비켜 놓는다
                    gap = lay["clear"]
                    ok = (all(math.dist((x, y), at) > r + gap for at, r in keep) and not (zone and inside(zone, x, y) > -gap)
                          and all(inside(s, x, y) < -gap for s in roads))
                if ok and lay.get("edge"):
                    e = lay["edge"]
                    ok = all(0 <= y + j < size[1] and 0 <= x + i < size[0] and kind[y + j][x + i] == kind[y][x]
                             for i, j in ((e, 0), (-e, 0), (0, e), (0, -e)))
                if ok:
                    cells.add((x, y))
        for x, y in cells:
            kind[y][x] = lay["paint"]
        out.append((lay["paint"], cells))
    return out


def draw(cli, design, seed=1):
    types = cli.terrain_types()
    for name in {design["terrain"]["base"]} | {lay["paint"] for lay in design["terrain"].get("layers", [])}:
        if name not in types:
            raise ValueError(f"이 타일셋에 없는 지형입니다: {name}. 쓸 수 있는 것: {', '.join(types)}")
    for name, cells in layers(design, seed):
        # ISOM 마름모의 중심은 x 가 짝수이고 (x/2 + y) 가 짝수인 곳이다
        cli.isom_batch(ordered_isom_strokes(cells, types[name]))
    if design["terrain"].get("rects"):
        tiles(cli, design, seed)


SIDES = {"n": lambda x, y, w, h, k, n: (x + k, y, n, 1), "s": lambda x, y, w, h, k, n: (x + k, y + h - 2, n, 2),
         "w": lambda x, y, w, h, k, n: (x, y + k, 1, n), "e": lambda x, y, w, h, k, n: (x + w - 1, y + k, 1, n)}


def tiles(cli, design, seed):
    """네모난 땅을 타일로 놓는다. 차례대로 덮어 그린다.

    {"floor": 지형, "box": [x, y, 너비, 높이]}  평평한 바닥
    {"wall": [x, y, 너비, 높이]}                 못 지나는 벽 덩어리
    {"void": [x, y, 너비, 높이]}                 아무것도 없는 검은 칸. 못 지난다
    {"room": [x, y, 너비, 높이], "floor": 지형, "gaps": [["n", 몇째 칸부터, 몇 칸], ...]}  벽으로 두른 방. gaps 는 드나드는 틈(n s w e)
    벽은 가로 두 칸이 한 짝이라 벽과 방의 왼쪽 끝과 너비는 짝수다. 맨 아래 줄은 벽의 받침이다.
    """
    import scmap
    (wide, high), ground, bad = design["size"], design["terrain"], []
    ts, table = ground["tileset"], scmap.tileset_tiles(cli, ground["tileset"])
    flat = {}
    for group, name in sorted(scmap.group_terrain_name(ts).items()):
        flat.setdefault(name, []).append(group)
    L, R, bl, br = WALLS.get(ts, (0, 0, 0, 0))
    look = wall_variants(table, (L, R, bl, br))
    grid = cli.tiles(0, 0, wide, high)
    pools = {}

    def floor(name, x, y):
        pool = pools.setdefault(name, scmap._pair_variants(table, *flat[name][:2]))
        return paired_floor_tile(name, flat[name], pool, seed, x, y, 5, .93)

    def fill(box, paint):
        x0, y0, w, h = box
        for y in range(max(0, y0), min(high, y0 + h)):
            for x in range(max(0, x0), min(wide, x0 + w)):
                grid[y][x] = paint(x, y)

    def wall(box):
        x0, y0, w, h = box
        pick = lambda x: look[random.Random(f"{seed}:{x0}:{y0}:{x // 2}").randrange(len(look))]
        fill(box, lambda x, y: ((br if x % 2 else bl) if y == y0 + h - 1 and h > 1 else (R if x % 2 else L)) << 4 | pick(x))

    for n, row in enumerate(ground["rects"]):
        kind = next((k for k in ("room", "wall", "void", "box") if k in row), None)
        where, box = f"terrain.rects[{n}]", row.get(kind)
        if not kind or not (isinstance(box, list) and len(box) == 4) or set(row) - {"room", "wall", "void", "box", "floor", "gaps"}:
            bad.append(f"{where}: floor 와 box, wall, void, room 가운데 하나의 꼴로 적으세요. 네모는 [x, y, 너비, 높이] 입니다")
            continue
        if kind in ("room", "box") and row.get("floor") not in flat:
            bad.append(f"{where}: 바닥 {row.get('floor')} 은 타일셋 {ts} 에 없습니다. 쓸 수 있는 것: {', '.join(sorted(flat))}")
            continue
        if kind in ("room", "wall") and (not look or box[0] % 2 or box[2] % 2):
            bad.append(f"{where}: 타일셋 {ts} 에는 벽으로 쓸 그림이 없습니다. {', '.join(map(str, WALLS))} 가운데서 고르거나 void 로 막으세요" if not look
                       else f"{where}: 벽의 왼쪽 끝과 너비는 짝수여야 그림이 이어집니다")
            continue
        if kind == "void":
            fill(box, lambda x, y: 0)
        elif kind == "wall":
            wall(box)
        elif kind == "box":
            fill(box, lambda x, y: floor(row["floor"], x, y))
        else:
            x, y, w, h = box
            wall([x, y, w, 1]), wall([x, y + h - 2, w, 2])
            fill([x + 1, y + 1, w - 2, h - 3], lambda i, j: floor(row["floor"], i, j))
            for i in (x, x + w - 1):
                fill([i, y, 1, h - 2], lambda a, b: (R if a % 2 else L) << 4 | look[0])
            for side, k, wide_gap in row.get("gaps", []):
                fill(SIDES[side](x, y, w, h, k, wide_gap), lambda i, j: floor(row["floor"], i, j))
    if bad:
        raise ValueError("\n".join(bad))
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


# --- 재기 ---

class Yard(BuildingYard):
    def near(self, name, spots):
        return super().near(name, spots)


def looks(design, cli, area, busy, say=lambda line: None):
    """깨진 타일과 텅 빈 벌판을 거른다. 네모난지 둥근지는 안 본다. 취향은 say 로 알리기만 한다."""
    import scmap
    wide, high = design["size"]
    tileset = design["terrain"]["tileset"]
    names, table = scmap.group_terrain_name(tileset), scmap.tileset_tiles(cli, tileset)
    rows = cli.tiles(0, 0, wide, high)
    kind = [[names.get(v >> 4) for v in row] for row in rows]
    count = {}
    for row in kind:
        for k in row:
            count[k] = count.get(k, 0) + 1
    total, bad = wide * high, []
    broken = [(x, y) for y, row in enumerate(rows) for x, v in enumerate(row) if v and v not in table]
    if broken:
        bad.append(f"terrain: 타일셋에 없는 그림이 {len(broken)}칸 있습니다. 첫 자리 {broken[0]}")
    real = [k for k, n in count.items() if k and n >= total * .015]
    if len(real) < 3:
        say(f"알림: 지형 종류가 {len(real)}가지뿐입니다. 밋밋하면 바닥 무늬를 더하세요")
    walked = len({(x // 4, y // 4) for x, y in area})
    if walked < total * .08:
        bad.append(f"terrain: 걸어 다닐 수 있는 땅이 {walked * 100 // total}% 뿐입니다. 막힌 데가 없는지 보세요")
    elif walked > total * .85:
        say(f"알림: 걸어 다닐 수 있는 땅이 {walked * 100 // total}% 입니다. 막는 땅이 거의 없습니다")
    if "terrain" in design.get("bend", {}):
        return bad
    # 어디를 봐도 똑같은 바닥만 보이는 곳: 지형 경계나 건물에서 가장 먼 칸
    far = [[None] * wide for _ in range(high)]
    line = deque()
    for y in range(high):
        for x in range(wide):
            edge = (x, y) in busy or any(0 <= y + j < high and 0 <= x + i < wide and kind[y + j][x + i] != kind[y][x]
                                         for i, j in ((1, 0), (0, 1), (-1, 0), (0, -1)))
            if edge:
                far[y][x] = 0
                line.append((x, y))
    while line:
        x, y = line.popleft()
        for i, j in ((1, 0), (0, 1), (-1, 0), (0, -1)):
            if 0 <= y + j < high and 0 <= x + i < wide and far[y + j][x + i] is None:
                far[y + j][x + i] = far[y][x] + 1
                line.append((x + i, y + j))
    worst = max((far[y][x] or 0, (x, y)) for x, y in {(x // 4, y // 4) for x, y in area})
    if worst[0] > 11:
        bad.append(f"terrain: {worst[1]} 둘레가 빈 벌판입니다(가장 가까운 볼거리까지 {worst[0]}칸). 바닥 무늬나 벽, 기지를 더하세요. 사용자가 벌판을 바라면 bend.terrain 에 까닭을 적으세요")
    return bad


def decorate(cli, design, busy, want, seed=1):
    """바닥과 같은 갈래의 잔해를 흩는다. 걷기를 막지 않는 것만 쓴다."""
    return decorate_and_flatten_all(cli, design["terrain"]["tileset"], design["size"], busy, want, seed)
