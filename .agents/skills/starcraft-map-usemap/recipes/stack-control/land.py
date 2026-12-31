"""땅을 칠하고 재는 법. 좌표는 모두 타일이고 설계에서만 온다. 싸움터와 상점은 저마다 왼쪽 위를 (0, 0) 으로 적고,
seats 와 shops 에 적은 자리마다 똑같이 찍는다. 그래서 누구나 같은 조건이다."""
from __future__ import annotations

import collections
import math
import random
import tempfile

import army
import scmap

TILESETS = {"badlands": (0, ("Water",)), "ashworld": (3, ("Magma",)), "jungle": (4, ("Water",)), "desert": (5, ("Tar",)),
            "ice": (6, ("Water",)), "twilight": (7, ("Water",)), "space": (1, ("Space",))}
SIZES = (64, 96, 128, 192, 256)


def _near(x, y, line):
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0., min(1., ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def depth(p: dict, x: float, y: float) -> float:
    """그림 하나의 가장자리에서 안쪽으로 몇 타일인가. 밖이면 음수."""
    if "rect" in p:
        l, t, w, h = p["rect"]
        return min(x - l, l + w - x, y - t, t + h - y)
    if "oval" in p:
        cx, cy, rx, ry = p["oval"]
        return (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry)
    if "line" in p:
        return p["wide"] / 2 - _near(x, y, p["line"])
    pts, odd = p["poly"], False
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            odd = not odd
    return _near(x, y, pts + pts[:1]) * (1 if odd else -1)


def cells(shape: list, size, seed: int) -> set:
    """그림들이 덮는 칸. rough 를 적으면 가장자리가 그만큼 들쭉날쭉하다."""
    out = set()
    for k, p in enumerate(shape):
        rng = random.Random(f"{seed}-{k}")
        waves = [(rng.uniform(.2, .6), rng.uniform(.2, .6), rng.uniform(0, 6.3)) for _ in range(4)]
        rough = p.get("rough", 0)
        for y in range(size[1] + 1):
            for x in range(size[0] + 1):
                d = depth(p, x, y)
                if d > -rough and d + rough * sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 2 > 0:
                    out.add((x, y))
    return out


def faults(d: dict) -> list[str]:
    """칠하기 전에 알 수 있는 잘못."""
    out, L = [], d["land"]
    if L["tileset"] not in TILESETS:
        return [f"tileset 은 {', '.join(TILESETS)} 가운데 하나입니다"]
    if L["base"] not in TILESETS[L["tileset"]][1]:
        out.append(f"base 는 걸을 수 없는 땅이어야 합니다. {L['tileset']} 에서는 {', '.join(TILESETS[L['tileset']][1])}")
    w, h = L["size"]
    if w not in SIZES or h not in SIZES:
        return out + [f"size 는 {SIZES} 가운데서 고릅니다"]
    for name, piece, at in (("seats", "seat", L["seats"]), ("shops", "shop", L["shops"])):
        pw, ph = L[piece]["size"]
        if len(at) != d["players"]:
            out.append(f"{name} 는 사람 수({d['players']})만큼 적습니다(지금 {len(at)})")
        for x, y in at:
            if x < 0 or y < 0 or x + pw > w or y + ph > h:
                out.append(f"{name} [{x}, {y}] 의 {pw}x{ph} 칸이 맵 밖으로 나갑니다")
            if x % 2 or (x // 2 + y) % 2:
                out.append(f"{name} [{x}, {y}]: x 는 짝수, x/2+y 도 짝수여야 자리마다 그림이 똑같이 찍힙니다. [{x // 2 * 2}, {y + (x // 2 + y) % 2}] 로 하세요")
    boxes = [(n, x, y, *L[p]["size"]) for n, p in (("seats", "seat"), ("shops", "shop")) for x, y in L[n]]
    for i, (a, x, y, pw, ph) in enumerate(boxes):
        for b, X, Y, PW, PH in boxes[i + 1:]:
            if x < X + PW and X < x + pw and y < Y + PH and Y < y + ph:
                out.append(f"{a} [{x}, {y}] 와 {b} [{X}, {Y}] 가 겹칩니다")
    seat = L["seat"]
    inside = lambda a, b: b[0] <= a[0] and b[1] <= a[1] and a[0] + a[2] <= b[0] + b[2] and a[1] + a[3] <= b[1] + b[3]
    whole = (0, 0, *seat["size"])
    for name in ("muster", "front", "foe"):
        if not inside(seat[name], whole):
            out.append(f"seat.{name} 이 싸움터 칸 밖입니다")
    if seat["muster"][2] < 6 or seat["muster"][3] < 4 or seat["foe"][2] < 6 or seat["foe"][3] < 6:
        out.append("seat.muster 는 6x4칸, seat.foe 는 6x6칸보다 커야 합니다. 부대가 한꺼번에 나옵니다")
    if not inside(seat["foe"], seat["front"]):
        out.append("seat.foe 는 front(시작 전에 못 넘어가는 앞쪽) 안에 있어야 합니다")
    a, b = seat["muster"], seat["front"]
    if a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]:
        out.append("seat.muster 와 front 가 겹칩니다. 산 유닛이 끝없이 되돌아갑니다")
    far = math.dist((a[0] + a[2] / 2, a[1] + a[3] / 2), (seat["foe"][0] + seat["foe"][2] / 2, seat["foe"][1] + seat["foe"][3] / 2))
    if not 22 <= far <= 60:
        out.append(f"muster 와 foe 가 {far:.0f}칸 떨어져 있습니다(22~60칸). 가까우면 나오자마자 맞고, 멀면 기다리기만 합니다")
    return out


# --- 상점의 건물 ---

LIFT = ("Terran Barracks", "Terran Factory", "Terran Science Facility", "Terran Engineering Bay")
ADDON = {"Terran Factory": "Terran Machine Shop", "Terran Science Facility": "Terran Covert Ops"}


def buildings(d: dict) -> dict[str, list[str]]:
    """종족마다 필요한 건물. 파는 유닛과 강화에서 나온다. 딸린 건물은 본 건물이 데려온다."""
    need: dict = {r: [] for r in army.RACES}
    add = lambda race, name: name and name not in need[race] and name not in ADDON.values() and need[race].append(name)
    for key, c in d["cost"].items():
        fact = army.GOODS[d["units"][key]["unit"]]
        for b in (fact["maker"], *fact["needs"]):
            add(fact["race"], b)
    for line, up in d["lines"].items():
        lab, more = army.LINES[line]
        race = next(r for r in army.RACES if lab.lower().startswith(r))
        add(race, lab)
        if up["max"] > 1:
            add(race, more)
    need["terran"].append("Terran Supply Depot")
    need["zerg"] = ["Zerg Hive"] * 3 + [b for b in need["zerg"] if b != "Zerg Hive"]
    need["protoss"].insert(1, "Protoss Pylon")
    return need


def addons(d: dict) -> dict[str, str]:
    needs = {b for k in d["cost"] for b in army.GOODS[d["units"][k]["unit"]]["needs"]}
    return {main: extra for main, extra in ADDON.items() if extra in needs}


def layout(d: dict) -> list[tuple[str, int, int, int, int]]:
    """상점 안 건물의 (이름, 왼쪽, 위, 너비, 높이). 종족마다 at 에서 wide 칸 안에 왼쪽부터 놓고, 넘치면 다음 줄로 간다."""
    out, extra = [], addons(d)
    for race, names in buildings(d).items():
        (x0, y0), wide = d["land"]["shop"][race]["at"], d["land"]["shop"][race]["wide"]
        x, y, tall = x0, y0, 0
        for name in names:
            row = army.stats()[name]
            w, h = row["place_w"], row["place_h"]
            full = w + 2 if name in extra else w
            if x > x0 and x + full > x0 + wide:
                x, y, tall = x0, y + tall + 1, 0
            out.append((name, x, y, w, h))
            if name in extra:
                out.append((extra[name], x + w, y + 1, 2, 2))
            x, tall = x + full, max(tall, h)
    return out


def shop_faults(d: dict) -> list[str]:
    out, S = [], d["land"]["shop"]
    w, h = S["size"]
    foot = {}
    floor = cells(S["shape"], S["size"], d["land"]["seed"])
    safe = {(x, y) for x, y in floor if all((x + a, y + b) in floor for a, b in ((2, 0), (-2, 0), (0, 2), (0, -2)))}   # 물가 두 칸에는 못 짓는다
    edge: list[str] = []
    for name, x, y, bw, bh in layout(d):
        for c in ((a, b) for a in range(x, x + bw) for b in range(y, y + bh)):
            if c not in safe:
                edge.append(f"{name} ({x}, {y})")
                break
            if c in foot:
                out.append(f"상점의 {name} 와 {foot[c]} 가 겹칩니다. 종족마다의 at, wide 를 띄우세요")
                break
        foot.update({(a, b): name for a in range(x, x + bw) for b in range(y, y + bh)})
    if edge:
        out.append(f"상점 건물이 바닥 가장자리에 걸립니다: {', '.join(edge)}. 건물 둘레로 두 칸은 바닥이어야 합니다. shop.shape 를 넓히거나 그 종족의 at, wide 를 옮기세요")
    poles = [(x + 1, y + 1) for n, x, y, *_ in layout(d) if n == "Protoss Pylon"]
    for name, x, y, bw, bh in layout(d):
        if name.startswith("Protoss") and name != "Protoss Pylon" and not any(abs(x + bw / 2 - a) <= 6.5 and abs(y + bh / 2 - b) <= 4 for a, b in poles):
            out.append(f"{name} 가 파일런에서 멀어 돌아가지 않습니다. shop.protoss.wide 를 줄이세요")
    marks = {k: S[k] for k in ("go", "wait", *(("heal", "hire", "vault") if d["options"].get("passes") else ()))}
    for k, (x, y) in marks.items():
        rx, ry = (3, 2) if k == "vault" else (2, 1)
        room = {(int(x) + a, int(y) + b) for a in range(-rx, rx + 1) for b in range(-ry, ry + 1)}
        if room & set(foot) or room - floor:
            out.append(f"shop.{k} [{x}, {y}] 둘레가 건물이나 벽에 걸립니다. 옮기세요")
        for q, (X, Y) in marks.items():
            if q < k and abs(X - x) < 4 and abs(Y - y) < 3:
                out.append(f"shop.{k} 와 {q} 가 붙어 있습니다. 가로 4칸이나 세로 3칸 넘게 띄우세요")
    x, y = S["overlords"]
    if not (1 <= x <= w - 1 and 1 <= y <= h - 1):
        out.append("shop.overlords 가 상점 칸 밖입니다")
    return sorted(set(out))


# --- 칠하기 ---

def deep(shape: set) -> set:
    """가장자리에서 떨어진 안쪽 칸. 다른 바닥을 가장자리에 칠하면 땅이 바깥으로 두세 칸 더 불어나 자리를 넘는다."""
    ring = [(4, 0), (-4, 0), (0, 3), (0, -3), (2, 2), (-2, 2), (2, -2), (-2, -2)]
    return {(x, y) for x, y in shape if all((x + a, y + b) in shape for a, b in ring)}


def paint(d: dict, cli) -> None:
    L, types = d["land"], cli.terrain_types()
    w, h = L["size"]
    seat, shop, seed = L["seat"], L["shop"], L["seed"]
    jobs = [(g["terrain"], cells(g["shape"], (w, h), seed), [(0, 0)]) for g in L.get("ground", [])]
    for piece, at in ((seat, L["seats"]), (shop, L["shops"])):
        floor = cells(piece["shape"], piece["size"], seed)
        inside = deep(floor)
        jobs.append((piece["floor"], floor, at))
        jobs += [(g["terrain"], cells(g["shape"], piece["size"], seed) & inside, at) for g in piece.get("paint", [])]
        if piece.get("holes"):
            jobs.append((piece["holes"]["terrain"], cells(piece["holes"]["shape"], piece["size"], seed) & inside, at))
    lost = sorted({t for t, *_ in jobs} - set(types))
    if lost:
        raise scmap.CliError(f"이 타일셋에 없는 지형입니다: {', '.join(lost)}. 있는 지형: {', '.join(types)}")
    for terrain, shape, at in jobs:
        spots = [(x + ox, y + oy) for ox, oy in at for x, y in shape]
        cli.isom_batch([(x, y, types[terrain], 1) for x, y in sorted(spots, key=lambda c: (c[1], c[0]))
                        if x % 2 == 0 and (x // 2 + y) % 2 == 0 and x <= w and y <= h])
    scmap.settle_tile_variants(cli, TILESETS[L["tileset"]][0], seed)


def dress(d: dict, cli) -> int:
    """두대드를 흩는다. 밑의 지형이 모두 같은 자리에만 놓고, 싸움터에는 걷기를 막지 않는 것만 자리마다 똑같이
    놓는다. 상점에는 놓지 않는다. 건물처럼 생긴 것이 많아 헷갈린다."""
    L = d["land"]
    want, (w, h), era = L.get("dress", 120), L["size"], TILESETS[L["tileset"]][0]
    rng, walk = random.Random(L["seed"]), scmap.doodad_walk_table(era)
    names, props = scmap.group_terrain_name(era), scmap.tileset_tiles(cli, era)
    tiles, soft, hard = cli.tiles(0, 0, w, h), collections.defaultdict(list), collections.defaultdict(list)
    for k in cli.doodad_catalogue():
        if k["w"] * k["h"] <= 20 and k["kind"] != L["base"]:
            hard[k["kind"]].append(k)
            if walk.get(k["id"], {}).get("walk"):
                soft[k["kind"]].append(k)
    kind = [[names.get(v >> 4) if props.get(v, (0,) * 5)[4] == 0xFFFF else None for v in row] for row in tiles]
    # 부대가 지나는 길과 나오는 자리는 비운다. 걸을 수 있다는 두대드도 귀퉁이를 조금 막는다
    keep = lane(d, scmap.walk_grid(cli, era, 0, 0, w, h))
    for x, y, bw, bh in (L["seat"]["muster"], L["seat"]["foe"]):
        keep |= {(a, b) for a in range(x, x + bw) for b in range(y, y + bh)}
    busy, inner = {(ox + x, oy + y) for ox, oy in L["seats"] for x, y in keep}, set()
    for at, size in ((L["seats"], L["seat"]["size"]), (L["shops"], L["shop"]["size"])):
        inner |= {(ox + x, oy + y) for ox, oy in at for x in range(size[0]) for y in range(size[1])}
    rows, area = [], 0
    for at, size, share, pool in ((L["seats"], L["seat"]["size"], .7, soft), ([(0, 0)], (w, h), .3, hard)):
        goal, tries = area + want * share, 0
        while area < goal and tries < 4000:
            tries += 1
            x, y = rng.randrange(size[0]), rng.randrange(size[1])
            X, Y = at[0][0] + x, at[0][1] + y
            here = pool.get(kind[Y][X]) if X < w and Y < h else None
            if not here or pool is hard and (X, Y) in inner:
                continue
            k = rng.choices(here, [(q["w"] * q["h"]) ** 1.5 for q in here])[0]
            spots = [(ox + x, oy + y) for ox, oy in at]
            foot = {(sx + a, sy + b) for sx, sy in spots for a in range(k["w"]) for b in range(k["h"])}
            if any(c in busy or c[0] >= w or c[1] >= h or kind[c[1]][c[0]] != kind[Y][X] or pool is hard and c in inner for c in foot):
                continue
            rows += [f"doodad {sx * 32 + k['w'] * 16} {sy * 32 + k['h'] * 16} {k['id']} 0 1" for sx, sy in spots]
            busy |= {(a + i, b + j) for a, b in foot for i in (-1, 0, 1) for j in (-1, 0, 1)}
            area += len(foot)
    if rows:
        with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
            f.write(f"splash-objects 1\n{w} {h}\n" + "\n".join(rows) + "\n")
            f.flush()
            cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
        cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    cli._tile_grid = None
    return area


# --- 재기 ---

def flood(grid, start) -> set:
    if not start:
        return set()
    H, W, seen, todo = len(grid), len(grid[0]), {start}, [start]
    while todo:
        x, y = todo.pop()
        for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= q[0] < W and 0 <= q[1] < H and grid[q[1]][q[0]] and q not in seen:
                seen.add(q)
                todo.append(q)
    return seen


def survey(d: dict, cli) -> tuple[list[str], dict]:
    """칠한 땅을 재서 (잘못, 숫자)."""
    bad, L = [], d["land"]
    (w, h), era = L["size"], TILESETS[L["tileset"]][0]
    grid, props, tiles = scmap.walk_grid(cli, era, 0, 0, w, h), scmap.tileset_tiles(cli, era), cli.tiles(0, 0, w, h)
    seat, shop = L["seat"], L["shop"]
    mid = lambda at, b: scmap.nearest_walkable(grid, int((at[0] + b[0] + b[2] / 2) * 4), int((at[1] + b[1] + b[3] / 2) * 4), 6)
    fields, rooms = [], []

    def once(text):
        """자리마다 똑같이 찍으므로 같은 잘못은 처음 것만 적는다."""
        if not any(b.split(": ", 1)[-1] == text.split(": ", 1)[-1] for b in bad):
            bad.append(text)
    for i, at in enumerate(L["seats"], 1):
        field = flood(grid, mid(at, seat["muster"]))
        fields.append(field)
        if mid(at, seat["foe"]) not in field:
            once(f"{i}번 싸움터: 적이 나오는 곳에서 우리 자리까지 길이 없습니다. shape 를 잇거나 holes 를 줄이세요")
        for name in ("muster", "foe"):
            x, y, bw, bh = seat[name]
            box = [(a, b) for a in range((at[0] + x) * 4, (at[0] + x + bw) * 4) for b in range((at[1] + y) * 4, (at[1] + y + bh) * 4)]
            shut = sum(c not in field for c in box) / len(box)
            if shut > .04:
                once(f"{i}번 싸움터: {name} 자리의 {shut:.0%} 가 벽입니다. 부대가 한꺼번에 나오지 못합니다")
        xs, ys = [a // 4 - at[0] for a, _ in field] or [0], [b // 4 - at[1] for _, b in field] or [0]
        if min(xs) < 1 or min(ys) < 1 or max(xs) >= seat["size"][0] - 1 or max(ys) >= seat["size"][1] - 1:
            once(f"{i}번 싸움터에서 걷는 땅이 가로 {min(xs)}~{max(xs)}, 세로 {min(ys)}~{max(ys)}칸에 걸칩니다. 칸 크기 {seat['size']} 안에서 "
                       "가장자리를 한 칸씩 비워야 하니 shape 를 줄이거나 옮기세요. 물가의 흙이 그린 것보다 두세 칸 더 나옵니다")
    if not lane(d, grid):
        bad.append("싸움터에 5칸보다 좁은 목이 있습니다. 큰 유닛과 떼가 끼니 넓히세요. line 으로 그린 목은 wide 14 넘게, holes 둘레는 그린 것보다 두 칸 더 남기세요")
    for i, at in enumerate(L["shops"], 1):
        x, y = shop["wait"]
        room = flood(grid, scmap.nearest_walkable(grid, int((at[0] + x) * 4), int((at[1] + y) * 4), 4))
        rooms.append(room)
        for k in ("go", "heal", "hire"):
            if k in shop and scmap.nearest_walkable(grid, int((at[0] + shop[k][0]) * 4), int((at[1] + shop[k][1]) * 4), 4) not in room:
                once(f"{i}번 상점: {k} 비콘에 걸어서 갈 수 없습니다")
        for name, x, y, bw, bh in layout(d):
            ground = [props.get(tiles[at[1] + b][at[0] + a], (0, 0, 0)) for a in range(x, x + bw) for b in range(y, y + bh)]
            if not all(g[2] for g in ground) or len({g[0] for g in ground}) > 1:
                once(f"{i}번 상점: {name} 자리 ({x}, {y}) 에 건물을 못 짓습니다. 평평하고 지을 수 있는 지형(floor)으로 바꾸거나 옮기세요")
    every = fields + rooms
    for i in range(len(every)):
        for j in range(i + 1, len(every)):
            if every[i] & every[j]:
                bad.append("싸움터나 상점이 서로 이어져 있습니다. 사이에 걷지 못하는 땅을 두 칸 넘게 두세요")
                break
    sizes = [len(f) for f in fields]
    if sizes and min(sizes) < .95 * max(sizes):
        bad.append(f"싸움터 넓이가 자리마다 다릅니다({min(sizes) // 16}~{max(sizes) // 16}칸). 자리를 맵 가장자리에서 두 칸 넘게 떼세요")
    area = sizes[0] / 16 if sizes else 0
    if not 550 <= area <= 2600:
        bad.append(f"싸움터가 {area:.0f}칸입니다(550~2600칸). 좁으면 빠질 곳이 없고 넓으면 적을 찾아다닙니다")
    # 겉모습
    names, kinds = scmap.group_terrain_name(era), collections.Counter()
    ox, oy = L["seats"][0]
    for y in range(seat["size"][1]):
        for x in range(seat["size"][0]):
            if (int((ox + x) * 4 + 1), int((oy + y) * 4 + 1)) in fields[0]:
                kinds[names.get(tiles[oy + y][ox + x] >> 4)] += 1
    kinds.pop(None, None)
    top = kinds.most_common()
    share = top[0][1] / sum(kinds.values()) if top else 1
    if len([k for k, n in top if n > .03 * sum(kinds.values())]) < 3 or share > .75:
        bad.append(f"싸움터 바닥이 밋밋합니다(걷는 지형 {len(top)}종, 가장 많은 것이 {share:.0%}). seat.paint 에 다른 바닥을 넣어 "
                   "세 가지가 3% 넘고 한 가지가 75% 이하가 되게 하세요")
    empty = sum(names.get(v >> 4) == L["base"] for row in tiles for v in row) / (w * h)
    if empty > .55:
        bad.append(f"맵의 {empty:.0%} 가 빈 {L['base']} 입니다(55% 이하). 맵을 줄이거나 ground 로 섬과 바위를 그리세요")
    return bad, {"area": area, "kinds": top, "empty": empty}


def _roomy(grid, n) -> set:
    H, W = len(grid), len(grid[0])
    run = [[0] * (W + 1) for _ in range(H + 1)]
    for y in range(H - 1, -1, -1):
        for x in range(W - 1, -1, -1):
            if grid[y][x]:
                run[y][x] = 1 + min(run[y + 1][x], run[y][x + 1], run[y + 1][x + 1])
    return {(x, y) for y in range(H) for x in range(W) if run[y][x] >= n}


def lane(d: dict, grid) -> set:
    """첫 싸움터에서 5칸 네모가 muster 에서 foe 까지 지나가는 길이 덮는 칸(싸움터 안 좌표). 길이 없으면 빈 집합."""
    seat, (ox, oy) = d["land"]["seat"], d["land"]["seats"][0]
    big, ends = _roomy(grid, 20), []
    for name in ("muster", "foe"):
        x, y, w, h = seat[name]
        cx, cy = int((ox + x + w / 2) * 4) - 10, int((oy + y + h / 2) * 4) - 10
        ends.append(min((c for c in big if abs(c[0] - cx) < 24 and abs(c[1] - cy) < 24),
                        key=lambda c: (abs(c[0] - cx) + abs(c[1] - cy), c), default=None))
    if None in ends:
        return set()
    back, todo = {ends[0]: None}, collections.deque(ends[:1])
    while todo and ends[1] not in back:
        x, y = todo.popleft()
        for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if q in big and q not in back:
                back[q] = (x, y)
                todo.append(q)
    out, at = set(), ends[1] if ends[1] in back else None
    while at:
        out |= {((at[0] + i) // 4 - ox, (at[1] + j) // 4 - oy) for i in (0, 10, 19) for j in (0, 10, 19)}
        at = back[at]
    return out
