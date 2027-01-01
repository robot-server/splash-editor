"""자리와 지형: 팀마다 돌려 놓는 자리, 고르는 방 배치, 바닥 그리기, 길 재기.

설계는 1팀 자리만 적는다. 다른 팀 자리는 land.turn 대로 돌려 만든다. 그래야 자리 운이 안 생긴다.
"""
from __future__ import annotations

import collections
import heapq
import itertools
import math
import random
import types

from design import YARD, GAS_LABELS, Seats, labs, mixes, scmap, stats

WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}     # 건물 앞면 왼쪽·오른쪽, 받침 왼쪽·오른쪽
VOID = "없음"


# ------------------------------------------------------------------ 돌리기

def image(d, k, spot):
    """1팀 자리를 k 번째 팀(0부터) 자리로 옮긴다."""
    x0, y0, w, h = d["land"]["field"]
    cx, cy, (x, y), how = x0 + w / 2, y0 + h / 2, spot, d["land"]["turn"]
    dx, dy = x - cx, y - cy
    if k == 0:
        return x, y
    if how in ("x", "y", "half"):
        return (cx - dx, cy + dy) if how == "x" else (cx + dx, cy - dy) if how == "y" else (cx - dx, cy - dy)
    if how == "cross":
        return cx + dx * (-1 if k in (1, 2) else 1), cy + dy * (-1 if k in (2, 3) else 1)
    for _ in range(k):
        dx, dy = -dy, dx
    return cx + dx, cy + dy


def places(d):
    """팀마다 {core, home, scrap, altar, fronts: {무리: [자리]}}."""
    p, out = d["land"]["place"], []
    for k in range(len(d["teams"])):
        one = {n: image(d, k, p[n]) for n in ("core", "home", "scrap", "altar") if n in p}
        one["fronts"] = {f: [image(d, k, s) for s in rows] for f, rows in (p.get("fronts") or {}).items()}
        out.append(one)
    return out


def posts(d):
    """전진기지 {자리 번호: (팀, 무리, 번째)}. 자리마다 하나다."""
    seats, out = Seats(d), {}
    for f, spec in (d["break"].get("fronts") or {}).items():
        if spec["outpost"]:
            for t in range(len(d["teams"])):
                for i, p in enumerate(seats.of(t, "people")):
                    out[p] = (t, f, i)
    return out


# ------------------------------------------------------------- 고르는 방 배치

CELL = 6                         # 비콘 하나가 쓰는 가로 칸


def group_size(units):
    """견본 무리를 세울 때의 (가로, 세로) 칸과 유닛마다의 자리(왼쪽 위에서 잰 칸). 다섯 칸 안에 들어가는 만큼만 세운다."""
    s, spots, y = stats(), [], 0.0
    for u, n in units.items():
        l, t, r, b = s[u]["body"]
        w, h = max(.8, (l + r + 1) / 32 + .12), max(.8, (t + b + 1) / 32 + .12)
        per, x, left = max(1, int(5.2 / w)), 0.0, min(n, 8)
        while left and y + h <= 3.3:
            row = min(per, left)
            x = (5.2 - row * w) / 2
            for _ in range(row):
                spots.append((u, x + (l / 32) + (w - (l + r + 1) / 32) / 2, y + t / 32 + (h - (t + b + 1) / 32) / 2))
                x += w
            left -= row
            y += h
    return y, spots


class Room:
    """네모난 방 하나: 비콘 자리, 견본 자리, 시민이 서는 가운데."""

    def __init__(self, name, box, pads, middle):
        self.name, self.box, self.pads, self.middle = name, box, pads, middle        # pads: [(비콘 x, y, 견본 왼쪽 위 x, y)]


def room_plan(n, shape):
    """비콘 n 개짜리 방의 (폭, 높이, [(비콘 x, y, 견본 x, 견본 y)], 가운데). 왼쪽 위가 0, 0."""
    if shape == "ring" and n >= 7:
        side = 1 if n < 11 else 2
        top = math.ceil((n - 2 * side) / 2)
        bottom = n - 2 * side - top
        w, h = top * CELL + 14, 16 if side == 1 else 20
        pads = [(7 + i * CELL + 3, 5.5, 7 + i * CELL + .4, 1.0) for i in range(top)]
        pads += [(7 + i * CELL + 3 + (top - bottom) * CELL / 2, h - 5.5, 7 + i * CELL + .4 + (top - bottom) * CELL / 2, h - 4.2) for i in range(bottom)]
        for i in range(side):
            y = h / 2 + (i - (side - 1) / 2) * 6 + (.5 if side == 1 else 0)
            pads += [(8.0, y, 1.0, y - 1.6), (w - 8.0, y, w - 6.2, y - 1.6)]
        return w, h, pads, (w / 2, h / 2)
    if shape == "line" or n <= 3:
        w, h = n * CELL + 2, 12
        return w, h, [(1 + i * CELL + 3, 5.5, 1 + i * CELL + .4, 1.0) for i in range(n)], (w / 2, 9)
    top, bottom = math.ceil(n / 2), n // 2
    w, h = top * CELL + 2, 17
    pads = [(1 + i * CELL + 3, 5.5, 1 + i * CELL + .4, 1.0) for i in range(top)]
    shift = (top - bottom) * CELL / 2
    pads += [(1 + shift + i * CELL + 3, h - 5.5, 1 + shift + i * CELL + .4, h - 4.2) for i in range(bottom)]
    return w, h, pads, (w / 2, h / 2)


class Lobby:
    """land.lobby 네모들 안에 방을 차례로 넣는다. 모자라면 lost 에 남는다."""

    def __init__(self, d):
        shape, seats = d["land"]["room_shape"], Seats(d)
        self.rooms, self.halls, self.helps = {}, {}, {}
        want = []
        if len(d["styles"]) > 1:
            want.append(("styles", "", len(d["styles"])))
        want += [("hall", h, len(x["pads"])) for h, x in d["halls"].items()]
        want += [("room", r, len(rows)) for r, rows in d["rooms"].items()]
        want += [("help", h, len(rows)) for h, rows in (d.get("helps") or {}).items()]
        todo = [(kind, name, *room_plan(n, shape)) for kind, name, n in want]
        self.items, wide = [], 1                                                # 공방 한 줄: [(건물, 왼쪽에서, 위에서)]. 종족 사이만 한 칸 띄운다
        for race in YARD:
            mine = [b for b in labs(d) if b in race]
            for b in mine:
                w, h = stats()[b]["place_w"], stats()[b]["place_h"]
                self.items.append((b, wide + w / 2, 4 - h / 2))
                wide += w
            wide += bool(mine)
        if self.items:
            todo.append(("yard", "", wide, 4 * len(seats.people) + 1, [], (0, 0)))
        todo.append(("stage", "", 12, 10, [], (6, 5)))
        # 넣는 차례에 따라 들어가기도 안 들어가기도 한다. 몇 가지를 해 보고 가장 많이 들어간 것을 쓴다
        orders = [lambda t: (-t[3], -t[2]), lambda t: (t[0] == "yard", -t[3], -t[2]), lambda t: (t[0] in ("yard", "styles", "hall", "help", "stage"), -t[3], -t[2]), lambda t: (-t[2] * t[3],)]
        tries = [self.pack(sorted(todo, key=k), areas) for k in orders for areas in itertools.permutations(d["land"]["lobby"][:4])]
        spots, self.lost = min(tries, key=lambda r: len(r[1]))
        self.styles = self.yard = self.stage = None
        for kind, name, w, h, pads, mid in todo:
            if (kind, name) not in spots:
                continue
            sx, sy = spots[kind, name]
            got = Room(name or kind, (sx, sy, w, h), [(sx + a, sy + b, sx + c, sy + e) for a, b, c, e in pads], (sx + mid[0], sy + mid[1]))
            if kind in ("hall", "room", "help"):
                {"hall": self.halls, "room": self.rooms, "help": self.helps}[kind][name] = got
            else:
                setattr(self, kind, got)

    @staticmethod
    def pack(todo, areas):
        """네모마다 줄을 세워 왼쪽부터 채운다. ({방: 왼쪽 위}, 못 넣은 것들)."""
        rows, spots, lost = [[[y, 0, 0]] for _, y, _, _ in areas], {}, []           # 줄: [위, 높이, 쓴 폭]
        for kind, name, w, h, *_ in todo:
            for (x, y, bw, bh), lines in zip(areas, rows):
                for row in lines:
                    if row[1] == 0 and row[0] + h <= y + bh and w <= bw:
                        row[1] = h + 1
                        lines.append([row[0] + h + 1, 0, 0])
                    elif not (row[1] and h < row[1] and row[2] + w <= bw):
                        continue
                    spots[kind, name] = x + row[2], row[0]
                    row[2] += w + 1 + (w + 1) % 2
                    break
                if (kind, name) in spots:
                    break
            else:
                lost.append((name or kind, w, h))
        return spots, lost

    def boxes(self):
        return [r.box for r in [*self.choosing(), self.yard, self.stage] if r]

    def choosing(self):
        """비콘이 있는 방들."""
        return [r for r in [self.styles, *self.halls.values(), *self.rooms.values(), *self.helps.values()] if r]


def gas_labels(d):
    """가스 값 → 값표로 세울 유닛 번호."""
    return dict(zip(sorted({q["gas"] for q in [*d["squads"].values(), *(x for r in (d.get("helps") or {}).values() for x in r)] if q["gas"]}), GAS_LABELS))


def gear(d):
    """본진에 더 세우는 것 [(팀, 로케이션 이름, 유닛, 자리)]."""
    return [(t, f"gear {t + 1} {i}", u["unit"], image(d, t, u["at"]), u["invincible"]) for t in range(len(d["teams"])) for i, u in enumerate(d.get("team_units") or [], 1)]


def eyes(d, lobby):
    """숨는 유닛의 견본이 보이게 옵저버를 띄울 자리들. 중립 것은 사람 눈에 안 보인다."""
    out = []
    for r, room in [*lobby.rooms.items(), *lobby.halls.items()]:
        rows = [d["squads"][q].get("units", {}) for q in d["rooms"][r]] if r in lobby.rooms else [p["gives"].get("units", {}) for p in d["halls"][r]["pads"]]
        for units, (_, _, c, e) in zip(rows, room.pads):
            if any(stats()[u]["permanent_cloak"] for u in units):
                out.append((c + 2.5, e + 1.5))
    return list(dict.fromkeys(out))


# --------------------------------------------------------------- 로케이션

ZONE = {"core": (18, 15), "front": (12, 11), "home": (12, 11), "lane": (13, 13)}


def targets(d):
    """부술 건물의 차례 [(팀, 무리 이름 또는 None, 번째, 자리)]. 컴퓨터가 노리는 곳의 번호가 된다."""
    out = []
    for t, p in enumerate(places(d)):
        out += [(t, f, i, s) for f, rows in p["fronts"].items() for i, s in enumerate(rows)]
        out.append((t, None, 0, p["core"]))
    return out


def spots(d, lobby):
    """로케이션 이름 → 가운데와 크기(타일). 화면에 안 보이는 이름이다."""
    x, y, w, h = d["land"]["field"]
    out = {"field": (x + w / 2, y + h / 2, w, h)}
    for t, p in enumerate(places(d), 1):
        out[f"home {t}"] = (*p["home"], *ZONE["home"])
        out[f"scrap {t}"] = (*p["scrap"], 2, 1.5)
        if "altar" in p and d.get("merges"):
            out[f"altar {t}"] = (*p["altar"], 4, 4)
    for n, (_, f, _, s) in enumerate(targets(d), 1):
        out[f"aim {n}"] = (*s, 2, 2)
        out[f"zone {n}"] = (*s, *ZONE["front" if f else "core"])
    for p, (t, f, i) in posts(d).items():
        ax, ay = places(d)[t]["fronts"][f][i]
        hx, hy = places(d)[t]["home"]
        far = math.hypot(ax - hx, ay - hy) or 1                              # 전진기지에서 본진 쪽으로 네 칸 뒤에 나온다
        out[f"post {p}"] = (ax + (hx - ax) / far * 5, ay + (hy - ay) / far * 5, 5, 5)
    for i, s in enumerate(d["land"]["lanes"], 1):
        out[f"lane {i}"] = (*s, *ZONE["lane"])
    if lobby.styles:
        out["style home"] = (*lobby.styles.middle, 2, 2)
        out.update({f"style {i}": (a, b, 2.2, 1.6) for i, (a, b, _, _) in enumerate(lobby.styles.pads, 1)})
    for kind, rows in (("hall", lobby.halls), ("room", lobby.rooms), ("help", lobby.helps)):
        for name, r in rows.items():
            out[f"{kind} {name}"] = (*r.middle, 2, 2)
            out.update({f"{kind} {name} {i}": (a, b, 2.2, 1.6) for i, (a, b, _, _) in enumerate(r.pads, 1)})
    if not Seats(d).bots:                                                     # 컴퓨터가 없으면 중립에 놓고 여기서 팀원에게 준다
        out.update({name: (*s, 3, 3) for _, name, _, s, _ in gear(d)})
        out.update({f"eye {i}": (a, b, 6, 6) for i, (a, b) in enumerate(eyes(d, lobby), 1)})
    if lobby.yard:
        x, y, w, _ = lobby.yard.box
        tall = 4
        out.update({f"yard {n}": (x + w / 2, y + i * tall + tall / 2 + .5, w, tall) for i, n in enumerate(Seats(d).people)})
    if lobby.stage:
        x, y, w, h = lobby.stage.box
        out["stage"] = (x + w / 2, y + h / 2, w, h)
    return out


def edges(d, spot):
    x, y, w, h = spot
    W, H = d["land"]["size"]
    return [max(0, x - w / 2), max(0, y - h / 2), min(W, x + w / 2), min(H, y + h / 2)]


# ------------------------------------------------------------------- 칠하기

def inside(op, x, y, wx, wy):
    """1팀 자리로 잰 (x, y) 가 이 도형 안인가. (wx, wy) 는 가장자리를 구불거리게 하는 자리다."""
    wave = (op.get("rough") or 0) * (math.sin(wx * .55 + wy * .21) + .8 * math.sin(wy * .47 - wx * .3))
    if op["shape"] == "path":
        best = 1e9
        for (ax, ay), (bx, by) in zip(op["points"], op["points"][1:]):
            vx, vy = bx - ax, by - ay
            t = max(0, min(1, ((x - ax) * vx + (y - ay) * vy) / (vx * vx + vy * vy or 1)))
            best = min(best, math.hypot(x - ax - t * vx, y - ay - t * vy))
        return best <= op["width"] / 2 + wave
    size, dx, dy = op["size"], x - op["at"][0], y - op["at"][1]
    if op["shape"] in ("box", "wall"):
        return abs(dx) <= size[0] / 2 + wave and abs(dy) <= size[1] / 2 + wave
    if op["shape"] == "diamond":
        return (abs(dx) / size[0] + abs(dy) / size[1] - 1) * min(size) <= wave
    r = math.hypot(dx / size[0], dy / size[1])
    mean = (size[0] + size[1]) / 2
    return abs(r - 1) * mean <= op["width"] / 2 + wave if op["shape"] == "ring" else (r - 1) * mean <= wave


def covers(d, op, x, y):
    """돌려 놓은 것까지 쳐서 이 칸에 칠해지는가. 팀마다 1팀 자리로 되돌려 재므로 모든 팀의 땅이 똑같다."""
    if op["each"]:
        n = len(d["teams"])
        turns = (0, *(4 - k for k in range(1, n))) if d["land"]["turn"] == "quarter" else range(n)
        return any(inside(op, *p, *p) for p in (image(d, k, (x, y)) for k in turns))
    x0, y0, w, h = d["land"]["field"]
    a, b = sorted((abs(x - x0 - w / 2), abs(y - y0 - h / 2)))
    return inside(op, x, y, a, b)


class Painter:
    def __init__(self, cli, d):
        self.cli, self.d, self.ts = cli, d, d["land"]["tileset"]
        self.w, self.h = d["land"]["size"]
        self.tiles = scmap.tileset_tiles(cli, self.ts)
        self.flat = {}
        for g, name in sorted(scmap.group_terrain_name(self.ts).items()):
            self.flat.setdefault(name, []).append(g)
        self.pool = {n: scmap._pair_variants(self.tiles, g[0], g[1]) for n, g in self.flat.items() if len(g) > 1}
        L, R, bl, br = WALLS.get(self.ts, (0, 0, 0, 0))
        solid = lambda g, v: self.tiles.get(g << 4 | v) and not self.tiles[g << 4 | v][4]
        self.wall = [v for v in range(16) if solid(L, v) and solid(R, v) and (bl << 4 | v) in self.tiles and (br << 4 | v) in self.tiles][:4] if L else []

    def faults(self, bad):
        types = self.cli.terrain_types()
        land = d = self.d["land"]
        x0, y0, w, h = land["field"]
        if any(not op["tile"] for op in d["paint"]):
            bad.need((x0 + w / 2) % 2 == 0 and (y0 + h / 2) % 1 == 0, "land.field", f"가운데가 ({x0 + w / 2:g}, {y0 + h / 2:g}) 입니다. 이어지는 지형은 가운데 x 가 짝수, y 가 정수여야 팀마다 똑같이 그려집니다")
        bad.need(land["base"] in types, "land.base", f"이 타일셋에 {land['base']} 가 없습니다. 있는 것: {', '.join(types)}")
        for i, op in enumerate(d["paint"]):
            at = f"land.paint[{i}]"
            if op["shape"] == "wall":
                bad.need(self.wall, at, f"타일셋 {self.ts} 에는 벽으로 쓸 건물 타일이 없습니다. 없음(검은 칸)으로 막으세요")
                bad.need(op["tile"] and op.get("size") and op.get("at"), at, "wall 은 tile 이 참이고 at, size 가 있어야 합니다")
                continue
            bad.need(op["shape"] in ("box", "ellipse", "diamond", "path", "ring"), at + ".shape", "box, ellipse, diamond, path, ring, wall")
            bad.need(("points" in op and "width" in op) if op["shape"] == "path" else ("at" in op and "size" in op), at, "path 는 points 와 width, 나머지는 at 과 size 를 적습니다")
            bad.need(op["shape"] != "ring" or "width" in op, at + ".width", "ring 의 폭을 적으세요")
            name = op.get("terrain")
            pool = set(self.pool) | {VOID} if op["tile"] else set(types)
            bad.need(name in pool, at + ".terrain", f"{name} 는 {'타일로' if op['tile'] else '이어지는 지형으로'} 못 깝니다. 있는 것: {', '.join(sorted(pool))}")
        for n in [land["lobby_base"], *land["room_floor"]]:
            bad.need(n in self.pool or n == VOID, "land.room_floor", f"{n} 은 못 깝니다. 있는 것: {', '.join(sorted(self.pool))}")
        return bad

    def floor(self, name, x, y):
        if name == VOID:
            return 0
        rng = random.Random(f"{self.d['land']['seed']}:{x // 2}:{y}:{name}")
        pool = self.pool[name]
        plain = [v for v in pool if v < 5] or pool
        return self.flat[name][x % 2] << 4 | rng.choice(plain if rng.random() < .94 else pool)

    def paint(self, lobby):
        land, cli = self.d["land"], self.cli
        types = cli.terrain_types()
        soft = [op for op in land["paint"] if not op["tile"]]
        if soft:
            # 이어지는 지형은 앞에 적은 것부터 덧칠한다. 한 칸이 여러 번 바뀌면 경계가 지저분해져 마지막 것만 남긴다
            order, last = [], {}
            for op in soft:
                for y in range(self.h):
                    for x in range(y % 2 * 2, self.w, 4):
                        if covers(self.d, op, x, y):
                            last[x, y] = op["terrain"]
                if op["terrain"] not in order:
                    order.append(op["terrain"])
            todo = [(x, y, types[order[0]], 1) for (x, y), t in last.items() if t != land["base"]]
            for name in order:
                todo += [(x, y, types[name], 1) for (x, y), t in last.items() if t == name and name != order[0]]
            cli.isom_batch(todo)
        scmap.settle_tile_variants(cli, self.ts, land["seed"])

    def lay_tiles(self, lobby):
        """네모로 까는 것과 고르는 방."""
        land = self.d["land"]
        grid = self.cli.tiles(0, 0, self.w, self.h)
        for op in land["paint"]:
            if not op["tile"]:
                continue
            if op["shape"] == "wall":
                for k in range(len(self.d["teams"])) if op["each"] else [0]:
                    swap = op["each"] and land["turn"] == "quarter" and k % 2
                    self.stand(grid, image(self.d, k, op["at"]) if op["each"] else op["at"], op["size"][::-1] if swap else op["size"])
                continue
            for y in range(self.h):
                for x in range(0, self.w, 2):
                    if covers(self.d, op, x + 1, y + .5):
                        for i in (x, x + 1):
                            if i < self.w:
                                grid[y][i] = self.floor(op["terrain"], i, y)
        for x0, y0, w, h in land["lobby"]:
            for y in range(int(y0), min(self.h, int(y0 + h))):
                for x in range(int(x0), min(self.w, int(x0 + w))):
                    grid[y][x] = self.floor(land["lobby_base"], x, y)
        order = {}
        for one in self.d["styles"]:
            for k, r in enumerate(one["rooms"]):
                order.setdefault(r, k)
        floors = land["room_floor"]
        for room in [*lobby.choosing(), lobby.yard, lobby.stage]:
            if room:
                x0, y0, w, h = (int(v) for v in room.box)
                name = floors[order.get(room.name, len(floors) - 1) % len(floors)]
                if room is lobby.yard:                                           # 건물은 지을 수 있는 바닥에 세운다
                    name = next((f for f in floors if f != VOID and self.tiles[self.flat[f][0] << 4][2]), name)
                for y in range(y0, min(self.h, y0 + h)):
                    for x in range(x0, min(self.w, x0 + w)):
                        grid[y][x] = self.floor(name, x, y)
        self.cli.paste_tiles(0, 0, grid)
        self.cli._tile_grid = None

    def stand(self, grid, at, size):
        """건물 앞면 타일로 세운 벽. 왼쪽 끝과 폭은 짝수로 맞춘다."""
        L, R, bl, br = WALLS[self.ts]
        w, h = max(2, round(size[0] / 2) * 2), max(2, round(size[1]))
        x0, y0 = round((at[0] - w / 2) / 2) * 2, round(at[1] - h / 2)
        rng = random.Random(f"{self.d['land']['seed']}:{x0}:{y0}")
        look = {x: rng.choice(self.wall) for x in range(x0, x0 + w)}
        for y in range(max(0, y0), min(self.h, y0 + h)):
            for x in range(max(0, x0), min(self.w, x0 + w)):
                v = look[x - x % 2 if x - x % 2 >= x0 else x]
                grid[y][x] = ((br if x % 2 else bl) if y == y0 + h - 1 else (R if x % 2 else L)) << 4 | v


def decorate(cli, d, ground):
    """싸움터에 돌과 풀을 land.doodads 개 놓는다. 걷기를 안 막는 것만 쓰고, 건물과 나오는 곳과 갈림길 둘레는 비운다.

    장식은 바탕까지 함께 그려져 있어 두 지형에 걸치면 네모난 조각이 보인다. 한 지형으로만 된 자리에만 놓는다."""
    ts, want = d["land"]["tileset"], d["land"]["doodads"]
    names, rng = scmap.group_terrain_name(ts), random.Random(d["land"]["seed"])
    x0, y0, w, h = (int(v) for v in d["land"]["field"])
    hard = [op for op in d["land"]["paint"] if op["tile"]]
    reach = ground.field(places(d)[0]["home"])                                   # 걸어갈 수 있는 땅에만. 호수 가운데의 얼음도 걷는 바닥으로 나온다
    kind = [[names.get(v >> 4) if (x, y) in reach else None for x, v in enumerate(row)] for y, row in enumerate(ground.tiles)]
    safe, pool = scmap.doodad_walk_table(ts), collections.defaultdict(list)
    for one in cli.doodad_catalogue():
        fact = safe.get(one["id"], {})
        if fact.get("walk") and fact.get("tiles", 0) > 1 and one["w"] * one["h"] <= 16:
            pool[one["kind"]].append(one)
    near = [(s, 6) for *_, s in targets(d)] + [(p[k], 5) for p in places(d) for k in ("home", "scrap", "altar") if k in p] + [(s, 2) for s in d["land"]["lanes"]]
    taken, put = set(), 0
    spots_ = [(x, y) for y in range(y0, y0 + h) for x in range(x0, x0 + w) if kind[y][x] in pool]
    rng.shuffle(spots_)
    # 가장자리에 많이, 한가운데에 조금
    spots_.sort(key=lambda c: rng.random() + .5 * all(0 <= c[1] + j < ground.h and 0 <= c[0] + i < ground.w and ground.walk[c[1] + j][c[0] + i] for i in (-4, 4) for j in (-3, 3)))
    road = {(x + i, y + j) for x, y in ground.trails for i in range(-2, 3) for j in range(-2, 3)}
    for x, y in spots_:
        if put >= want:
            break
        one = rng.choice(pool[kind[y][x]])
        dw, dh, turned = one["w"], one["h"], []
        for k in range(len(d["teams"])):                                         # 모든 팀 땅의 같은 자리에 함께 놓는다
            cx, cy = image(d, k, (x + dw / 2, y + dh / 2))
            tx, ty = round(cx - dw / 2), round(cy - dh / 2)
            cells = {(tx + i, ty + j) for i in range(dw) for j in range(dh)}
            wide = {(a + i, b + j) for a, b in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
            if (any(not (0 <= b < ground.h and 0 <= a < ground.w) or kind[b][a] != kind[y][x] for a, b in cells) or wide & (taken | road | set().union(*(c for _, _, c in turned)))
                    or any(math.hypot(cx - sx, cy - sy) < r + 1 for (sx, sy), r in near) or any(covers(d, op, cx, cy) for op in hard)):
                break
            turned.append((tx, ty, cells))
        else:
            for tx, ty, cells in turned:
                try:
                    scmap.place_doodad(cli, one["id"], tx, ty, dw, dh)
                    taken |= cells
                    put += 1
                except scmap.CliError:
                    pass
    if put:
        cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    return put


# -------------------------------------------------------------------- 길 재기

class Ground:
    """깔린 지형에서 걸을 수 있는 칸과 길이. 유닛이 끼지 않게 둘레 한 칸까지 빈 칸만 길로 본다."""

    def __init__(self, cli, d):
        self.d = d
        w, h = d["land"]["size"]
        self.w, self.h = w, h
        self.tiles = cli.tiles(0, 0, w, h)
        self.mini = scmap.walk_grid(cli, d["land"]["tileset"], 0, 0, w, h)
        self.walk = [[all(self.mini[y * 4 + j][x * 4 + i] for i in range(4) for j in range(4)) for x in range(w)] for y in range(h)]
        self.block()
        self.trails = []

    def block(self):
        """움직이지 않는 건물이 덮는 칸은 못 지난다."""
        s = stats()
        fronts = self.d["break"].get("fronts") or {}
        for t, f, _, (x, y) in targets(self.d):
            v = s[(fronts[f] if f else self.d["break"]["core"])["unit"]]
            l, tp, r, b = v["body"]
            for j in range(int((y * 32 - tp) // 32), int((y * 32 + b) // 32) + 1):
                for i in range(int((x * 32 - l) // 32), int((x * 32 + r) // 32) + 1):
                    if 0 <= j < self.h and 0 <= i < self.w:
                        self.walk[j][i] = False
        g = self.walk
        self.wide = [[g[y][x] and all(0 <= y + j < self.h and 0 <= x + i < self.w and g[y + j][x + i] for i in (-1, 0, 1) for j in (-1, 0, 1)) for x in range(self.w)] for y in range(self.h)]

    def near(self, spot, far=9):
        """이 자리에서 가장 가까운 넓은 칸."""
        x, y = int(spot[0]), int(spot[1])
        ring = [(i * i + j * j, x + i, y + j) for i in range(-far, far + 1) for j in range(-far, far + 1)
                if 0 <= y + j < self.h and 0 <= x + i < self.w and self.wide[y + j][x + i]]
        return min(ring)[1:] if ring else None

    def field(self, spot, wide=0):
        """이 자리까지의 걸음 수. 대각선은 1.4. wide 를 주면 둘레 그만큼 안의 아무 칸이나 닿으면 된다(건물은 어느 쪽에서 쳐도 된다)."""
        start = self.near(spot)
        if start is None:
            return {}
        best = {start: 0.0}
        for y in range(int(spot[1]) - wide, int(spot[1]) + wide + 1):
            for x in range(int(spot[0]) - wide, int(spot[0]) + wide + 1):
                if wide and 0 <= y < self.h and 0 <= x < self.w and self.wide[y][x]:
                    best[x, y] = 0.0
        heap = [(0.0, p) for p in best]
        while heap:
            c, (x, y) = heapq.heappop(heap)
            if c > best[x, y]:
                continue
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    p = x + i, y + j
                    if (i or j) and 0 <= p[0] < self.w and 0 <= p[1] < self.h and self.wide[p[1]][p[0]] and c + math.hypot(i, j) < best.get(p, 1e9):
                        best[p] = c + math.hypot(i, j)
                        heapq.heappush(heap, (best[p], p))
        return best

    def check(self, bad):
        """길이 이어지고 팀마다 같은지, 갈림길이 정말 갈리는지, 방이 새지 않는지."""
        d, home = self.d, [p["home"] for p in places(self.d)]
        goals = targets(d)
        fields = [self.field(s, 5) for *_, s in goals]
        far, routes = collections.defaultdict(list), []
        for t, at in enumerate(home):
            h = self.near(at)
            if not bad.need(h, "land.place.home", f"{t + 1}팀이 나오는 곳에 설 땅이 없습니다"):
                return routes
            room = sum(self.wide[y][x] for y in range(h[1] - 5, h[1] + 6) for x in range(h[0] - 5, h[0] + 6) if 0 <= y < self.h and 0 <= x < self.w)
            bad.need(room >= 55, "land.place.home", f"{t + 1}팀이 나오는 곳이 좁아(둘레 11x11칸 가운데 {room}칸) 부대가 다 안 나옵니다. 55칸 넘게 넓히세요")
            for (g, f, i, s), dist in zip(goals, fields):
                if bad.need(h in dist, "land.paint", f"{t + 1}팀에서 {g + 1}팀 {f or '마지막 건물'} {i + 1}번까지 길이 없습니다. 폭 3칸보다 좁은 곳을 넓히세요"):
                    if g != t:
                        far[f, i].append(dist[h])
        if bad:
            return routes
        for (f, i), rows in far.items():
            if d["land"]["turn"] in ("x", "y", "half"):
                bad.need(max(rows) <= min(rows) * 1.12 + 3, "land.paint", f"{f or '마지막 건물'} {i + 1}번까지 거리가 팀마다 다릅니다: {', '.join(f'{v:.0f}' for v in rows)}칸")
        core = far[None, 0]
        bad.need(min(core) >= 30, "land.place", f"적의 마지막 건물까지 {min(core):.0f}칸이라 나오자마자 칩니다. 30칸 넘게 떼세요")
        speed = 4.0 * 23.81 / 32
        bad.need(max(core) / speed <= 50, "land.place", f"적의 마지막 건물까지 {max(core):.0f}칸이라 걸어만 {max(core) / speed:.0f}초 갑니다. 50초 안으로 당기세요")
        start = self.near(home[0])
        lanes = [self.field(s) for s in d["land"]["lanes"]]
        for i, dist in enumerate(lanes, 1):
            bad.need(start in dist, f"land.lanes[{i - 1}]", "여기까지 길이 없습니다")
            bad.need(all(self.near(d["land"]["lanes"][i - 1]) != self.near(o) for o in d["land"]["lanes"][:i - 1]), f"land.lanes[{i - 1}]", "앞의 갈림길과 같은 곳입니다")
        reach = self.field(home[0])
        x, y, w, h = d["land"]["field"]
        out = [(a, b) for a, b in reach if not (x <= a < x + w and y <= b < y + h)]
        bad.need(not out, "land.field", f"싸움터 밖까지 걸어 나갈 수 있습니다: {out[:3]}. 밖의 유닛은 전멸로 세지 않습니다. 막거나 field 를 넓히세요")
        for t, p in enumerate(places(d)):
            for name in ("scrap", "altar"):
                if name in p:
                    bad.need(self.near(p[name], 2), f"land.place.{name}", f"{t + 1}팀 비콘까지 걸어갈 수 없습니다")
        for i, b in enumerate(d.get("bounty") or []):
            bx, by = (int(v) for v in b["at"])
            bad.need((bx, by) in reach, f"bounty[{i}].at", f"({bx}, {by}) 는 벽에 닿거나 걸어갈 수 없는 곳입니다. 유닛을 놓을 수 없다는 글이 뜹니다")
        for n, (t, f, i) in posts(d).items():
            x1, y1 = spots(d, types.SimpleNamespace(styles=None, halls={}, rooms={}, helps={}, yard=None, stage=None))[f"post {n}"][:2]
            bad.need(self.wide[int(y1)][int(x1)], f"land.place.fronts.{f}[{i}]", f"{n}번 자리의 부대가 나올 곳({x1:.0f}, {y1:.0f})이 막혔습니다. 전진기지에서 본진 쪽으로 다섯 칸 떨어진 곳을 비우세요")
        whole = sum(self.wide[b][a] for b in range(int(y), int(y + h)) for a in range(int(x), int(x + w)))
        names = scmap.group_terrain_name(d["land"]["tileset"])
        kinds = collections.Counter(names.get(self.tiles[b][a] >> 4, "?") for a, b in reach)
        top, n = kinds.most_common(1)[0]
        bad.need(n / len(reach) <= .85, "land.paint", f"싸움터의 {n / len(reach):.0%} 가 {top} 한 가지라 텅 빈 벌판으로 보입니다. 다른 바닥이나 막는 것을 얹으세요")
        bad.need(whole / (w * h) <= .82, "land.paint", f"싸움터의 {whole / (w * h):.0%} 가 뻥 뚫려 있습니다. 벽, 절벽, 물로 갈림길을 만드세요 (82% 이하)")
        for (g, f, i, s), dist in zip(goals, fields):
            if g:
                p = start
                while dist[p] > 0:
                    self.trails.append(p)
                    p = min(((p[0] + i, p[1] + j) for i in (-1, 0, 1) for j in (-1, 0, 1) if (p[0] + i, p[1] + j) in dist), key=dist.get)
        return {"core": core, "fronts": {k: v for k, v in far.items() if k[0]}}
