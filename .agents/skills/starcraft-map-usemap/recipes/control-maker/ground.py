"""설계의 구도를 읽는다: 경기장 사본, 공방, 로케이션, 지형. 좌표는 모두 설계에서 오고 단위는 타일이다.

경기장은 땅(grounds)마다 한 번만 그리고 나머지 사람 몫은 타일째 베낀다. 그래서 모두의 조건이 똑같다.
"""
from __future__ import annotations

import os
import random
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "scripts"))
import scmap  # noqa: E402

SIDES, KINDS = ("a", "b"), ("mine", "foe")
RING = 2                     # 경기장 밖으로 나간 유닛을 잡는 띠의 두께
EDGE = 4                     # 경기장을 베낄 때 함께 옮기는 둘레의 바탕
BUTTONS = ("start", "mine", "foe", "ground", "flip")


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
    ground = design["grounds"][g - 1]
    return tuple(o + s for o, s in zip(ground["at"][p - 1], ground[side]))


# --- 공방 ---

class NoRoom(ValueError):
    pass


def shop_of(design: dict, units: dict) -> list[dict]:
    """명단의 유닛을 뽑는 데 필요한 건물을 모아 공방 네모 안에 줄 맞춰 놓는다. 좌표는 건물의 왼쪽 위 타일."""
    facts, size, want = units["units"], units["size"], []
    for u in design["roster"]:
        if facts[u]["from"] in facts:                    # 변태로 얻는 유닛
            continue
        for b in [facts[u]["from"], *facts[u]["needs"]]:
            name, addon = (b.split("+") + [None])[:2]
            for seen in want:
                if seen["unit"] == name and (addon is None or seen["addon"] in (None, addon)):
                    seen["addon"] = seen["addon"] or addon
                    break
            else:
                want.append({"unit": name, "addon": addon})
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


def boxes(design: dict, shop: list[dict]) -> dict[str, tuple]:
    """로케이션 이름과 네모 (왼쪽, 위, 오른쪽, 아래)."""
    hall, out = design["hall"], {}
    yard = tuple(hall["yard"])
    wide = hall.get("pad_width", 5)
    out["pad mine"] = (yard[0], yard[1], yard[0] + wide, yard[3])
    out["pad foe"] = (yard[2] - wide, yard[1], yard[2], yard[3])
    out["yard"] = (yard[0] + wide + 1, yard[1], yard[2] - wide - 1, yard[3])
    out["pads"] = yard
    out["supply"] = tuple(hall["supply"])
    l, t, r, b = hall["shop"]
    out["shop"] = (l - 2, t - 2, r + 2, b + 2)           # 유닛은 건물 아래로 나온다. 맨 아랫줄에서 나온 것도 잡는다
    out["shop air"] = tuple(hall["shop"])
    out["pen mine"], out["pen foe"] = tuple(hall["pen_mine"]), tuple(hall["pen_foe"])
    out["console"], out["seats"] = around(hall["console"], 2), around(hall["seats"], 2)
    out["give up"] = around(hall["give_up"], 3, 2)
    for b in BUTTONS:
        out[f"button {b}"] = around(hall["buttons"][b], 3, 2)
    out["hall"] = tuple(hall["box"])
    for item in shop:
        if item["lifts"]:
            out[item["name"]] = (item["x"], item["y"], item["x"] + item["w"], item["y"] + item["h"])
            if item["addon"]:
                out[item["name"] + " addon"] = (item["x"] + item["w"], item["y"] + 1, item["x"] + item["w"] + 2, item["y"] + 3)
    for p in range(1, design["people"] + 1):
        for kind, side in zip(KINDS, SIDES):             # 트리거가 판마다 옮긴다
            out[f"{kind} {p}"] = around(start_spot(design, 1, p, side), 6)
        out[f"aim {p}"] = around(start_spot(design, 1, p, "a"), 4)
    for g in range(1, len(design["grounds"]) + 1):
        for p in range(1, design["people"] + 1):
            out[arena(g, p)] = box_of(design, g, p)
            for side in SIDES:
                out[start(g, p, side)] = around(start_spot(design, g, p, side), 6)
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


def arena_shapes(design: dict, g: int) -> list[dict]:
    """첫 사람 몫의 경기장 그림. marks 의 at 은 경기장 가운데에서 잰 자리다."""
    ground, box = design["grounds"][g - 1], box_of(design, g, 1)
    look, (cx, cy) = ground["look"], ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
    out = [{"type": look["floor"], "shape": look["shape"], "box": drawn(box)}]
    for m in look.get("marks", []):
        (dx, dy), (hw, hh) = m["at"], m["size"]
        out.append({"type": m["type"], "shape": m.get("shape", "oval"), "box": (cx + dx - hw, cy + dy - hh, cx + dx + hw, cy + dy + hh)})
    return out


def drawing(design: dict) -> list[dict]:
    hall, land = design["hall"], design["terrain"]
    grow = lambda b, x, y: (b[0] - x, b[1] - y, b[2] + x, b[3] + y)
    out = [dict(s) for s in land.get("shapes", [])]
    plain = lambda b, t=None: {"type": t or hall["floor"], "shape": "box", "box": b}
    out += [plain(grow(hall["shop"], 1, 1), hall.get("shop_floor")), plain(grow(hall["yard"], 1, 1))]
    yard, wide = hall["yard"], hall.get("pad_width", 5)
    out += [plain((x, yard[1], x + wide, yard[3]), hall[k]) for k, x in (("mine_floor", yard[0]), ("foe_floor", yard[2] - wide)) if hall.get(k)]
    out += [plain(grow(hall[k], 0, 0), hall.get("pen_floor")) for k in ("pen_mine", "pen_foe")] + [plain(hall["supply"])]
    spots = [hall["console"], *hall["buttons"].values()]
    out.append(plain((min(s[0] for s in spots) - 3, min(s[1] for s in spots) - 2.5, max(s[0] for s in spots) + 3, max(s[1] for s in spots) + 2.5)))
    spots = [hall["seats"], hall["give_up"]]
    out.append(plain((min(s[0] for s in spots) - 4, min(s[1] for s in spots) - 3, max(s[0] for s in spots) + 4, max(s[1] for s in spots) + 3)))
    for g in range(1, len(design["grounds"]) + 1):
        out += arena_shapes(design, g)
    return out


def used_types(design: dict) -> list[str]:
    return list(dict.fromkeys([design["terrain"]["base"], *design["terrain"].get("order", []), *(s["type"] for s in drawing(design))]))


def lay(path: str, design: dict):
    """바탕부터 한 겹씩 붓질하고, 장식을 놓고, 경기장을 사람 수만큼 베낀다."""
    (w, h), land, shapes = design["map"]["size"], design["terrain"], drawing(design)
    seed = int(os.environ.get("SPLASH_SEED", "11"))
    cli = scmap.new_map(path, w, h, design["map"]["tileset"], terrain=land["base"], melee=False)
    types, base = cli.terrain_types(), land["base"]
    cells = []
    for y in range(h + 1):
        for x in range((y % 2) * 2, w + 1, 4):
            hit = next((s for s in reversed(shapes) if inside(s, x, y)), None)
            cells.append((min(x, w - 1), min(y, h - 1), hit["type"] if hit else base, bool(hit)))
    strokes = [(x, y, types[layer], 1) for layer in used_types(design) if layer != base for x, y, here, _ in cells
               if here == layer or (layer == land.get("under") and here != base)]
    strokes += [(x, y, types[base], 1) for x, y, here, hit in cells if hit and here == base]
    cli.isom_batch(strokes)
    scmap.settle_tile_variants(cli, design["map"]["tileset"], seed)
    decorate(cli, design, seed)
    for g, ground in enumerate(design["grounds"], 1):
        l, t, r, b = box_of(design, g, 1)
        near = min(EDGE, l, t, w - r, h - b, *(min(x, y, w - x - (r - l), h - y - (b - t)) for x, y in ground["at"]))
        near -= near % 2
        rows = cli.tiles(l - near, t - near, r - l + 2 * near, b - t + 2 * near)
        for x, y in ground["at"][1:design["people"]]:
            cli.paste_tiles(x - near, y - near, rows)
    return cli


def decorate(cli, design: dict, seed: int) -> int:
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
    taken += [pad(s["box"], 1) for s in drawing(design)[len(design["terrain"].get("shapes", [])):]]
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


def lookouts(design: dict) -> list[tuple[float, float]]:
    """모두가 모든 경기장과 공방을 보도록 시야 유닛을 놓을 자리."""
    out, hall = [], design["hall"]["box"]
    areas = [box_of(design, g, p) for g in range(1, len(design["grounds"]) + 1) for p in range(1, design["people"] + 1)]
    for l, t, r, b in [*areas, tuple(hall)]:
        nx, ny = max(1, round((r - l) / 15)), max(1, round((b - t) / 15))
        out += [(l + (r - l) * (i + .5) / nx, t + (b - t) * (j + .5) / ny) for i in range(nx) for j in range(ny)]
    return out
