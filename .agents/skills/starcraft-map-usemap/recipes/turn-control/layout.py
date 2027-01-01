"""편 설계(plan.norm)의 구도를 읽는다: 로케이션, 지형, 장식, 시야. 좌표는 모두 설계에서 오고 단위는 타일이다.

지형은 두 가지로 깐다. 에디터 붓(isom)은 절벽과 물가가 저절로 이어지고 비스듬하다. 타일을 네모로 바로 까는 것(rect)은 그린 모양
그대로 나온다. terrain.rect 에 적은 지형만 rect 로 깔리므로 한 맵에서 섞을 수 있다.
"""
from __future__ import annotations

import os
import random
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import scmap  # noqa: E402

MOST_PEOPLE = 7              # 여덟 자리에서 컴퓨터 하나(P8)를 뺀 것. P8 은 적이면서 진행을 맡는다
RING = 2                     # 경기장 네모 밖으로 이만큼까지는 봐준다. 더 나간 유닛은 죽는다
EYE = 13                     # 시야 유닛 사이의 거리. 시야가 10칸이다
WALL, VOID = "building", "void"                 # 지형 이름 말고 쓸 수 있는 것: 건물 벽, 검은 칸. 늘 rect 로 깔린다
# 건물 벽: 앞면 왼쪽·오른쪽, 그 아래 받침 왼쪽·오른쪽 타일 그룹. ../zombie-survival/rooms.py 와 같은 표다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}

# --- 로케이션 이름. 맵에 남는 글이라 뜻만 담은 영문으로 둔다 ---
ARENA, MINE, FOE, GOAL, HUNT, LOBBY, BEACON = "arena", "mine", "foe", "goal", "hunt", "lobby", "beacon"


def loc(kind: str, a: int) -> str:
    """a 번 경기장의 자리. 첫 경기장은 번호를 안 붙인다."""
    return kind if a == 1 else f"{kind} {a}"


def foe_at(d: dict, a: int, spot: str) -> str:
    """a 번 경기장에서 이름이 spot 인 적 자리."""
    k = list(d["arenas"][a - 1]["foes"]).index(spot)
    return loc(FOE, a) + ("" if k == 0 else f" {'abcdefghijklmnopqrstuvwxyz'[k]}")


def pad(k: int) -> str:
    """차례 k 번이 서는 칸."""
    return f"turn {k}"


def label(name: str) -> str:
    """검사 결과를 알릴 때 쓰는 우리말 이름. 번호는 1부터다."""
    for en, ko in ((ARENA, "경기장"), (MINE, "사람 부대 자리"), (FOE, "적 자리"), (GOAL, "닿을 곳"), (LOBBY, "대기실(lobby.box)"),
                   (BEACON, "비콘(lobby.beacon)"), ("turn", "차례 칸 line")):
        if name == en or name.startswith(en + " "):
            return ko + name[len(en):]
    return name


def method(d: dict, terrain: str) -> str:
    rect = d["terrain"].get("rect", [])
    return "rect" if terrain in (WALL, VOID) or rect is True or rect is not False and terrain in rect else "isom"


def pad_at(d: dict, spot) -> tuple:
    """차례 칸의 가운데. 붓으로 그리면 붓이 닿는 점으로 당겨진다."""
    return tuple(spot) if method(d, d["terrain"]["pad"]) == "rect" else snap(spot)


def around(spot, w: float, h: float | None = None) -> tuple:
    x, y = spot
    h = h or w
    return x - w / 2, y - h / 2, x + w / 2, y + h / 2


def snap(spot) -> tuple[int, int]:
    """붓이 실제로 닿는 가장 가까운 점. 점은 세로 한 칸, 가로 네 칸마다 있고 줄마다 두 칸씩 어긋난다."""
    y = round(spot[1])
    return round((spot[0] - y % 2 * 2) / 4) * 4 + y % 2 * 2, y


def field(d: dict, a: int) -> tuple:
    (w, h), (l, t, r, b) = d["map"]["size"], d["arenas"][a - 1]["box"]
    return max(0, l - RING), max(0, t - RING), min(w, r + RING), min(h, b + RING)


def boxes(d: dict) -> dict[str, tuple[float, float, float, float]]:
    """로케이션 이름과 네모 (왼쪽, 위, 오른쪽, 아래)."""
    pw, ph = d["terrain"].get("pad_size", [1, 1])
    out = {}
    for a, one in enumerate(d["arenas"], 1):
        out |= {loc(ARENA, a): field(d, a), loc(MINE, a): around(one["mine"], 4)}
        out |= {foe_at(d, a, name): around(at, 4) for name, at in one["foes"].items()}
        if "goal" in one:
            out[loc(GOAL, a)] = around(one["goal"], *one.get("goal_size", [5, 5]))
        out |= fence(d, a)
    out[HUNT] = around(d["arenas"][0]["mine"], 3)
    if d["rules"]["order"] == "beacon":
        out |= {LOBBY: tuple(d["lobby"]["box"]), BEACON: around(d["lobby"]["beacon"], 3.5, 2.5)}
    out |= {pad(k): around(pad_at(d, at), pw + 5, ph + 2.5) for k, at in enumerate(d["line"], 1)}
    for eyes in late_eyes(d).values():
        out |= {name: around(at, 1) for name, at in eyes.items()}
    return out


def fence(d: dict, a: int) -> dict[str, tuple]:
    """a 번 경기장 밖 전체를 덮는 네모 넷. 하늘로 빠져나간 유닛을 잡는다."""
    (w, h), (l, t, r, b) = d["map"]["size"], field(d, a)
    out = {"top": (0, 0, w, t), "bottom": (0, b, w, h), "west": (0, t, l, b), "east": (r, t, w, b)}
    return {f"out {k}" + ("" if a == 1 else f" {a}"): v for k, v in out.items() if v[0] < v[2] and v[1] < v[3]}


# --- 지형 ---

# 경기장과 대기실의 윤곽. u, v 는 네모의 가운데가 0, 끝이 1 인 좌표다.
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


def drawn(d: dict, box, terrain: str) -> tuple:
    """붓질은 그린 것보다 가로 2칸, 세로 1칸쯤 번진다. 땅이 네모를 안 넘게 안쪽에 그린다. rect 는 번지지 않는다."""
    if method(d, terrain) == "rect":
        return tuple(box)
    return box[0] + 2.5, box[1] + 1.5, box[2] - 2.5, box[3] - 1.5


def arena_shapes(d: dict, a: dict) -> list[dict]:
    """경기장 하나의 그림: 테두리 땅, 바닥, 그 위의 무늬와 장애물.

    marks 는 가운데에서 잰 자리(at)와 반지름(size)으로 적는다. 뒤에 적은 것이 위에 덮인다.
    못 걷는 지형을 쓰면 장애물이 된다. pair 가 참이면 두 자리를 가르는 줄의 건너편에 하나 더 생긴다.
    """
    look, box = a["look"], a["box"]
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    out = [outline(look["shape"], drawn(d, box, look["rim"]), look["rim"])] if look.get("rim") else []
    out.append(outline(look["shape"], shrink(drawn(d, box, look["floor"]), look.get("rim_width", 5) if look.get("rim") else 0), look["floor"]))
    foe = next(iter(a["foes"].values()))
    across = abs(a["mine"][0] - foe[0]) > abs(a["mine"][1] - foe[1])
    for m in look.get("marks", []):
        (dx, dy), (hw, hh) = m["at"], m["size"]
        for x, y in dict.fromkeys(((dx, dy), (dx, dy) if not m.get("pair") else (-dx, dy) if across else (dx, -dy))):
            out.append(outline(m.get("shape", "oval"), (cx + x - hw, cy + y - hh, cx + x + hw, cy + y + hh), m["type"]))
    return out


def drawing(d: dict) -> list[dict]:
    """설계가 그린 땅을 차례로. 뒤의 것이 앞의 것을 덮는다."""
    land = d["terrain"]
    out = list(land.get("shapes", []))
    out += [{"type": land["path"], "line": line} for line in land.get("links", [])]
    out += [outline("box", around(pad_at(d, at), *land.get("pad_size", [1, 1])), land["pad"]) for at in d["line"]]
    if d["rules"]["order"] == "beacon":
        room = d["lobby"]
        floor, (l, t, r, b) = room.get("floor", land["path"]), room["box"]
        at = lambda m: ((l + r) / 2 + m["at"][0], (t + b) / 2 + m["at"][1])
        out.append(outline(room.get("shape", "round"), drawn(d, room["box"], floor), floor))
        out += [outline(m.get("shape", "oval"), around(at(m), 2 * m["size"][0], 2 * m["size"][1]), m["type"]) for m in room.get("marks", [])]
    return out + [shape for a in d["arenas"] for shape in arena_shapes(d, a)]


def top(d: dict, shapes: list[dict], x: float, y: float) -> str | None:
    """그 점을 맨 위에서 덮은 지형. 아무것도 안 그린 곳은 None."""
    return next((shape["type"] for shape in reversed(shapes) if inside(shape, x, y)), None)


def used_types(d: dict) -> list[str]:
    return list(dict.fromkeys([d["terrain"]["base"], *d["terrain"].get("order", []), *(s["type"] for s in drawing(d))]))


def names(tileset: int) -> dict[str, list[int]]:
    """지형 이름 → 타일 그룹들."""
    out: dict = {}
    for group, name in sorted(scmap.group_terrain_name(tileset).items()):
        if name:
            out.setdefault(name, []).append(group)
    return out


def lay_terrain(cli, d: dict) -> None:
    """붓으로 칠할 것을 먼저 칠하고, 네모로 깔 것을 그 위에 깐다. 붓은 이웃 지형을 바꾸므로 넓게 깔리는 것부터 칠한다(order)."""
    land, (w, h), shapes = d["terrain"], d["map"]["size"], drawing(d)
    types, base = cli.terrain_types(), land["base"]
    used = used_types(d)
    brushed = [t for t in used if t != base and method(d, t) == "isom"]
    if brushed:
        cells = [(x, y, top(d, shapes, x, y)) for y in range(h + 1) for x in range((y % 2) * 2, w + 1, 4)]
        at = lambda x, y: (min(x, w - 1), min(y, h - 1))
        strokes = [(*at(x, y), types[layer], 1) for layer in brushed for x, y, here in cells
                   if here == layer or (layer == land.get("under") and here not in (None, base))]
        if method(d, base) == "isom":                                                  # 다시 판 웅덩이
            strokes += [(*at(x, y), types[base], 1) for x, y, here in cells if here == base]
        cli.isom_batch(strokes)
    if any(method(d, t) == "rect" for t in used):
        paste(cli, d, shapes)


def paste(cli, d: dict, shapes: list[dict]) -> None:
    """rect: 칸마다 그 지형의 타일을 바로 놓는다. 바닥 그림은 가로 두 칸이 한 짝이라 같은 번호를 쓴다."""
    ts, (w, h), base = d["map"]["tileset"], d["map"]["size"], d["terrain"]["base"]
    grid, tiles, have = cli.tiles(0, 0, w, h), scmap.tileset_tiles(cli, ts), names(ts)
    pool = {n: scmap._pair_variants(tiles, g[0], g[1]) for n, g in have.items() if len(g) > 1}
    left, right, low_l, low_r = WALLS.get(ts, (0, 0, 0, 0))
    solid = [v for v in range(16) if all(tiles.get(g << 4 | v) and not tiles[g << 4 | v][4] for g in (left, right))
             and all(tiles.get(g << 4 | v) for g in (low_l, low_r))] if left else []
    plan = [[top(d, shapes, x + .5, y + .5) or base for x in range(w)] for y in range(h)]
    for y in range(h):
        for x in range(w):
            what, rng = plan[y][x], random.Random(f"{x // 2}:{y}:{plan[y][x]}")
            if method(d, what) != "rect":
                continue
            if what == VOID:
                grid[y][x] = 0
            elif what == WALL:
                look = random.Random(x // 2).choice(solid[:4])
                foot = y + 1 < h and plan[y + 1][x] != WALL
                grid[y][x] = ((low_r if x % 2 else low_l) if foot else (right if x % 2 else left)) << 4 | look
            else:
                plain = [v for v in pool[what] if v < 5] or pool[what]                 # 뒤 번호는 얼룩이 있는 무늬다
                grid[y][x] = have[what][x % 2] << 4 | rng.choice(plain if rng.random() < .94 else pool[what])
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


def decorate(cli, design: dict) -> int:
    """설계가 decor 로 정한 네모에만 장식을 흩는다. 경기장·대기실·차례 칸은 비운다. 놓인 개수를 돌려준다.

    scmap.decorate_rim 은 하나씩 놓아 30초쯤 걸린다. 여기서는 갈 수 없는 구경거리 땅만 꾸미므로 걷기를
    살필 일이 없어 한꺼번에 붙인다. 바닥 네 귀퉁이가 모두 장식과 같은 갈래의 지형일 때만 놓는다.
    """
    if not design.get("decor"):
        return 0
    (w, h), rng = design["map"]["size"], random.Random(11)
    kinds, tiles, by_kind = scmap.group_terrain_name(design["map"]["tileset"]), cli.tiles(0, 0, w, h), {}
    for d in cli.doodad_catalogue():
        patchy = "Jungle" in d["kind"] and d["h"] == 1            # 정글의 납작한 장식은 바탕이 밝아 네모로 떠 보인다
        if d["w"] <= 4 and d["h"] <= 4 and not patchy:
            by_kind.setdefault(d["kind"], []).append(d)
    taken = [shrink(b, -1) for k, b in boxes(design).items() if not k.startswith(("out ", "eye "))]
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


def grid_over(box) -> list[tuple[float, float]]:
    l, t, r, b = box
    nx, ny = max(1, round((r - l) / EYE)), max(1, round((b - t) / EYE))
    return [(l + (r - l) * (i + .5) / nx, t + (b - t) * (j + .5) / ny) for i in range(nx) for j in range(ny)]


def lookouts(d: dict) -> list[tuple[float, float]]:
    """처음부터 밝힐 자리: 첫 판의 경기장, 차례 칸, 비콘. 나머지 땅은 검게 둔다."""
    out = grid_over(d["arenas"][d["stages"][0]["arena"] - 1]["box"])
    for x, y in [pad_at(d, at) for at in d["line"]] + ([tuple(d["lobby"]["beacon"])] if d["rules"]["order"] == "beacon" else []):
        if all((x - u) ** 2 + (y - v) ** 2 > 49 for u, v in out):
            out.append((x, y))
    return out


def late_eyes(d: dict) -> dict[int, dict[str, tuple]]:
    """첫 판에 안 쓰는 경기장은 처음 싸울 때 밝힌다. 경기장 번호 → {로케이션 이름: 자리}."""
    first, used = d["stages"][0]["arena"], {s["arena"] for s in d["stages"]}
    return {a: {f"eye {a} {k}": at for k, at in enumerate(grid_over(d["arenas"][a - 1]["box"]), 1)} for a in sorted(used - {first})}
