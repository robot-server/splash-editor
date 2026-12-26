"""설계의 구도를 읽는다: 자리 번호와 대진의 관계, 로케이션, 지형. 좌표는 모두 설계에서 오고 단위는 타일이다."""
from __future__ import annotations

import os
import random
import re
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import scmap  # noqa: E402

MOST_PEOPLE = 7              # P8 은 진행을 맡고 혼자일 때 상대가 되는 컴퓨터다
SIDES = ("left", "right")
RING = 2                     # 경기장 밖으로 나간 유닛을 잡는 띠의 두께


class Bracket:
    """자리 수에서 정해지는 고정 대진. 경기 번호는 첫 단계 왼쪽부터 결승까지 1, 2, 3 … 이다."""

    def __init__(self, seats: int):
        self.seats, self.people = seats, min(seats, MOST_PEOPLE)
        self.rounds = seats.bit_length() - 1
        self.nodes = [(k, g) for k in range(1, self.rounds + 1) for g in range(seats >> k)]
        self.final = len(self.nodes)

    def node(self, seat: int, k: int) -> tuple[int, int]:
        """그 자리가 k 번째 단계에서 서는 경기 번호와 쪽(0 왼쪽, 1 오른쪽)."""
        return self.nodes.index((k, (seat - 1) >> k)) + 1, (seat - 1) >> (k - 1) & 1

    def round_of(self, n: int) -> int:
        return self.nodes[n - 1][0]

    def half(self, n: int, side: int) -> list[int]:
        """n 번 경기의 그쪽에 올 수 있는 사람 자리."""
        k = self.round_of(n)
        return [s for s in range(1, self.people + 1) if self.node(s, k) == (n, side)]

    def feeders(self, n: int) -> list[int]:
        k, g = self.nodes[n - 1]
        return [] if k == 1 else [self.nodes.index((k - 1, 2 * g + i)) + 1 for i in (0, 1)]


def cpu_army(card: dict, side: str, units: dict) -> dict:
    """혼자 할 때 컴퓨터가 쓸 부대. 카드에 cpu 가 없으면 컴퓨터가 못 쓰는 유닛만 뺀다."""
    facts = units["fighters"]
    return card.get("cpu", {}).get(side) or {
        u: n for u, n in card[side].items() if facts[u].get("cpu", True) or facts[u].get("detector")}


# --- 로케이션 이름. 맵에 남는 글이라 뜻만 담은 영문으로 둔다 ---

def room(p: int) -> str:
    return f"room {p}"


def field(n: int) -> str:
    return f"arena {n}"


def seat(n: int, side: int) -> str:
    return f"arena {n} {SIDES[side]}"


def pad(n: int, side: int) -> str:
    return f"mark {n} {SIDES[side]}"


def label(name: str) -> str:
    """검사 결과를 알릴 때 쓰는 우리말 이름과, 설계에서 고칠 칸. 번호는 1부터다."""
    cell = re.sub(r"^(\w+) (\d+)(?: (\w+))?.*", lambda m: {"room": "rooms", "arena": "arenas", "mark": "board"}.get(m[1], m[1])
                  + f"[{m[2]}]" + (f".{m[3]}" if m[3] else ""), name)
    for en, ko in (("room", "방"), ("arena", "경기장"), ("mark", "대진표"), ("left", "왼쪽"), ("right", "오른쪽")):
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


def around(spot, w: float, h: float | None = None) -> tuple:
    x, y = spot
    h = h or w
    return x - w / 2, y - h / 2, x + w / 2, y + h / 2


def snap(spot) -> tuple[int, int]:
    """붓이 실제로 닿는 가장 가까운 점. 점은 세로 한 칸, 가로 네 칸마다 있고 줄마다 두 칸씩 어긋난다."""
    y = round(spot[1])
    return round((spot[0] - y % 2 * 2) / 4) * 4 + y % 2 * 2, y


def boxes(design: dict) -> dict[str, tuple[float, float, float, float]]:
    """로케이션 이름과 네모 (왼쪽, 위, 오른쪽, 아래)."""
    out = {}
    pw, ph = design["terrain"].get("pad_size", [1, 1])
    for p, r in enumerate(design["rooms"], 1):
        out[room(p)] = tuple(r["box"])
    for n, a in enumerate(design["arenas"], 1):
        out[field(n)] = tuple(a["box"])
        for i, side in enumerate(SIDES):
            out[seat(n, i)] = around(a[side], 4)
            out[pad(n, i)] = around(snap(design["board"][n - 1][side]), pw + 5, ph + 2.5)
        out.update(rings(design, n))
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


def drawn(box) -> tuple:
    """붓질은 그린 것보다 가로 2칸, 세로 1칸쯤 번진다. 땅이 네모를 안 넘게 안쪽에 그린다."""
    return box[0] + 2.5, box[1] + 1.5, box[2] - 2.5, box[3] - 1.5


def arena_shapes(a: dict) -> list[dict]:
    """경기장 하나의 그림: 테두리 땅, 바닥, 그 위의 무늬와 장애물.

    marks 는 가운데에서 잰 자리(at)와 반지름(size)으로 적는다. 두 자리를 가르는 줄의 건너편에
    똑같은 것이 저절로 하나 더 생겨 양쪽 조건이 같다. 못 걷는 지형을 쓰면 장애물이 된다.
    """
    look, box = a["look"], a["box"]
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    out = [outline(look["shape"], drawn(box), look["rim"])] if look.get("rim") else []
    out.append(outline(look["shape"], shrink(drawn(box), look.get("rim_width", 5) if look.get("rim") else 0), look["floor"]))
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
        out += [outline("box", around(snap(slot[s]), *land.get("pad_size", [1, 1])), land["pad"]) for s in SIDES]
    for r in design["rooms"]:
        out.append(outline(r.get("shape", "round"), drawn(r["box"]), r.get("floor", land["path"])))
    for a in design["arenas"]:
        out += arena_shapes(a)
    return out


def ground(design: dict, shapes: list[dict], x: float, y: float) -> tuple[str, bool]:
    """그 점의 지형 이름과, 그림이 덮은 곳인지."""
    for shape in reversed(shapes):
        if inside(shape, x, y):
            return shape["type"], True
    return design["terrain"]["base"], False


def used_types(design: dict) -> list[str]:
    return list(dict.fromkeys([design["terrain"]["base"], *design["terrain"].get("order", []), *(s["type"] for s in drawing(design))]))


def lay_terrain(cli, design: dict) -> None:
    """바탕부터 한 겹씩 붓질한다. 붓은 이웃 지형을 바꾸므로 넓게 깔리는 것부터 칠한다(order)."""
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
    """모두가 모든 경기를 보도록 시야 유닛을 놓을 자리."""
    out = []
    for l, t, r, b in [tuple(a["box"]) for a in design["arenas"]]:
        nx, ny = max(1, round((r - l) / 13)), max(1, round((b - t) / 13))
        out += [(l + (r - l) * (i + .5) / nx, t + (b - t) * (j + .5) / ny) for i in range(nx) for j in range(ny)]
    spots = [snap(b[s]) for b in design["board"] for s in SIDES] + [tuple(r["spot"]) for r in design["rooms"]]
    for x, y in spots:
        if all((x - u) ** 2 + (y - v) ** 2 > 49 for u, v in out):
            out.append((x, y))
    return out
