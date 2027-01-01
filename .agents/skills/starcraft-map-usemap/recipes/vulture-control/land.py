"""설계의 palette, terrain, decor 를 맵에 그리고, 그려진 맵에서 걷는 칸을 다시 읽는다.

    python3 land.py types 5          타일셋 5 의 지형 이름마다 걸을 수 있는지, 높이, 놓을 수 있는 장식 수
    python3 land.py look 설계.json    걷는 자리를 글자로 본다 (좌표 찾기)

palette 는 terrain 이 쓰는 이름마다 무엇으로 칠할지 적은 표다. 까는 방법이 셋이라 맵마다 고르거나 섞는다.
    "Dirt"          그 지형의 타일을 칸마다 네모로 깐다(rect)
    "isom:Dirt"     에디터의 지형 붓으로 칠한다. 절벽과 물가가 저절로 이어지고 가장자리가 비스듬해진다
    "building"      건물 벽. 얇은 벽과 방을 그린다      "void"  아무것도 없는 검은 칸
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import random
import sys
import tempfile
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import scmap  # noqa: E402

TILESETS = ("Badlands", "Space", "Installation", "Ashworld", "Jungle", "Desert", "Ice", "Twilight")
SHAPES = {"rect": ("box",), "oval": ("at", "size"), "poly": ("points",), "line": ("points", "width"),
          "checker": ("box", "cell"), "frame": ("box", "width")}
# 건물 벽: 앞면 왼쪽·오른쪽, 그 아래 받침 왼쪽·오른쪽 타일 그룹. ../zombie-survival/rooms.py 와 같은 표다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}


def names(tileset: int) -> dict[str, list[int]]:
    out: dict = {}
    for group, name in sorted(scmap.group_terrain_name(tileset).items()):
        out.setdefault(name, []).append(group)
    return out


def faults(d: dict) -> list[str]:
    """그리기 전에 알 수 있는 잘못."""
    out, have, ts = [], names(d["tileset"]), d["tileset"]
    for key, what in d["palette"].items():
        name = what.removeprefix("isom:")
        if what == "building" and ts not in WALLS:
            out.append(f"palette.{key}: 타일셋 {ts} 에는 건물 벽이 없습니다. {', '.join(map(str, WALLS))} 에서 됩니다")
        elif what not in ("building", "void") and name not in have:
            out.append(f"palette.{key}: {name} 은 타일셋 {ts}({TILESETS[ts]}) 에 없습니다. 쓸 수 있는 것: {', '.join(have)}, void"
                       + (", building" if ts in WALLS else ""))
    for i, op in enumerate(d["terrain"] if isinstance(d["terrain"], list) else [], 1):
        if op["with"] not in d["palette"]:
            out.append(f"terrain {i}번째: {op['with']} 이 palette 에 없습니다. 있는 것: {', '.join(d['palette'])}")
    for i, row in enumerate(d["decor"], 1):
        if row["on"] not in {v["kind"] for v in scmap.doodad_walk_table(ts).values()}:
            out.append(f"decor {i}번째: {row['on']} 에 놓을 장식이 타일셋 {ts} 에 없습니다. land.py types {ts} 로 보세요")
    return out


# --- 밑그림 ---

def _inside(op: dict):
    """그림 한 줄을 (칸 가운데가 안에 드는가) 함수로 바꾼다."""
    kind = op["draw"]
    if kind == "oval":
        (cx, cy), (rx, ry) = op["at"], op["size"]
        return lambda px, py: ((px - cx) / rx) ** 2 + ((py - cy) / ry) ** 2 <= 1
    if kind == "poly":
        pts = op["points"]

        def poly(px, py):
            odd = False
            for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
                if (ay > py) != (by > py) and px < (bx - ax) * (py - ay) / (by - ay) + ax:
                    odd = not odd
            return odd
        return poly
    if kind == "line":
        pts, half = op["points"], op["width"] / 2

        def line(px, py):
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                dx, dy = bx - ax, by - ay
                t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / ((dx * dx + dy * dy) or 1)))
                if math.hypot(px - ax - t * dx, py - ay - t * dy) <= half:
                    return True
            return False
        return line
    x, y, w, h = op["box"]
    box = lambda px, py: x <= px < x + w and y <= py < y + h
    if kind == "frame":                         # 속이 빈 네모. 방의 벽
        n = op["width"]
        return lambda px, py: box(px, py) and not (x + n <= px < x + w - n and y + n <= py < y + h - n)
    if kind == "checker":
        n = op["cell"]
        return lambda px, py: box(px, py) and (px - x) // n % 2 == (py - y) // n % 2
    return box


def sketch(d: dict) -> list[list[str]]:
    """칸마다 palette 이름을 적은 격자. 처음은 palette 의 첫 이름이고 위에서부터 차례로 덮는다."""
    w, h = d["size"]
    grid = [[next(iter(d["palette"]))] * w for _ in range(h)]
    if isinstance(d["terrain"], str):           # 설계 옆의 짧은 파이썬 파일
        path = os.path.join(os.path.dirname(d.get("_path", "")), d["terrain"])
        spec = importlib.util.spec_from_file_location("terrain_" + hashlib.md5(path.encode()).hexdigest(), path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.draw(grid, d)
        return grid
    for op in d["terrain"]:
        test, flip = _inside(op), op.get("mirror", "")
        for y in range(h):
            for x in range(w):
                spots = [(x + .5, y + .5)]
                if "x" in flip:
                    spots += [(w - a, b) for a, b in spots]
                if "y" in flip:
                    spots += [(a, h - b) for a, b in spots]
                if any(test(a, b) for a, b in spots):
                    grid[y][x] = op["with"]
    return grid


# --- 맵에 그리기 ---

def _paint(cli, d: dict, plan: list) -> None:
    ts, pal, (w, h) = d["tileset"], d["palette"], d["size"]
    types = cli.terrain_types()
    strokes = [(x, y, types[what[5:]], 1) for key, what in pal.items() if what.startswith("isom:")
               for y in range(h) for x in range(0, w, 2) if plan[y][x] == key and (x // 2 + y) % 2 == 0]
    if strokes:
        cli.isom_batch(strokes)
        scmap.settle_tile_variants(cli, ts, d["seed"])
    grid, tiles, have = cli.tiles(0, 0, w, h), scmap.tileset_tiles(cli, ts), names(ts)
    pool = {n: scmap._pair_variants(tiles, g[0], g[1]) for n, g in have.items()}
    left, right, low_l, low_r = WALLS.get(ts, (0, 0, 0, 0))
    solid = [v for v in range(16) if all(tiles.get(g << 4 | v) and not tiles[g << 4 | v][4] for g in (left, right))
             and all(tiles.get(g << 4 | v) for g in (low_l, low_r))] if left else []
    for y in range(h):
        for x in range(w):
            what = pal[plan[y][x]]
            rng = random.Random(f"{d['seed']}:{x // 2}:{y}:{what}")        # 가로 두 칸이 한 짝이라 같은 번호를 쓴다
            if what == "void":
                grid[y][x] = 0
            elif what == "building":
                look = random.Random(f"{d['seed']}:{x // 2}").choice(solid[:4])
                foot = y + 1 < h and pal[plan[y + 1][x]] != "building"
                grid[y][x] = ((low_r if x % 2 else low_l) if foot else (right if x % 2 else left)) << 4 | look
            elif not what.startswith("isom:"):
                plain = [v for v in pool[what] if v < 5] or pool[what]     # 뒤 번호는 얼룩이 있는 무늬다
                grid[y][x] = have[what][x % 2] << 4 | rng.choice(plain if rng.random() < .94 else pool[what])
    if any(not v.startswith("isom:") for v in pal.values()):
        cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


def _dress(cli, d: dict, busy: set) -> int:
    """decor 에 적은 만큼 장식을 놓는다. 걷는 땅에는 길을 안 막는 것만 놓는다. 놓은 수를 돌려준다."""
    if not d["decor"]:
        return 0
    ts, (w, h), rng = d["tileset"], d["size"], random.Random(f"{d['seed']}:장식")
    kinds, walk = scmap.group_terrain_name(ts), scmap.doodad_walk_table(ts)
    grid, shapes, used, rows = cli.tiles(0, 0, w, h), cli.doodad_catalogue(), set(busy), []
    for want in d["decor"]:
        pool = [k for k in shapes if k["kind"] == want["on"] and k["w"] * k["h"] <= want.get("max", 12)
                and (walk.get(k["id"], {}).get("walk") or want["on"] in ("Water", "Tar", "Ice"))]
        done = 0
        for _ in range(want["count"] * 60 if pool else 0):
            if done == want["count"]:
                break
            item, x, y = rng.choice(pool), rng.randrange(1, w - 5), rng.randrange(1, h - 5)
            cells = {(x + i, y + j) for i in range(item["w"]) for j in range(item["h"])}
            if cells & used or any(a >= w - 1 or b >= h - 1 or kinds.get(grid[b][a] >> 4) != want["on"] for a, b in cells):
                continue
            rows.append(f"doodad {x * 32 + item['w'] * 16} {y * 32 + item['h'] * 16} {item['id']} 0 1")
            used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
            done += 1
    if rows:
        with tempfile.NamedTemporaryFile("w", suffix=".objects") as f:
            f.write(f"splash-objects 1\n{w} {h}\n" + "\n".join(rows) + "\n")
            f.flush()
            cli.edit("object", "paste", cli.path, "0", "0", f.name, "--install", cli.install)
        cli._tile_grid = None
    return len(rows)


class Ground:
    """다 그린 맵에서 읽은 땅. 모의와 검사는 밑그림이 아니라 이것을 본다."""

    def __init__(self, cli, d: dict, plan: list, decor: int):
        self.w, self.h = d["size"]
        self.plan, self.decor = plan, decor
        self.mini = [[bool(v) for v in row] for row in scmap.walk_grid(cli, d["tileset"], 0, 0, self.w, self.h)]
        block = lambda x, y: [self.mini[y * 4 + j][x * 4 + i] for j in range(4) for i in range(4)]
        self.walk = [[all(block(x, y)) for x in range(self.w)] for y in range(self.h)]      # 한 칸을 다 걸을 수 있다
        self.shut = 1 - sum(map(sum, self.mini)) / (self.w * self.h * 16)
        kinds, facts = scmap.group_terrain_name(d["tileset"]), scmap.tileset_tiles(cli, d["tileset"])
        rows = cli.tiles(0, 0, self.w, self.h)
        self.kind = [[kinds.get(t >> 4, "장식") for t in row] for row in rows]
        self.level = [[(facts.get(t) or (0,))[0] for t in row] for row in rows]

    def region(self, box) -> set:
        """네모의 가운데에서 걸어갈 수 있는 칸 전부."""
        cells = {(x, y) for y in range(self.h) for x in range(self.w) if self.walk[y][x]}
        at = cell(box)
        return set(flood(cells, at)) if at in cells else set()

    def leaks(self, box) -> set:
        """반 칸짜리 틈까지 따라가며 닿는 칸."""
        x, y = cell(box)
        far, todo = {(x * 4 + 2, y * 4 + 2)}, [(x * 4 + 2, y * 4 + 2)]
        while todo:
            x, y = todo.pop()
            for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if c not in far and 0 <= c[0] < self.w * 4 and 0 <= c[1] < self.h * 4 and self.mini[c[1]][c[0]]:
                    far.add(c)
                    todo.append(c)
        return {(x // 4, y // 4) for x, y in far}


_made: dict = {}


def make(d: dict) -> tuple[bytes, Ground]:
    """땅만 있는 맵과 거기서 읽은 땅. 같은 땅은 한 번만 그린다."""
    plan, busy = sketch(d), set()
    for x, y, w, h in [*d["places"].values(), *[(*at, *d["shop"]["size"]) for at in d["shop"].get("at", [])],
                       *[(b["at"][0] - 2, b["at"][1] - 2, 5, 5) for b in d["shop"]["beacons"]]]:
        busy |= {(a, b) for a in range(x, x + w) for b in range(y, y + h)}
    key = json.dumps([d["tileset"], d["palette"], d["decor"], d["seed"], plan, sorted(busy) if d["decor"] else 0])
    if key not in _made:
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "land.scx")
            base = next((v[5:] for v in d["palette"].values() if v.startswith("isom:")), None)
            cli = scmap.new_map(path, *d["size"], d["tileset"], terrain=base, melee=False)
            _paint(cli, d, plan)
            ground = Ground(cli, d, plan, _dress(cli, d, busy))
            with open(path, "rb") as f:
                _made[key] = f.read(), ground
    return _made[key]


# --- 칸 셈 ---

def centre(box) -> tuple[float, float]:
    """칸 네모의 가운데(픽셀). Create Unit 은 로케이션 가운데에 만든다."""
    x, y, w, h = box
    return (x + w / 2) * 32, (y + h / 2) * 32


def cell(box) -> tuple[int, int]:
    x, y = centre(box)
    return int(x // 32), int(y // 32)


def wide(cells: set, n: int) -> set:
    """n 칸 너비로 지나갈 수 있는 자리. (x, y) 는 n x n 의 왼쪽 위 칸이다."""
    run: dict = {}
    for x, y in sorted(cells, reverse=True):
        run[x, y] = 1 + min(run.get((x + 1, y), 0), run.get((x, y + 1), 0), run.get((x + 1, y + 1), 0))
    return {c for c, v in run.items() if v >= n}


def flood(cells: set, start, corners: bool = False) -> dict:
    """start 에서 이어진 칸과 거리. corners 면 모서리로도 이어진 것으로 본다."""
    far, queue = {start: 0}, deque([start])
    while queue:
        x, y = queue.popleft()
        for c in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1), *(((x + 1, y + 1), (x + 1, y - 1), (x - 1, y + 1), (x - 1, y - 1)) if corners else ())):
            if c in cells and c not in far:
                far[c] = far[x, y] + 1
                queue.append(c)
    return far


def bounds(cells: set) -> tuple[int, int, int, int]:
    xs, ys = [c[0] for c in cells], [c[1] for c in cells]
    return min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "types":
        ts, table = int(sys.argv[2]), scmap.doodad_walk_table(int(sys.argv[2]))
        with tempfile.TemporaryDirectory() as tmp:
            facts = scmap.tileset_tiles(scmap.new_map(os.path.join(tmp, "t.scx"), 64, 64, ts, melee=False), ts)
        print("걷기  높이  길 안 막는 장식  이름")
        for name, groups in names(ts).items():
            f = next((facts[t] for t in range(groups[0] << 4, (groups[0] << 4) + 16) if t in facts), (0, 0, 0, 0, 0))
            print(f"{'o' if f[4] == 0xFFFF else 'x':>3} {f[0]:>5} {sum(v['kind'] == name and v['walk'] for v in table.values()):>10}       {name}")
        print("building" if ts in WALLS else "건물 벽은 없다")
    elif len(sys.argv) == 3 and sys.argv[1] == "look":
        import design
        d = design.load(sys.argv[2])
        g = make(d)[1]
        near = g.region(next(iter(d["places"].values())))
        print("     " + "".join(str(x // 10) if x % 10 == 0 else " " for x in range(g.w)))
        for y in range(g.h):
            print(f"{y:>4} " + "".join("." if (x, y) in near else "o" if g.walk[y][x] else "#" for x in range(g.w)))
    else:
        sys.exit(__doc__)
