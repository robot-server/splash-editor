"""판의 땅을 만든다: 빈터와 길만 남기고 나머지를 절벽과 못 걷는 못으로 채운다.

빈터(원)와 길(꺾은선)을 `data/design.json` 에서 읽는다. 가장자리는 잡음으로
흐트러뜨려 원이나 네모로 보이지 않게 한다. 붓질은 모두 ISOM 이라 절벽과
물가가 저절로 이어진다.
"""
from __future__ import annotations

import math
import random


class Noise:
    """격자 잡음. 외부 모듈 없이 매끈한 값을 -1..1 로 낸다."""

    def __init__(self, seed: int, cell: float):
        self.seed, self.cell, self._v = seed, cell, {}

    def _at(self, i: int, j: int) -> float:
        k = (i, j)
        if k not in self._v:
            self._v[k] = random.Random(f"{self.seed}:{i}:{j}").uniform(-1, 1)
        return self._v[k]

    def __call__(self, x: float, y: float) -> float:
        fx, fy = x / self.cell, y / self.cell
        i, j = math.floor(fx), math.floor(fy)
        u, v = fx - i, fy - j
        u, v = u * u * (3 - 2 * u), v * v * (3 - 2 * v)
        a = self._at(i, j) * (1 - u) + self._at(i + 1, j) * u
        b = self._at(i, j + 1) * (1 - u) + self._at(i + 1, j + 1) * u
        return a * (1 - v) + b * v


def _segment(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    n = dx * dx + dy * dy
    t = 0 if n == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / n))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def openness(design: dict):
    """(x, y) 가 열린 땅에서 얼마나 떨어졌는지. 0 이하면 열린 땅이다."""
    spots = design["terrain"]["clearings"]
    roads = design["terrain"]["roads"]
    wob = Noise(design["terrain"]["seed"], 7)
    fine = Noise(design["terrain"]["seed"] + 1, 3)

    def f(x, y):
        best = 1e9
        for s in spots.values():
            d = math.hypot((x - s["x"]) / s.get("stretch", 1.0), y - s["y"]) - s["r"]
            best = min(best, d)
        for r in roads:
            pts = r["points"]
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                best = min(best, _segment(x, y, ax, ay, bx, by) - r["half"])
        return best + 1.3 * wob(x, y) + 0.6 * fine(x, y)
    return f


def pad_spots(design: dict, row: str, count: int) -> list[tuple[float, float]]:
    """발판 `count` 개를 한 줄로 고르게 늘어놓은 타일 좌표. 목록이 늘면 간격이 좁아진다."""
    r = design["places"][row]
    gap = min(r["gap"], r["span"] / max(1, count - 1))
    if gap < 4:
        raise ValueError(f"{row} 에는 발판을 {int(r['span'] // 4) + 1}개까지 놓을 수 있습니다 (지금 {count}개).")
    return [(r["x"] + (i - (count - 1) / 2) * gap, r["y"]) for i in range(count)]


def paint(cli, design: dict) -> None:
    t = design["terrain"]
    w, h = design["map"]["width"], design["map"]["height"]
    ids = cli.terrain_types()
    kinds = {k: ids[v] for k, v in t["kinds"].items() if isinstance(v, str)}
    accents = [ids[v] for v in t["kinds"]["accents"]]
    gap = openness(design)
    lake = Noise(t["seed"] + 2, 11)
    tint = Noise(t["seed"] + 3, 9)
    which = Noise(t["seed"] + 4, 17)
    top = Noise(t["seed"] + 5, 8)

    pads = pad_spots(design, "choice_row", len(design["lineages"])) \
        + pad_spots(design, "shop_row", len(design["shop"]))

    def near_middle(x, y):
        """건물과 발판이 설 빈터 한복판은 지을 수 있는 맨바닥으로 둔다."""
        return (any(math.hypot(x - s["x"], y - s["y"]) < 5.5 for s in t["clearings"].values())
                or any(math.hypot(x - a, y - b) < 4.5 for a, b in pads))

    def near_room(x, y):
        """닫힌 방 둘레는 절벽으로만 두른다. 못과 절벽이 만나면 턱이 생겨 새기 쉽다."""
        return any(math.hypot((x - t["clearings"][n]["x"]) / t["clearings"][n].get("stretch", 1),
                              y - t["clearings"][n]["y"]) < t["clearings"][n]["r"] + 5
                   for n in ("hall", "shop"))

    diamonds = [(2 * i, j) for i in range(w // 2 + 1) for j in range(h + 1)
                if (i + j) % 2 == 0]
    wall, pond, accent, crown = [], [], [], []
    for x, y in diamonds:
        d = gap(x, y)
        # 물가는 절벽보다 얇아서 길 쪽으로 조금 더 다가와도 된다.
        wet = lake(x, y) > t["pond_level"] and not near_room(x, y)
        if d > (1.2 if wet else 2.2):
            if wet:
                pond.append((x, y, kinds["pond"], 1))
            else:
                wall.append((x, y, kinds["cliff"], 1))
                if d > 6.5 and top(x, y) > 0.2:
                    crown.append((x, y, kinds["crown"], 1))
        elif d < -1.5 and tint(x, y) > t["accent_level"] and not near_middle(x, y):
            accent.append((x, y, accents[0 if which(x, y) > 0 else -1], 1))
    cli.isom_batch(accent)
    cli.isom_batch(wall)
    cli.isom_batch(crown)
    cli.isom_batch(pond)



def settle_variants(cli, design: dict) -> None:
    """타일의 변형 번호를 씨앗으로 다시 정한다.

    CLI 는 새 맵과 지형 칠하기에서 변형을 매번 다르게 뽑는다. 절벽 변형은 걸을 수
    있는 칸까지 달라서, 그대로 두면 같은 씨앗이 어느 날은 통과하고 어느 날은
    길이 끊긴다. 절벽은 위아래 타일이 같은 번호로 이어져야 그림이 맞으므로,
    두 칸 너비의 세로 줄 하나가 번호 순서 하나를 함께 쓴다.
    """
    import scmap
    t, ts = design["terrain"], design["map"]["tileset"]
    w, h = design["map"]["width"], design["map"]["height"]
    have = {}
    for tile in scmap.tileset_tiles(cli, ts):
        have.setdefault(tile >> 4, []).append(tile & 15)
    flat = scmap.group_terrain_name(ts)
    grid = cli.tiles(0, 0, w, h)
    for x in range(0, w, 2):
        order = None
        for y in range(h):
            pair = [v for v in (x, x + 1) if v < w]
            if all(grid[y][v] >> 4 in flat for v in pair):
                order = None
            elif order is None:
                order = random.Random(f"{t['seed']}:{x}:{y}").sample(range(16), 16)
            for v in pair:
                g = grid[y][v] >> 4
                ok = have.get(g)
                if not ok:
                    continue
                if g in flat:
                    rng = random.Random(f"{t['seed']}:{v}:{y}")
                    plain = [i for i in ok if i < 8] or ok     # 8번부터는 드문 무늬다
                    pick = rng.choice(plain if rng.random() < .93 else ok)
                else:
                    pick = next(i for i in order if i in ok)
                grid[y][v] = g << 4 | pick
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


def decorate(cli, design: dict, keep_clear) -> int:
    """빈 땅에 두대드를 흩는다. 놓은 수를 돌려준다.

    한꺼번에 붙인다. 하나씩 놓으면 맵을 그때마다 열고 저장해 1분이 넘는다.
    걸어 다니는 낮은 땅에는 걷기를 막지 않는 것만, 올라갈 수 없는 절벽 위에는
    아무거나 쓴다.
    """
    import os
    import tempfile
    import scmap
    t = design["terrain"]
    w, h, ts = design["map"]["width"], design["map"]["height"], design["map"]["tileset"]
    kinds = t["kinds"]
    table = scmap.doodad_walk_table(ts)
    ground = scmap.group_terrain_name(ts)
    rows = cli.tiles(0, 0, w, h)
    where = [[ground.get(v >> 4) for v in row] for row in rows]
    pool = {}
    for d in cli.doodad_catalogue():
        fact = table.get(d["id"], {})
        if d["w"] * d["h"] > 16 or not fact.get("tiles"):
            continue
        if d["kind"] != kinds["cliff"] and not fact.get("walk"):
            continue
        pool.setdefault(d["kind"], []).append(d)
    rng = random.Random(t["seed"] * 31 + 5)
    cells = [(x, y) for y in range(1, h - 5) for x in range(1, w - 5)]
    rng.shuffle(cells)
    taken, lines = set(), []
    room = {k: int(sum(row.count(k) for row in where) * t["decor_share"]) for k in pool}
    paths = [seg for r in t["roads"] for seg in zip(r["points"], r["points"][1:])]

    def on_road(x, y):
        return any(_segment(x, y, *a, *b) < 2.6 for a, b in paths)
    for x, y in cells:
        k = where[y][x]
        if room.get(k, 0) <= 0:
            continue
        d = rng.choice(pool[k])
        spot = [(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])]
        if any(c in taken or not (c[0] < w and c[1] < h) or where[c[1]][c[0]] != k for c in spot):
            continue
        if k == kinds["base"] and any(on_road(*c) for c in spot):
            continue
        if any(x < a + c and a < x + d["w"] and y < b + e and b < y + d["h"]
               for a, b, c, e in keep_clear):
            continue
        # 둘레 한 칸까지 비워 두 두대드가 맞붙지 않게 한다.
        taken.update((a + i, b + j) for a, b in spot for i in (-1, 0, 1) for j in (-1, 0, 1))
        room[k] -= len(spot)
        lines.append(f"doodad {x * 32 + d['w'] * 16} {y * 32 + d['h'] * 16} {d['id']} 11 1")
    if not lines:
        return 0
    with tempfile.NamedTemporaryFile("w", suffix=".objects", delete=False) as f:
        f.write(f"splash-objects 1\n{w} {h}\n" + "\n".join(lines) + "\n")
    try:
        cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
    finally:
        os.unlink(f.name)
    cli._tile_grid = None
    return len(lines)


# --------------------------------------------------------------- 길 검사

def _flood(grid, start, closed):
    from collections import deque
    h, w = len(grid), len(grid[0])
    seen = {start}
    q = deque([start])
    while q:
        x, y = q.popleft()
        for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if (0 <= n[0] < w and 0 <= n[1] < h and n not in seen
                    and grid[n[1]][n[0]] and n not in closed):
                seen.add(n)
                q.append(n)
    return seen


def _graph_groups(names, roads, without):
    left = [n for n in names if n != without]
    links = {n: set() for n in left}
    for r in roads:
        a, b = r["between"]
        if without not in (a, b):
            links[a].add(b)
            links[b].add(a)
    out = {}
    for n in left:
        if n in out:
            continue
        stack = [n]
        while stack:
            k = stack.pop()
            if k not in out:
                out[k] = n
                stack += links[k]
    return out


def _fits(grid, n):
    """한 변이 미니타일 n 칸인 유닛이 설 수 있는 왼위 자리만 남긴다."""
    h, w = len(grid), len(grid[0])
    run = [[0] * (w + 1) for _ in range(h + 1)]
    for y in range(h - 1, -1, -1):
        for x in range(w - 1, -1, -1):
            if grid[y][x]:
                run[y][x] = 1 + min(run[y + 1][x], run[y][x + 1], run[y + 1][x + 1])
    return [[1 if run[y][x] >= n else 0 for x in range(w)] for y in range(h)]


def route_faults(grid, design: dict) -> list[str]:
    """가장 작은 유닛에게 샛길이 없고, 가장 큰 유닛에게도 길이 이어지는지 본다."""
    added = design.get("added", ())       # 나중에 더한 진영은 돌아가는 길이 있어도 된다
    small = [f for f in _route_faults(_fits(grid, 2), design) if f.endswith("이어졌다")
             and not any(n in f.replace("–", " ").split() for n in added)]
    large = [f for f in _route_faults(_fits(grid, 5), design) if f.endswith("끊겼다")]
    return small + large


def _route_faults(grid, design: dict) -> list[str]:
    """실제로 걸을 수 있는 길이 설계도의 길과 같은지 본다.

    빈터를 하나씩 막아 보고, 그때 남은 빈터들이 설계도대로 갈라지는지
    견준다. 절벽과 못 사이에 난 턱으로 진영을 건너뛰면 여기서 걸린다.
    `grid` 는 미니타일(타일의 1/4) 격자다.
    """
    spots, roads = design["terrain"]["clearings"], design["terrain"]["roads"]
    names = list(spots)

    def heart(n):
        cx, cy = spots[n]["x"] * 4 + 2, spots[n]["y"] * 4 + 2
        for r in range(16):
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) == r and grid[cy + dy][cx + dx]:
                        return cx + dx, cy + dy
        raise ValueError(f"{n} 가운데에 걸을 자리가 없다")
    hearts = {n: heart(n) for n in names}
    faults = []
    for cut in [None, *names]:
        closed = set()
        if cut:
            s = spots[cut]
            rx, ry = (s["r"] + 3.5) * s.get("stretch", 1) * 4, (s["r"] + 3.5) * 4
            cx, cy = s["x"] * 4, s["y"] * 4
            closed = {(x, y) for y in range(int(cy - ry), int(cy + ry) + 1)
                      for x in range(int(cx - rx), int(cx + rx) + 1)
                      if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1}
        want = _graph_groups(names, roads, cut)
        have = {}
        for n in want:
            if n in have:
                continue
            sea = _flood(grid, hearts[n], closed)
            for k in want:
                if hearts[k] in sea:
                    have.setdefault(k, n)
        for a in want:
            for b in want:
                if a < b and (want[a] == want[b]) != (have[a] == have[b]):
                    word = "끊겼다" if want[a] == want[b] else "샛길로 이어졌다"
                    faults.append(f"{cut or '그대로'}: {a}–{b} {word}")
    return faults
