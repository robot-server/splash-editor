"""설계에 적힌 도형으로 땅을 그리고, 이어질 곳은 이어지고 끊길 곳은 끊겼는지 잰다. 자리도 모양도 여기에는 없다.

도형 (상자 안 좌표, 타일):
    ["o", x, y, rx, ry]             타원
    ["r", 반폭, x1, y1, x2, y2...]   꺾이는 길
    ["b", x, y, w, h]               모서리가 닳은 네모
    ["-", 도형]                      그 자리를 파낸다
"""
from __future__ import annotations

import math
import os
import tempfile

# 타일셋마다: 이름, 못 걷는 바탕, 바닥(건물을 지을 수 있다), 얹는 바닥 {이름: (건물을 지을 수 있나, 색)}. 얹는 바닥은 모두 걸을 수 있다.
SETS = {
    0: ("Badlands", "Water", "Dirt", {"Grass": (1, "누런 풀"), "Mud": (1, "검은 진흙"), "Asphalt": (1, "검은 포장"), "Rocky Ground": (0, "잔돌")}),
    1: ("Space", "Space", "Platform", {"Plating": (1, "밝은 철판"), "Dark Platform": (1, "짙은 철판"), "Solar Array": (0, "검은 격자")}),
    3: ("Ash", "Magma", "Dirt", {"Shale": (0, "푸른 회색 자갈"), "Broken Rock": (0, "붉은 자갈"), "Lava": (0, "붉게 갈라진 땅")}),
    4: ("Jungle", "Water", "Dirt", {"Jungle": (1, "짙은 풀"), "Mud": (1, "검은 진흙"), "Ruins": (0, "밝은 돌바닥"), "Rocky Ground": (0, "잔돌")}),
    5: ("Desert", "Tar", "Dirt", {"Sand Dunes": (1, "노란 모래"), "Dried Mud": (1, "짙은 흙"), "Crags": (0, "붉은 자갈"), "Rocky Ground": (0, "잔돌")}),
    6: ("Ice", "Water", "Snow", {"Dirt": (1, "맨흙"), "Grass": (1, "풀"), "Moguls": (1, "눈 물결"), "Rocky Snow": (0, "잔돌")}),
    7: ("Twilight", "Water", "Dirt", {"Crushed Rock": (1, "회색 자갈"), "Mud": (1, "검은 진흙"), "Flagstones": (1, "검푸른 돌바닥"), "Crevices": (0, "갈라진 틈")}),
}
SPREAD = {6: (6, 3)}                         # 붓 한 점이 옆, 위아래로 번지는 타일 수. 안 적은 것은 (3, 1.6)
SIZES = (64, 96, 128, 192, 256)


def wave(x: float, y: float, seed: float = 0) -> float:
    s = seed * 1.7
    return (.45 * math.sin(x * .61 + y * .23 + s) + .4 * math.sin(y * .71 - x * .19 + 2 * s) + .25 * math.sin((x + y) * 1.1 - s))


def one(s, x: float, y: float) -> float:
    if s[0] == "o":
        return (1 - math.hypot((x - s[1]) / s[3], (y - s[2]) / s[4])) * min(s[3], s[4])
    if s[0] == "b":
        cx, cy, a, b = s[1] + s[3] / 2, s[2] + s[4] / 2, s[3] / 2, s[4] / 2
        dx, dy, cut = a - abs(x - cx), b - abs(y - cy), min(a, b) * .5
        return min(dx, dy) if dx > cut or dy > cut else min(dx, dy, dx + dy - cut * .8)
    half, pts, best = s[1], list(zip(s[2::2], s[3::2])), -99.0
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = max(best, half - math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def inside(shapes, x: float, y: float) -> float:
    """도형 안쪽이면 양수. 단위는 대략 타일."""
    best = max((one(s, x, y) for s in shapes if s[0] != "-"), default=-99.0)
    return min([best] + [-one(s[1], x, y) for s in shapes if s[0] == "-"])


def core(shapes, x, y, w, spread) -> bool:
    """붓이 번지는 만큼 안쪽만 칠한다. 좁은 길과 작은 터는 안쪽이 남지 않으므로 가운데는 언제나 칠한다."""
    sx, sy = spread
    if min(inside(shapes, x + dx, y + dy) for dx, dy in ((sx, 0), (-sx, 0), (0, sy), (0, -sy))) + w > 0:
        return True
    if any(s[0] == "-" and one(s[1], x, y) > .5 - sx for s in shapes):
        return False
    return any(s[0] == "r" and one(s, x, y) > s[1] - 1.05 or
               s[0] == "o" and math.hypot((x - s[1]) / max(s[3] - sx, 2.1), (y - s[2]) / max(s[4] - sy, 1.1)) <= 1 for s in shapes)


def turned(area: dict, flip: str) -> dict:
    """시험장을 뒤집은 도형. 자리는 recipe.py 가 따로 뒤집는다."""
    w, h = area["size"]
    fx, fy = (lambda x: w - x) if "x" in flip else (lambda x: x), (lambda y: h - y) if "y" in flip else (lambda y: y)

    def go(s):
        if s[0] == "-":
            return ["-", go(s[1])]
        if s[0] == "o":
            return ["o", fx(s[1]), fy(s[2]), s[3], s[4]]
        if s[0] == "b":
            return ["b", fx(s[1]) - (s[3] if "x" in flip else 0), fy(s[2]) - (s[4] if "y" in flip else 0), s[3], s[4]]
        return s[:2] + [v for a, b in zip(s[2::2], s[3::2]) for v in (fx(a), fy(b))]
    return {**area, "land": [go(s) for s in area["land"]]}


def places(d: dict):
    """(이름, 땅 설정) 을 모두 낸다."""
    yield "lobby", d["lobby"]
    yield "goal", d["goal"]
    if "store" in d:
        yield "store", d["store"]
    for m in d["rooms"]:
        yield m["id"], m
        for b, o in enumerate(m.get("booths", []), 1):
            yield f"{m['id']}#{b}", {**turned(m["arena"], o[2] if len(o) > 2 else ""), "at": o[:2]}


def paint(cli, d: dict) -> None:
    w, h = d["map"]["size"]
    tileset, seed = d["map"]["tileset"], d["map"]["seed"]
    ground, soft_of = SETS[tileset][2:]
    ids, strokes = cli.terrain_types(), {}
    firm = {n for n, s in places(d) if n == "store" or any(n.startswith(m["id"] + "#") for m in d["rooms"] if m["kind"] == "order")}
    for name, area in places(d):
        ox, oy = area["at"]
        cw, ch = area["size"]
        soft = [g for g in area.get("ground", d["map"]["ground"]) if soft_of[g[0]][0] or name not in firm]
        for x in range(max(0, ox), min(w, ox + cw)):
            for y in range(max(1, oy), min(h, oy + ch)):
                if x % 2 or (x // 2 + y) % 2:        # ISOM 마름모의 가운데는 이런 곳뿐이다
                    continue
                lx, ly = x - ox, y - oy
                if not core(area["land"], lx, ly, .4 * wave(x, y, seed), SPREAD.get(tileset, (3, 1.6))):
                    continue
                strokes.setdefault(ground, []).append((x, y, ids[ground], 1))
                if inside(area["land"], lx, ly) < 2.2:
                    continue
                level = wave(x * .55 + 9, y * .8, seed + 1)
                for i, (terrain, low) in enumerate(soft):
                    if (level if i % 2 == 0 else -level) > low:
                        strokes.setdefault(terrain, []).append((x, y, ids[terrain], 1))
                        break
    for name in [ground] + sorted(set(strokes) - {ground}):
        cli.isom_batch(strokes.get(name, []))


def decorate(cli, scmap, d: dict, keep) -> int:
    """걷기를 막지 않는 작은 장식을 흩는다. keep 은 비워 둘 상자들."""
    w, h = d["map"]["size"]
    tileset, seed = d["map"]["tileset"], d["map"]["seed"]
    walk, kinds = scmap.doodad_walk_table(tileset), {}
    for row in cli.doodad_catalogue():
        info = walk.get(row["id"], {})
        if info.get("walk") and info.get("tiles") and row["w"] * row["h"] <= 12:
            kinds.setdefault(row["kind"], []).append(row)
    name = scmap.group_terrain_name(tileset)
    rows = [[name.get(v >> 4) for v in row] for row in cli.tiles(0, 0, w, h)]
    used, lines = set(), []
    for y in range(2, h - 5):
        for x in range(2, w - 5):
            pool = kinds.get(rows[y][x] or "", [])
            pick = (x * 7919 + y * 104729 + seed * 31337) % 1009
            if not pool or pick % 7:
                continue
            row = pool[pick % len(pool)]
            cells = [(x + i, y + j) for i in range(row["w"]) for j in range(row["h"])]
            if any(rows[b][a] != row["kind"] or (a, b) in used for a, b in cells) or any(bx <= a < bx + bw and by <= b < by + bh for bx, by, bw, bh in keep for a, b in cells):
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


def islands(grid) -> list[list[int]]:
    """미니타일 걷기 격자를 이어진 땅마다 번호로 바꾼다. 0 은 못 걷는 곳이다."""
    h, w = len(grid), len(grid[0])
    out, n = [[0] * w for _ in range(h)], 0
    for sy in range(h):
        for sx in range(w):
            if not grid[sy][sx] or out[sy][sx]:
                continue
            n += 1
            out[sy][sx], stack = n, [(sx, sy)]
            while stack:
                x, y = stack.pop()
                for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= a < w and 0 <= b < h and grid[b][a] and not out[b][a]:
                        out[b][a] = n
                        stack.append((a, b))
    return out


def check(cli, scmap, d: dict, boxes: dict, halls: list) -> list[str]:
    """그린 땅을 다시 읽어 설계대로인지 본다. boxes 는 recipe.locations 가 준 타일 상자다."""
    w, h = d["map"]["size"]
    tileset, bad, owner = d["map"]["tileset"], [], {}
    label = islands([list(row) for row in scmap.walk_grid(cli, tileset, 0, 0, w, h)])
    props, tiles, name = scmap.tileset_tiles(cli, tileset), cli.tiles(0, 0, w, h), scmap.group_terrain_name(tileset)

    def of(key):
        """그 상자에서 가장 넓은 땅의 번호. 가운데 한 점만 보면 장식 하나에 틀린다."""
        x, y, a, b = boxes[key]
        cells = [label[j][i] for j in range(int(y * 4), min(h * 4, int((y + b) * 4))) for i in range(int(x * 4), min(w * 4, int((x + a) * 4))) if label[j][i]]
        return max(set(cells), key=cells.count) if cells else 0

    def firm(key):
        """발판을 놓을 가운데 타일이 다 걸을 수 있나."""
        x, y, a, b = boxes[key]
        i, j = int(x + a / 2) * 4, int(y + b / 2) * 4
        return all(label[j + q][i + p] for p in range(4) for q in range(4) if j + q < h * 4 and i + p < w * 4)

    def dry(key):
        x, y, a, b = boxes[key]
        cells = [label[j][i] for j in range(int(y * 4), int((y + b) * 4)) for i in range(int(x * 4), int((x + a) * 4)) if j < h * 4 and i < w * 4]
        return sum(map(bool, cells)) / max(1, len(cells))

    def joined(where, keys, home):
        for k in keys:
            if not of(k) or of(k) != of(home):
                bad.append(f"{where}: {k.split(' ', 1)[1]} 이 땅 밖이거나 {home.split(' ', 1)[1]} 과 끊겼습니다. land 에 길 도형 [\"r\", 2.5, ...] 을 놓아 이으세요")
            elif k.split(" ")[-1].startswith(("lives", "one", "coin", "door", "bay", "pad")) and not firm(k):
                bad.append(f"{where}: {k.split(' ', 1)[1]} 발판의 가운데가 걸을 수 없는 곳에 걸쳤습니다. 1~2타일 안으로 옮기세요")
            elif dry(k) < (.3 if " zone" in k else .5 if k.endswith("board") else .7):
                bad.append(f"{where}: {k.split(' ', 1)[1]} 자리의 {1 - dry(k):.0%} 가 걸을 수 없는 곳입니다. 가장자리에서 2~3타일 안으로 옮기거나 땅을 넓히세요")
    joined("lobby", ["lobby lives", "lobby one", "lobby coin"], "lobby start")
    for n, m in enumerate(d["rooms"], 1):
        where, r = f"rooms[{m['id']}]", f"r{n}"
        joined(where, [f"{r} back"] + ([f"{r} entry", f"{r} gate"] if n > 1 else []) + [k for k in boxes if k.startswith((f"{r} door", f"{r} bay"))], f"{r} back")
        for b in range(1, len(m.get("booths", [])) + 1):
            a = f"{r}b{b} "
            many = lambda key, name: [f"{name}{i}" for i in range(1, len(m["arena"].get(key, [])) + 1)]
            here = {"order": ["board", "from", "to"], "pick": many("marks", "mark"), "siege": ["finish"] + many("zones", "zone"),
                    "kite": many("dens", "den"), "sync": ["pad2"]}.get(m["kind"], [])
            joined(f"{where}.arena({b}째 칸)", [a + k for k in here], a + ("pad1" if m["kind"] == "sync" else "post"))
            if m["kind"] == "gun" and dry(a + "post") < .7:
                bad.append(f"{where}.arena({b}째 칸): post 가 땅 밖입니다")
    for unit, x, y, bw, bh in halls:
        if not all(0 <= y + j < h and 0 <= x + i < w and props[tiles[y + j][x + i]][2] for i in range(bw) for j in range(bh)):
            bad.append(f"건물 자리: {unit} ({x}, {y}) 에는 건물을 지을 수 없습니다. 땅 안쪽으로 옮기거나 land 를 넓히세요")
    ground = SETS[tileset][2]
    for who, area in places(d):
        (ox, oy), (cw, ch) = area["at"], area["size"]
        path = who if "#" not in who else f"rooms[{who.split('#')[0]}].arena"
        for lab in {label[y * 4 + 2][x * 4 + 2] for y in range(oy, min(h, oy + ch)) for x in range(ox, min(w, ox + cw)) if inside(area["land"], x - ox + .5, y - oy + .5) > .5} - {0}:
            owner.setdefault(lab, {})[who] = area
        cells = [(x, y) for y in range(oy, min(h, oy + ch)) for x in range(ox, min(w, ox + cw)) if label[y * 4 + 2][x * 4 + 2]]
        if len(cells) > 220 and sum(name.get(tiles[y][x] >> 4) != ground for x, y in cells) < len(cells) * .1:
            bad.append(f"{path}.ground: {who} 의 바닥이 한 가지뿐입니다. ground 의 문턱을 낮추거나 바닥을 더하세요")
    for group in (g for g in owner.values() if len(g) > 1):
        # 줄줄이 이어졌으면 도형 사이가 가장 좁은 두 곳부터 말한다
        def gap(p, q):
            a, b = group[p], group[q]
            return min(-inside(b["land"], x + a["at"][0] - b["at"][0], y + a["at"][1] - b["at"][1]) for x in range(a["size"][0]) for y in range(a["size"][1]) if inside(a["land"], x, y) > -.5)
        far, p, q = min((gap(p, q), p, q) for i, p in enumerate(group) for q in list(group)[:i])
        bad.append(f"{q} 과 {p} 이 땅으로 이어졌습니다(도형 사이 {max(0, far):.0f}타일). 시험을 안 보고 건너갑니다. 가로로 10타일, 세로로 5타일 넘게 띄우세요"
                   + (f". 이어진 곳 모두: {', '.join(group)}" if len(group) > 2 else ""))
    total = sum(bool(label[y * 4 + 2][x * 4 + 2]) for y in range(h) for x in range(w)) / (w * h)
    if total < .22:
        bad.append(f"map.size: 걸을 수 있는 땅이 {total:.0%} 뿐입니다(22% 이상). 맵을 줄이거나 방과 시험장을 키우세요")
    return bad
