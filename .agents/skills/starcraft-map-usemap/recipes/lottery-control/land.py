"""설계의 도형으로 지형을 칠하거나(붓, map.paint) 네모로 깔고(타일, map.tiles), 이어질 곳이 이어지고 막힐 곳이 막혔는지 잰다.

    python3 land.py --design 설계.json --show           # 구역을 글자 지도로
    python3 land.py --design 설계.json --map 지형.scx     # 지형만 담은 맵(놀 수 없다). 그려 보는 데 쓴다
    python3 land.py --design 설계.json --doodads 24      # 놓을 수 있는 두대드를 골라 설계에 적는다

좌표는 타일이다(두대드만 가운데 픽셀). 걷기는 미니타일(타일의 4분의 1)로 잰다.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import os
import random
import sys
import tempfile

import design as plan
import fight
import scmap
from scmap import CliError

RIM = 7                                         # 지형이 바뀌는 곳에서 이만큼 안쪽까지만 바탕을 다시 칠한다
MARGIN = 3                                      # 싸움터 네모에서 이만큼 벗어나면 나간 것으로 본다
VOID = "없음"                                   # 아무것도 없는 검은 칸. 못 걷는다
# 타일셋마다 벽으로 쓰는 타일 그룹: (앞면 왼쪽, 앞면 오른쪽, 받침 왼쪽, 받침 오른쪽). 왼쪽은 짝수 칸, 오른쪽은 홀수 칸에 온다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}
SHAPES = {"ellipse": ("at", "r"), "ring": ("at", "r", "width"), "line": ("points", "width"), "poly": ("points",)}


# --- 칠하기 ---

def to_segment(x, y, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0., min(1., ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(x - a[0] - t * dx, y - a[1] - t * dy)


def inside(op, x, y, wave) -> bool:
    """(x, y) 가 도형 안인가. wave 는 테두리를 흔드는 폭(타일)이다."""
    kind, grow = op["shape"], wave * op.get("wobble", 1)
    if kind in ("ellipse", "ring"):
        (cx, cy), (rx, ry), p = op["at"], op["r"], op.get("power", 2)
        far = (abs((x - cx) / rx) ** p + abs((y - cy) / ry) ** p) ** (1 / p)
        small = min(rx, ry)
        return far * small < small + grow if kind == "ellipse" else abs(far - 1) * small < op["width"] / 2 + grow
    pts = op["points"]
    pairs = list(zip(pts, pts[1:] + pts[:1])) if kind == "poly" else list(zip(pts, pts[1:]))
    near = min(to_segment(x, y, a, b) for a, b in pairs)
    if kind == "line":
        return near < op["width"] / 2 + grow
    odd = sum((a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0] for a, b in pairs) % 2
    return near > -grow if odd else near < grow


def paint(d: dict, cli) -> None:
    m, (w, h), ids = d["map"], d["map"]["size"], cli.terrain_types()
    names = {op["terrain"] for op in m["paint"]} | {m["ground"]}
    if names - set(ids):
        raise plan.Rejected({"map": [f"{m['tileset']} 에 없는 지형: {', '.join(sorted(names - set(ids)))}. 있는 것: {', '.join(ids)}"]})
    amp, step, phase = m.get("wobble", [0, 12, 0])
    kind = {}
    for y in range(h + 1):
        for x in range(0, w + 1, 2):
            if (x // 2 + y) % 2 == 0:
                wave = amp * (math.sin(x * 2 * math.pi / step + phase) + math.sin(y * 2 * math.pi / (step * .8) + phase * 1.7 + x * .08)) / 2
                kind[x, y] = next((op["terrain"] for op in reversed(m["paint"]) if inside(op, x, y, wave)), m["ground"])
    # 붓질은 옆 칸까지 물들인다. order 의 뒤쪽 지형일수록 나중에 칠해 제 모양을 지킨다
    order = m.get("order") or [*dict.fromkeys(op["terrain"] for op in m["paint"]), m["ground"]]
    if set(order) != names or len(order) != len(names):
        raise plan.Rejected({"map": [f"order 에는 쓰는 지형을 모두 한 번씩 적습니다: {', '.join(sorted(names))}"]})
    edge = {at for at, k in kind.items() if k != m["ground"]}
    for name in order:
        cells = [at for at, k in kind.items() if k == name and at[0] < w and at[1] < h]
        if name == m["ground"]:
            cells = [(x, y) for x, y in cells if any((x + a, y + b) in edge for a in range(-RIM, RIM + 1) for b in range(-RIM, RIM + 1))]
        cli.isom_batch([(x, y, ids[name], 1) for x, y in cells])


def tile(d: dict, cli) -> None:
    """map.tiles 를 네모로 깐다: {"floor": [{"terrain", "box": [x, y, 너비, 높이]}], "wall": 둘레에 벽, "rest": 남는 칸의 지형}.

    바닥 그림은 가로 두 칸이 한 짝이라 짝수 칸부터 함께 바꾼다. 벽은 바닥 둘레 두 칸이고, rest 를 안 적으면 붓 지형이 남는다.
    """
    spec, ts, (w, h) = d["map"]["tiles"], plan.TILESETS.index(d["map"]["tileset"]), d["map"]["size"]
    grid, groups, tiles = cli.tiles(0, 0, w, h), {}, scmap.tileset_tiles(cli, ts)
    for group, name in sorted(scmap.group_terrain_name(ts).items()):
        groups.setdefault(name, []).append(group)
    names = {f["terrain"] for f in spec["floor"]} | ({spec["rest"]} if "rest" in spec else set())
    if missing := {n for n in names if n != VOID and len(groups.get(n, ())) < 2}:
        raise plan.Rejected({"map": [f"tiles: {d['map']['tileset']} 에 없는 지형 {', '.join(sorted(missing))}. 있는 것: {', '.join(sorted(groups))}, 빈 칸은 {VOID}"]})
    if spec.get("wall") and ts not in WALLS:
        raise plan.Rejected({"map": [f"tiles.wall: {d['map']['tileset']} 에는 벽 그림이 없습니다. wall 을 빼고 rest 를 {VOID} 으로 두면 빈 칸이 벽이 됩니다. 벽이 되는 타일셋: {', '.join(plan.TILESETS[k] for k in WALLS)}"]})
    if off := [f["box"] for f in spec["floor"] if f["box"][0] % 2 or f["box"][2] % 2 or min(f["box"]) < 0 or f["box"][0] + f["box"][2] > w or f["box"][1] + f["box"][3] > h]:
        raise plan.Rejected({"map": [f"tiles.floor {off}: 왼쪽 끝과 너비는 짝수이고 맵 안이어야 합니다"]})

    def fill(name, cells):
        for x, y in cells:
            plain = random.Random(f"{x}:{y}:{name}")
            v = plain.choice([k for k in range(4) if name == VOID or tiles.get(groups[name][0] << 4 | k) and tiles.get(groups[name][1] << 4 | k)] or [0])
            for i in (0, 1):
                grid[y][x + i] = 0 if name == VOID else groups[name][i] << 4 | v
    floors = [(f["terrain"], {(x, y) for x in range(f["box"][0], f["box"][0] + f["box"][2], 2) for y in range(f["box"][1], f["box"][1] + f["box"][3])}) for f in spec["floor"]]
    top: dict = {}
    for name, cells in floors:
        top.update(dict.fromkeys(cells, name))
    ground = {c for c, name in top.items() if name != VOID}
    if "rest" in spec:
        fill(spec["rest"], {(x, y) for x in range(0, w, 2) for y in range(h)} - set(top))
    if spec.get("wall"):
        left, right, foot_left, foot_right = WALLS[ts]
        solid = [v for v in range(16) if all(tiles.get(g << 4 | v) for g in WALLS[ts]) and not tiles[left << 4 | v][4] and not tiles[right << 4 | v][4]][:4]
        band = {(x + i * 2, y + j) for x, y in ground for i in (-1, 0, 1) for j in (-2, -1, 0, 1, 2)} - ground
        for x, y in {c for c in band if 0 <= c[0] < w and 0 <= c[1] < h}:
            foot, v = (x, y + 1) in ground, random.Random(x).choice(solid)          # 바닥에 닿는 맨 아랫줄은 받침이다
            grid[y][x], grid[y][x + 1] = (foot_left if foot else left) << 4 | v, (foot_right if foot else right) << 4 | v
    for name in dict.fromkeys(top.values()):
        fill(name, [c for c, n in top.items() if n == name])
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


def decorate(d: dict, cli) -> None:
    """두대드를 한꺼번에 붙인다. 하나씩 놓으면 자리를 판정하느라 오래 걸린다."""
    todo = d["map"].get("doodads", [])
    if not todo:
        return
    fd, tmp = tempfile.mkstemp(suffix=".txt")
    try:
        with os.fdopen(fd, "w") as f:
            f.write("splash-objects 1\n{} {}\n".format(*d["map"]["size"]) + "".join(f"doodad {x} {y} {i} 0 1\n" for i, x, y in todo))
        cli.edit("object", "paste", cli.path, "0", "0", tmp, "--install", cli.install)
    finally:
        os.unlink(tmp)
    try:
        cli.run("doodad", "check", cli.path, "--install", cli.install)
    except CliError as e:
        raise plan.Rejected({"map": ["지형에 맞지 않는 두대드가 있습니다. 지형을 고쳤으면 `land.py --doodads` 로 다시 뽑으세요 " + str(e)[-160:]]})


def lay(d: dict, path: str):
    """지형만 있는 맵."""
    bad = [f"paint {i}번째: shape 는 {', '.join(SHAPES)} 가운데 하나이고 {', '.join(SHAPES.get(op.get('shape'), ()))} 와 terrain 이 있어야 합니다"
           for i, op in enumerate(d["map"].get("paint", ()), 1) if op.get("shape") not in SHAPES or any(k not in op for k in ("terrain", *SHAPES[op["shape"]]))]
    if bad:
        raise plan.Rejected({"map": bad})
    cli = scmap.new_map(path, *d["map"]["size"], plan.TILESETS.index(d["map"]["tileset"]), terrain=d["map"]["ground"], melee=False)
    if d["map"].get("paint"):
        paint(d, cli)
    if d["map"].get("tiles"):
        tile(d, cli)
    decorate(d, cli)
    return cli


# --- 재기 ---

class Land:
    """미니타일 걷기 격자와 덩어리 번호."""

    def __init__(self, w, h, rows, tiles, level):
        self.w, self.h, self.tiles, self.level = w, h, tiles, level     # level: 타일마다 높이. 건물을 못 짓는 칸은 x
        self.grid = [[c == "1" for c in row] for row in rows]
        self.part, self.cells = [[0] * (w * 4) for _ in range(h * 4)], {}
        for sy in range(h * 4):
            for sx in range(w * 4):
                if self.grid[sy][sx] and not self.part[sy][sx]:
                    n = len(self.cells) + 1
                    self.cells[n] = self.flood((sx, sy))
                    for x, y in self.cells[n]:
                        self.part[y][x] = n

    def flood(self, start) -> dict:
        """start 에서 걸어서 닿는 미니타일과 걸음 수."""
        far, todo = {start: 0}, collections.deque([start])
        while todo:
            x, y = todo.popleft()
            for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= a < self.w * 4 and 0 <= b < self.h * 4 and (a, b) not in far and self.grid[b][a]:
                    far[a, b] = far[x, y] + 1
                    todo.append((a, b))
        return far

    def at(self, x, y) -> int:
        """타일 좌표가 속한 덩어리. 못 걷거나 맵 밖이면 0."""
        a, b = int(x * 4), int(y * 4)
        return self.part[b][a] if 0 <= a < self.w * 4 and 0 <= b < self.h * 4 else 0

    def size(self, part) -> float:
        return len(self.cells.get(part, ())) / 16

    def share(self, box, part) -> float:
        """상자 안에서 이 덩어리가 차지하는 몫."""
        spots = [self.at(x / 4, y / 4) == part for y in range(round(box[1] * 4), round(box[3] * 4)) for x in range(round(box[0] * 4), round(box[2] * 4))]
        return sum(spots) / max(1, len(spots))

    def rect(self, part) -> tuple[int, int, int, int]:
        """덩어리를 덮는 네모(타일)."""
        xs, ys = [c[0] for c in self.cells[part]], [c[1] for c in self.cells[part]]
        return min(xs) // 4, min(ys) // 4, max(xs) // 4 + 1, max(ys) // 4 + 1


def survey(d: dict) -> Land:
    """지형을 만들어 잰다. 같은 지형이면 앞서 잰 것을 다시 쓴다.

    절벽 그림은 만들 때마다 조금씩 달라서, 다 만든 맵은 recipe.py 가 한 번 더 잰다(SPLASH_SEED 를 주면 늘 같다).
    """
    key = hashlib.sha1(json.dumps([d["map"], os.environ.get("SPLASH_SEED")], sort_keys=True).encode()).hexdigest()[:16]
    cache = os.path.join(tempfile.gettempdir(), f"lottery-control-land-{key}.json")
    if os.path.exists(cache):
        with open(cache, encoding="utf-8") as f:
            return Land(*json.load(f))
    with tempfile.TemporaryDirectory() as tmp:
        got = measure(d, lay(d, os.path.join(tmp, "land.scx")))
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(got, f)
    return Land(*got)


def measure(d: dict, cli) -> list:
    (w, h), t = d["map"]["size"], plan.TILESETS.index(d["map"]["tileset"])
    rows = ["".join("1" if v else "0" for v in row) for row in scmap.walk_grid(cli, t, 0, 0, w, h)]
    names, tiles, prop = scmap.group_terrain_name(t), cli.tiles(), scmap.tileset_tiles(cli, t)
    level = ["".join(str(prop[c][0]) if c in prop and prop[c][1] and prop[c][2] else "x" for c in row) for row in tiles]
    return [w, h, rows, collections.Counter(names.get(c >> 4, "") for row in tiles for c in row), level]


def zones(d: dict, land: Land) -> tuple[list[int], int]:
    """([싸움터마다의 덩어리 번호], 복권방의 덩어리 번호). 복권방이 싸움터 안이면 번호가 같다."""
    return [land.at(*a["start"]) for a in d["places"]["arenas"]], land.at(*d["places"]["home"])


def fields(d: dict, land: Land) -> dict:
    """싸움 어림에 쓰는 싸움터마다의 거리와 폭(타일)."""
    out = {}
    for k, a in enumerate(d["places"]["arenas"]):
        steps, apart = land.flood((int(a["start"][0] * 4), int(a["start"][1] * 4))), {}
        for name, (x, y) in a["foes"].items():      # 네 방향으로만 센 걸음이라 비스듬한 길은 길게 나온다
            apart[name] = max(math.dist(a["start"], (x, y)), steps.get((int(x * 4), int(y * 4)), 0) / 4 * .8)
        out[str(k)] = {"apart": apart, "wide": max(8., min(30., land.size(land.at(*a["start"])) / (max(apart.values()) + 8)))}
    return out


def rings(d: dict, land: Land) -> dict[str, tuple]:
    """싸움터마다의 네모(로케이션 arena 1…). 벽 밖으로 조금 넘친다."""
    out = {}
    for k, part in enumerate(zones(d, land)[0], 1):
        x0, y0, x1, y1 = land.rect(part)
        out[f"arena {k}"] = (max(0, x0 - MARGIN), max(0, y0 - MARGIN), min(land.w, x1 + MARGIN), min(land.h, y1 + MARGIN))
    return out


def outside(d: dict, land: Land) -> list[tuple]:
    """싸움터와 복권방 밖을 빈틈없이 덮는 네모들. 나는 유닛이 여기 들어오면 죽는다."""
    x0, y0, x1, y1 = land.rect(zones(d, land)[1])
    keep = [*rings(d, land).values(), (max(0, x0 - 1), max(0, y0 - 1), min(land.w, x1 + 1), min(land.h, y1 + 1))]
    rows = sorted({0, land.h, *(v for k in keep for v in (k[1], k[3]))})
    out = []
    for top, bottom in zip(rows, rows[1:]):
        x = 0
        for l, _, r, _ in sorted(k for k in keep if k[1] <= top and bottom <= k[3]):
            if l > x:
                out.append((x, top, l, bottom))
            x = max(x, r)
        if x < land.w:
            out.append((x, top, land.w, bottom))
    joined = []                                 # 위아래로 폭이 같은 것은 하나로
    for l, t, r, b in out:
        same = next((i for i, k in enumerate(joined) if k[0] == l and k[2] == r and k[3] == t), None)
        if same is None:
            joined.append((l, t, r, b))
        else:
            joined[same] = (l, joined[same][1], r, b)
    return joined


def lights(box) -> list[tuple[int, int]]:
    """네모를 빈틈없이 밝히는 Map Revealer 자리. 안 가 본 곳은 검게 시작한다. 시야가 10칸이라 13칸 넘게 띄우면 그 사이가 어둡다."""
    def row(a, b):
        n = max(1, math.ceil((b - a) / 13))
        return [int(a + (b - a) * (i + .5) / n) for i in range(n)]
    return [(x, y) for y in row(box[1], box[3]) for x in row(box[0], box[2])]


def creep(d: dict, land: Land) -> list[tuple[int, int]]:
    """드론이 나오는 맵에서 싸움터마다 크립을 깔아 줄 중립 콜로니(2x2)의 가운데. 내 자리 가까이에서 크립이 넓게 깔리는 곳을 고른다."""
    if plan.COLONY not in plan.made(d):
        return []
    out = []
    for a in d["places"]["arenas"]:
        (sx, sy), part, foes = a["start"], land.at(*a["start"]), list(a["foes"].values())
        fits = [(x, y) for x in range(int(sx) - 10, int(sx) + 11) for y in range(int(sy) - 8, int(sy) + 9)
                if 4.5 <= max(abs(x - sx), abs(y - sy)) and 2 <= x < land.w - 2 and 2 <= y < land.h - 2
                and len({land.level[j][i] for i in (x - 1, x) for j in (y - 1, y)}) == 1 and land.level[y][x] != "x"
                and all(land.at(i + .5, j + .5) == part for i in range(x - 2, x + 2) for j in range(y - 2, y + 2))]
        ring = [(i, j) for i in range(-5, 5) for j in range(-4, 4) if ((i + .5) / 5) ** 2 + ((j + .5) / 3.7) ** 2 <= 1]      # 콜로니 하나가 까는 크립
        wide = lambda p: sum(0 <= p[0] + i < land.w and 0 <= p[1] + j < land.h and land.level[p[1] + j][p[0] + i] == land.level[p[1]][p[0]]
                             and land.at(p[0] + i + .5, p[1] + j + .5) == part for i, j in ring)
        if fits:
            out.append(max(fits, key=lambda p: (min(wide(p), .9 * len(ring)), min(math.dist(p, f) for f in foes) - 2 * math.dist(p, (sx, sy)), p)))
    return out


def problems(d: dict, land: Land) -> tuple[list[str], list[str]]:
    """(지형과 자리가 놀이를 깨는 곳, 알릴 것)."""
    bad, told, pl, n, names = [], [], d["places"], d["players"], plan.boxes(d)
    parts, room = zones(d, land)
    if not room:
        return [f"places.home {pl['home']}: 걸을 수 없는 곳입니다. 자리를 옮기거나 그 아래 지형을 넓히세요"], []
    need = [("home", room, .9), ("ready", room, .9), ("scratch", room, .95), ("go", room, .95), ("odds", room, .95)]
    need += [(f"trade {i}", room, .95) for i in range(1, len(pl.get("trades", ())) + 1)] + ([("shop", room, .95)] if "shop" in pl else [])
    for k, (a, part) in enumerate(zip(pl["arenas"], parts), 1):
        who = f"places.arenas {a['name']}"
        if not part:
            bad.append(f"{who}: start {a['start']} 는 걸을 수 없는 곳입니다")
            continue
        if part in parts[:k - 1]:
            bad.append(f"{who}: 앞의 싸움터와 걸어서 이어집니다. 사이를 막거나 하나로 합치세요")
        need.append((f"start {k}", part, .85))
        steps = land.flood((int(a["start"][0] * 4), int(a["start"][1] * 4)))
        for j, (name, at) in enumerate(a["foes"].items(), 1):
            far = steps.get((int(at[0] * 4), int(at[1] * 4)), 0) / 4
            if land.at(*at) != part:
                bad.append(f"{who}: {name} {at} 에서 start 로 걸어올 수 없습니다")
                continue
            need.append((f"foe {k}-{j}", part, .75))
            if max(abs(at[0] - a["start"][0]), abs(at[1] - a["start"][1])) < 12:
                bad.append(f"{who}: {name} 이 start 에서 12칸도 안 떨어져 있습니다. 준비하는 자리와 겹칩니다")
            elif far > 130:
                told.append(f"{who}: {name} 에서 start 까지 {far:.0f}칸입니다. 단계마다 기다리는 시간이 깁니다")
        if land.size(part) < 160 + 30 * (n if d["rules"]["fight"] == "together" else 1):
            bad.append(f"{who}: 싸움터가 {land.size(part):.0f}칸뿐이라 유닛이 다 못 나옵니다")
    if bad:
        return bad, told
    for key, part, least in need:
        if land.share(names[key], part) < least:
            bad.append(f"places.{key}: 트인 바닥에 다 들어가지 않습니다")
    if plan.works(d):                           # 포토 캐논은 건물을 지을 수 있는 바닥에만 선다
        for a in pl["arenas"]:
            x, y = map(int, a["start"])
            near = [land.level[j][i] != "x" for j in range(max(0, y - 7), min(land.h, y + 8)) for i in range(max(0, x - 9), min(land.w, x + 10)) if land.at(i + .5, j + .5)]
            if sum(near) < 60:
                bad.append(f"places.arenas {a['name']}: start 둘레에 건물을 지을 수 있는 바닥이 {sum(near)}칸뿐이라 일꾼({', '.join(plan.called(d, w) for w in plan.works(d))})이 나와도 쓸모가 없습니다")
        for k, ring in rings(d, land).items():
            if "Protoss Pylon" in plan.buildings(d) and any(ring[0] < x < ring[2] and ring[1] < y < ring[3] for p in range(min(n, len(pl["yards"]))) for b, x, y in plan.yard(d, p) if b == "Protoss Pylon"):
                bad.append(f"places.yards: 마당의 파일런이 {k} 네모 안입니다. 단계가 바뀔 때 함께 치워집니다")
        if plan.COLONY in plan.made(d) and len(creep(d, land)) < len(pl["arenas"]):
            bad.append("places.arenas: 드론이 콜로니를 지을 크립을 깔 자리(2x2, 건물을 지을 수 있는 바닥)가 start 에서 5~10칸 사이에 없습니다. 바닥을 넓히거나 일꾼을 바꾸세요")
    beacons = {k: pl[k] for k in plan.BEACONS} | {f"trades {i}": at for i, at in enumerate(pl.get("trades", ()), 1)} | ({"shop": pl["shop"]} if "shop" in pl else {})
    if abs(pl["home"][0] - pl["scratch"][0]) > 16 or abs(pl["home"][1] - pl["scratch"][1]) > 8:
        bad.append("places.scratch: 시작할 때 복권(home)과 긁는 비콘이 한 화면에 안 들어옵니다. 가로 16칸, 세로 8칸 안에 두세요")
    for i, (k, at) in enumerate(beacons.items()):
        for born in ("home", "ready"):
            if math.dist(at, pl[born]) < 5 and (born, k) != ("ready", "go") or math.dist(at, pl[born]) < 3.5:
                bad.append(f"places.{k}: {born} 에 붙어 있어 새로 나온 유닛이 저절로 비콘을 밟습니다. 5칸 넘게 띄우세요")
        for other, there in list(beacons.items())[:i]:
            if abs(at[0] - there[0]) < 5 and abs(at[1] - there[1]) < 4:
                bad.append(f"places.{k}, {other}: 비콘이 붙어 있어 엉뚱한 것을 밟습니다. 가로 5칸이나 세로 4칸을 띄우세요")
        for j, a in enumerate(pl["arenas"], 1):     # 복권방이 싸움터 안이면 싸우는 유닛이 비콘 위에 나온다
            if math.dist(at, a["start"]) < 6:
                bad.append(f"places.{k}: 싸움터의 start 에 붙어 있습니다. 6칸 넘게 띄우세요")
    if any(land.at(x, y) != room for x, y in plan.signs(d)):
        bad.append("places.trades: 비콘 위쪽에 견본 복권이 설 자리가 없습니다. 위로 3칸을 비우세요")
    if "shop" in pl and land.at(pl["shop"][0], pl["shop"][1] - 2.5) != room:
        bad.append("places.shop: 비콘 위쪽에 값을 보여 줄 미네랄이 놓일 자리가 없습니다. 위로 3칸을 비우세요")
    if land.size(room) < 90 + 12 * n:
        bad.append(f"복권방이 {land.size(room):.0f}칸입니다. {90 + 12 * n}칸은 있어야 복권이 끼지 않습니다")
    if plan.buildings(d):
        if len(pl["yards"]) != n:
            bad.append(f"places.yards: {n}곳이어야 합니다 (지금 {len(pl['yards'])}곳)")
        taken = []
        for p in range(min(n, len(pl["yards"]))):
            for b, cx, cy in plan.yard(d, p):
                w, h = plan.FEET[b]
                box = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
                under = {land.level[j][i] if 0 <= j < land.h and 0 <= i < land.w else "x"
                         for j in range(int(box[1]), int(box[3])) for i in range(int(box[0]), int(box[2]))}
                if under != {min(under)} or "x" in under:
                    bad.append(f"places.yards {p + 1}번: {b} 자리 ({cx:g}, {cy:g}) 에 건물을 지을 수 없습니다. 고른 바닥으로 옮기세요")
                if land.at(cx, cy) in parts:
                    bad.append(f"places.yards {p + 1}번: 싸움터 안입니다")
                if any(box[0] < q[2] and q[0] < box[2] and box[1] < q[3] and q[1] < box[3] for q in taken):
                    bad.append(f"places.yards {p + 1}번: {b} 이 다른 건물과 겹칩니다")
                taken.append(box)
    for i, (unit, x, y) in enumerate(pl.get("shows", []), 1):
        if unit not in fight.dat():
            bad.append(f"places.shows {i}번: 모르는 유닛입니다: {unit}")
        elif any(b[0] - .5 <= x <= b[2] + .5 and b[1] - .5 <= y <= b[3] + .5 for b in (names[k] for k in ("home", "ready", "scratch", "go", "odds"))):
            bad.append(f"places.shows {i}번: {unit} 이 비콘이나 복권이 나오는 자리를 막습니다")
    floor = {k: v for k, v in land.tiles.items() if k}
    total = sum(floor.values()) or 1
    kinds = [k for k, v in floor.items() if v >= total * .02]
    if len(kinds) < 3 or max(floor.values()) > total * .75:
        told.append(f"map: 바닥이 {len(kinds)}가지이고 한 가지가 {max(floor.values()) / total:.0%} 입니다. 벌판으로 보이지 않는지 그림으로 확인하세요")
    if len(d["map"].get("doodads", [])) < land.w * land.h // 300:
        told.append(f"map.doodads 가 {len(d['map'].get('doodads', []))}개입니다. 허전하면 `land.py --doodads {land.w * land.h // 230}` 로 뽑으세요")
    if room in parts:
        told.append("복권방이 싸움터 안에 있습니다. 복권은 무적이라 안 죽지만, 싸우면서 긁게 됩니다")
    return bad, told


def sketch(d: dict, land: Land) -> str:
    """구역을 글자로 그린 지도. 한 글자가 한 타일이다(가로 128 부터는 두 타일)."""
    parts, room = zones(d, land)
    step, marks = 2 if land.w >= 128 else 1, {}
    for p in range(min(d["players"], len(d["places"].get("yards", ())))):
        for b, cx, cy in plan.yard(d, p):
            w, h = plan.FEET[b]
            marks.update({(i, j): "U" for i in range(int(cx - w / 2), int(cx + w / 2)) for j in range(int(cy - h / 2), int(cy + h / 2))})
    pl = d["places"]
    marks.update({(int(x), int(y)): c for c, x, y in [*(("S", *a["start"]) for a in pl["arenas"]), *(("E", *at) for a in pl["arenas"] for at in a["foes"].values()), ("H", *pl["home"]), ("R", *pl["ready"]),
                  ("B", *pl["scratch"]), ("G", *pl["go"]), ("O", *pl["odds"]), *((str(i), *at) for i, at in enumerate(pl.get("trades", ()), 1)), *([("M", *pl["shop"])] if "shop" in pl else [])]})
    out = ["# 싸움터  $ 복권방  . 그 밖의 걷는 땅  빈칸 못 걷는 곳",
           "S 사람 자리  E 적 자리  H home  R ready  B 긁는 곳  G 시작  O 확률  1~3 보너스  M 복권 가게  U 마당의 건물",
           "    " + "".join(f"{x:<10d}" for x in range(0, land.w, 10 * step))]
    for y in range(0, land.h, step):
        row = ""
        for x in range(0, land.w, step):
            got = next((marks[i, j] for j in range(y, y + step) for i in range(x, x + step) if (i, j) in marks), None)
            part = land.at(x + step / 2, y + step / 2)
            row += got or (" " if not part else "$" if part == room else "#" if part in parts else ".")
        out.append(f"{y:3d} {row}".rstrip())
    return "\n".join(out)


def suggest(d: dict, count: int, seed: int) -> list:
    """놀이에 쓰지 않는 땅에서 놓을 수 있는 두대드 자리를 고른다."""
    bare = {**d, "map": {**d["map"], "doodads": []}}
    with tempfile.TemporaryDirectory() as tmp:
        cli = lay(bare, os.path.join(tmp, "land.scx"))
        land = Land(*measure(bare, cli))
        parts, room = zones(d, land)
        play = {*parts, room} - {0}
        busy = [(x - 2.5, y - 2, x + 2.5, y + 2) for p in range(min(d["players"], len(d["places"].get("yards", ())))) for _, x, y in plan.yard(d, p)]
        names, rows = scmap.group_terrain_name(plan.TILESETS.index(d["map"]["tileset"])), cli.tiles()
        out, rng, kinds = [], random.Random(seed), collections.defaultdict(list)
        for k in cli.doodad_catalogue():
            kinds[k["kind"]].append(k)
        for _ in range(count * 400):
            if len(out) >= count:
                break
            x, y = rng.randrange(1, land.w - 1), rng.randrange(1, land.h - 1)
            here = names.get(rows[y][x] >> 4, "")
            if not kinds.get(here):
                continue
            k = rng.choice(kinds[here])         # 두대드 갈래 이름이 바닥 지형 이름과 같다
            if x + k["w"] >= land.w or y + k["h"] >= land.h or any(
                    names.get(rows[b][a] >> 4) != here for a in range(x, x + k["w"]) for b in range(y, y + k["h"])):
                continue
            box = (x - .5, y - .5, x + k["w"] + .5, y + k["h"] + .5)
            if any(land.at(a / 2, b / 2) in play for a in range(int(box[0] * 2), int(box[2] * 2) + 1) for b in range(int(box[1] * 2), int(box[3] * 2) + 1)):
                continue
            if any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in busy):
                continue
            if cli.doodad_fits(k["id"], *scmap.doodad_anchor(x, y, k["w"], k["h"])):
                out.append([k["id"], x * 32 + k["w"] * 16, y * 32 + k["h"] * 16])
                busy.append((box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--design", required=True)
    ap.add_argument("--show", action="store_true", help="구역을 글자 지도로 보여 준다")
    ap.add_argument("--map", metavar="지형.scx", help="검사에 걸려도 지형만 담은 맵을 남긴다")
    ap.add_argument("--doodads", type=int, metavar="개수", help="놀이에 쓰지 않는 땅에 놓을 두대드를 골라 설계에 적는다")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    d = plan.load(a.design)
    if a.map:
        lay(d, a.map)
        print(f"{a.map}: 지형만 있는 맵입니다. 놀 수 없습니다")
    if a.doodads:
        found = suggest(d, a.doodads, a.seed)
        plan.write(a.design, lambda x: x["map"].update(doodads=found))
        print(f"두대드 {len(found)}개를 {a.design} 에 적었습니다")
        d = plan.load(a.design)
    land = survey(d)
    if a.show:
        print(sketch(d, land))
    bad, told = problems(d, land)
    if not bad:
        for a_, got, part in zip(d["places"]["arenas"], fields(d, land).values(), zones(d, land)[0]):
            print(f"{a_['name']}: {land.size(part):.0f}칸, 폭 {got['wide']:.0f}, 적까지 " + ", ".join(f"{k} {v:.0f}칸" for k, v in got["apart"].items()))
        print(f"복권방 {land.size(zones(d, land)[1]):.0f}칸. 한 사람의 건물 {len(plan.buildings(d))}채: {', '.join(plan.buildings(d)) or '없음'}")
    print("\n".join(f"  - {b}" for b in bad) or "지형 검사 통과")
    print("\n".join(f"  알림: {w}" for w in told))
    return int(bool(bad))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (CliError, plan.Rejected) as e:
        sys.exit(f"실패: {e}")
