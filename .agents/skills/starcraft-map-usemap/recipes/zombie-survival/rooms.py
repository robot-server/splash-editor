"""방이 많은 도시를 그린다: 반듯한 길, 얇은 벽, 부수고 들어가는 문, 방 안의 칸막이.

지형 붓(ISOM)은 두꺼운 절벽만 그린다. 방은 타일을 하나씩 놓아 그린다. scmscx id 3t6yxhfg 에서 배운 방법이다.
벽은 건물 지형의 앞면 두 타일을 번갈아 놓은 것이고, 왼쪽 타일은 짝수 칸, 오른쪽 타일은 홀수 칸에 온다. 그래서 방의 왼쪽 끝과 너비는 짝수다.
"""
from __future__ import annotations

import random

from engine import scmap

# 타일셋마다 벽으로 쓰는 타일 그룹: (앞면 왼쪽, 앞면 오른쪽, 그 아래 받침 왼쪽, 받침 오른쪽)
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}
LANE = {0: 1652 << 4 | 5}                       # 길 가운데 노란 점선. Badlands 에만 있다
VOID = "없음"                                   # 아무것도 없는 검은 칸. 못 걷는다
DOOR = {"n": (3, 2), "s": (3, 2), "w": (2, 2), "e": (2, 2)}      # 문 자리의 크기. 위아래 문은 3x2, 옆문은 2x2 건물이 막는다


def door_cells(room, door):
    """문을 내느라 벽을 뚫는 네모 (x, y, 너비, 높이). 이 자리에 문 노릇을 하는 건물이 딱 맞게 선다."""
    (x, y, w, h), (side, k) = room["box"], door[:2]
    dw, dh = DOOR[side]
    return {"n": (x + k, y, dw, dh), "s": (x + k, y + h - 2, dw, dh), "w": (x, y + k, dw, dh), "e": (x + w - 2, y + k, dw, dh)}[side]


def closed(door):
    return "open" not in door[2:]


def doors(d):
    """막아 둔 문마다 (건물, 놓을 칸). 3x2 와 2x2 가 다른 건물이다."""
    out, kind = [], d["map"].get("doors") or {}
    for room in d["map"].get("rooms", []):
        for door in room.get("doors", []):
            if closed(door):
                x, y, w, h = door_cells(room, door)
                out.append((kind["wide" if w == 3 else "side"], (x + w // 2, y + 1)))
    return out


def inside(room):
    """방 안의 칸. 문 자리와 칸막이는 뺀다."""
    x, y, w, h = room["box"]
    cells = {(i, j) for i in range(x + 1, x + w - 1) for j in range(y + 1, y + h - 2)}
    for bx, by, bw, bh in [*room.get("inner", []), *[door_cells(room, one) for one in room.get("doors", [])]]:
        cells -= {(i, j) for i in range(bx, bx + bw) for j in range(by, by + bh)}
    return cells


def indoors(d):
    """칸 → 방 번호. 거리(map.street) 안의 방만."""
    x0, y0, x1, y1 = d["map"]["street"]
    return {c: n for n, r in enumerate(d["map"].get("rooms", [])) if x0 <= r["box"][0] < x1 and y0 <= r["box"][1] < y1 for c in inside(r)}


def faults(d):
    """그리기 전에 알 수 있는 잘못."""
    m, bad, taken = d["map"], [], {}
    W, H = m["size"]
    names = set(scmap.group_terrain_name(m["tileset"]).values()) | {VOID}
    for ch, name in m.get("flat", {}).items():
        if name not in names:
            bad.append(f"map.flat 의 {ch} = {name} 은 타일셋 {m['tileset']} 에 없습니다. 쓸 수 있는 것: {', '.join(sorted(names))}")
    if not m.get("rooms"):
        return bad
    if m["tileset"] not in WALLS:
        return bad + [f"타일셋 {m['tileset']} 에는 방의 벽으로 쓸 건물 지형이 없습니다. {', '.join(map(str, WALLS))} 가운데서 고르세요."]
    for n, r in enumerate(m["rooms"], 1):
        x, y, w, h = r["box"]
        who = f"rooms {n}번째({r.get('name', '')} {r['box']})"
        if x % 2 or w % 2:
            bad.append(f"{who}: 왼쪽 끝과 너비는 짝수여야 벽 그림이 이어집니다.")
        if x < 0 or y < 0 or x + w > W or y + h > H or w < 6 or h < 6:
            bad.append(f"{who}: 맵을 벗어나거나 6x6 보다 작습니다.")
        if r.get("floor", m.get("floor")) not in names - {VOID}:
            bad.append(f"{who}: 바닥 {r.get('floor', m.get('floor'))} 은 타일셋 {m['tileset']} 에 없습니다.")
        for cell in ((i, j) for i in range(x, x + w) for j in range(y, y + h)):
            if cell in taken:
                bad.append(f"{who} 가 {taken[cell]} 과 겹칩니다.")
                break
            taken[cell] = who
        for door in r.get("doors", []):
            side, k = door[:2]
            span, need = (w, 3) if side in "ns" else (h - 1, 2)
            if side not in DOOR or not 1 <= k <= span - need - 1:
                bad.append(f"{who}: 문 {door} 이 벽을 벗어납니다. 모서리에서 한 칸 넘게 뗍니다.")
    kind = m.get("doors") or {}
    for size, key in ((3, "wide"), (2, "side")):
        if key not in kind and any(closed(o) and DOOR[o[0]][0] == size for r in m["rooms"] for o in r.get("doors", []) if o[0] in DOOR):
            bad.append(f"map.doors.{key} 에 문 자리를 막을 {size}x2 건물을 적으세요.")
    return bad


class Painter:
    def __init__(self, cli, d):
        self.c, self.d, self.m, self.ts = cli, d, d["map"], d["map"]["tileset"]
        self.w, self.h = self.m["size"]
        self.tiles = scmap.tileset_tiles(cli, self.ts)
        self.seed = self.m["seed"]
        self.flat = {}
        for group, name in sorted(scmap.group_terrain_name(self.ts).items()):
            self.flat.setdefault(name, []).append(group)
        self.pool = {name: [v for v in scmap._pair_variants(self.tiles, g[0], g[1])] for name, g in self.flat.items()}
        L, R, bl, br = WALLS.get(self.ts, (0, 0, 0, 0))
        whole = lambda g, v: self.tiles.get(g << 4 | v) and not self.tiles[g << 4 | v][4]          # 조금도 못 걷는 그림만
        self.wall = [v for v in range(16) if whole(L, v) and whole(R, v) and self.tiles.get(bl << 4 | v) and self.tiles.get(br << 4 | v)] if L else []

    def floor(self, name, x, y):
        """평평한 바닥 한 칸. 가로 두 칸이 한 짝이라 같은 번호를 쓴다."""
        if name == VOID:
            return 0
        pool = self.pool[name]
        rng = random.Random(f"{self.seed}:{x // 2}:{y}:{name}")
        plain = [v for v in pool if v < 5] or pool            # 뒤 번호는 빗금이나 얼룩이 있는 무늬다. 길에 많으면 어지럽다
        return self.flat[name][x % 2] << 4 | rng.choice(plain if rng.random() < .96 else pool)

    def paint(self):
        m = self.m
        grid = self.c.tiles(0, 0, self.w, self.h)
        for r, row in enumerate(m["rows"]):
            for i, ch in enumerate(row):
                if ch in m.get("flat", {}):
                    for y in (2 * r, 2 * r + 1):
                        for x in (2 * i, 2 * i + 1):
                            if x < self.w and y < self.h:
                                grid[y][x] = self.floor(m["flat"][ch], x, y)
        for x0, y0, x1, y1 in m.get("lanes", []) if self.ts in LANE else []:
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    if grid[y][x]:                                 # 검은 칸 위에 그으면 그 줄로 걸어 다닌다
                        grid[y][x] = LANE[self.ts]
        for room in m.get("rooms", []):
            self.room(grid, room)
        self.c.paste_tiles(0, 0, grid)
        self.c._tile_grid = None

    def room(self, grid, room):
        x0, y0, w, h = room["box"]
        L, R, bl, br = WALLS[self.ts]
        rng = random.Random(f"{self.seed}:{x0}:{y0}")
        # 창문이 드문드문 있어야 집처럼 보인다. 앞면과 받침이 같은 번호라야 이어진다
        only = [room["look"]] if "look" in room else self.wall[:4] if self.ts else [0, 0, 1, 1, 2, 2, 3]
        look = {x: rng.choice(only) for x in range(x0 - x0 % 2 - 1, x0 + w + 1)}
        face = lambda x: (R if x % 2 else L) << 4 | look[x]
        base = lambda x: (br if x % 2 else bl) << 4 | look[x]
        floor = room.get("floor", self.m.get("floor"))
        for y in range(y0, y0 + h):
            for x in range(x0, x0 + w):
                if y == y0 + h - 1:
                    grid[y][x] = base(x)
                elif y in (y0, y0 + h - 2) or x in (x0, x0 + w - 1):
                    grid[y][x] = face(x)
                else:
                    grid[y][x] = self.floor(floor, x, y)
        for bx, by, bw, bh in room.get("inner", []):
            for y in range(by, by + bh):
                for x in range(bx, bx + bw):
                    grid[y][x] = face(x)
        step = room.get("step", self.m.get("step", floor))
        for door in room.get("doors", []):
            bx, by, bw, bh = door_cells(room, door)
            for y in range(by, by + bh):
                for x in range(bx, bx + bw):
                    grid[y][x] = self.floor(step, x, y)


# ------------------------------------------------------------------ 가구, 베꼈는지 볼 그림

def furnish(d):
    """map.furniture 에 적은 수만큼 방 안 벽에 붙여 놓을 건물 자리를 정한다: [{"unit", "at"}].

    문 앞은 비우고, 놓은 뒤에도 방 안이 한 덩이로 이어지는 자리만 쓴다. 모두 2x2 건물이다.
    """
    m = d["map"]
    want = [u for u, n in m.get("furniture", {}).items() for _ in range(n)]
    if not want:
        return []
    keep = set()                                 # 다른 것이 놓인 자리와 그 둘레
    spots = [*d["starts"], *d["gates"], d["rescue"], *[x[k] for x in d["dens"] for k in ("door", "outside")], *[x["at"] for x in [*d["boxes"], *d["props"], *d.get("extra_units", [])]]]
    build = (d.get("options") or {}).get("build")
    for x, y in [*spots, *(build["spots"] if build else [])]:
        keep |= {(i, j) for i in range(x - 3, x + 4) for j in range(y - 3, y + 4)}
    rng, rooms = random.Random(f"{m['seed']}:가구"), [r for r in m["rooms"] if m["street"][1] <= r["box"][1] < m["street"][3] and m["street"][0] <= r["box"][0] < m["street"][2]]
    left, out, turn = {id(r): inside(r) for r in rooms}, [], []
    rng.shuffle(want)
    while want:
        turn = turn or rng.sample(rooms, len(rooms))
        if not turn:
            break
        room, spot = turn.pop(), None
        cells = left[id(room)]
        front = {(i, j) for door in room.get("doors", []) for x, y, w, h in [door_cells(room, door)] for i in range(x - 1, x + w + 1) for j in range(y - 2, y + h + 2)}
        tries = sorted(cells, key=lambda c: rng.random())
        for x, y in tries:
            foot = {(x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1)}
            touch = sum(c not in inside(room) for i, j in foot for c in ((i - 1, j), (i + 1, j), (i, j - 1), (i, j + 1)) if c not in foot)
            side = {(x - 1, y), (x - 1, y + 1)}               # 테란 부속 건물은 몸이 왼쪽으로 튀어나온다. 벽에 닿으면 게임이 못 놓는다
            if not foot | side <= cells or foot & (keep | front) or touch < 2 or not whole(cells - foot):
                continue
            spot, gap = foot, side
            break
        if spot:
            left[id(room)] = cells - spot - gap
            out.append({"unit": want.pop(), "at": [max(x for x, _y in spot), max(y for _x, y in spot)], "_small": True})
        else:
            rooms = [r for r in rooms if r is not room]
            turn = [r for r in turn if r is not room]
    return out


def whole(cells):
    """한 덩이로 이어지는가."""
    if not cells:
        return False
    seen, todo = set(), [next(iter(cells))]
    while todo:
        x, y = todo.pop()
        if (x, y) in seen or (x, y) not in cells:
            continue
        seen.add((x, y))
        todo += [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
    return len(seen) == len(cells)


def picture(m, rows):
    """밑그림에 방까지 얹은 그림. 예시를 베꼈는지 볼 때 쓴다."""
    grid = [list(r) for r in rows]
    for room in m.get("rooms", []) if isinstance(m.get("rooms"), list) else []:
        x, y, w, h = room["box"]
        for j in range(y // 2, min((y + h + 1) // 2, len(grid))):
            for i in range(x // 2, min((x + w) // 2, len(grid[j]))):
                edge = i == x // 2 or i == (x + w) // 2 - 1 or j == y // 2 or j == (y + h - 1) // 2
                grid[j][i] = "@" if edge else "%"
    return ["".join(r) for r in grid]
