"""두 판의 땅을 그리고, 그린 땅이 놀 수 있는 땅인지 본다. 모양과 자리와 지형 이름은 설계에서 온다. 단위는 타일이다."""
import math
import random
import tempfile

import scmap
from fight import Land
from plan import Refused

AIR, LINE = 3, 3                          # 판 밖으로 날아도 되는 폭, 그 밖에 두른 라인의 두께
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
        self.wave = wobble(raw.get("seed", seed))
        self.gaps = raw.get("gaps", [])

    def depth(self, x, y):
        l, t, r, b = self.box
        g = GAUGE[self.raw["shape"]](abs(2 * x - l - r) / (r - l), abs(2 * y - t - b) / (b - t))
        d = (1 - g) * min(r - l, b - t) / 2 - 1 + self.wave(x, y)
        if "wall" in self.raw:
            wall = near(x, y, self.raw["wall"]["line"]) - self.raw["wall"]["width"] / 2 + self.wave(y, x) * .8
            hole = max((g["width"] / 2 - math.dist((x, y), g["at"]) for g in self.gaps), default=-9)
            d = min(d, max(wall, hole))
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
        if "inner" in self.raw:
            home = self.inside() if "wall" in self.raw else {c for c in cells if math.dist(c, self.raw["mine"]) < 6}
            out.append((self.raw["inner"], {c for c in home if deep.get(c, 0) > 2.2}))
        if "patch" in self.raw:
            taken = out[1][1] if len(out) > 1 else set()
            out.append((self.raw["patch"], {c for c in cells if deep[c] > 3 and self.wave(c[1] * 1.3, c[0] * 1.3) > .16 and not any(
                abs(c[0] - a) < 4 and abs(c[1] - q) < 3 for a, q in taken)}))
        return out

    def lines(self):
        """라인 넷. 판 둘레를 두르고, 여기 들어온 사람 유닛은 죽는다."""
        l, t, r, b = self.box[0] - AIR, self.box[1] - AIR, self.box[2] + AIR, self.box[3] + AIR
        return [(l - LINE, t - LINE, r + LINE, t), (l - LINE, b, r + LINE, b + LINE), (l - LINE, t, l, b), (r, t, r + LINE, b)]


def places(plan):
    seed = plan.raw["map"].get("seed", 1)
    return {"field": Place("field", plan.raw["field"], seed), "hold": Place("hold", plan.raw["hold"], seed + 50)}


def locations(plan):
    """이름 → [왼쪽, 위, 오른쪽, 아래] 타일."""
    out = {}
    for name, p in places(plan).items():
        l, t, r, b = p.box
        out[name] = (l - AIR, t - AIR, r + AIR, b + AIR)
        for side in ("mine", "foe"):
            x, y = p.raw[side]
            out[f"{name} {side}"] = (x - 2.5, y - 2.5, x + 2.5, y + 2.5)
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
    clear = [(x + a, y + b) for p in spots.values() for x, y in (p.raw["mine"], p.raw["foe"]) for a in range(-5, 6) for b in range(-4, 5)]
    clear += [(g["at"][0] + a, g["at"][1] + b) for p in spots.values() for g in p.gaps for a in range(-9, 10) for b in range(-9, 10)]
    p = spots["field"]                                   # 벌판에서는 두 자리 사이를 비운다
    clear += [(p.raw["mine"][0] + (p.raw["foe"][0] - p.raw["mine"][0]) * k / 60 + a, p.raw["mine"][1] + (p.raw["foe"][1] - p.raw["mine"][1]) * k / 60 + b)
              for k in range(61) for a in (-3, -2, -1, 0, 1, 2) for b in (-3, -2, -1, 0, 1, 2)]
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


def draw(plan, path):
    """땅을 그리고 (손잡이, 걷기 격자)를 돌려준다."""
    try:
        cli = scmap.new_map(path, *plan.size, plan.tileset, plan.base, melee=False, install=scmap.find_install())
    except scmap.CliError as e:
        raise Refused(f"map.base: 이 타일셋에 없는 지형입니다: {plan.base}. " + " ".join(str(e).split("고를 수 있는 것:")[-1].split())) from None
    types, spots, wrong = cli.terrain_types(), places(plan), []
    for where, name in [("map.base", plan.base)] + [(f"{n}.{k}", p.raw[k]) for n, p in spots.items() for k in ("floor", "inner", "patch") if k in p.raw]:
        if name not in types:
            wrong.append(f"{where}: 이 타일셋에 없는 지형입니다: {name}. 있는 지형: {', '.join(types)}")
    if wrong:
        raise Refused(wrong)
    for p in spots.values():
        for name, cells in p.layers():
            strokes = [(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0])) if x % 2 == 0 and (x // 2 + y) % 2 == 0]
            if strokes:
                cli.isom_batch(strokes)
    # 그림마다 걷는 칸이 조금씩 다르다. 같은 설계에서 늘 같은 땅이 나오게 0번으로 맞춘 뒤 정해진 난수로 흩는다
    cli.paste_tiles(0, 0, [[v >> 4 << 4 for v in row] for row in cli.tiles(0, 0, *plan.size)])
    scmap.scatter_tile_variants(cli, plan.tileset, random.Random(5), 1)
    dress(cli, plan, spots, scmap.walk_grid(cli, plan.tileset, 0, 0, *plan.size))
    return cli, scmap.walk_grid(cli, plan.tileset, 0, 0, *plan.size)


def flood(tiles, start):
    seen, todo = {start}, [start]
    for x, y in todo:
        for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if c in tiles and c not in seen:
                seen.add(c)
                todo.append(c)
    return seen


def survey(plan, grid):
    """그린 땅을 재서 (모의에 쓸 땅 {구역: Land}, 고칠 것들)을 돌려준다."""
    (w, h), bad, lands = plan.size, [], {}
    every = {(x, y) for y in range(h) for x in range(w) if sum(grid[y * 4 + b][x * 4 + a] for a in range(4) for b in range(4)) >= 14}
    spots = places(plan)
    a, b = (p.box for p in spots.values())
    if max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3]) < 2 * AIR + LINE:
        return {}, [f"field.box 와 hold.box 사이가 {2 * AIR + LINE}타일보다 좁습니다. 한쪽 라인이 다른 쪽 판에 닿습니다"]
    for name, p in spots.items():
        l, t, r, b = p.box
        tiles = {c for c in every if l - 1 <= c[0] <= r and t - 1 <= c[1] <= b}
        ends = {k: tuple(int(v) for v in p.raw[k]) for k in ("mine", "foe")}
        for k, (x, y) in ends.items():
            shut = [(x + i, y + j) for i in range(-2, 3) for j in range(-2, 3) if (x + i, y + j) not in tiles]
            if shut:
                bad.append(f"{name}.{k}: 둘레 5x5 타일 가운데 {len(shut)}칸이 막혀 있습니다. 벽에서 더 떨어뜨리세요")
        if any(b.startswith(name) for b in bad):
            continue
        room = flood(tiles, ends["mine"])
        if ends["foe"] not in room:
            bad.append(f"{name}: mine 과 foe 가 걸어서 이어지지 않습니다. " + ("gaps 의 width 를 키우거나 wall.width 를 줄이세요" if p.gaps else "box 를 키우세요"))
            continue
        lands[name] = Land(room, p.box, p.raw["mine"], p.raw["foe"])
        way = len(lands[name].path)
        if name == "field":
            if len(room) < 380:
                bad.append(f"field: 걷는 땅이 {len(room)}칸뿐입니다. 380칸 넘게 넓히세요. 빠지면서 쏠 자리가 없습니다")
            if not lands[name].clear(lands[name].cell(lands[name].mine), lands[name].cell(lands[name].foe)):
                bad.append("field: mine 에서 foe 가 벽에 가립니다. 컨트롤 판은 트인 벌판이어야 합니다")
            continue
        wide = {c for c in room if {(c[0] + 1, c[1]), (c[0], c[1] + 1), (c[0] + 1, c[1] + 1)} <= room}
        if ends["foe"] not in flood(wide, ends["mine"]):
            bad.append("hold.gaps: 길목이 2타일보다 좁습니다. 울트라나 탱크가 끼니 width 를 키우세요")
        shut = {c for c in room if all(math.dist(c, g["at"]) > g["width"] / 2 + 2 for g in p.gaps)}
        if ends["foe"] in flood(shut, ends["mine"]):
            bad.append("hold.wall: 길목 말고도 새는 곳이 있습니다. wall.line 의 양 끝을 box 밖까지 늘리세요")
        for i, g in enumerate(p.gaps, 1):
            if near(*g["at"], p.raw["wall"]["line"]) > 2:
                bad.append(f"hold.gaps[{i}].at: wall.line 위에 있어야 합니다")
            others = {c for c in room if all(math.dist(c, q["at"]) > q["width"] / 2 + 2 for q in p.gaps if q is not g)}
            if ends["foe"] not in flood(others, ends["mine"]):
                bad.append(f"hold.gaps[{i}]: 이 길목으로는 지나갈 수 없습니다. width 를 키우세요")
        if way < 18:
            bad.append(f"hold: 적이 걸어오는 길이 {way}타일입니다. 18타일 넘게 떨어뜨리세요. 자리 잡을 틈이 없습니다")
        side = flood(shut, ends["mine"])
        if len(side) < 90:
            bad.append(f"hold: 길목 안쪽이 {len(side)}칸뿐입니다. 90칸 넘게 넓히세요")
    kinds = scmap.group_terrain_name(plan.tileset)
    return lands, bad + ([] if kinds else ["map.tileset: 지형 이름표를 읽지 못했습니다"])


def alike(plan, other):
    """디펜스 판 모양이 겹치는 비율. 뒤집거나 돌린 것도 같은 것으로 센다."""
    def cells(raw):
        p = Place("hold", raw["hold"], raw["map"].get("seed", 1) + 50)
        l, t, r, b = p.box
        return {(x - (l + r) // 2, y - (t + b) // 2) for y in range(t, b + 1) for x in range(l, r + 1) if p.depth(x, y) > 0}
    a, b = cells(plan.raw), cells(other)
    turns = [lambda x, y: (x, y), lambda x, y: (-x, y), lambda x, y: (x, -y), lambda x, y: (-x, -y),
             lambda x, y: (y, x), lambda x, y: (-y, x), lambda x, y: (y, -x), lambda x, y: (-y, -x)]
    return max(len(a & c) / len(a | c) for c in ({t(*p) for p in b} for t in turns))
