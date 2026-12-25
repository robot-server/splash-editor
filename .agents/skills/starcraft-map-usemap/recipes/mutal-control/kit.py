"""지형 도구. 설계의 ground.py 가 이 함수들로 싸움터 하나의 모양을 적는다.

모양은 `f(x, y) -> 수` 다. 양수면 안쪽이고, 값은 대략 가장자리까지의 타일 수다.
좌표는 모두 싸움터 왼쪽 위에서 센 타일이다. 싸움터는 하나만 그리고 사람 수만큼 그대로 찍는다.
"""
from __future__ import annotations

import math
import os
import runpy

HERE = os.path.dirname(os.path.realpath(__file__))
TILESETS = {"Badlands": 0, "Space Platform": 1, "Installation": 2, "Ash World": 3, "Jungle": 4,
            "Desert": 5, "Ice": 6, "Twilight": 7}
NEED = ("TILESET", "BASE", "BORDER", "ARENA", "COLUMNS", "GAP", "START", "HOME", "SPOTS", "layers")
SIZES = (64, 96, 128, 192, 256)
SPOT = 5                                    # 적이 나오는 자리의 한 변(타일)
EDGE = (6, 4)                               # 싸움터 옆과 위아래에서 이만큼은 붓을 대지 않는다 (붓이 번지는 폭)


# --- 모양 ---

def blob(cx, cy, rx, ry):
    """둥근 땅이나 물웅덩이."""
    return lambda x, y: (1 - math.hypot((x - cx) / rx, (y - cy) / ry)) * min(rx, ry)


def box(x0, y0, w, h):
    """네모. 그대로 쓰면 반듯하니 rough 와 함께 쓴다."""
    return lambda x, y: min(x - x0, x0 + w - x, y - y0, y0 + h - y)


def diamond(cx, cy, rx, ry):
    """마름모. 등각 지형에서 가장자리가 곧게 나온다."""
    return lambda x, y: (1 - abs(x - cx) / rx - abs(y - cy) / ry) * min(rx, ry) * .7


def ring(cx, cy, rx, ry, width):
    """고리 땅. 가운데가 빈다."""
    return lambda x, y: width / 2 - abs(math.hypot((x - cx) / rx, (y - cy) / ry) - 1) * min(rx, ry)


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
        self.start, self.home, self.spots, self.layers = got["START"], got["HOME"], got["SPOTS"], got["layers"]()
        self.players = players
        if (self.w + self.gap) % 4 or (self.h + self.gap) % 2:
            raise ValueError("ARENA 너비+GAP 은 4의 배수, 높이+GAP 은 2의 배수여야 싸움터마다 같은 타일이 나옵니다")
        if not 3 <= len(self.spots) <= 8:
            raise ValueError("SPOTS 는 3~8곳입니다. 적은 이 자리들 사이를 돌아다닙니다")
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

    def spot_box(self, p: int, name: str) -> tuple[int, int, int, int]:
        ox, oy = self.origin(p)
        x, y = self.start if name == "start" else self.spots[name]
        return ox + x - SPOT // 2, oy + y - SPOT // 2, ox + x - SPOT // 2 + SPOT, oy + y - SPOT // 2 + SPOT


def paint(cli, scmap, g: Ground) -> list[bytes]:
    """맵을 그리고 싸움터 하나의 걷기 칸을 돌려준다."""
    types = cli.terrain_types()
    for name in [g.base] + ([g.border] if g.border else []) + [n for n, _f in g.layers]:
        if name not in types:
            raise ValueError(f"{g.tileset_name} 에 {name} 지형이 없습니다. 쓸 수 있는 것: {', '.join(types)}")
    # 붓 한 점이 사방으로 두 칸쯤 번진다. 그만큼 안쪽만 칠해야 물길이 메워지지 않는다.
    for i, (name, f) in enumerate(g.layers):
        ex, ey = EDGE[0] + 2 * i, EDGE[1] + i   # 덧칠은 밑 땅까지 넓히므로 더 안쪽에서 멈춘다
        cells = [(x, y) for y in range(ey, g.h - ey) for x in range(ex, g.w - ex, 2)
                 if min(f(x, y), f(x - 2, y), f(x + 2, y), f(x, y - 1), f(x, y + 1)) > 0]
        if not cells:
            raise ValueError(f"ground.py 의 {name} 층이 비었습니다. 모양이 싸움터 밖이거나 너무 얇습니다")
        cli.isom_batch([(ox + x, oy + y, types[name], 1) for p in range(1, g.players + 1)
                        for ox, oy in [g.origin(p)] for x, y in cells])
    ox, oy = g.origin(1)
    decorate(cli, scmap, g)
    # 같은 결이라도 타일은 저마다 다르게 뽑힌다. 1번 것을 그대로 옮겨 자리마다 조건을 같게 한다.
    rows = cli.tiles(ox, oy, g.w, g.h)
    for p in range(2, g.players + 1):
        cli.paste_tiles(*g.origin(p), rows)
    if g.border:
        draw_border(cli, scmap, g, rows)
    return [bytes(r) for r in scmap.walk_grid(cli, g.tileset, ox, oy, g.w, g.h)]


def draw_border(cli, scmap, g: Ground, rows) -> None:
    """싸움터 사이에 두 칸짜리 띠를 두른다. 넘어가면 안 되는 곳을 눈으로 보여 준다."""
    name = scmap.group_terrain_name(g.tileset)
    flat = sorted({v for r in rows for v in r if name.get(v >> 4) == g.border})
    if not flat:
        raise ValueError(f"BORDER 는 layers 에서 칠한 지형 중 하나여야 합니다: {g.border}")
    tile = lambda i: flat[i * 7 % len(flat)]
    for c in range(1, g.columns):
        cli.paste_tiles(g.margin[0] + c * (g.w + g.gap) - g.gap // 2 - 1, 0,
                        [[tile(2 * y), tile(2 * y + 1)] for y in range(g.size[1])])
    for r in range(1, g.rows):
        cli.paste_tiles(0, g.margin[1] + r * (g.h + g.gap) - g.gap // 2 - 1,
                        [[tile(x + 3 * y) for x in range(g.size[0])] for y in range(2)])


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
            if not pool or pick % 7:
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
