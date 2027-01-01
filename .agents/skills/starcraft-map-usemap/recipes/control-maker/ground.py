"""설계의 구도를 읽는다: 경기장 사본, 공방, 로케이션, 지형. 좌표는 모두 설계에서 오고 단위는 타일이다.

경기장은 땅(grounds)마다 한 번만 그리고 나머지 사람 몫은 타일째 베낀다. 그래서 모두의 조건이 똑같다.
"""
from __future__ import annotations

import os
import random
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import scmap  # noqa: E402
import unit_facts  # noqa: E402

SIDES, KINDS = ("a", "b"), ("mine", "foe")
RING = 2                     # 경기장 밖으로 나간 유닛을 잡는 띠의 두께
MOST_PEOPLE = 7              # 사람 자리. P8 하나만 컴퓨터가 쓴다
EDGE = 4                     # 경기장을 베낄 때 함께 옮기는 둘레의 바탕
BUTTONS = ("start", "mine", "foe", "ground", "flip", "goal", "order")
ZONES = ("shop", "yard", "pen_mine", "pen_foe", "supply", "desk", "seats")          # 공방에 그리는 섬. desk 는 비콘과 진열대가 있는 자리
SHELF = (6, 5)               # 진열대 한 칸의 크기
VOID = "없음"                # 아무것도 없는 검은 칸. 못 걷는다
WALL = "벽"                  # rect 로 그릴 때만 쓰는 건물 벽
# 타일셋마다 벽으로 쓰는 타일 그룹: (앞면 왼쪽, 앞면 오른쪽, 그 아래 받침 왼쪽, 받침 오른쪽). 좀비 생존 레시피에서 가져왔다
WALLS = {0: (377, 370, 379, 372), **{n: (433, 426, 435, 428) for n in (4, 5, 6, 7)}}


def arena(g: int, p: int) -> str:
    return f"field {g} {p}"


def start(g: int, p: int, side: str) -> str:
    return f"start {g} {p} {side}"


def box_of(design: dict, g: int, p: int) -> tuple:
    ground = design["grounds"][g - 1]
    (x, y), (w, h) = ground["at"][p - 1], ground["size"]
    return x, y, x + w, y + h


def ring_boxes(design: dict, g: int, p: int) -> dict[str, tuple]:
    """경기장 둘레의 띠. 맵 끝에 닿은 쪽은 없다."""
    w, h = design["map"]["size"]
    l, t, r, b = box_of(design, g, p)
    out = {"top": (l - RING, t - RING, r + RING, t), "bottom": (l - RING, b, r + RING, b + RING),
           "west": (l - RING, t, l, b), "east": (r, t, r + RING, b)}
    cut = {k: (max(0, x0), max(0, y0), min(w, x1), min(h, y1)) for k, (x0, y0, x1, y1) in out.items()}
    return {f"out {g} {p} {k}": v for k, v in cut.items() if v[0] < v[2] and v[1] < v[3]}


def ring_names(design: dict, g: int, p: int) -> list[str]:
    return list(ring_boxes(design, g, p))


def around(spot, w: float, h: float | None = None) -> tuple:
    (x, y), h = spot, h or w
    return x - w / 2, y - h / 2, x + w / 2, y + h / 2


def start_spot(design: dict, g: int, p: int, side: str) -> tuple:
    """side 는 a, b 와, 그쪽 사람의 뒤인 backa, backb."""
    ground = design["grounds"][g - 1]
    spot = ground["back"][SIDES.index(side[-1])] if side.startswith("back") else ground[side]
    return tuple(o + s for o, s in zip(ground["at"][p - 1], spot))


def sides_of(design: dict) -> tuple:
    return SIDES + (("backa", "backb") if "flank" in design["orders"] else ())


def nest_box(design: dict, g: int, p: int, side: str) -> tuple:
    """부술 건물이 차지할 칸 (왼쪽, 위, 오른쪽, 아래). side 는 적이 시작하는 쪽. nest 의 앞은 우리가 a, 뒤는 b 에서 시작할 때다."""
    row, ground = unit_facts.table()[design["goals"]["raze"]["unit"]], design["grounds"][g - 1]
    (x, y), (ox, oy), w, h = ground["nest"][SIDES.index(side) ^ 1], ground["at"][p - 1], row["place_w"], row["place_h"]
    l, t = ox + round(x - w / 2), oy + round(y - h / 2)
    return l, t, l + w, t + h


# --- 공방 ---

class NoRoom(ValueError):
    pass


def shop_of(design: dict, facts: dict, size: dict) -> list[dict]:
    """명단의 유닛을 뽑는 데 필요한 건물을 모아 공방 네모 안에 줄 맞춰 놓는다. 좌표는 건물의 왼쪽 위 타일."""
    want = []
    for u in design["roster"]:
        if facts[u]["from"].split("+")[0] not in size:   # 진열대에서 사거나 변태로 얻는 유닛
            continue
        for b in [facts[u]["from"], *facts[u].get("needs", [])]:
            name, addon = (b.split("+") + [None])[:2]
            for seen in want:
                if seen["unit"] == name and (addon is None or seen["addon"] in (None, addon)):
                    seen["addon"] = seen["addon"] or addon
                    break
            else:
                want.append({"unit": name, "addon": addon})
    if not want:
        return []
    hives = [b for b in want if b["unit"] == "Zerg Hive"]
    if hives:                                            # 라바는 느리게 나오므로 여러 채를 겹쳐 둔다
        want.insert(want.index(hives[0]), {"unit": "Zerg Hive", "addon": None})
    want.sort(key=lambda b: ("Terran", "Protoss", "Zerg").index(b["unit"].split()[0]))
    toss = [b for b in want if b["unit"].startswith("Protoss")]
    groups = [[b] for b in want if b not in toss]        # 한 줄에 함께 놓을 건물들
    at = sum(b["unit"].startswith("Terran") for b in want)
    for i in range(0, len(toss), 2):                     # 두 채 사이마다 파일런을 두어 전기가 닿게 한다
        groups.insert(at + i // 2, [toss[i], {"unit": "Protoss Pylon", "addon": None}, *toss[i + 1:i + 2]])
    want = [b for g in groups for b in g]
    l, t, r, b = design["hall"]["shop"]
    x, y, tall = l, t, 0
    wide = lambda item: size[item["unit"]][0] + (2 if item["addon"] else 0)
    for group in groups:
        if x + sum(map(wide, group)) + len(group) - 1 > r:
            x, y, tall = l, y + tall + 1, 0
        for item in group:
            w, h = size[item["unit"]]
            item |= {"x": x, "y": y, "w": w, "h": h, "lifts": item["unit"] in ("Terran Barracks", "Terran Factory", "Terran Starport", "Terran Science Facility")}
            x, tall = x + wide(item) + 1, max(tall, h)
        if x - 1 > r or y + tall > b:
            raise NoRoom(f"hall.shop 이 좁습니다. 명단의 유닛을 뽑는 건물 {len(want)}채가 다 안 들어갑니다. 상자를 키우거나 roster 를 줄이세요")
    for i, item in enumerate(want, 1):
        item["name"] = f"shop {i}"
    return want


def shelf_spots(design: dict, facts: dict) -> list[tuple[str, float, float]]:
    """진열대 칸마다 (유닛, 비콘 자리). hall.shelf 네모를 왼쪽 위부터 채운다. 줄은 네모의 높이에 고르게 벌린다."""
    names = [u for u in design["roster"] if facts[u]["from"] == "shelf"]
    if not names:
        return []
    l, t, r, b = design["hall"]["shelf"]
    row = int((r - l) // SHELF[0])
    lines = -(-len(names) // row) if row else 0
    if row < 1 or lines * SHELF[1] > b - t:
        raise NoRoom(f"hall.shelf 이 좁습니다. 진열대에 놓을 유닛이 {len(names)}종입니다. 한 칸이 {SHELF[0]}x{SHELF[1]} 이니 상자를 키우세요")
    return [(u, l + (i % row + .5) * SHELF[0], t + (i // row) * (b - t) / lines + 3.5) for i, u in enumerate(names)]


def boxes(design: dict, facts: dict, shop: list[dict]) -> dict[str, tuple]:
    """로케이션 이름과 네모 (왼쪽, 위, 오른쪽, 아래)."""
    hall, out = design["hall"], {}
    yard, wide = tuple(hall["yard"]), hall["pad_width"]
    out["pad mine"] = (yard[0], yard[1], yard[0] + wide, yard[3])
    out["pad foe"] = (yard[2] - wide, yard[1], yard[2], yard[3])
    out["yard"] = (yard[0] + wide + 1, yard[1], yard[2] - wide - 1, yard[3])
    if shop:
        out["supply"] = tuple(hall["supply"])
        l, t, r, b = hall["shop"]
        out["shop"] = (l - 2, t - 2, r + 2, b + 2)       # 유닛은 건물 아래로 나온다. 맨 아랫줄에서 나온 것도 잡는다
        out["shop air"] = tuple(hall["shop"])
    out["pen mine"], out["pen foe"] = tuple(hall["pen_mine"]), tuple(hall["pen_foe"])
    out["console"], out["seats"] = around(hall["console"], 2), around(hall["seats"], 2 * hall["gap"] + .4)
    if "give_up" in hall:
        out["give up"] = around(hall["give_up"], 3, 2)
    for b, spot in hall["buttons"].items():
        out[f"button {b}"] = around(spot, 3, 2)
    for n, (_, x, y) in enumerate(shelf_spots(design, facts), 1):
        out[f"shelf {n}"] = around((x, y), 3, 2)
    out["hall"] = tuple(hall["box"])
    for item in shop:
        if item["lifts"]:
            out[item["name"]] = (item["x"], item["y"], item["x"] + item["w"], item["y"] + item["h"])
            if item["addon"]:
                out[item["name"] + " addon"] = (item["x"] + item["w"], item["y"] + 1, item["x"] + item["w"] + 2, item["y"] + 3)
    people = range(1, design["people"] + 1)
    for p in people:
        for kind, side in zip((*KINDS, "back"), sides_of(design)):       # 트리거가 판마다 옮긴다
            out[f"{kind} {p}"] = around(start_spot(design, 1, p, side), 6)
        if "raze" in design["goals"]:
            out[f"nest {p}"] = nest_box(design, 1, p, "b")
        out[f"aim {p}"] = around(start_spot(design, 1, p, "a"), 4)
    for g in range(1, len(design["grounds"]) + 1):
        for p in people:
            out[arena(g, p)] = box_of(design, g, p)
            for side in sides_of(design):
                out[start(g, p, side)] = around(start_spot(design, g, p, side), 6)
            for side in SIDES if "raze" in design["goals"] else ():
                out[f"nest {g} {p} {side}"] = nest_box(design, g, p, side)
            out.update(ring_boxes(design, g, p))
    return out


# --- 그림 ---

# u, v 는 네모의 가운데가 0, 끝이 1 인 좌표다.
OUTLINES = {
    "oval": lambda u, v: u * u + v * v <= 1,
    "round": lambda u, v: u ** 4 + v ** 4 <= 1,
    "octagon": lambda u, v: max(u, v, (u + v) / 1.45) <= 1,
    "hourglass": lambda u, v: u <= 1 and v <= .6 + .4 * u * u,
    "leaf": lambda u, v: u <= 1 and v <= 1 - .55 * u * u,
    "cross": lambda u, v: max(u, v) <= 1 and min(u, v) <= .55,
    "box": lambda u, v: max(u, v) <= 1,
}


def inside(shape: dict, x: float, y: float) -> bool:
    l, t, r, b = shape["box"]
    return OUTLINES[shape.get("shape", "oval")](abs(2 * x - l - r) / (r - l), abs(2 * y - t - b) / (b - t))


def drawn(box) -> tuple:
    """붓질은 그린 것보다 가로 2칸, 세로 1칸쯤 번진다. 땅이 네모를 안 넘게 안쪽에 그린다."""
    return box[0] + 2.5, box[1] + 1.5, box[2] - 2.5, box[3] - 1.5


def layer(look: dict, box, rect_box=None) -> list[dict]:
    """섬 하나의 그림: 바닥과 그 위의 무늬·장애물. way 가 rect 면 타일을 바로 깔아 적은 네모 그대로 나온다."""
    rect = look["way"] == "rect"
    area = tuple(rect_box or box) if rect else tuple(box)
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    out = [{"type": look["floor"], "shape": look["shape"], "box": area, "rect": rect, "ring": look.get("wall", False)}]
    for m in look.get("marks", []):
        (dx, dy), (hw, hh) = m["at"], m["size"]
        out.append({"type": m["type"], "shape": m.get("shape", "box" if rect else "oval"), "rect": rect,
                    "box": (cx + dx - hw, cy + dy - hh, cx + dx + hw, cy + dy + hh)})
    return out


def arena_shapes(design: dict, g: int) -> list[dict]:
    """첫 사람 몫의 경기장 그림. marks 의 at 은 경기장 가운데에서 잰 자리다."""
    box = box_of(design, g, 1)
    return layer(design["grounds"][g - 1]["look"], drawn(box), box)


def zones(design: dict, facts: dict) -> dict[str, tuple]:
    """공방에서 섬을 그릴 네모."""
    hall = design["hall"]
    grow = lambda b, x, y: (b[0] - x, b[1] - y, b[2] + x, b[3] + y)
    around_all = lambda spots, x, y: (min(s[0] for s in spots) - x, min(s[1] for s in spots) - y, max(s[0] for s in spots) + x, max(s[1] for s in spots) + y)
    out = {"yard": grow(hall["yard"], 1, 1), "pen_mine": tuple(hall["pen_mine"]), "pen_foe": tuple(hall["pen_foe"])}
    if any(facts[u]["from"] != "shelf" for u in design["roster"]):
        out |= {"shop": grow(hall["shop"], 1, 1), "supply": tuple(hall["supply"])}
    out["desk"] = around_all([hall["console"], *hall["buttons"].values()], 3, 2.5)
    if "shelf" in hall:
        l, t, r, b = hall["shelf"]
        out["desk"] = around_all([out["desk"][:2], out["desk"][2:], (l - 1, t), (r + 1, b + 1)], 0, 0)
    out["seats"] = around_all([hall["seats"], *([hall["give_up"]] if "give_up" in hall else [])], 4, 3)
    return out


def drawing(design: dict, facts: dict) -> list[dict]:
    hall = design["hall"]
    out = [{"rect": False} | s for s in design["terrain"].get("shapes", [])]
    for name, box in zones(design, facts).items():
        out += layer(hall["looks"][name], box)
    yard, wide, way = hall["yard"], hall["pad_width"], hall["looks"]["yard"]["way"]
    out += [{"type": hall[k], "shape": "box", "rect": way == "rect", "box": (x, yard[1], x + wide, yard[3])}
            for k, x in (("mine_floor", yard[0]), ("foe_floor", yard[2] - wide)) if hall.get(k)]
    for g in range(1, len(design["grounds"]) + 1):
        out += arena_shapes(design, g)
    return out


def used_types(design: dict, facts: dict) -> list[str]:
    return list(dict.fromkeys([design["terrain"]["base"], *design["terrain"].get("order", []), *(s["type"] for s in drawing(design, facts))]))


def lay(path: str, design: dict, facts: dict):
    """바탕, 붓질(isom), 바로 깐 타일(rect), 장식 차례로 그리고 경기장을 사람 수만큼 베낀다."""
    (w, h), land, shapes, tileset = design["map"]["size"], design["terrain"], drawing(design, facts), design["map"]["tileset"]
    seed, base = int(os.environ.get("SPLASH_SEED", "11")), land["base"]
    cli = scmap.new_map(path, w, h, tileset, terrain=None if base == VOID else base, melee=False)
    if base == VOID:
        cli.paste_tiles(0, 0, [[0] * w for _ in range(h)])
    brush = [s for s in shapes if not s["rect"]]
    if brush:
        types, cells = cli.terrain_types(), []
        for y in range(h + 1):
            for x in range((y % 2) * 2, w + 1, 4):
                hit = next((s for s in reversed(brush) if inside(s, x, y)), None)
                cells.append((min(x, w - 1), min(y, h - 1), hit["type"] if hit else base, bool(hit)))
        layers = list(dict.fromkeys([*land.get("order", []), *(s["type"] for s in brush)]))
        strokes = [(x, y, types[name], 1) for name in layers if name != base for x, y, here, _ in cells
                   if here == name or (name == land.get("under") and here != base)]
        strokes += [(x, y, types[base], 1) for x, y, here, hit in cells if hit and here == base]
        cli.isom_batch(strokes)
        scmap.settle_tile_variants(cli, tileset, seed)
    tile_layer(cli, design, [s for s in shapes if s["rect"]], seed)
    decorate(cli, design, facts, seed)
    for g, ground in enumerate(design["grounds"], 1):
        l, t, r, b = box_of(design, g, 1)
        near = min(EDGE, l, t, w - r, h - b, *(min(x, y, w - x - (r - l), h - y - (b - t)) for x, y in ground["at"]))
        near -= near % 2
        rows = cli.tiles(l - near, t - near, r - l + 2 * near, b - t + 2 * near)
        for x, y in ground["at"][1:design["people"]]:
            cli.paste_tiles(x - near, y - near, rows)
    return cli


def tile_layer(cli, design: dict, shapes: list[dict], seed: int) -> None:
    """네모난 바닥과 벽을 타일로 바로 깐다. 바닥 그림은 가로 두 칸이 한 짝이라 두 칸씩 같은 번호로 놓는다."""
    if not shapes:
        return
    (w, h), tileset, base = design["map"]["size"], design["map"]["tileset"], design["terrain"]["base"]
    tiles, grid, flat = scmap.tileset_tiles(cli, tileset), cli.tiles(0, 0, w, h), {}
    for group, name in sorted(scmap.group_terrain_name(tileset).items()):
        flat.setdefault(name, []).append(group)

    def floor(name: str, x: int, y: int) -> int:
        if name == VOID:
            return 0
        left, right = flat[name][:2]
        pool = scmap._pair_variants(tiles, left, right)
        rng = random.Random(f"{seed}:{x // 2}:{y}:{name}")
        plain = [v for v in pool if v < 5] or pool       # 뒤 번호는 얼룩이나 빗금이 있는 무늬다
        return (right if x % 2 else left) << 4 | rng.choice(plain if rng.random() < .95 else pool)

    front = WALLS.get(tileset)
    whole = lambda g, v: tiles.get(g << 4 | v) and not tiles[g << 4 | v][4]          # 조금도 못 걷는 그림만
    looks = [v for v in range(16) if whole(front[0], v) and whole(front[1], v)][:4] if front else []

    def wall(x: int, y: int, low: bool) -> int:
        v = random.Random(f"{seed}:{x // 2}:벽").choice(looks)
        return front[(2 if low else 0) + x % 2] << 4 | v

    for s in shapes:
        l, t, r, b = s["box"]
        cells = {(x, y) for y in range(max(0, int(t)), min(h, int(b + .99))) for x in range(max(0, int(l)), min(w, int(r + .99)))
                 if inside(s, x // 2 * 2 + 1, y + .5)}
        for x, y in cells:
            grid[y][x] = wall(x, y, (x, y + 1) not in cells) if s["type"] == WALL else floor(s["type"], x, y)
        if s.get("ring"):                                # 바닥 둘레를 벽으로 두른다. 아래쪽은 앞면과 받침으로 두 줄
            for x, y in cells:
                if (x, y + 1) not in cells:
                    grid[y][x] = wall(x, y, True)
                elif (x, y + 2) not in cells or any(c not in cells for c in ((x, y - 1), (x - 1, y), (x + 1, y))):
                    grid[y][x] = wall(x, y, False)
    cli.paste_tiles(0, 0, grid)
    cli._tile_grid = None


def decorate(cli, design: dict, facts: dict, seed: int) -> int:
    """decor 로 정한 네모에만 장식을 흩는다. 경기장과 공방은 비운다. 놓인 개수를 돌려준다."""
    if not design.get("decor"):
        return 0
    (w, h), rng = design["map"]["size"], random.Random(seed)
    kinds, tiles, by_kind = scmap.group_terrain_name(design["map"]["tileset"]), cli.tiles(0, 0, w, h), {}
    for d in cli.doodad_catalogue():
        if d["w"] <= 4 and d["h"] <= 4:
            by_kind.setdefault(d["kind"], []).append(d)
    pad = lambda b, m: (b[0] - m, b[1] - m, b[2] + m, b[3] + m)
    taken = [pad(box_of(design, g, p), EDGE) for g in range(1, len(design["grounds"]) + 1) for p in range(1, design["people"] + 1)]
    taken += [pad(s["box"], 1) for s in drawing(design, facts)[len(design["terrain"].get("shapes", [])):]]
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
            taken.append(pad(box, 1))
            rows.append(f"doodad {(x * 2 + d['w']) * 16} {(y * 2 + d['h']) * 16} {d['id']} 0 1")
    if rows:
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


def lookouts(design: dict, p: int) -> list[tuple[float, float]]:
    """그 사람 몫의 리빌러를 놓을 자리: 공방과 자기 경기장. 나머지는 검게 남는다. watch 가 all 이면 세력이 시야를 나눠 지금 있는 사람의 경기장이 다 보인다."""
    out, hall = [], design["hall"]["box"]
    areas = [box_of(design, g, p) for g in range(1, len(design["grounds"]) + 1)]
    for l, t, r, b in [*areas, tuple(hall)]:
        nx, ny = max(1, round((r - l) / 15)), max(1, round((b - t) / 15))
        out += [(l + (r - l) * (i + .5) / nx, t + (b - t) * (j + .5) / ny) for i in range(nx) for j in range(ny)]
    return out
