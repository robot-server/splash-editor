"""설계의 도형으로 지형을 칠하고, 이어질 곳이 이어지고 막힐 곳이 막혔는지 잰다.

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
           for i, op in enumerate(d["map"]["paint"], 1) if op.get("shape") not in SHAPES or any(k not in op for k in ("terrain", *SHAPES[op["shape"]]))]
    if bad:
        raise plan.Rejected({"map": bad})
    cli = scmap.new_map(path, *d["map"]["size"], plan.TILESETS.index(d["map"]["tileset"]), terrain=d["map"]["ground"], melee=False)
    paint(d, cli)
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


def zones(d: dict, land: Land) -> tuple[int, int]:
    """(싸움터, 복권방) 덩어리 번호."""
    return land.at(*d["places"]["foe"]), land.at(*d["places"]["home"])


def field(d: dict, land: Land) -> dict:
    """싸움 어림에 쓰는 싸움터의 길이와 폭(타일)."""
    part = zones(d, land)[0]
    a, b = ((int(p[0] * 4), int(p[1] * 4)) for p in (d["places"]["start"], d["places"]["foe"]))
    far = land.flood(b).get(a, 0) / 4
    straight = math.dist(d["places"]["start"], d["places"]["foe"])
    length = max(straight, far * .8)            # 네 방향으로만 센 걸음이라 비스듬한 길은 길게 나온다
    return {"apart": length, "wide": min(28., land.size(part) / (length + 8))}


def outside(d: dict, land: Land) -> list[tuple]:
    """싸움터와 복권방 밖을 빈틈없이 덮는 네모들. 나는 유닛이 여기 들어오면 죽는다."""
    keep = []
    for part, m in zip(zones(d, land), (MARGIN, 1)):
        x0, y0, x1, y1 = land.rect(part)
        keep.append((max(0, x0 - m), max(0, y0 - m), min(land.w, x1 + m), min(land.h, y1 + m)))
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


def problems(d: dict, land: Land):
    """지형과 자리가 놀이를 깨는 곳."""
    pl, n, names = d["places"], d["players"], plan.boxes(d)
    ring, room = zones(d, land)
    for key, part in (("foe", ring), ("home", room)):
        if not part:
            yield f"places.{key} {pl[key]}: 걸을 수 없는 곳입니다. 자리를 옮기거나 그 아래 지형을 넓히세요"
    if not (ring and room):
        return
    if ring == room:
        yield "map.paint: 싸움터와 복권방이 걸어서 이어집니다. 둘 사이를 물·빈 곳·절벽으로 끊으세요 (--show 로 볼 수 있습니다)"
        return
    if land.at(*pl["start"]) != ring:
        yield f"places.start {pl['start']}: 적이 나오는 곳에서 걸어올 수 없습니다"
        return
    size = field(d, land)
    if not 28 <= size["apart"] <= 90:
        yield f"places: start 에서 foe 까지 {size['apart']:.0f}칸입니다. 28~90칸으로 두세요. 짧으면 준비할 틈이 없고, 길면 기다리기만 합니다"
    if not 11 <= size["wide"]:
        yield f"map.paint: 싸움터의 폭이 평균 {size['wide']:.0f}칸입니다. 11칸은 되어야 여럿이 함께 싸우고 옆으로 피할 수 있습니다"
    if land.size(ring) < 420 + 45 * n:
        yield f"map.paint: 싸움터가 {land.size(ring):.0f}칸입니다. {n}명이면 {420 + 45 * n}칸은 있어야 합니다"
    for key, part, least in [("start", ring, .85), ("foe", ring, .85), ("home", room, .9), ("ready", room, .9),
                             ("scratch", room, .95), ("go", room, .95), ("odds", room, .95)] + \
            [(f"trade {i}", room, .95) for i in range(1, len(pl["trades"]) + 1)]:
        if land.share(names[key], part) < least:
            yield f"places.{key.replace(' ', 's ')}: {'싸움터' if part == ring else '복권방'}의 트인 바닥에 다 들어가지 않습니다"
    a, b = names["start"], names["half"]
    if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
        yield "places.half: 사람 자리(start)와 겹칩니다. 적 쪽 절반만 덮으세요"
    near = land.flood((int(pl["foe"][0] * 4), int(pl["foe"][1] * 4)))
    close = [(x / 4, y / 4) for (x, y), k in near.items() if k < .4 * near[int(pl["start"][0] * 4), int(pl["start"][1] * 4)]]
    if sum(b[0] <= x < b[2] and b[1] <= y < b[3] for x, y in close) < .97 * len(close):
        yield "places.half: 적이 나오는 쪽을 다 덮지 않습니다. 준비하는 동안 적 자리에 미리 가서 기다릴 수 있습니다"
    spots = {"scratch": pl["scratch"], "go": pl["go"], "odds": pl["odds"], **{f"trades {i}": at for i, at in enumerate(pl["trades"], 1)}}
    if abs(pl["home"][0] - pl["scratch"][0]) > 16 or abs(pl["home"][1] - pl["scratch"][1]) > 8:
        yield "places.scratch: 시작할 때 복권(home)과 긁는 비콘이 한 화면에 안 들어옵니다. 가로 16칸, 세로 8칸 안에 두세요"
    for i, (k, at) in enumerate(spots.items()):
        for born in ("home", "ready"):
            if math.dist(at, pl[born]) < 5 and (born, k) != ("ready", "go") or math.dist(at, pl[born]) < 3.5:
                yield f"places.{k}: {born} 에 붙어 있어 새로 나온 유닛이 저절로 비콘을 밟습니다. 5칸 넘게 띄우세요"
        for other, there in list(spots.items())[:i]:
            if abs(at[0] - there[0]) < 5 and abs(at[1] - there[1]) < 4:
                yield f"places.{k}, {other}: 비콘이 붙어 있어 엉뚱한 것을 밟습니다. 가로 5칸이나 세로 4칸을 띄우세요"
    if any(land.at(x, y) != room for x, y in plan.signs(d)):
        yield "places.trades: 비콘 위쪽에 견본 복권이 설 자리가 없습니다. 위로 3칸을 비우세요"
    if land.size(room) < 90 + 12 * n:
        yield f"map.paint: 복권방이 {land.size(room):.0f}칸입니다. {90 + 12 * n}칸은 있어야 복권이 끼지 않습니다"
    x, y = land.rect(ring), land.rect(room)
    gap = max(x[0] - y[2], y[0] - x[2], x[1] - y[3], y[1] - x[3])
    if gap < MARGIN + 5:
        yield f"map.paint: 싸움터와 복권방을 덮는 네모가 {gap}칸 떨어져 있습니다. {MARGIN + 5}칸은 띄워야 나는 유닛이 복권방으로 넘어가지 못합니다"
    if len(pl["yards"]) != n:
        yield f"places.yards: {n}곳이어야 합니다 (지금 {len(pl['yards'])}곳)"
    taken = []
    for p in range(min(n, len(pl["yards"]))):
        for b, cx, cy in plan.yard(d, p):
            w, h = plan.FEET[b]
            box = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
            under = {land.level[j][i] if 0 <= j < land.h and 0 <= i < land.w else "x"
                     for j in range(int(box[1]), int(box[3])) for i in range(int(box[0]), int(box[2]))}
            if under != {min(under)} or "x" in under:
                yield f"places.yards {p + 1}번: {b} 자리 ({cx:g}, {cy:g}) 에 건물을 지을 수 없습니다. 고른 바닥으로 옮기세요"
            if land.at(cx, cy) in (ring, room):
                yield f"places.yards {p + 1}번: 싸움터나 복권방 안입니다"
            if any(box[0] < q[2] and q[0] < box[2] and box[1] < q[3] and q[1] < box[3] for q in taken):
                yield f"places.yards {p + 1}번: {b} 이 다른 건물과 겹칩니다"
            taken.append(box)
    for i, (unit, x, y) in enumerate(pl.get("shows", []), 1):
        if unit not in fight.dat():
            yield f"places.shows {i}번: 모르는 유닛입니다: {unit}"
        elif any(b[0] - .5 <= x <= b[2] + .5 and b[1] - .5 <= y <= b[3] + .5 for b in (names[k] for k in names if k not in ("start", "foe", "half"))):
            yield f"places.shows {i}번: {unit} 이 비콘이나 복권이 나오는 자리를 막습니다"
    total = sum(land.tiles.values())
    kinds = [k for k, v in land.tiles.items() if v >= total * .02]
    if len(kinds) < 3 or max(land.tiles.values()) > total * .7:
        yield f"map.paint: 지형이 {len(kinds)}가지이고 한 가지가 {max(land.tiles.values()) / total:.0%} 입니다. 세 가지 이상, 70% 아래로 하세요"
    if not d["map"].get("wobble", [0])[0] and all(op["shape"] != "ellipse" for op in d["map"]["paint"]):
        yield "map: 테두리가 자로 그은 네모뿐입니다. wobble 을 주거나 둥근 도형을 섞으세요"
    if len(d["map"].get("doodads", [])) < land.w * land.h // 300:
        yield f"map.doodads: {land.w * land.h // 300}개는 있어야 벌판으로 보이지 않습니다. `land.py --doodads` 로 뽑으세요"


def sketch(d: dict, land: Land) -> str:
    """구역을 글자로 그린 지도. 한 글자가 한 타일이다(가로 128 부터는 두 타일)."""
    ring, room = zones(d, land)
    step, marks = 2 if land.w >= 128 else 1, {}
    for p in range(min(d["players"], len(d["places"]["yards"]))):
        for b, cx, cy in plan.yard(d, p):
            w, h = plan.FEET[b]
            marks.update({(i, j): "U" for i in range(int(cx - w / 2), int(cx + w / 2)) for j in range(int(cy - h / 2), int(cy + h / 2))})
    pl = d["places"]
    marks.update({(int(x), int(y)): c for c, x, y in [("S", *pl["start"]), ("E", *pl["foe"]), ("H", *pl["home"]), ("R", *pl["ready"]),
                  ("B", *pl["scratch"]), ("G", *pl["go"]), ("O", *pl["odds"]), *((str(i), *at) for i, at in enumerate(pl["trades"], 1))]})
    out = ["# 싸움터  $ 복권방  . 그 밖의 걷는 땅  빈칸 못 걷는 곳",
           "S 사람 자리  E 적 자리  H home  R ready  B 긁는 곳  G 시작  O 확률  1~3 보너스  U 업그레이드 건물",
           "    " + "".join(f"{x:<10d}" for x in range(0, land.w, 10 * step))]
    for y in range(0, land.h, step):
        row = ""
        for x in range(0, land.w, step):
            got = next((marks[i, j] for j in range(y, y + step) for i in range(x, x + step) if (i, j) in marks), None)
            part = land.at(x + step / 2, y + step / 2)
            row += got or (" " if not part else "#" if part == ring else "$" if part == room else ".")
        out.append(f"{y:3d} {row}".rstrip())
    return "\n".join(out)


def suggest(d: dict, count: int, seed: int) -> list:
    """놀이에 쓰지 않는 땅에서 놓을 수 있는 두대드 자리를 고른다."""
    bare = {**d, "map": {**d["map"], "doodads": []}}
    with tempfile.TemporaryDirectory() as tmp:
        cli = lay(bare, os.path.join(tmp, "land.scx"))
        land = Land(*measure(bare, cli))
        play = set(zones(d, land)) - {0}
        busy = [(x - 2.5, y - 2, x + 2.5, y + 2) for p in range(min(d["players"], len(d["places"]["yards"]))) for _, x, y in plan.yard(d, p)]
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
    bad = list(problems(d, land))
    if all(zones(d, land)) and land.at(*d["places"]["start"]) == zones(d, land)[0]:
        size = field(d, land)
        print(f"싸움터 {land.size(zones(d, land)[0]):.0f}칸 (길이 {size['apart']:.0f}, 폭 {size['wide']:.0f}), 복권방 {land.size(zones(d, land)[1]):.0f}칸. 한 사람의 건물 {len(plan.buildings(d))}채: {', '.join(plan.buildings(d))}")
    print("\n".join(f"  - {b}" for b in bad) or "지형 검사 통과")
    return int(bool(bad))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (CliError, plan.Rejected) as e:
        sys.exit(f"실패: {e}")
