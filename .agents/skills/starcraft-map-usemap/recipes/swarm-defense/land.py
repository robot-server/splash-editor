"""설계의 land 를 땅으로 그리고 자원을 앉히고 잰다. 좌표는 설계에서만 온다. 단위는 타일이다."""
import math
import random
from collections import deque

import kit
import scmap

SIZES = (64, 96, 128, 192, 256)
SIDES = {"아래": (0, 1), "위": (0, -1), "오른쪽": (1, 0), "왼쪽": (-1, 0)}
KINDS = {"못": "pond", "언덕": "hill", "풀밭": "grass"}
# 본건물 가운데에서 잰 미네랄(2x1)과 가스(4x2) 자리의 가운데. (옆, 뒤) 이고 뒤는 길 반대쪽이다. 앞에서부터 patches 개를 쓴다
SHAPES = {
    "말굽": [(s, 6.5) for s in (-1, 1, -3, 3, -5, 5)] + [(s * 7, b + .5) for b in (4, 3) for s in (1, -1)] + [(-7, 6.5), (7, 6.5)]
          + [(s * 7, b + .5) for b in (2, 1, 0, -1) for s in (1, -1)],
    "뒷줄": [(s, 6.5) for s in (-1, 1, -3, 3, -5, 5, -7, 7)] + [(s, 7.5) for s in (-1, 1, -3, 3, -5, 5, -7, 7)] + [(7, 4.5), (-7, 4.5), (7, 3.5), (-7, 3.5)],
    "ㄴ자": [(s, 6.5) for s in (-3, -1, 1, 3, 5, 7)] + [(7, b + .5) for b in (4, 3, 2, 1, 0, -1, -2)] + [(s, 7.5) for s in (-3, -1, 1, 3, 5, 7)],
}
WELLS = {"말굽": [(9, -3), (-9, -3)], "뒷줄": [(8, 0), (-8, 0)], "ㄴ자": [(-7, 5), (-7, 1)]}


class LandError(Exception):
    """이 땅에는 놀이를 앉힐 수 없다. 까닭과 고칠 칸을 적는다."""


def near(x, y, line):
    if len(line) == 1:
        return math.hypot(x - line[0][0], y - line[0][1])
    best = 1e9
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / ((dx * dx + dy * dy) or 1)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


class Ring:
    """꺾이는 점을 잇는 고리 길. 가로세로로만 꺾인다."""

    def __init__(self, road):
        self.corners, self.width = [tuple(c) for c in road["corners"]], road["width"]
        self.sides = list(zip(self.corners, self.corners[1:] + self.corners[:1]))
        self.lengths = [math.dist(a, b) for a, b in self.sides]
        self.lap = sum(self.lengths)

    def faults(self, width, height):
        out, half = [], self.width / 2
        if any(a[0] != b[0] and a[1] != b[1] for a, b in self.sides) or len(self.corners) < 4:
            return ["land.road.corners: 가로세로로만 꺾이는 점을 4개 넘게, 도는 차례대로 적습니다"]
        if min(self.lengths) < self.width * 1.5 + 2:
            out.append(f"land.road.corners: 가장 짧은 토막이 {min(self.lengths):.0f}타일입니다. 길 폭의 1.5배에 2를 더한 것보다 길게 잡으세요")
        if any(not (half + 1 <= x <= width - half - 1 and half + 1 <= y <= height - half - 2) for x, y in self.corners):
            out.append("land.road.corners: 길이 맵 밖으로 나갑니다. 가장자리에서 길 폭의 절반에 2타일을 더한 만큼 떼세요")
        boxes, n = [self.strip(i) for i in range(len(self.sides))], len(self.sides)
        for i in range(n):
            for j in range(i + 1, n):
                if j - i in (1, n - 1):          # 이웃 토막은 꺾이는 점에서 일부러 겹친다
                    continue
                a, b = boxes[i], boxes[j]
                if min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1]):
                    out.append(f"land.road.corners: {i + 1}번째와 {j + 1}번째 토막이 겹칩니다. 적이 어디로 갈지 헷갈리니 길 폭에 4타일을 더한 것보다 떼세요")
        return out

    def corner_box(self, i, grow=0.0):
        (x, y), h = self.corners[i % len(self.corners)], self.width / 2 + grow
        return x - h, y - h, x + h, y + h

    def strip(self, i):
        """i번째 토막: 이 점을 넉넉히 감싸고 다음 점 바로 앞까지 간다. 밀려난 적도 잡게 길보다 1.5타일 넓다.

        다음 토막과 겹치는 곳에서는 이 토막의 명령이 나중에 내려져 이긴다. 그래서 적이 길 안쪽으로 질러가지 않고 점 가까이까지 간 뒤에 꺾는다."""
        (ax, ay), (bx, by) = self.sides[i]
        h, near_ = self.width / 2 + 1.5, self.width / 2 - 1
        box = [min(ax, bx) - h, min(ay, by) - h, max(ax, bx) + h, max(ay, by) + h]
        if ax != bx:
            box[2 if bx > ax else 0] = bx - math.copysign(near_, bx - ax)
        else:
            box[3 if by > ay else 1] = by - math.copysign(near_, by - ay)
        return tuple(box)

    def last_turn(self):
        """마지막 토막과 첫 토막이 겹치는 곳. 명령을 거꾸로 내리면 여기만 순서가 어긋나 따로 한 번 더 내린다."""
        a, b = self.strip(len(self.sides) - 1), self.strip(0)
        return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])

    def nearest(self, p):
        """(거리, 길을 따라 잰 자리, 점)."""
        best, run = (1e9, 0, None), 0
        for (a, b), n in zip(self.sides, self.lengths):
            dx, dy = b[0] - a[0], b[1] - a[1]
            t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n ** 2))
            q = (a[0] + t * dx, a[1] + t * dy)
            best = min(best, (math.dist(p, q), run + t * n, q))
            run += n
        return best

    def lamps(self):
        """길을 밝히는 자리. 맵은 안 가 본 곳이 검게 시작하므로 길만 처음부터 보이게 한다. 리빌러는 10타일까지 밝힌다. 조금 뒤에 치운다."""
        out = []
        for (a, b), n in zip(self.sides, self.lengths):
            parts = max(1, math.ceil(n / 14))
            out += [(a[0] + (b[0] - a[0]) * i / parts, a[1] + (b[1] - a[1]) * i / parts) for i in range(parts)]
        return out

    def far(self, x, y):
        return near(x, y, self.corners + self.corners[:1])


class Land:
    def __init__(self, spec):
        self.spec, (self.width, self.height) = spec, spec["size"]
        self.palette, self.seed = kit.GROUNDS[spec["tileset"]], spec.get("seed", 1)
        self.tileset, self.ring = self.palette[0], Ring(spec["road"])
        self.bases = [(tuple(b["at"]), SIDES[b["open"]]) for b in spec["bases"]]
        rng = random.Random(f"land-{self.seed}")
        self.waves = [(rng.uniform(.15, .5), rng.uniform(.15, .5), rng.uniform(0, 6.3)) for _ in range(5)]

    def wave(self, x, y):
        return sum(math.sin(a * x + b * y + c) for a, b, c in self.waves) / 5

    def turn(self, base, side, back):
        """본건물에서 (옆, 뒤) 만큼 간 자리."""
        (x, y), (fx, fy) = base
        return x + side * abs(fy) - back * fx, y + side * abs(fx) - back * fy

    def mines(self):
        """자리마다 (미네랄 자리들, 가스 자리들). 가운데 좌표(타일)."""
        m, out = self.spec["mines"], []
        for base in self.bases:
            rows = []
            flat = base[1][0] != 0                     # 길이 옆에 있으면 줄이 세로로 선다
            for side, back in SHAPES[m["shape"]][:m["patches"]]:
                if flat:                               # 미네랄은 늘 가로로 2칸이라 세운 줄에서는 옆 간격을 반으로 접는다
                    side, back = (side / 2, back + .5) if abs(side) != 7 or back > 6 else (math.copysign(5.5, side), back)
                rows.append(self.turn(base, side, back))
            out.append((self.pack(base, rows), [self.turn(base, *w) for w in WELLS[m["shape"]][:m["gas"]]]))
        return out

    def pack(self, base, rows):
        """2x1 칸에 맞추고 겹치면 뒤로 민다. 본건물 둘레 3칸은 비운다."""
        used, out, (bx, by) = set(), [], base[0]
        for x, y in rows:
            for shift in range(8):
                px, py = (x - base[1][0] * shift, y - base[1][1] * shift) if shift % 2 == 0 or not base[1][0] else (x - base[1][0] * (shift + 1), y)
                left, top = round(px - 1), round(py - .5)
                cells = {(left, top), (left + 1, top)}
                clear = all(not (bx - 5 <= cx < bx + 5 and by - 4.5 <= cy < by + 4.5) for cx, cy in cells)
                if clear and not cells & used:
                    used |= cells
                    out.append((left + 1, top + .5))
                    break
            else:
                raise LandError("land.mines: 미네랄을 놓을 자리가 모자랍니다. patches 를 줄이거나 shape 를 바꾸세요")
        return out

    def layers(self):
        _id, _floor, roads, block, hill, grass, yard = self.palette
        sets = {k: set() for k in ("grass", "hill", "pond", "yard", "road")}
        half = self.ring.width / 2
        for y in range(self.height + 1):
            for x in range(self.width + 1):
                w, road = self.wave(x, y) * 2, self.ring.far(x, y)
                home = min(math.hypot((x - b[0]) / 1.15, y - b[1]) for b, _s in self.bases)
                if road <= half:
                    sets["road"].add((x, y))
                    continue
                if home < 8 + w and road > half + 3:
                    sets["yard"].add((x, y))
                    continue
                for f in self.spec["features"]:
                    if near(x, y, [tuple(p) for p in f["line"]]) < f["width"] / 2 + w:
                        kind = KINDS[f["kind"]]
                        if kind == "grass" and road > half + 1 or road > half + 5 and home > 14:
                            sets[kind].add((x, y))
        sets["hill"] -= sets["pond"]
        return [(grass, sets["grass"]), (hill, sets["hill"]), (block, sets["pond"]), (yard, sets["yard"]), (self.spec["road"]["ground"], sets["road"])]

    def draw(self, cli):
        types = cli.terrain_types()
        for name, cells in self.layers():
            if cells:             # ISOM 마름모의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다
                cli.isom_batch([(x, y, types[name], 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
                                if x % 2 == 0 and (x // 2 + y) % 2 == 0 and x < self.width and y < self.height])


def flood(start, cells):
    far, todo = {start: 0}, deque([start])
    while todo:
        x, y = todo.popleft()
        for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if c in cells and c not in far:
                far[c] = far[x, y] + 1
                todo.append(c)
    return far


def dress(cli, land, taken, want):
    """길과 기지를 피해 들과 언덕에 나무와 바위를 놓는다."""
    rng, ts = random.Random(f"dress-{land.seed}"), land.tileset
    kinds, walk = scmap.group_terrain_name(ts), scmap.doodad_walk_table(ts)
    grid, pool = cli.tiles(0, 0, land.width, land.height), {}
    for d in cli.doodad_catalogue():
        kind = d["kind"]
        if kind == land.palette[3] or d["w"] * d["h"] > 30 or "Wall" in kind or "Cliff" in kind:
            continue
        pool.setdefault(kind, []).append(d)
    used, rows = set(taken), []
    for _ in range(want * 60):
        if len(rows) >= want:
            break
        x, y = rng.randrange(1, land.width - 7), rng.randrange(1, land.height - 7)
        kind = kinds.get(grid[y][x] >> 4)
        if kind not in pool:
            continue
        d = rng.choice(pool[kind])
        cells = {(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])}
        if cells & used or any(b >= land.height or a >= land.width or kinds.get(grid[b][a] >> 4) != kind for a, b in cells):
            continue
        away = min(land.ring.far(a, b) for a, b in cells) - land.ring.width / 2
        home = min(math.dist((x, y), b) for b, _s in land.bases)
        if away < 3 or home < 17:        # 길가와 기지 앞마당은 비워 둔다
            continue
        rows.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 0 1")
        used |= {(a + i, b + j) for a, b in cells for i in range(-2, 3) for j in range(-2, 3)}
    return rows


def survey(cli, land):
    """다 그린 땅을 재서 놀이가 되는지 본다. 어긋난 것을 모두 모아 알린다."""
    w, h, ring, bad = land.width, land.height, land.ring, []
    tiles, grid = scmap.tileset_tiles(cli, land.tileset), cli.tiles(0, 0, w, h)
    walk = scmap.walk_grid(cli, land.tileset, 0, 0, w, h)
    solid = {(x, y) for y in range(h) for x in range(w) if all(walk[y * 4 + j][x * 4 + i] for i in range(4) for j in range(4))}
    build = {(x, y) for x, y in solid if tiles.get(grid[y][x], (0, 0, 0))[2]}
    cell = lambda p: (int(p[0]), int(p[1]))
    lane = {(x, y) for y in range(h) for x in range(w) if ring.far(x + .5, y + .5) <= ring.width / 2 - .5}
    if lane - solid:
        x, y = min(lane - solid)
        bad.append(f"land: 길 위에 못 지나가는 칸이 {len(lane - solid)}개 있습니다(예: {x}, {y}). 못과 언덕을 길에서 떼세요")
    core = {(x, y) for x, y in lane if ring.far(x + .5, y + .5) <= ring.width / 2 - 1.5}
    if core & build:
        x, y = min(core & build)
        bad.append(f"land.road: 길 가운데에 건물을 지을 수 있는 칸이 {len(core & build)}개 있습니다(예: {x}, {y}). 건물로 길을 막을 수 있으니 width 를 넓히세요")
    ground = flood(cell(ring.corners[0]), solid) if cell(ring.corners[0]) in solid else {}
    for i, ((bx, by), _side) in enumerate(land.bases, 1):
        hall = {(int(bx - 2) + a, int(by - 1.5) + b) for a in range(4) for b in range(3)}
        if hall - build:
            bad.append(f"land.bases[{i}]: 본건물이 설 땅(4x3)이 없습니다. 자리를 옮기세요")
        if cell((bx, by)) not in ground:
            bad.append(f"land.bases[{i}]: 기지에서 길까지 걸어갈 수 없습니다")
        room = sum(1 for x, y in build if math.dist((x, y), (bx, by)) < 20)
        if room < 420:
            bad.append(f"land.bases[{i}]: 20타일 안에 건물을 지을 칸이 {room}개뿐입니다. 420개가 넘게 못과 언덕을 치우세요")
        gap, _run, (qx, qy) = ring.nearest((bx, by))
        edge = sum(1 for x, y in solid if ring.width / 2 < ring.far(x + .5, y + .5) < ring.width / 2 + 3 and math.dist((x, y), (qx, qy)) < 16)
        if edge < 60:
            bad.append(f"land.bases[{i}]: 기지 앞 길가에 병력이 설 땅이 {edge}칸뿐입니다. 60칸이 넘게 넓히세요")
    kinds = scmap.group_terrain_name(land.tileset)
    floor = [[kinds.get(t >> 4) == land.palette[1] for t in row] for row in grid]
    best, above = 0, [0] * (w + 1)
    for row in floor:                # 바닥만 있는 가장 큰 네모의 한 변
        last = 0
        for x, flat in enumerate(row, 1):
            keep = above[x]
            above[x] = min(above[x], above[x - 1], last) + 1 if flat else 0
            last, best = keep, max(best, above[x])
    if best > 20:
        bad.append(f"land.features: 아무것도 없는 바닥이 {best}x{best} 타일입니다. 20 아래가 되게 못, 언덕, 풀밭을 넣으세요")
    if bad:
        raise LandError("\n- ".join(bad))
    return {"empty": best, "build": len(build)}
