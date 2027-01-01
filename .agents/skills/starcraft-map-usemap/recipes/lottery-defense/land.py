#!/usr/bin/env python3
"""설계에 적힌 도형으로 지형을 칠하고, 길이 이어지고 막을 곳이 막혔는지 잰다.

    python3 land.py --design 설계.json                 # 지형만 만들어 검사
    python3 land.py --design 설계.json --show          # 구역을 글자 지도로
    python3 land.py --design 설계.json --map 지형.scx   # 걸려도 지형만 담은 맵을 남긴다
    python3 land.py --design 설계.json --doodads 24    # 놓을 수 있는 두대드를 찾아 설계에 적는다

좌표는 타일이다(두대드만 가운데 픽셀). 걷기는 미니타일(타일의 4분의 1)로 잰다.
"""
import argparse
import collections
import hashlib
import json
import math
import os
import random
import tempfile

import design
import options
from design import CliError, scmap

RIM = 7                              # 지형이 바뀌는 곳에서 이만큼 안쪽까지만 바탕을 다시 칠한다


# --- 칠하기 ---

def to_segment(x, y, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0., min(1., ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(x - a[0] - t * dx, y - a[1] - t * dy)


def inside(layer, x, y, wave):
    """(x, y) 가 도형 안인가. wave 는 테두리를 흔드는 폭(타일)이다."""
    kind, grow = layer["shape"], wave * layer.get("wobble", 1)
    if kind in ("ellipse", "ring"):
        (cx, cy), (rx, ry), p = layer["at"], layer["r"], layer.get("power", 2)
        far = (abs((x - cx) / rx) ** p + abs((y - cy) / ry) ** p) ** (1 / p)
        return far * min(rx, ry) < min(rx, ry) + grow if kind == "ellipse" else abs(far - 1) * min(rx, ry) < layer["width"] / 2 + grow
    pts = layer["points"]
    pairs = list(zip(pts, pts[1:] + pts[:1])) if kind == "poly" or layer.get("closed") else list(zip(pts, pts[1:]))
    near = min(to_segment(x, y, a, b) for a, b in pairs)
    if kind == "line":
        return near < layer["width"] / 2 + grow
    if kind == "poly":
        odd = sum((a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0] for a, b in pairs) % 2
        return near < grow if not odd else near > -grow
    raise CliError(f"모르는 도형 {kind}. ellipse, ring, line, poly 중에서 씁니다")


def draw(c, cli):
    m, ids = c.map, cli.terrain_types()
    names = {x["terrain"] for x in m["paint"]} | {m["ground"]}
    if names - set(ids):
        raise CliError(f"{m['tileset']} 에 없는 지형: {', '.join(sorted(names - set(ids)))}. 있는 것: {', '.join(ids)}")
    amp, step, phase = m.get("wobble", [0, 12, 0])
    kind = {}
    for y in range(c.h + 1):
        for x in range(0, c.w + 1, 2):
            if (x // 2 + y) % 2 == 0:
                wave = amp * (math.sin(x * 2 * math.pi / step + phase) + math.sin(y * 2 * math.pi / (step * .8) + phase * 1.7 + x * .08)) / 2
                kind[x, y] = next((v["terrain"] for v in reversed(m["paint"]) if inside(v, x, y, wave)), m["ground"])
    # 붓질은 옆 칸까지 물들인다. order 의 뒤쪽 지형일수록 나중에 칠해 제 모양을 지킨다
    order = m.get("order") or [*dict.fromkeys(v["terrain"] for v in m["paint"]), m["ground"]]
    if set(order) != names:
        raise CliError(f"map.order 에는 쓰는 지형을 모두 한 번씩 적습니다: {', '.join(sorted(names))}")
    edge = {at for at, k in kind.items() if k != m["ground"]}
    for name in order:
        cells = [at for at, k in kind.items() if k == name and at[0] < c.w and at[1] < c.h]
        if name == m["ground"]:
            cells = [(x, y) for x, y in cells if any((x + dx, y + dy) in edge for dx in range(-RIM, RIM + 1) for dy in range(-RIM, RIM + 1))]
        cli.isom_batch([(x, y, ids[name], 1) for x, y in cells])


def decorate(c, cli):
    """두대드를 한꺼번에 붙인다. 하나씩 놓으면 자리를 판정하느라 오래 걸린다."""
    todo = c.map.get("doodads", [])
    if not todo:
        return
    fd, tmp = tempfile.mkstemp(suffix=".txt")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(f"splash-objects 1\n{c.w} {c.h}\n" + "".join(f"doodad {x} {y} {i} 0 1\n" for i, x, y in todo))
        cli.edit("object", "paste", cli.path, "0", "0", tmp, "--install", cli.install)
    finally:
        os.unlink(tmp)
    try:
        cli.run("doodad", "check", cli.path, "--install", cli.install)
    except CliError as e:
        raise CliError("map.doodads: 지형에 맞지 않는 두대드가 있습니다. 지형을 고쳤으면 `land.py --doodads` 로 다시 뽑으세요\n"
                       + str(e)[-200:])


# 타일셋마다 벽으로 쓰는 타일 그룹: (앞면 왼쪽, 앞면 오른쪽, 그 아래 받침 왼쪽, 받침 오른쪽). zombie-survival 의 rooms.py 에서 확인한 것
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}
VOID = "없음"                        # 아무것도 없는 검은 칸. 못 걷는다


def tiling(c, cli):
    """map.blocks 와 map.walls: 타일을 네모로 바로 깐다. 붓(paint)으로 그린 것 위에 얹으므로 둘을 섞을 수 있다."""
    blocks, walls = c.map.get("blocks", []), c.map.get("walls", [])
    if not blocks and not walls:
        return
    prop, flat = scmap.tileset_tiles(cli, c.tileset), {}
    for group, name in sorted(scmap.group_terrain_name(c.tileset).items()):
        flat.setdefault(name, []).append(group)
    odd = {b["terrain"] for b in blocks} - set(flat) - {VOID}
    if odd:
        raise CliError(f"map.blocks: {c.map['tileset']} 에 없는 지형 {', '.join(sorted(odd))}. 있는 것: {', '.join([*flat, VOID])}")
    pool = {name: scmap._pair_variants(prop, g[0], g[1]) or [0] for name, g in flat.items()}

    def pick(what, x, y):                                     # 바닥 그림은 가로 두 칸이 한 짝이라 같은 번호를 쓴다
        rng = random.Random(f"{what}:{x // 2}:{y}")
        plain = [v for v in pool[what] if v < 5] or pool[what]     # 뒤 번호는 얼룩이 있는 무늬다. 많으면 어지럽다
        return rng.choice(plain if rng.random() < .92 else pool[what])
    grid = cli.tiles(0, 0, c.w, c.h)
    for b in blocks:
        for x, y in cells(b["box"], c):
            grid[y][x] = 0 if b["terrain"] == VOID else flat[b["terrain"]][x % 2] << 4 | pick(b["terrain"], x, y)
    if walls:
        if c.tileset not in WALLS:
            raise CliError(f"map.walls: {c.map['tileset']} 에는 벽 타일이 없습니다. blocks 의 못 걷는 지형이나 '{VOID}' 으로 막으세요")
        left, right, low_l, low_r = WALLS[c.tileset]
        whole = lambda g, v: prop.get(g << 4 | v) and not prop[g << 4 | v][4]      # 조금도 못 걷는 그림만
        looks = [v for v in range(16) if whole(left, v) and whole(right, v) and whole(low_l, v) and whole(low_r, v)][:4] or [0]
        for box in walls:
            for x, y in cells(box, c):
                foot, v = y == box[1] + box[3] - 1, random.Random(f"벽:{x // 2}:{box}").choice(looks)
                grid[y][x] = ((low_r if x % 2 else low_l) if foot else right if x % 2 else left) << 4 | v
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


def cells(box, c):
    x, y, w, h = box
    return ((i, j) for j in range(max(0, y), min(c.h, y + h)) for i in range(max(0, x), min(c.w, x + w)))


def base(c, path):
    cli = scmap.new_map(path, c.w, c.h, c.tileset, terrain=c.map["ground"], melee=False)
    if c.map.get("paint"):
        draw(c, cli)
    tiling(c, cli)
    decorate(c, cli)
    return cli


# --- 재기 ---

class Land:
    """미니타일 걷기 격자와 덩어리 번호."""

    def __init__(self, w, h, rows, tiles, level):
        self.w, self.h, self.tiles, self.level = w, h, tiles, level      # level: 타일마다 높이. 못 걷는 칸은 x
        self.grid = [[ch == "1" for ch in row] for row in rows]
        self.part = [[0] * (w * 4) for _ in range(h * 4)]
        self.size, n = {}, 0
        for sy in range(h * 4):
            for sx in range(w * 4):
                if not self.grid[sy][sx] or self.part[sy][sx]:
                    continue
                n += 1
                todo, self.part[sy][sx], count = collections.deque([(sx, sy)]), n, 0
                while todo:
                    x, y = todo.popleft()
                    count += 1
                    for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                        if 0 <= a < w * 4 and 0 <= b < h * 4 and self.grid[b][a] and not self.part[b][a]:
                            self.part[b][a] = n
                            todo.append((a, b))
                self.size[n] = count / 16

    def at(self, x, y):
        """타일 좌표가 속한 덩어리. 못 걷거나 맵 밖이면 0."""
        a, b = int(x * 4), int(y * 4)
        return self.part[b][a] if 0 <= a < self.w * 4 and 0 <= b < self.h * 4 else 0

    def share(self, box, part):
        """상자 안에서 이 덩어리가 차지하는 몫."""
        cells = [self.at(x / 4, y / 4) == part for y in range(round(box[1] * 4), round(box[3] * 4))
                 for x in range(round(box[0] * 4), round(box[2] * 4))]
        return sum(cells) / max(1, len(cells))

    def narrow(self, a, b):
        """a 에서 b 로 가는 가장 넓은 길에서 제일 좁은 곳 (x, y, 폭). 이어지면 안 될 때 어디를 끊을지 알려 준다."""
        part, w, h = self.at(*a), self.w * 4, self.h * 4
        room, todo = [[0] * w for _ in range(h)], collections.deque()
        for y in range(h):
            for x in range(w):
                if self.part[y][x] != part:
                    todo.append((x, y))
                elif x in (0, w - 1) or y in (0, h - 1):
                    room[y][x] = 1
                    todo.append((x, y))
        while todo:                                            # 벽까지의 거리
            x, y = todo.popleft()
            for i, j in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= i < w and 0 <= j < h and self.part[j][i] == part and not room[j][i]:
                    room[j][i] = room[y][x] + 1
                    todo.append((i, j))
        start, goal = ((int(p[0] * 4), int(p[1] * 4)) for p in (a, b))

        def spread(seeds, least, stop=None):
            """room 이 least 이상인 칸만 밟아 닿는 곳. 칸 → 어디서 왔는지."""
            came, todo = dict.fromkeys(seeds), collections.deque(seeds)
            while todo:
                x, y = todo.popleft()
                if (x, y) == stop:
                    break
                for at in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= at[0] < w and 0 <= at[1] < h and at not in came and room[at[1]][at[0]] >= least:
                        came[at] = x, y
                        todo.append(at)
            return came
        lo, hi = 1, min(room[start[1]][start[0]], room[goal[1]][goal[0]]) + 1
        while hi - lo > 1:                                     # 두 곳이 아직 이어지는 가장 넓은 폭
            mid = (lo + hi) // 2
            lo, hi = (mid, hi) if goal in spread([start], mid) else (lo, mid)
        near = spread([start], lo + 1) if room[start[1]][start[0]] > lo else {start: None}
        back, way = spread(list(near), lo, goal), [goal]        # 넓은 쪽을 벗어난 뒤 다시 넓어질 때까지가 이음새다
        while back.get(way[-1]):
            way.append(back[way[-1]])
        way = way[::-1][1:] or [goal]
        seam = way[:next((i for i, (x, y) in enumerate(way) if i and room[y][x] > lo), len(way))]
        x, y = seam[len(seam) // 2]
        return x / 4, y / 4, lo / 2

    def stand(self, part):
        """유닛이 설 수 있는 타일(둘레 반 칸까지 트인 곳)의 가운데."""
        return [(x + .5, y + .5) for y in range(self.h) for x in range(self.w)
                if all(self.at(x + dx, y + dy) == part for dx in (.1, .5, .9) for dy in (.1, .5, .9))]


def survey(c) -> Land:
    """지형을 만들어 잰다. 같은 지형이면 앞서 잰 것을 다시 쓴다.

    CLI 는 절벽 변종을 뽑기로 골라 같은 설계도 걷는 칸이 조금씩 다르다. 그래서 씨앗(SPLASH_SEED)이 다르면 다시 잰다.
    씨앗이 없으면 만드는 맵과 여기서 잰 지형이 다를 수 있으니, 다 만든 맵은 recipe.make 가 한 번 더 잰다.
    """
    key = hashlib.sha256(json.dumps([{k: v for k, v in c.map.items() if k != 'reveal'}, 5, *filter(None, [os.environ.get("SPLASH_SEED")])], sort_keys=True).encode()).hexdigest()[:20]
    cache = os.path.join(tempfile.gettempdir(), f"lottery-defense-land-{key}.json")
    if os.path.exists(cache):
        with open(cache, encoding="utf-8") as f:
            return Land(*json.load(f))
    with tempfile.TemporaryDirectory() as tmp:
        cli = base(c, os.path.join(tmp, "land.scx"))
        data = measure(c, cli)
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return Land(*data)


def measure(c, cli):
    rows = ["".join("1" if v else "0" for v in row) for row in scmap.walk_grid(cli, c.tileset, 0, 0, c.w, c.h)]
    names = scmap.group_terrain_name(c.tileset)
    tiles, prop = cli.tiles(), scmap.tileset_tiles(cli, c.tileset)
    level = ["".join(str(prop[t][0]) if t in prop and prop[t][1] else "x" for t in row) for row in tiles]
    return [c.w, c.h, rows, collections.Counter(names.get(t >> 4, "") for row in tiles for t in row), level]


def parts(c, land):
    """(적의 길, 당첨 유닛 자리, 복권방) 덩어리 번호. 자리 하나를 잘못 찍어도 나머지를 잴 수 있게 가장 많은 쪽을 고른다."""
    def most(spots):
        hit = collections.Counter(filter(None, (land.at(*at) for at in spots)))
        return hit.most_common(1)[0][0] if hit else 0
    return most(c.places["path"]), most(c.places["drops"]), most(c.places["homes"])


def playable(c, land):
    """길·유닛 자리·복권방이 따로 있고 자리의 수가 맞아 난이도를 잴 수 있는가."""
    n, pl = c.players, c.places
    return (len(pl["path"]) >= 4 and len(pl["homes"]) == n and len(pl["drops"]) in (1, n) and all(s["to"] < len(pl["path"]) for s in c.spawns)
            and 0 not in (found := set(parts(c, land))) and len(found) == 3)


def problems(c, land):
    """지형이 놀이를 깨는 곳."""
    pl, n = c.places, c.players
    if len(pl["path"]) < 4:
        yield "places.path: 자리가 4곳은 되어야 한 바퀴 돕니다"
        return
    short = False
    for key, want in (("homes", (n,)), ("drops", (1, n)), *([("yards", (n,))] if c.yard() else [])):
        if len(pl.get(key, [])) not in want:
            yield f"places.{key}: {' 또는 '.join(map(str, want))}곳이어야 합니다 (지금 {len(pl.get(key, []))}곳)"
            short = True
    if short:
        return
    road, arena, shop = parts(c, land)
    for part, key in ((road, "path"), (arena, "drops"), (shop, "homes")):
        if not part:
            yield f"places.{key}: 모두 걸을 수 없는 곳에 있습니다. 자리를 옮기거나 그 아래 지형을 넓히세요"
    if not (road and arena and shop):
        return
    spots = {name: next(at for at in pl[key] if land.at(*at) == part)
             for name, key, part in (("적의 길", "path", road), ("유닛 자리", "drops", arena), ("복권방", "homes", shop))}
    joined = [(a, b) for i, a in enumerate(spots) for b in list(spots)[i + 1:] if land.at(*spots[a]) == land.at(*spots[b])]
    for a, b in joined:
        x, y, wide = land.narrow(spots[a], spots[b])
        yield (f"지형: {a} / {b} - 걸어서 서로 이어집니다. 가장 좁은 이음새가 ({x:.0f}, {y:.0f}) 언저리, 폭 {wide:.1f}칸입니다. "
               "거기 map.paint 를 물·빈 곳·절벽으로 끊거나, 두 도형을 6칸 넘게 떼세요")
    boxes = c.boxes()
    if any(b[0] < 0 or b[1] < 0 or b[2] > c.w or b[3] > c.h for b in boxes.values()):
        yield "places: 맵 밖으로 나가는 자리가 있습니다: " + ", ".join(
            k for k, b in boxes.items() if b[0] < 0 or b[1] < 0 or b[2] > c.w or b[3] > c.h)
    for i, at in enumerate(pl["path"]):
        if land.at(*at) != road:
            yield f"path {i}번 {at}: 길에서 끊긴 자리입니다"
        nxt = pl["path"][(i + 1) % len(pl["path"])]
        steps = max(1, int(math.dist(at, nxt) * 2))
        line = [(at[0] + (nxt[0] - at[0]) * k / steps, at[1] + (nxt[1] - at[1]) * k / steps) for k in range(steps + 1)]
        out = [p for p in line if land.at(*p) != road]
        if len(out) > steps * .15:
            yield (f"path {i}→{(i + 1) % len(pl['path'])}: 곧장 가면 ({out[0][0]:.0f}, {out[0][1]:.0f}) 부터 ({out[-1][0]:.0f}, {out[-1][1]:.0f}) 까지 "
                   f"{len(out) / (steps + 1):.0%} 가 길 밖입니다. 굽는 곳에 자리를 더 넣거나, 길이 끊겼으면 width 를 늘리세요(세로 띠는 5.6 이상, 길은 7 이상)")
        mine = boxes[f"way {i}"]
        for j in range(i):
            b = boxes[f"way {j}"]
            if mine[0] < b[2] and b[0] < mine[2] and mine[1] < b[3] and b[1] < mine[3]:
                yield f"path {j}, {i}: 자리가 겹칩니다. 적이 두 명령을 함께 받아 헤맵니다"
    for i, s in enumerate(c.spawns, 1):
        if land.at(*s["at"]) != road or land.share(boxes[f"cave {i}"], road) < .7:
            yield f"spawns {i}번 {s['at']}: 길에 이어진 넓은 곳이 아닙니다"
        if s["to"] not in range(len(pl["path"])):
            yield f"spawns {i}번: to 는 path 의 번호입니다"
    for p, at in enumerate(pl["drops"], 1):
        if land.at(*at) != arena or land.share(boxes[c.drop(p)], arena) < .8:
            yield f"drops {p}번 {at}: 유닛 자리 안의 트인 곳이 아닙니다"
    for p, at in enumerate(pl["homes"], 1):
        if land.at(*at) != shop:
            yield f"homes {p}번 {at}: 복권방 안이 아닙니다"
        for t in c.tickets:
            if math.dist(at, t["at"]) < 4.5:
                yield f"homes {p}번, 복권 {t['id']}: 너무 가까워 새로 온 시민이 저절로 비콘에 밟힙니다 (4.5칸 이상)"
    for t in c.tickets:
        if abs(t["show_at"][0] - t["at"][0]) < 3 and abs(t["show_at"][1] - t["at"][1]) < 2.5 or land.at(*t["show_at"]) != shop:
            yield f"복권 {t['id']}: 견본 자리 {t['show_at']} 가 비콘 위이거나 복권방 밖입니다"
        if land.share(boxes[f"pad {t['id']}"], shop) < .9:
            yield f"복권 {t['id']} {t['at']}: 비콘 자리가 복권방 바닥에 다 들어가지 않습니다"
        for o in c.tickets:
            if o["id"] < t["id"] and abs(o["at"][0] - t["at"][0]) < 5 and abs(o["at"][1] - t["at"][1]) < 4:
                yield f"복권 {o['id']}, {t['id']}: 비콘이 붙어 있어 엉뚱한 것을 삽니다 (가로 5칸이나 세로 4칸 이상)"
    yield from options.ground(c, land, arena, shop)
    room, floor = land.size[arena], land.size[shop]
    if room < 20 * n:
        yield f"지형: 유닛 자리가 {room:.0f}칸입니다. {n}명이면 {20 * n}칸은 있어야 후반 유닛이 다 섭니다"
    if floor < 15 * n + 12 * len(c.tickets):
        yield f"지형: 복권방이 {floor:.0f}칸입니다. {15 * n + 12 * len(c.tickets)}칸은 있어야 시민이 끼지 않습니다"
    for p in range(1, 1 if c.broken() else n + 1):
        for b, x, y in c.yard_spots(p):
            if not (2 <= x <= c.w - 2 and 1.5 <= y <= c.h - 1.5) or land.at(x, y) in (0, road, arena, shop):
                yield f"yards {p}번: {b} 자리 ({x}, {y}) 가 걷는 땅이 아니거나 길·유닛 자리·복권방 안입니다"
                continue
            under = {land.level[j][i] for j in range(int(y - 1.5), int(y + 1.5)) for i in range(int(x - 2), int(x + 2))}
            if len(under) > 1 or "x" in under:
                yield f"yards {p}번: {b} 자리 ({x}, {y}) 바닥이 고르지 않아 건물이 절벽이나 물가, 벽에 걸칩니다"
    for b in c.map.get("walls", []):
        if len(b) != 4 or b[0] % 2 or b[2] % 2 or b[3] < 2:
            yield f"map.walls {b}: [x, y, 너비, 높이] 이고 x 와 너비는 짝수, 높이는 2 이상이어야 벽 그림이 이어집니다"


def notes(c, land):
    """거절하지 않고 알려 주기만 하는 것."""
    every = sum(land.tiles.values())
    top, much = max(land.tiles.items(), key=lambda x: x[1])
    if much > every * .7:
        yield f"지형: '{top or '이름 없는 타일'}' 하나가 {much / every:.0%} 입니다. 놀이에 안 쓰는 넓은 벌판이면 맵을 줄이거나 다른 바닥을 섞으세요"
    want = c.w * c.h // 512
    if len(c.map.get("doodads", [])) < want:
        yield f"map.doodads: {len(c.map.get('doodads', []))}개입니다. {want}개쯤이면 덜 비어 보입니다. `land.py --doodads` 로 뽑습니다"


def lamps(c, land, sight):
    """처음부터 보여야 하는 곳(map.reveal)을 다 덮는 리빌러 자리(타일). 가장 많이 덮는 곳부터 고른다."""
    want = c.map["reveal"]
    if "all" in want:
        todo = {(x, y) for x in range(1, c.w, 2) for y in range(1, c.h, 2)}
    else:
        keep = {p for p, key in zip(parts(c, land), ("road", "arena", "shop")) if key in want}
        todo = {(x, y) for x in range(1, c.w, 2) for y in range(1, c.h, 2) if land.at(x + .1, y + .1) in keep}
        if "shop" in want:
            todo |= {(int(t["at"][0]), int(t["at"][1])) for t in c.tickets}
    grid, out = [(x, y) for x in range(2, c.w - 1, 3) for y in range(2, c.h - 1, 3)], []
    near = {at: {q for q in todo if (q[0] - at[0]) ** 2 + (q[1] - at[1]) ** 2 <= sight ** 2} for at in grid}
    while todo:
        at = max(grid, key=lambda g: len(near[g] & todo))
        if not near[at] & todo:
            break
        out.append(at)
        todo -= near[at]
    return out


def sketch(c, land):
    """구역을 글자로 그린 지도. 한 글자가 한 타일이다(가로 128 이 넘으면 두 타일)."""
    road, arena, shop = parts(c, land)
    step, pl = 2 if c.w > 128 else 1, c.places
    marks = {}
    for p in range(1, 1 if c.broken() else c.players + 1):
        for _, x, y in c.yard_spots(p):
            marks.update({(i, j): "U" for i in range(int(x - 2), int(x + 2)) for j in range(int(y - 1.5), int(y + 1.5))})
    for ch, spots in (("D", pl["drops"]), ("H", pl["homes"]), ("B", [t["at"] for t in c.tickets]), ("S", [s["at"] for s in pl["spawns"]])):
        marks.update({(int(x), int(y)): ch for x, y in spots})
    marks.update({(int(x), int(y)): str(i % 10) for i, (x, y) in enumerate(pl["path"])})
    out = ["# 길  O 유닛 자리  $ 복권방  . 그 밖의 걷는 땅  빈칸 못 걷는 곳", "숫자 path  S 굴  D drops  H homes  B 비콘  U 업그레이드 건물"]
    if len({road, arena, shop}) < 3:
        out.append("(이어진 구역은 앞의 글자로 나옵니다)")
    out.append("    " + "".join(f"{x:<10d}" for x in range(0, c.w, 10 * step)))
    for y in range(0, c.h, step):
        row = ""
        for x in range(0, c.w, step):
            got = next((marks[i, j] for j in range(y, y + step) for i in range(x, x + step) if (i, j) in marks), None)
            part = land.at(x + step / 2, y + step / 2)
            row += got or (" " if not part else "#" if part == road else "O" if part == arena else "$" if part == shop else ".")
        out.append(f"{y:3d} {row}".rstrip())
    return "\n".join(out)


# --- 두대드 자리 찾기 ---

def suggest(c, count, seed):
    """놀이에 쓰지 않는 땅에서 놓을 수 있는 두대드 자리를 고른다."""
    with tempfile.TemporaryDirectory() as tmp:
        bare = design.Design({**c.d, "map": {**c.map, "doodads": []}})
        cli = base(bare, os.path.join(tmp, "land.scx"))
        land = Land(*measure(bare, cli))
        play = set(parts(c, land))
        busy = [(x - 2, y - 1.5, x + 2, y + 1.5) for p in range(1, c.players + 1) for _, x, y in c.yard_spots(p)]
        names, rows = scmap.group_terrain_name(c.tileset), cli.tiles()
        out, rng, kinds = [], random.Random(seed), collections.defaultdict(list)
        for k in cli.doodad_catalogue():
            kinds[k["kind"]].append(k)
        for _ in range(count * 400):
            if len(out) >= count:
                break
            x, y = rng.randrange(1, c.w - 1), rng.randrange(1, c.h - 1)
            here = names.get(rows[y][x] >> 4, "")
            if not kinds.get(here):
                continue
            k = rng.choice(kinds[here])                      # 두대드 갈래 이름이 바닥 지형 이름과 같다
            if x + k["w"] >= c.w or y + k["h"] >= c.h or any(
                    names.get(rows[b][a] >> 4) != here for a in range(x, x + k["w"]) for b in range(y, y + k["h"])):
                continue
            box = (x - .5, y - .5, x + k["w"] + .5, y + k["h"] + .5)
            if any(land.at(a / 2, b / 2) in play for a in range(int(box[0] * 2), int(box[2] * 2) + 1) for b in range(int(box[1] * 2), int(box[3] * 2) + 1)):
                continue
            if any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in busy):
                continue
            cx, cy = scmap.doodad_anchor(x, y, k["w"], k["h"])
            if cli.doodad_fits(k["id"], cx, cy):
                out.append([k["id"], x * 32 + k["w"] * 16, y * 32 + k["h"] * 16])
                busy.append((box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    design.add_options(ap)
    ap.add_argument("--doodads", type=int, metavar="개수", help="놀이에 쓰지 않는 땅에 놓을 두대드를 골라 설계 파일에 적는다")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--show", action="store_true", help="구역을 글자 지도로 보여 준다. 어디가 이어지고 끊겼는지 볼 때 쓴다")
    ap.add_argument("--map", metavar="지형.scx", help="검사에 걸려도 지형만 담은 맵을 남긴다. splash-cli render 로 그려 볼 때 쓴다")
    a = ap.parse_args()
    c = design.load(a, strict=False)
    if a.map:
        base(c, a.map)
        print(f"{a.map}: 지형만 있는 맵입니다. 놀 수 없습니다")
    if a.doodads:
        found = suggest(c, a.doodads, a.seed)
        design.write(a.design, lambda d: d["map"].update(doodads=found))
        return print(f"두대드 {len(found)}개를 {a.design} 에 적었습니다")
    land = survey(c)
    road, arena, shop = parts(c, land)
    print(f"길 {land.size.get(road, 0):.0f}칸, 유닛 자리 {land.size.get(arena, 0):.0f}칸, 복권방 {land.size.get(shop, 0):.0f}칸")
    if a.show:
        print(sketch(c, land))
    if not c.broken():
        print(c.yard_note())
        print("\n".join(f"  알림: {x}" for x in notes(c, land)))
    bad = [f"(값) {b}" for b in c.bad] + list(problems(c, land))
    print("\n".join(f"  - {b}" for b in bad) or "지형 검사 통과")
    raise SystemExit(bool(bad))


if __name__ == "__main__":
    try:
        main()
    except CliError as e:
        raise SystemExit(f"실패: {e}")
