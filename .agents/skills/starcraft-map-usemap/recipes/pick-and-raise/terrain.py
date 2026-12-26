"""판의 땅을 만든다: 빈터와 길만 남기고 나머지를 절벽과 못 걷는 못으로 채운다.

빈터와 길(꺾은선)을 설계에서 읽는다. 빈터는 타원(`r`, `stretch`)이나 네모(`box`)이고,
길이 하나도 안 닿는 빈터는 사방이 막힌 방이 된다. 가장자리는 잡음으로 흐트러뜨려
원이나 네모로 보이지 않게 한다. 붓질은 모두 ISOM 이라 절벽과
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


def edge(s, x, y) -> float:
    """빈터 가장자리까지의 거리(타일). 안쪽이면 0 이하다."""
    if "box" in s:
        dx, dy = abs(x - s["x"]) - s["box"][0] / 2, abs(y - s["y"]) - s["box"][1] / 2
        return math.hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0)
    return math.hypot((x - s["x"]) / s.get("stretch", 1.0), y - s["y"]) - s["r"]


def closed_rooms(design) -> list[str]:
    """길이 하나도 안 닿는 빈터"""
    on = {n for r in design["terrain"]["roads"] for n in r["between"]}
    return [n for n in design["terrain"]["clearings"] if n not in on]


def openness(design: dict):
    """(x, y) 가 열린 땅에서 얼마나 떨어졌는지. 0 이하면 열린 땅이다."""
    spots = design["terrain"]["clearings"]
    roads = design["terrain"]["roads"]
    wob = Noise(design["terrain"]["seed"], 7)
    fine = Noise(design["terrain"]["seed"] + 1, 3)

    def f(x, y):
        best, rough = 1e9, 1.0
        for s in spots.values():
            d = edge(s, x, y)
            if d < best:
                best, rough = d, .25 if "box" in s else 1.0    # 건물이 빽빽한 방은 덜 흐트러뜨린다
        for no, r in enumerate(roads):
            pts, half = r["points"], r["half"] + design.get("_wide", {}).get(no, 0)
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                d = _segment(x, y, ax, ay, bx, by) - half
                if d < best:
                    best, rough = d, 1.0
        # 바깥으로는 마음껏 번지되, 안으로는 길이 막히지 않을 만큼만 파고든다.
        return best + rough * min(.9, 1.3 * wob(x, y) + 0.6 * fine(x, y))
    return f


def pads(design: dict) -> list[tuple[float, float]]:
    """비콘이 놓이는 타일 자리 모두"""
    pl = design["places"]
    return [tuple(p) for p in (*pl["picks"].values(), pl["hero"], *pl["trade"])]


def keep_clear(design: dict) -> list[tuple[float, float, float, float]]:
    """장식을 놓지 않을 네모(왼쪽, 위, 너비, 높이): 비콘, 건물 방, 게이트 둘레"""
    spots = design["terrain"]["clearings"]
    out = [(x - 3, y - 4, 6, 7) for x, y in pads(design)]
    x, y = design["places"]["yard_exit"]
    out.append((x - 3, y - 3, 6, 6))
    for n, s in spots.items():
        if "box" in s:
            out.append((s["x"] - s["box"][0] / 2, s["y"] - s["box"][1] / 2, *s["box"]))
    for z in design["zones"]:
        s = spots[z["spot"]]
        a, b = s["r"] * .75 * s.get("stretch", 1), s["r"] * .75
        out.append((s["x"] - a, s["y"] - b, a * 2, b * 2))
    return out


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

    marks, rooms = pads(design), [t["clearings"][n] for n in closed_rooms(design)]

    def near_middle(x, y):
        """건물과 발판이 설 빈터 한복판은 지을 수 있는 맨바닥으로 둔다."""
        return (any(edge(s, x, y) < 0 if "box" in s else edge(s, x, y) < -s["r"] * .12
                    for s in t["clearings"].values())
                or any(math.hypot(x - a, y - b) < 4.5 for a, b in marks))

    def near_room(x, y):
        """닫힌 방 둘레는 절벽으로만 두른다. 못과 절벽이 만나면 턱이 생겨 새기 쉽다."""
        return any(edge(r, x, y) < 5 for r in rooms)

    diamonds = [(2 * i, j) for i in range(w // 2 + 1) for j in range(h + 1)
                if (i + j) % 2 == 0]
    wall, pond, accent, crown = [], [], [], []
    for x, y in diamonds:
        d = gap(x, y)
        # 물가는 절벽보다 얇아서 길 쪽으로 조금 더 다가와도 된다.
        wet = lake(x, y) > t["pond_level"] and not near_room(x, y)
        for a, b, kind in design.get("_mend", ()):           # 샜던 자리는 한 가지로만 채운다
            if math.hypot(x - a, y - b) < 7:
                wet = kind == "pond"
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
    have, mask = {}, {}
    for tile, fact in scmap.tileset_tiles(cli, ts).items():
        have.setdefault(tile >> 4, []).append(tile & 15)
        mask[tile] = bin(fact[4]).count("1")
    flat = scmap.group_terrain_name(ts)
    grid = cli.tiles(0, 0, w, h)
    for x in range(0, w, 2):
        cols = [v for v in (x, x + 1) if v < w]
        runs, run = [], []
        for y in range(h + 1):
            if y < h and not all(grid[y][v] >> 4 in flat for v in cols):
                run.append(y)
            elif run:
                runs.append(run)
                run = []
        for run in runs:
            groups = [grid[y][v] >> 4 for y in run for v in cols if grid[y][v] >> 4 not in flat]
            rng = random.Random(f"{t['seed']}:{x}:{run[0]}")
            # 걸을 수 있는 칸이 많은 변형은 절벽에 턱을 만들어 유닛이 샌다. 가장 적은 것부터 쓴다.
            order = sorted(rng.sample(range(16), 16), key=lambda i: sum(mask.get(g << 4 | i, 9) for g in groups))
            for y in run:
                for v in cols:
                    g = grid[y][v] >> 4
                    if g not in flat and g in have:
                        grid[y][v] = g << 4 | next(i for i in order if i in have[g])
        for y in range(h):
            for v in cols:
                g = grid[y][v] >> 4
                if g in flat and g in have:
                    rng = random.Random(f"{t['seed']}:{v}:{y}")
                    plain = [i for i in have[g] if i < 8] or have[g]     # 8번부터는 드문 무늬다
                    grid[y][v] = g << 4 | rng.choice(plain if rng.random() < .93 else have[g])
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
        if d["w"] * d["h"] > 16 or d["h"] >= 5 or not fact.get("tiles"):    # 5칸 높이는 램프와 다리 조각이다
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


def route_faults(grid, design: dict) -> list[tuple]:
    """가장 작은 유닛에게 샛길이 없고, 가장 큰 유닛에게도 길이 이어지는지 본다.

    (막아 본 자리, 빈터, 빈터, "샘" 또는 "끊김") 의 목록이다. 비면 괜찮다.
    """
    added = design.get("added", ())       # 나중에 더한 구역은 돌아가는 길이 있어도 된다
    small = [f for f in _route_faults(_fits(grid, 2), design) if f[3] == "샘" and not {f[0], f[1], f[2]} & set(added)]
    return small + [f for f in _route_faults(_fits(grid, 5), design) if f[3] == "끊김"]


def fault_words(faults) -> list[str]:
    return [f"{a}–{b} " + ("사이에 샛길이 났습니다" if k == "샘" else "길을 큰 유닛이 못 지나갑니다")
            + (f" ({cut} 을 막았을 때)" if cut else "") for cut, a, b, k in faults]


def mend(grid, design: dict, faults) -> None:
    """샌 자리는 그 둘레를 절벽이나 못 한 가지로 채우고, 좁은 길은 조금 넓히도록 적어 둔다.

    절벽과 못이 맞닿으면 그 사이에 걸을 수 있는 띠가 생긴다. 띠가 이어지면 샌다.
    """
    marks, wide = design.setdefault("_mend", []), design.setdefault("_wide", {})
    far = openness(design)
    done = 0
    small = _fits(grid, 2)
    for cut, a, b, kind in faults:
        if kind == "샘" and done < 3:
            path = _path(small, _heart(small, design, a), _heart(small, design, b), _closed(design, cut))
            if not path:
                continue
            x, y = max(((x // 4, y // 4) for x, y in path), key=lambda p: far(*p))
            near = [k for p, q, k in marks if math.hypot(p - x, q - y) < 7]
            if any((x, y) == m[:2] for m in marks[len(marks) - done:]):
                continue
            marks.append((x, y, "pond" if near and near[-1] == "cliff" else "cliff"))
            done += 1
    if not done:
        pairs = {frozenset(f[1:3]) for f in faults if f[3] == "끊김"}
        for no, r in enumerate(design["terrain"]["roads"]):
            if frozenset(r["between"]) in pairs:
                wide[no] = wide.get(no, 0) + .5


def _heart(grid, design, n):
    s = design["terrain"]["clearings"][n]
    cx, cy = int(s["x"] * 4) + 2, int(s["y"] * 4) + 2
    for r in range(16):
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                if max(abs(dx), abs(dy)) == r and grid[cy + dy][cx + dx]:
                    return cx + dx, cy + dy
    raise ValueError(f"{n} 가운데에 걸을 자리가 없다")


def _closed(design, cut) -> set:
    """막아 볼 빈터가 차지하는 미니타일"""
    if not cut or "box" in design["terrain"]["clearings"][cut]:
        return set()
    s = design["terrain"]["clearings"][cut]
    rx, ry = (s["r"] + 3.5) * s.get("stretch", 1) * 4, (s["r"] + 3.5) * 4
    cx, cy = s["x"] * 4, s["y"] * 4
    return {(x, y) for y in range(int(cy - ry), int(cy + ry) + 1) for x in range(int(cx - rx), int(cx + rx) + 1)
            if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1}


def _path(grid, start, goal, closed) -> list:
    """두 미니타일을 잇는 가장 짧은 길. 없으면 빈 목록."""
    from collections import deque
    h, w = len(grid), len(grid[0])
    came, todo = {start: None}, deque([start])
    while todo:
        p = todo.popleft()
        if p == goal:
            out = []
            while p:
                out.append(p)
                p = came[p]
            return out
        for n in ((p[0] + 1, p[1]), (p[0] - 1, p[1]), (p[0], p[1] + 1), (p[0], p[1] - 1)):
            if 0 <= n[0] < w and 0 <= n[1] < h and n not in came and n not in closed and grid[n[1]][n[0]]:
                came[n] = p
                todo.append(n)
    return []


def _route_faults(grid, design: dict) -> list[tuple]:
    """실제로 걸을 수 있는 길이 설계의 길과 같은지 본다.

    빈터를 하나씩 막아 보고, 그때 남은 빈터들이 설계도대로 갈라지는지
    견준다. 절벽과 못 사이에 난 턱으로 구역을 건너뛰면 여기서 걸린다.
    `grid` 는 미니타일(타일의 1/4) 격자다.
    """
    spots, roads = design["terrain"]["clearings"], design["terrain"]["roads"]
    names = list(spots)
    hearts = {n: _heart(grid, design, n) for n in names}
    faults = []
    for cut in [None, *names]:
        if cut and "box" in spots[cut]:                 # 막힌 방은 잘라 볼 것도 없다
            continue
        closed = _closed(design, cut)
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
                    faults.append((cut, a, b, "끊김" if want[a] == want[b] else "샘"))
    return faults
