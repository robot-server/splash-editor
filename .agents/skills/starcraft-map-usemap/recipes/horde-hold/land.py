"""설계의 land 를 땅으로 그리고 기지를 앉힌다. 좌표는 설계에서만 온다. 여기에는 그리는 법과 재는 법만 있다.

좌표는 타일이다. 기지의 건물 자리는 (옆, 앞) 으로 적는다. 앞은 적이 오는 쪽이고 옆은 줄을 따라가는 쪽이다.
"""
import math
import random
from collections import deque

import scmap

SIZES = (64, 96, 128, 192, 256)
FRONTS = {"아래": (0, 1), "위": (0, -1), "오른쪽": (1, 0), "왼쪽": (-1, 0)}
# 타일셋: (번호, 바닥, 언덕, 언덕 위 숲, 못, 적이 나오는 곳, 풀밭, 기지 바닥). 바닥·풀밭·기지 바닥은 지을 수 있는 땅이다
PALETTES = {
    "badlands": (0, "Dirt", "High Dirt", "High Grass", "Water", "Mud", "Grass", "Asphalt"),
    "jungle": (4, "Dirt", "High Dirt", "High Jungle", "Water", "Mud", "Jungle", "Jungle"),
    "desert": (5, "Dirt", "High Dirt", "High Sand Dunes", "Tar", "Dried Mud", "Sand Dunes", "Sand Dunes"),
    "ice": (6, "Snow", "High Snow", "High Dirt", "Water", "Grass", "Dirt", "Dirt"),
}
KINDS = {"언덕": "hill", "못": "pond", "풀밭": "grass"}
ADDON = {"Terran Factory": 2}         # 오른쪽에 애드온이 붙을 자리(타일)


class LandError(Exception):
    """이 땅에는 놀이를 앉힐 수 없다. 까닭과 고칠 방향을 적는다."""


def near(x, y, line):
    """점에서 꺾은선까지의 거리."""
    if len(line) == 1:
        return math.hypot(x - line[0][0], y - line[0][1])
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / ((dx * dx + dy * dy) or 1)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


class Land:
    def __init__(self, spec):
        self.spec = spec
        self.width, self.height = spec["size"]
        if self.width not in SIZES or self.height not in SIZES:
            raise LandError(f"맵 크기는 {SIZES} 가운데서 고릅니다: {spec['size']}")
        if spec["tileset"] not in PALETTES:
            raise LandError("타일셋은 " + ", ".join(PALETTES) + " 가운데서 고릅니다.")
        if spec["front"] not in FRONTS:
            raise LandError("front(적이 오는 쪽)는 " + ", ".join(FRONTS) + " 가운데 하나입니다.")
        self.palette = PALETTES[spec["tileset"]]
        self.tileset, self.front = self.palette[0], FRONTS[spec["front"]]
        self.bases, self.nests = [tuple(p) for p in spec["bases"]], [tuple(p) for p in spec["nests"]]
        self.seats = len(self.bases)
        if not 2 <= self.seats <= 7 or len(self.nests) != self.seats:
            raise LandError("bases 와 nests 는 자리 수만큼, 같은 개수로 적습니다(2~7자리).")
        rng = random.Random(f"land-{spec.get('seed', 1)}")
        self.waves = [(rng.uniform(.15, .5), rng.uniform(.15, .5), rng.uniform(0, 6.3)) for _ in range(5)]
        self.seed = spec.get("seed", 1)
        self.features = []
        for f in spec["features"]:
            if f["kind"] not in KINDS:
                raise LandError("features 의 kind 는 " + ", ".join(KINDS) + " 가운데 하나입니다.")
            self.features.append((KINDS[f["kind"]], [tuple(p) for p in f["line"]], f["width"]))
        self._check_row()

    def at(self, seat, side, ahead):
        """기지 기준 (옆, 앞) 을 맵 좌표로. seat 은 1부터."""
        (x, y), (fx, fy) = self.bases[seat - 1], self.front
        return x + ahead * fx + side * abs(fy), y + ahead * fy + side * abs(fx)

    def ahead(self, seat, point):
        """그 자리 기지에서 앞으로 얼마나 떨어졌나."""
        (x, y), (fx, fy) = self.bases[seat - 1], self.front
        return (point[0] - x) * fx + (point[1] - y) * fy

    def side(self, point):
        return point[0] * abs(self.front[1]) + point[1] * abs(self.front[0])

    def _check_row(self):
        """기지는 한 줄로 늘어서고 적은 모두 맞은편에서 온다. 이 놀이의 뼈대라 벗어나면 만들지 않는다."""
        sides = [self.side(b) for b in self.bases]
        gaps = [b - a for a, b in zip(sides, sides[1:])]
        if min(gaps) < 13:
            raise LandError(f"기지는 옆으로 13타일 넘게 떨어뜨려 한 줄로 차례대로 놓습니다(지금 가장 좁은 곳 {min(gaps):.0f}).")
        if max(gaps) > 26:
            raise LandError("옆 기지와 26타일 넘게 떨어지면 서로 돕지 못합니다.")
        depth = [b[0] * self.front[0] + b[1] * self.front[1] for b in self.bases]
        if any(abs(a - b) > 10 for a, b in zip(depth, depth[1:])) or max(depth) - min(depth) > 18:
            raise LandError("기지가 앞뒤로 너무 어긋나 한 줄로 보이지 않습니다(이웃끼리 10, 전체 18타일까지).")
        for i, nest in enumerate(self.nests, 1):
            far = self.ahead(i, nest)
            if not 45 <= far <= 95:
                raise LandError(f"{i}번 줄: 적이 나오는 곳은 기지 앞 45~95타일이어야 합니다(지금 {far:.0f}). 가까우면 숨 돌릴 틈이 없고 멀면 기다리기만 합니다.")
        if any(abs(self.side(a) - self.side(b)) < 9 for a, b in zip(self.nests, self.nests[1:])):
            raise LandError("적이 나오는 곳끼리는 옆으로 9타일 넘게 떨어뜨립니다.")

    def wave(self, x, y):
        return sum(math.sin(a * x + b * y + c) for a, b, c in self.waves) / 5

    def layers(self):
        """그릴 차례대로 (지형 이름, 칸 집합)."""
        _id, _floor, hill, forest, pond, mud, grass, yard = self.palette
        sets = {k: set() for k in ("hill", "forest", "pond", "grass", "mud", "yard")}
        for y in range(self.height + 1):
            for x in range(self.width + 1):
                w = self.wave(x, y) * 2
                yard_far = min(self._yard(i, x, y) for i in range(1, self.seats + 1))
                nest_far = min(math.hypot(x - a, y - b) for a, b in self.nests)
                if yard_far < 0:
                    sets["yard"].add((x, y))
                    continue
                if nest_far < 5 + w:
                    sets["mud"].add((x, y))
                    continue
                for kind, line, width in self.features:
                    far = near(x, y, line) - width / 2 - w
                    if far < 0:
                        clear = yard_far > 3 and nest_far > 7.5
                        if kind == "grass" or clear:
                            sets[kind].add((x, y))
                        if kind == "hill" and clear and far < -2.5:
                            sets["forest"].add((x, y))
        sets["forest"] -= sets["pond"]
        return [(name, sets[key]) for name, key in ((grass, "grass"), (hill, "hill"), (forest, "forest"),
                                                    (pond, "pond"), (mud, "mud"), (yard, "yard")) if sets[key]]

    def _yard(self, seat, x, y):
        """기지 바닥 밖이면 거리(양수), 안이면 음수. 건물 자리보다 조금 넓게 깐다."""
        ahead = self.ahead(seat, (x, y))
        side = abs(self.side((x, y)) - self.side(self.bases[seat - 1]))
        back, reach, half = self.box
        return max(side - half + self.wave(x, y), ahead - reach, back - ahead)

    def draw(self, cli, box):
        self.box = box
        types = cli.terrain_types()
        for name, cells in self.layers():
            # ISOM 마름모의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
            cli.isom_batch([(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                            if x % 2 == 0 and (x // 2 + y) % 2 == 0 and x < self.width and y < self.height])


def template_box(buildings, sizes):
    """기지 바닥의 (뒤, 앞, 옆으로 절반)."""
    ahead = [a for _n, _s, a in buildings]
    side = [abs(s) + max(sizes[n]) / 2 + ADDON.get(n, 0) for n, s, _a in buildings]
    return min(ahead) - 3, max(ahead) + 3, min(8.0, max(side) + 1)


def tight(land, x, y):
    """좁은 곳인가: 기지 앞마당이거나 언덕·못 옆의 틈. 걸을 수 있다는 두대드도 몇 칸은 막으므로 여기에는 안 놓는다."""
    if any(abs(land.side((x, y)) - land.side(b)) < 9 and land.ahead(i, (x, y)) < land.box[1] + 12
           for i, b in enumerate(land.bases, 1)):
        return True
    return any(kind != "grass" and near(x, y, line) < width / 2 + 10 for kind, line, width in land.features)


def dress(cli, land, taken, want):
    """언덕과 들판에 나무와 바위를 놓는다. 들판에는 걸을 수 있는 것만 놓는다."""
    rng, ts = random.Random(f"dress-{land.seed}"), land.tileset
    kinds, walk = scmap.group_terrain_name(ts), scmap.doodad_walk_table(ts)
    grid = cli.tiles(0, 0, land.width, land.height)
    pool = {}
    for d in cli.doodad_catalogue():
        kind = d["kind"]
        if kind == land.palette[4] or d["w"] * d["h"] > 30 or "Wall" in kind or "Cliff" in kind:
            continue
        if kind.startswith("High") or walk.get(d["id"], {}).get("walk"):
            pool.setdefault(kind, []).append(d)
    used, rows = set(taken), []
    for _ in range(want * 40):
        if len(rows) >= want:
            break
        x, y = rng.randrange(1, land.width - 7), rng.randrange(1, land.height - 7)
        kind = kinds.get(grid[y][x] >> 4)
        if kind not in pool or not kind.startswith("High") and (rng.random() > .3 or tight(land, x, y)):
            continue
        d = rng.choice(pool[kind])
        cells = {(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])}
        if cells & used or any(kinds.get(grid[b][a] >> 4) != kind for a, b in cells):
            continue
        rows.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 0 1")
        used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
    return rows


def open_ground(cli, land):
    """첫 기지에서 걸어서 갈 수 있는 타일. 언덕 위나 갇힌 땅은 빠진다."""
    w, h = land.width, land.height
    walk = scmap.walk_grid(cli, land.tileset, 0, 0, w, h)
    solid = {(x, y) for y in range(h) for x in range(w)
             if all(walk[y * 4 + j][x * 4 + i] for i in range(4) for j in range(4))}
    start = min(solid, key=lambda c: math.dist(c, land.bases[0]))
    return set(flood(start, solid))


def flood(start, cells):
    """start 에서 cells 안으로만 걸어간 거리(타일). 대각선도 걷는다."""
    far, todo = {start: 0.0}, deque([start])
    while todo:
        x, y = todo.popleft()
        for dx, dy, cost in ((1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1),
                             (1, 1, 1.41), (1, -1, 1.41), (-1, 1, 1.41), (-1, -1, 1.41)):
            c = (x + dx, y + dy)
            if c in cells and far[x, y] + cost < far.get(c, 1e9) - .01:
                far[c] = far[x, y] + cost
                todo.append(c)
    return far


def settle(cli, land, sizes, buildings, troops, extra=()):
    """자리마다 {buildings, troops}. 설계의 자리에서 가장 가까운 빈 곳에 놓고, 멀리 밀리면 거절한다."""
    tiles, grid = scmap.tileset_tiles(cli, land.tileset), cli.tiles(0, 0, land.width, land.height)
    ground = open_ground(cli, land)
    build = {c for c in ground if tiles[grid[c[1]][c[0]]][2]}
    taken, plan = set(extra), {}

    def find(what, seat, point, w, h, gap, cells_ok, room=0):
        cx, cy = point
        spots = sorted((math.hypot(x + w / 2 - cx, y + h / 2 - cy), x, y)
                       for x in range(max(0, int(cx) - 8), min(land.width - w - room, int(cx) + 8) + 1)
                       for y in range(max(0, int(cy) - 8), min(land.height - h, int(cy) + 8) + 1))
        for far, x, y in spots:
            if far > 4:
                break
            cells = {(a, b) for a in range(x, x + w + room) for b in range(y, y + h)}
            around = {(a, b) for a in range(x - gap, x + w + room + gap) for b in range(y - gap, y + h + gap)}
            if cells <= cells_ok and not taken & around:
                taken.update(cells)
                return x + w / 2, y + h / 2
        raise LandError(f"{seat}번 기지에 {what} 놓을 곳이 없습니다. 기지 둘레의 언덕과 못을 치우거나 base.buildings 의 자리를 넓히세요.")
    for seat in range(1, land.seats + 1):
        mine = {"buildings": [], "troops": []}
        for name, side, ahead in buildings:
            gap = 0 if name == "Terran Supply Depot" else 1
            mine["buildings"].append((name, *find(name, seat, land.at(seat, side, ahead), *sizes[name], gap, build,
                                                  ADDON.get(name, 0))))
        front = max(a for _n, _s, a in buildings)
        for i, name in enumerate(troops):
            side, row = (i % 6 - 2.5) * 1.6, i // 6
            mine["troops"].append((name, *find(name, seat, land.at(seat, side, front + 3 + row * 1.6), 1, 1, 0, ground)))
        plan[seat] = mine
    return plan


def inspect(cli, land, sites, sizes):
    """다 만든 땅을 재서 놀이가 되는지 본다. 안 되면 LandError, 되면 잰 값을 돌려준다."""
    ground = open_ground(cli, land)
    blocked = set()
    for mine in sites.values():
        for name, x, y in mine["buildings"]:
            w, h = sizes[name]
            left, top = round(x - w / 2), round(y - h / 2)
            blocked |= {(a, b) for a in range(left, left + w) for b in range(top, top + h)}
    free = ground - blocked
    wide = {(x, y) for x, y in free if all((x + i, y + j) in free for i in (-1, 0, 1) for j in (-1, 0, 1))}
    lengths, gates = [], []
    for seat in range(1, land.seats + 1):
        nest, front = land.nests[seat - 1], land.at(seat, 0, land.box[1] + 3)
        starts = [min(wide, key=lambda c: math.dist(c, p)) for p in (nest, front)]
        if math.dist(starts[0], nest) > 3 or math.dist(starts[1], front) > 4:
            raise LandError(f"{seat}번 줄의 적이 나오는 곳이나 기지 앞이 막혔습니다. 언덕과 못을 옮기세요.")
        far = flood(starts[0], wide)
        if starts[1] not in far:
            raise LandError(f"{seat}번 줄의 적이 기지까지 걸어갈 수 없습니다. 언덕이나 못에 6타일 넘는 틈을 내세요.")
        lengths.append(round(far[starts[1]], 1))
        gates.append(sum(1 for c in wide if abs(land.ahead(seat, c) - land.box[1] - 6) < .5
                         and abs(land.side(c) - land.side(land.bases[seat - 1])) < 7))
    if max(lengths) > min(lengths) * 1.3:
        raise LandError(f"줄마다 적이 걸어오는 거리가 너무 다릅니다: {lengths}. 1.3배 안으로 맞추세요. 틈이 막혔으면 언덕과 못의 width 를 줄이거나 seed 를 바꿉니다.")
    if min(gates) < 7:
        raise LandError("기지 앞이 좁아 병력을 펼칠 수 없습니다. 언덕과 못을 기지에서 더 떼세요.")
    # 빈 벌판이나 네모 칸만 있는 지형을 거른다
    kinds, grid = scmap.group_terrain_name(land.tileset), cli.tiles(0, 0, land.width, land.height)
    floor = land.palette[1]
    plain = [[kinds.get(t >> 4) == floor for t in row] for row in grid]
    share = 1 - sum(map(sum, plain)) / land.width / land.height
    best, above = 0, [0] * (land.width + 1)
    for row in plain:          # 바닥만 있는 가장 큰 네모의 한 변
        last = 0
        for x, flat in enumerate(row, 1):
            keep = above[x]
            above[x] = min(above[x], above[x - 1], last) + 1 if flat else 0
            last, best = keep, max(best, above[x])
    if share < .3 or best > 24:
        raise LandError(f"빈 벌판입니다(바닥이 아닌 땅 {share:.0%}, 가장 큰 빈 네모 {best}타일). 언덕·못·풀밭을 더 넣어 "
                        "바닥이 아닌 땅을 30% 위로, 빈 네모를 24타일 아래로 맞추세요.")
    solid = {(x, y) for x in range(land.width) for y in range(land.height)} - ground
    if len(solid) < land.width * land.height * .06:
        raise LandError("못 지나가는 땅이 거의 없습니다. 들판에 언덕이나 못을 두어 떼가 갈라지고 모이는 곳을 만드세요.")
    return {"lengths": lengths, "decor": round(share, 2), "empty": best}
