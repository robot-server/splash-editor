"""설계에 적힌 방과 길로 땅을 그린다. 좌표는 모두 타일이고, 자리와 모양은 여기에 두지 않는다.

방은 at 과 r(가로·세로 반지름)로 적는 둥근 덩어리이거나 points 로 적는 다각형이다. from 에 앞 방을 적으면
via 의 점들을 지나는 길이 난다. 경계는 물결을 섞어 흔들므로 네모로 적어도 자로 자른 듯한 벽은 나오지 않는다.
"""
import math
import random

GROW = 2          # 지형 붓이 칠한 자리 둘레로 번지는 칸. 이만큼 안쪽만 칠해야 적은 폭대로 나온다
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
            for r in rooms if r.get("from")]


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


def layers(design):
    """그릴 차례대로 [(지형 이름, 칸 집합)]. 벽 위 무늬를 먼저 그린다. 나중에 그리면 이음매가 길을 덮는다."""
    land, (w, h) = design["land"], design["size"]
    rooms = design["rooms"] + ([design["mail"]] if design.get("mail") else [])
    seed = land.get("seed", 1)
    edge, wall, floor, lines = ripple(seed), [], set(), roads(design["rooms"])
    spots = {}
    marks = [(n, ripple(seed + 1 + i)) for i, n in enumerate(land.get("wall_marks", []))]
    path = [(n, ripple(seed + 40 + i)) for i, n in enumerate(land.get("road_marks", []))]
    walls, tops = [set() for _ in marks], [set() for _ in path]
    for y in range(h + 1):
        for x in range(w + 1):
            wave = edge(x, y)
            room, inner = max(((depth(r, x, y) + 1.5 * wave - GROW, r) for r in rooms), key=lambda g: g[0])
            road = max((max(wide / 2 - GROW + .7 * wave, THREAD) - near((x, y), line) for _a, _b, line, wide in lines), default=-99)
            open_ = max(room, road)
            if open_ > 0:
                floor.add((x, y))
                if room > 1 and inner.get("floor"):
                    spots.setdefault(inner["floor"], set()).add((x, y))
                elif road > .4 and room < -1:
                    for i, (row, noise) in enumerate(path):
                        if noise(x, y) > row[1]:
                            tops[i].add((x, y))
            else:
                for i, (row, noise) in enumerate(marks):       # [지형, 벽에서 떨어진 칸, 드문 정도]
                    if open_ < -row[1] and noise(x, y) > row[2]:
                        walls[i].add((x, y))
    wall = [(row[0], cells) for (row, _n), cells in zip(marks, walls)]
    paint = [(name, {(x, y) for y in range(h + 1) for x in range(w + 1) if depth(shape, x, y) + 1.2 * edge(x, y) > 0})
             for name, shape in land.get("paint", [])]
    return wall + [(land["floor"], floor)] + list(spots.items()) + [(row[0], c) for (row, _n), c in zip(path, tops)] + paint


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
