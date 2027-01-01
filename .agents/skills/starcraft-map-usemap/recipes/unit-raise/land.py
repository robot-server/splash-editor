"""땅: 방과 길로 그리고(isom 이나 rect), 그려진 땅을 재서 적과 건물의 자리를 정하고, 막힌 길과 새는 벽을 찾는다."""
import collections
import math
import random

import bw
from common import RecipeError, TILESETS, scmap

GROW, THREAD = 2, 1.1             # 붓이 둘레로 번지는 칸 / 길 한가운데 언제나 칠하는 굵기
FRONTS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}      # rect: 방 위쪽 벽의 앞면 타일 그룹
NEAR8 = [(a, b) for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b]


# --- 모양 ---

def segment(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def near(p, line):
    return min(segment(p, a, b) for a, b in zip(line, line[1:]))


def depth(shape, x, y):
    """모양 안으로 들어온 깊이. 밖이면 음수다."""
    if shape.get("points"):
        pts, inside = shape["points"], False
        for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
            if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                inside = not inside
        d = near((x, y), pts + pts[:1])
        return d if inside else -d
    (cx, cy), (rx, ry), p = shape["at"], shape["r"], shape.get("corner") or 2.6
    if p >= 50:                    # 반듯한 네모
        return min(rx - abs(x - cx), ry - abs(y - cy))
    return (1 - (abs((x - cx) / rx) ** p + abs((y - cy) / ry) ** p) ** (1 / p)) * min(rx, ry)


def box(shape):
    if shape.get("points"):
        xs, ys = zip(*shape["points"])
        return min(xs), min(ys), max(xs), max(ys)
    (x, y), (rx, ry) = shape["at"], shape["r"]
    return x - rx, y - ry, x + rx, y + ry


def middle(shape):
    a, b, c, d = box(shape)
    return tuple(shape.get("at") or ((a + c) / 2, (b + d) / 2))


def breadth(shape):
    """안에 들어가는 가장 큰 원의 지름."""
    x0, y0, x1, y1 = box(shape)
    return 2 * max(depth(shape, x0 + (x1 - x0) * i / 40, y0 + (y1 - y0) * k / 40) for i in range(41) for k in range(41))


def roads(rooms):
    """[(앞 방, 방, 점들, 폭)]. 램프로 잇는 방은 길이 없다."""
    at = {r["id"]: middle(r) for r in rooms}
    return [(r["from"], r["id"], [at[r["from"]], *map(tuple, r["via"]), at[r["id"]]], r["width"]) for r in rooms if r["from"] and not r["ramp"]]


def zones(d):
    """시작 구역과 떨어져 있어야 하는 구역들 {이름: 모양}."""
    return {k: z for k, z in (("base", d["base"]), ("desk", d["desk"]), ("hall", d["start"]["hall"])) if z}


def barren(d):
    """SCV 가 있는 설계에서 건물을 못 짓는 네모들: 회복하는 자리, 환전하는 자리, 밖에서 고쳐 주는 사람 둘레. 나머지 시작 구역에는 짓는다."""
    if not d["build"]:
        return []
    return [{"at": list(at), "r": r, "corner": 60} for at, r in [(d["home"]["heal"], [5, 3.5]), (d["home"]["exchange"], [2.5, 2.5]), *((at, [3.5, 3]) for at in (d["heal"]["field"] or {}).get("at", []))]]


def ripple(seed):
    rng = random.Random(seed)
    waves = [(rng.uniform(.12, .5), rng.uniform(.12, .5), rng.uniform(0, 6.3)) for _ in range(5)]
    return lambda x, y: sum(math.sin(a * x + b * y + c) for a, b, c in waves) / 5


# --- 그리기 ---

def layers(d):
    """isom: 그릴 차례대로 [(지형, 칸들)]."""
    land, (w, h), rooms = d["land"], d["size"], d["rooms"]
    every = [*rooms, *zones(d).values()]
    low, high = ([r for r in every if bool(r.get("high")) == up] for up in (False, True))
    edge, floor, spots, lines = ripple(land["seed"]), set(), {}, roads(rooms)
    blots = [([*row, 0][:4], ripple(land["seed"] + 80 + i), set()) for i, row in enumerate(land["blots"])]
    banks = [scmap.slope_bank(r["ramp"]["down"], *map(round, r["ramp"]["at"])) for r in rooms if r["ramp"]]
    dug, kept = (set().union(*(b[i] for b in banks)) if banks else set() for i in (0, 1))
    quiet = [z for z in zones(d).values()]                  # 건물이 서는 구역에는 못 짓는 바닥이 섞이지 않게 얼룩을 안 넣는다
    for y in range(h + 1):
        for x in range(w + 1):
            if (x, y) in dug:
                floor.add((x, y))
            if (x, y) in dug or (x, y) in kept:
                continue
            wave = edge(x, y)
            room, inner = max(((depth(r, x, y) + 1.5 * wave - GROW, r) for r in low), key=lambda g: g[0])
            road = max((max(wide / 2 - GROW + .7 * wave, THREAD) - near((x, y), line) for _a, _b, line, wide in lines), default=-99)
            deep = max(room, road)
            if deep > 0:
                floor.add((x, y))
                if room > 1 and inner.get("floor"):
                    spots.setdefault(inner["floor"], set()).add((x, y))
            else:
                hill = next((r for r in high if r.get("floor") and depth(r, x, y) + 1.5 * wave > 2 and deep < -4), None)
                if hill:
                    spots.setdefault(hill["floor"], set()).add((x, y))
            if any(depth(z, x, y) > -3 for z in quiet):
                continue
            for (name, least, off, up), noise, cells in blots:
                if d["build"] and name == d["build"]["floor"] and depth(rooms[0], x, y) > -6:
                    continue                            # 시작 구역에는 정한 자리 말고 못 짓는 얼룩이 없게 한다
                if bool(up) == (deep <= 0) and (deep if deep > 0 else -deep - GROW) > off and noise(x, y) > least:
                    cells.add((x, y))
    paint = [(name, {(x, y) for y in range(h + 1) for x in range(w + 1) if depth(shape, x, y) + 1.2 * edge(x, y) > 0}) for name, shape in land["paint"]]
    stone = [(d["build"]["floor"], {c for c in floor if any(depth(z, *c) >= GROW - .5 for z in barren(d))})] if barren(d) else []
    return [(land["floor"], floor)] + [(row[0], cells) for row, _n, cells in blots] + list(spots.items()) + paint + stone


def flat(tileset, name):
    """평평한 바닥의 (짝수 칸 그룹, 홀수 칸 그룹)."""
    groups = sorted(g for g, n in scmap.group_terrain_name(tileset).items() if n == name)
    if len(groups) < 2:
        raise RecipeError(f"land: {name} 은 네모로 깔 수 있는 바닥이 아닙니다.")
    return groups[0], groups[1]


def tiled(d):
    """rect: 타일 표. 방은 반듯하고, 방 위쪽에는 벽의 앞면을 세운다."""
    land, (w, h), number, lines = d["land"], d["size"], TILESETS.index(d["land"]["tileset"]), roads(d["rooms"])
    ids = lambda name: (0, 0) if name == "없음" else tuple(g << 4 for g in flat(number, name))
    wall, floor = ids(land["wall"]), {n: ids(n) for n in {land["floor"], land["trim"] or land["floor"], *(r.get("floor") or land["floor"] for r in d["rooms"])}}
    noise = [([*row, 0][:4], ripple(land["seed"] + 80 + i), ids(row[0])) for i, row in enumerate(land["blots"])]
    grid, open_ = [[wall[x % 2] for x in range(w)] for _ in range(h)], set()
    for y in range(h):
        for x in range(w):
            a = x - x % 2 + 1                               # 두 칸이 한 짝이라 짝의 가운데로 잰다
            deep, room = max(((depth(r, a, y + .5), r) for r in [*d["rooms"], *zones(d).values()]), key=lambda g: g[0])
            road = max((wide / 2 - near((a, y + .5), line) for _f, _t, line, wide in lines), default=-99)
            if max(deep, road) > 0:
                open_.add((x, y))
                name = room.get("floor") if deep > 0 else None
                grid[y][x] = floor[name or land["floor"]][x % 2]
                for (_n, least, off, _up), wave, pair in noise:
                    if deep > off and wave(a / 3, y / 3) > least:
                        grid[y][x] = pair[x % 2]
                if land["trim"] and 0 < deep <= 2 and road <= 0:
                    grid[y][x] = floor[land["trim"]][x % 2]
                if any(depth(z, a, y + .5) > 0 for z in barren(d)):
                    grid[y][x] = ids(d["build"]["floor"])[x % 2]
    if number in FRONTS:
        a, b, c, e = FRONTS[number]
        for x, y in open_:
            if (x, y - 1) not in open_:
                for k, pair in ((1, (c, e)), (2, (a, b))):
                    if y - k >= 0 and (x, y - k) not in open_:
                        grid[y - k][x] = pair[x % 2] << 4
    return grid


def draw(path, d, install):
    """땅만 있는 맵. (cli, 램프 칸들)"""
    land, (w, h), number = d["land"], d["size"], TILESETS.index(d["land"]["tileset"])
    wall = land["wall"] if land["style"] == "isom" else land["floor"]
    cli = scmap.new_map(path, w, h, number, wall, melee=False, install=install)
    if land["style"] == "rect":
        cli.paste_tiles(0, 0, tiled(d))
        scmap.scatter_tile_variants(cli, number, random.Random(land["seed"]), .5)
        cli._tile_grid = None
        return cli, set()
    types, strokes = cli.terrain_types(), []
    for name, cells in layers(d):
        if name not in types:
            raise RecipeError(f"{land['tileset']} 에 없는 지형입니다: {name} (있는 것: {', '.join(types)})")
        strokes += [(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0])) if x % 2 == 0 and (x // 2 + y) % 2 == 0 and 0 <= x < w and 0 <= y < h]
    cli.isom_batch(strokes)
    scmap.settle_tile_variants(cli, number, land["seed"])
    cli._tile_grid = None
    out = set()
    for r in d["rooms"]:
        if r["ramp"]:
            got = scmap.place_slope_ramp(cli, *map(round, r["ramp"]["at"]), r["ramp"]["down"], number)
            if not got:
                raise RecipeError(f"방 {r['id']} 의 램프를 놓지 못했습니다. ramp.at 을 옮기세요. 그 자리 좌우로 9칸은 비어 있어야 하고, wall 과 floor 는 램프가 있는 짝(보통 High Dirt 와 Dirt)이어야 합니다.")
            out |= {(a, b) for a in range(got["x"] - 1, got["x"] + got["w"] + 1) for b in range(got["y"] - 1, got["y"] + got["h"] + 1)}
    cli._tile_grid = None
    return cli, out


# --- 그려진 땅 ---

def flood(open_, start):
    """걸어가는 거리. 칸 집합 위에서 네 방향으로."""
    far, todo = {start: 0}, collections.deque([start])
    while todo:
        c = todo.popleft()
        for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (c[0] + a, c[1] + b)
            if n in open_ and n not in far:
                far[n] = far[c] + 1
                todo.append(n)
    return far


class Ground:
    """그려진 땅을 재고, 설계의 자리를 놓을 수 있는 자리로 옮기고, 떼와 건물을 고르게 깐다."""

    def __init__(self, cli, plan, ramps):
        self.cli, self.plan, d = cli, plan, plan.d
        self.d, (self.w, self.h), self.number = d, d["size"], TILESETS.index(d["land"]["tileset"])
        w, h, tiles, grid = self.w, self.h, scmap.tileset_tiles(cli, self.number), cli.tiles(0, 0, *d["size"])
        mini = scmap.walk_grid(cli, self.number, 0, 0, w, h)
        self.mini = {(x, y) for y in range(h * 4) for x in range(w * 4) if mini[y][x]}
        heights = scmap.terrain_groups(cli, self.number)
        self.tall = {(x, y): heights.get(grid[y][x] >> 4, (0,))[0] for y in range(h) for x in range(w)}
        self.whole = {(x, y) for y in range(h) for x in range(w) if all((x * 4 + a, y * 4 + b) in self.mini for a in range(4) for b in range(4))}
        self.build = {c for c in self.whole if tiles[grid[c[1]][c[0]]][2]}
        self.ramps, self.rng = ramps, random.Random(d["land"]["seed"] + 11)
        # 반 타일 눈금. 큰 유닛(울트라 38×32 픽셀)이 지나가는 칸과, 마린 하나가 새는 칸
        self.wide, self.thin = (self.gaps(self.mini, k) for k in (2, 1))
        self.home = flood(self.wide, self.cell(d["home"]["start"]))
        self.far = {c for c in self.whole if (c[0] * 2 + 1, c[1] * 2 + 1) in self.home}
        self.wall = self.margins()
        self.rooms = {r["id"]: r for r in d["rooms"]}
        self.where = {c: self.room_of(c) for c in self.far}

    def bar(self):
        """못 짓는 바닥이 벼랑 옆에 남긴 틈을 메운다. 붓은 벼랑에 붙은 한두 칸을 원래 바닥으로 두는데, 거기에 터렛이 들어간다."""
        if not barren(self.d):
            return
        zone = {c for c in self.far if c in self.build and self.shut(c)}
        name = self.d["build"]["floor"]
        pair = flat(self.number, name)
        if scmap.tileset_tiles(self.cli, self.number)[pair[0] << 4][2]:
            raise RecipeError(f"build.floor 의 {name} 은 건물을 지을 수 있는 바닥입니다. 걸을 수는 있고 못 짓는 바닥을 적으세요(Badlands 는 Rocky Ground).")
        gap = {(x + a, y + b) for x, y in {(x - i, y - j) for x, y in zone for i in (0, 1) for j in (0, 1)} if {(x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1)} <= self.build for a in (0, 1) for b in (0, 1)} & zone
        for x, y in gap:
            self.cli.paste_tiles(x, y, [[(pair[x % 2] << 4) + self.rng.randrange(4)]])
        self.build -= gap
        base = flat(self.number, self.d["land"]["floor"])
        for x, y in self.under() & (self.whole - self.build):       # 서 있는 것이 건물이면 그 밑만 지을 수 있는 바닥으로 둔다. 건물이 덮고 있어 다른 것은 못 짓는다
            self.cli.paste_tiles(x, y, [[base[x % 2] << 4]])
            self.build.add((x, y))
        self.cli._tile_grid = None

    def under(self):
        """서 있는 건물(환전소 따위)이 덮는 칸."""
        spots, field = self.plan.spots(), (self.plan.field or {}).get("at", [])
        return {c for key, unit in self.plan.keeper.items() if self.plan.stat(unit)["place_w"] > 1 for at in [spots[key], *(field if key == "heal" else [])] for c in self.foot(unit, at)}

    def shut(self, c):
        """회복·환전 구역 안의 칸인가."""
        return any(depth(z, c[0] + .5, c[1] + .5) > 0 for z in barren(self.d))

    def room_to_build(self):
        """회복·환전 구역에 걸쳐 지을 수 있는 자리 [(건물, 왼쪽 위 칸)]. 비어 있어야 한다."""
        rows = [(b["unit"], self.plan.stat(b["unit"])) for b in (self.d["build"] or {}).get("list", [])]
        taken = self.under()
        return [(unit, c) for unit, s in rows for c in self.far for cells in [{(c[0] + i, c[1] + j) for i in range(s["place_w"]) for j in range(s["place_h"])}] if cells <= self.build and not cells & taken and any(u in self.far and self.shut(u) for u in cells)]

    def gaps(self, mini, half):
        return {(x, y) for y in range(self.h * 2) for x in range(self.w * 2)
                if all((2 * x + a, 2 * y + b) in mini for a in (-half, 0, half) for b in (-half, 0, half))}

    def cell(self, at):
        """자리에서 가장 가까운 걸을 수 있는 반 타일 칸."""
        x, y = round(at[0] * 2), round(at[1] * 2)
        return min((c for a in range(-5, 6) for b in range(-5, 6) if (c := (x + a, y + b)) in self.wide), key=lambda c: math.dist(c, (x, y)), default=(x, y))

    def margins(self):
        """칸마다 벽까지의 거리. 맵 끝도 벽이다."""
        out = {(x, y): 0 for y in range(-1, self.h + 1) for x in range(-1, self.w + 1) if (x, y) not in self.far}
        todo = collections.deque(out)
        while todo:
            c = todo.popleft()
            for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (c[0] + a, c[1] + b)
                if n in self.far and n not in out:
                    out[n] = out[c] + 1
                    todo.append(n)
        return out

    def room_of(self, c):
        """그 칸이 어느 방인가. 길은 가까운 방으로 친다. 높이가 다른 방은 겹쳐 적혀 있어도 다르다."""
        at, hilly = (c[0] + .5, c[1] + .5), self.d["land"]["style"] == "isom"
        rows = [r for r in self.d["rooms"] if not hilly or bool(r["high"]) == self.is_high(c)] or self.d["rooms"]
        return max(rows, key=lambda r: depth(r, *at))["id"]

    def is_high(self, c):
        """벽이 되는 높은 땅과 같은 높이인가."""
        top = self.__dict__.setdefault("top", max(self.tall.values()))
        return any(r["high"] for r in self.d["rooms"]) and self.tall[c] >= max(1, top - (top > 1))

    def foot(self, unit, at, pad=0):
        """건물이 덮는 칸들과 왼쪽 위 칸."""
        s = self.plan.stat(unit)
        x, y = round(at[0] - s["place_w"] / 2), round(at[1] - s["place_h"] / 2)
        return {(x + i, y + j) for i in range(-pad, s["place_w"] + pad) for j in range(-pad, s["place_h"] + pad)}

    def fits(self, cells):
        return cells <= self.build and cells <= self.far and len({self.tall[c] for c in cells}) == 1

    # --- 자리 정하기 ---

    def settle(self):
        """건물, 떼, 지키는 적, 장식 건물의 자리. plan 에 적어 넣고, 못 놓은 것을 글로 돌려준다."""
        d, plan, bad = self.d, self.plan, []
        self.busy = {(a + i, b + j) for a, b in self.ramps for i in (-1, 0, 1) for j in (-1, 0, 1)}
        self.nudge()
        self.bar()
        start = d["home"]["start"]
        self.keep = [tuple(p) for p in ((d["heal"]["field"] or {}).get("at", []))] + [tuple(t["at"]) for t in d["traps"]] + [tuple(p) for w in d["warps"] for p in (w["at"], w["to"])] + [tuple(t["at"]) for t in (d["jump"] or {}).get("to", [])]
        placed = []
        for s in plan.sites:
            x, y = s["at"]
            tries = sorted(((x + a / 2, y + b / 2) for a in range(-18, 19) for b in range(-14, 15)), key=lambda p: math.dist(p, (x, y)))
            spot = next((p for pad in (1, 0) for p in tries if self.fits(f := self.foot(s["unit"], p, pad)) and not f & self.busy
                         and self.where.get((int(p[0]), int(p[1]))) == s["room"] and all(math.dist(p, q) >= 7 for q in placed)), None)
            if not spot:
                bad.append(f"건물 {s['id']} 을 놓을 자리가 {s['at']} 둘레에 없습니다. sites 의 at 을 방 {s['room']} 안쪽으로 옮기거나, 못 짓는 바닥(Rocky, Ruins 따위)과 얼룩을 줄이세요.")
                continue
            s["at"] = list(spot)
            placed.append(spot)
            self.busy |= self.foot(s["unit"], spot, 1)
        bad += [x for t in plan.towns for x in [self.settle_town(t)] if x]
        self.goals = placed + [t["at"] for t in plan.towns]
        block = set().union(*(self.foot(s["unit"], s["at"]) for s in plan.sites), *(self.foot(u, at) for t in plan.towns for u, *at in t["placed"] if plan.stat(u)["place_w"] > 1)) if placed else set()
        for key, unit in plan.keeper.items():            # 건물을 세워 둔 자리는 길로 치지 않는다
            if plan.stat(unit)["place_w"] * plan.stat(unit)["place_h"] > 1:
                for at in [plan.spots()[key]] + ((plan.field or {}).get("at", []) if key == "heal" else []):
                    block |= self.foot(unit, at)
                    self.busy |= self.foot(unit, at, 1)
        # 지키는 적과 장식 건물은 벼랑에 붙인다. 길 가운데는 비운다
        plan.posts, plan.clutter, spread = [], [], []
        for r in d["rooms"]:
            wants = [("guard", k) for k, n in (r["guards"] or {}).items() for _ in range(int(n))] + [("wall", None)] * r["clutter"]
            if not wants:
                continue
            self.rng.shuffle(wants)
            spots = [c for c in self.far if self.where[c] == r["id"] and self.wall[c] in (2, 3) and math.dist(c, start) > 14 and not self.pinched(c)]
            self.rng.shuffle(spots)
            for kind, key in wants:
                for c in spots:
                    unit = plan.foes[key]["unit"] if kind == "guard" else plan.walls[len(plan.clutter) % len(plan.walls)]
                    s, f = plan.stat(unit), self.foot(unit, c)
                    if any(math.dist(c, q) < 4.4 for q in spread) or any(math.dist(c, q) < 4 for q in self.keep + placed):
                        continue
                    if f & self.busy or not (self.fits(f) if s["place_w"] * s["place_h"] > 1 else f <= self.far):
                        continue
                    if unit == "Protoss Photon Cannon":              # 파일런이 곁에 있어야 쏜다
                        side = next((q for q in ((c[0] + 2, c[1]), (c[0] - 2, c[1]), (c[0], c[1] + 2), (c[0], c[1] - 2)) if self.fits(e := self.foot("Protoss Pylon", q)) and not e & (self.busy | f)), None)
                        if not side:
                            continue
                        plan.clutter.append(("Protoss Pylon", *side))
                        self.busy |= self.foot("Protoss Pylon", side)
                    spread.append(c)
                    self.busy |= self.foot(unit, c, 1)
                    (plan.posts.append((key, *c)) if kind == "guard" else plan.clutter.append((unit, *c)))
                    break
        self.open_up(plan, block)
        # 떼는 트인 자리에 고르게
        plan.hordes, taken = [], []
        for r in d["rooms"]:
            groups = [g["foes"] for g in r["laid"] for _ in range(int(g["groups"]))]
            spots = [c for c in self.far if self.where[c] == r["id"] and self.wall[c] >= 3 and c not in self.busy and math.dist(c, start) > 14
                     and all(math.dist(c, q) > 3 for q in self.keep) and all(math.dist(c, q) > 3.2 for q in placed)]
            self.rng.shuffle(spots)
            self.rng.shuffle(groups)
            for apart in (6, 5, 4, 3, 2):
                for c in spots:
                    if not groups:
                        break
                    if all(math.dist(c, q) >= apart for q in taken):
                        plan.hordes.append({"at": list(c), "room": r["id"], "foes": groups.pop()})
                        taken.append(c)
            if groups:
                bad.append(f"방 {r['id']} 이 좁아 깔린 떼 {len(groups)}무리를 못 놓았습니다. rooms 의 laid.groups 를 줄이거나 방을 넓히세요.")
        plan.hordes.sort(key=lambda g: self.home.get((g["at"][0] * 2, g["at"][1] * 2), 0))
        return bad

    def settle_town(self, t):
        """적 기지: 벽 쪽에 미네랄, 사이에 일꾼, 나머지 둘레에 생산 건물. 못 놓으면 까닭."""
        import plan as P
        hall, (cx, cy), room = P.HALLS[t["race"]], t["at"], self.room_of((int(t["at"][0]), int(t["at"][1])))
        core = self.foot(hall, t["at"])
        if not self.fits(core) or core & self.busy:
            return f"적 기지 {t['name']} 의 본진 건물을 {t['at']} 에 못 놓습니다. 지을 수 있는 넓은 바닥으로 옮기세요."
        out, used = [(hall, cx, cy)], self.foot(hall, t["at"], 1)
        x0, y0, x1, y1 = (f(c[i] for c in core) for f, i in ((min, 0), (min, 1), (max, 0), (max, 1)))
        gap = lambda cells: min(max(x0 - a, a - x1, y0 - b, b - y1, 0) for a, b in cells)
        cells = [c for c in self.far if self.where[c] == room and math.dist(c, t["at"]) < 15]
        back = max((c for c in cells if math.dist(c, t["at"]) < 9), key=lambda c: self.home.get((c[0] * 2 + 1, c[1] * 2 + 1), 0), default=(cx, cy))      # 들어오는 길의 반대쪽
        turn = lambda c: abs(math.remainder(math.atan2(c[1] - cy, c[0] - cx) - math.atan2(back[1] - cy, back[0] - cx), math.tau))

        def lay(unit, many, order, rule, pad=0):
            n = 0
            for c in order:
                if n == many:
                    break
                f = self.foot(unit, c, pad)
                if self.fits(f) and not f & (self.busy | used) and rule(self.foot(unit, c), c):
                    out.append((unit, *c))
                    used.update(self.foot(unit, c))
                    n += 1
            return n == many
        kinds = [f"Mineral Field (Type {i})" for i in (1, 2, 3)]
        ok = all([lay(kinds[i % 3], 1, sorted(cells, key=turn), lambda f, c: gap(f) == 4 and turn(c) < 1.4) or lay(kinds[i % 3], 1, sorted(cells, key=turn), lambda f, c: 4 <= gap(f) <= 6) for i in range(t["minerals"])])
        ok &= lay("Vespene Geyser", 1, sorted(cells, key=turn), lambda f, c: 4 <= gap(f) <= 7)
        ok &= lay(P.WORKERS[t["race"]], t["workers"], sorted(cells, key=turn), lambda f, c: 2 <= gap(f) <= 3)
        front = sorted(cells, key=lambda c: (-round(turn(c)), math.dist(c, t["at"])))
        for unit, n in t["buildings"].items():
            needs = self.plan.stat(unit)["name"] != "Protoss Pylon" and t["race"] == "protoss"
            ok &= lay(unit, int(n), [c for c in front if depth(self.rooms[room], *c) > 0], lambda f, c: gap(f) >= 3 and (not needs or any(u == "Protoss Pylon" and abs(c[0] - x) <= 5 and abs(c[1] - y) <= 3 for u, x, y in out)), 1)
        t["placed"] = out
        self.busy |= used | {c for c in cells if math.dist(c, t["at"]) < 11}        # 둘레에는 포탑과 장식을 안 놓는다. 컴퓨터가 지을 자리다
        return None if ok else f"적 기지 {t['name']} 둘레가 좁아 미네랄, 일꾼, 건물이 다 안 들어갑니다. 방을 넓히거나 수를 줄이세요."

    def nudge(self):
        """서 있는 사람과 적이 나오는 자리가 벽에 걸리면 가까운 빈 땅으로 조금 옮긴다."""
        d = self.d
        spots = [(d["home"], k) for k in ("start", "heal", "exchange", "hero") if d["home"][k]] + [(d["recruit"][k], "at") for k in ("draw", "merge") if d["recruit"][k]]
        spots += [((d["heal"]["field"] or {})["at"], i) for i in range(len((d["heal"]["field"] or {}).get("at", [])))] + [(t, "at") for t in d["traps"] + d["raids"]]
        spots += [(d["jump"], "at")] + [(t, "at") for t in d["jump"]["to"]] if d["jump"] else []
        spots += [(d["end"]["boss"], "at")] if d["end"]["boss"] else []
        for box_, key in spots:
            x, y = box_[key]
            room = 1 if box_ is d["home"] or box_ in (d["recruit"]["draw"], d["recruit"]["merge"], d["jump"]) else 2
            if self.wall.get((int(x), int(y)), 0) > room:
                continue
            near_ = [c for a in range(-5, 6) for b in range(-5, 6) if self.wall.get(c := (int(x) + a, int(y) + b), 0) > room]
            if near_:
                cx, cy = min(near_, key=lambda c: math.dist(c, (x, y)))
                box_[key] = [cx + .5, cy + .5]

    def pinched(self, c):
        return max((self.wall.get((c[0] + a, c[1] + b), 0) for a in range(-4, 5) for b in range(-4, 5)), default=0) < 4

    def open_up(self, plan, block):
        """장식 건물과 포탑이 길을 막으면 막는 것부터 뺀다."""
        rows = [("p", q) for q in plan.posts] + [("c", q) for q in plan.clutter]
        self.rng.shuffle(rows)
        cells = lambda row: self.foot(plan.foes[row[1][0]]["unit"] if row[0] == "p" else row[1][0], row[1][1:])
        kept, shut = [], set(block)
        for i in range(0, len(rows), 6):
            part = rows[i:i + 6]
            if self.reaches(shut.union(*map(cells, part))):
                kept += part
                shut |= set().union(*map(cells, part))
                continue
            for row in part:
                if self.reaches(shut | cells(row)):
                    kept.append(row)
                    shut |= cells(row)
        plan.posts, plan.clutter = ([q for k, q in kept if k == what] for what in "pc")
        # 곁의 파일런이 빠진 포토 캐논은 쏘지 못하니 같이 뺀다
        pylons = [(x * 32, y * 32) for u, x, y in plan.clutter if u == "Protoss Pylon"]
        plan.posts = [q for q in plan.posts if plan.foes[q[0]]["unit"] != "Protoss Photon Cannon" or bw.lit((q[1] * 32, q[2] * 32), pylons)]

    def reaches(self, shut):
        """건물을 놓은 뒤에도 모든 목표 곁까지 갈 수 있는가."""
        cut = {(x * 2 + a, y * 2 + b) for x, y in shut for a in range(-1, 3) for b in range(-1, 3)}
        got = flood(self.home.keys() - cut, self.cell(self.d["home"]["start"]))
        return all(any((round(x * 2) + a, round(y * 2) + b) in got for a in range(-9, 10) for b in range(-9, 10)) for x, y in self.goals)

    # --- 검사 ---

    def check(self):
        """걸어가는 거리 {이름: 타일, (건물, 건물): 타일} 와 잘못들."""
        d, plan, bad, far = self.d, self.plan, [], {}
        cheap = self.room_to_build()
        if cheap:
            bad.append(f"회복·환전 구역에 {cheap[0][0]} 을 지을 자리가 남았습니다: {cheap[0][1]}. 벙커 뒤에서 거저 버틸 수 있습니다.")
        spots = {s["id"]: s["at"] for s in plan.sites}
        named = {**spots, "환전": d["home"]["exchange"], "회복": d["home"]["heal"], **{f"매복 {i}": t["at"] for i, t in enumerate(d["traps"], 1)},
                 **{f"밖의 회복 {i}": p for i, p in enumerate((d["heal"]["field"] or {}).get("at", []), 1)}, **{f"습격 {i}": r["at"] for i, r in enumerate(d["raids"], 1)}}
        for k in ("hero",):
            if d["home"][k]:
                named["영웅 자리"] = d["home"][k]
        for k in ("draw", "merge"):
            if d["recruit"][k]:
                named[k] = d["recruit"][k]["at"]
        if d["end"]["boss"]:
            named["보스 자리"] = d["end"]["boss"]["at"]
        named.update({"jump": d["jump"]["at"], **{f"순간이동 {t['name']}": t["at"] for t in d["jump"]["to"]}} if d["jump"] else {})
        named.update({f"적 기지 {t['name']}": t["at"] for t in plan.towns})
        cells = {k: self.cell(at) for k, at in named.items()}
        for k, c in cells.items():
            if c in self.home:
                far[k] = self.home[c] / 2
            else:
                bad.append(f"시작 구역에서 {k} 까지 길이 끊겼습니다. 그 방으로 가는 길(rooms 의 from, via, width, ramp)이나 자리를 고치세요. --land 로 지형을 볼 수 있습니다.")
        for name, zone in zones(d).items():
            if self.cell(zone["at"]) in flood(self.thin, self.cell(d["home"]["start"])):
                bad.append(f"{name} 구역이 시작 구역과 이어졌습니다. 벽으로 떨어뜨리세요({name}.at).")
        for r in d["rooms"]:
            if not r["lock"]:
                continue
            x0, y0, x1, y1 = (v / 16 for v in plan.places()[f"lock-{r['id']}"])
            got = flood({c for c in self.thin if not (x0 <= c[0] <= x1 and y0 <= c[1] <= y1)}, self.cell(d["home"]["start"]))
            inside = [s["id"] for s in plan.sites if s["room"] == r["id"] and self.cell(s["at"]) in got]
            if inside or self.cell(middle(r)) in got:
                bad.append(f"방 {r['id']} 앞을 막아도 돌아서 들어갈 수 있습니다. 그 방으로 가는 길을 좁히거나 옆길을 없애세요.")
            a, b, c, e = plan.places()[f"back-{r['id']}"]
            if self.cell(((a + c) / 64, (b + e) / 64)) not in got:
                bad.append(f"방 {r['id']} 앞에서 밀려나는 자리가 막힌 곳 안입니다. 앞 방에서 더 띄우세요.")
        for a in plan.sites:
            got = flood(self.wide, cells[a["id"]]) if cells[a["id"]] in self.wide else {}
            for b in plan.sites:
                far[a["id"], b["id"]] = got.get(cells[b["id"]], 200) / 2
        self.stand(bad)
        share = len(self.far) / (self.w * self.h)
        if not .12 <= share <= .85:
            bad.append(f"걸을 수 있는 땅이 맵의 {share:.0%} 입니다. 12~85% 라야 합니다. rooms 의 크기를 고치세요.")
        look = []
        for r in d["rooms"][1:]:
            if breadth(r) > 20:
                look.append(f"방 {r['id']} 의 폭이 {breadth(r):.0f}칸입니다. 벌판으로 보이기 쉽습니다.")
        return far, bad, look

    def stand(self, bad):
        """미리 놓는 유닛의 몸이 벽에 닿지 않는가, 건물이 지을 수 있는 땅에 서는가."""
        taken = {}
        for n, x, y, owner, _s in self.plan.units():
            s = self.plan.stats[n]
            if n in (101, 214) or s["flyer"]:
                continue
            if s["place_w"] * s["place_h"] > 1:
                cells = {((x - s["place_w"] * 16) // 32 + a, (y - s["place_h"] * 16) // 32 + b) for a in range(s["place_w"]) for b in range(s["place_h"])}
                if not cells <= self.build:
                    bad.append(f"{s['name']} ({x // 32},{y // 32}) 밑이 건물을 못 짓는 땅입니다.")
                clash = {taken[c] for c in cells if c in taken and taken[c] != (n, x, y)}
                if clash:
                    bad.append(f"{s['name']} ({x // 32},{y // 32}) 이 다른 건물과 겹칩니다.")
                taken.update(dict.fromkeys(cells, (n, x, y)))
            else:
                l, t, r, b = s["body"]
                if any((a, c) not in self.mini for a in range((x - l) // 8, (x + r) // 8 + 1) for c in range((y - t) // 8, (y + b) // 8 + 1)):
                    bad.append(f"{s['name']} ({x / 32:.1f},{y / 32:.1f}) 의 몸이 벽에 닿습니다. 자리를 옮기세요.")


def dress(ground, plan):
    """바위와 풀. 적이 나오는 자리와 유닛 둘레에는 걸리는 것을 놓지 않는다. 놓은 수."""
    cli, d, w, h = ground.cli, plan.d, ground.w, ground.h
    kinds, walk, tiles = scmap.group_terrain_name(ground.number), scmap.doodad_walk_table(ground.number), scmap.tileset_tiles(cli, ground.number)
    grid, pool, rows, rng = cli.tiles(0, 0, w, h), {}, [], ground.rng
    for one in cli.doodad_catalogue():
        if one["w"] * one["h"] <= 30:
            pool.setdefault((one["kind"], bool(walk.get(one["id"], {}).get("walk"))), []).append(one)
    round_ = lambda x, y, k: {(int(x) + a, int(y) + b) for a in range(-k, k + 1) for b in range(-k, k + 1)}
    used = set(ground.ramps).union(*(round_(x // 32, y // 32, 3) for n, x, y, *_ in plan.units() if n != 101))
    births = [g["at"] for g in plan.hordes] + [t["at"] for t in d["traps"]] + [r["at"] for r in d["raids"]] + ([d["end"]["boss"]["at"]] if d["end"]["boss"] else [])
    used |= set().union(*(round_(*p, 2) for p in births), set())
    births = set().union(*(round_(*p, 4) for p in births), set())
    lines, spots = [r[2] for r in roads(d["rooms"])], [(x, y) for x in range(1, w - 1) for y in range(1, h - 1)]
    rng.shuffle(spots)
    for x, y in spots:
        if len(rows) >= d["land"]["doodads"]:
            break
        kind, solid = kinds.get(grid[y][x] >> 4), not tiles[grid[y][x]][1]
        calm = solid or (x, y) not in ground.far
        choice = pool.get((kind, True), []) + (pool.get((kind, False), []) if calm else [])
        if not choice or not calm and any(near((x, y), line) < 2 for line in lines):
            continue
        for one in rng.sample(choice, min(4, len(choice))):
            cells = {(x + i, y + j) for i in range(one["w"]) for j in range(one["h"])}
            if not cells & used and not (not walk.get(one["id"], {}).get("walk") and cells & births) and all(b < h and a < w and kinds.get(grid[b][a] >> 4) == kind for a, b in cells):
                rows.append(f"doodad {x * 32 + one['w'] * 16} {y * 32 + one['h'] * 16} {one['id']} 0 1")
                used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
                break
    return rows
