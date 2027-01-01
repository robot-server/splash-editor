"""싸울 자리마다 땅을 그리고, 그린 땅이 놀 수 있는 땅인지 본다. 모양과 자리와 지형 이름은 설계에서 온다. 단위는 타일이다.

자리마다 까는 법이 둘이다. isom 은 지형 붓이라 절벽과 물가가 비스듬히 이어지고, rect 는 타일을 칸마다 네모로 깔아 곧은 벽과 방이 된다.
"""
import math
import random
import tempfile

import scmap
from fight import Land
from plan import Refused

AIR, LINE = 3, 3                          # 판 밖으로 날아도 되는 폭, 그 밖에 두른 라인의 두께
EYE = 12.5                                # 시야 유닛 사이의 간격. 시야가 10칸이라 귀퉁이까지 겹친다
CALM = 8                                  # 벼랑에서 이만큼은 무늬를 안 섞는다. 섞으면 램프가 맞물릴 자리가 없어진다
SHORE = 4                                 # 언덕과 바탕 사이에 남기는 낮은 땅의 폭
EDGE = 2                                  # rect 로 깐 자리의 둘레에 두르는 벽의 두께
# 건물 벽: 앞면 왼쪽·오른쪽, 그 아래 받침 왼쪽·오른쪽 타일 그룹. ../zombie-survival/rooms.py 와 같은 표다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}
GAUGE = {                                 # 가운데 0, 가장자리 1
    "oval": lambda u, v: math.hypot(u, v),
    "round": lambda u, v: (u ** 4 + v ** 4) ** .25,
    "octagon": lambda u, v: max(u, v, (u + v) / 1.45),
    "leaf": lambda u, v: max(u, v + .45 * u * u),
    "hourglass": lambda u, v: max(u, v / (.62 + .38 * u * u)),
    "box": lambda u, v: max(u, v)}


def wobble(seed):
    rng = random.Random(seed)
    waves = [(rng.uniform(.15, .5), rng.uniform(.15, .5), rng.uniform(0, 6.3)) for _ in range(5)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 5


def near(x, y, line):
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0., min(1., ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


class Place:
    """구역 하나. depth 는 가장자리에서 몇 타일 안쪽인지(밖이면 음수)."""

    def __init__(self, name, raw, seed):
        self.name, self.raw, self.box = name, raw, raw["box"]
        self.rect = raw["draw"] == "rect"
        self.wave = (lambda x, y: 0.) if self.rect else wobble(raw.get("seed", seed))
        self.spots = wobble(raw.get("seed", seed))       # 얼룩이 놓일 자리
        self.gaps, self.gates, self.hill = raw.get("gaps", []), raw["foe"], raw.get("hill")

    def rise(self, x, y):
        """벼랑에서 몇 칸 위쪽인지. 양수면 언덕이다. 램프마다 벼랑 하나를 긋고, 모든 벼랑의 위쪽인 곳만 언덕이 된다."""
        return min(-scmap.slope_side(r["down"], *r["at"], x, y) for r in self.hill["ramps"])

    def depth(self, x, y):
        l, t, r, b = self.box
        g = GAUGE[self.raw["shape"]](abs(2 * x - l - r) / (r - l), abs(2 * y - t - b) / (b - t))
        d = (1 - g) * min(r - l, b - t) / 2 - 1 + self.wave(x, y)
        if "wall" in self.raw:
            wall = near(x, y, self.raw["wall"]["line"]) - self.raw["wall"]["width"] / 2 + self.wave(y, x) * .8
            hole = max((g["width"] / 2 - math.dist((x, y), g["at"]) for g in self.gaps), default=-9)
            d = min(d, max(wall, hole))
        for a, b2, c, e in self.raw.get("holes", []):
            u, v = abs(2 * x - a - c + 1) / (c - a), abs(2 * y - b2 - e + 1) / (e - b2)
            d = min(d, ((max(u, v) if self.rect else math.hypot(u, v)) - 1) * min(c - a, e - b2) / 2)
        return d

    def inside(self):
        """길목을 닫았을 때 사람 쪽에 남는 칸."""
        l, t, r, b = self.box
        start = tuple(int(v) for v in self.raw["mine"])
        shut = lambda x, y: self.depth(x, y) <= 0 or near(x, y, self.raw["wall"]["line"]) < self.raw["wall"]["width"] / 2 + .5
        seen, todo = {start}, [start]
        for x, y in todo:
            for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if c not in seen and l <= c[0] <= r and t <= c[1] <= b and not shut(*c):
                    seen.add(c)
                    todo.append(c)
        return seen

    def layers(self):
        l, t, r, b = self.box
        cells = [(x, y) for y in range(t, b + 1) for x in range(l, r + 1)]
        deep = {c: self.depth(*c) for c in cells}
        out = [(self.raw["floor"], {c for c in cells if deep[c] > 0})]
        if self.hill:
            out.append((self.hill["floor"], {c for c in cells if deep[c] > SHORE and self.rise(*c) >= 0}))
            if "top" in self.hill:
                out.append((self.hill["top"], {c for c in cells if deep[c] > SHORE + 3 and self.rise(*c) > CALM and self.spots(c[0] * 1.1, c[1] * 1.1) > -.1}))
        if "inner" in self.raw:
            home = self.inside() if "wall" in self.raw else {c for c in cells if math.dist(c, self.raw["mine"]) < 6 or "guard" in self.raw and math.dist(c, self.raw["guard"]) < 6}
            out.append((self.raw["inner"], {c for c in home if deep.get(c, 0) > 2.2}))
        if "patch" in self.raw:
            taken = out[1][1] if len(out) > 1 and not self.hill else set()
            out.append((self.raw["patch"], {c for c in cells if deep[c] > 3 and (not self.hill or self.rise(*c) < -CALM) and self.spots(c[1] * 1.3, c[0] * 1.3) > .16 and not any(
                abs(c[0] - a) < 4 and abs(c[1] - q) < 3 for a, q in taken)}))
        return out

    def lines(self):
        """라인 넷. 판 둘레를 두르고, 여기 들어온 사람 유닛은 죽는다."""
        l, t, r, b = self.box[0] - AIR, self.box[1] - AIR, self.box[2] + AIR, self.box[3] + AIR
        return [(l - LINE, t - LINE, r + LINE, t), (l - LINE, b, r + LINE, b + LINE), (l - LINE, t, l, b), (r, t, r + LINE, b)]

    def eyes(self):
        """자리를 귀퉁이까지 밝히는 시야 유닛의 자리."""
        l, t, r, b = self.box
        nx, ny = math.ceil((r - l) / EYE), math.ceil((b - t) / EYE)
        return [(l + (r - l) * (i + .5) / nx, t + (b - t) * (j + .5) / ny) for i in range(nx) for j in range(ny)]


def places(plan):
    seed = plan.raw["map"].get("seed", 1)
    return {n: Place(n, p, seed + 50 * i) for i, (n, p) in enumerate(plan.places.items())}


def locations(plan):
    """이름 → [왼쪽, 위, 오른쪽, 아래] 타일."""
    out = {}
    for name, p in places(plan).items():
        l, t, r, b = p.box
        out[name] = (l - AIR, t - AIR, r + AIR, b + AIR)
        for side, (x, y) in [("mine", p.raw["mine"]), *((f"foe {k}", at) for k, at in p.gates.items()), *([("guard", p.raw["guard"])] if "guard" in p.raw else [])]:
            out[f"{name} {side}"] = (x - 2.5, y - 2.5, x + 2.5, y + 2.5)
        for i, (x, y) in enumerate(p.eyes() if plan.sight == "arena" else [], 1):
            out[f"{name} eye {i}"] = (x - .5, y - .5, x + .5, y + .5)
        for i, box in enumerate(p.lines(), 1):
            out[f"{name} line {i}"] = box
    return out


def dress(cli, plan, spots, grid):
    """장식. 못 걷는 바탕에는 넉넉히, 바닥에는 납작하고 걸을 수 있는 것만 드문드문 놓는다."""
    (w, h), rng, kinds = plan.size, random.Random(plan.raw["map"].get("seed", 1)), scmap.group_terrain_name(plan.tileset)
    walk, pool, tiles = scmap.doodad_walk_table(plan.tileset), {}, cli.tiles(0, 0, w, h)
    for item in cli.doodad_catalogue():
        if item["w"] * item["h"] <= 24:
            pool.setdefault(item["kind"], []).append(item)
    solid = lambda x, y: not any(grid[y * 4 + b][x * 4 + a] for a in range(4) for b in range(4))
    clear = [(x + a, y + b) for p in spots.values() for x, y in (p.raw["mine"], *p.gates.values(), *([p.raw["guard"]] if "guard" in p.raw else [])) for a in range(-5, 6) for b in range(-4, 5)]
    clear += [(g["at"][0] + a, g["at"][1] + b) for p in spots.values() for g in [*p.gaps, *(p.hill or {"ramps": []})["ramps"]] for a in range(-9, 10) for b in range(-9, 10)]
    for p in spots.values():                             # 벽 없는 자리에서는 양쪽이 마주 보는 길을 비운다
        (x, y), ends = p.raw["mine"], [] if p.gaps or p.hill else p.gates.values()
        clear += [(x + (fx - x) * k / 60 + a, y + (fy - y) * k / 60 + b) for fx, fy in ends for k in range(61) for a in (-3, -2, -1, 0, 1, 2) for b in (-3, -2, -1, 0, 1, 2)]
    used, rows, want = {(int(x), int(y)) for x, y in clear}, [], plan.raw["map"].get("dress", w * h // 70)
    few, floors = max(4, want // 5), {p.raw["floor"] for p in spots.values()}
    for _ in range(want * 60):
        if len(rows) >= want:
            break
        x, y = rng.randrange(1, w - 7), rng.randrange(1, h - 6)
        kind = kinds.get(tiles[y][x] >> 4)
        if kind not in pool:
            continue
        item = rng.choice(pool[kind])
        cells = {(x + i, y + j) for i in range(item["w"]) for j in range(item["h"])}
        if cells & used or any(a >= w or b >= h or kinds.get(tiles[b][a] >> 4) != kind for a, b in cells):
            continue
        if not all(solid(a, b) for a, b in cells):
            if few <= 0 or kind not in floors or item["h"] > 2 or item["w"] > 3 or not walk.get(item["id"], {}).get("walk"):
                continue
            few -= 1
        rows.append(f"doodad {x * 32 + item['w'] * 16} {y * 32 + item['h'] * 16} {item['id']} 0 1")
        used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
    paste(cli, plan, rows)


def paste(cli, plan, rows):
    if not rows:
        return
    with tempfile.NamedTemporaryFile("w", suffix=".objects", encoding="utf-8") as f:
        f.write(f"splash-objects 1\n{plan.size[0]} {plan.size[1]}\n" + "\n".join(rows) + "\n")
        f.flush()
        cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
    cli._tile_grid = None


def lay(cli, plan, spots):
    """rect 로 까는 자리를 타일로 칠한다. 바닥 그림은 가로 두 칸이 한 짝이라 같은 변종 번호를 쓴다."""
    spots, ts = [p for p in spots.values() if p.rect], plan.tileset
    if not spots and plan.base != "void":
        return
    (w, h), seed = plan.size, plan.raw["map"].get("seed", 1)
    tiles, have = scmap.tileset_tiles(cli, ts), flat(ts)
    grid = cli.tiles(0, 0, w, h) if plan.base != "void" or any(not p.rect for p in places(plan).values()) else [[0] * w for _ in range(h)]
    pick = lambda pool, *at: random.Random(":".join(map(str, (seed, *at)))).choice(pool)
    pool = {n: scmap._pair_variants(tiles, g[0], g[1]) for n, g in have.items()}
    left, right, low_l, low_r = WALLS.get(ts, (0, 0, 0, 0))
    solid = [v for v in range(16) if left and all(tiles.get(g << 4 | v) and not tiles[g << 4 | v][4] for g in (left, right))
             and all(tiles.get(g << 4 | v) for g in (low_l, low_r))][:4]
    level = lambda n: tiles.get(have[n][0] << 4 | pool[n][0], (0,))[0]
    for p in spots:
        high = {p.raw[k]: level(p.raw[k]) for k in ("floor", "inner", "patch") if k in p.raw}
        if len(set(high.values())) > 1:
            plan.notes.append(f"places.{p.name}: 바닥의 높이가 섞였습니다({', '.join(f'{n} {v}' for n, v in high.items())}). 낮은 데서 높은 데로 쏘면 절반쯤 빗나갑니다")
        ground = {}
        for name, cells in p.layers():
            ground.update(dict.fromkeys(cells, name))
        l, t, r, b = p.box
        ring = {(x + i, y + j) for x, y in ground for i in range(-EDGE, EDGE + 1) for j in range(-EDGE, EDGE + 1)} | {(x, y) for y in range(t, b) for x in range(l, r) if p.gaps or p.raw.get("holes")}
        ring = {c for c in ring if c not in ground and 0 <= c[0] < w and 0 <= c[1] < h and (l - EDGE <= c[0] < r + EDGE and t - EDGE <= c[1] < b + EDGE)}
        for x, y in [*ground, *ring]:
            what = ground.get((x, y), p.raw["edge"])
            if what == "void":
                grid[y][x] = 0
            elif what == "building":
                foot = (x, y + 1) not in ring
                grid[y][x] = ((low_r if x % 2 else low_l) if foot else (right if x % 2 else left)) << 4 | pick(solid, x // 2)
            else:
                calm = [v for v in pool[what] if v < 5] or pool[what]          # 뒤 번호는 얼룩이 있는 무늬다
                grid[y][x] = have[what][x % 2] << 4 | pick(calm if pick(range(16), x // 2, y, "얼룩") else pool[what], x // 2, y, what)
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


def stairs(cli, plan, spots):
    """언덕에 램프를 놓는다. 배치 표에 맞고 위아래가 걸어서 이어지는 자리에만 놓이고, 놓인 자리는 p.stairs 에 [x, y, 너비, 높이] 로 남는다."""
    wrong = []
    for n, p in spots.items():
        p.stairs, used = [], set()
        for i, r in enumerate(p.hill["ramps"] if p.hill else [], 1):
            (x, y), gap = r["at"], p.rise(*r["at"])
            if abs(gap) > 1.5:
                wrong.append(f"places.{n}.hill.ramps[{i}].at: 다른 램프의 벼랑 아래에 있습니다. 같은 쪽으로 내려가는 램프는 가로 2칸에 세로 1칸씩 비스듬히 놓으세요")
                continue
            kinds = [e["id"] for e in scmap.slope_ramps(plan.tileset, r["down"]) if (e["high"], e["low"]) == (p.hill["floor"], p.raw["floor"])]
            spot = scmap.place_slope_ramp(cli, round(x), round(y), r["down"], plan.tileset, kinds, reach=4, avoid=used)
            if not spot:
                wrong.append(f"places.{n}.hill.ramps[{i}].at: 램프를 놓지 못했습니다. 둘레 9칸 안에 벼랑 말고 다른 것(물가, holes, 다른 램프)이 없게 옮기세요")
                continue
            p.stairs.append([spot[k] for k in ("x", "y", "w", "h")])
            used |= {(spot["x"] + a, spot["y"] + b) for a in range(spot["w"]) for b in range(spot["h"])}
    cli._tile_grid = None
    plan.stairs = {n: p.stairs for n, p in spots.items()}
    if wrong:
        raise Refused(wrong)


def flat(tileset):
    """지형 이름 → 타일 그룹들."""
    out = {}
    for group, name in sorted(scmap.group_terrain_name(tileset).items()):
        out.setdefault(name, []).append(group)
    return out


def draw(plan, path):
    """땅을 그리고 (손잡이, 걷기 격자)를 돌려준다."""
    try:
        cli = scmap.new_map(path, *plan.size, plan.tileset, None if plan.base == "void" else plan.base, melee=False, install=scmap.find_install())
    except scmap.CliError as e:
        raise Refused(f"map.base: 이 타일셋에 없는 지형입니다: {plan.base}. " + " ".join(str(e).split("고를 수 있는 것:")[-1].split())) from None
    types, spots, wrong = cli.terrain_types(), places(plan), []
    if plan.base == "void" and not all(p.rect for p in spots.values()):
        wrong.append("map.base: void 는 모든 자리를 rect 로 깔 때만 됩니다. 지형 붓은 이어질 바탕이 있어야 합니다")
    have = flat(plan.tileset)
    for n, p in spots.items():
        for k in ("floor", "top") if p.hill else ():
            if k in p.hill and p.hill[k] not in types:
                wrong.append(f"places.{n}.hill.{k}: 이 타일셋에 없는 지형입니다: {p.hill[k]}. 있는 지형: {', '.join(types)}")
        if p.hill:
            pairs = sorted({(e["high"], e["low"]) for e in scmap.slope_ramps(plan.tileset, "left")})
            if (p.hill["floor"], p.raw["floor"]) not in pairs:
                wrong.append(f"places.{n}.hill.floor: 맞물리는 램프가 없는 짝입니다. 이 타일셋에서 되는 (언덕, 아래) 는 {', '.join(' / '.join(q) for q in pairs)} 입니다")
        for k in ("floor", "inner", "patch"):
            if k in p.raw and p.raw[k] not in (have if p.rect else types):
                wrong.append(f"places.{n}.{k}: 이 타일셋에 없는 지형입니다: {p.raw[k]}. 있는 지형: {', '.join(have if p.rect else types)}")
        edge = p.raw.get("edge")
        if p.rect and edge == "building" and plan.tileset not in WALLS:
            wrong.append(f"places.{n}.edge: 이 타일셋에는 건물 벽이 없습니다. void 나 못 걷는 지형을 적으세요")
        elif p.rect and edge not in ("building", "void") and edge not in have:
            wrong.append(f"places.{n}.edge: 이 타일셋에 없는 지형입니다: {edge}. 있는 지형: building, void, {', '.join(have)}")
    if wrong:
        raise Refused(wrong)
    for p in spots.values():
        for name, cells in [] if p.rect else p.layers():
            strokes = [(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0])) if x % 2 == 0 and (x // 2 + y) % 2 == 0]
            if strokes:
                cli.isom_batch(strokes)
    # 그림마다 걷는 칸이 조금씩 다르다. 같은 설계에서 늘 같은 땅이 나오게 0번으로 맞춘 뒤 정해진 난수로 흩는다
    cli.paste_tiles(0, 0, [[v >> 4 << 4 for v in row] for row in cli.tiles(0, 0, *plan.size)])
    scmap.scatter_tile_variants(cli, plan.tileset, random.Random(5), 1)
    lay(cli, plan, spots)
    stairs(cli, plan, spots)
    dress(cli, plan, spots, scmap.walk_grid(cli, plan.tileset, 0, 0, *plan.size))
    facts = scmap.tileset_tiles(cli, plan.tileset)
    plan.levels = [[(facts.get(v) or (0,))[0] for v in row] for row in cli.tiles(0, 0, *plan.size)]
    return cli, scmap.walk_grid(cli, plan.tileset, 0, 0, *plan.size)


def footing(plan):
    """지킬 건물이 덮는 타일 {(자리, 건물 이름): [칸]}. 게임이 자리를 타일에 맞추는 셈을 그대로 따른다."""
    out = {}
    for r in plan.rounds:
        if "guard" in r["goal"]:
            unit = plan.stats[str(plan.ids[plan.building(r["goal"]["guard"])["unit"]])]
            (x, y), w, h = plan.places[r["where"]]["guard"], unit["place_w"], unit["place_h"]
            left, top = int(x * 32 - w * 16) // 32, int(y * 32 - h * 16) // 32
            out[r["where"], r["goal"]["guard"]] = [(left + i, top + j) for i in range(w) for j in range(h)]
    return out


def unbuildable(plan, cli):
    """트리거로 만드는 건물도 지을 수 있는 땅에만 생긴다. 안 생기면 시작하자마자 부서진 것이 되어 진다."""
    facts, grid, bad = scmap.tileset_tiles(cli, plan.tileset), cli.tiles(0, 0, *plan.size), []
    for (where, label), cells in footing(plan).items():
        if any(not (facts.get(grid[y][x]) or (0, 0, 0))[2] for x, y in cells):
            good = [n for n, g in flat(plan.tileset).items() if (facts.get(g[0] << 4) or (0, 0, 0))[2]]
            bad.append(f"places.{where}.guard: {label} 을 지을 수 없는 바닥입니다. 건물이 안 생겨 바로 집니다. 그 자리의 floor 나 inner 를 {', '.join(good)} 가운데서 고르세요".replace(" 을 지을", "이 설 수"))
    return bad


def flood(tiles, start):
    seen, todo = {start}, [start]
    for x, y in todo:
        for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if c in tiles and c not in seen:
                seen.add(c)
                todo.append(c)
    return seen


def flood_fine(grid, start):
    """작은 칸(타일의 1/4)으로 걸어서 닿는 곳."""
    at = start[0] * 4 + 2, start[1] * 4 + 2
    seen, todo = {at}, [at]
    while todo:
        x, y = todo.pop()
        for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if c not in seen and 0 <= c[1] < len(grid) and 0 <= c[0] < len(grid[0]) and grid[c[1]][c[0]]:
                seen.add(c)
                todo.append(c)
    return seen


def survey(plan, grid):
    """그린 땅을 재서 (모의에 쓸 땅 {자리: Land}, 고칠 것들)을 돌려준다. 취향은 plan.notes 에 적는다."""
    (w, h), bad, lands = plan.size, [], {}
    every = {(x, y) for y in range(h) for x in range(w) if sum(grid[y * 4 + b][x * 4 + a] for a in range(4) for b in range(4)) >= 14}
    spots = places(plan)
    names = list(spots)
    for i, one in enumerate(names):
        for two in names[i + 1:]:
            a, b = spots[one].box, spots[two].box
            if max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3]) < 2 * AIR + LINE:
                bad.append(f"places.{one}.box 와 places.{two}.box 사이가 {2 * AIR + LINE}타일보다 좁습니다. 한쪽 라인이 다른 쪽 자리에 닿습니다")
    if bad:
        return {}, bad
    for name, p in spots.items():
        at, (l, t, r, b), mine = f"places.{name}", p.box, tuple(int(v) for v in p.raw["mine"])
        tiles = {c for c in every if l - 1 <= c[0] <= r and t - 1 <= c[1] <= b}
        gates = {k: tuple(int(v) for v in q) for k, q in p.gates.items()}
        ends = {"mine": mine, **{f"foe.{k}": q for k, q in gates.items()}, **({"guard": tuple(int(v) for v in p.raw["guard"])} if "guard" in p.raw else {})}
        tight = False
        for k, (x, y) in ends.items():
            shut = [(x + i, y + j) for i in range(-2, 3) for j in range(-2, 3) if (x + i, y + j) not in tiles]
            if shut:
                tight = True
                bad.append(f"{at}.{k}: 둘레 5x5 타일 가운데 {len(shut)}칸이 막혀 있습니다. 벽에서 더 떨어뜨리세요")
        if tight:
            continue
        room = flood(tiles, mine)
        lost = [k for k, q in ends.items() if q not in room]
        if lost:
            bad.append(f"{at}: mine 에서 {', '.join(lost)} 로 걸어서 이어지지 않습니다. " + ("gaps 의 width 를 키우거나 wall.width 를 줄이세요" if p.gaps else "holes 를 줄이거나 box 를 키우세요"))
            continue
        # 벽의 반 칸짜리 틈까지 따라가 본다. 바탕이 걷는 땅이면 자리 밖으로 새는 것을 여기서 잡는다
        far = [(x // 4, y // 4) for x, y in flood_fine(grid, mine)]
        over = max(max(l - x, x - r + 1, t - y, y - b + 1) for x, y in far)
        if over > AIR:
            bad.append(f"{at}: 걷는 땅이 box 밖으로 {over}타일 나갔습니다. 라인에 걸려 죽습니다. " + ("둘레가 새는 것이면 map.base 를 못 걷는 지형으로 하거나 edge 를 벽으로 두르세요" if p.rect or over > 14 else
                       "지형 붓이 번진 것입니다. floor 나 patch, inner 가 바탕과 바로 안 붙는 지형이면 사이에 다른 지형이 끼면서 넓어집니다. 그 지형을 바꾸거나 seed 를 바꾸세요"))
            continue
        lands[name] = Land(room, p.box, p.raw["mine"], p.gates, p.raw.get("guard"), {c: plan.levels[c[1]][c[0]] for c in room} if p.hill else None)
        if len(room) < 110:
            bad.append(f"{at}: 걷는 땅이 {len(room)}칸뿐입니다. 싸울 자리가 없습니다. 110칸 넘게 넓히세요")
        elif len(room) < 380:
            plan.notes.append(f"{at}: 걷는 땅이 {len(room)}칸입니다. 좁아서 빠지면서 쏘기 어렵습니다")
        if p.hill:                                       # 램프는 타일 가장자리가 조금씩 막혀 있어 작은 칸으로 잰다. 울트라의 몸이 다섯 칸이다
            fit = {c for c in flood_fine(grid, mine) if all(c[1] + b < len(grid) and c[0] + a < len(grid[0]) and grid[c[1] + b][c[0] + a] for a in range(5) for b in range(5))}
            way_ = flood(fit, next(((mine[0] * 4 + a, mine[1] * 4 + b) for a in range(4) for b in range(4) if (mine[0] * 4 + a, mine[1] * 4 + b) in fit), None))
            slim = [k for k, q in gates.items() if (q[0] * 4, q[1] * 4) not in way_]
        else:
            wide = {c for c in room if {(c[0] + 1, c[1]), (c[0], c[1] + 1), (c[0] + 1, c[1] + 1)} <= room}
            slim = [k for k, q in gates.items() if q not in flood(wide, mine)]
        if slim:
            bad.append(f"{at}: {', '.join(slim)} 에서 오는 길이 2타일보다 좁습니다. 울트라나 탱크가 낍니다")
        if p.hill:
            bad += climb(plan, p, room, mine, gates, at, lands[name])
        if not p.gaps:
            continue
        shut = {c for c in room if all(math.dist(c, g["at"]) > g["width"] / 2 + 2 for g in p.gaps)}
        side, home = flood(shut, mine), p.inside()
        outer = {k: q for k, q in gates.items() if q not in home}           # 벽 안쪽에서 나오는 적(기습)은 길목을 안 지난다
        if not outer:
            bad.append(f"{at}.foe: 길목을 닫아도 우리 자리와 이어집니다. 벽 끝이 box 밖까지 안 닿아 새거나, 적이 모두 벽 안쪽에서 나옵니다")
        leak = [k for k, q in outer.items() if q in side]
        if leak:
            bad.append(f"{at}.wall: 길목 말고도 새는 곳이 있습니다({', '.join(leak)}). wall.line 의 양 끝을 box 밖까지 늘리거나 wall.width 를 키우세요")
        for i, g in enumerate(p.gaps, 1):
            if near(*g["at"], p.raw["wall"]["line"]) > 2:
                bad.append(f"{at}.gaps[{i}].at: wall.line 위에 있어야 합니다")
            others = {c for c in room if all(math.dist(c, q["at"]) > q["width"] / 2 + 2 for q in p.gaps if q is not g)}
            if outer and not any(q in flood(others, mine) for q in outer.values()):
                bad.append(f"{at}.gaps[{i}]: 이 길목으로는 지나갈 수 없습니다. width 를 키우세요")
        if len(side) < 40:
            bad.append(f"{at}: 길목 안쪽이 {len(side)}칸뿐입니다. 40칸 넘게 넓히세요")
        for k, q in outer.items():
            way = len(lands[name].way([v * 32 for v in q], lands[name].mine))
            if way < 18:
                plan.notes.append(f"{at}.foe.{k}: 적이 걸어오는 길이 {way}타일입니다. 18타일은 되어야 자리 잡을 틈이 있습니다")
    return lands, bad


def climb(plan, p, room, mine, gates, at, land):
    """언덕 위에서 막는 자리인지: 우리는 위, 적은 아래에서 나오고 오르는 길은 램프뿐이다."""
    bad, high = [], plan.levels[mine[1]][mine[0]]
    for k, (x, y) in gates.items():
        if plan.levels[y][x] >= high:
            bad.append(f"{at}.foe.{k}: 우리 자리보다 낮은 땅이 아닙니다. 벼랑 아래로 옮기세요")
    near_ = lambda c, q: q[0] - 2 <= c[0] < q[0] + q[2] + 2 and q[1] - 2 <= c[1] < q[1] + q[3] + 2
    stairs = plan.stairs[p.name]
    top = flood({c for c in room if not any(near_(c, q) for q in stairs)}, mine)
    if any(q in top for q in gates.values()):
        bad.append(f"{at}.hill: 램프 말고도 올라오는 길이 있습니다. 램프를 벼랑 안쪽으로 옮기거나 seed 를 바꾸세요")
    for i, q in enumerate(stairs, 1):
        others = {c for c in room if not any(near_(c, o) for o in stairs if o is not q)}
        if not any(g in flood(others, mine) for g in gates.values()):
            bad.append(f"{at}.hill.ramps[{i}]: 이 램프로는 못 올라옵니다. 자리를 옮기세요")
    if len(top) < 110:
        bad.append(f"{at}.hill: 언덕 위가 {len(top)}칸뿐입니다. 110칸 넘게 넓히세요")
    for k, q in gates.items():
        way = len(land.way([v * 32 for v in q], land.mine))
        if way < 18:
            plan.notes.append(f"{at}.foe.{k}: 적이 걸어오는 길이 {way}타일입니다. 18타일은 되어야 자리 잡을 틈이 있습니다")
    return bad


def alike(plan, other):
    """벽이나 막힌 덩이가 있는 자리의 모양이 다른 설계와 겹치는 비율. 뒤집거나 돌린 것도 센다. 빈 벌판은 어느 맵이나 비슷해 안 본다."""
    def cells(raw):
        out = []
        for i, (n, p) in enumerate(raw["places"].items()):
            if "wall" not in p and "holes" not in p and "hill" not in p:
                continue
            p = Place(n, dict(p, foe={}, draw=p.get("draw", raw["map"]["draw"])), raw["map"].get("seed", 1) + 50 * i)
            l, t, r, b = p.box
            out.append({(x - (l + r) // 2, y - (t + b) // 2) for y in range(t, b + 1) for x in range(l, r + 1) if p.depth(x, y) > 0 and (not p.hill or p.rise(x, y) >= 0)})
        return out
    turns = [lambda x, y: (x, y), lambda x, y: (-x, y), lambda x, y: (x, -y), lambda x, y: (-x, -y),
             lambda x, y: (y, x), lambda x, y: (-y, x), lambda x, y: (y, -x), lambda x, y: (-y, -x)]
    mine, theirs = cells(plan.raw), cells(other)
    best = [max((len(a & c) / len(a | c) for b in theirs for c in ({t(*q) for q in b} for t in turns)), default=0) for a in mine]
    return sum(best) / len(best) if best else 0
