"""설계의 land 를 땅으로 그리고 기지를 앉힌다. 좌표는 설계에서만 온다. 여기에는 그리는 법과 재는 법만 있다.

좌표는 타일이다. 기지의 건물 자리는 (옆, 앞) 으로 적는다. 앞은 그 기지가 바라보는 쪽이다.
"""
import math
import random
from collections import deque

import scmap

SIZES = (64, 96, 128, 192, 256)
FRONTS = {"아래": (0, 1), "위": (0, -1), "오른쪽": (1, 0), "왼쪽": (-1, 0)}
PARTS = ("바닥", "언덕", "숲", "못", "적자리", "풀밭", "기지")
# 타일셋: 번호와, land.palette 에 안 적은 자리에 까는 지형. 안 적은 것은 무엇을 깔았는지 알린다
PALETTES = {
    "badlands": (0, "Dirt", "High Dirt", "High Grass", "Water", "Mud", "Grass", "Asphalt"),
    "space": (1, "Platform", "High Platform", "High Plating", "Space", "Dark Platform", "Plating", "Plating"),
    "ashworld": (3, "Dirt", "High Dirt", "High Shale", "Magma", "Lava", "Shale", "Dirt"),
    "jungle": (4, "Dirt", "High Dirt", "High Jungle", "Water", "Mud", "Jungle", "Jungle"),
    "desert": (5, "Dirt", "High Dirt", "High Sand Dunes", "Tar", "Dried Mud", "Sand Dunes", "Sand Dunes"),
    "ice": (6, "Snow", "High Snow", "High Dirt", "Water", "Grass", "Dirt", "Dirt"),
    "twilight": (7, "Dirt", "High Dirt", "High Crushed Rock", "Water", "Mud", "Crushed Rock", "Flagstones"),
}
KINDS = {"언덕": "hill", "못": "pond", "풀밭": "grass", "벽": "wall"}
SOLID = ("hill", "pond", "wall")
ADDON = {"Terran Factory": 2, "Terran Starport": 2, "Terran Science Facility": 2}         # 오른쪽에 애드온이 붙을 자리(타일)
PARENT = {"Terran Covert Ops": "Terran Science Facility", "Terran Physics Lab": "Terran Science Facility", "Terran Control Tower": "Terran Starport",
          "Terran Machine Shop": "Terran Factory"}                # 딸린 건물과 본체
TIGHT = {"Terran Supply Depot", "Protoss Pylon"}             # 붙여 쌓아도 되는 건물
# 벽으로 쓰는 타일 그룹: (앞면 왼쪽, 앞면 오른쪽, 받침 왼쪽, 받침 오른쪽). zombie-survival 의 rooms.py 에서 가져왔다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}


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
        self.quiet, self.notes = [], []                 # 안 적어서 넣은 값, 알려 줄 것
        self.width, self.height = spec["size"]
        if self.width not in SIZES or self.height not in SIZES:
            raise LandError(f"size 는 {SIZES} 가운데서 고릅니다: {spec['size']}")
        if spec["tileset"] == "installation":
            raise LandError("installation 에는 건물을 지을 수 있는 바닥이 하나도 없습니다. 우주 기지는 space 로 합니다.")
        if spec["tileset"] not in PALETTES:
            raise LandError("tileset 은 " + ", ".join(PALETTES) + " 가운데서 고릅니다.")
        if spec["how"] not in ("isom", "rect"):
            raise LandError("how 는 isom(번지는 자연 지형)이나 rect(반듯한 네모)입니다. 섞으려면 isom 에 벽(box)을 더합니다.")
        self.rect, self.labs = spec["how"] == "rect", []
        self.tileset, *usual = PALETTES[spec["tileset"]]
        mine = spec.get("palette", {})
        if set(mine) - set(PARTS):
            raise LandError("palette 의 자리는 " + ", ".join(PARTS) + " 입니다.")
        self.ground = {k: mine.get(k, v) for k, v in zip(PARTS, usual)}
        lack = [f"{k} {self.ground[k]}" for k in PARTS if k not in mine]
        if lack:
            self.quiet.append("land.palette: " + ", ".join(lack))
        names = set(scmap.group_terrain_name(self.tileset).values())
        odd = sorted({v for v in self.ground.values()} - names)
        if odd:
            raise LandError(f"palette 의 {', '.join(odd)} 은 이 타일셋에 없습니다. 쓸 수 있는 것: {', '.join(sorted(names))}")
        self.bases = [tuple(b["at"]) for b in spec["bases"]]
        self.fronts = [b["front"] for b in spec["bases"]]
        if set(self.fronts) - set(FRONTS):
            raise LandError("bases 의 front(기지가 바라보는 쪽)는 " + ", ".join(FRONTS) + " 가운데 하나입니다.")
        self.seats = len(self.bases)
        if not 1 <= self.seats <= 7:
            raise LandError("bases 는 1~7자리입니다(여덟째는 적입니다).")
        self.spare = [tuple(p) for p in spec.get("spare", [])]      # 주인 없는 줄이 향하는 빈 자리
        self.lanes = self.seats + len(self.spare)
        if self.lanes > 8:
            raise LandError("자리와 spare(주인 없는 줄)를 더해 여덟 줄까지입니다.")
        self.gates = {name: [tuple(p) for p in points] for name, points in spec["gates"].items()}
        for name, points in self.gates.items():
            if len(points) != self.lanes:
                raise LandError(f"gates.{name}: 적이 나오는 곳을 줄마다 하나씩, {self.lanes}개 적습니다(자리 {self.seats} + spare {len(self.spare)}).")
        if not 1 <= len(self.gates) <= 3:
            raise LandError("gates(적이 나오는 쪽)는 1~3가지입니다.")
        self.seed = spec.get("seed", 1)
        self.dress = spec.get("dress", 90)
        self.quiet += [f"land.{k}: {v}" for k, v in (("seed", self.seed), ("dress", self.dress)) if k not in spec]
        rng = random.Random(f"land-{self.seed}")
        self.waves = [(rng.uniform(.15, .5), rng.uniform(.15, .5), rng.uniform(0, 6.3)) for _ in range(5)]
        self.features = []
        for i, f in enumerate(spec["features"], 1):
            if f["kind"] not in KINDS or ("box" in f) == ("line" in f):
                raise LandError(f"features 의 {i}번째: kind 는 {', '.join(KINDS)} 이고, box [x, y, 너비, 높이] 나 line 과 width 가운데 하나를 적습니다.")
            kind = KINDS[f["kind"]]
            if kind == "wall" and ("box" not in f or self.tileset not in WALLS or f["box"][0] % 2 or f["box"][2] % 2):
                raise LandError(f"features 의 {i}번째: 벽은 box 로만 적고 x 와 너비는 짝수입니다. space 와 ashworld 에는 벽 그림이 없으니 못을 쓰세요.")
            if kind == "hill" and self.rect:
                raise LandError(f"features 의 {i}번째: rect 에서는 언덕의 벼랑을 못 그립니다. 벽이나 못을 쓰세요.")
            self.features.append((kind, f.get("box"), [tuple(p) for p in f.get("line", [])], f.get("width", 0)))
        goals = self.bases + self.spare
        for i, a in enumerate(goals):
            for j, b in enumerate(goals[:i]):
                if max(abs(a[0] - b[0]), abs(a[1] - b[1])) < 13:
                    raise LandError(f"{j + 1}번과 {i + 1}번 기지(나 spare)가 겹칩니다. 가로나 세로로 13타일 넘게 떼세요.")
        for name, points in self.gates.items():
            for i, p in enumerate(points, 1):
                far = math.dist(p, goals[i - 1])
                if far < 25:
                    raise LandError(f"gates.{name} 의 {i}번째가 기지에서 {far:.0f}타일입니다. 25타일보다 가까우면 나오자마자 기지에 닿습니다.")
                if far > 100:
                    self.notes.append(f"gates.{name} 의 {i}번째가 기지에서 {far:.0f}타일이라 오래 기다립니다.")

    def axes(self, seat):
        return self.bases[seat - 1], FRONTS[self.fronts[seat - 1]]

    def at(self, seat, side, ahead):
        """기지 기준 (옆, 앞) 을 맵 좌표로. seat 은 1부터."""
        (x, y), (fx, fy) = self.axes(seat)
        return x + ahead * fx + side * abs(fy), y + ahead * fy + side * abs(fx)

    def seen(self, seat, point):
        """맵 좌표를 그 기지의 (옆, 앞) 으로."""
        (x, y), (fx, fy) = self.axes(seat)
        return (point[0] - x) * abs(fy) + (point[1] - y) * abs(fx), (point[0] - x) * fx + (point[1] - y) * fy

    def box_corners(self, seat, buildings):
        """기지 앞마당까지의 두 모서리."""
        return self.at(seat, -8, min(a for _n, _s, a in buildings) - 3), self.at(seat, 8, max(a for _n, _s, a in buildings) + 8)

    def points(self):
        return [p for points in self.gates.values() for p in points]

    def patch(self, seat, buildings, sizes):
        """연구 건물을 모아 둔 네모 (x0, y0, x1, y1). 기지와 떨어진 바닥을 따로 깐다."""
        spots = [(*self.at(seat, s, a), sizes[n], ADDON.get(n, 0)) for n, s, a in buildings]
        return (min(x - w / 2 for x, _y, (w, _h), _r in spots) - 1, min(y - h / 2 for _x, y, (_w, h), _r in spots) - 1,
                max(x + w / 2 + r for x, _y, (w, _h), r in spots) + 1, max(y + h / 2 for _x, y, (_w, h), _r in spots) + 1)

    def from_labs(self, x, y):
        return min((max(x0 - x, x - x1, y0 - y, y - y1) for x0, y0, x1, y1 in self.labs), default=99)

    def wave(self, x, y):
        return 0 if self.rect else sum(math.sin(a * x + b * y + c) for a, b, c in self.waves) / 5

    def apart(self, feature, x, y):
        """그 지형의 가장자리까지의 거리. 안이면 음수."""
        _kind, box, line, width = feature
        if box:
            bx, by, w, h = box
            return max(bx - 1 - x, x - bx - w, by - 1 - y, y - by - h)
        return near(x, y, line) - width / 2

    def layers(self):
        """그릴 차례대로 (지형 이름, 칸 집합). 벽은 따로 그린다."""
        sets = {k: set() for k in ("grass", "hill", "forest", "pond", "mud", "yard")}
        points = self.points()
        for y in range(self.height + 1):
            for x in range(self.width + 1):
                w = self.wave(x, y) * 2
                yard_far = min(self._yard(i, x, y) for i in range(1, self.seats + 1))
                spare_far = min((math.hypot(x - a, y - b) for a, b in self.spare), default=99)
                nest_far = min(max(abs(x - a), abs(y - b)) if self.rect else math.hypot(x - a, y - b) for a, b in points)
                lab_far = self.from_labs(x, y)
                if yard_far < 0 or lab_far < 0:
                    sets["yard"].add((x, y))
                    continue
                if nest_far < 5 + w:
                    sets["mud"].add((x, y))
                    continue
                for f in self.features:
                    far = self.apart(f, x, y) - w
                    if far < 0 and f[0] != "wall" and (f[0] == "grass" or spare_far > 7 and lab_far > 3 and yard_far > (0 if self.rect else 3) and nest_far > 7):
                        sets[f[0]].add((x, y))
                        if f[0] == "hill" and far < -2.5:
                            sets["forest"].add((x, y))
        sets["forest"] -= sets["pond"]
        g = self.ground
        return [(name, sets[key]) for name, key in ((g["풀밭"], "grass"), (g["언덕"], "hill"), (g["숲"], "forest"),
                                                    (g["못"], "pond"), (g["적자리"], "mud"), (g["기지"], "yard")) if sets[key]]

    def _yard(self, seat, x, y):
        """기지 바닥 밖이면 거리(양수), 안이면 음수. 건물 자리보다 조금 넓게 깐다."""
        side, ahead = self.seen(seat, (x, y))
        back, reach, half = self.box[seat]
        return max(abs(side) - half + self.wave(x, y), ahead - reach, back - ahead)

    def draw(self, cli, box):
        self.box = box
        if self.rect:
            self._tiles(cli, [(name, {(x - x % 2, y) for x, y in cells}) for name, cells in self.layers()])
        else:
            types = cli.terrain_types()
            for name, cells in self.layers():
                # ISOM 마름모의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
                cli.isom_batch([(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                                if x % 2 == 0 and (x // 2 + y) % 2 == 0 and x < self.width and y < self.height])
            if any(f[0] == "wall" for f in self.features):
                self._tiles(cli, [])

    def _tiles(self, cli, layers):
        """타일을 바로 깐다. 바닥 그림은 가로 두 칸이 한 짝이라 같은 번호를 쓴다."""
        tiles, grid, rng = scmap.tileset_tiles(cli, self.tileset), cli.tiles(0, 0, self.width, self.height), random.Random(self.seed)
        groups = {}
        for group, name in sorted(scmap.group_terrain_name(self.tileset).items()):
            groups.setdefault(name, []).append(group)
        whole = [(self.ground["바닥"], {(x, y) for x in range(0, self.width, 2) for y in range(self.height)})] if layers else []
        for name, cells in whole + layers:
            left, right = groups[name][:2]
            pool = scmap._pair_variants(tiles, left, right)
            plain = [v for v in pool if v < 5] or pool
            for x, y in sorted(cells):
                if x < self.width and y < self.height:
                    v = rng.choice(plain if rng.random() < .95 else pool)
                    grid[y][x], grid[y][x + 1] = left << 4 | v, right << 4 | v
        for kind, box, _line, _width in self.features:
            if kind == "wall":
                L, R, bl, br = WALLS[self.tileset]
                solid = [v for v in range(16) if all(tiles.get(g << 4 | v) and not tiles[g << 4 | v][4] for g in (L, R))
                         and tiles.get(bl << 4 | v) and tiles.get(br << 4 | v)][:4]
                x0, y0, w, h = box
                look = [rng.choice(solid) for _ in range(w // 2 + 1)]
                for y in range(max(0, y0), min(self.height, y0 + h)):
                    for x in range(max(0, x0), min(self.width, x0 + w)):
                        pair = (bl, br) if y == y0 + h - 1 else (L, R)
                        grid[y][x] = pair[x % 2] << 4 | look[(x - x0) // 2]
        cli.paste_tiles(0, 0, grid)
        cli._tile_grid = None


def template_box(buildings, sizes):
    """기지 바닥의 (뒤, 앞, 옆으로 절반)."""
    ahead = [a for _n, _s, a in buildings]
    side = [abs(s) + max(sizes[n]) / 2 + ADDON.get(n, 0) for n, s, _a in buildings]
    return min(ahead) - 3, max(ahead) + 3, min(12.0, max(side) + 1)


def tight(land, x, y):
    """좁은 곳인가: 기지 둘레이거나 막힌 지형 옆의 틈. 걸을 수 있다는 두대드도 몇 칸은 막으므로 여기에는 안 놓는다."""
    for i in range(1, land.seats + 1):
        side, ahead = land.seen(i, (x, y))
        back, reach, half = land.box[i]
        if abs(side) < half + 2 and back - 3 < ahead < reach + 12:
            return True
    return any(f[0] in SOLID and land.apart(f, x, y) < 10 for f in land.features) \
        or land.from_labs(x, y) < 3 or any(math.dist((x, y), p) < 7 for p in land.points() + land.spare)


def dress(cli, land, taken, want):
    """언덕과 들판에 나무와 바위를 놓는다. 들판에는 걸을 수 있는 것만 놓는다."""
    rng, ts = random.Random(f"dress-{land.seed}"), land.tileset
    kinds, walk = scmap.group_terrain_name(ts), scmap.doodad_walk_table(ts)
    grid = cli.tiles(0, 0, land.width, land.height)
    pool = {}
    for d in cli.doodad_catalogue():
        kind = d["kind"]
        if kind == land.ground["못"] or d["w"] * d["h"] > 30 or "Wall" in kind or "Cliff" in kind:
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


def settle(cli, land, sizes, plan):
    """자리마다 {buildings, troops, mine}. 설계의 자리에서 가장 가까운 빈 곳에 놓고, 멀리 밀리면 거절한다."""
    tiles, grid = scmap.tileset_tiles(cli, land.tileset), cli.tiles(0, 0, land.width, land.height)
    ground = open_ground(cli, land)
    build = {c for c in ground if tiles[grid[c[1]][c[0]]][2]}
    taken, out = set(), {}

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
        raise LandError(f"{seat}번 기지에 {what} 놓을 곳이 없습니다. 기지 둘레의 언덕·못·벽을 치우거나 sides 의 buildings 자리를 넓히세요. "
                        f"바닥 {land.ground['바닥']}, 기지 {land.ground['기지']} 이 지을 수 있는 지형인지도 보세요.")
    for seat in range(1, land.seats + 1):
        side = plan.side(seat)
        mine = {"buildings": [], "troops": [], "mine": [], "base": len(side["buildings"])}
        for name, s, a in side["buildings"] + side.get("lab", []):
            if name in PARENT:          # 딸린 건물이라 본체 오른쪽에 붙는다. 본체 하나에 하나씩이다
                full = sum(1 for n, _x, _y in mine["buildings"] if PARENT.get(n) == PARENT[name])
                home = [(x, y) for n, x, y in mine["buildings"] if n == PARENT[name]][full:]
                if not home:
                    raise LandError(f"sides 의 buildings 나 lab 에서 {name} 는 {PARENT[name]} 뒤에 적습니다. 본체 하나에 하나씩만 붙습니다.")
                mine["buildings"].append((name, home[0][0] + 3, home[0][1] + .5))
                continue
            mine["buildings"].append((name, *find(name, seat, land.at(seat, s, a), *sizes[name], 0 if name in TIGHT or [name, s, a] in side.get("lab", []) else 1, build,
                                                  ADDON.get(name, 0))))
        for s, a in side.get("mine", {}).get("fields", []):
            mine["mine"].append(find("미네랄", seat, land.at(seat, s, a), 2, 1, 0, ground))
        front = max(a for _n, _s, a in side["buildings"])
        troops = [n for n, count in side["start"].items() for _ in range(count)]
        for i, name in enumerate(troops):
            w, h = sizes[name]
            spot = (i % 6 - 2.5) * 1.6, front + 3 + i // 6 * 1.6
            if name == "Zerg Overlord":              # 인구를 대는 유닛은 기지 뒤에 둔다
                spot = (i % 6 - 2.5) * 2, min(a for _n, _s, a in side["buildings"]) - 3
            mine["troops"].append((name, *find(name, seat, land.at(seat, *spot), w, h, 0, ground)))
        pylons = [(x, y) for n, x, y in mine["buildings"] if n == "Protoss Pylon"]
        for name, x, y in mine["buildings"]:
            if name.startswith("Protoss") and name not in ("Protoss Pylon", "Protoss Nexus") \
                    and not any(((x - a) / 8) ** 2 + ((y - b) / 5) ** 2 < .8 for a, b in pylons):
                raise LandError(f"{seat}번 기지의 {name} 에 파일런 전력이 안 닿습니다. 파일런을 옆으로 7, 위아래로 4타일 안에 놓으세요.")
        out[seat] = mine
    return out


def inspect(cli, land, sites, sizes, bend):
    """다 만든 땅을 재서 놀이가 되는지 본다. 안 되면 LandError, 되면 잰 값과 알릴 것을 돌려준다."""
    ground, notes = open_ground(cli, land), []
    blocked = set()
    for mine in sites.values():
        for name, x, y in mine["buildings"]:
            w, h = sizes[name]
            left, top = round(x - w / 2), round(y - h / 2)
            blocked |= {(a, b) for a in range(left, left + w) for b in range(top, top + h)}
    free = ground - blocked
    wide = {(x, y) for x, y in free if all((x + i, y + j) in free for i in (-1, 0, 1) for j in (-1, 0, 1))}
    def cells(name, x, y):
        w, h = sizes[name]
        return {(a, b) for a in range(round(x - w / 2), round(x + w / 2)) for b in range(round(y - h / 2), round(y + h / 2))}
    base = set().union(*[cells(*b) for m in sites.values() for b in m["buildings"][:m["base"]]])
    lab, road = {}, set()
    for seat, m in sites.items():
        for b in m["buildings"][m["base"]:]:
            lab[seat, b[0]] = mine = cells(*b)
            if b[0] not in TIGHT and any((x + i, y + j) in base for x, y in mine for i in range(-3, 4) for j in range(-3, 4)):
                raise LandError(f"{seat}번 기지의 {b[0]} 이 기지 건물에서 3타일 안입니다. sides 의 lab 을 더 떼세요.")
            # 걸어서 닿아야 적이 부술 수 있다. 못 부수는 건물이 남으면 모두의 건물이 없어질 수 없어 안 진다
            if not any((x + i, y + j) in free for x, y in mine for i in (-1, 0, 1) for j in (-1, 0, 1)):
                raise LandError(f"{seat}번 기지의 {b[0]} 에 걸어서 못 닿습니다. 적이 못 부수면 게임이 안 끝납니다.")
    lengths = {}
    for name, points in land.gates.items():
        for seat, nest in enumerate(points, 1):
            back, reach, half = land.box.get(seat, (0, 0, 0))
            ring = [c for c in wide if math.dist(c, land.spare[seat - land.seats - 1]) < 3] if seat > land.seats else [c for c in wide if (lambda s, a: -half - 5 <= s <= half + 5 and back - 5 <= a <= reach + 5
                                        and not (abs(s) < half and back < a < reach))(*land.seen(seat, c))]
            start = min(wide, key=lambda c: math.dist(c, nest))
            if math.dist(start, nest) > 3 or not ring:
                raise LandError(f"gates.{name} 의 {seat}번째 자리나 그 기지 둘레가 막혔습니다. 언덕·못·벽을 옮기세요.")
            far = flood(start, wide)
            reached = [far[c] for c in ring if c in far]
            if not reached:
                raise LandError(f"gates.{name} 의 {seat}번째에서 기지까지 걸어갈 수 없습니다. 막힌 지형에 6타일 넘는 틈을 내세요.")
            lengths.setdefault(name, []).append(round(min(reached), 1))
            at = min((c for c in ring if c in far), key=far.get)
            while at not in road:          # 떼가 걸어오는 길을 나온 곳까지 되짚는다
                road.add(at)
                at = min(((at[0] + i, at[1] + j) for i in (-1, 0, 1) for j in (-1, 0, 1) if (at[0] + i, at[1] + j) in far), key=far.get)
    for (seat, name), mine in lab.items():
        if "lab" not in bend and any((x + i, y + j) in road for x, y in mine for i in range(-3, 4) for j in range(-3, 4)):
            raise LandError(f"{seat}번 기지의 {name} 이 떼가 걸어오는 길에서 3타일 안입니다. sides 의 lab 을 길에서 떼세요.")
    for name, row in lengths.items():
        if max(row) > min(row) * 1.4:
            notes.append(f"gates.{name}: 자리마다 적이 걸어오는 거리가 다릅니다 {row}. 고르게 하려면 틈을 넓히거나 자리를 옮기세요.")
    for seat in range(1, land.seats + 1):
        back, reach, half = land.box[seat]
        room = sum(1 for c in wide if (lambda s, a: abs(s) < half + 4 and reach < a < reach + 6)(*land.seen(seat, c)))
        if room < 30:
            raise LandError(f"{seat}번 기지 앞이 {room}칸뿐이라 병력을 펼칠 수 없습니다. 막힌 지형을 떼거나 front 를 바꾸세요.")
    kinds, grid = scmap.group_terrain_name(land.tileset), cli.tiles(0, 0, land.width, land.height)
    plain = [[kinds.get(t >> 4) == land.ground["바닥"] for t in row] for row in grid]
    share = 1 - sum(map(sum, plain)) / land.width / land.height
    best, above = 0, [0] * (land.width + 1)
    for row in plain:          # 바닥만 있는 가장 큰 네모의 한 변
        last = 0
        for x, flat in enumerate(row, 1):
            keep = above[x]
            above[x] = min(above[x], above[x - 1], last) + 1 if flat else 0
            last, best = keep, max(best, above[x])
    if best > 32 and "open" not in bend:
        raise LandError(f"빈 벌판입니다(가장 큰 빈 네모 {best}타일). features 를 더 넣어 32타일 아래로 맞추세요. "
                        "사용자가 탁 트인 땅을 바라면 bend.open 에 그 말을 적으세요.")
    if best > 24 or share < .3:
        notes.append(f"땅이 단조로울 수 있습니다(바닥이 아닌 땅 {share:.0%}, 가장 큰 빈 네모 {best}타일). 그려서 보세요.")
    return {"lengths": lengths, "decor": round(share, 2), "empty": best, "notes": notes}
