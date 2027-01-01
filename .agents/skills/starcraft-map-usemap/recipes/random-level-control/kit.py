"""지형 도구. 설계의 ground.py 가 이 함수들로 싸움터 하나의 모양을 적는다.

모양은 `f(x, y) -> 수` 다. 양수면 안쪽이고, 값은 대략 가장자리까지의 타일 수다.
좌표는 모두 싸움터 왼쪽 위에서 센 타일이다. 싸움터는 하나만 그리고 사람 수만큼 그대로 찍는다.
"""
from __future__ import annotations

import math
import os
import random
import runpy

HERE = os.path.dirname(os.path.realpath(__file__))
TILESETS = {"Badlands": 0, "Space Platform": 1, "Installation": 2, "Ash World": 3, "Jungle": 4,
            "Desert": 5, "Ice": 6, "Twilight": 7}
NEED = ("TILESET", "BASE", "BORDER", "ARENA", "COLUMNS", "GAP", "START", "HOME", "SPOTS", "layers")
SIZES = (64, 96, 128, 192, 256)
SPOT = 5                                    # 적이 나오는 자리의 한 변(타일)
DECOR = {0: 0, 1: 14, 2: 7, 3: 3}            # 장식을 얼마나 놓나. 0 은 없음, 3 은 많음
# 타일셋마다 건물 벽으로 쓰는 타일 그룹: (앞면 왼쪽, 앞면 오른쪽, 맨 아랫줄 왼쪽, 맨 아랫줄 오른쪽)
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}
EDGE = (6, 4)                               # 싸움터 옆과 위아래에서 이만큼은 붓을 대지 않는다 (붓이 번지는 폭)


# --- 모양 ---

def blob(cx, cy, rx, ry):
    """둥근 땅이나 물웅덩이."""
    return lambda x, y: (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry)


def box(x0, y0, w, h):
    """네모. 타일로 깔면 방이나 발판, 붓으로 깔면 rough 와 함께 쓴다."""
    return lambda x, y: min(x - x0, x0 + w - x, y - y0, y0 + h - y)


def diamond(cx, cy, rx, ry):
    """마름모. 등각 지형에서 가장자리가 곧게 나온다."""
    return lambda x, y: (1 - abs(x - cx) / rx - abs(y - cy) / ry) * min(rx, ry) * .7


def ring(cx, cy, rx, ry, width):
    """고리 땅. 가운데가 빈다."""
    return lambda x, y: width / 2 - abs(math.hypot((x - cx) / rx, (y - cy) / ry) - 1) * min(rx, ry)


def eight(cx, cy, rx, ry, width):
    """8자 길. 고리 둘이 가운데에서 만난다. 땅 편대가 적에게서 어느 쪽으로든 돌아 빠질 수 있다."""
    return join(ring(cx - rx, cy, rx, ry, width), ring(cx + rx, cy, rx, ry, width))


def path(points, width):
    """점들을 잇는 길이나 다리. 물길로 쓰려면 cut 의 뒤쪽에 넣는다."""
    def f(x, y):
        best = 1e9
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            dx, dy = bx - ax, by - ay
            t = max(0., min(1., ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
            best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
        return width / 2 - best
    return f


def frame(x0, y0, w, h, width=1):
    """속 빈 네모. 방의 벽이나 테두리."""
    return cut(box(x0, y0, w, h), box(x0 + width, y0 + width, w - 2 * width, h - 2 * width))


def checker(x0, y0, w, h, cell=4):
    """바둑판 무늬."""
    return lambda x, y: .5 if x0 <= x < x0 + w and y0 <= y < y0 + h and (int((x - x0) // cell) + int((y - y0) // cell)) % 2 == 0 else -1


def join(*shapes):
    return lambda x, y: max(f(x, y) for f in shapes)


def cut(shape, *holes):
    return lambda x, y: min([shape(x, y)] + [-h(x, y) for h in holes])


def both(*shapes):
    return lambda x, y: min(f(x, y) for f in shapes)


def inside(shape, by):
    """가장자리에서 by 타일 들어온 안쪽."""
    return lambda x, y: shape(x, y) - by


def rough(shape, amount=1., seed=0):
    """가장자리를 구불구불하게. amount 는 드나드는 타일 수."""
    a, b, c = (seed * k % 6.283 for k in (1.7, 2.9, 4.3))
    return lambda x, y: shape(x, y) + amount * .45 * (
        1.3 * math.sin(x * .55 + y * .21 + a) + 1.1 * math.sin(y * .63 - x * .17 + b) + .7 * math.sin((x + y) * .9 + c))


def patches(seed=0, amount=.5):
    """얼룩. amount 는 0(없음)~1(가득). both 로 땅 안쪽에만 둔다."""
    a, b = seed * 1.3 % 6.283, seed * 2.1 % 6.283
    return lambda x, y: (math.sin(x * .33 + a) + math.sin(y * .41 + x * .13 + b)) * 1.5 + (amount - .5) * 6


# --- 설계의 ground.py 읽기 ---

class Ground:
    """ground.py 의 값과 싸움터를 늘어놓는 셈."""

    def __init__(self, file: str, players: int):
        os.sys.path[:0] = [HERE]
        got = runpy.run_path(file)
        miss = [k for k in NEED if k not in got]
        if miss:
            raise ValueError(f"{file} 에 빠진 값이 있습니다: {', '.join(miss)}")
        self.tileset_name, self.base, self.border = got["TILESET"], got["BASE"], got["BORDER"]
        if self.tileset_name not in TILESETS:
            raise ValueError(f"모르는 TILESET 입니다: {self.tileset_name}. 쓸 수 있는 것: {', '.join(TILESETS)}")
        self.tileset = TILESETS[self.tileset_name]
        (self.w, self.h), self.columns, self.gap = got["ARENA"], got["COLUMNS"], got["GAP"]
        self.start, self.home, self.spots, self.layers = got["START"], got["HOME"], got["SPOTS"], [(*x, "isom")[:3] for x in got["layers"]()]
        self.decor = got.get("DECOR", 2)
        if self.decor not in DECOR:
            raise ValueError("DECOR 는 0(없음)~3(많음) 입니다")
        if any(how not in ("isom", "flat") for _n, _f, how in self.layers):
            raise ValueError('layers 의 셋째 값은 "isom"(붓, 절벽과 물가가 이어진다) 이나 "flat"(타일을 네모로 깐다) 입니다')
        self.players = players
        if (self.w + self.gap) % 4 or (self.h + self.gap) % 2:
            raise ValueError("ARENA 너비+GAP 은 4의 배수, 높이+GAP 은 2의 배수여야 싸움터마다 같은 타일이 나옵니다")
        if not 1 <= len(self.spots) <= 8:
            raise ValueError("SPOTS 는 1~8곳입니다. 적이 나오고 돌아다니는 자리입니다")
        self.center = "center" if "center" in self.spots else next(iter(self.spots))      # 적이 뭉쳐 지키는 곳
        self.columns = min(self.columns, players)
        self.rows = math.ceil(players / self.columns)
        need = (self.columns * (self.w + self.gap) - self.gap, self.rows * (self.h + self.gap) - self.gap)
        try:
            self.size = tuple(next(s for s in SIZES if s >= n) for n in need)
        except StopIteration:
            raise ValueError(f"맵이 256 을 넘습니다: {need[0]}x{need[1]} 타일") from None
        self.margin = ((self.size[0] - need[0]) // 2 // 4 * 4, (self.size[1] - need[1]) // 2 // 2 * 2)
        for name, (x, y) in {"START": self.start, "HOME": self.home, **self.spots}.items():
            if not (2 <= x < self.w - 2 and 2 <= y < self.h - 2):
                raise ValueError(f"{name} 이 싸움터({self.w}x{self.h}) 가장자리나 밖입니다: ({x}, {y})")

    def origin(self, p: int) -> tuple[int, int]:
        """p 번 사람(1부터) 싸움터의 왼쪽 위 타일."""
        c, r = (p - 1) % self.columns, (p - 1) // self.columns
        return self.margin[0] + c * (self.w + self.gap), self.margin[1] + r * (self.h + self.gap)

    def territory(self, p: int) -> tuple[int, int, int, int]:
        """p 번 싸움터 로케이션. 사이 띠의 절반과 맵 끝까지 넣어 빈틈을 없앤다."""
        x, y = self.origin(p)
        c, r = (p - 1) % self.columns, (p - 1) // self.columns
        half = self.gap // 2
        last = c == self.columns - 1 or p == self.players
        return (0 if c == 0 else x - half, 0 if r == 0 else y - half,
                self.size[0] if last else x + self.w + self.gap - half,
                self.size[1] if r == self.rows - 1 else y + self.h + self.gap - half)

    def spare(self) -> tuple[int, int, int, int] | None:
        """마지막 줄에 싸움터가 없는 빈칸. 없으면 None."""
        c = self.players % self.columns
        y = self.origin(self.players)[1]
        return (self.margin[0] + c * (self.w + self.gap) - self.gap // 2, 0 if self.rows == 1 else y - self.gap // 2, *self.size) if c else None

    def spot_box(self, p: int, name: str) -> tuple[int, int, int, int]:
        ox, oy = self.origin(p)
        x, y = self.start if name == "start" else self.spots[name]
        return ox + x - SPOT // 2, oy + y - SPOT // 2, ox + x - SPOT // 2 + SPOT, oy + y - SPOT // 2 + SPOT


class Tiles:
    """타일을 한 칸씩 까는 붓. 바닥 그림은 가로 두 칸이 한 짝이라 같은 변종 번호를 쓴다."""

    def __init__(self, cli, scmap, tileset: int):
        self.all, self.groups = scmap.tileset_tiles(cli, tileset), {}
        for group, name in sorted(scmap.group_terrain_name(tileset).items()):
            self.groups.setdefault(name, []).append(group)
        self.pool = {n: scmap._pair_variants(self.all, g[0], g[1]) for n, g in self.groups.items()}
        self.wall = WALLS.get(tileset)
        whole = lambda g, v: self.all.get(g << 4 | v) and not self.all[g << 4 | v][4]          # 조금도 못 걷는 그림만
        self.looks = [v for v in range(16) if whole(self.wall[0], v) and whole(self.wall[1], v)
                      and self.all.get(self.wall[2] << 4 | v) and self.all.get(self.wall[3] << 4 | v)][:4] if self.wall else []

    def floor(self, name: str, x: int, y: int) -> int:
        rng, pool = random.Random(f"{x // 2}:{y}:{name}"), self.pool[name]
        plain = [v for v in pool if v < 5] or pool             # 뒤 번호는 얼룩이 있는 무늬다
        return self.groups[name][x % 2] << 4 | rng.choice(plain if rng.random() < .94 else pool)

    def lay(self, rows, name: str, cells: set) -> None:
        for x, y in cells:
            if name == "void":
                rows[y][x] = 0
            elif name == "wall":
                foot = (x, y + 1) not in cells
                rows[y][x] = self.wall[x % 2 + 2 * foot] << 4 | random.Random(x // 2).choice(self.looks)
            else:
                rows[y][x] = self.floor(name, x, y)


def paint(cli, scmap, g: Ground) -> list[bytes]:
    """맵을 그리고 싸움터 하나의 걷기 칸을 돌려준다."""
    types, tiles = cli.terrain_types(), Tiles(cli, scmap, g.tileset)
    names = [(g.base, "isom")] + ([(g.border, "flat")] if g.border else []) + [(n, how) for n, _f, how in g.layers]
    for name, how in names:
        if name in ("wall", "void") and how == "flat":
            if name == "wall" and not tiles.wall:
                raise ValueError(f"{g.tileset_name} 에는 벽으로 쓸 건물 그림이 없습니다. Badlands, Jungle, Desert, Ice, Twilight 에서만 됩니다")
        elif name not in (types if how == "isom" else tiles.pool):
            raise ValueError(f"{g.tileset_name} 에 {name} 지형이 없습니다. 쓸 수 있는 것: {', '.join(types if how == 'isom' else [*tiles.pool, 'wall', 'void'])}")
    # 붓 한 점이 사방으로 두 칸쯤 번진다. 그만큼 안쪽만 칠해야 물길이 메워지지 않는다.
    for i, (name, f, _how) in enumerate(x for x in g.layers if x[2] == "isom"):
        ex, ey = EDGE[0] + 2 * i, EDGE[1] + i   # 덧칠은 밑 땅까지 넓히므로 더 안쪽에서 멈춘다
        cells = [(x, y) for y in range(ey, g.h - ey) for x in range(ex, g.w - ex, 2)
                 if min(f(x, y), f(x - 2, y), f(x + 2, y), f(x, y - 1), f(x, y + 1)) > 0]
        if not cells:
            raise ValueError(f"ground.py 의 {name} 층이 비었습니다. 모양이 싸움터 밖이거나 너무 얇습니다")
        cli.isom_batch([(ox + x, oy + y, types[name], 1) for p in range(1, g.players + 1)
                        for ox, oy in [g.origin(p)] for x, y in cells])
    ox, oy = g.origin(1)
    flat = [x for x in g.layers if x[2] == "flat"]
    if flat:
        rows = cli.tiles(ox, oy, g.w, g.h)
        for name, f, _how in flat:
            cells = {(x, y) for y in range(1, g.h - 1) for x in range(1, g.w - 1) if f(x + .5, y + .5) > 0}
            if not cells:
                raise ValueError(f"ground.py 의 {name} 층이 비었습니다. 모양이 싸움터 밖입니다")
            tiles.lay(rows, name, cells)
        cli.paste_tiles(ox, oy, rows)
        cli._tile_grid = None
    if g.decor:
        decorate(cli, scmap, g)
    # 같은 결이라도 타일은 저마다 다르게 뽑힌다. 1번 것을 그대로 옮겨 자리마다 조건을 같게 한다.
    rows = cli.tiles(ox, oy, g.w, g.h)
    for p in range(2, g.players + 1):
        cli.paste_tiles(*g.origin(p), rows)
    if g.border:                                # 싸움터 사이에 두 칸짜리 띠를 두른다
        for c in range(1, g.columns):
            x0 = g.margin[0] + c * (g.w + g.gap) - g.gap // 2 - 1
            cli.paste_tiles(x0, 0, [[tiles.floor(g.border, x0 + i, y) for i in range(2)] for y in range(g.size[1])])
        for r in range(1, g.rows):
            y0 = g.margin[1] + r * (g.h + g.gap) - g.gap // 2 - 1
            cli.paste_tiles(0, y0, [[tiles.floor(g.border, x, y0 + j) for x in range(g.size[0])] for j in range(2)])
    cli._tile_grid = None
    return [bytes(r) for r in scmap.walk_grid(cli, g.tileset, ox, oy, g.w, g.h)]


def decorate(cli, scmap, g: Ground) -> int:
    """1번 싸움터에 땅 종류에 맞는 작은 장식을 드문드문 놓는다. 걷기를 막는 것은 쓰지 않는다."""
    safe = scmap.doodad_walk_table(g.tileset)
    kinds: dict[str, list[dict]] = {}
    for d in cli.doodad_catalogue():
        info = safe.get(d["id"], {})
        if info.get("walk") and info.get("tiles") and d["w"] * d["h"] <= 12:
            kinds.setdefault(d["kind"], []).append(d)
    name = scmap.group_terrain_name(g.tileset)
    ox, oy = g.origin(1)
    rows = cli.tiles(ox, oy, g.w, g.h)
    keep = [(g.home[0] - 1, g.home[1] - 1, 14, 5)] + [(x - 2, y - 2, 5, 5) for x, y in [g.start, *g.spots.values()]]
    used: set[tuple[int, int]] = set()
    placed = 0
    for y in range(1, g.h - 4):
        for x in range(1, g.w - 4):
            pick = (x * 7919 + y * 104729) % 1009          # 씨앗 없이 고르게 흩어지는 수
            pool = kinds.get(name.get(rows[y][x] >> 4) or "", [])
            if not pool or pick % DECOR[g.decor]:
                continue
            d = pool[pick % len(pool)]
            cells = [(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])]
            if any(a >= g.w or b >= g.h or name.get(rows[b][a] >> 4) != d["kind"] or (a, b) in used
                   or any(kx <= a < kx + kw and ky <= b < ky + kh for kx, ky, kw, kh in keep) for a, b in cells):
                continue
            try:
                scmap.place_doodad(cli, d["id"], ox + x, oy + y, d["w"], d["h"])
            except scmap.CliError:
                continue                                    # 그 결에는 못 놓는 장식이다
            used.update((a + i, b + j) for a, b in cells for i in range(-2, 3) for j in range(-2, 3))
            placed += 1
    if placed:
        cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    return placed
