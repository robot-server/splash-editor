"""설계에 적힌 도형으로 땅을 그리고, 땅마다 걸어갈 수 있는지와 걸리는 거리를 잰다. 자리도 모양도 여기에는 없다."""
from __future__ import annotations

import collections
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
FONT = {"O": [".###.", "#...#", "#...#", "#...#", ".###."], "X": ["#...#", ".#.#.", "..#..", ".#.#.", "#...#"],
        "1": [".#.", "##.", ".#.", ".#.", "###"], "2": ["##.", "..#", ".#.", "#..", "###"], "3": ["###", "..#", ".##", "..#", "###"], "4": ["#.#", "#.#", "###", "..#", "..#"],
        "5": ["###", "#..", "##.", "..#", "##."], "6": [".##", "#..", "###", "#.#", "###"], "7": ["###", "..#", ".#.", ".#.", ".#."], "8": ["###", "#.#", "###", "#.#", "###"],
        "A": [".#.", "#.#", "###", "#.#", "#.#"], "B": ["##.", "#.#", "##.", "#.#", "##."], "C": [".##", "#..", "#..", "#..", ".##"], "D": ["##.", "#.#", "#.#", "#.#", "##."],
        "E": ["###", "#..", "##.", "#..", "###"], "F": ["###", "#..", "##.", "#..", "#.."], "G": [".##", "#..", "#.#", "#.#", ".##"], "H": ["#.#", "#.#", "###", "#.#", "#.#"]}
DOTS = ((4, 4), (4, 3), (2, 2), (2, 1))       # 글자의 점 하나가 차지하는 타일. 바닥 그림이 가로 두 칸 한 짝이라 너비는 짝수다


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


def color(tileset: int, name: str):
    if name == VOID:
        return (0, 0, 0)
    return scmap._tile_colors(tileset).get(scmap.terrain_types_table(tileset)[name]["groups"][0])


def spots(d: dict, row: dict) -> list:
    return d["boards"][row["board"]]["at"] if "board" in row else [[0, 0]]


def glyph(mark: dict, box) -> tuple[list[tuple[int, int]], tuple | None]:
    """글자가 차지하는 타일(상자 안 좌표). 안 들어가면 빈 목록."""
    rows = mark.get("draw") or FONT[mark["glyph"]]
    w, h = max(map(len, rows)), len(rows)
    for a, b in DOTS:
        if w * a + 2 <= box[2] and h * b + 1 <= box[3]:
            ox, oy = box[0] + (box[2] - w * a) / 2, int(box[1] + (box[3] - h * b) / 2)
            ox = int(ox) - int(ox) % 2
            return [(ox + i * a + p, oy + j * b + q) for j, r in enumerate(rows) for i, c in enumerate(r) if c == "#" for p in range(a) for q in range(b)], (a, b)
    return [], None


class Painter:
    def __init__(self, cli, d):
        self.cli, self.d, self.ts, self.seed = cli, d, d["map"]["tileset"], d["map"]["seed"]
        self.w, self.h = d["map"]["size"]
        self.tiles = scmap.tileset_tiles(cli, self.ts)
        kinds = scmap.terrain_types_table(self.ts)
        self.flat = {n: v["groups"][:2] for n, v in kinds.items()}
        self.pool = {n: scmap._pair_variants(self.tiles, *g) for n, g in self.flat.items()}
        self.cell = {}                       # 마지막에 칠한 바닥 이름. 글자 색을 견줄 때 본다

    def floor(self, name, x, y):
        if name == VOID:
            return 0
        rng = random.Random(f"{self.seed}:{x // 2}:{y}:{name}")
        pool = self.pool[name]
        plain = [v for v in pool if v < 6] or pool   # 뒤 번호는 드문 무늬다. 많으면 어지럽다
        return self.flat[name][x % 2] << 4 | rng.choice(plain if rng.random() < .95 else pool)

    def cells(self, row, at):
        for x in range(self.w):
            for y in range(self.h):
                if inside(row["shape"], x - at[0] + .5, y - at[1] + .5) > 0:
                    yield x, y

    def paint(self):
        d, ids = self.d, self.cli.terrain_types() if self.ts != 2 else {}
        paint = d["map"]["paint"]
        for row in (r for r in paint if r["how"] == "brush"):
            strokes = [(x, y, ids[row["terrain"]], 1) for at in spots(d, row) for x, y in self.cells(row, at) if x % 2 == 0 and (x // 2 + y) % 2 == 0]
            self.cli.isom_batch(strokes)
        if any(r["how"] == "brush" for r in paint):
            scmap.settle_tile_variants(self.cli, self.ts, self.seed)
        grid = self.cli.tiles(0, 0, self.w, self.h)
        if not any(r["how"] == "brush" for r in paint) or d["map"]["base"] == VOID:
            grid = [[self.floor(d["map"]["base"], x, y) for x in range(self.w)] for y in range(self.h)]
        for row in (r for r in paint if r["how"] == "tile"):
            for at in spots(d, row):
                for x, y in self.cells(row, at):
                    grid[y][x] = self.floor(row["terrain"], x, y)
        self.walls(grid, [r for r in paint if r["how"] == "wall"])
        kind = scmap.group_terrain_name(self.ts)
        self.under = [[VOID if v < 16 else kind.get(v >> 4, "경계") for v in r] for r in grid]
        for b in d["boards"].values():
            for land in b["lands"]:
                if "mark" in land:
                    for ox, oy in b["at"]:
                        x, y, w, h = land["box"]
                        for i, j in glyph(land["mark"], (ox + x, oy + y, w, h))[0]:
                            if 0 <= i < self.w and 0 <= j < self.h:
                                grid[j][i] = self.floor(land["mark"]["terrain"], i, j)
        self.cli.paste_tiles(0, 0, grid)
        self.cli._tile_grid = None

    def walls(self, grid, rows):
        if not rows:
            return
        L, R, bl, br = WALLS[self.ts]
        whole = lambda g, v: self.tiles.get(g << 4 | v) and not self.tiles[g << 4 | v][4]
        good = [v for v in range(16) if whole(L, v) and whole(R, v) and self.tiles.get(bl << 4 | v) and self.tiles.get(br << 4 | v)][:4]
        solid = {c for r in rows for at in spots(self.d, r) for c in self.cells(r, at)}
        for x, y in solid:
            v = random.Random(f"{self.seed}:wall:{x // 2}").choice(good)
            last = (x, y + 1) not in solid and (x, y - 1) in solid
            grid[y][x] = ((br if x % 2 else bl) if last else (R if x % 2 else L)) << 4 | v

    def decorate(self, keep):
        """걷기를 막지 않는 작은 장식을 흩는다. keep 은 비워 둘 상자들."""
        much = self.d["map"]["decor"]
        if not much:
            return 0
        walk, kinds = scmap.doodad_walk_table(self.ts), {}
        for row in self.cli.doodad_catalogue():
            info = walk.get(row["id"], {})
            if info.get("walk") and info.get("tiles") and row["w"] * row["h"] <= 12:
                kinds.setdefault(row["kind"], []).append(row)
        name = scmap.group_terrain_name(self.ts)
        rows, used, lines = [[name.get(v >> 4) for v in r] for r in self.cli.tiles(0, 0, self.w, self.h)], set(), []
        rng = random.Random(f"{self.seed}:장식")
        stage = []                           # 사람이 오가는 데에는 작은 것만. 큰 것은 못 지나가는 것처럼 보인다
        for b in self.d["boards"].values():
            r = [x["box"] for x in b["lands"]]
            x0, y0 = min(p[0] for p in r), min(p[1] for p in r)
            stage += [(ox + x0, oy + y0, max(p[0] + p[2] for p in r) - x0, max(p[1] + p[3] for p in r) - y0) for ox, oy in b["at"]]
        for y in range(2, self.h - 5):
            for x in range(2, self.w - 5):
                pool = kinds.get(rows[y][x] or "", [])
                if not pool or rng.random() > much * .2:
                    continue
                row = rng.choice(pool)
                if row["w"] * row["h"] > 2 and any(bx - 1 <= x <= bx + bw and by - 1 <= y <= by + bh for bx, by, bw, bh in stage):
                    continue
                cells = [(x + i, y + j) for i in range(row["w"]) for j in range(row["h"])]
                if any(rows[b][a] != row["kind"] or (a, b) in used for a, b in cells) or any(bx <= a < bx + bw and by <= b < by + bh for bx, by, bw, bh in keep for a, b in cells):
                    continue
                lines.append(f"doodad {x * 32 + row['w'] * 16} {y * 32 + row['h'] * 16} {row['id']} 11 1")
                used.update((a + i, b + j) for a, b in cells for i in range(-2, 3) for j in range(-2, 3))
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

def far(grid, x: float, y: float) -> dict:
    """(x, y) 타일에서 미니타일마다 걸어가는 거리(타일). 대각선도 간다."""
    h, w = len(grid), len(grid[0])
    s = (int(x * 4), int(y * 4))
    if not (0 <= s[0] < w and 0 <= s[1] < h) or not grid[s[1]][s[0]]:
        return {}
    import heapq
    best, todo = {s: 0.0}, [(0.0, s)]
    while todo:
        c, (a, b) = heapq.heappop(todo)
        if c > best[a, b]:
            continue
        for i, j, k in ((1, 0, .25), (-1, 0, .25), (0, 1, .25), (0, -1, .25), (1, 1, .354), (1, -1, .354), (-1, 1, .354), (-1, -1, .354)):
            p = (a + i, b + j)
            if 0 <= p[0] < w and 0 <= p[1] < h and grid[p[1]][p[0]] and grid[b][p[0]] and grid[p[1]][a] and c + k < best.get(p, 1e9):
                best[p] = c + k
                heapq.heappush(todo, (c + k, p))
    return best


def survey(cli, d: dict, under=None) -> tuple[list[str], list[str], dict]:
    """(고칠 것, 볼 것, 무대마다 답까지 가장 먼 거리). 그린 땅을 다시 읽어 잰다."""
    w, h = d["map"]["size"]
    ts, bad, look, reach = d["map"]["tileset"], [], [], {}
    grid = [list(r) for r in scmap.walk_grid(cli, ts, 0, 0, w, h)]
    solo_of = {}
    for name, b in d["boards"].items():
        for k, (ox, oy) in enumerate(b["at"], 1):
            where = f"boards.{name}" + (f"({k}번째 자리)" if len(b["at"]) > 1 else "")
            home = far(grid, ox + b["start"][0], oy + b["start"][1])
            if not home:
                bad.append(f"{where}.start: 걸을 수 없는 자리입니다. 옮기거나 땅을 넓히세요")
                continue
            for other, mine in solo_of.items():
                if (int((ox + b["start"][0]) * 4), int((oy + b["start"][1]) * 4)) in mine:
                    (bad if len(b["at"]) > 1 and other[0] == name else look).append(
                        f"{where}: {other[0]}({other[1]}번째) 과 땅이 이어졌습니다. " + ("저마다 따로 쓰는 무대는 끊겨 있어야 남의 칸에 못 갑니다. 사이를 벽이나 없음 으로 막으세요" if other[0] == name else "문제가 나오기 전에 다른 무대로 걸어갈 수 있습니다"))
                    break
            solo_of[name, k] = home
            goal, area = [], 0.0
            for land in b["lands"]:
                x, y, a, c = land["box"]
                cells = [(i, j) for j in range(int((oy + y) * 4), int((oy + y + c) * 4)) for i in range(int((ox + x) * 4), int((ox + x + a) * 4))]
                ok = [p for p in cells if p in home]
                area += len(ok) / 16
                if len(ok) < len(cells) * .8:
                    bad.append(f"{where}.lands[{land['id']}]: 걸어서 갈 수 있는 곳이 {len(ok) / max(1, len(cells)):.0%} 뿐입니다(80% 이상). 땅을 넓히거나 길을 이으세요")
                    continue
                if len(ok) / 16 < d["players"] * (1 if len(b["at"]) > 1 else 3) + 3:
                    bad.append(f"{where}.lands[{land['id']}]: 너무 좁아 다 같이 못 섭니다. {len(ok) / 16:.0f}칸입니다")
                # 땅에 두 칸쯤 들어선 자리까지. 가장 가까운 끝에 서면 옆 사람에게 밀려난다
                deep = [home[p] for p in ok if min(p[0] / 4 - ox - x, ox + x + a - p[0] / 4, p[1] / 4 - oy - y, oy + y + c - p[1] / 4) >= min(2, a / 3, c / 3)]
                goal.append(min(deep or [home[p] for p in ok]))
                if "inner" in land:
                    ix, iy, iw, ih = land["inner"]
                    if not all((i, j) in home for j in range(int((oy + iy) * 4) + 1, int((oy + iy + ih) * 4) - 1) for i in range(int((ox + ix) * 4) + 1, int((ox + ix + iw) * 4) - 1)):
                        bad.append(f"{where}.lands[{land['id']}].inner: 못 걷는 곳이 섞여 있습니다")
            if goal:
                stay = d["rules"]["gather"] == "stay"
                cross = 0.0
                if stay:                     # 가운데로 안 모으면 땅에서 땅까지가 더 멀다
                    for land in b["lands"]:
                        x, y, a, c = land["box"]
                        there = far(grid, ox + x + a / 2, oy + y + c / 2)
                        cross = max([cross] + [there.get((int((ox + o["box"][0] + o["box"][2] / 2) * 4), int((oy + o["box"][1] + o["box"][3] / 2) * 4)), 0) for o in b["lands"]])
                reach[name] = max(reach.get(name, 0), max(goal), cross)
                if max(goal) - min(goal) > 3.5 and not stay:
                    bad.append(f"{where}.start: 가까운 땅은 {min(goal):.0f}칸, 먼 땅은 {max(goal):.0f}칸입니다. 차이를 3칸 안으로 맞추세요. 헷갈릴 때 모두 가까운 데로 갑니다")
            total = sum(1 for _ in home) / 16
            if area < total * .2:
                bad.append(f"{where}: 걸어 다닐 수 있는 {total:.0f}칸 가운데 답이 되는 땅은 {area / total:.0%} 뿐입니다(20% 이상). 빈 벌판을 줄이거나 땅을 키우세요")
            stage = {act["make"]["in"] for q in d["questions"] if q["board"] == name for act in q.get("show", []) if "make" in act}
            for key, (x, y, a, c) in b["places"].items():
                if key in stage and (int((ox + x + a / 2) * 4), int((oy + y + c / 2) * 4)) in home:
                    look.append(f"{where}.places.{key}: 사람이 걸어 들어갈 수 있습니다. 보여 주는 유닛을 가리거나 막습니다. 없음 이나 못 걷는 지형으로 한 칸 떼어 놓으세요")
                if not any((i, j) for j in range(int((oy + y) * 4), int((oy + y + c) * 4)) for i in range(int((ox + x) * 4), int((ox + x + a) * 4)) if j < h * 4 and i < w * 4 and grid[j][i]):
                    look.append(f"{where}.places.{key}: 땅이 없습니다. 나는 유닛만 나옵니다")
            if under:
                floor = collections.Counter(under[j][i] for j in range(oy, min(h, oy + 40)) for i in range(ox, min(w, ox + 40)) if (i * 4 + 2, j * 4 + 2) in home)
                if len([n for n, c in floor.items() if c > sum(floor.values()) * .05]) < 2:
                    look.append(f"{where}: 바닥이 한 가지뿐이라 밋밋합니다. 땅과 가운데의 바닥을 다르게 하세요")
                for land in b["lands"]:
                    if "mark" not in land:
                        continue
                    x, y, a, c = land["box"]
                    put, _ = glyph(land["mark"], (ox + x, oy + y, a, c))
                    near = collections.Counter(under[j][i] for i, j in put if j < h and i < w)
                    if near:
                        gap = scmap._color_dist(color(ts, land["mark"]["terrain"]), color(ts, near.most_common(1)[0][0]) if near.most_common(1)[0][0] in [*names(ts), VOID] else None)
                        if gap < 22:
                            bad.append(f"{where}.lands[{land['id']}].mark.terrain: 바닥 {near.most_common(1)[0][0]} 과 색이 비슷해 글자가 안 보입니다(차이 {gap:.0f}, 22 이상)")
                        if any((i * 4 + 2, j * 4 + 2) not in home for i, j in put):
                            bad.append(f"{where}.lands[{land['id']}].mark: 글자 위로 걸어갈 수 없는 곳이 있습니다")
    if "stands" in d:
        x, y, a, b = d["stands"]
        here = far(grid, x + a / 2, y + b / 2)
        if not here:
            bad.append("stands: 가운데가 걸을 수 없는 자리입니다")
        elif any((int((ox + b2["start"][0]) * 4), int((oy + b2["start"][1]) * 4)) in here for b2 in d["boards"].values() for ox, oy in b2["at"]):
            bad.append("stands: 무대와 이어졌습니다. 떨어진 사람이 걸어 들어옵니다. 사이를 막으세요")
    return bad, look, reach
