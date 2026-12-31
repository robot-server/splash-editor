"""설계에 적힌 방과 길로 땅을 그린다. 좌표는 모두 타일이고, 자리와 모양은 여기에 두지 않는다.

방은 at 과 r(가로·세로 반지름)로 적는 둥근 덩어리이거나 points 로 적는 다각형이다. from 에 앞 방을 적으면
via 의 점들을 지나는 길이 난다. 경계는 물결을 섞어 흔들므로 네모로 적어도 자로 자른 듯한 벽은 나오지 않는다.
"""
import math
import random

GROW = 2          # 지형 붓이 칠한 자리 둘레로 번지는 칸. 이만큼 안쪽만 칠해야 적은 폭대로 나온다
BANK = 9          # 램프 좌우로 벼랑을 비스듬히 곧게 깎는 칸
SLOPES = {"left": 1, "right": -1}      # 램프는 벼랑이 가로 두 칸에 세로 한 칸씩 비스듬한 자리에만 맞물린다
THREAD = 1.1      # 길 한가운데에서 이만큼은 언제나 칠한다. 더 가늘면 붓 자리가 끊긴다

TILESETS = ("Badlands", "Space Platform", "Installation", "Ashworld", "Jungle", "Desert", "Ice", "Twilight")


def segment(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def near(p, line):
    return min(segment(p, a, b) for a, b in zip(line, line[1:]))


def depth(shape, x, y):
    """모양 안으로 들어온 깊이. 밖이면 음수다."""
    if "points" in shape:
        pts, inside = shape["points"], False
        for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
            if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                inside = not inside
        d = near((x, y), pts + pts[:1])
        return d if inside else -d
    (cx, cy), (rx, ry), p = shape["at"], shape["r"], shape.get("corner", 2.6)
    q = (abs((x - cx) / rx) ** p + abs((y - cy) / ry) ** p) ** (1 / p)
    return (1 - q) * min(rx, ry)


def box(shape):
    if "points" in shape:
        xs, ys = zip(*shape["points"])
        return min(xs), min(ys), max(xs), max(ys)
    (x, y), (rx, ry) = shape["at"], shape["r"]
    return x - rx, y - ry, x + rx, y + ry


def middle(room):
    a, b, c, d = box(room)
    return tuple(room.get("at") or ((a + c) / 2, (b + d) / 2))


def roads(rooms):
    """[(앞 방, 방, 지나는 점들, 폭)]"""
    at = {r["id"]: middle(r) for r in rooms}
    return [(r["from"], r["id"], [at[r["from"]], *map(tuple, r.get("via", [])), at[r["id"]]], r.get("width", 6))
            for r in rooms if r.get("from") and not r.get("ramp")]


def walk_line(line, step=.25):
    """꺾인 길을 일정한 간격의 점으로."""
    out = []
    for a, b in zip(line, line[1:]):
        n = max(1, round(math.dist(a, b) / step))
        out += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
    return out + [line[-1]]


def ripple(seed):
    rng = random.Random(seed)
    waves = [(rng.uniform(.12, .5), rng.uniform(.12, .5), rng.uniform(0, 6.3)) for _ in range(5)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 5


def bank(design, x, y):
    """램프 둘레에서 벼랑 선보다 얼마나 낮은 쪽인지. 양수면 낮은 땅, 음수면 언덕, 램프에서 멀면 None 이다."""
    for r in design["rooms"]:
        if r.get("ramp"):
            (rx, ry), way = r["ramp"]["at"], SLOPES[r["ramp"]["down"]]
            if abs(x - rx) <= BANK and abs(y - ry) <= BANK:
                return y - ry - way * (x - rx) / 2
    return None


def layers(design):
    """그릴 차례대로 [(지형 이름, 칸 집합)]. 벽 위 무늬를 먼저 그린다. 나중에 그리면 이음매가 길을 덮는다."""
    land, (w, h) = design["land"], design["size"]
    # 언덕 위의 방은 파내지 않는다. 벽이 되는 높은 땅이 그대로 바닥이고, 램프로 오르내린다
    every = design["rooms"] + [design[k] for k in ("mail", "base") if design.get(k)]
    rooms, hills = ([r for r in every if bool(r.get("high")) == high] for high in (False, True))
    seed = land.get("seed", 1)
    edge, wall, floor, lines = ripple(seed), [], set(), roads(design["rooms"])
    spots = {}
    marks = [(n, ripple(seed + 1 + i)) for i, n in enumerate(land.get("wall_marks", []))]
    path = [(n, ripple(seed + 40 + i)) for i, n in enumerate(land.get("road_marks", []))]
    walls, tops = [set() for _ in marks], [set() for _ in path]
    # 얼룩: 방마다 한 가지로 칠하면 단조롭다. 땅의 높이마다 여러 바닥을 물결로 섞는다
    blots = [(row, ripple(seed + 80 + i), set()) for i, row in enumerate(land.get("blots", []))]

    def stain(x, y, deep, high):
        if high and design.get("base") and depth(design["base"], x, y) > -3:
            return               # 생산 구역에는 건물이 선다. 못 짓는 바닥이 섞이지 않게 비워 둔다
        for (_n, least, edge_, *up), noise, cells in blots:     # [지형, 드문 정도, 벼랑에서 떨어진 칸, 언덕이면 1]
            if bool(up and up[0]) == high and deep > edge_ and noise(x, y) > least:
                cells.add((x, y))
    for y in range(h + 1):
        for x in range(w + 1):
            wave = edge(x, y)
            room, inner = max(((depth(r, x, y) + 1.5 * wave - GROW, r) for r in rooms), key=lambda g: g[0])
            road = max((max(wide / 2 - GROW + .7 * wave, THREAD) - near((x, y), line) for _a, _b, line, wide in lines), default=-99)
            open_, side = max(room, road), bank(design, x, y)
            if side is not None and abs(side) < 8:       # 램프 앞뒤는 무늬 없이 곧은 벼랑만 남긴다
                if side > 0:
                    floor.add((x, y))
                continue
            if open_ > 0:
                floor.add((x, y))
                stain(x, y, open_, False)
                if room > 1 and inner.get("floor"):
                    spots.setdefault(inner["floor"], set()).add((x, y))
                elif road > .4 and room < -1:
                    for i, (row, noise) in enumerate(path):
                        if noise(x, y) > row[1]:
                            tops[i].add((x, y))
            else:
                stain(x, y, -open_ - GROW, True)
                hill = next((r for r in hills if depth(r, x, y) + 1.5 * wave > 2 and open_ < -4), None)
                if hill:
                    if hill.get("floor"):
                        spots.setdefault(hill["floor"], set()).add((x, y))
                    continue
                for i, (row, noise) in enumerate(marks):       # [지형, 벽에서 떨어진 칸, 드문 정도]
                    if open_ < -row[1] and noise(x, y) > row[2]:
                        walls[i].add((x, y))
    wall = [(row[0], cells) for (row, _n), cells in zip(marks, walls)]
    paint = [(name, {(x, y) for y in range(h + 1) for x in range(w + 1) if depth(shape, x, y) + 1.2 * edge(x, y) > 0})
             for name, shape in land.get("paint", [])]
    return wall + [(land["floor"], floor)] + [(row[0], cells) for row, _n, cells in blots] + list(spots.items()) + [(row[0], c) for (row, _n), c in zip(path, tops)] + paint


def draw(cli, design):
    """한 번에 보낸다. 나눠 보내면 그때마다 맵을 열고 저장한다."""
    types, strokes, (w, h) = cli.terrain_types(), [], design["size"]
    for name, cells in layers(design):
        if name not in types:
            raise ValueError(f"{design['land']['tileset']} 타일셋에 없는 지형입니다: {name} (있는 것: {', '.join(types)})")
        # ISOM 마름모의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
        strokes += [(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                    if x % 2 == 0 and (x // 2 + y) % 2 == 0 and x < w and y < h]
    cli.isom_batch(strokes)


def ramps(cli, design):
    """언덕 방마다 비스듬한 벼랑에 램프를 놓는다. 배치 표에 맞고 위아래가 걸어서 이어지는 자리만 쓴다. 놓인 칸을 돌려준다."""
    import scmap
    number, out = TILESETS.index(design["land"]["tileset"]), set()
    for r in design["rooms"]:
        if not r.get("ramp"):
            continue
        (x, y), way = r["ramp"]["at"], r["ramp"]["down"]
        dx, dy = (-1 if way == "left" else 1), 1
        # 가로세로 6칸짜리가 벼랑과 이음매 없이 맞물리는 본디 램프다. 곧은 벼랑에 끼우는 네모난 판은 쓰지 않는다
        kinds = [c for c in scmap.ramp_candidates(number, way) if c.get("walks") and (c["w"], c["h"]) == (6, 6)]
        around = sorted(((a, b) for a in range(-7, 8) for b in range(-6, 7) if (x - 3 + a) % 2 == 0), key=lambda q: abs(q[1] - SLOPES[way] * q[0] / 2) * 2 + abs(q[0]))
        spot = next((s for a, b in around for c in kinds if (s := stair(cli, number, c, round(x - 3 + a), round(y - 3 + b), dx, dy))), None)
        if not spot:
            raise ValueError(f"방 {r['id']} 의 램프를 놓지 못했습니다. ramp.at 을 언덕 가장자리({x},{y} 근처)에서 옮기세요. 좌우로 {BANK}칸은 비어 있어야 합니다.")
        out |= {(a, b) for a in range(spot[0] - 1, spot[0] + spot[2] + 1) for b in range(spot[1] - 1, spot[1] + spot[3] + 1)}
    cli._tile_grid = None
    return out


def stair(cli, number, kind, x, y, dx, dy):
    """램프 하나를 놓아 보고, 안 이어지면 되돌린다."""
    import scmap
    w, h, (mw, mh) = kind["w"], kind["h"], (cli.info()[k] for k in ("width", "height"))
    if x < 0 or y < 0 or x + w > mw or y + h > mh:
        return None
    if not cli.doodad_fits(kind["id"], *scmap.doodad_anchor(x, y, w, h)):
        return None
    before, count = cli.tiles(x, y, w, h), len(cli.doodads())
    try:
        scmap.place_doodad(cli, kind["id"], x, y, w, h)
    except scmap.CliError:
        return None
    x0, y0 = max(0, x - 8), max(0, y - 8)
    grid = scmap.walk_grid(cli, number, x0, y0, min(w + 16, mw - x0), min(h + 16, mh - y0))
    cx, cy = x + w / 2, y + h / 2
    high, low = (scmap.nearest_walkable(grid, round((cx + s * dx * (w / 2 + 3) - x0) * 4), round((cy + s * dy * (h / 2 + 3) - y0) * 4)) for s in (-1, 1))
    if high and low and scmap.walk_reachable(grid, high, low):
        return x, y, w, h
    if len(cli.doodads()) > count:
        cli.edit("doodad", "remove", cli.path, str(count), "--install", cli.install)
    cli.paste_tiles(x, y, before)
    cli._tile_grid = None
    return None
