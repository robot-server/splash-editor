#!/usr/bin/env python3
"""설계에 적힌 땅을 칠하고, 놀이가 되는 땅인지 잰다. 좌표의 단위는 타일이다.

    python3 land.py --design 설계.json            # 땅만 칠해 보고 걷는 곳과 길 폭, 자리에서 길까지의 거리를 보여 준다
    python3 land.py --design 설계.json --fit 새설계.json   # 설 자리를 재서 채운다

구역과 상점은 자기 왼쪽 위를 (0, 0) 으로 적고, 맵 어디에 놓을지(at)와 좌우를 뒤집을지(flip)를 따로 적는다.
"""
from __future__ import annotations

import collections
import json
import math
import os
import random
import shutil

import items
from design import NEED, PSI, CliError, scmap

NEED_LAST = {b: 1 for b in NEED.values()}
VOID = "없음"                    # 타일로 까는 바닥에서 아무것도 없는 검은 칸


def put(piece, size, x, y):
    """조각 안 좌표 → 맵 좌표."""
    ox, oy = piece["at"]
    return (ox + size[0] - x if piece.get("flip") else ox + x), oy + y


def arena_xy(des, p, x, y):
    return put(des.land["arenas"][p - 1], des.land["arena"]["size"], x, y)


def shop_xy(des, copy, x, y):
    return put(des.land["shops"][copy - 1], des.land["shop"]["size"], x, y)


def boxed(xy, rect):
    (x0, y0), (x1, y1) = xy(rect[0], rect[1]), xy(rect[2], rect[3])
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def around(x, y, r=2):
    return x - r, y - r, x + r, y + r


def places(des):
    """이름표가 붙는 자리 전부: 이름 → 맵 좌표의 네모."""
    out, a, s = {}, des.land["arena"], des.land["shop"]
    for p in range(1, des.people + 1):
        xy = lambda x, y, p=p: arena_xy(des, p, x, y)
        for i, (x, y) in enumerate(a["way"]):
            out[f"{p}-way{i}"] = boxed(xy, around(x, y))
        out[f"{p}-in"], out[f"{p}-zone"] = boxed(xy, a["in"]), boxed(xy, a["zone"])
    for c in range(1, len(des.land["shops"]) + 1):
        xy = lambda x, y, c=c: shop_xy(des, c, x, y)
        for kind, n in (("shop", len(des.shop)), ("trade", len(des.trade)), ("vendor", len(des.vendor))):
            for i, (x, y) in enumerate(s["pads"].get(kind, [])[:n], 1):
                out[f"S{c}-{kind}{i}"] = boxed(xy, (x - 1.5, y - 1, x + 1.5, y + 1))
        for i, d in enumerate(des.shop.values(), 1):            # 도중에 닫는 가게는 견본까지 치운다
            if "until" in d:
                x, y = s["pads"]["shop"][i - 1]
                dx, dy = s.get("sample", (0, -2))
                out[f"S{c}-show{i}"] = boxed(xy, (min(x, x + dx) - 1.5, min(y, y + dy) - 1, max(x, x + dx) + 1.5, max(y, y + dy) + 1))
        stops = {"home": s["home"], **({"desk": s["desk"]} if "broker" in des.crew else {}), **{f"wait_{k}": s["wait"][k] for k in des.tickets}}
        for key, xy_ in stops.items():
            out[f"S{c}-{key}"] = boxed(xy, around(*xy_))
    return out | items.places(des)


def yard(des, p):
    """p 번 마당의 (강화 건물과 그 요구 건물, 차지하는 칸). 건물은 칸에 맞춰 선다. 파일런과 그것이 있어야 도는 건물을 맨 앞에 모은다."""
    lines = des.buildings()
    names = sorted([*des.around(lines), *lines], key=lambda b: (b != "Protoss Pylon", b not in PSI, NEED_LAST.get(b, 0)))
    out = []
    for b, xy in zip(names, des.land["arena"]["yard"]):
        X, Y = arena_xy(des, p, *xy)
        w, h = des.stats[b]["place_w"], des.stats[b]["place_h"]
        l, t = math.floor(X - w / 2 + .5), math.floor(Y - h / 2 + .5)
        out.append((b, (l, t, l + w, t + h)))
    return out


def stand(des):
    """유닛이 설 수 있는 칸(구역 안 좌표)의 가운데."""
    return sorted({(l + i + .5, t + j + .5) for l, t, r, b in des.land["arena"]["stand"] for i in range(int(r - l)) for j in range(int(b - t))})


def track(des):
    """적이 도는 길을 1픽셀마다 찍은 점(구역 안 좌표, 픽셀)."""
    pts, out = [(x * 32, y * 32) for x, y in des.land["arena"]["way"]], []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        n = max(1, round(math.dist((x0, y0), (x1, y1))))
        out += [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(n)]
    return out


# --- 칠하기 -------------------------------------------------------------

def to_segment(x, y, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0., min(1., ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(x - a[0] - t * dx, y - a[1] - t * dy)


def inside(d, x, y, wave=0):
    """(x, y) 가 도형 안인가. wave 는 가장자리를 흔드는 폭(타일)이다."""
    grow = wave * d.get("wobble", 1)
    if d["shape"] in ("ellipse", "ring"):
        (cx, cy), (rx, ry), p = d["at"], d["r"], d.get("power", 2)
        far = (abs((x - cx) / rx) ** p + abs((y - cy) / ry) ** p) ** (1 / p)
        return far * min(rx, ry) < min(rx, ry) + grow if d["shape"] == "ellipse" else abs(far - 1) * min(rx, ry) < d["width"] / 2 + grow
    pts = d["points"]
    pairs = list(zip(pts, pts[1:] + pts[:1])) if d["shape"] == "poly" or d.get("closed") else list(zip(pts, pts[1:]))
    near = min(to_segment(x, y, a, b) for a, b in pairs)
    if d["shape"] == "line":
        return near < d["width"] / 2 + grow
    odd = sum((a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0] for a, b in pairs) % 2
    return near > -grow if odd else near < grow


def layers(des, rows, size):
    """칠하기 한 묶음 → (지형, 조각 안에서 칠할 칸). 네모 목록과 도형을 섞어 적을 수 있다."""
    amp, step, phase = des.land.get("wobble", (0, 12, 0))
    for d in rows:
        if isinstance(d, list):
            yield d[0], {(x, y) for x0, y0, x1, y1 in d[1] for y in range(y0, y1 + 1) for x in range(x0 + x0 % 2, x1 + 1, 2)}
            continue
        wave = lambda x, y: amp * (math.sin(x * 2 * math.pi / step + phase) + math.sin(y * 2 * math.pi / (step * .8) + phase * 1.7 + x * .08)) / 2
        yield d["terrain"], {(x, y) for y in range(size[1]) for x in range(0, size[0], 2) if inside(d, x + 1, y + .5, wave(x, y) if amp else 0)}


def paint(des, cli):
    """붓(ISOM)으로 칠하고, 그 위에 tiles 를 타일로 바로 깐다."""
    ids, land, (w, h) = cli.terrain_types(), des.land, des.land["size"]
    whole, arenas, shops = [({"at": [0, 0]}, land["size"])], [(a, land["arena"]["size"]) for a in land["arenas"]], [(s, land["shop"]["size"]) for s in land["shops"]]
    for rows, pieces in ((land.get("ground", []), whole), (land["arena"].get("paint", []), arenas), (land["shop"].get("paint", []), shops)):
        for name, spots in layers(des, rows, pieces[0][1]):
            if name not in ids:
                raise CliError(f"land: 이 타일셋에 '{name}' 지형이 없습니다. 쓸 수 있는 지형: " + ", ".join(ids))
            cells = {}
            for piece, size in pieces:
                for x, y in sorted(spots, key=lambda c: (c[1], c[0])):
                    X, Y = put(piece, size, x, y)
                    # 붓의 중심이 오른쪽으로 한 걸음 치우쳐, 뒤집을 때는 두 칸을 당겨야 좌우가 맞는다
                    cells[X - 2 * bool(piece.get("flip")), Y] = None
            cli.isom_batch([(x, y, ids[name], 1) for x, y in cells if 0 <= x < w and 0 <= y < h])
    if any("tiles" in land[k] for k in ("arena", "shop")):
        floor, grid = Floor(des, cli), cli.tiles(0, 0, w, h)
        for rows, pieces in ((land["arena"].get("tiles", []), arenas), (land["shop"].get("tiles", []), shops)):
            for name, spots in layers(des, rows, pieces[0][1]):
                for piece, size in pieces:
                    for x, y in spots:
                        X, Y = put(piece, size, x + 2 * bool(piece.get("flip")), y)
                        for i in (0, 1):
                            if 0 <= X + i < w and 0 <= Y < h:
                                grid[Y][X + i] = floor.tile(name, X + i, Y)
        cli.paste_tiles(0, 0, grid)


class Floor:
    """타일로 바로 까는 바닥. 가로 두 칸이 한 짝이라 같은 번호를 쓴다(zombie-survival 의 rooms.py 에서 배움)."""

    def __init__(self, des, cli):
        era, self.seed = des.land["tileset"], des.land["dress"]["seed"]
        tiles, self.groups = scmap.tileset_tiles(cli, era), {}
        for g, name in sorted(scmap.group_terrain_name(era).items()):
            self.groups.setdefault(name, []).append(g)
        self.pool = {name: scmap._pair_variants(tiles, *g[:2]) for name, g in self.groups.items() if len(g) > 1}

    def tile(self, name, x, y):
        if name == VOID:
            return 0
        if not self.pool.get(name):
            raise CliError(f"land: '{name}' 은(는) 이 타일셋에서 타일로 깔 수 없습니다. 쓸 수 있는 것: {', '.join(k for k, v in self.pool.items() if v)}, {VOID}")
        rng, pool = random.Random(f"{self.seed}:{x // 2}:{y}:{name}"), self.pool[name]
        plain = [v for v in pool if v < 5] or pool                    # 뒤 번호는 얼룩이나 빗금 무늬라 가끔만 쓴다
        return self.groups[name][x % 2] << 4 | rng.choice(plain if rng.random() < .94 else pool)


def keep_flat(des):
    """한 귀퉁이도 막히면 안 되는 칸: 유닛이 서는 언덕과 적이 도는 길의 가운데."""
    out = set()
    line = track(des)[::16]
    near = {(int(x / 32 + i / 2), int(y / 32 + j / 2)) for x, y in line for i in range(-4, 5) for j in range(-4, 5)}
    cells = near | {(int(x), int(y)) for x, y in stand(des)}
    for p in range(1, des.people + 1):
        out |= {tuple(int(v) for v in arena_xy(des, p, x + .5, y + .5)) for x, y in cells}
    return out


def dress(des, cli):
    """걷기를 막지 않는 두대드를 흩는다. 밑의 지형이 모두 같은 자리에만 놓아 절벽을 뚫지 않는다."""
    want, rng = des.land["dress"]["area"], random.Random(des.land["dress"]["seed"])
    (w, h), era = des.land["size"], des.land["tileset"]
    walk, names = scmap.doodad_walk_table(era), scmap.group_terrain_name(era)
    tiles, props = cli.tiles(0, 0, w, h), scmap.tileset_tiles(cli, era)
    pool = collections.defaultdict(list)
    for d in cli.doodad_catalogue():
        if d["w"] * d["h"] <= 12 and walk.get(d["id"], {}).get("walk"):
            pool[d["kind"]].append(d)
    taken, flat = set(), keep_flat(des)
    for key, (l, t, r, b) in places(des).items():
        if key.startswith("S"):
            taken |= {(x, y) for x in range(int(l) - 1, int(r) + 2) for y in range(int(t) - 3, int(b) + 1)}
    for p in range(1, des.people + 1):
        for x, y in des.land["arena"]["yard"]:
            X, Y = arena_xy(des, p, x, y)
            taken |= {(int(X) + i, int(Y) + j) for i in range(-3, 4) for j in range(-3, 4)}
    kind = [[names.get(v >> 4) if props.get(v, (0,) * 5)[4] == 0xFFFF else None for v in row] for row in tiles]
    spots = [(x, y) for y in range(h) for x in range(w) if pool.get(kind[y][x] or "")]
    rng.shuffle(spots)
    trial, whole, area = scmap.Cli(cli.path + ".try.scx", cli.install), {}, 0
    shutil.copy(cli.path, trial.path)
    try:
        for x, y in spots:
            if area >= want:
                break
            here = pool[kind[y][x]]                      # 하나 놓는 데 1초 가까이 걸려 큰 것을 자주 뽑는다
            d = rng.choices(here, [(d["w"] * d["h"]) ** 2 for d in here])[0]
            cells = {(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])}
            if cells & taken or any(X >= w or Y >= h or kind[Y][X] != kind[y][x] for X, Y in cells):
                continue
            if cells & flat:
                if d["id"] not in whole:                 # 시험 맵에 놓아 보고 온전히 걷는 두대드인지 본다
                    try:
                        scmap.place_doodad(trial, d["id"], x, y, d["w"], d["h"])
                        whole[d["id"]] = all(props.get(v, (0,) * 5)[4] == 0xFFFF for row in trial.tiles(x, y, d["w"], d["h"]) for v in row)
                    except CliError:
                        whole[d["id"]] = False
                if not whole[d["id"]]:
                    continue
            try:
                scmap.place_doodad(cli, d["id"], x, y, d["w"], d["h"])
            except CliError:
                continue
            taken |= {(X + i, Y + j) for X, Y in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}   # 뭉치지 않게 한 칸씩 띄운다
            area += len(cells)
    finally:
        os.path.exists(trial.path) and os.unlink(trial.path)
    cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    return area


# --- 재기 --------------------------------------------------------------

def flood(grid, start):
    """start 와 이어진 미니타일 전부."""
    if not start:
        return set()
    H, W, seen, todo = len(grid), len(grid[0]), {start}, [start]
    while todo:
        x, y = todo.pop()
        for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= q[0] < W and 0 <= q[1] < H and grid[q[1]][q[0]] and q not in seen:
                seen.add(q); todo.append(q)
    return seen


def open_at(grid, x, y, r):
    return all(0 <= y + j < len(grid) and 0 <= x + i < len(grid[0]) and grid[y + j][x + i] for i in range(-r, r + 1) for j in range(-r, r + 1))


def survey(des, cli) -> tuple[list[str], dict]:
    """칠한 땅을 재서 (잘못, 숫자) 를 낸다."""
    bad, land, note = [], des.land, {}
    (w, h), era = land["size"], land["tileset"]
    props, tiles = scmap.tileset_tiles(cli, era), cli.tiles(0, 0, w, h)
    grid = scmap.walk_grid(cli, era, 0, 0, w, h)
    mini = lambda xy: (int(xy[0] * 4), int(xy[1] * 4))
    near = lambda xy, r=4: scmap.nearest_walkable(grid, *mini(xy), r)
    roads, hills, sizes = [], [], []
    line = [(x / 32, y / 32) for x, y in track(des)[::16]]
    for p in range(1, des.people + 1):
        xy = lambda x, y: arena_xy(des, p, x, y)
        tight = []
        for x, y in line:                                    # 길은 좌우로 24픽셀씩은 트여 있어야 큰 유닛이 지난다
            if not open_at(grid, *mini(xy(x, y)), 3):
                tight.append((round(x, 1), round(y, 1)))
        if tight:
            bad.append(f"{p}번 구역: 적이 도는 길이 막히거나 좁은 곳이 있습니다 (구역 안 좌표 {tight[0]} 등 {len(tight)}곳). "
                       "way 를 옮기거나 길 지형을 넓히세요")
        road = flood(grid, near(xy(*land["arena"]["way"][0])))
        if any(near(xy(x, y)) not in road for x, y in land["arena"]["way"]):
            bad.append(f"{p}번 구역: 적이 도는 길이 끊겨 있습니다")
        rough = [(x, y) for x, y in stand(des) if not open_at(grid, *mini(xy(x, y)), 1)]
        slack = len(stand(des)) * .03                        # 붓이 고르는 타일이 만들 때마다 조금 달라 가장자리 몇 칸은 봐준다
        if len(rough) > slack:
            bad.append(f"{p}번 구역: 유닛이 설 칸 {len(rough)}곳이 막혀 있습니다 {rough[:4]}. stand 를 줄이거나 언덕을 넓히세요")
        l, t, r, b = land["arena"]["in"]
        hill = flood(grid, near(xy((l + r) / 2, (t + b) / 2)))
        cut = [(x, y) for x, y in stand(des) if mini(xy(x, y)) not in hill]
        if len(cut) > slack:
            bad.append(f"{p}번 구역: 산 유닛이 걸어가지 못하는 자리가 {len(cut)}곳 있습니다 {cut[:4]}")
        if road & hill:
            bad.append(f"{p}번 구역: 유닛이 서는 언덕과 적의 길이 이어져 있습니다. 절벽으로 끊으세요")
        zone = boxed(xy, land["arena"]["zone"])
        if any(not (zone[0] <= X <= zone[2] and zone[1] <= Y <= zone[3]) for X, Y in (xy(x, y) for x, y in line)):
            bad.append(f"{p}번 구역: zone 이 길을 다 덮지 않아 쌓인 적을 다 세지 못합니다")
        taken = {}
        for b, (l, t, r, b_) in yard(des, p):
            cells = [(x, y) for x in range(l, r) for y in range(t, b_)]
            ground = [props.get(tiles[y][x], (0, 0, 0)) if 0 <= x < w and 0 <= y < h else (0, 0, 0) for x, y in cells]
            if not all(g[2] for g in ground) or len({g[0] for g in ground}) > 1:
                bad.append(f"{p}번 구역: {b} 자리({l},{t})에 건물을 못 짓습니다. yard 를 평평하고 지을 수 있는 땅으로 옮기세요")
            if any(c in taken for c in cells):
                bad.append(f"{p}번 구역: {b} 와(과) {next(taken[c] for c in cells if c in taken)} 자리가 겹칩니다")
            taken |= {c: b for c in cells}
        spots = {b: ((l + r) / 2, (t + b_) / 2) for b, (l, t, r, b_) in yard(des, p)}
        dark = [b for b in PSI if b in spots and (abs(spots[b][0] - spots["Protoss Pylon"][0]) > 8 or abs(spots[b][1] - spots["Protoss Pylon"][1]) > 5)]
        if dark:
            bad.append(f"{p}번 구역: {', '.join(dark)} 에 파일런 힘이 안 닿습니다. yard 의 첫 자리(파일런)에서 가로 8칸, 세로 5칸 안에 두세요")
        roads.append(road); hills.append(hill); sizes.append((len(road), len(hill)))
    for i in range(des.people):
        for j in range(i + 1, des.people):
            if roads[i] & roads[j] or hills[i] & hills[j]:
                bad.append(f"{i + 1}번과 {j + 1}번 구역이 이어져 있습니다. 적이나 유닛이 남의 구역으로 갑니다")
            a, b = (boxed(lambda x, y, p=p: arena_xy(des, p, x, y), land["arena"]["zone"]) for p in (i + 1, j + 1))
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                bad.append(f"{i + 1}번과 {j + 1}번의 zone 이 겹쳐 남의 적까지 셉니다")
    for k, what in ((0, "적의 길"), (1, "설 언덕")):
        lo, hi = min(s[k] for s in sizes), max(s[k] for s in sizes)
        if lo < hi * .93:
            bad.append(f"{what}의 넓이가 구역마다 다릅니다 (가장 좁은 곳이 넓은 곳의 {lo / hi:.0%}). 자리마다 조건이 같아야 합니다")
    spots = places(des)
    for c in range(1, len(land["shops"]) + 1):
        mid = lambda k: ((spots[k][0] + spots[k][2]) / 2, (spots[k][1] + spots[k][3]) / 2)
        floor = flood(grid, near(mid(f"S{c}-home")))
        for k in spots:
            if k.startswith(f"S{c}-") and near(mid(k), 2) not in floor:
                bad.append(f"{c}번 상점: {k} 에 걸어서 갈 수 없습니다")
            elif k.startswith(f"S{c}-") and "-show" not in k and any(
                    not grid[y][x] for x in range(int(spots[k][0] * 4), int(spots[k][2] * 4)) for y in range(int(spots[k][1] * 4), int(spots[k][3] * 4))):
                bad.append(f"{c}번 상점: {k} 자리가 벽에 걸립니다. 안쪽으로 옮기세요")
        if any(floor & r for r in roads + hills):
            bad.append(f"{c}번 상점이 구역과 이어져 있습니다")
    keys = [k for k in spots if k.startswith("S") and "-show" not in k]
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            A, B = spots[a], spots[b]
            if A[0] < B[2] and B[0] < A[2] and A[1] < B[3] and B[1] < A[3]:
                bad.append(f"{a} 와(과) {b} 의 자리가 겹쳐 엉뚱한 것이 사집니다")
    # 겉모습: 한 가지 땅만 넓게 깔린 맵과 장식 없는 맵을 거른다
    names, kinds = scmap.group_terrain_name(era), collections.Counter()
    for row in tiles:
        kinds.update(names.get(v >> 4) for v in row)
    kinds.pop(None, None); kinds.pop(land["base"], None)
    top = kinds.most_common()
    share = top[0][1] / sum(kinds.values()) if top else 1
    note |= {"kinds": len(top), "share": share, "loop": len(track(des)) / 32, "seats": len(stand(des))}
    if len(top) < 2 and not des.land["dress"]["area"]:
        bad.append("land: 한 가지 바닥만 깔린 빈 벌판입니다. 다른 지형을 섞거나 dress.area 로 장식을 놓으세요")
    elif len(top) < 3 or share > .7:
        des.notes.append(f"바닥이 {len(top)}종이고 한 가지가 {share:.0%} 입니다. 밋밋하지 않은지 그림으로 보세요")
    return bad, note


def fit(des, cli):
    """모든 구역에서 설 수 있고 in 에서 걸어갈 수 있는 칸을 찾아 stand 를 채운다. 줄마다 양 끝에 붙여, 길에 가까운 자리를 놓치지 않는다."""
    w, h = des.land["size"]
    grid, a = scmap.walk_grid(cli, des.land["tileset"], 0, 0, w, h), des.land["arena"]
    mid, hills = ((a["in"][0] + a["in"][2]) / 2, (a["in"][1] + a["in"][3]) / 2), {}
    for p in range(1, des.people + 1):
        x, y = arena_xy(des, p, *mid)
        hills[p] = flood(grid, scmap.nearest_walkable(grid, int(x * 4), int(y * 4), 4))
    def ok(x, y):
        for p, hill in hills.items():
            X, Y = arena_xy(des, p, x, y)
            if (int(X * 4), int(Y * 4)) not in hill or not open_at(grid, int(X * 4), int(Y * 4), 1):
                return False
        return True
    rows, y = [], .5
    while y < a["size"][1]:
        run, x = [], .125
        while x <= a["size"][0]:
            if x < a["size"][0] and ok(x, y):
                run.append(x)
            elif run:
                n = int((run[-1] - run[0]) // 1) + 1
                left, right = (n + 1) // 2, n // 2
                rows.append([run[0] - .5, y - .5, run[0] - .5 + left, y + .5])
                if right:
                    rows.append([run[-1] + .5 - right, y - .5, run[-1] + .5, y + .5])
                run = []
            x += .25
        y += 1
    a["stand"] = [[round(v, 3) for v in r] for r in rows]


def show(des, cli):
    """1번 구역과 1번 상점의 걷는 곳. '.' 낮은 땅, 'o' 높은 땅, '#' 못 걷는 곳, '*' 길, '+' 설 자리, '@' 비콘과 대기 자리."""
    w, h = des.land["size"]
    grid = scmap.walk_grid(cli, des.land["tileset"], 0, 0, w, h)
    props, tiles = scmap.tileset_tiles(cli, des.land["tileset"]), cli.tiles(0, 0, w, h)
    marks = {tuple(int(v) for v in arena_xy(des, 1, x / 32, y / 32)): "*" for x, y in track(des)}
    marks |= {tuple(int(v) for v in arena_xy(des, 1, x, y)): "+" for x, y in stand(des)}
    marks |= {(int((l + r) / 2), int((t + b) / 2)): "@" for k, (l, t, r, b) in places(des).items() if k.startswith("S1-")}
    for piece, size, what in ((des.land["arenas"][0], des.land["arena"]["size"], "구역 1"), (des.land["shops"][0], des.land["shop"]["size"], "상점 1")):
        ox, oy = piece["at"]
        print(f"\n{what} (구역 안 좌표)\n    " + "".join(str(x // 10) if x % 10 == 0 else " " for x in range(size[0])))
        for y in range(size[1]):
            row = ""
            for x in range(size[0]):
                X, Y = ox + (size[0] - 1 - x if piece.get("flip") else x), oy + y
                if not (0 <= X < w and 0 <= Y < h):
                    row += " "
                    continue
                full = sum(grid[Y * 4 + j][X * 4 + i] for i in range(4) for j in range(4))
                high = props.get(tiles[Y][X], (0,) * 5)[0]
                row += marks.get((X, Y)) or ("#" if full < 8 else "o" if high else ".")
            print(f"{y:3d} " + row)
    print("\n마당에 건물(4x3)을 지을 수 있는 가운데 자리 (모든 구역에서)")
    ok = lambda X, Y: 0 <= X < w and 0 <= Y < h and props.get(tiles[Y][X], (0, 0, 0))[2]
    aw, ah = des.land["arena"]["size"]
    roads = {(int(x / 32 + i), int(y / 32 + j)) for x, y in track(des) for i in range(-3, 4) for j in range(-3, 4)} | {(int(x), int(y)) for x, y in stand(des)}
    for y in range(2, ah - 2):
        free = []
        for x in range(2, aw - 2):
            if any((x + i, y + j) in roads for i in range(-2, 2) for j in range(-1, 2)):
                continue
            boxes = [[(X + i, Y + j) for i in range(-2, 2) for j in range(-1, 2)] for X, Y in
                     ((int(a), int(b)) for a, b in (arena_xy(des, p, x, y) for p in range(1, des.people + 1)))]
            if all(all(ok(*c) for c in box) and len({props[tiles[Y][X]][0] for X, Y in box}) == 1 for box in boxes):
                free.append(x)
        if free:
            print(f"  y {y + .5}: x {' '.join(map(str, free))}")
    print("\n길의 토막마다 양옆으로 트인 칸 (모든 구역 가운데 가장 좁은 값) 과 가장 가까운 설 자리까지의 칸")
    way = des.land["arena"]["way"]
    for i, (a, b) in enumerate(zip(way, way[1:] + way[:1])):
        upright, sides, gap = abs(a[0] - b[0]) < abs(a[1] - b[1]), [99, 99], []
        for k in range(1, 20):
            x, y = a[0] + (b[0] - a[0]) * k / 20, a[1] + (b[1] - a[1]) * k / 20
            gap.append(min(math.dist((x, y), s) for s in stand(des)))
            for p in range(1, des.people + 1):
                for side in (0, 1):
                    d = 0
                    while d < 40:
                        q = (d + 1) / 4 * (side * 2 - 1)
                        X, Y = arena_xy(des, p, x + q * upright, y + q * (not upright))
                        if not (0 <= X < w and 0 <= Y < h and grid[int(Y * 4)][int(X * 4)]):
                            break
                        d += 1
                    sides[side] = min(sides[side], d / 4)
        print(f"  {i}→{(i + 1) % len(way)}: {'왼' if upright else '위'} {sides[0]}  {'오른' if upright else '아래'} {sides[1]}  설 자리까지 {min(gap):.1f}~{max(gap):.1f}")


def main():
    import argparse
    import sys
    import tempfile
    from design import add_options, load, refuse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fit", metavar="새설계.json", help="설 자리(stand)를 재서 채운 설계를 쓴다")
    add_options(ap)
    args = ap.parse_args()
    if not args.design:
        ap.error("--design 설계.json 이 필요합니다")
    try:
        des = load(args.design, args.unit, args.set, args.options)
        with tempfile.TemporaryDirectory() as tmp:
            cli = scmap.new_map(os.path.join(tmp, "land.scx"), *des.land["size"], des.land["tileset"], terrain=des.land["base"], melee=False)
            paint(des, cli)
            if args.fit:
                fit(des, cli)
                with open(args.fit, "w", encoding="utf-8") as f:
                    json.dump(des.data, f, ensure_ascii=False, indent=1)
            show(des, cli)
            bad, note = survey(des, cli)
        print("\n" + (refuse(bad) if bad else f"땅은 괜찮습니다: 지형 {note['kinds']}종, 설 자리 {note['seats']}곳"))
    except CliError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
