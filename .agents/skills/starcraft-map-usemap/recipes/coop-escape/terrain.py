"""설계에 적힌 도형으로 섬을 그리고, 길과 자리가 맞는지 잰다. 자리도 모양도 여기에는 없다.

도형 (섬 안 좌표, 타일):
    ["o", x, y, rx, ry]            타원
    ["r", 반폭, x1, y1, x2, y2...]  꺾이는 길
    ["b", x, y, w, h]              모서리가 닳은 네모
    ["-", 도형]                     그 자리를 물로 파낸다 (못, 고리 섬, 만)
가장자리는 잔물결로 흔들고 붓질은 모두 ISOM 이라 해안이 저절로 이어진다.
"""
from __future__ import annotations

import math
import os
import tempfile

import missions
from missions import placed

# 타일셋마다: 이름, 못 걷는 바탕, 섬 바닥(건물을 지을 수 있다), 얹는 바닥 {이름: (건물을 지을 수 있나, 색)}.
# 바탕 위에 하나씩 깔고 타일 속성을 읽어 정했다. 얹는 바닥은 모두 걸을 수 있고 가장자리도 길을 막지 않는다.
SETS = {
    0: ("Badlands", "Water", "Dirt", {"Grass": (1, "누런 풀"), "Mud": (1, "검은 진흙"), "Asphalt": (1, "검은 포장"), "Rocky Ground": (0, "잔돌")}),
    1: ("Space", "Space", "Platform", {"Plating": (1, "밝은 철판"), "Dark Platform": (1, "짙은 철판"), "Solar Array": (0, "검은 격자")}),
    3: ("Ash", "Magma", "Dirt", {"Shale": (0, "푸른 회색 자갈"), "Broken Rock": (0, "붉은 자갈"), "Lava": (0, "붉게 갈라진 땅")}),
    4: ("Jungle", "Water", "Dirt", {"Jungle": (1, "짙은 풀"), "Mud": (1, "검은 진흙"), "Ruins": (0, "밝은 돌바닥"), "Rocky Ground": (0, "잔돌")}),
    5: ("Desert", "Tar", "Dirt", {"Sand Dunes": (1, "노란 모래"), "Dried Mud": (1, "짙은 흙"), "Crags": (0, "붉은 자갈"), "Rocky Ground": (0, "잔돌")}),
    6: ("Ice", "Water", "Snow", {"Dirt": (1, "맨흙"), "Grass": (1, "풀. 둘레에 맨흙이 깔린다"), "Moguls": (1, "눈 물결"), "Rocky Snow": (0, "잔돌")}),
    7: ("Twilight", "Water", "Dirt", {"Crushed Rock": (1, "회색 자갈"), "Mud": (1, "검은 진흙"), "Flagstones": (1, "검푸른 돌바닥"), "Crevices": (0, "갈라진 틈")}),
}
# 섬 바닥에 얹으면 가장자리가 길을 막아 쓰지 않는 것
RIMS = {0: "High Dirt, High Grass, Structure", 1: "Low Platform, Rusty Pit, High Platform, High Plating, Elevated Catwalk", 3: "High Dirt, High Lava, High Shale",
        4: "Raised Jungle, Temple, High 로 시작하는 것", 5: "Sandy Sunken Pit, Compound, High 로 시작하는 것", 6: "Ice, Outpost, High 로 시작하는 것",
        7: "Sunken Ground, Basilica, High 로 시작하는 것"}
# 붓 한 점이 옆, 위아래로 번지는 타일 수. Ice 의 눈밭은 둘레에 맨흙이 한 겹 더 깔려 두 배로 번진다.
SPREAD = {6: (6, 3)}
SIZES = (64, 96, 128, 192, 256)


def wave(x: float, y: float, seed: float = 0) -> float:
    """같은 설계면 늘 같은 물결. seed 를 바꾸면 해안과 얼룩만 바뀐다. 구도는 설계가 정한다."""
    s = seed * 1.7
    return (.45 * math.sin(x * .61 + y * .23 + s) + .4 * math.sin(y * .71 - x * .19 + 2 * s)
            + .25 * math.sin((x + y) * 1.1 - s))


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


def core(shapes, x, y, w, spread=(3, 1.6)) -> bool:
    """붓 한 점이 옆과 위아래로 번진다(spread). 그만큼 안쪽만 칠한다.
    좁은 길과 작은 섬은 안쪽이 남지 않으므로 가운데는 언제나 칠한다."""
    sx, sy = spread
    if min(inside(shapes, x + dx, y + dy) for dx, dy in ((sx, 0), (-sx, 0), (0, sy), (0, -sy))) + w > 0:
        return True
    if any(s[0] == "-" and one(s[1], x, y) > .5 - sx for s in shapes):
        return False
    for s in shapes:
        if s[0] == "r" and one(s, x, y) > s[1] - 1.05:
            return True
        if s[0] == "o" and math.hypot((x - s[1]) / max(s[3] - sx, 2.1), (y - s[2]) / max(s[4] - sy, 1.1)) <= 1:
            return True
    return False


def places(d: dict):
    """(이름, 섬 설정) 을 모두 낸다. 기술 방도 섬 하나다."""
    yield from ((m["id"], m) for m in d["missions"])
    yield "room", d["room"]


def buildings(spot: dict, d: dict) -> list[tuple]:
    """건물이 서는 자리 (x, y, 너비, 높이). 지을 수 있는 바닥이어야 한다."""
    if "kind" not in spot:
        return [(*at, *missions.FOOT[name]) for name, _p, at in missions.halls(d) if at]
    key = {"raid": "guns", "recall": "nests"}.get(spot.get("kind"))
    return [(*p, 2, 2) for p, _ in placed(spot[key])] if key else []


def paint(cli, d: dict) -> None:
    w, h = d["map"]["size"]
    tileset, seed = d["map"]["tileset"], d["map"].get("seed", 0)
    _name, _void, ground, _soft = SETS[tileset]
    ids = cli.terrain_types()
    strokes: dict[str, list] = {}
    for name, spot in places(d):
        ox, oy = spot["at"]
        cw, ch = spot["size"]
        solid = buildings(spot, d)
        soft = spot.get("ground", d["map"]["ground"])
        for x in range(max(0, ox), min(w, ox + cw)):
            for y in range(max(1, oy), min(h, oy + ch)):
                if x % 2 or (x // 2 + y) % 2:        # ISOM 마름모의 가운데는 이런 곳뿐이다
                    continue
                lx, ly, v = x - ox, y - oy, .6 * wave(x, y, seed)
                if not core(spot["land"], lx, ly, v, SPREAD.get(tileset, (3, 1.6))):
                    continue
                strokes.setdefault(ground, []).append((x, y, ids[ground], 1))
                if inside(spot["land"], lx, ly) < 2.6:
                    continue                 # 물가는 맨바닥으로 둔다
                firm = any(abs(lx - a - aw / 2) < aw / 2 + 5 and abs(ly - b - bh / 2) < bh / 2 + 3 for a, b, aw, bh in solid)
                level = wave(x * .55 + 9, y * .8, seed + 1)
                for i, (terrain, low) in enumerate(soft):
                    if firm and not _soft[terrain][0]:
                        continue             # 건물 둘레에는 지을 수 있는 바닥만
                    if (level if i % 2 == 0 else -level) > low:
                        strokes.setdefault(terrain, []).append((x, y, ids[terrain], 1))
                        break
    for name in [ground] + sorted(set(strokes) - {ground}):
        cli.isom_batch(strokes.get(name, []))


def decorate(cli, scmap, d: dict, keep) -> int:
    """걷기를 막지 않는 작은 장식을 흩는다. keep 은 비워 둘 상자들."""
    w, h = d["map"]["size"]
    tileset, seed = d["map"]["tileset"], d["map"].get("seed", 0)
    walk = scmap.doodad_walk_table(tileset)
    kinds: dict[str, list[dict]] = {}
    for row in cli.doodad_catalogue():
        info = walk.get(row["id"], {})
        if info.get("walk") and info.get("tiles") and row["w"] * row["h"] <= 12:
            kinds.setdefault(row["kind"], []).append(row)
    name = scmap.group_terrain_name(tileset)
    rows = [[name.get(v >> 4) for v in row] for row in cli.tiles(0, 0, w, h)]
    used: set[tuple[int, int]] = set()
    lines = []
    for y in range(2, h - 5):
        for x in range(2, w - 5):
            pool = kinds.get(rows[y][x] or "", [])
            pick = (x * 7919 + y * 104729 + seed * 31337) % 1009
            if not pool or pick % 7:
                continue
            row = pool[pick % len(pool)]
            cells = [(x + i, y + j) for i in range(row["w"]) for j in range(row["h"])]
            if any(rows[b][a] != row["kind"] or (a, b) in used for a, b in cells):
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


def spots(m: dict) -> tuple[list, list]:
    """(시작 자리와 걸어서 이어져야 하는 곳, 땅이기만 하면 되는 곳). 섬 안 좌표."""
    k = m.get("kind")
    if k is None:
        return [m["tokens"], m["shield"], m["heal"], m["caller"], m["signal"]], m.get("build", [])
    if k == "ace":
        return [], []
    if k == "raid":
        return [], [p for p, _ in placed(m["guns"])]
    if k == "recall":
        return [m["start"]], [p for p, _ in placed(m["nests"])] + m["mouths"]
    if k == "storm":
        return [m["start"], m["well"]], []
    if k in ("bomber", "brood", "barrage"):
        return [m["start"], m["den"]], []
    if k == "towers":
        return [m["start"]], []
    out = [m["start"]] + [m[x] for x in ("den", "nest") if x in m] + m.get("runs", []) + m.get("gates", [])
    return out + [p for p, _ in placed(m.get("eggs", []))], []


def check(cli, scmap, d: dict) -> list[str]:
    """그린 땅을 다시 읽어 설계대로인지 본다. 어긋난 것과 고칠 방향을 글로 낸다."""
    w, h = d["map"]["size"]
    tileset = d["map"]["tileset"]
    label = islands([list(row) for row in scmap.walk_grid(cli, tileset, 0, 0, w, h)])
    props, tiles = scmap.tileset_tiles(cli, tileset), cli.tiles(0, 0, w, h)
    bad, owner = [], {}
    path = {n: n if n == "room" else f"missions[{n}]" for n, _ in places(d)}

    def at(o, p):
        return label[int((o[1] + p[1]) * 4 + 2)][int((o[0] + p[0]) * 4 + 2)]
    for name, spot in places(d):
        ox, oy = spot["at"]
        for bx, by, bw, bh in buildings(spot, d):
            if not all(props[tiles[oy + by + j][ox + bx + i]][2] for i in range(bw) for j in range(bh)):
                bad.append(f"{path[name]}: 건물 자리 ({bx}, {by}) 에는 건물을 지을 수 없습니다. 섬 안쪽으로 3타일쯤 옮기거나 land 를 넓히세요")
        for key, half in [("start", (2, 1))] + [(k, (1, 1)) for k in ("den", "gates")] if spot.get("kind") not in (None, "ace", "raid") else []:
            for px, py in placed(spot[key]) and [p for p, _ in placed(spot[key])] if isinstance(spot.get(key, [0])[0], list) else [spot[key]] if key in spot else []:
                wet = [1 for i in range(-half[0], half[0] + 1) for j in (-1, 0, 1) if not at(spot["at"], (px + i, py + j))]
                if wet:
                    bad.append(f"{path[name]}.{key}: ({px}, {py}) 둘레 {half[0] * 2 + 1}x3 타일 가운데 {len(wet)}타일이 물입니다. 유닛이 여럿 나오는 곳이니 물가에서 3타일 넘게 안쪽으로 옮기세요")
        joined, solid = spots(spot)
        home = at(spot["at"], joined[0]) if joined else 0
        for p in joined:
            if not at(spot["at"], p) or at(spot["at"], p) != home:
                bad.append(f"{path[name]}.land: {p[:2]} 이 물 위거나 시작 자리와 끊겼습니다. land 에 길 도형 [\"r\", 3, ...] 을 놓아 이으세요")
        for p in solid:
            if not at(spot["at"], p):
                bad.append(f"{path[name]}.land: {p[:2]} 이 물 위입니다. 자리를 옮기거나 그 밑에 땅을 놓으세요")
        for s in spot["land"]:
            hole = [(x, y) for x in range(spot["size"][0]) for y in range(spot["size"][1]) if s[0] == "-" and one(s[1], x + .5, y + .5) > .5]
            dry = sum(bool(at(spot["at"], p)) for p in hole)
            if hole and dry > len(hole) * .5:
                bad.append(f"{path[name]}.land: 파낸 자리 {s} 가 {dry / len(hole):.0%} 메워져 걸어서 지나갑니다. 반지름을 가로 2, 세로 1 넘게 키우세요")
        if spot.get("kind") == "kite" and not ring(spot, lambda p: bool(at(spot["at"], p))):
            bad.append(f"{path[name]}.land: 한 바퀴 돌 수 있는 고리가 아닙니다. 큰 타원 가운데를 [\"-\", [\"o\", x, y, 5, 3]] 으로 파고, 물 둘레 땅을 사방 7타일 넘게 남기세요")
        here = {label[y][x] for y in range(oy * 4, min(h, oy + spot["size"][1]) * 4) for x in range(ox * 4, min(w, ox + spot["size"][0]) * 4)} - {0}
        for lab in here:
            if owner.setdefault(lab, name) != name:
                bad.append(f"{path[name]}.at: {owner[lab]} 과 땅으로 이어졌습니다. 땅 도형끼리 7타일 넘게 띄우세요(해안이 양쪽으로 3타일쯤 번집니다)")
        if spot.get("kind") == "towers":
            (ax, ay), (bx, by) = spot["route"]
            line = [(ax + (bx - ax) * i / 12, ay + (by - ay) * i / 12) for i in range(13)]
            near = [(x, y) for x in range(ox, ox + spot["size"][0]) for y in range(oy, oy + spot["size"][1])
                    if label[y * 4 + 2][x * 4 + 2] and min(math.hypot(x - ox - a, y - oy - b) for a, b in line) < 6]
            free = sum(bool(props[tiles[y][x]][2]) for x, y in near) / max(1, len(near))
            if free < .6:
                bad.append(f"missions[{name}].ground: 길 둘레 땅에서 터렛을 지을 수 있는 곳이 {free:.0%} 뿐입니다(60% 이상). 지을 수 없는 바닥을 빼거나 문턱을 올리세요(--tilesets)")
        if spot.get("kind") == "recall":
            rooms = [at(spot["at"], (p[0] + 2, p[1] + 2)) for p, _ in placed(spot["nests"])] + [home]
            if len(set(rooms)) != len(rooms):
                bad.append(f"{path[name]}.land: 방끼리 걸어서 이어집니다. 리콜 없이도 풀리니 물로 갈라 놓으세요")
    return bad + looks(scmap, d, tiles, label)


def ring(spot: dict, dry) -> bool:
    """파낸 물이 바깥 물과 안 이어졌나. 이어졌으면 땅이 끊겨 돌 수 없다."""
    (w, h), seen = spot["size"], set()
    todo = [(int(s[1][1]), int(s[1][2])) for s in spot["land"] if s[0] == "-" and s[1][0] == "o"][:1]
    if not todo or dry(todo[0]):
        return False
    while todo:
        x, y = todo.pop()
        if x <= 0 or y <= 0 or x >= w - 1 or y >= h - 1:
            return False
        if (x, y) not in seen and not dry((x, y)):
            seen.add((x, y))
            todo += [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
    return True


def looks(scmap, d: dict, tiles, label) -> list[str]:
    """빈 벌판과 네모 칸을 숫자로 거른다. 보기 좋은지는 렌더를 사람이 본다."""
    bad, name = [], scmap.group_terrain_name(d["map"]["tileset"])
    ground = SETS[d["map"]["tileset"]][2]
    for who, spot in places(d):
        path = who if who == "room" else f"missions[{who}]"
        (ox, oy), (cw, ch) = spot["at"], spot["size"]
        land = [(x, y) for y in range(oy, oy + ch) for x in range(ox, ox + cw) if label[y * 4 + 2][x * 4 + 2]]
        if not land:
            continue
        xs, ys = [p[0] for p in land], [p[1] for p in land]
        full = len(land) / ((max(xs) - min(xs) + 1) * (max(ys) - min(ys) + 1))
        if full > .93:
            bad.append(f"{path}.land: 섬이 네모에 가깝습니다(둘레 상자의 {full:.0%}). land 를 타원과 길 두세 개로 나눠 그리세요")
        soft = sum(name.get(tiles[y][x] >> 4) != ground for x, y in land) / len(land)
        if len(land) > 300 and soft < .12:
            bad.append(f"{path}.ground: 바닥이 한 가지뿐입니다(다른 바닥 {soft:.0%}). ground 의 문턱을 낮추거나 바닥을 더하세요")
    return bad
