"""설계에 적힌 도형으로 무대를 그리고, 걸어가는 길을 잰다. 자리도 모양도 여기에는 없다."""
from __future__ import annotations

import heapq
import math
import os
import random
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import scmap  # noqa: E402

SIZES = (64, 96, 128, 192, 256)
VOID = "없음"                                 # 아무것도 없는 검은 칸. 못 걷는다
# 건물 벽으로 쓰는 타일 묶음: (앞면 왼쪽, 앞면 오른쪽, 받침 왼쪽, 받침 오른쪽). 왼쪽 타일은 짝수 칸에 온다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}


def one(s, x: float, y: float) -> float:
    if s[0] == "o":
        return (1 - math.hypot((x - s[1]) / s[3], (y - s[2]) / s[4])) * min(s[3], s[4])
    if s[0] == "b":
        return min(x - s[1], s[1] + s[3] - x, y - s[2], s[2] + s[4] - y)
    half, best = s[1], -99.0
    pts = list(zip(s[2::2], s[3::2]))
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = max(best, half - math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best


def inside(shapes, x: float, y: float) -> float:
    """도형 안쪽이면 양수. 단위는 대략 타일."""
    best = max((one(s, x, y) for s in shapes if s[0] != "-"), default=-99.0)
    return min([best] + [-one(s[1], x, y) for s in shapes if s[0] == "-"])


def names(tileset: int) -> list[str]:
    return list(scmap.terrain_types_table(tileset))


def origin(d: dict, row: dict) -> tuple[float, float]:
    return tuple(d["stages"][row["stage"]]["box"][:2]) if row.get("stage") else (0, 0)


class Painter:
    def __init__(self, cli, d):
        self.cli, self.d, self.ts, self.seed = cli, d, d["map"]["tileset"], d["map"]["seed"]
        self.w, self.h = d["map"]["size"]
        self.tiles = scmap.tileset_tiles(cli, self.ts)
        kinds = scmap.terrain_types_table(self.ts)
        self.flat = {n: v["groups"][:2] for n, v in kinds.items()}
        self.pool = {n: scmap._pair_variants(self.tiles, *g) for n, g in self.flat.items() if len(g) == 2}

    def floor(self, name, x, y):
        if name == VOID:
            return 0
        rng = random.Random(f"{self.seed}:{x // 2}:{y}:{name}")
        pool = self.pool[name]
        plain = [v for v in pool if v < 6] or pool   # 뒤 번호는 드문 무늬다. 많으면 어지럽다
        return self.flat[name][x % 2] << 4 | rng.choice(plain if rng.random() < .95 else pool)

    def cells(self, row):
        ox, oy = origin(self.d, row)
        for y in range(self.h):
            for x in range(self.w):
                if inside(row["shape"], x - ox + .5, y - oy + .5) > 0:
                    yield x, y

    def paint(self):
        m = self.d["map"]
        brush = [r for r in m["paint"] if r["how"] == "brush"]
        if brush:
            ids = self.cli.terrain_types()
            for row in brush:
                self.cli.isom_batch([(x, y, ids[row["terrain"]], 1) for x, y in self.cells(row) if x % 2 == 0 and (x // 2 + y) % 2 == 0])
            scmap.settle_tile_variants(self.cli, self.ts, self.seed)
        grid = self.cli.tiles(0, 0, self.w, self.h)
        if not brush:
            grid = [[self.floor(m["base"], x, y) for x in range(self.w)] for y in range(self.h)]
        for row in (r for r in m["paint"] if r["how"] == "tile"):
            for x, y in self.cells(row):
                grid[y][x] = self.floor(row["terrain"], x, y)
        self.walls(grid, [r for r in m["paint"] if r["how"] == "wall"])
        self.cli.paste_tiles(0, 0, grid)
        self.cli._tile_grid = None

    def walls(self, grid, rows):
        if not rows:
            return
        L, R, bl, br = WALLS[self.ts]
        whole = lambda g, v: self.tiles.get(g << 4 | v) and not self.tiles[g << 4 | v][4]
        good = [v for v in range(16) if whole(L, v) and whole(R, v) and self.tiles.get(bl << 4 | v) and self.tiles.get(br << 4 | v)][:4]
        solid = {c for r in rows for c in self.cells(r)}
        for x, y in solid:
            v = random.Random(f"{self.seed}:wall:{x // 2}").choice(good)
            last = (x, y + 1) not in solid and (x, y - 1) in solid
            grid[y][x] = ((br if x % 2 else bl) if last else (R if x % 2 else L)) << 4 | v

    def decorate(self, keep):
        """장식을 흩는다. keep(연기하는 상자들)에는 밟고 지나갈 수 있는 작은 것만, 그 밖에는 나무나 바위 같은 큰 것도 놓는다."""
        much = self.d["map"]["decor"]
        if not much["small"] and not much["big"]:
            return 0
        walk, small, big = scmap.doodad_walk_table(self.ts), {}, {}
        for row in self.cli.doodad_catalogue():
            info = walk.get(row["id"], {})
            if not info.get("tiles"):
                continue
            if info.get("walk") and row["w"] * row["h"] <= 12:
                small.setdefault(row["kind"], []).append(row)
            elif row["w"] * row["h"] <= 30:
                big.setdefault(row["kind"], []).append(row)
        name = scmap.group_terrain_name(self.ts)
        rows, used, lines = [[name.get(v >> 4) for v in r] for r in self.cli.tiles(0, 0, self.w, self.h)], set(), []
        rng = random.Random(f"{self.seed}:장식")
        feet = [(s["box"][0] + x, s["box"][1] + y) for s in self.d["stages"].values() for x, y in s["marks"].values()]
        seen = [s["box"] for s in self.d["stages"].values()]
        for kinds, rate in ((big, much["big"]), (small, much["small"])):
            for y in range(2, self.h - 6):
                for x in range(2, self.w - 6):
                    pool = kinds.get(rows[y][x] or "", [])
                    if not pool or rng.random() > rate * .2:
                        continue
                    if not any(bx - 6 <= x <= bx + bw + 6 and by - 5 <= y <= by + bh + 5 for bx, by, bw, bh in seen):
                        continue                                             # 아무도 못 볼 데는 비워 둔다
                    row = rng.choice(pool)
                    cells = [(x + i, y + j) for i in range(row["w"]) for j in range(row["h"])]
                    if any(b >= self.h or a >= self.w or rows[b][a] != row["kind"] or (a, b) in used for a, b in cells):
                        continue
                    if (kinds is big or len(cells) > 2) and any(bx - 2 <= a < bx + bw + 2 and by - 2 <= b < by + bh + 2 for bx, by, bw, bh in keep for a, b in cells):
                        continue
                    if any(abs(a + .5 - fx) < 2.5 and -1.5 < b + .5 - fy < 3.5 for fx, fy in feet for a, b in cells):
                        continue                                             # 서는 자리 둘레. 돌기둥은 그림이 위로 솟아 아래쪽을 더 비운다
                    lines.append(f"doodad {x * 32 + row['w'] * 16} {y * 32 + row['h'] * 16} {row['id']} 11 1")
                    used.update((a + i, b + j) for a, b in cells for i in range(-1, 2) for j in range(-1, 2))
        if lines:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "decor.objects")
                with open(path, "w", encoding="utf-8") as f:
                    f.write(f"splash-objects 1\n{self.w} {self.h}\n" + "\n".join(lines) + "\n")
                self.cli.edit("object", "paste", self.cli.path, "0", "0", path, "--install", self.cli.install)
            self.cli.edit("doodad", "to-terrain", self.cli.path, "--install", self.cli.install)
            self.cli._tile_grid = None
        return len(lines)


# --- 재기 ---

class Paths:
    """걸어가는 길. 몸이 들어가는 칸만 지난다. 좌표는 타일."""

    def __init__(self, grid, blocks=()):
        self.g = [bytearray(r) for r in grid]
        for l, t, r, b in blocks:                                    # 미리 놓은 건물 (픽셀)
            for y in range(max(0, t // 8), min(len(self.g), b // 8 + 1)):
                for x in range(max(0, l // 8), min(len(self.g[0]), r // 8 + 1)):
                    self.g[y][x] = 0
        self.h, self.w, self.made, self.memo = len(self.g), len(self.g[0]), {}, {}

    def close(self, rect):
        """건물이 선 자리를 막는다. 나중에 열 수 있게 막은 칸을 돌려준다."""
        l, t, r, b = rect
        cells = [(x, y) for y in range(max(0, t // 8), min(self.h, b // 8 + 1)) for x in range(max(0, l // 8), min(self.w, r // 8 + 1)) if self.g[y][x]]
        self.set(cells, 0)
        return cells

    def open(self, cells):
        self.set(cells, 1)

    def set(self, cells, v):
        for x, y in cells:
            self.g[y][x] = v
        self.made, self.memo = {}, {}

    def room(self, body):
        """몸의 가운데가 설 수 있는 미니타일."""
        key = tuple((v + 3) // 8 for v in body)
        if key not in self.made:
            l, t, r, b = key
            sums = [[0] * (self.w + 1)]
            for row in self.g:
                run, line = 0, [0]
                for v, up in zip(row, sums[-1][1:]):
                    run += v
                    line.append(run + up)
                sums.append(line)
            out = [bytearray(self.w) for _ in range(self.h)]
            need = (l + r + 1) * (t + b + 1)
            for y in range(t, self.h - b):
                for x in range(l, self.w - r):
                    out[y][x] = sums[y + b + 1][x + r + 1] - sums[y - t][x + r + 1] - sums[y + b + 1][x - l] + sums[y - t][x - l] == need
            self.made[key] = out
        return self.made[key]

    def stands(self, body, x, y):
        g, a, b = self.room(body), int(x * 4), int(y * 4)
        return 0 <= b < self.h and 0 <= a < self.w and any(g[b + j][a + i] for i in (-1, 0, 1) for j in (-1, 0, 1) if 0 <= b + j < self.h and 0 <= a + i < self.w)

    def walk(self, body, a, b):
        """a 에서 b 까지 지나는 점들. 못 가면 None. 나는 유닛은 부르지 않는다."""
        key = (tuple(body), tuple(a), tuple(b))
        if key in self.memo:
            return self.memo[key]
        g = self.room(body)

        def near(p):
            x, y = int(p[0] * 4), int(p[1] * 4)
            best = [((i * i + j * j), x + i, y + j) for i in range(-5, 6) for j in range(-5, 6) if 0 <= x + i < self.w and 0 <= y + j < self.h and g[y + j][x + i]]
            return min(best)[1:] if best else None
        s, e = near(a), near(b)
        if not s or not e:
            self.memo[key] = None
            return None
        best, came, todo = {s: 0.0}, {}, [(0.0, s)]
        while todo:
            c, p = heapq.heappop(todo)
            if p == e:
                break
            if c - math.dist(p, e) > best[p] + 1e-6:
                continue
            for i, j, k in ((1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1), (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414)):
                q = (p[0] + i, p[1] + j)
                if 0 <= q[0] < self.w and 0 <= q[1] < self.h and g[q[1]][q[0]] and best[p] + k < best.get(q, 1e9):
                    best[q], came[q] = best[p] + k, p
                    heapq.heappush(todo, (best[q] + math.dist(q, e), q))
        out = None
        if e in best:
            out, p = [tuple(b)], e
            while p in came:
                p = came[p]
                out.append((p[0] / 4 + .125, p[1] / 4 + .125))
            out.append(tuple(a))
            out.reverse()
        self.memo[key] = out
        return out


def length(points) -> float:
    return sum(math.dist(p, q) for p, q in zip(points, points[1:]))


def along(points, far: float):
    """길을 far 타일만큼 간 자리."""
    for p, q in zip(points, points[1:]):
        step = math.dist(p, q)
        if far <= step and step:
            return p[0] + (q[0] - p[0]) * far / step, p[1] + (q[1] - p[1]) * far / step
        far -= step
    return points[-1]
