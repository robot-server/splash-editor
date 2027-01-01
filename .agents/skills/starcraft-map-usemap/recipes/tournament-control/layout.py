"""설계의 구도를 읽는다: 자리 번호와 대진의 관계, 로케이션, 지형. 좌표는 모두 설계에서 오고 단위는 타일이다."""
from __future__ import annotations

import os
import random
import re
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import scmap  # noqa: E402

# 아무 말이 없으면 배운 맵이 노는 방식이다 (NOTES.md 의 '배운 맵'). host 만 다르다: 혼자서도 시작되려면 컴퓨터 자리가 있어야 한다
ORIGINAL = {"bracket": "knockout", "seeding": "fixed", "order": "listed", "swap": True, "after_last": "last", "fill": False,
            "win": "wipe", "overtime": "none", "best_of": 1, "watch": "arenas", "host": "computer"}
SIDES = ("left", "right")
RING = 2                     # 경기장 밖으로 나간 유닛을 잡는 띠의 두께


KINDS = ("knockout", "league", "ladder", "double")
MOST_GAMES = 28              # 한 대회의 경기 수. 여덟이 모두 한 번씩 붙는 만큼이다. 변수 자리는 engine.variables 가 따로 본다


def schedule(kind, seats: int) -> list[tuple]:
    """대진표. 경기마다 (왼쪽, 오른쪽)에 누가 서는지: 자리 번호, "W2"(2번 경기의 이긴 사람), "L2"(진 사람)."""
    if isinstance(kind, list):
        return [tuple(x) for x in kind]
    if kind == "league":                             # 모두 한 번씩. 원탁 돌리기로 한 단계에 겹치지 않게
        ring = [*range(1, seats + 1), *([None] if seats % 2 else [])]
        out = []
        for _ in range(len(ring) - 1):
            half = len(ring) // 2
            out += [(x, y) for x, y in zip(ring[:half], ring[half:][::-1]) if x and y]
            ring = [ring[0], ring[-1], *ring[1:-1]]
        return out
    if kind == "ladder":                             # 이긴 사람이 남고 다음 사람이 들어온다
        return [(1, 2), *((f"W{n}", n + 2) for n in range(1, seats - 1))]
    if kind == "double":                             # 한 번 져도 패자 쪽에서 다시 올라온다
        return [(1, 2), (3, 4), ("W1", "W2"), ("L1", "L2"), ("W4", "L3"), ("W3", "W5")]
    size = 1 << (seats - 1).bit_length()             # 승자 진출. 모자라는 자리는 고르게 흩어 바로 다음 단계로 보낸다
    slots, byes, seat = [], size - seats, 1
    for g in range(size // 2):
        alone = (g + 1) * byes // (size // 2) > g * byes // (size // 2)
        slots.append((seat,) if alone else (seat, seat + 1))
        seat += len(slots[-1])
    out, alive = [], []
    for x in slots:
        if len(x) == 2:
            out.append(x)
        alive.append(f"W{len(out)}" if len(x) == 2 else x[0])
    while len(alive) > 1:
        out += list(zip(alive[::2], alive[1::2]))
        alive = [f"W{len(out) - len(alive) // 2 + i + 1}" for i in range(len(alive) // 2)]
    return out


def filled(design: dict) -> dict:
    """설계가 안 적은 규칙을 원본 방식으로 채운다: 시간 제한 없음, 비기면 이길 때까지 다시, 목표 점수까지 계속, 받자마자 경기장으로."""
    d = {"seats": 8, "draw_limit": None, "max_cups": None} | design
    for key, usual in (("rules", ORIGINAL), ("seconds", {"ready": 0})):
        if isinstance(d.get(key, {}), dict):
            d[key] = usual | d.get(key, {})
    if isinstance(d["rules"], dict) and d["rules"]["host"] == "player":     # 컴퓨터가 없으면 볼 일이 없는 칸
        d = {"cpu_size": 1, "solo_cups": 1} | d
    return d


class Bracket:
    """대진표를 읽어 자리 번호로 바꾼다. 자리 번호는 경기 n 의 왼쪽이 2n-1, 오른쪽이 2n 이고 0 은 이번 대회가 끝난 것이다."""

    def __init__(self, design: dict):
        self.seats, rules = design["seats"], design["rules"]
        # 컴퓨터(P8)가 진행하면 사람은 7명까지, 사람이 진행하면 8명까지다
        self.computer = rules["host"] == "computer"
        self.people = min(self.seats, 7 if self.computer else 8)
        self.shuffle = rules["seeding"] == "shuffle"
        self.table = schedule(rules["bracket"], self.seats)
        self.count, self.games = len(self.table), range(1, len(self.table) + 1)
        self.arenas = {n: a for a, x in enumerate(design["arenas"], 1) for n in x.get("games", [a])}
        spots = {}                                   # 누가("W1", "L1", 자리) 어느 자리들에 차례로 서는지
        for n, sides in enumerate(self.table, 1):
            for i, who in enumerate(sides):
                spots.setdefault(who, []).append(self.code(n, i))
        self.start = [spots.get(s, [0])[0] for s in range(1, self.seats + 1)]
        self.up, self.down, after = {}, {}, {n: set() for n in self.games}
        for n, sides in enumerate(self.table, 1):
            for i, who in enumerate(sides):
                code, own = self.code(n, i), spots[who]
                later = own[own.index(code) + 1:]    # 자리 번호로 적힌 사람은 이기든 지든 자기 다음 경기로 간다
                self.up[code] = (later or spots.get(f"W{n}", [0]))[0]
                self.down[code] = (later or spots.get(f"L{n}", [0]))[0]
                for to in (self.up[code], self.down[code]):
                    if to:
                        after[self.place(to)[0]].add(n)
        self.ends = [n for n in self.games if not any(n in x for x in after.values())]
        for a in set(self.arenas.values()):          # 한 경기장에서 여러 경기를 하면 앞의 것이 끝나야 다음 것이 열린다
            mine = sorted(n for n, x in self.arenas.items() if x == a and n in after)
            for one, two in zip(mine, mine[1:]):
                after[two].add(one)
        self.after = {n: sorted(x) for n, x in after.items()}
        self.level = {}
        for n in self.games:
            self.level[n] = 1 + max((self.level[f] for f in self.after[n] if f < n and self.linked(f, n)), default=0)
        self.rounds = max(self.level.values())
        # 마지막 경기를 이긴 사람이 우승자인 대진인지. 돌려 붙기에는 그런 경기가 없다
        knock = not any(len(x) > 1 for x in spots.values())
        self.final = self.count if knock and len(self.ends) == 1 else 0
        self.reach = self.reached()

    @staticmethod
    def code(n: int, side: int) -> int:
        return 2 * n - 1 + side

    @staticmethod
    def place(code: int) -> tuple[int, int]:
        return (code + 1) // 2, (code + 1) % 2

    def linked(self, f: int, n: int) -> bool:
        """f 를 뛴 사람이 n 에 온다(경기장을 나눠 쓰느라 기다리는 것 말고)."""
        return any(to and self.place(to)[0] == n for i in (0, 1) for to in (self.up[self.code(f, i)], self.down[self.code(f, i)]))

    def arena(self, n: int) -> int:
        return self.arenas[n]

    def round_of(self, n: int) -> int:
        return self.level[n]

    def feeders(self, n: int) -> list[int]:
        return self.after[n]

    def reached(self) -> dict[int, list[int]]:
        out = {self.code(n, i): set() for n in self.games for i in (0, 1)}
        for p in range(1, self.people + 1):
            todo = [x for x in (self.start if self.shuffle else [self.start[p - 1]]) if x]
            while todo:
                code = todo.pop()
                if p not in out[code]:
                    out[code].add(p)
                    todo += [x for x in (self.up[code], self.down[code]) if x]
        return {k: sorted(v) for k, v in out.items()}

    def who(self, code: int) -> list[int]:
        """그 자리에 올 수 있는 사람들."""
        return self.reach[code]

    def starts(self, bits: int) -> list[list[int]]:
        """대회를 시작할 때 사람마다 설 자리. 섞는 맵이면 2^bits 가지를 만들어 두고 게임이 하나를 뽑는다."""
        if not self.shuffle:
            return [self.start]
        rng = random.Random(self.seats * 31 + self.count)
        return [rng.sample(self.start, len(self.start)) for _ in range(1 << bits)]

    def most(self, points: list[int], goal: int | None, cups: int) -> int:
        """한 사람이 얻을 수 있는 가장 큰 점수."""
        if goal:
            return goal + max(points)
        best = {0: 0}
        for n in reversed(self.games):
            for i in (0, 1):
                code = self.code(n, i)
                best[code] = max(points[self.level[n] - 1] + best[self.up[code]], best[self.down[code]])
        return cups * max(best[s] for s in self.start)


def cpu_army(card: dict, side: str, units: dict) -> dict:
    """빈자리를 채우는 컴퓨터가 쓸 부대. 카드에 cpu 가 없으면 컴퓨터가 못 쓰는 유닛만 뺀다."""
    facts = units["fighters"]
    usable = lambda s: {u: n for u, n in card[s].items() if facts[u].get("cpu", True) or facts[u].get("detector")}
    mine = card.get("cpu", {}).get(side) or usable(side)
    if "leader" in card or any(not facts[u].get("support") for u in mine):
        return mine
    return usable(SIDES[1 - SIDES.index(side)])      # 쓸 유닛이 하나도 없으면 상대편 부대로 대신한다


# --- 로케이션 이름. 맵에 남는 글이라 뜻만 담은 영문으로 둔다 ---

def room(p: int) -> str:
    return f"room {p}"


def field(n: int) -> str:
    return f"arena {n}"


def seat(n: int, side: int) -> str:
    return f"arena {n} {SIDES[side]}"


def mid(n: int) -> str:
    return f"arena {n} mid"


def pad(n: int, side: int) -> str:
    return f"mark {n} {SIDES[side]}"


def label(name: str) -> str:
    """검사 결과를 알릴 때 쓰는 우리말 이름과, 설계에서 고칠 칸. 번호는 1부터다."""
    cell = re.sub(r"^(\w+) (\d+)(?: (\w+))?.*", lambda m: {"room": "rooms", "arena": "arenas", "mark": "board"}.get(m[1], m[1])
                  + f"[{m[2]}]" + (f".{m[3]}" if m[3] else ""), name)
    for en, ko in (("room", "방"), ("arena", "경기장"), ("mark", "대진표"), ("left", "왼쪽"), ("right", "오른쪽"), ("mid", "가운데")):
        name = re.sub(rf"\b{en}\b", ko, name)
    return f"{name}({cell})"


def rings(design: dict, n: int) -> dict[str, tuple]:
    """경기장 둘레의 띠. 맵 끝에 닿은 쪽은 없다."""
    w, h = design["map"]["size"]
    l, t, r, b = design["arenas"][n - 1]["box"]
    out = {"top": (l - RING, t - RING, r + RING, t), "bottom": (l - RING, b, r + RING, b + RING),
           "west": (l - RING, t, l, b), "east": (r, t, r + RING, b)}
    cut = {k: (max(0, x0), max(0, y0), min(w, x1), min(h, y1)) for k, (x0, y0, x1, y1) in out.items()}
    return {f"out {n} {k}": v for k, v in cut.items() if v[0] < v[2] and v[1] < v[3]}


SQUEEZE = (.24, .46, .66)    # 좁아지는 연장전에서 바깥부터 차례로 못 쓰게 되는 몫


def zones(design: dict, n: int) -> list[dict[str, tuple]]:
    """좁아지는 연장전의 띠: 바깥 띠부터, 띠마다 위아래와 좌우 네 조각."""
    l, t, r, b = design["arenas"][n - 1]["box"]
    out, last = [], 0
    for z, now in enumerate(SQUEEZE, 1):
        cut = lambda k: (l + (r - l) * k / 2, t + (b - t) * k / 2, r - (r - l) * k / 2, b - (b - t) * k / 2)
        (l0, t0, r0, b0), (l1, t1, r1, b1), last = cut(last), cut(now), now
        out.append({f"zone {n} {z} top": (l0, t0, r0, t1), f"zone {n} {z} bottom": (l0, b1, r0, b0),
                    f"zone {n} {z} west": (l0, t1, l1, b1), f"zone {n} {z} east": (r1, t1, r0, b1)})
    return out


def around(spot, w: float, h: float | None = None) -> tuple:
    x, y = spot
    h = h or w
    return x - w / 2, y - h / 2, x + w / 2, y + h / 2


def rect(design: dict) -> bool:
    """타일을 네모로 바로 까는 맵인지. 아니면 지형 붓(ISOM)으로 그린다."""
    return design["map"]["paint"] == "rect"


def pad_at(design: dict, spot) -> tuple:
    return tuple(spot) if rect(design) else snap(spot)


def pad_size(design: dict) -> tuple:
    return tuple(design["terrain"].get("pad_size", [4, 3] if rect(design) else [4, 2]))


def snap(spot) -> tuple[int, int]:
    """붓이 실제로 닿는 가장 가까운 점. 점은 세로 한 칸, 가로 네 칸마다 있고 줄마다 두 칸씩 어긋난다."""
    y = round(spot[1])
    return round((spot[0] - y % 2 * 2) / 4) * 4 + y % 2 * 2, y


def boxes(design: dict) -> dict[str, tuple[float, float, float, float]]:
    """로케이션 이름과 네모 (왼쪽, 위, 오른쪽, 아래)."""
    out = {}
    (pw, ph), rules = pad_size(design), design["rules"]
    for p, r in enumerate(design["rooms"], 1):
        out[room(p)] = tuple(r["box"])
    for n, a in enumerate(design["arenas"], 1):
        out[field(n)] = tuple(a["box"])
        for i, side in enumerate(SIDES):
            out[seat(n, i)] = around(a[side], 4)
        out.update(rings(design, n))
        if isinstance(rules["win"], dict):
            l, t, r, b = a["box"]
            out[mid(n)] = around(((l + r) / 2, (t + b) / 2), *rules["win"]["size"])
        if rules["overtime"] == "shrink":
            for x in zones(design, n):
                out.update(x)
    grow = (2, 1) if rect(design) else (5, 2.5)
    for n, slot in enumerate(design["board"], 1):
        for i, side in enumerate(SIDES):
            out[pad(n, i)] = around(pad_at(design, slot[side]), pw + grow[0], ph + grow[1])
    return out


# --- 지형 ---

# 경기장과 방의 윤곽. u, v 는 네모의 가운데가 0, 끝이 1 인 좌표다.
OUTLINES = {
    "oval": lambda u, v: u * u + v * v <= 1,
    "round": lambda u, v: u ** 4 + v ** 4 <= 1,                            # 모서리만 둥근 네모
    "octagon": lambda u, v: max(u, v, (u + v) / 1.45) <= 1,
    "hourglass": lambda u, v: u <= 1 and v <= .6 + .4 * u * u,             # 가운데가 좁다
    "leaf": lambda u, v: u <= 1 and v <= 1 - .55 * u * u,                  # 가운데가 넓고 양 끝이 좁다
    "cross": lambda u, v: max(u, v) <= 1 and min(u, v) <= .55,             # 네 귀퉁이가 없다
    "box": lambda u, v: max(u, v) <= 1,
}


def outline(kind: str, box, terrain: str) -> dict:
    return {"type": terrain, "outline": kind, "box": list(box)}


def inside(shape: dict, x: float, y: float) -> bool:
    if "outline" in shape:
        l, t, r, b = shape["box"]
        return OUTLINES[shape["outline"]](abs(2 * x - l - r) / (r - l), abs(2 * y - t - b) / (b - t))
    *path, width = shape["line"]                                           # x1, y1, x2, y2, …, 두께
    for x0, y0, x1, y1 in zip(path[::2], path[1::2], path[2::2], path[3::2]):
        dx, dy = x1 - x0, y1 - y0
        along = max(0, min(1, ((x - x0) * dx + (y - y0) * dy) / ((dx * dx + dy * dy) or 1)))
        if max(abs(x - x0 - along * dx), abs(y - y0 - along * dy)) <= width / 2:
            return True
    return False


def shrink(box, m: float) -> tuple:
    return box[0] + m, box[1] + m, box[2] - m, box[3] - m


def drawn(design: dict, box) -> tuple:
    """붓질은 그린 것보다 가로 2칸, 세로 1칸쯤 번진다. 땅이 네모를 안 넘게 안쪽에 그린다. 타일로 까는 맵은 그대로다."""
    return tuple(box) if rect(design) else (box[0] + 2.5, box[1] + 1.5, box[2] - 2.5, box[3] - 1.5)


def arena_shapes(design: dict, a: dict) -> list[dict]:
    """경기장 하나의 그림: 테두리 땅, 바닥, 그 위의 무늬와 장애물.

    marks 는 가운데에서 잰 자리(at)와 반지름(size)으로 적는다. 두 자리를 가르는 줄의 건너편에
    똑같은 것이 저절로 하나 더 생겨 양쪽 조건이 같다. 못 걷는 지형을 쓰면 장애물이 된다.
    """
    look, box = a["look"], a["box"]
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    whole = drawn(design, box)
    out = [outline(look["shape"], whole, look["rim"])] if look.get("rim") else []
    out.append(outline(look["shape"], shrink(whole, look.get("rim_width", 5) if look.get("rim") else 0), look["floor"]))
    across = abs(a["left"][0] - a["right"][0]) > abs(a["left"][1] - a["right"][1])
    for m in look.get("marks", []):
        (dx, dy), (hw, hh) = m["at"], m["size"]
        for x, y in dict.fromkeys(((dx, dy), (-dx, dy) if across else (dx, -dy))):
            out.append(outline(m.get("shape", "oval"), (cx + x - hw, cy + y - hh, cx + x + hw, cy + y + hh), m["type"]))
    return out


def drawing(design: dict) -> list[dict]:
    """설계가 그린 땅을 차례로. 뒤의 것이 앞의 것을 덮는다."""
    land = design["terrain"]
    out = list(land.get("shapes", []))
    out += [{"type": land["path"], "line": line} for line in land.get("links", [])]
    for slot in design["board"]:
        out += [outline("box", around(pad_at(design, slot[s]), *pad_size(design)), land["pad"]) for s in SIDES]
    for r in design["rooms"]:
        out.append(outline(r.get("shape", "round"), drawn(design, r["box"]), r.get("floor", land["path"])))
    for a in design["arenas"]:
        out += arena_shapes(design, a)
    return out


def ground(design: dict, shapes: list[dict], x: float, y: float) -> tuple[str, bool]:
    """그 점의 지형 이름과, 그림이 덮은 곳인지."""
    for shape in reversed(shapes):
        if inside(shape, x, y):
            return shape["type"], True
    return design["terrain"]["base"], False


def used_types(design: dict) -> list[str]:
    return list(dict.fromkeys([design["terrain"]["base"], *design["terrain"].get("order", []), *(s["type"] for s in drawing(design))]))


VOID, WALL = "없음", "벽"     # 타일로 까는 맵에서만 쓰는 지형: 아무것도 없는 검은 칸, 건물 벽
# 벽으로 쓰는 타일 그룹 (앞면 왼쪽, 앞면 오른쪽, 맨 아랫줄 왼쪽, 오른쪽). 그런 그림이 있는 타일셋만
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}


def first_ground(design: dict) -> str:
    """새 맵을 채울 지형. 타일로 까는 맵은 곧 다 덮으므로 아무 진짜 지형이면 된다."""
    return next(t for t in used_types(design) if t not in (VOID, WALL))


def lay_tiles(cli, design: dict) -> None:
    """타일을 바로 깐다. 바닥 그림은 가로 두 칸이 한 짝이라 짝수 칸부터 두 칸씩 같은 지형과 같은 변종을 쓴다."""
    ts, (w, h), shapes = design["map"]["tileset"], design["map"]["size"], drawing(design)
    props, groups = scmap.tileset_tiles(cli, ts), {}
    for group, name in sorted(scmap.group_terrain_name(ts).items()):
        groups.setdefault(name, []).append(group)
    pools = {}
    for name in {VOID, *used_types(design)} - {VOID, WALL}:
        two = groups[name][:2]
        some = scmap._pair_variants(props, *two)
        pools[name] = two, [v for v in some if v < 5] or some, some
    kind = [[ground(design, shapes, x + 1, y + .5)[0] for x in range(0, w, 2)] for y in range(h)]
    rng, grid = random.Random(7), []
    blank = lambda g, v: g << 4 | v in props and not props[g << 4 | v][4]
    faces = [v for v in range(4) if all(blank(g, v) for g in WALLS.get(ts, ()))] or [0]
    for y in range(h):
        row = []
        for i in range(w // 2):
            name = kind[y][i]
            if name == VOID:
                row += [0, 0]
            elif name == WALL:                       # 아래가 벽이 아니면 받침 줄을 쓴다
                foot = y + 1 == h or kind[y + 1][i] != WALL
                v = faces[i % len(faces)]
                row += [WALLS[ts][2 * foot] << 4 | v, WALLS[ts][2 * foot + 1] << 4 | v]
            else:
                two, plain, some = pools[name]
                v = rng.choice(plain if rng.random() < .95 else some)
                row += [two[0] << 4 | v, two[1] << 4 | v]
        grid.append(row)
    cli.paste_tiles(0, 0, grid)


def lay_terrain(cli, design: dict) -> None:
    """바탕부터 한 겹씩 붓질한다. 붓은 이웃 지형을 바꾸므로 넓게 깔리는 것부터 칠한다(order)."""
    if rect(design):
        return lay_tiles(cli, design)
    land, (w, h), shapes = design["terrain"], design["map"]["size"], drawing(design)
    types, base = cli.terrain_types(), land["base"]
    layers = [t for t in used_types(design) if t != base]
    cells = [(x, y, *ground(design, shapes, x, y)) for y in range(h + 1) for x in range((y % 2) * 2, w + 1, 4)]
    at = lambda x, y: (min(x, w - 1), min(y, h - 1))
    strokes = [(*at(x, y), types[layer], 1) for layer in layers for x, y, here, _ in cells
               if here == layer or (layer == land.get("under") and here != base)]
    strokes += [(*at(x, y), types[base], 1) for x, y, here, drawn in cells if drawn and here == base]   # 다시 판 웅덩이
    cli.isom_batch(strokes)


def decorate(cli, design: dict) -> int:
    """설계가 decor 로 정한 네모에만 장식을 흩는다. 경기장·방·대진표는 비운다. 놓인 개수를 돌려준다.

    scmap.decorate_rim 은 하나씩 놓아 30초쯤 걸린다. 여기서는 갈 수 없는 구경거리 땅만 꾸미므로 걷기를
    살필 일이 없어 한꺼번에 붙인다. 바닥 네 귀퉁이가 모두 장식과 같은 갈래의 지형일 때만 놓는다.
    """
    if not design.get("decor"):
        return 0
    (w, h), rng = design["map"]["size"], random.Random(11)
    kinds, tiles, by_kind = scmap.group_terrain_name(design["map"]["tileset"]), cli.tiles(0, 0, w, h), {}
    for d in cli.doodad_catalogue():
        if d["w"] <= 4 and d["h"] <= 4:
            by_kind.setdefault(d["kind"], []).append(d)
    taken = [shrink(b, -1) for b in boxes(design).values()]
    here = lambda x, y: kinds.get(tiles[y][x] >> 4) if 0 <= x < w and 0 <= y < h else None
    rows = []
    for l, t, r, b in design["decor"]:
        for _ in range(int((r - l) * (b - t) / 4)):
            x, y = rng.randrange(int(l), int(r)), rng.randrange(int(t), int(b))
            pool = by_kind.get(here(x, y))
            if not pool:
                continue
            d = rng.choice(pool)
            box = (x, y, x + d["w"], y + d["h"])
            if ({here(i, j) for i in range(x, box[2]) for j in range(y, box[3])} != {d["kind"]}
                    or any(box[0] < q[2] and q[0] < box[2] and box[1] < q[3] and q[1] < box[3] for q in taken)):
                continue
            taken.append(shrink(box, -1))
            rows.append(f"doodad {(x * 2 + d['w']) * 16} {(y * 2 + d['h']) * 16} {d['id']} 0 1")
    if not rows:
        return 0
    path = cli.path + ".decor"
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(["splash-objects 1", f"{w} {h}", *rows]) + "\n")
        cli.edit("object", "paste", cli.path, "0", "0", path, "--install", cli.install)
        cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    finally:
        if os.path.exists(path):
            os.unlink(path)
    return len(rows)


def lookouts(design: dict) -> list[tuple[float, float]]:
    """처음부터 밝힐 자리. 나머지는 검게 가린다.

    watch 가 arenas 면 모든 경기장과 대진표(남의 경기를 구경한다), own 이면 대진표만(자기 경기만 본다), all 이면 맵 전체.
    대진표 칸과 방에서는 유닛을 통째로 지우므로 시야 유닛은 그 네모 밖에 둔다.
    """
    watch, (w, h), out = design["rules"]["watch"], design["map"]["size"], []

    def spread(l, t, r, b):
        nx, ny = max(1, round((r - l) / 13)), max(1, round((b - t) / 13))
        return [(l + (r - l) * (i + .5) / nx, t + (b - t) * (j + .5) / ny) for i in range(nx) for j in range(ny)]

    if watch != "own":
        out += [s for box in ([(0, 0, w, h)] if watch == "all" else [a["box"] for a in design["arenas"]]) for s in spread(*box)]
    cleared = [b for k, b in boxes(design).items() if k.startswith(("room", "mark"))]
    free = lambda x, y: 0 < x < w and 0 < y < h and not any(l - 1 <= x <= r + 1 and t - 1 <= y <= b + 1 for l, t, r, b in cleared)
    for slot in design["board"]:
        for x, y in (pad_at(design, slot[s]) for s in SIDES):
            if all((x - u) ** 2 + (y - v) ** 2 > 36 for u, v in out):
                near = [(x + i, y + j) for i in range(-9, 10) for j in range(-7, 8) if free(x + i, y + j)]
                out += [min(near, key=lambda s: (s[0] - x) ** 2 + (s[1] - y) ** 2)] if near else []
    return [s for s in out if watch != "all" or free(*s)]
