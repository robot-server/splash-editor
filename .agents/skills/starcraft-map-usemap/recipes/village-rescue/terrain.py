"""지형과 자리: 설계의 도형 목록으로 땅을 칠하고, 건물과 길이 맞는지 잰다. 좌표는 모두 타일이다.

어떤 모양을 그릴지는 설계가 정한다. 여기에는 그리는 법과 재는 법만 있다.
"""
from __future__ import annotations

import math
import sys
from collections import deque
from pathlib import Path

_SCRIPTS = str(Path(__file__).resolve().parents[2] / "scripts")
if _SCRIPTS not in sys.path:
    sys.path.append(_SCRIPTS)
from terrain_common import (  # noqa: E402
    VOID, Yard, build_grid, decorate_and_flatten_all, flat, line_gap,
    ordered_isom_strokes, paired_floor_tile, paste_objects as paste, reach_map,
    settle, spiral, wobble
)


def boxy(design, lay=None):
    """타일을 네모로 바로 까는가. terrain.style 이 맵 전체를, 층의 rect 가 그 층만 정한다."""
    return bool((lay or {}).get("rect", design["terrain"]["style"] == "rect"))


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
        if shape.get("square"):          # 가로나 세로로만 난 길. 모서리가 둥글지 않다
            return max(min(shape["wide"] - max(min(ax, bx) - x, x - max(ax, bx), 0), shape["wide"] - max(min(ay, by) - y, y - max(ay, by), 0))
                       for (ax, ay), (bx, by) in zip(shape["line"], shape["line"][1:]))
        return shape["wide"] - line_gap(x, y, shape["line"])
    if "box" in shape:
        cx, cy, wx, wy = shape["box"]
        return min(wx - abs(x - cx), wy - abs(y - cy))
    raise ValueError(f"모르는 도형입니다: {shape}. circle, oval, ring, line, box 를 씁니다")


def curves(design):
    """roads 를 휜 선으로 푼다: (자리, 자리) -> 꺾인 점들. 길 모양과 걷는 시간이 같은 것을 본다.

    네모 지형에서는 직각으로 한 번 꺾는다. 셋째 값이 0 이상이면 가로로 먼저, 음수면 세로로 먼저 간다.
    """
    from design import places
    where, out = places(design), {}
    for a, b, *bend in design["roads"]:
        (ax, ay), (bx, by) = where[a], where[b]
        far, side = math.dist(where[a], where[b]) or 1, (bend or [0])[0]
        if boxy(design):
            corner = [bx, ay] if side >= 0 else [ax, by]
            out[a, b] = [p for n, p in enumerate(([ax, ay], corner, [bx, by])) if n != 1 or corner not in ([ax, ay], [bx, by])]
            continue
        out[a, b] = [[(ax + (bx - ax) * f) - (by - ay) / far * side * w, (ay + (by - ay) * f) + (bx - ax) / far * side * w]
                     for f, w in ((0, 0), (.2, .64), (.4, .96), (.6, .96), (.8, .64), (1, 0))]
    return out


def spread(design, shape, seed):
    """자리를 따라가는 도형을 원과 선으로 푼다. 자리를 옮기면 지형도 따라온다.

    {"roads": 반폭}     roads 에 적은 모든 길       {"places": 더할 칸}  마을·지역·출구마다 둥근 터
    {"halls": 더할 칸}  싸움터·대기실 같은 네모 방   {"villages": 더할 칸}  마을 터만   {"zones": 더할 칸}  싸움 지역만
    halls 에 "only": ["final"] 을 붙이면 그 방만 칠한다(arena, final, hall, room, 싸움터 하나만이면 "arena 이름").
    villages 와 zones 에도 "only": [id] 를 붙일 수 있다
    직접 그린 길은 {"line": ..., "wide": 반폭, "road": true} 로 적어야 막는 땅이 비켜 간다
    """
    from design import halls
    towns, square = [design["home"], *design["villages"]], boxy(design)
    spot = lambda at, r: {"box": [*at, r, r]} if square else {"circle": [*at, r]}
    if "roads" in shape:
        return [{"line": line, "wide": shape["roads"], "road": True, "square": square} for line in curves(design).values()]
    if "places" in shape:
        return [spot(p["at"], p["radius"] + shape["places"]) for p in towns + design["zones"]] \
            + ([spot(design["final"]["portal"], 4 + shape["places"])] if design.get("final") else [])
    if "villages" in shape:
        return [spot(p["at"], p["radius"] + shape["villages"]) for p in towns if p.get("id", "home") in shape.get("only", [p.get("id", "home")])]
    if "zones" in shape:
        return [spot(p["at"], p["radius"] + shape["zones"]) for p in design["zones"] if p["id"] in shape.get("only", [p["id"]])]
    if "halls" in shape:
        return [{"box": [*at, w / 2 + shape["halls"], h / 2 + shape["halls"]]} for name, at, (w, h) in halls(design)
                if {name, name.split()[0]} & set(shape.get("only", ("arena", "final", "hall", "room")))]
    return [shape]


def layers(design):
    """칠할 차례대로 (지형 이름, 칸 집합, 네모로 까는가).

    층마다 shapes(도형들) 또는 patches(무늬: 0~1, 클수록 많이)를 준다. rough 는 가장자리 물결,
    on 은 앞에서 칠한 어느 지형 위에만 칠할지, edge 는 그 지형의 가장자리에서 띄울 칸이다.
    """
    from design import halls
    ground, size = design["terrain"], design["size"]
    kind = [[ground["base"]] * size[0] for _ in range(size[1])]
    out = []
    keep = [(p["at"], p["radius"]) for p in [design["home"], *design["villages"]]]
    keep += [(z["at"], 2.5) for z in design["zones"]] + ([(design["final"]["portal"], 4)] if design.get("final") else [])
    boxes = [{"box": [*at, w / 2, h / 2]} for _, at, (w, h) in halls(design)]
    drawn = [[p for s in lay.get("shapes", []) for p in spread(design, s, ground.get("seed", 1))] for lay in ground["layers"]]
    roads = [s for shapes in drawn for s in shapes if s.get("road")]
    for n, lay in enumerate(ground["layers"]):
        wave = wobble(ground.get("seed", 1) * 31 + n, *lay.get("grain", (.12, .42)))
        cells, square = set(), boxy(design, lay)
        for y in range(2, size[1] - 3):
            for x in range(2, size[0] - 2):
                if "on" in lay and kind[y][x] not in lay["on"]:
                    continue
                if "patches" in lay:
                    ok = wave(x, y) > .62 * (1 - 2 * lay["patches"])
                else:
                    ok = max((inside(s, x, y) for s in drawn[n]), default=-99) + lay.get("rough", 0) * wave(x, y) > 0
                if ok and lay.get("clear"):
                    # 막는 땅은 마을·지역 한가운데·방·길에서 비켜 놓는다
                    gap = lay["clear"]
                    ok = (all(math.dist((x, y), at) > r + gap for at, r in keep)
                          and all(inside(s, x, y) < -gap for s in roads + boxes))
                if ok and lay.get("edge"):
                    e = lay["edge"]
                    ok = all(0 <= y + j < size[1] and 0 <= x + i < size[0] and kind[y + j][x + i] == kind[y][x]
                             for i, j in ((e, 0), (-e, 0), (0, e), (0, -e)))
                if ok:
                    cells |= {(x - x % 2, y), (x - x % 2 + 1, y)} if square else {(x, y)}      # 바닥 그림은 가로 두 칸이 한 짝이다
        for x, y in cells:
            kind[y][x] = lay["paint"]
        out.append((lay["paint"], cells, square))
    return out


def draw(cli, design):
    types = cli.terrain_types()
    for name, square in [(design["terrain"]["base"], False), *((lay["paint"], boxy(design, lay)) for lay in design["terrain"]["layers"])]:
        if name not in types and not (square and name == VOID):
            raise ValueError(f"이 타일셋에 없는 지형입니다: {name}. 쓸 수 있는 것: {', '.join(types)}" + f". 네모 층에는 {VOID} 도 됩니다" * square)
    painted = layers(design)
    for name, cells, square in painted:
        if square:
            continue
        # ISOM 마름모의 중심은 x 가 짝수이고 (x/2 + y) 가 짝수인 곳이다
        cli.isom_batch(ordered_isom_strokes(cells, types[name]))
    if any(square for *_, square in painted):
        tile(cli, design, [(name, cells) for name, cells, square in painted if square])


def tile(cli, design, painted):
    """네모 층을 타일로 바로 깐다. 붓(isom) 층을 다 칠한 다음이라 적은 차례와 상관없이 위에 온다."""
    import scmap
    ts, (wide, high), seed = design["terrain"]["tileset"], design["size"], design["terrain"].get("seed", 1)
    known, groups = scmap.tileset_tiles(cli, ts), {}
    for group, name in sorted(scmap.group_terrain_name(ts).items()):
        groups.setdefault(name, []).append(group)
    grid = cli.tiles(0, 0, wide, high)
    for name, cells in painted:
        pool = scmap._pair_variants(known, *groups[name][:2]) if name != VOID else []
        for x, y in cells:
            grid[y][x] = paired_floor_tile(name, groups[name], pool, seed, x, y, 5, .93) if name != VOID else 0
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


# --- 재기 ---

def looks(design, cli, area, busy):
    """(거절할 까닭, 알림). 네모라는 이유로는 거르지 않는다. 텅 빈 벌판만 막고, bend.terrain 에 까닭이 있으면 그것도 푼다."""
    import scmap
    wide, high = design["size"]
    names = scmap.group_terrain_name(design["terrain"]["tileset"])
    rows = cli.tiles(0, 0, wide, high)
    kind = [[names.get(v >> 4) for v in row] for row in rows]
    count = {}
    for row in kind:
        for k in row:
            count[k] = count.get(k, 0) + 1
    total, bad, notes = wide * high, [], []
    base = design["terrain"]["base"]
    land = sum(n for k, n in count.items() if k and k != base)      # 바탕과 경계 타일을 뺀 땅에서 눈에 띄는 것만 센다
    real = [k for k, n in count.items() if k and (k == base or n >= land * .025)]
    if len(real) < 4:
        notes.append(f"지형 종류가 {len(real)}가지뿐이라 밋밋할 수 있습니다. 그림으로 보세요")
    walked = len({(x // 4, y // 4) for x, y in area})
    if not .12 <= walked / total <= .70:
        notes.append(f"걸어 다닐 수 있는 땅이 {walked * 100 // total}% 입니다. 너무 휑하거나 좁지 않은지 그림으로 보세요")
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
        bad.append(f"terrain.layers: {worst[1]} 둘레가 빈 벌판입니다(가장 가까운 볼거리까지 {worst[0]}칸). 바닥 무늬나 막는 땅을 더하세요. 사용자가 휑한 땅을 바라면 그 말을 bend.terrain 에 적으세요")
    if "terrain" in design.get("bend", {}):
        return [], []
    return bad, notes


# --- 한 번에 놓기 ---

# 뽑지 않는 장식(렌더로 확인): 바탕이 밝아 네모로 떠 보이는 정글의 해골, 글과 상표가 적힌 우주의 광고판
SKIP = {4: {188, 189, 190}, 1: set(range(128, 136))}


def decorate(cli, design, busy, want):
    """바닥과 같은 갈래의 잔해를 흩는다. 걷기를 막지 않는 것만 쓴다."""
    terrain = design["terrain"]
    return decorate_and_flatten_all(cli, terrain["tileset"], design["size"], busy, want,
                             terrain.get("seed", 1), SKIP.get(terrain["tileset"], ()))
