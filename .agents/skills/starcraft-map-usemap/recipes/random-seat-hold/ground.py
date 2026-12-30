"""지형 함수와 지형 검사. 설계의 지형 파일은 여기 있는 붓만 써서 그린다. 쓰는 법은 NOTES.md 의 '지형'.

모양 함수는 (x, y) 타일에서 가장자리까지 남은 거리를 돌려주는 함수를 만든다. 안쪽이면 양수다.
"""
import collections
import importlib.util
import math
import os
import random
import tempfile

import plan as P
from plan import RecipeError
import scmap


def wave(seed):
    """가장자리를 흔드는 잔물결. -1~1."""
    rng = random.Random(seed)
    rows = [(rng.uniform(.12, .45), rng.uniform(.12, .45), rng.uniform(0, 6.3)) for _ in range(5)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in rows) / 3


class Ground:
    """지형 파일의 draw(g) 가 받는 붓."""

    def __init__(self, design):
        self.d, self.w, self.h, self.seed = design, design.w, design.h, design.map.get("seed", 1)
        self.place, self.halls, self.seats, self.width = design.place, design.halls, design.seats, design.place["width"]
        self.floors = P.FLOORS[design.map["tileset"]]
        self.layers, self.n, self.trim = [], 0, {}

    def _wave(self):
        self.n += 1
        return wave(self.seed * 101 + self.n)

    # --- 모양 ---

    def road(self, line, width, rough=.8):
        """꺾은선을 따라가는 길. width 는 너비(점마다 다르면 목록), rough 는 가장자리 흔들림."""
        w = self._wave()
        wide = width if isinstance(width, (list, tuple)) else [width] * len(line)

        def f(x, y):
            best = -1e9
            for (ax, ay), (bx, by), wa, wb in zip(line, line[1:], wide, wide[1:]):
                dx, dy = bx - ax, by - ay
                t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / ((dx * dx + dy * dy) or 1)))
                best = max(best, (wa + (wb - wa) * t) / 2 - math.hypot(x - ax - t * dx, y - ay - t * dy))
            return best + rough * w(x, y)
        return f

    def blob(self, at, rx, ry=None, rough=.8):
        """둥근 땅. 호수, 광장, 적이 나오는 곳에 쓴다."""
        w, ry = self._wave(), ry or rx
        return lambda x, y: (1 - math.hypot((x - at[0]) / rx, (y - at[1]) / ry)) * min(rx, ry) + rough * w(x, y)

    def room(self, box, rough=.5):
        """모서리가 둥근 방. box 는 [왼쪽, 위, 오른쪽, 아래]."""
        w, (cx, cy) = self._wave(), ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        rx, ry = (box[2] - box[0]) / 2, (box[3] - box[1]) / 2
        return lambda x, y: (1 - (abs((x - cx) / rx) ** 4 + abs((y - cy) / ry) ** 4) ** .25) * min(rx, ry) + rough * w(x, y)

    def join(self, *shapes):
        """모두 합친 모양."""
        return lambda x, y: max(f(x, y) for f in shapes)

    def grow(self, shape, by):
        """by 타일만큼 넓힌다. 음수면 좁힌다."""
        return lambda x, y: shape(x, y) + by

    def outside(self, shape, gap):
        """모양에서 gap 타일 넘게 떨어진 바깥 전부."""
        return lambda x, y: -shape(x, y) - gap

    def both(self, *shapes):
        """모두 겹치는 곳."""
        return lambda x, y: min(f(x, y) for f in shapes)

    def patches(self, shape, much=.35, inset=1.5):
        """모양 안쪽에 얼룩을 뿌린다. much 가 클수록 넓다(0~1)."""
        w = self._wave()
        return lambda x, y: min(shape(x, y) - inset, (w(x, y) - 1 + 2 * much) * 3)

    # --- 칠하기 ---

    def paint(self, floor, shape):
        """바닥을 칠한다. 뒤에 칠한 것이 앞의 것을 덮는다."""
        if floor not in self.floors:
            raise RecipeError(f"[지형] {self.d.map['terrain']}: '{floor}' 는 이 타일셋에 없는 바닥입니다. 쓸 수 있는 바닥: {', '.join(self.floors)}")
        cells = [(x, y) for y in range(self.h) for x in range(0, self.w, 2) if (x // 2 + y) % 2 == 0 and shape(x, y) > 0]
        self.layers.append((floor, cells))

    def decorate(self, count, near=None):
        """막힌 땅에 놓을 장식 수. near 를 주면 그 모양 근처에만 놓는다."""
        self.trim = {"count": count, "near": near}


def load_terrain(design):
    path = os.path.join(design.folder, os.path.basename(design.map["terrain"]))
    if not os.path.isfile(path):
        raise RecipeError(f"[지형] map.terrain: 파일이 없습니다: {path}")
    spec = importlib.util.spec_from_file_location("seat_terrain", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "draw"):
        raise RecipeError(f"[지형] {design.map['terrain']}: draw(g) 함수가 없습니다")
    return module


def build(design, path, install):
    """지형만 있는 맵을 만든다. (cli, 놓은 장식 수) 를 돌려준다."""
    if design.map["base"] not in P.FLOORS[design.map["tileset"]]:
        raise RecipeError(f"[지형] map.base: '{design.map['base']}' 는 이 타일셋에 없습니다. 쓸 수 있는 바닥: {', '.join(P.FLOORS[design.map['tileset']])}")
    g = Ground(design)
    load_terrain(design).draw(g)
    cli = scmap.new_map(path, design.w, design.h, design.tileset, design.map["base"], melee=False, install=install)
    types = cli.terrain_types()
    cli.isom_batch([(x, y, types[floor], 1) for floor, cells in g.layers for x, y in cells])
    scmap.scatter_tile_variants(cli, design.tileset, random.Random(g.seed + 3), .5)
    return cli, dress(cli, design, g)


def dress(cli, design, g):
    """장식(두대드)을 놓는다. 걷는 길과 방에는 걸을 수 있는 작은 것만 드물게 놓는다."""
    rng, ts = random.Random(g.seed + 9), design.tileset
    kinds, walk = scmap.group_terrain_name(ts), scmap.doodad_walk_table(ts)
    grid, pool, floors = cli.tiles(0, 0, design.w, design.h), {}, g.floors
    for d in cli.doodad_catalogue():
        if d["w"] * d["h"] <= 30:
            pool.setdefault(d["kind"], []).append((d, bool(walk.get(d["id"], {}).get("walk"))))
    open_cells = reach_cells(cli, design)
    used = {(int(x) + a, int(y) + b) for _n, x, y, r in fixtures(design) for a in range(-int(r) - 2, int(r) + 3) for b in range(-int(r) - 2, int(r) + 3)}
    rows, want, near = [], g.trim.get("count", 80), g.trim.get("near")
    for _ in range(want * 80):
        if len(rows) >= want:
            break
        x, y = rng.randrange(1, design.w - 7), rng.randrange(1, design.h - 7)
        kind = kinds.get(grid[y][x] >> 4)
        if kind not in pool or near and near(x, y) < 0:
            continue
        d, walks = rng.choice(pool[kind])
        cells = {(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])}
        inside = bool(cells & open_cells)
        if inside and (not walks or rng.random() > .25) or not floors.get(kind, [1])[0] and rng.random() > .5:
            continue
        if cells & used or any(a >= design.w or b >= design.h or kinds.get(grid[b][a] >> 4) != kind for a, b in cells):
            continue
        rows.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 0 1")
        used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
    if rows:
        with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
            f.write(f"splash-objects 1\n{design.w} {design.h}\n" + "\n".join(rows) + "\n")
            f.flush()
            cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
        cli._tile_grid = None
    return len(rows)


def fixtures(design):
    """미리 놓는 것 가운데 걸을 수 있는 땅에 있어야 하는 것: (이름, 타일 x, y, 넓이)."""
    p, out = design.place, []
    out += [("places.core", *design.place["core"], 2)]
    out += [(f"places.walls.{i}", *at, .5) for i, w in enumerate(p["walls"], 1) for at in w["at"]]
    out += [(f"places.host.{k}", *v, 1) for k, v in p["host"].items()] + [(f"places.board.{i}", *v, .5) for i, v in enumerate(p["board"], 1)]
    for i, hall in enumerate(design.halls, 1):
        out += [(f"halls.{i}.start", *hall["start"], .5)] + [(f"halls.{i}.beacons.{j}", *b, 1) for j, b in enumerate(hall["beacons"], 1)]
        out += [(f"halls.{i}.shows.{j}", *b, 1.8) for j, b in enumerate(hall["shows"], 1)]
    return out


def flood(grid, start, stop=None):
    """미니타일(8픽셀) 격자에서 걸어서 닿는 칸."""
    h, w = len(grid), len(grid[0])
    x, y = min(w - 1, int(start[0] * 4)), min(h - 1, int(start[1] * 4))
    if not grid[y][x] or stop and stop(x, y):
        return {}
    far, todo = {(x, y): 0}, collections.deque([(x, y)])
    while todo:
        x, y = todo.popleft()
        n = far[x, y] + 1
        for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= a < w and 0 <= b < h and grid[b][a] and (a, b) not in far and not (stop and stop(a, b)):
                far[a, b] = n
                todo.append((a, b))
    return far


def steady_grid(cli, design):
    """걷기 격자. 지형 도구는 같은 묶음 안의 타일을 돌릴 때마다 다르게 고르고, 절벽과 물가는 그에 따라 걷는 칸이 조금씩 다르다.
    같은 설계가 늘 같은 결과를 내도록 묶음에서 절반 넘게 걷는 칸을 걷는 칸으로 친다. 장식(1024번 묶음부터)은 그 타일 그대로 본다."""
    each, sort = scmap.tileset_tiles(cli, design.tileset), {}
    for tile, props in each.items():
        sort.setdefault(tile >> 4, []).append(props[4])
    usual = {g: sum(1 << b for b in range(16) if sum(m >> b & 1 for m in masks) * 2 > len(masks)) for g, masks in sort.items()}
    grid = [[0] * (design.w * 4) for _ in range(design.h * 4)]
    for y, row in enumerate(cli.tiles(0, 0, design.w, design.h)):
        for x, tile in enumerate(row):
            mask = usual.get(tile >> 4, 0) if tile >> 4 < 1024 else each.get(tile, (0,) * 5)[4]
            for b in range(16):
                if mask >> b & 1:
                    grid[y * 4 + b // 4][x * 4 + b % 4] = 1
    return grid


def reach_cells(cli, design):
    """유닛이 실제로 다니는 타일."""
    grid, out = steady_grid(cli, design), set()
    starts = [design.place["core"], design.place["host"]["start"], design.place["board"][0], middle(design.place["camp"])] + [h["start"] for h in design.halls]
    for at in starts:
        if (int(at[0]), int(at[1])) not in out:
            out |= {(x // 4, y // 4) for x, y in flood(grid, at)}
    return out


def middle(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def check(cli, design, trims, faults):
    """지형의 잘못을 faults 에 모으고, 모의에 쓸 걷기 격자를 돌려준다."""
    grid, p, L = scmap.walk_grid(cli, design.tileset, 0, 0, design.w, design.h), design.place, P.LIMITS
    clear = lambda x, y, r: all(grid[b][a] for a in range(int(x * 4 - r * 4), int(x * 4 + r * 4) + 1) for b in range(int(y * 4 - r * 4), int(y * 4 + r * 4) + 1)
                                if 0 <= b < len(grid) and 0 <= a < len(grid[0]))
    # 이어질 곳
    home = flood(grid, p["core"])
    if not home:
        faults.add("길", "places.core", "라이프 건물 자리가 걸을 수 없는 땅입니다. 지형 파일에서 그 자리까지 길을 칠하세요")
        return grid
    if tuple(int(v * 4) for v in middle(p["gate"])) not in home:
        faults.add("길", "places.lane", f"적이 나오는 곳에서 라이프까지 길이 이어지지 않습니다. 지형 파일({design.map['terrain']})에서 places.lane 을 따라 한 바닥으로 칠하고, 그 위에 물이나 높은 땅을 덧칠하지 않았는지 보세요")
    # 건물은 지을 수 없는 땅에 놓이면 게임이 치워 버릴 수 있다
    each, wide = scmap.tileset_tiles(cli, design.tileset), design.stats[str(design.units["core"]["id"])]
    left, top = round(p["core"][0] - wide["place_w"] / 2), round(p["core"][1] - wide["place_h"] / 2)
    under = cli.tiles(left, top, wide["place_w"], wide["place_h"])
    if not all(each.get(v, (0,) * 5)[2] for row in under for v in row):
        faults.add("좁은 곳", "places.core", "라이프 건물이 지을 수 없는 땅에 걸쳤습니다. 그 아래는 지형 파일에서 '건물은 못 짓는 땅' 이 아닌 바닥으로 칠하세요 (--list-floors)")
    tiles = lambda box: [(x, y) for x in range(int(box[0] * 4), int(box[2] * 4)) for y in range(int(box[1] * 4), int(box[3] * 4))]
    boxes = design.locations()
    for name in ["gate", "camp"] + [f"seat{k}" for k in range(1, design.n + 1)]:
        cells = tiles(boxes[name])
        share = sum(bool(grid[y][x]) for x, y in cells) / max(1, len(cells))
        where = f"places.seats.{name[4:]}" if name.startswith("seat") else f"places.{name}"
        if share < L["seat_open"]:
            faults.add("좁은 곳", where, f"걸을 수 있는 땅이 {share * 100:.0f}%뿐입니다 ({L['seat_open'] * 100:.0f}% 넘게). 네모를 줄이거나 지형을 넓히세요. 좁으면 유닛이 안 나오거나 낍니다")
        if name.startswith("seat") and tuple(int(v * 4) for v in middle(boxes[name])) not in home:
            faults.add("길", where, "길과 이어지지 않았습니다")
    room = lambda name: (boxes[name][2] - boxes[name][0]) * (boxes[name][3] - boxes[name][1])
    big = max(size for st in design.stages for _k, size, _t in st["waves"])
    if room("gate") < big * 1.6:
        faults.add("좁은 곳", "places.gate", f"한 묶음 {big}마리가 나오기에 좁습니다. {big * 1.6:.0f}타일 넘게 넓히세요 (지금 {room('gate'):.0f})")
    most = max(sum(design.group(s).values()) for s in design.sets if design.group(s))
    for name in ["camp"] + [f"seat{k}" for k in range(1, design.n + 1)]:
        if room(name) < most * 2:
            faults.add("좁은 곳", name, f"유닛 {most}마리가 서기에 좁습니다. {most * 2}타일 넘게 넓히세요 (지금 {room(name):.0f})")
    for name, x, y, r in fixtures(design):
        if not clear(x, y, r):
            faults.add("좁은 곳", name, f"걸을 수 없는 땅에 걸쳤습니다 (타일 {x}, {y}). 자리를 옮기거나 지형을 넓히세요")
    # 막힐 곳: 길, 고르는 방들, 방장 방, 자리판, 대기실은 서로 못 건너간다
    parts = {"길": p["core"], "방장 자리": p["host"]["start"], "대기실": middle(p["camp"])}
    parts.update({f"{i}번 방": h["start"] for i, h in enumerate(design.halls, 1)})
    seen = {n: flood(grid, at) for n, at in parts.items()}
    names = list(parts)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if tuple(int(v * 4) for v in parts[b]) in seen[a]:
                faults.add("새는 곳", f"{a}, {b}", "걸어서 건너갈 수 있습니다. 사이에 물이나 높은 땅을 3타일 넘게 두세요. 이어지면 고르는 유닛이 돌아다니거나 부대가 자리를 벗어납니다")
    for i, hall in enumerate(design.halls, 1):
        for j, b in enumerate(hall["beacons"], 1):
            if tuple(int(v * 4) for v in b) not in seen[f"{i}번 방"]:
                faults.add("길", f"halls.{i}.beacons.{j}", "방에서 비콘까지 걸어갈 수 없습니다")
        # 지난 단계의 고르는 유닛은 이 네모로 거둔다
        box, within = boxes[f"room{i}"], lambda c, box=boxes[f"room{i}"]: box[0] - .5 <= c[0] / 4 <= box[2] + .5 and box[1] - .5 <= c[1] / 4 <= box[3] + .5
        if not all(map(within, seen[f"{i}번 방"])):
            faults.add("새는 곳", f"halls.{i}", f"방이 너무 넓습니다. 걸어 다닐 수 있는 땅이 네모 {[round(v, 1) for v in box]} 밖까지 나갑니다. 비콘과 견본에서 10타일 안으로 방을 줄이거나 방장 자리(places.host)를 더 띄우세요")
        if any(box[0] <= x / 4 <= box[2] and box[1] <= y / 4 <= box[3] for x, y in seen["방장 자리"]):
            faults.add("새는 곳", f"places.host, halls.{i}", "방장 자리가 고르는 방에 너무 붙어 있어 방장 유닛까지 거두게 됩니다. 더 띄우세요")
    for k in ("easy", "normal", "hard", "go"):
        if tuple(int(v * 4) for v in p["host"][k]) not in seen["방장 자리"]:
            faults.add("길", f"places.host.{k}", "방장 유닛이 비콘까지 걸어갈 수 없습니다")
    # 되돌리는 띠가 길을 가로막는지
    zones = {n: boxes[n] for n in design.zones()}
    for k in range(1, design.n + 1):
        for side in ("front", "back"):
            z = zones[f"{side}{k}"]
            cut = lambda a, b, z=z: z[0] * 4 <= a < z[2] * 4 and z[1] * 4 <= b < z[3] * 4
            goal = middle(p["gate"]) if side == "front" else p["core"]
            if tuple(int(v * 4) for v in goal) in flood(grid, design.seats[k - 1]["at"], cut):
                faults.add("새는 곳", f"places.seats.{k}", f"자리 {'앞' if side == 'front' else '뒤'}의 되돌리는 띠를 옆으로 돌아갈 수 있습니다. 그 언저리의 길이 places.width({p['width']})보다 넓습니다. 지형을 좁히거나 places.width 를 맞추세요")
    # 전장에서 방까지의 거리
    lane = {(x // 4, y // 4) for x, y in home}
    for n, at in list(parts.items())[1:]:
        near = min((math.hypot(x - at[0], y - at[1]) for x, y in lane), default=99)
        if near < L["far_from_lane"]:
            faults.add("새는 곳", n, f"길에서 {near:.0f}타일입니다. {L['far_from_lane']}타일 넘게 띄우세요. 가까우면 총 쏘는 적이 고르는 유닛을 때립니다")
    # 바닥이 밋밋한지
    kinds, rows = scmap.group_terrain_name(design.tileset), cli.tiles(0, 0, design.w, design.h)
    count = collections.Counter(kinds.get(v >> 4) for r in rows for v in r)
    count.pop(None, None)
    seen_kinds = [k for k, n in count.items() if n >= 40]
    if len(seen_kinds) < L["terrain_kinds"]:
        faults.add("밋밋함", "지형 파일", f"바닥이 {len(seen_kinds)}가지뿐입니다({', '.join(seen_kinds)}). {L['terrain_kinds']}가지 넘게 쓰세요. patches 로 얼룩을, outside 로 물이나 언덕을 더하세요")
    top, n = count.most_common(1)[0]
    if n > design.w * design.h * L["biggest_patch"]:
        faults.add("밋밋함", "지형 파일", f"{top} 이 맵의 {n * 100 // (design.w * design.h)}%입니다. {L['biggest_patch'] * 100:.0f}% 밑으로 줄이세요. 막힌 땅에도 물, 언덕, 다른 바닥을 섞으세요")
    if trims < L["doodads"]:
        faults.add("밋밋함", "지형 파일", f"장식이 {trims}개입니다. {L['doodads']}개 넘게 놓이게 decorate 의 수를 늘리거나 넓은 바닥을 두세요")
    grid = steady_grid(cli, design)
    if design.build:
        design.build.ground(cli, grid, each, faults)
    return grid
