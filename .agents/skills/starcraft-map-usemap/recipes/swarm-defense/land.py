"""설계의 land 를 땅으로 그리고 자원을 앉히고 잰다. 좌표는 설계에서만 온다. 단위는 타일이다.

그리는 법은 셋이다. isom 은 지형 붓으로 번지는 가장자리를, rect 는 타일을 네모로 깔아 곧은 가장자리를 낸다. mix 는 붓으로 그린 땅 위에 길과 기지, 벽만 네모로 깐다.
"""
import math
import random
from collections import deque

import kit
import scmap

SIZES = (64, 96, 128, 192, 256)
SIDES = {"아래": (0, 1), "위": (0, -1), "오른쪽": (1, 0), "왼쪽": (-1, 0)}
TILESETS = {"badlands": 0, "platform": 1, "installation": 2, "ashworld": 3, "jungle": 4, "desert": 5, "ice": 6, "twilight": 7}
KINDS = {"못": "block", "언덕": "hill", "풀밭": "field", "벽": "wall"}
# 벽으로 쓰는 타일 그룹: (앞면 왼쪽, 오른쪽, 받침 왼쪽, 오른쪽). 왼쪽 그림은 짝수 칸, 오른쪽 그림은 홀수 칸에 온다. 우주·잿빛·기지 타일셋에는 없다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}
VOID = "없음"                                   # 아무것도 없는 검은 칸. rect 와 mix 에서만 쓰고 못 걷는다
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
    """꺾이는 점을 차례로 잇는 고리 길. 비스듬해도 된다."""

    def __init__(self, road):
        self.corners, self.width = [tuple(c) for c in road["corners"]], road["width"]
        self.sides = list(zip(self.corners, self.corners[1:] + self.corners[:1]))
        self.lengths = [math.dist(a, b) for a, b in self.sides]
        self.lap, self.n = sum(self.lengths), len(self.corners)

    def back(self):
        """거꾸로 도는 길. 꺾이는 점의 번호 i 는 여기서 n-1-i 다."""
        return Ring({"corners": self.corners[::-1], "width": self.width})

    def faults(self, width, height):
        out, half = [], self.width / 2
        if self.n < 3 or len(set(self.corners)) < self.n:
            return [".corners: 서로 다른 꺾이는 점을 3개 넘게, 도는 차례대로 적습니다"]
        if min(self.lengths) < self.width * 1.5 + 2:
            out.append(f".corners: 가장 짧은 토막이 {min(self.lengths):.0f}타일입니다. 길 폭의 1.5배에 2를 더한 {self.width * 1.5 + 2:.0f}타일보다 길게 잡으세요")
        if any(not (half + 1 <= x <= width - half - 1 and half + 1 <= y <= height - half - 2) for x, y in self.corners):
            out.append(".corners: 길이 맵 밖으로 나갑니다. 가장자리에서 길 폭의 절반에 2타일을 더한 만큼 떼세요")
        return out or self.lost(5.4) or self.lost(2.0) or self.back().lost(4.2)

    def corner_box(self, i):
        (x, y), h = self.corners[i % self.n], self.width / 2
        return x - h, y - h, x + h, y + h

    def strips(self, i):
        """i번째 토막을 덮는 네모들. 이 점을 넉넉히 감싸고 다음 점 바로 앞까지 간다. 밀려난 적도 잡게 길보다 1.5타일 넓다. 비스듬하면 잘게 나눈다.

        다음 토막과 겹치는 곳에서는 이 토막의 명령이 나중에 내려져 이긴다. 그래서 적이 길 안쪽으로 질러가지 않고 점 가까이까지 간 뒤에 꺾는다."""
        (ax, ay), (bx, by) = self.sides[i]
        cx, cy = self.sides[(i + 1) % self.n][1]
        h, stop = self.width / 2 + 1.5, self.width / 2 - 1
        # 다음 토막이 되돌아가지 않는 쪽으로 끝을 자른다. 되돌아가는 쪽으로 자르면 꺾은 적이 이 토막의 명령을 또 받는다
        ways = [(abs(bx - ax), True)] * (bx != ax and (bx - ax) * (cx - bx) >= 0) + [(abs(by - ay), False)] * (by != ay and (by - ay) * (cy - by) >= 0)
        wide = max(ways)[1] if ways else abs(bx - ax) >= abs(by - ay)
        parts, out = 1 if ax == bx or ay == by else math.ceil(self.lengths[i] / self.width), []
        for k in range(parts):
            x0, y0, x1, y1 = (a + (b - a) * u / parts for u in (k, k + 1) for a, b in ((ax, bx), (ay, by)))
            box = [min(x0, x1) - h, min(y0, y1) - h, max(x0, x1) + h, max(y0, y1) + h]
            if wide:
                box[2 if bx > ax else 0] = (min if bx > ax else max)(box[2 if bx > ax else 0], bx - math.copysign(stop, bx - ax))
            else:
                box[3 if by > ay else 1] = (min if by > ay else max)(box[3 if by > ay else 1], by - math.copysign(stop, by - ay))
            if box[2] - box[0] > .5 and box[3] - box[1] > .5:
                out.append(tuple(box))
        return out

    def orders(self):
        """이동 명령을 내리는 차례: [(네모, 갈 점의 번호)]. 뒤 토막부터 내려 겹치는 곳에서는 앞 토막이 이기고, 어긋나는 마지막 꺾임만 한 번 더 내린다."""
        out = [(box, (i + 1) % self.n) for i in reversed(range(self.n)) for box in self.strips(i)]
        a, b = self.strips(self.n - 1)[-1], self.strips(0)[0]
        turn = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
        return out + ([(turn, 0)] if turn[2] > turn[0] and turn[3] > turn[1] else [])

    def lost(self, speed):
        """명령대로 걸어 보아 길을 잃는지 본다. 토막이 너무 가깝거나 뾰족하게 꺾이면 엉뚱한 토막의 명령을 받는다."""
        orders = self.orders()
        for start in range(self.n):
            for off in (-self.width / 2 + 1, 0, self.width / 2 - 1):
                (x, y), goal, seen = self.corners[start], None, []
                x, y = x + off, y + off
                for _ in range(round(self.lap * 1.3 / speed) + self.n * 3):
                    for (x0, y0, x1, y1), to in orders:
                        if x0 <= x < x1 and y0 <= y < y1:
                            goal = to
                    if not seen or seen[-1] != goal:
                        seen.append(goal)
                    gx, gy = self.corners[goal] if goal is not None else (x, y)
                    d = math.hypot(gx - x, gy - y)
                    k = min(1, speed / d) if d else 0
                    x, y = x + (gx - x) * k, y + (gy - y) * k
                    if self.far(x, y) > self.width / 2 + 2:
                        return [f".corners: {goal}번 점으로 가던 적이 ({x:.0f}, {y:.0f}) 에서 길을 벗어납니다. 이웃하지 않은 토막을 길 폭에 4타일을 더한 만큼 떼거나, 90도보다 뾰족하게 꺾지 마세요"]
                steps = [(b - a) % self.n for a, b in zip(seen, seen[1:])]
                if len(steps) < self.n or steps.count(1) < len(steps) * .8:
                    return [f".corners: {start}번 점 근처에서 적이 맴돕니다({seen[:8]}). 이웃하지 않은 토막을 길 폭에 4타일을 더한 만큼 떼거나, 90도보다 뾰족하게 꺾지 마세요"]
        return []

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
        self.palette, self.seed, self.how = spec["palette"], spec["seed"], spec["how"]
        self.tileset, self.rings = TILESETS[spec["tileset"]], [Ring(r) for r in spec["roads"]]
        self.bases = [(tuple(b["at"]), SIDES[b["open"]]) for b in spec["bases"]]
        rng = random.Random(f"land-{self.seed}")
        self.waves = [(rng.uniform(.15, .5), rng.uniform(.15, .5), rng.uniform(0, 6.3)) for _ in range(5)]
        self.walls = [f["box"] for f in spec["features"] if f["kind"] == "벽"]

    def road(self, x, y, square=False):
        """길 가장자리에서 얼마나 떨어졌나. 길 위면 음수다. square 면 곧은 토막의 모서리를 둥글리지 않는다."""
        best = 1e9
        for r in self.rings:
            for a, b in r.sides:
                if square and (a[0] == b[0] or a[1] == b[1]):
                    far = max(min(a[0], b[0]) - x, x - max(a[0], b[0]), min(a[1], b[1]) - y, y - max(a[1], b[1]), 0)
                    inside = a[0] == b[0] and min(a[1], b[1]) <= y <= max(a[1], b[1])
                    far = abs(x - a[0]) if inside else abs(y - a[1]) if a[1] == b[1] and min(a[0], b[0]) <= x <= max(a[0], b[0]) else far
                else:
                    far = near(x, y, [a, b])
                best = min(best, far - r.width / 2)
        return best

    def wave(self, x, y):
        return sum(math.sin(a * x + b * y + c) for a, b, c in self.waves) / 5

    def turn(self, base, side, back):
        """본건물에서 (옆, 뒤) 만큼 간 자리."""
        (x, y), (fx, fy) = base
        return x + side * abs(fy) - back * fx, y + side * abs(fx) - back * fy

    def mines(self, amount=False):
        """자리마다 (미네랄 자리들, 가스 자리들[, 덩이마다 양]). 가운데 좌표(타일). 캐지 않는 맵이면 비어 있다."""
        out = []
        for spec, base in zip(self.spec["bases"], self.bases):
            m, rows = spec["mines"] or self.spec["mines"], []
            if not m:
                out.append(([], [], 0) if amount else ([], []))
                continue
            flat = base[1][0] != 0                     # 길이 옆에 있으면 줄이 세로로 선다
            for side, back in m["spots"] or SHAPES[m["shape"]][:m["patches"]]:
                if flat and not m["spots"]:            # 미네랄은 늘 가로로 2칸이라 세운 줄에서는 옆 간격을 반으로 접는다
                    side, back = (side / 2, back + .5) if abs(side) != 7 or back > 6 else (math.copysign(5.5, side), back)
                rows.append(self.turn(base, side, back))
            one = self.pack(base, rows), [self.turn(base, *w) for w in WELLS[m["shape"]][:m["gas"]]]
            out.append((*one, m["ore"]) if amount else one)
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

    def role(self, x, y, square):
        """이 자리에 깔 것: road yard field hill block, 아니면 floor."""
        w, road = 0 if square else self.wave(x, y) * 2, self.road(x, y, square)
        if road <= 0:
            return "road"
        far = [max(abs(x - b[0]) / 1.15, abs(y - b[1])) if square else math.hypot((x - b[0]) / 1.15, y - b[1]) for b, _s in self.bases]
        home = min(far)
        if home < 8 + w and road > (1 if square else 3):
            return "yard"
        kind = "floor"
        for f in self.spec["features"]:
            if f["kind"] == "벽":
                continue
            if f["box"]:
                bx, by, bw, bh = f["box"]
                inside = bx <= x < bx + bw and by <= y < by + bh
            else:
                inside = near(x, y, [tuple(p) for p in f["line"]]) < f["width"] / 2 + w
            what = KINDS[f["kind"]]
            if inside and (road > (0 if square else 1) if what == "field" else road > (2 if square else 5) and home > (10 if square else 14)):
                kind = what if (what, kind) != ("hill", "block") else kind
        return kind

    def faults(self, cli):
        """이 타일셋에 있는 지형인지, 그리는 법과 맞는지."""
        flat, brush, bad = set(scmap.group_terrain_name(self.tileset).values()), set(cli.terrain_types()), []
        for role, name in self.palette.items():
            if name is None:
                if any(KINDS[f["kind"]] == role for f in self.spec["features"]):
                    bad.append(f"land.palette.{role}: features 에 쓰고 있으니 지형을 적으세요")
                continue
            tile = self.how == "rect" or self.how == "mix" and role in ("road", "yard")
            if name not in (flat | {VOID} if tile else brush):
                bad.append(f"land.palette.{role}: {name} 은 이 타일셋에서 {self.how} 로 못 그립니다. 쓸 수 있는 것: {', '.join(sorted(flat if tile else brush))}")
        for i, f in enumerate(self.spec["features"]):
            if f["kind"] != "벽":
                continue
            x, y, w, h = f["box"]
            if self.how == "isom" or self.tileset not in WALLS:
                bad.append(f"land.features[{i}]: 벽은 rect 나 mix 에서, {', '.join(n for n, k in TILESETS.items() if k in WALLS)} 타일셋에만 그릴 수 있습니다. 못(palette.block)으로 막으세요")
            elif x % 2 or w % 2 or w < 2 or h < 2 or x < 0 or y < 0 or x + w > self.width or y + h > self.height:
                bad.append(f"land.features[{i}].box: 벽의 왼쪽 끝과 너비는 짝수, 높이는 2부터이고 맵 안이어야 그림이 이어집니다")
            elif min(self.road(x + a, y + b, True) for a in range(w + 1) for b in range(h + 1)) < 1:
                bad.append(f"land.features[{i}].box: 벽이 길을 막습니다. 한 칸은 떼세요")
        return bad

    def draw(self, cli):
        if self.how != "rect":
            types, layers = cli.terrain_types(), {}
            for y in range(self.height + 1):
                for x in range(self.width + 1):
                    if x % 2 == 0 and (x // 2 + y) % 2 == 0 and x < self.width and y < self.height:        # ISOM 마름모의 중심
                        layers.setdefault(self.role(x, y, False), []).append((x, y))
            for role in ("field", "hill", "block", "yard", "road"):
                if role in layers and not (self.how == "mix" and role in ("yard", "road")):
                    cli.isom_batch([(x, y, types[self.palette[role]], 1) for x, y in layers[role]])
        if self.how != "isom":
            self.tile(cli)

    def tile(self, cli):
        """타일을 네모로 깐다. 바닥 그림은 가로 두 칸이 한 짝이라 짝마다 한 지형, 한 번호를 쓴다."""
        tiles, flat, rng = scmap.tileset_tiles(cli, self.tileset), {}, random.Random
        for group, name in sorted(scmap.group_terrain_name(self.tileset).items()):
            flat.setdefault(name, []).append(group)
        grid, pool = cli.tiles(0, 0, self.width, self.height), {}
        for y in range(self.height):
            for x in range(0, self.width, 2):
                role = self.role(x + 1, y + .5, True)
                if self.how == "mix" and role not in ("road", "yard"):
                    continue
                name = self.palette[role]
                if name == VOID:
                    grid[y][x:x + 2] = [0, 0]
                    continue
                if name not in pool:
                    left, right = flat[name][0], flat[name][min(1, len(flat[name]) - 1)]
                    pool[name] = left, right, scmap._pair_variants(tiles, left, right) or [0]
                left, right, all_ = pool[name]
                pick = rng(f"{self.seed}:{x}:{y}:{name}")
                plain = [v for v in all_ if v < 5] or all_       # 뒤 번호는 얼룩이 있는 무늬다. 많으면 어지럽다
                v = pick.choice(plain if pick.random() < .94 else all_)
                grid[y][x:x + 2] = [left << 4 | v, right << 4 | v]
        if self.walls:
            a, b, c, d = WALLS[self.tileset]
            whole = lambda g, v: tiles.get(g << 4 | v) and not tiles[g << 4 | v][4]
            faces = [v for v in range(16) if whole(a, v) and whole(b, v) and tiles.get(c << 4 | v) and tiles.get(d << 4 | v)][:4]
            for x0, y0, w, h in self.walls:
                look = {x // 2: rng(f"{self.seed}:{x}:{y0}").choice(faces) for x in range(x0, x0 + w)}
                for y in range(y0, y0 + h):
                    for x in range(x0, x0 + w):
                        base = y == y0 + h - 1
                        grid[y][x] = ((d if base else b) if x % 2 else (c if base else a)) << 4 | look[x // 2]
        cli.paste_tiles(0, 0, grid)
        cli._tile_grid = None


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
        if kind == land.palette["block"] or d["w"] * d["h"] > 30 or "Wall" in kind or "Cliff" in kind:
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
        away = min(land.road(a, b) for a, b in cells)
        home = min(math.dist((x, y), b) for b, _s in land.bases)
        if away < 3 or home < 17:        # 길가와 기지 앞마당은 비워 둔다
            continue
        rows.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 0 1")
        used |= {(a + i, b + j) for a, b in cells for i in range(-2, 3) for j in range(-2, 3)}
    return rows


def survey(cli, land, crushes=(), walkers=True, flying=False):
    """다 그린 땅을 재서 놀이가 되는지 본다. (못 노는 것은 LandError, 알릴 것과 잰 값은 돌려준다)

    crushes: 건물까지 밟아 부수는 것이 도는 길의 번호. walkers: 길 위에 걸어 올라가야 하는 우리 편 유닛이 있나. flying: 적이 모두 날아 길이 못 위로 지나가도 되나."""
    w, h, bad, look = land.width, land.height, [], []
    tiles, grid = scmap.tileset_tiles(cli, land.tileset), cli.tiles(0, 0, w, h)
    walk = scmap.walk_grid(cli, land.tileset, 0, 0, w, h)
    solid = {(x, y) for y in range(h) for x in range(w) if all(walk[y * 4 + j][x * 4 + i] for i in range(4) for j in range(4))}
    build = {(x, y) for x, y in solid if tiles.get(grid[y][x], (0, 0, 0))[2]}
    cell = lambda p: (int(p[0]), int(p[1]))
    lanes = set()
    for i, ring in enumerate(land.rings):
        far = {(x, y): ring.far(x + .5, y + .5) for y in range(h) for x in range(w)}
        lane = {c for c, d in far.items() if d <= ring.width / 2 - .5}
        lanes |= lane
        if flying:
            continue
        if lane - solid:
            x, y = min(lane - solid)
            bad.append(f"land.roads[{i}]: 길 위에 못 지나가는 칸이 {len(lane - solid)}개 있습니다(예: {x}, {y}). 못, 언덕, 벽을 길에서 떼거나 palette.road 를 걷는 지형으로 바꾸세요")
        core = {c for c in lane if far[c] <= ring.width / 2 - 1.5} & build
        if core and i not in crushes:
            bad.append(f"land.roads[{i}]: 길 가운데에 건물을 지을 수 있습니다({len(core)}칸). 무적인 건물로 길을 막아 버리게 됩니다. palette.road 를 못 짓는 지형으로 바꾸거나, 이 길을 도는 mothers 에 buildings: true(건물도 부순다)를 적으세요")
    start = next((c for r in land.rings for c in map(cell, r.corners) if c in solid), None)
    ground = flood(start, solid) if start else {}
    for i, ((bx, by), _side) in enumerate(land.bases):
        hall = {(int(bx) - 2 + a, int(by) - 1 + b) for a in range(4) for b in range(3)}
        if hall - build:
            bad.append(f"land.bases[{i}]: 본건물이 설 땅(4x3)이 없습니다. 자리를 옮기거나 palette.yard 를 짓는 지형으로 바꾸세요")
        if cell((bx, by)) not in ground:
            say = f"land.bases[{i}]: 기지에서 길로 걸어 올라갈 수 없습니다(길 가장자리가 막힌 지형이거나 못에 둘러싸였습니다)"
            (bad if walkers and not flying else look).append(say)
        room = sum(1 for x, y in build if math.dist((x, y), (bx, by)) < 20)
        if room < 300:
            bad.append(f"land.bases[{i}]: 20타일 안에 건물을 지을 칸이 {room}개뿐입니다. 300개가 넘게 못, 언덕, 벽을 치우세요")
        ring = min(land.rings, key=lambda r: r.nearest((bx, by))[0] - r.width / 2)
        q = ring.nearest((bx, by))[2]
        edge = sum(1 for x, y in solid if 0 < ring.far(x + .5, y + .5) - ring.width / 2 < 3 and math.dist((x, y), q) < 16)
        if edge < 40:
            bad.append(f"land.bases[{i}]: 기지 앞 길가에 병력이 설 땅이 {edge}칸뿐입니다. 40칸이 넘게 넓히세요")
    for i, (ores, wells) in enumerate(land.mines()):
        cells = {(round(x - 1) + a, int(y)) for x, y in ores for a in (0, 1)} | {(int(x) - 2 + a, int(y) - 1 + b) for x, y in wells for a in range(4) for b in range(2)}
        if cells - build or cells & lanes:
            bad.append(f"land.bases[{i}]: 자원이 놓일 자리 {len(cells - build | cells & lanes)}칸이 못 짓는 땅이거나 길 위입니다. open 이나 mines.shape 를 바꾸거나 자리를 옮기세요")
    color = scmap._tile_colors(land.tileset)
    names = scmap.group_terrain_name(land.tileset)
    tone = lambda role: [color[g] for g, n in names.items() if n == land.palette[role] and g in color]
    if tone("road") and tone("floor") and scmap._color_dist(*(tuple(sum(c[k] for c in tone(r)) / len(tone(r)) for k in range(3)) for r in ("road", "floor"))) < 25:
        look.append("land.palette: 길과 바닥의 색이 비슷합니다. 렌더에서 길이 어디까지인지 보이는지 꼭 확인하세요. 길가에 풀밭을 두르면 또렷해집니다")
    kinds = scmap.group_terrain_name(land.tileset)
    floor = [[kinds.get(t >> 4) == land.palette["floor"] and (x, y) not in lanes and min(math.dist((x, y), b) for b, _s in land.bases) > 9 for x, t in enumerate(row)] for y, row in enumerate(grid)]
    best, above = 0, [0] * (w + 1)
    for row in floor:                # 길도 기지도 아닌, 바닥만 있는 가장 큰 네모의 한 변
        last = 0
        for x, flat in enumerate(row, 1):
            keep = above[x]
            above[x] = min(above[x], above[x - 1], last) + 1 if flat else 0
            last, best = keep, max(best, above[x])
    if best > 24:
        bad.append(f"land.features: 아무것도 없는 바닥이 {best}x{best} 타일입니다. 24 아래가 되게 못, 언덕, 풀밭, 벽을 넣으세요")
    if bad:
        raise LandError("\n- ".join(bad))
    return {"empty": best, "build": len(build), "look": look}
