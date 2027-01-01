"""지형. 네모(타일을 하나씩), 붓(ISOM), 섞기(둘레는 붓, 칸은 네모) 가운데 설계가 고른 방법으로 깐다.

바닥 그림은 가로 두 칸이 한 짝이고 번호가 같아야 이어진다. 벽은 건물 지형의 앞면 타일이라 왼쪽 끝과 너비가 짝수여야 한다."""
from __future__ import annotations

import collections
import os
import random
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
import play  # noqa: E402
import scmap  # noqa: E402
from design import CREEP_HELP, rects_touch  # noqa: E402

VOID = "없음"                                    # 아무것도 없는 검은 칸. 못 걷는다
# 타일셋마다 얇은 벽으로 쓰는 타일 그룹: (앞면 왼쪽, 앞면 오른쪽, 그 아래 받침 왼쪽, 받침 오른쪽)
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}


def box(r):
    return [(r[0] + i, r[1] + j) for j in range(r[3]) for i in range(r[2])]


def names(tileset):
    return set(scmap.group_terrain_name(tileset).values()) | {VOID}


def rooms(D):
    return [D.d[k]["rect"] for k in ("shop", "panel", "upgrades") if k in D.d] + [D.hole()]


def faults(D):
    """그리기 전에 알 수 있는 잘못."""
    g, bad, ok = D.d["ground"], [], names(D.d["ground"]["tileset"]) if D.d["ground"]["tileset"] in range(8) else set()
    if not ok:
        return [("지형", "ground.tileset", "0~7 입니다. 0 황무지, 1 우주, 2 시설, 3 화산재, 4 정글, 5 사막, 6 얼음, 7 황혼")]
    rows = [(f"ground.{k}", g[k]) for k in ("wall", "cell", "room", "line", "core") if k in g] + [("ground.core_on", v) for v in g.get("core_on", {}).values()] + [(f"ground.{k}[{i}].terrain", a["terrain"]) for k in ("areas", "patches") for i, a in enumerate(g.get(k, []))]
    rows += [(f"cells.{c}.floor", v["floor"]) for c, v in D.cells.items() if "floor" in v] + ([("panel.floor", D.d["panel"]["floor"]), ("panel.pad", D.d["panel"]["pad"])] if "panel" in D.d else [])
    for where, name in rows:
        if name not in ok:
            bad.append(("지형", where, f"{name} 은 타일셋 {g['tileset']} 에 없습니다. 쓸 수 있는 것: {', '.join(sorted(ok))}"))
    if g["how"] != "네모" and g["wall"] == VOID:
        bad.append(("지형", "ground.wall", "붓으로 까는 지형은 바탕이 '없음' 일 수 없습니다. 물, 용암, 우주처럼 못 걷는 지형을 고르세요."))
    for i, r in enumerate(g.get("walls", [])):
        if g["tileset"] not in WALLS:
            bad.append(("지형", "ground.walls", f"타일셋 {g['tileset']} 에는 얇은 벽 그림이 없습니다. 0, 4, 5, 6, 7 에서 쓰거나 못 걷는 지형을 patches 로 칠하세요."))
            break
        if r[0] % 2 or r[2] % 2 or r[3] < 2:
            bad.append(("지형", f"ground.walls[{i}]", f"{r}: 왼쪽 끝과 너비는 짝수, 높이는 2 넘게 잡아야 벽 그림이 이어집니다."))
        for c, v in D.cells.items():
            if rects_touch(r, D.core(c)):
                bad.append(("지형", f"ground.walls[{i}]", f"{c} 칸의 건물 자리를 덮습니다."))
    return bad


class Painter:
    def __init__(self, cli, D):
        self.c, self.D, self.g, self.ts = cli, D, D.d["ground"], D.d["ground"]["tileset"]
        self.w, self.h = D.size
        self.tiles = scmap.tileset_tiles(cli, self.ts)
        self.seed = D.d["concept"]
        self.flat = collections.defaultdict(list)
        for group, name in sorted(scmap.group_terrain_name(self.ts).items()):
            self.flat[name].append(group)
        self.pool = {n: scmap._pair_variants(self.tiles, gs[0], gs[1]) for n, gs in self.flat.items() if len(gs) > 1}
        L, R, bl, br = WALLS.get(self.ts, (0, 0, 0, 0))
        solid = lambda g, v: self.tiles.get(g << 4 | v) and not self.tiles[g << 4 | v][4]
        self.face = [v for v in range(16) if solid(L, v) and solid(R, v) and self.tiles.get(bl << 4 | v) and self.tiles.get(br << 4 | v)] if L else []

    def floor(self, name, x, y):
        if name == VOID:
            return 0
        rng = random.Random(f"{self.seed}:{x // 2}:{y}:{name}")
        plain = [v for v in self.pool[name] if v < 5] or self.pool[name]
        return self.flat[name][x % 2] << 4 | rng.choice(plain if rng.random() < .96 else self.pool[name])

    def paint(self):
        g, D = self.g, self.D
        brush = {k: v for k, v in self.c.terrain_types().items()}
        if g["how"] in ("붓", "섞기"):
            rows = [(a["rect"], a["terrain"]) for a in g.get("areas", [])]
            if g["how"] == "붓":
                rows += [(c["rect"], c.get("floor", g["cell"])) for c in D.cells.values()] + [(a["rect"], a["terrain"]) for a in g.get("patches", [])] + [(r, g["room"]) for r in rooms(D)]
            for r, name in rows:
                self.c.isom_batch([(x, y, brush[name], 1) for y in range(r[1], r[1] + r[3]) for x in range(r[0] - r[0] % 2, r[0] + r[2], 2) if (x // 2 + y) % 2 == 0])
            scmap.settle_tile_variants(self.c, self.ts, 7)
        grid = self.c.tiles(0, 0, self.w, self.h)

        def lay(r, name):
            for x, y in box(r):
                if x < self.w and y < self.h:
                    grid[y][x] = self.floor(name, x, y)
        if g["how"] == "네모":
            lay([0, 0, self.w, self.h], g["wall"])
            for a in g.get("areas", []):
                lay(a["rect"], a["terrain"])
        if g["how"] != "붓":
            for c in D.cells.values():
                lay(c["rect"], c.get("floor", g["cell"]))
                if "line" in g:
                    x, y, w, h = c["rect"]
                    for edge in ([x, y, w, 1], [x, y + h - 1, w, 1], [x, y, 1, h], [x + w - 1, y, 1, h]):
                        lay(edge, g["line"])
            for a in g.get("patches", []):
                lay(a["rect"], a["terrain"])
            for r in rooms(D):
                lay(r, g["room"])
        if "core" in g:
            for c, v in D.cells.items():                  # core_on: 그 바닥의 칸에서는 이 지형으로. 칸과 색이 같으면 한가운데가 안 보인다
                lay(D.core(c), g.get("core_on", {}).get(v.get("floor", g["cell"]), g["core"]))
        for r in g.get("walls", []):
            self.wall(grid, r)
        if "panel" in D.d:
            if g["how"] != "붓":
                lay(D.d["panel"]["rect"], D.d["panel"]["floor"])
            for x, y in D.pads().values():
                lay([x, y, 2, 2], D.d["panel"]["pad"])
        self.c.paste_tiles(0, 0, grid)
        self.c._tile_grid = None
        self.flatten()
        self.dress()

    def wall(self, grid, r):
        """앞면 두 줄 무늬를 되풀이하고 맨 아래 줄만 받침으로 끝낸다."""
        x0, y0, w, h = r
        L, R, bl, br = WALLS[self.ts]
        rng = random.Random(f"{self.seed}:벽:{x0}:{y0}")
        only = self.face[:4]
        look = {x: rng.choice(only) for x in range(x0 // 2, (x0 + w) // 2 + 1)}
        for x, y in box(r):
            low = y == y0 + h - 1
            if x < self.w and y < self.h:
                grid[y][x] = ((br if x % 2 else bl) if low else (R if x % 2 else L)) << 4 | look[x // 2]

    def flatten(self):
        """건물이 설 자리에 못 짓는 그림이 섞였으면 그 자리만 평평한 바닥으로 바꾼다. 설계가 patches 로 적은 지형은 덮지 않는다. 그 지형이 못 짓는 것이면 problems 가 거절한다."""
        D, grid, fix = self.D, self.c.tiles(0, 0, self.w, self.h), False
        asked = {t: a["terrain"] for a in self.g.get("patches", []) for t in box(a["rect"])} | {t: None for r in self.g.get("walls", []) for t in box(r)}
        for c, v in D.cells.items():
            for b in D.stands():
                for x, y in box(D.foot(c, b)):
                    t = self.tiles.get(grid[y][x])
                    if not t or not t[2] or t[4] != 0xFFFF:
                        for a in (x - x % 2, x - x % 2 + 1):
                            if asked.get((a, y), "") is not None:
                                grid[y][a] = self.floor(asked.get((a, y)) or v.get("floor", self.g["cell"]), a, y)
                        fix = True
        if fix:
            self.c.paste_tiles(0, 0, grid)
            self.c._tile_grid = None

    def dress(self):
        """바위와 풀. 칸에는 걸을 수 있는 것만, 못 걷는 바탕에는 아무거나. 건물 자리와 방은 비운다."""
        share = self.g["decor"]
        if not share:
            return
        rng, D = random.Random(f"{self.seed}:장식"), self.D
        kinds, walk = scmap.group_terrain_name(self.ts), scmap.doodad_walk_table(self.ts)
        grid, pool = self.c.tiles(0, 0, self.w, self.h), collections.defaultdict(list)
        for k in self.c.doodad_catalogue():
            if k["w"] * k["h"] <= 16 and (k["kind"] == self.g["wall"] or walk.get(k["id"], {}).get("walk")):
                pool[k["kind"]].append(k)
        used, rows = {t for r in [*(D.core(c, 2) for c in D.cells), *(D.side(c) for c in D.cells if D.courier), *rooms(D), *self.g.get("walls", [])] for t in box([max(0, r[0] - 1), max(0, r[1] - 1), r[2] + 2, r[3] + 2])}, []
        for _u, _own, x, y in play.preplaced(D):        # 처음 놓는 유닛의 몸이 기둥이나 바위에 걸리지 않게 비운다
            used |= {(x // 32 + i, y // 32 + j) for i in (-1, 0, 1) for j in (-1, 0, 1)}
        if self.g.get("walls"):                         # 문간에 서 있으면 막힌 것처럼 보인다
            used |= {(x, y) for y in range(self.h) for x in range(self.w)} - {t for v in D.cells.values() for t in box(v["rect"])}
        for _ in range(9000):
            if len(rows) >= share * self.w * self.h / 40:
                break
            x, y = rng.randrange(1, self.w - 5), rng.randrange(1, self.h - 5)
            kind = kinds.get(grid[y][x] >> 4)
            if kind not in pool:
                continue
            k = rng.choice(pool[kind])
            cells = {(x + i, y + j) for i in range(k["w"]) for j in range(k["h"])}
            if cells & used or any(b >= self.h or a >= self.w or kinds.get(grid[b][a] >> 4) != kind for a, b in cells):
                continue
            rows.append(f"doodad {x * 32 + k['w'] * 16} {y * 32 + k['h'] * 16} {k['id']} 0 1")
            used |= {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
        if rows:
            paste(self.c, D.size, rows)


def paste(cli, size, rows):
    """유닛, 로케이션, 두대드를 한 번에 붙인다."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "a.objects")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"splash-objects 1\n{size[0]} {size[1]}\n" + "\n".join(rows) + "\n")
        cli.edit("object", "paste", cli.path, "0", "0", path, "--install", cli.install)


def walkable(cli, D):
    """걸을 수 있는 타일. 미니타일 열여섯 가운데 열둘이 열려 있고 가운데가 모두 열린 칸이다."""
    grid = scmap.walk_grid(cli, D.d["ground"]["tileset"], 0, 0, *D.size)
    return {(x, y) for y in range(D.size[1]) for x in range(D.size[0]) if all(grid[y * 4 + j][x * 4 + i] for i in (1, 2) for j in (1, 2))
            and sum(grid[y * 4 + j][x * 4 + i] for i in range(4) for j in range(4)) >= 12}


def reach(start, tiles):
    got, edge = {start} & tiles, [start]
    while edge:
        x, y = edge.pop()
        for t in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if t in tiles and t not in got:
                got.add(t)
                edge.append(t)
    return got


def problems(cli, D, walk):
    """그린 지형에서 건물이 서는가, 이웃한 칸끼리 걸어가지는가, 막은 곳으로 새지 않는가."""
    bad, tiles, d = [], scmap.tileset_tiles(cli, D.d["ground"]["tileset"]), D.d
    say = lambda where, why: bad.append(("지형", where, why))
    grid = cli.tiles(0, 0, *D.size)
    for c in D.order:
        for b in D.stands():
            if not all(tiles.get(grid[y][x], (0,) * 5)[2] for x, y in box(D.foot(c, b))):
                why = " 성큰 같은 저그 건물이 설 크립을 깔려고 잠깐 세우는 건물입니다." if b == CREEP_HELP and b not in [k["building"] for k in D.kinds.values()] else ""
                over = [i for i, a in enumerate(d["ground"].get("patches", [])) if set(box(a["rect"])) & set(box(D.foot(c, b)))]
                say(f"cells.{c}", f"{b} 을 지을 수 없는 바닥입니다.{why} " + (f"ground.patches[{', '.join(map(str, over))}] 이(가) 건물 자리와 겹칩니다. 옮기거나 짓기 되는 지형으로 바꾸세요." if over else "짓기 되는 지형을 고르거나 칸을 옮기세요."))
                break
    whose = {t: c for c, v in D.cells.items() for t in box(v["rect"])}
    # 칸 둘레 다섯 타일까지는 그 칸의 가장자리로 친다. 붓은 바닥을 조금 번지게 칠해서, 그 띠로 옆 다리까지 돌아가는 것을 새는 것으로 잘못 보지 않으려고다
    rim = dict(whose)
    for _ in range(5):
        for (x, y), c in list(rim.items()):
            for t in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if t in walk:
                    rim.setdefault(t, c)
    free = {t for t in walk if t not in rim}
    inside = {c: {t for t in box(v["rect"]) if t in walk} for c, v in D.cells.items()}
    snap = lambda c: min(inside[c], key=lambda t: abs(t[0] - D.mid(c)[0]) + abs(t[1] - D.mid(c)[1])) if inside[c] else None
    for c in D.order:
        size = D.cells[c]["rect"][2] * D.cells[c]["rect"][3]
        if len(inside[c]) < size * .45:
            say(f"cells.{c}", f"걸을 수 있는 땅이 {len(inside[c]) / size:.0%} 뿐입니다. 병력이 못 섭니다.")
    if not D.flying and not bad:
        wide = {c: set() for c in D.order}
        for t, c in rim.items():
            if t in walk:
                wide[c].add(t)
        for i, a in enumerate(D.order):
            for b in D.order[i + 1:]:
                met = snap(b) in reach(snap(a), free | wide[a] | wide[b])
                if b in D.roads[a] and not met:
                    say(f"cells.{a}", f"이웃인 {b} 로 걸어갈 수 없습니다. 길을 내거나 roads 에서 빼세요.")
                elif met and d.get("roads") and b not in D.roads[a]:
                    say(f"cells.{a}", f"roads 에 없는 {b} 로 다른 칸을 안 거치고 갈 수 있습니다. 벽이 새거나 roads 에 빠졌습니다.")
    lonely = [("shop", D.places().get("상점 자리")), *(("panel", [*D.pads()[D.seats[n]["home"][0]], 2, 2]) for n in D.humans if "panel" in d)]
    board = set().union(*inside.values())
    for name, spot in lonely:
        if spot:
            at = next((t for t in box(spot) if t in walk), None)
            got = reach(at, walk) if at else set()
            if not at:
                say(f"{name}.rect", "고르는 유닛이 설 자리가 막혔습니다.")
            elif got & board:
                say(f"{name}.rect", "판과 이어졌습니다. 더 떼세요.")
            goals = [r for k, r in D.places().items() if k.startswith("물건 " if name == "shop" else "발판 ")]
            if at and any(not set(box(r)) & got for r in goals):
                say(f"{name}.rect", "걸어서 못 닿는 비콘이나 발판이 있습니다.")
    hole = [t for t in box(D.hole()) if t in walk]
    if len(hole) < 40:
        say("size", f"오른쪽 아래 끝 {D.hole()} 이 막혔습니다. 건물을 세울 때 유닛을 잠깐 옮길 곳이라 걸을 수 있어야 합니다.")
    elif reach(hole[0], walk) & board:
        say("size", f"오른쪽 아래 끝 {D.hole()} 이 판과 이어졌습니다. 떼세요.")
    return bad
