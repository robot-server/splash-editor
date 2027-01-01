"""설계의 map.paint 를 땅으로 그리고, 다 그린 땅을 잰다. 좌표는 모두 설계에서 온다.

그리는 법은 셋이다. isom 은 번지는 붓이라 가장자리가 비스듬한 절벽이 되고, flat 은 타일을 네모로 바로 깔고, wall 은 건물 벽을 세운다. 섞어도 된다.
좌표를 믿지 않고 실제 타일을 다시 재므로, 그림만 그럴듯하고 길이 막힌 맵은 여기서 걸린다.
"""
import collections
import json
import math
import os
import random

from common import CREEP, HERE, TILESETS, RecipeError, scmap

MINI = 4                                # 타일 하나는 걷기 칸 4x4
VOID = "없음"
# 벽으로 쓰는 건물 앞면의 타일 그룹 (왼쪽, 오른쪽). 그 아래 받침 그림은 조금 걸을 수 있어 옆으로 새므로 안 쓴다
WALLS = {0: (377, 370), **{n: (433, 426) for n in (4, 5, 6, 7)}}
STANDS, FRONT = 30, 10                  # 유닛이 설 칸과, 사거리마다 길에 닿는 칸이 적어도 이만큼


def segment(x, y, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / ((dx * dx + dy * dy) or 1)))
    return math.hypot(x - a[0] - t * dx, y - a[1] - t * dy)


def along(x, y, line, closed=False):
    """꺾은선까지의 거리."""
    return min(segment(x, y, a, b) for a, b in zip(line, line[1:] + (line[:1] if closed else [])))


def inside(x, y, poly):
    hit = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            hit = not hit
    return hit


def within(b, x, y, pad=0):
    return b[0] - pad <= x < b[2] + pad and b[1] - pad <= y < b[3] + pad


class Painter:
    def __init__(self, plan, cli):
        self.p, self.cli, self.map = plan, cli, plan.d["map"]
        self.w, self.h = self.map["size"]
        self.ts, self.rng = TILESETS[self.map["tileset"]], random.Random(self.map["seed"])
        self.kinds, self.strokes = {k.lower(): v for k, v in cli.terrain_types().items()}, []
        self.sway = [(self.rng.uniform(.2, .55), self.rng.uniform(.2, .55), self.rng.uniform(0, 6.3)) for _ in range(4)]

    # --- 모양 ---

    def frames(self, on):
        """좌표의 바탕마다 [(맵의 자리 → 그 바탕의 자리, 덮는 네모)]."""
        p, out = self.p, []
        if on == "map" or on == "field" and not p.each:
            return [(lambda x, y: (x, y), (0, 0, self.w, self.h))]
        if on in ("arena", "gift"):
            (ax, ay), (w, h) = p.d[on]["at"], p.d[on]["size"]
            return [(lambda x, y: (x - ax, y - ay), (ax, ay, ax + w, ay + h))]
        if on == "annex":
            return [(lambda x, y, ax=b[0], ay=b[1]: (x - ax, y - ay), tuple(b)) for b in p.d["annex"]]
        d = p.d[on]
        for s in d["spots"]:
            (ax, ay), size, how = s["at"], d["size"], s.get("flip", "")
            out.append((lambda x, y, ax=ax, ay=ay, size=size, how=how: p.flip(size, how, x - ax, y - ay), (ax, ay, ax + size[0], ay + size[1])))
        return out

    def rooms(self):
        """터, 상점, 보스 자리의 네모들. outside 가 비켜 간다."""
        p, out = self.p, [p_box for on in (["field"] if self.p.each else []) + (["hall"] if self.p.halls else []) + (["arena"] if self.p.arena else []) + (["gift"] if self.p.gift else []) + (["annex"] if self.p.d["annex"] else []) for _f, p_box in self.frames(on)]
        return out

    def shape(self, x):
        """칠할 것 하나 → (x, y) 가 안인지 보는 함수. y 를 down 만큼 밀고 wobble 만큼 흔든다."""
        pad, tests = (lambda a, b: x["wobble"] * sum(math.sin(p * a + q * b + r) for p, q, r in self.sway) / 2) if x["wobble"] else (lambda a, b: 0), []
        if x["box"]:
            boxes = x["box"] if isinstance(x["box"][0], (list, tuple)) else [x["box"]]
            tests.append(lambda a, b, s: any(within(q, a, b, s) for q in boxes))
        if x["oval"]:
            cx, cy, rx, ry, *more = x["oval"]
            n = more[0] if more else 2
            tests.append(lambda a, b, s: (abs(a - cx) / max(.1, rx + s)) ** n + (abs(b - cy) / max(.1, ry + s)) ** n <= 1)
        if x["line"]:
            line, half = [tuple(q) for q in x["line"]], (x["width"] or 4) / 2
            tests.append(lambda a, b, s: along(a, b, line, x["closed"]) <= half + s)
        if x["poly"]:
            poly = [tuple(q) for q in x["poly"]]
            tests.append(lambda a, b, s: inside(a, b, poly) != (s > 0 and along(a, b, poly, True) < s) if s <= 0 else inside(a, b, poly) or along(a, b, poly, True) < s)
        if x["road"]:
            roads = [([tuple(q) for q in r["points"]], r["loop"]) for r in self.p.roads]
            tests.append(lambda a, b, s: min(along(a, b, line, loop) for line, loop in roads) <= x["road"] / 2 + s)
        if x["outside"] is not None:
            rooms = self.rooms()
            tests.append(lambda a, b, s: not any(within(r, a, b, x["outside"] + s) for r in rooms))
        if len(tests) != 1:
            raise RecipeError(f"map.paint: 모양은 box, oval, line, poly, road, outside 가운데 하나만 적습니다: {x}")
        return lambda a, b: tests[0](a, b - x["down"], pad(a, b))

    def cells(self, x, step=1):
        """모양 안의 칸들."""
        on, test = "field" if x["road"] and self.p.each else x["on"] if not x["road"] else "map", self.shape(x)
        out = []
        for to, (x0, y0, x1, y1) in self.frames(on):
            left = math.floor(x0) + (math.floor(x0) % 2 if step == 2 else 0)
            for cy in range(max(0, math.floor(y0)), min(self.h, math.ceil(y1))):
                for cx in range(max(0, left), min(self.w, math.ceil(x1)), step):
                    if test(*to(cx + step / 2, cy + .5)):
                        out.append((cx, cy))
        return out

    # --- 칠하기 ---

    def paint(self):
        for i, x in enumerate(self.map["paint"]):
            if x["on"] in ("hall", "arena", "gift", "annex") and not self.p.d[x["on"]] or x["on"] not in ("map", "field", "hall", "arena", "gift", "annex"):
                raise RecipeError(f"map.paint[{i}].on: map, field, hall, annex, arena, gift 가운데 이 설계에 있는 것을 적으세요")
            try:
                {"isom": self.isom, "flat": self.flat, "wall": self.wall}[x["how"]](x)
            except KeyError:
                raise RecipeError(f"map.paint[{i}].how: isom, flat, wall 가운데 고르세요")
        self.flush()
        return self

    def isom(self, x):
        kind = self.kinds.get(str(x["terrain"]).lower())
        if kind is None:
            raise RecipeError(f"map.paint: 이 타일셋에 없는 지형 {x['terrain']}. 있는 것: {', '.join(self.kinds)}")
        self.strokes += [(cx, cy, kind, 1) for cx, cy in self.cells(x, 2)]

    def flush(self):
        """모아 둔 붓질을 맵에 놓는다. 절벽은 그림마다 걸을 수 있는 칸이 달라, 씨앗으로 다시 뽑아 늘 같은 맵이 나오게 한다."""
        if self.strokes:
            self.cli.isom_batch(self.strokes)
            self.strokes = []
            scmap.settle_tile_variants(self.cli, self.ts, self.rng.random())

    def flat(self, x):
        self.flush()
        name, rows = x["terrain"], self.cli.tiles(0, 0, self.w, self.h)
        if name != VOID:
            names = scmap.group_terrain_name(self.ts)
            pair = [g for g, n in sorted(names.items()) if n.lower() == str(name).lower()][:2]
            pool = scmap._pair_variants(scmap.tileset_tiles(self.cli, self.ts), *pair) if len(pair) == 2 else []
            if not pool:
                raise RecipeError(f"map.paint: 네모로 깔 수 없는 지형 {name}. 있는 것: {', '.join(sorted(set(names.values())))}, {VOID}")
            plain = [v for v in pool if v < 5] or pool       # 뒤 번호는 얼룩이 있는 무늬라 드물게만 쓴다
        seed = self.rng.random()
        for cx, cy in self.cells(x):
            rng = random.Random(f"{seed}:{cx // 2}:{cy}")      # 바닥 그림은 가로 두 칸이 한 짝이라 같은 번호를 쓴다
            rows[cy][cx] = 0 if name == VOID else pair[cx % 2] << 4 | rng.choice(plain if rng.random() < .9 else pool)
        self.cli.paste_tiles(0, 0, rows)

    def wall(self, x):
        """건물 벽. 왼쪽 끝과 너비가 짝수가 되게 칸을 맞춘다."""
        self.flush()
        if self.ts not in WALLS:
            raise RecipeError(f"map.paint: {self.map['tileset']} 에는 건물 벽이 없습니다. flat 으로 {VOID} 을 깔거나 isom 절벽을 쓰세요")
        left, right = WALLS[self.ts]
        tiles, rows = scmap.tileset_tiles(self.cli, self.ts), self.cli.tiles(0, 0, self.w, self.h)
        looks = [v for v in range(16) if all(tiles.get(g << 4 | v) and not tiles[g << 4 | v][4] for g in (left, right))][:4]
        own = {(cx // 2, cy) for cx, cy in self.cells(x)}
        look = {cx: self.rng.choice(looks) for cx in sorted({c for c, _y in own})}
        for cx, cy in own:
            for i, g in ((0, left), (1, right)):
                if 2 * cx + i < self.w:
                    rows[cy][2 * cx + i] = g << 4 | look[cx]
        self.cli.paste_tiles(0, 0, rows)

    def dress(self, keep):
        """keep 의 칸을 피해 걷기를 안 막는 두대드를 흩는다. 벽과 절벽 가까운 곳부터 채운다."""
        with open(os.path.join(HERE, "data", "doodads.json"), encoding="utf-8") as f:
            stock = json.load(f).get(scmap._TS_NAMES[self.ts], {})
        names, table = scmap.group_terrain_name(self.ts), scmap.tileset_tiles(self.cli, self.ts)
        rows, rng, taken = self.cli.tiles(0, 0, self.w, self.h), self.rng, set(keep)
        full = [[table.get(t, (0,) * 5)[4] == 0xffff for t in row] for row in rows]
        edge = lambda x, y: any(not full[j][i] for j in range(max(0, y - 2), min(self.h, y + 3)) for i in range(max(0, x - 2), min(self.w, x + 3)))
        spots = [(x, y) for y in range(self.h) for x in range(0, self.w, 2) if full[y][x]]
        rng.shuffle(spots)
        spots.sort(key=lambda s: not edge(*s))
        used, want = 0, self.map["dress"] * self.w * self.h
        for x, y in spots[::2]:
            kind = names.get(rows[y][x] >> 4)
            if used >= want or not stock.get(kind):
                continue
            cells = [(x + i, y + j, t) for i, j, t in rng.choice(stock[kind])]
            if all(0 <= i < self.w and 0 <= j < self.h and (i, j) not in taken and full[j][i] and names.get(rows[j][i] >> 4) == kind for i, j, _ in cells):
                for i, j, t in cells:
                    rows[j][i] = t
                taken |= {(i, j) for i, j, _ in cells}
                used += len(cells)
        self.cli.paste_tiles(0, 0, rows)
        scmap.scatter_tile_variants(self.cli, self.ts, rng)
        # 절벽 그림을 섞다 보면 걸어 오르는 비탈 그림이 끼어든다. 걷기가 달라진 칸은 되돌린다
        now = self.cli.tiles(0, 0, self.w, self.h)
        same = lambda a, b: a == b or table.get(a) is not None and table.get(a) == table.get(b)
        self.cli.paste_tiles(0, 0, [[b if same(a, b) else a for a, b in zip(p, q)] for p, q in zip(rows, now)])


# --- 재기 ---

class Ground:
    """다 그린 땅의 걷기 격자와, 모의에 넘길 자리. faults 는 거절할 것, notes 는 알릴 것."""

    def __init__(self, plan, cli):
        self.p, self.cli = plan, cli
        self.w, self.h = plan.d["map"]["size"]
        ts = TILESETS[plan.d["map"]["tileset"]]
        self.rows, table = cli.tiles(0, 0, self.w, self.h), scmap.tileset_tiles(cli, ts)
        self.high = [[table.get(t, (0,))[0] for t in row] for row in self.rows]
        self.can = [[bool(table.get(t, (0, 0, 0))[2]) for t in row] for row in self.rows]
        self.grid = scmap.walk_grid(cli, ts, 0, 0, self.w, self.h)
        self.room = self.clear()
        self.names, self.faults, self.notes = scmap.group_terrain_name(ts), [], []
        self.road = []                                        # 길로 나갈 수 있는 맵에서 길 위의 칸
        self.seats, self.air, self.cover = {}, {}, {}       # 사람마다 유닛이 설 칸, 나는 유닛이 뜰 칸 / 사거리마다 덮는 길의 몫
        self.measure()

    def clear(self):
        """걷기 칸마다 가장 가까운 막힌 곳까지의 거리. 0 이면 못 걷는다."""
        high, wide = len(self.grid), len(self.grid[0])
        out = [[0] * (wide + 2) for _ in range(high + 2)]
        for y in range(1, high + 1):
            up, row, src = out[y - 1], out[y], self.grid[y - 1]
            for x in range(1, wide + 1):
                if src[x - 1]:
                    row[x] = 1 + min(up[x - 1], up[x], up[x + 1], row[x - 1])
        for y in range(high, 0, -1):
            down, row = out[y + 1], out[y]
            for x in range(wide, 0, -1):
                if row[x]:
                    row[x] = min(row[x], 1 + min(down[x - 1], down[x], down[x + 1], row[x + 1]))
        return [row[1:-1] for row in out[1:-1]]

    def fits(self, x, y, r=1):
        """몸 반쪽이 r(걷기 칸)인 유닛이 타일 좌표 (x, y) 에 설 수 있나."""
        i, j = int(x * MINI), int(y * MINI)
        return 0 <= j < len(self.room) and 0 <= i < len(self.room[0]) and self.room[j][i] > r

    def flood(self, at, r=0):
        """그 자리에서 몸 반쪽이 r 인 유닛이 걸어갈 수 있는 걷기 칸."""
        start = scmap.nearest_walkable(self.grid, int(at[0] * MINI), int(at[1] * MINI), 4)
        if start is None or self.room[start[1]][start[0]] <= r:
            return set()
        seen, todo, room = {start}, collections.deque([start]), self.room
        while todo:
            x, y = todo.popleft()
            for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if (a, b) not in seen and 0 <= b < len(room) and 0 <= a < len(room[0]) and room[b][a] > r:
                    seen.add((a, b))
                    todo.append((a, b))
        return seen

    def spot(self, at):
        return int(at[0] * MINI), int(at[1] * MINI)

    def body(self, unit):
        """몸 반쪽의 걷기 칸 수."""
        return max(0, math.ceil(max(self.p.stats[unit]["body"]) / 8) - 1)

    def track(self, lane, r, step=.5):
        """길 가운데 선의 점들. 모의와 검사가 함께 쓴다."""
        pts, out = self.p.points(lane, r), []
        for a, b in zip(pts, pts[1:] + (pts[:1] if self.p.roads[r]["loop"] else [])):
            n = max(1, round(math.dist(a, b) / step))
            out += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
        return out

    def busy(self):
        """건물과 비콘이 차지해 유닛이 못 서거나 서면 안 되는 네모들(타일)."""
        p, out = self.p, []
        for q in p.humans:
            out += [(x - p.stats[u]["place_w"] / 2, y - p.stats[u]["place_h"] / 2, x + p.stats[u]["place_w"] / 2, y + p.stats[u]["place_h"] / 2) for u, (x, y) in p.props(q)]
        loc = p.locations()
        for n in p.lanes:
            out += [(x - p.stats[v["unit"]]["place_w"] / 2, y - p.stats[v["unit"]]["place_h"] / 2, x + p.stats[v["unit"]]["place_w"] / 2, y + p.stats[v["unit"]]["place_h"] / 2) for k, v in p.units.items() for x, y in p.posts(n, k)]
        return out + [b for k, b in loc.items() if k.split(" ")[-1] in ("mix", "sell", "hold", "send", "give") and k[0] == "L"]

    def measure(self):
        p, bad = self.p, self.faults
        walkers = [f["unit"] for f in p.foes.values() if not p.stats[f["unit"]]["flyer"]]
        big = max((self.body(u) for u in walkers), default=0)
        ground, homes = {}, {}
        for n in p.lanes:
            who = f"{n}번 터" if p.each else "길"
            ground[n] = set()
            for r in range(len(p.roads)):
                pts = self.track(n, r, .25)
                if walkers:
                    stuck = next((q for q in pts if not self.fits(*q, big)), None)
                    if stuck:
                        bad.append(f"field.roads[{r}]: {who} 의 길이 ({stuck[0]:.0f}, {stuck[1]:.0f}) 에서 막혔거나 좁습니다. 가장 큰 적이 지나려면 둘레 {(big + 1) / 4:.1f}칸이 트여야 합니다. map.paint 의 길을 넓히거나 점을 옮기세요")
                    ground[n] |= self.flood(pts[0])
        for q in p.humans:
            homes[q] = self.flood(p.drop(q))
            if not self.fits(*p.drop(q), 2):
                bad.append(f"field.drop: {q}번 사람의 유닛이 나오는 자리 {tuple(round(v) for v in p.drop(q))} 가 좁거나 막혔습니다. 터 안의 트인 곳으로 옮기세요")
            if not p.open and not p.fence and homes[q] & ground[p.lane(q)]:
                bad.append(f"field: {q}번 사람의 터에서 길로 걸어 나갈 수 있습니다. 유닛이 길을 막습니다. 사이를 절벽이나 못 걷는 땅으로 끊거나, 일부러면 field.open 을 1(나가서 싸운다)이나 2(나가면 돌려보낸다)로 하세요")
        for a in p.humans if p.each else ():
            for b in p.humans:
                if a < b and homes[a] & homes[b]:
                    bad.append(f"field.spots: {a}번과 {b}번의 터가 걸어서 이어집니다. 사이를 막으세요")
        self._halls(homes, ground)
        self._bases(homes, ground)
        loc = p.locations()
        for key in ("mix", "sell", "hold", "send", "give"):
            for n in p.lanes:
                b = loc.get(f"L{n} {key}")
                q = n if p.each else 1
                if b and self.spot(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)) not in homes[q]:
                    bad.append(f"{key} 비콘: {n}번 터에서 걸어갈 수 없습니다. 유닛이 나오는 곳과 이어진 땅에 두세요")
        for q in p.humans:
            for u, (x, y) in p.props(q):
                w, h = p.stats[u]["place_w"], p.stats[u]["place_h"]
                if not all(self.grid[j * MINI + 1][i * MINI + 1] for j in range(math.floor(y - h / 2), math.ceil(y + h / 2)) for i in range(math.floor(x - w / 2), math.ceil(x + w / 2)) if 0 <= i < self.w and 0 <= j < self.h):
                    bad.append(f"{u}: {q}번 사람의 건물이 ({x:.0f}, {y:.0f}) 에서 못 걷는 땅에 걸칩니다. annex 의 네모나 칠한 땅을 고치세요")
        if not bad:
            self._seats(homes)
        self._looks()

    def _halls(self, homes, ground):
        p = self.p
        shut = set().union(*homes.values(), *ground.values())
        loc = p.locations()
        for n in range(1, len(p.halls) + 1):
            floor = self.flood(p.desk(p.halls[n - 1][0]))
            if floor & shut:
                self.faults.append(f"hall.spots[{n - 1}]: 상점이 터나 길과 걸어서 이어집니다. 사이를 막으세요")
            for k, b in loc.items():
                if k.startswith(f"H{n} ") or k.endswith(" desk") and int(k[1:].split()[0]) in p.halls[n - 1]:
                    at = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                    if self.spot(at) not in floor or not self.fits(*at, 2):
                        self.faults.append(f"hall: {k} 자리({at[0]:.0f}, {at[1]:.0f})로 걸어갈 수 없거나 좁습니다. 상점의 바닥을 넓히거나 자리를 안쪽으로 옮기세요")
        for q, b in enumerate(p.d["annex"], 1):            # 건물 땅은 어디와도 걸어서 안 이어진다
            near = {(i, j) for j in range(int(b[1] * MINI), int(b[3] * MINI)) for i in range(int(b[0] * MINI), int(b[2] * MINI))}
            if near & shut or any(near & self.flood(p.desk(who[0])) for who in p.halls):
                self.faults.append(f"annex[{q - 1}]: 건물 땅이 터나 길, 상점과 걸어서 이어집니다. 사이를 비우거나 막으세요")
        if p.gift:
            (x, y), floor = p.gift["at"], self.flood((p.gift["at"][0] + p.gift["enter"][0], p.gift["at"][1] + p.gift["enter"][1]))
            if not floor or floor & shut:
                self.faults.append("gift: 선물 방이 막혔거나 터나 길과 걸어서 이어집니다. 방 바닥을 칠하고 사이를 막으세요")
            self.faults += [f"gift.pads[{i}]: 선물 비콘까지 걸어갈 수 없습니다" for i, (a, b) in enumerate(p.gift["pads"][:p.people]) if self.spot((x + a, y + b)) not in floor]
        if p.arena:
            need = [b["unit"] for b in p.arena["bosses"] if p.stats[b["unit"]]["flags"] & CREEP]
            spots = [p.arena_place(p.arena["boss"][0] + x, p.arena["boss"][1]) for x in (0, -12, 12)]
            if need and any(segment(*q, a, b) < 13 for q in spots for lane in p.lanes for r, road in enumerate(p.roads) for pts in [p.points(lane, r)] for a, b in zip(pts, pts[1:] + (pts[:1] if road["loop"] else []))):
                self.faults.append(f"arena: {', '.join(need)} 은 적이 그 자리를 보고 있으면 크립이 있어야 섭니다. 보스 자리를 적의 길에서 13칸 넘게 띄우거나 저그가 아닌 건물로 바꾸세요")
            for x in (-6, 6) if any(p.psi(b) for b in p.arena["bosses"]) else ():
                at = tuple(map(int, p.arena_place(p.arena["boss"][0] + x, p.arena["boss"][1])))
                if self.cli.nearest_legal("Protoss Pylon", *at, self.w, self.h) != at:
                    self.faults.append(f"arena.boss: ({at[0]}, {at[1]}) 바닥에는 보스를 켤 파일런을 못 짓습니다. 보스 자리 양옆을 건물을 지을 수 있는 바닥으로 칠하세요")
            floor = self.flood(p.arena_place(*p.arena["enter"]))
            if floor & shut:
                self.faults.append("arena: 보스가 있는 곳이 터나 길과 걸어서 이어집니다. 사이를 막으세요")
            if self.spot(p.arena_place(*p.arena["exit"])) not in floor:
                self.faults.append("arena.exit: 보낸 유닛이 돌아오는 비콘까지 걸어갈 수 없습니다")
            for k, b in p.locations().items():
                if k.startswith("arena_far") and self.spot(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)) not in floor:
                    self.faults.append(f"arena: 유닛을 흩뜨릴 구석({(b[0] + b[2]) / 2:.0f}, {(b[1] + b[3]) / 2:.0f})이 못 걷는 땅입니다. 방의 네 구석에서 5칸 안쪽까지 바닥을 칠하세요")
            for at, b in ((tuple(map(int, p.arena_place(p.arena["boss"][0] + x, p.arena["boss"][1]))), b) for x in (0, -12, 12) for b in p.arena["bosses"]):
                if self.cli.nearest_legal(b["unit"], *at, self.w, self.h) != at:
                    self.faults.append(f"arena.boss: ({at[0]}, {at[1]}) 바닥에는 {b['unit']} 을 못 지어 보스가 안 나옵니다. 그 자리와 양옆 12칸을 건물을 지을 수 있는 바닥으로 칠하세요")

    def _bases(self, homes, ground):
        """본건물과 자원이 설 자리인지, 건물로 길을 막을 수 있는지."""
        p = self.p
        if not p.build:
            return
        import base
        for q in p.humans:
            x, y = p.place(q, *p.build["bases"][q - 1]["at"])
            cells = lambda w, h: [(i, j) for j in range(round(y - h / 2), round(y + h / 2)) for i in range(round(x - w / 2), round(x + w / 2))]
            if not all(0 <= i < self.w and 0 <= j < self.h and self.can[j][i] for i, j in cells(4, 3)):
                self.faults.append(f"build.bases[{q - 1}]: 본건물 자리({x:.0f}, {y:.0f})에 건물을 못 짓습니다. 지을 수 있는 바닥으로 칠하세요")
            around = [(i, j) for i, j in cells(18, 14) if 0 <= i < self.w and 0 <= j < self.h]
            if sum(self.can[j][i] for i, j in around) < 110:
                self.faults.append(f"build.bases[{q - 1}]: 본건물 둘레에 지을 수 있는 칸이 {sum(self.can[j][i] for i, j in around)}칸뿐입니다. 건물이 열 채쯤 서게 바닥을 넓히세요")
            ore, wells = base.mines(p, q)
            for kind, rows, w, h in (("미네랄", ore, 2, 1), ("가스", wells, 4, 2)):
                for a, b in rows:
                    if not all(0 <= i < self.w and 0 <= j < self.h and self.grid[j * MINI + 1][i * MINI + 1] for j in range(round(b - h / 2), round(b + h / 2)) for i in range(round(a - w / 2), round(a + w / 2))):
                        self.faults.append(f"build.bases[{q - 1}]: {kind} 자리({a:.0f}, {b:.0f})가 못 걷는 땅이나 맵 밖입니다. 본건물을 옮기거나 back 을 바꾸세요")
                        break
            if self.spot((x, y + 2.5)) not in homes[q] and self.spot((x, y - 2.5)) not in homes[q]:
                self.faults.append(f"build.bases[{q - 1}]: 본건물에서 field.drop 으로 걸어갈 수 없습니다. drop 을 기지와 이어진 땅에 두세요")
        if p.open:
            way = {(int(x), int(y)) for n in p.lanes for r in range(len(p.roads)) for x, y in self.track(n, r, .5)}
            soft = [c for c in way if self.can[c[1]][c[0]]]
            if len(soft) > len(way) * .05:
                self.faults.append(f"map.paint: 길에 건물을 지을 수 있습니다({soft[0]}). 적을 막아 세울 수 있으니 길은 못 짓는 지형으로 까세요")

    def _seats(self, homes):
        """사람마다 유닛이 설 수 있는 타일과, 사거리마다 길이 얼마나 덮이는지."""
        p, busy = self.p, self.busy()
        ranges = sorted({(g["range"] + 15) // 32 for k in p.fighters if not p.stat(k)["flyer"] for g in p.guns(k)})
        tracks = {n: [q for r in range(len(p.roads)) for q in self.track(n, r, 1)] for n in p.lanes}
        share = {t: [] for t in ranges}
        done = {}
        for q in p.humans:
            twin = next((a for a in done if done[a] is not None and not p.each and homes[a] == homes[q]), None)
            if twin:                                       # 한 땅을 함께 쓰면 잰 것도 같다
                self.seats[q], self.air[q], done[q] = self.seats[twin], self.air[twin], None
                continue
            done[q] = True
            cells = collections.Counter((x // MINI, y // MINI) for x, y in homes[q] if self.room[y][x] > 1)
            self.seats[q] = [(x + .5, y + .5) for (x, y), n in cells.items() if n >= 8 and not any(within(b, x + .5, y + .5) for b in busy)]
            if p.fence:                                    # 길에 들어서면 돌려보내니 길 밖에만 선다
                out = [b for r in range(len(p.roads)) for b, _to in p.strips(p.lane(q), r)]
                self.seats[q] = [c for c in self.seats[q] if not any(within(b, *c, .5) for b in out)]
            if p.open:                                     # 길 위의 칸은 짧은 무기만 쓴다
                wide = max(r["width"] for r in p.roads) / 2 + .5
                close = {c for c in self.seats[q] if min(along(*c, p.points(p.lane(q), r), p.roads[r]["loop"]) for r in range(len(p.roads))) <= wide}
                self.road, self.seats[q] = sorted(close), [c for c in self.seats[q] if c not in close]
            if len(self.seats[q]) < STANDS:
                self.faults.append(f"field: {q}번 사람의 유닛이 설 칸이 {len(self.seats[q])}개뿐입니다. {STANDS}개가 넘게 터를 넓히세요")
            way = tracks[p.lane(q)]
            b = p.box(q, [0, 0, *p.d["field"]["size"]]) if p.each else (0, 0, self.w, self.h)
            self.air[q] = [(x + 1, y + 1) for y in range(int(b[1]), int(b[3]), 2) for x in range(int(b[0]), int(b[2]), 2)] if any(p.stat(k)["flyer"] for k in p.fighters) else []
            lows = collections.Counter(self.high[int(y)][int(x)] for x, y in way).most_common(1)[0][0]
            if self.seats[q] and not p.sky and collections.Counter(self.high[int(y)][int(x)] for x, y in self.seats[q]).most_common(1)[0][0] < lows:
                self.notes.append(f"{q}번 사람의 터가 길보다 낮습니다. 올려 쏘면 절반 가까이 빗나갑니다. 터를 같은 높이나 더 높은 땅에 두는 것이 좋습니다")
            for t in ranges:
                thin = max(1, len(self.seats[q]) // 1500)
                hit = sorted((sum(math.dist(c, w) <= t + .4 for w in way) for c in self.seats[q][::thin]), reverse=True)
                good = sum(h >= 3 for h in hit) * thin
                share[t].append(sum(hit[:16]) / 16 / len(way))
                who = lambda air: [p.name(k) for k in p.fighters if not p.stat(k)["flyer"] and p.weapon(k, air) and (p.weapon(k, air)["range"] + 15) // 32 == t and (not air or p.weapon(k))]
                if good < FRONT and not (p.open and t < 3):
                    main = who(False) or [p.name(k) for k in p.fighters if not p.weapon(k) and (p.weapon(k, True)["range"] + 15) // 32 == t]
                    if main:
                        self.faults.append(f"field: 사거리 {t}칸 유닛({', '.join(main)})이 길에 닿는 자리가 {good}칸뿐입니다({FRONT}칸 넘게). 길을 터에 붙이거나, 사이의 절벽을 얇게 하거나(flat 의 {VOID} 으로 한 칸), 사거리가 긴 유닛을 쓰세요. isom 절벽은 4칸쯤이라 사거리 6부터 닿습니다")
                    elif p.sky and q == 1 and who(True):
                        self.notes.append(f"{', '.join(who(True))} 의 하늘 사거리 {t}칸이 길에 거의 안 닿습니다. 나는 적은 다른 유닛이 잡아야 합니다")
        for t, got in share.items() if p.each else ():
            if min(got) > .02 and (max(got) - min(got)) / max(got) > (.3 if t <= 4 else .15):
                self.faults.append(f"field.spots: 사거리 {t}칸으로 덮는 길이 터마다 {min(got):.0%}~{max(got):.0%} 로 다릅니다. isom 은 at 의 가로를 4의 배수로, 세로는 짝수로 맞추면 같은 모양이 나옵니다")
        self.cover = {t: sum(v) / len(v) for t, v in share.items()}

    def _looks(self):
        total = self.w * self.h
        groups = collections.Counter(t >> 5 for row in self.rows for t in row if 1 < t >> 4 < 1024)
        many = sum(n / total >= .01 for n in groups.values())
        if many < 3:
            self.faults.append(f"map.paint: 바닥 그림이 {many}가지뿐이라 텅 비어 보입니다. 3가지가 넘게 섞으세요")

    def keep(self):
        """두대드를 놓지 않을 칸: 길 가운데, 비콘, 건물, 나오는 곳."""
        p, out = self.p, set()
        boxes = list(self.busy()) + [b for k, b in p.locations().items() if " r" not in k and not k.endswith("zone")]
        for n in range(1, len(p.halls) + 1):               # 나눠 세우는 그림
            boxes += [(x - 1.5 - m / 2, y - 1, x + 1.5 + m / 2, y + 1) for x, y, m in p.pictures(n)]
        for q in p.humans if p.build else ():              # 본건물이 설 자리와 둘레
            x, y = p.place(q, *p.build["bases"][q - 1]["at"])
            boxes.append((x - 4, y - 3, x + 4, y + 4))
        for b in boxes:
            out |= {(x, y) for y in range(math.floor(b[1]) - 1, math.ceil(b[3]) + 1) for x in range(math.floor(b[0]) - 1, math.ceil(b[2]) + 1)}
        for n in p.lanes:
            for r in range(len(p.roads)):
                out |= {(int(x) + i, int(y) + j) for x, y in self.track(n, r, 1) for i in (-1, 0, 1) for j in (-1, 0, 1)}
        return out

    def free(self, at, unit, taken, reach=5, far=None, solid=False):
        """at 가까이에서 unit 의 몸이 벽과 taken 에 안 닿는 자리. solid 면 걷지 못하는 곳도 된다."""
        left, top, right, bottom = (v / 32 for v in self.p.stats[unit]["body"])
        spots = sorted(((at[0] + i / 2, at[1] + j / 2) for i in range(-2 * reach, 2 * reach + 1) for j in range(-2 * reach, 2 * reach + 1)), key=lambda q: (abs(math.dist(q, at) - (far or 0)), q[1]))
        for x, y in spots:
            b = (x - left - .2, y - top - .2, x + right + .2, y + bottom + .2)
            if b[0] < 0 or b[1] < 0 or b[2] >= self.w or b[3] >= self.h - 1 or any(b[0] < o[2] and o[0] < b[2] and b[1] < o[3] and o[1] < b[3] for o in taken):
                continue
            if solid or all(self.grid[j][i] for j in range(int(b[1] * MINI), int(b[3] * MINI) + 1) for i in range(int(b[0] * MINI), int(b[2] * MINI) + 1)):
                return (x, y), b
        return None


def draw(plan, path, look=False):
    """설계를 땅으로 그려 (cli, Ground) 를 돌려준다."""
    d = plan.d["map"]
    cli = scmap.new_map(path, *d["size"], TILESETS[d["tileset"]], terrain=d["base"], melee=False)
    painter = Painter(plan, cli).paint()
    ground = Ground(plan, cli)
    if not ground.faults or look:
        painter.dress(ground.keep())
    return cli, ground
