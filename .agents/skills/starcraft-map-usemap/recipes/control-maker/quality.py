"""최소 품질 검사. 못 노는 것만 거절하고, 취향이나 난이도의 기울기는 알려 주기만 한다. 까닭은 NOTES.md 에 있다."""
from __future__ import annotations

import collections
import math
import re
import string

import design as form
import fight
import ground
import unit_facts
from ground import SIDES, arena, box_of, scmap, start_spot

MOST_ROSTER, MOST_UNITS, MOST_PLACES, MOST_SCORE = 24, 1500, 254, 40
LONGEST_LINE = 46


def texts(d: dict) -> list[str]:
    bad, t, extra = [], d["text"], form.messages(d)
    if len(t["colors"]) != d["people"]:
        bad.append(f"text.colors: 사람 수({d['people']})만큼 적으세요")

    def walk(at, v, allowed=form.COMMON):
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{at}.{k}", x, form.COMMON | extra.get(k, set()) if at == "text.messages" else form.COMMON)
        elif isinstance(v, list):
            for i, x in enumerate(v, 1):
                walk(f"{at}[{i}]", x)
        elif not isinstance(v, str) or not v.strip():
            bad.append(f"{at}: 빈 글입니다")
        else:
            if re.search(r"[을이은와과으]\([를가는과와로]\)", v):
                bad.append(f"{at}: '을(를)' 같은 표기가 있습니다. 조사가 필요 없게 고쳐 쓰세요")
            if re.search(r"\{(color|name|foe)\}(이|가|을|를|은|는|와|과|로)(?=[\s,.!])", v):
                bad.append(f"{at}: 채워 넣는 값 바로 뒤에 조사가 붙어 있습니다. '보라이' 처럼 됩니다. '{{color}}님이' 나 '{{color}} 차례' 처럼 쓰세요")
            bad.extend(f"{at}: {{{f}}} 는 이 칸에 채워 넣을 수 없는 값입니다" for _, f, _, _ in string.Formatter().parse(v)
                       if f is not None and f not in allowed)
            if not at.startswith(("text.description", "text.briefing", "text.messages.solo_board")):
                bad.extend(f"{at}: 한 줄이 {LONGEST_LINE}자를 넘습니다. 줄을 나누세요" for line in v.split("\n")
                           if len(re.sub(r"[\x00-\x1f]", "", line)) > LONGEST_LINE)
    walk("text", t | {"messages": {k: t["messages"][k] for k in extra}})
    if bad:
        return bad
    colors = lambda v: {ord(c) for c in v if ord(c) < 32 and c != "\n"}
    shown = {"text.objectives": t["objectives"]} | {f"text.messages.{k}": t["messages"][k] for k in extra}
    bad += [f"{at}: 색은 \\u0002 기본, \\u0003 노랑, \\u0004 흰색, \\u0006 빨강, \\u0007 초록만 씁니다"
            for at, v in shown.items() if colors(v) - {2, 3, 4, 6, 7}]
    bad += [f"text.objectives: {what} 색으로 적으세요" for code, what in (
        (3, "제목은 노랑(\\u0003)"), (6, "지는 조건은 빨강(\\u0006)"), (7, "이기는 조건은 초록(\\u0007)")) if code not in colors(t["objectives"])]
    return bad


def rules(d: dict, facts: dict) -> list[str]:
    """이 규칙으로 승패가 나고 끝까지 갈 수 있는지."""
    bad, r = [], d["rules"]
    side = lambda s: [u for u, e in d["roster"].items() if e["side"] in ("both", s)]
    ours, foes, stats = side("mine"), side("foe"), fight.table(d["roster"], facts)
    if not 2 <= len(d["roster"]) <= MOST_ROSTER:
        bad.append(f"roster: 2~{MOST_ROSTER}종이어야 합니다")
    if not any(not facts[u].get("support") for u in ours) or not foes:
        bad.append("roster: 우리 편으로 싸울 유닛과 적으로 넣을 유닛이 하나씩은 있어야 합니다")
    bad += [f"roster.{u}: {facts[u]['from']} 에서 변태합니다. 그 유닛도 넣으세요" for u in d["roster"]
            if morphs(facts[u]["from"]) and facts[u]["from"] not in d["roster"]]
    bad += [f"roster.{u}.price: 1 이상이어야 합니다" for u, e in d["roster"].items() if e["price"] < 1]
    bad += [f"roster.{u}.{k}: {low}~{high} 사이여야 합니다" for u, e in d["roster"].items()
            for k, low, high in (("hp", 1, 60000), ("shields", 0, 60000), ("armor", 0, 255), ("damage", 0, 60000)) if k in e and not low <= e[k] <= high]
    shared = collections.defaultdict(set)                # 무기 하나를 두 유닛이 함께 쓰면 피해도 하나다
    for u, e in d["roster"].items():
        for w, (kind, gun) in fight.guns_of(u).items():
            shared[w].add((e.get("damage", gun[f"{kind}_damage"]), u))
    for who in shared.values():
        if len({n for n, _ in who}) > 1:
            bad.append(f"roster: {', '.join(sorted(u for _, u in who))} 는 같은 무기를 써서 피해를 따로 둘 수 없습니다. damage 를 같게 적으세요")
    if any(facts[u].get("flyer") for u in foes) and not any(stats[u]["guns"][1] or facts[u].get("tech") == [19, 23] for u in ours):
        bad.append("roster: 공중 유닛을 적으로 넣을 수 있는데 우리 편에 하늘을 쏘는 유닛이 하나도 없습니다")
    for key, (low, high) in {"make": (20, 900), "ready": (3, 60), "fight": (20, 900), "rest": (2, 60)}.items():
        if not low <= r[key] <= high:
            bad.append(f"rules.{key}: {low}~{high} 사이로 정하세요")
    if not all(1 <= c <= 60 for c in r["cap"]):
        bad.append("rules.cap: 한쪽에 1~60기입니다")
    win, pay = r["win"], r["score"]
    if win["by"] == "lives" and not (pay["fail"] < 0 or pay["nobody"] < 0 or pay["all_clear"] < 0):
        bad.append("rules.score: 목숨으로 겨루는데 목숨이 줄어드는 일이 없습니다. fail 이나 nobody 를 음수로 적으세요")
    if win["by"] == "lives" and pay["nobody_rest"] < 0:
        bad.append("rules.score.nobody_rest: 음수면 모두 같이 0이 되어 이긴 사람이 없을 수 있습니다. 0 이상으로 적고 nobody 로 만든 사람만 깎으세요")
    if win["by"] == "points" and not (pay["clear"] > 0 or pay["per_fail"] > 0):
        bad.append("rules.score: 점수로 겨루는데 점수를 얻는 일이 없습니다. clear 나 per_fail 을 양수로 적으세요")
    if win["by"] == "lives" and win["start"] < 1 or win["turns"] < 1 or win.get("goal", 1) < 1:
        bad.append("rules.win: start, goal, turns 는 1 이상이어야 합니다")
    gains = max(pay["clear"], 0) + max(pay["per_fail"], 0) * (d["people"] - 1)
    top = win["goal"] + gains if win["by"] == "points" else win["start"] + (gains * win["turns"])
    if top > MOST_SCORE:
        bad.append(f"rules: 점수가 {top} 까지 갈 수 있습니다. 1등을 가리는 트리거가 너무 많아지니 {MOST_SCORE} 아래가 되게 goal 이나 score 를 줄이세요")
    for g, v in d["goals"].items():
        if not 20 <= v.get("time", 60) <= 900:
            bad.append(f"goals.{g}.time: 20~900 사이로 정하세요")
    raze = d["goals"].get("raze")
    if raze:
        if raze["unit"] in unit_facts.table() and unit_facts.limits(raze["unit"]):
            bad.append(f"goals.raze.unit: {raze['unit']}: {unit_facts.limits(raze['unit'])[0]}. 다른 건물로 바꾸세요")
        row = fight.by_name().get(raze["unit"])
        # 컴퓨터는 사람의 시야를 받아 경기장을 늘 보고 있다. 보고 있는 땅에는 크립이나 파일런이 정말 있어야 선다
        need = "크립" if row and row["flags"] & 0x20000 else "파일런" if row and row["flags"] & 0x80000 else None
        if need:
            bad.append(f"goals.raze.unit: {raze['unit']} 는 {need}이 있어야 서는 건물이라 경기장에 안 섭니다. Infested Command Center, Power Generator, Protoss Temple, Warp Gate 같은 것으로 바꾸세요")
        if not row or not row["flags"] & 1 or row["ground_weapon"] < 130 or raze["unit"] in {b.split("+")[0] for f in facts.values() for b in [f["from"], *f["needs"]]}:
            bad.append("goals.raze.unit: 스스로 싸우지 않고 공방에도 없는 건물이어야 합니다 (예: Infested Command Center, Power Generator, Protoss Temple)")
        if not 1 <= raze["hp"] <= 60000:
            bad.append("goals.raze.hp: 1~60000 입니다")
        if not any(stats[u]["guns"][0] for u in ours):
            bad.append("goals.raze: 우리 편에 땅을 칠 수 있는 유닛이 있어야 합니다")
    if "reach" in d["goals"] and all(facts[u].get("flyer") for u in ours):
        bad.append("goals.reach: 걸어서 닿아야 하는데 우리 편에 땅 유닛이 없습니다")
    if set(d["goals"]) == {"hold"} and set(d["orders"]) == {"guard"}:
        bad.append("goals, orders: 버티기만 있고 적은 제자리만 지키면 할 일이 없습니다")
    if r["purse"]:
        cheap = lambda us: min(d["roster"][u]["price"] for u in us)
        for k, need in (("mine", cheap(ours)), ("foe", cheap(foes)), ("total", cheap(ours) + cheap(foes))):
            if k in r["purse"] and r["purse"][k] < need:
                bad.append(f"rules.purse.{k}: 가장 싼 유닛도 못 삽니다({need} 이상)")
    for n, b in enumerate(d.get("solo", {}).get("boards", []), 1):
        at = f"solo.boards[{n}]"
        wrong = [u for u in b["foe"] if u not in foes]
        if wrong:
            bad.append(f"{at}.foe: 적으로 못 넣는 유닛입니다: {', '.join(wrong)}. roster 에 있고 side 가 both 나 foe 여야 합니다")
        if not 1 <= sum(b["foe"].values()) <= r["cap"][1]:
            bad.append(f"{at}.foe: 1~{r['cap'][1]}기여야 합니다 (rules.cap)")
        if not 1 <= b["ground"] <= len(d["grounds"]) or b["flip"] not in (0, 1):
            bad.append(f"{at}: ground 는 1~{len(d['grounds'])}, flip 은 0 이나 1 입니다")
        if b["goal"] == "hold" and b["order"] == "guard":
            bad.append(f"{at}: 버티기(hold)인데 적이 제자리만 지킵니다(guard)")
        if b["order"] == "pour" and max(b["foe"].values()) * 5 > d["goals"][b["goal"]].get("time", r["fight"]) and b["goal"] == "kill":
            bad.append(f"{at}: 적이 시계 5마다 종류마다 하나씩 나오는데 시간 안에 다 못 나옵니다. foe 를 줄이거나 시간을 늘리세요")
    if "solo" in d and (not 1 <= len(d["solo"]["boards"]) <= 16 or not 1 <= d["solo"]["lives"] <= 20):
        bad.append("solo: boards 는 1~16판, lives 는 1~20 입니다")
    return bad


def morphs(source: str) -> bool:
    """건물이나 진열대가 아니라 다른 유닛에서 변해 나오는가."""
    row = fight.by_name().get(source)
    return bool(row) and not row["flags"] & 1


def looks(d: dict, facts: dict) -> list[str]:
    bad, sizes, tileset = [], (64, 96, 128, 192, 256), d["map"]["tileset"]
    if tileset not in range(8):
        return ["map.tileset 은 0~7 입니다"]
    if len(d["map"]["size"]) != 2 or any(v not in sizes for v in d["map"]["size"]):
        bad.append("map.size 는 64, 96, 128, 192, 256 가운데서 고르세요")
    brush, flat = set(scmap.terrain_types_table(tileset)), set(scmap.group_terrain_name(tileset).values()) | {ground.VOID}
    shapes = ground.drawing(d, facts)
    for name in dict.fromkeys([d["terrain"]["base"], *d["terrain"].get("order", []), *(s["type"] for s in shapes if not s["rect"])]):
        if name not in brush and not (name == ground.VOID == d["terrain"]["base"]):
            bad.append(f"타일셋 {tileset} 의 붓(isom)에 {name} 지형이 없습니다. 쓸 수 있는 것: {', '.join(sorted(brush))}")
    if d["terrain"]["base"] == ground.VOID and any(not s["rect"] for s in shapes):
        bad.append(f"terrain.base 가 {ground.VOID} 이면 붓(isom)으로 못 그립니다. 모든 way 를 rect 로 하거나 base 를 정하세요")
    for s in shapes:
        if s["rect"] and s["type"] == ground.WALL or s.get("ring"):
            if tileset not in ground.WALLS or not s["rect"]:
                bad.append(f"벽은 way 가 rect 이고 타일셋이 {', '.join(map(str, ground.WALLS))} 일 때만 그릴 수 있습니다")
        elif s["rect"] and s["type"] not in flat:
            bad.append(f"타일셋 {tileset} 의 바닥 타일(rect)에 {s['type']} 이 없습니다. 쓸 수 있는 것: {', '.join(sorted(flat))}")
    bad += [f"{s['shape']} 모양이 없습니다. {', '.join(ground.OUTLINES)} 가운데서 고르세요" for s in shapes if s.get("shape", "oval") not in ground.OUTLINES]
    return list(dict.fromkeys(bad))


def plan(d: dict, facts: dict, units: dict) -> list[str]:
    """자리가 겹치지 않고 맵 안에 있는지."""
    bad, (w, h), hall, r = [], d["map"]["size"], d["hall"], d["rules"]
    if not 1 <= len(d["grounds"]) <= 4:
        return ["grounds: 1~4개입니다"]
    areas = {"hall.box": tuple(hall["box"])}
    for g, gr in enumerate(d["grounds"], 1):
        if len(gr["at"]) < d["people"]:
            return [f"grounds[{g}].at: 사람 수({d['people']})만큼 적으세요"]
        if any(v % 2 for xy in gr["at"] for v in xy) or any(v % 2 for v in gr["size"]):
            bad.append(f"grounds[{g}]: at 과 size 는 짝수여야 합니다. 바닥 그림이 두 칸 한 짝입니다")
        far = math.dist(gr["a"], gr["b"])
        if far < 14:
            bad.append(f"grounds[{g}]: a 와 b 가 {far:.0f}칸입니다. 준비 시간에 싸움이 붙지 않게 14칸 이상 떼세요")
        for side, s in [(k, gr[k]) for k in SIDES] + [(f"back[{i}]", s) for i, s in enumerate(gr.get("back", []), 1)]:
            if not (4 <= s[0] <= gr["size"][0] - 4 and 4 <= s[1] <= gr["size"][1] - 4):
                bad.append(f"grounds[{g}].{side}: 경기장 끝에서 4칸 안쪽이어야 합니다")
        for p in range(1, d["people"] + 1):
            areas[f"grounds[{g}].at[{p}]"] = box_of(d, g, p)

    def apart(boxes: dict, gx: float, gy: float) -> list[str]:
        names, out = list(boxes), []
        for i, a in enumerate(names):
            for c in names[i + 1:]:
                x, y = boxes[a], boxes[c]
                if x[0] - gx < y[2] and y[0] < x[2] + gx and x[1] - gy < y[3] and y[1] < x[3] + gy:
                    out.append(f"{a} 와 {c} 사이는 가로 {gx}칸, 세로 {gy}칸 이상 띄우세요")
        return out
    for a, (l, t, rr, b) in areas.items():
        if l < 0 or t < 0 or rr > w or b > h:
            bad.append(f"{a}: 맵 밖으로 나갑니다")
    bad += apart(areas, 4, 4)
    l, t, rr, b = hall["box"]
    parts = {f"hall.{k}": v for k, v in ground.zones(d, facts).items()}
    bad += [f"{k}: hall.box 밖으로 나갑니다" for k, x in parts.items() if x[0] < l - 1 or x[1] < t - 1 or x[2] > rr + 1 or x[3] > b + 1]
    bad += apart(parts, 2, 1)
    yard = hall["yard"]
    if yard[2] - yard[0] < 2 * hall["pad_width"] + 8 or yard[3] - yard[1] < 5:
        bad.append("hall.yard: 양 끝의 두 칸 말고 가운데 마당이 8칸은 남게, 높이는 5칸 넘게 넓히세요")
    spots = dict(hall["buttons"]) | ({"give_up": hall["give_up"]} if "give_up" in hall else {})
    try:
        shelf = ground.shelf_spots(d, facts)
        spots |= {f"shelf {u}": (x, y) for u, x, y in shelf}
        shop = ground.shop_of(d, facts, units["size"])
        count = len(ground.boxes(d, facts, shop)) + 1
        if count > MOST_PLACES:
            bad.append(f"로케이션이 {count}개입니다. {MOST_PLACES}개까지입니다. grounds 나 people 을 줄이세요")
    except ground.NoRoom as e:
        return bad + [str(e)]
    names = list(spots)
    bad += [f"비콘 {a} 와 {c} 를 4칸 이상 떼세요. 시민이 엉뚱한 것을 밟습니다" for i, a in enumerate(names) for c in names[i + 1:]
            if abs(spots[a][0] - spots[c][0]) < 4 and abs(spots[a][1] - spots[c][1]) < 4]
    bad += [f"비콘 {k}: 시민이 서는 console 에서 3칸 넘게 떼세요" for k, v in spots.items() if k != "give_up" and math.dist(v, hall["console"]) < 3.2]
    body = unit_facts.table()[hall["picker"]]["body"]
    wide = max(0, max(body[0] + body[2], body[1] + body[3]) - 19) / 32          # 시민보다 큰 만큼 비콘을 일찍 밟는다
    for k, v in spots.items():                           # 밟는 순간 사거나 바뀌고 제자리로 돌아오므로, 가는 길에 다른 비콘이 있으면 못 간다
        over = [a for a, s in spots.items() if a != k and "give_up" not in (a, k) and crosses(hall["console"], v, ground.around(s, 3 + wide, 2 + wide))]
        if over:
            bad.append(f"비콘 {k}: console 에서 곧장 걸으면 {', '.join(over)} 를 먼저 밟아 제자리로 돌아옵니다. 자리를 옮기세요")
    if "give_up" in hall and math.dist(hall["seats"], hall["give_up"]) < 5:
        bad.append("hall.give_up: seats 에서 5칸 이상 떼세요")
    most = d["people"] * (sum(r["cap"]) + 1) + sum(len(ground.lookouts(d, p)) for p in range(1, d["people"] + 1)) + sum(r["cap"]) + 150
    if most > MOST_UNITS:
        bad.append(f"한꺼번에 나올 유닛이 {most}기입니다. 게임이 못 만들 수 있으니 {MOST_UNITS}기 아래로 rules.cap, grounds, people 을 줄이거나 watch 를 own 으로 하세요")
    return bad


def crosses(a, b, box) -> bool:
    """a 에서 b 로 곧장 걸으면 네모를 지나는가."""
    return any(box[0] <= a[0] + (b[0] - a[0]) * i / 99 <= box[2] and box[1] <= a[1] + (b[1] - a[1]) * i / 99 <= box[3] for i in range(100))


def flood(grid, spots) -> set:
    """8픽셀 칸으로 걸어서 닿는 곳."""
    seen = {s for s in spots if grid[s[1]][s[0]]}
    todo = collections.deque(seen)
    while todo:
        x, y = todo.popleft()
        for i, j in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= j < len(grid) and 0 <= i < len(grid[0]) and grid[j][i] and (i, j) not in seen:
                seen.add((i, j))
                todo.append((i, j))
    return seen


def nest_trouble(cli, d: dict, grid, g: int, side: str, box: tuple) -> str | None:
    """부술 건물이 이 칸에 안 서거나 길을 막는 까닭. 게임이 보는 것과 같다(OpenBW can_place_building): 짓는 땅, 비콘이나 벽이 없는 칸."""
    l, t, r, b = box
    al, at, ar, ab = box_of(d, g, 1)
    if not (al + 1 <= l and at + 1 <= t and r <= ar - 1 and b <= ab - 1):
        return "경기장 밖으로 나갑니다"
    tiles = scmap.tileset_tiles(cli, d["map"]["tileset"])
    if any(not (p := tiles.get(v)) or not p[2] or p[4] != 0xffff for row in cli.tiles(l, t, r - l, b - t) for v in row):
        return "건물을 못 짓는 땅입니다"
    for s in ground.sides_of(d):                         # 비콘은 세 칸에 두 칸을 차지한다
        x, y = start_spot(d, g, 1, s)
        bl, bt = int(x) - 1, int(y) - 1
        if l < bl + 3 and bl < r and t < bt + 2 and bt < b:
            return "시작 자리의 비콘과 겹칩니다"
    spots = [start_spot(d, g, 1, s) for s in ground.sides_of(d)]
    here = [[grid[y][x] and not (l * 4 <= x < r * 4 and t * 4 <= y < b * 4) for x in range(al * 4, ar * 4)] for y in range(at * 4, ab * 4)]
    cell = lambda s: (int(s[0] * 4) - al * 4, int(s[1] * 4) - at * 4)
    land = flood(here, [cell(start_spot(d, g, 1, SIDES[1 - SIDES.index(side)]))])
    if any(cell(s) not in land for s in spots):
        return "길을 막습니다"
    if not any(0 <= y < len(here) and 0 <= x < len(here[0]) and (x, y) in land for x in range((l - al) * 4 - 1, (r - al) * 4 + 1) for y in range((t - at) * 4 - 1, (b - at) * 4 + 1)):
        return "걸어서 닿을 수 없습니다"
    return None


def nests(cli, d: dict, grid) -> list[str]:
    bad, n = [], len(d["grounds"])
    for g in range(1, n + 1):
        for i, side in enumerate(("b", "a")):
            box = ground.nest_box(d, g, 1, side)
            why = nest_trouble(cli, d, grid, g, side, box)
            if why:
                (ox, oy), foe, w, h = d["grounds"][g - 1]["at"][0], start_spot(d, g, 1, side), box[2] - box[0], box[3] - box[1]
                al, at, ar, ab = box_of(d, g, 1)
                near = sorted(((x + w / 2, y + h / 2) for x in range(al + 1, ar - w) for y in range(at + 1, ab - h)), key=lambda c: math.dist(c, foe))
                fits = [[x - ox, y - oy] for x, y in near if 3 < math.dist((x, y), foe) < 12 and not nest_trouble(cli, d, grid, g, side, (int(x - w / 2), int(y - h / 2), int(x - w / 2) + w, int(y - h / 2) + h))]
                bad.append(f"grounds[{g}].nest[{i + 1}]: {why}. 되는 자리: {', '.join(map(str, fits[:40:8])) or '없음. 경기장을 넓히거나 작은 건물로 바꾸세요'}")
    return bad


def terrain(cli, d: dict, facts: dict, units: dict) -> tuple[list[str], list[str]]:
    """깔린 땅을 걸어 본다. (거절할 것, 알릴 것)"""
    bad, notes, (w, h), hall = [], [], d["map"]["size"], d["hall"]
    grid = scmap.walk_grid(cli, d["map"]["tileset"], 0, 0, w, h)
    cell = lambda s: (int(s[0] * 4), int(s[1] * 4))
    part = lambda b: [row[int(b[0] * 4):int(b[2] * 4)] for row in grid[int(b[1] * 4):int(b[3] * 4)]]
    near = lambda s, r: [(x, y) for y in range(int((s[1] - r) * 4), int((s[1] + r) * 4)) for x in range(int((s[0] - r) * 4), int((s[0] + r) * 4))]
    lands, need = {}, max(d["rules"]["cap"]) * 1.3
    for g, gr in enumerate(d["grounds"], 1):
        at, first = f"grounds[{g}]", part(box_of(d, g, 1))
        bad += [f"{at}.at[{p}]: 베낀 땅이 첫 경기장과 다릅니다" for p in range(2, d["people"] + 1) if part(box_of(d, g, p)) != first]
        spots = {s: start_spot(d, g, 1, s) for s in ground.sides_of(d)}
        land = lands[at] = flood(grid, [cell(spots["a"])])
        for side, s in spots.items():
            free = sum(grid[y][x] for x, y in near(s, 4)) / 16
            if cell(s) not in land:
                bad.append(f"{at}: a 에서 {side} 로 걸어갈 수 없습니다. 막는 marks 를 줄이세요")
            elif free < min(58, need):
                bad.append(f"{at}.{side}: 둘레 8x8칸 가운데 {free:.0f}칸만 걸을 수 있습니다. 부대가 다 나오게 {min(58, need):.0f}칸은 비우세요")
        l, t, r, b = (4 * v for v in box_of(d, g, 1))
        if any(not (l <= x < r and t <= y < b) for x, y in land):
            bad.append(f"{at}: 땅이 경기장 상자 밖으로 이어집니다. size 를 키우거나 물가의 marks 를 안쪽으로 옮기세요")
        size, whole = len(land) / 16, gr["size"][0] * gr["size"][1]
        if size < 200:
            bad.append(f"{at}: 걸을 수 있는 땅이 {size:.0f}칸입니다. 200칸은 있어야 움직일 자리가 나옵니다")
        if size > .85 * whole and not gr["look"].get("marks"):
            notes.append(f"{at}: 무늬도 장애물도 없는 벌판입니다. 일부러 그런 것이 아니면 marks 를 넣으세요")
    if "raze" in d["goals"]:
        bad += nests(cli, d, grid)
    yard, wide = hall["yard"], hall["pad_width"]
    mid = (yard[1] + yard[3]) / 2
    field = flood(grid, [cell(((yard[0] + yard[2]) / 2, mid))])
    for name, x in (("왼쪽(내 편)", yard[0] + wide / 2), ("오른쪽(적)", yard[2] - wide / 2)):
        if cell((x, mid)) not in field:
            bad.append(f"hall.yard: 가운데에서 {name} 칸으로 걸어갈 수 없습니다")
    shop = ground.shop_of(d, facts, units["size"])
    for k in (["shop"] if shop else []) + ["pen_mine", "pen_foe"]:
        l, t, r, b = (int(v * 4) for v in hall[k])
        if any(l <= x < r and t <= y < b for x, y in field):
            bad.append(f"hall.yard 의 땅이 hall.{k} 와 이어져 있습니다. isom 은 가로 12~16칸, 세로 6칸쯤, rect 는 2칸 넘게 떼세요")
    desk = flood(grid, [cell(hall["console"])])
    goals = dict(hall["buttons"]) | {f"shelf {u}": (x, y) for u, x, y in ground.shelf_spots(d, facts)}
    bad += [f"비콘 {k}: console 에서 걸어갈 수 없습니다" for k, v in goals.items() if cell(v) not in desk]
    bench = flood(grid, [cell(hall["seats"])])
    if "give_up" in hall and cell(hall["give_up"]) not in bench:
        bad.append("hall.give_up: seats 에서 걸어갈 수 없습니다")
    islands = {"hall.yard": field, "hall.console": desk, "hall.seats": bench} | lands
    names = list(islands)
    bad += [f"{a} 와 {b} 의 땅이 이어져 있습니다. 더 떼세요" for i, a in enumerate(names) for b in names[i + 1:] if islands[a] & islands[b]]
    for k, cap in zip(("pen_mine", "pen_foe"), d["rules"]["cap"]):
        open_ = sum(map(sum, part(hall[k]))) / 16
        if open_ < cap * 1.2:
            bad.append(f"hall.{k}: 설 자리가 {open_:.0f}칸입니다. 정원의 1.2배({cap * 1.2:.0f}칸)는 있어야 견본이 다 보입니다")
    spots = [cell((b["x"] + b["w"] / 2, b["y"] + b["h"] + .5)) for b in shop]
    if any(not grid[y][x] for x, y in spots):
        bad.append("hall.shop: 건물 아래가 막혀 유닛이 못 나올 수 있습니다. 상자를 넓히거나 바닥을 바꾸세요")
    return bad, notes


def balance(d: dict, facts: dict) -> tuple[list[str], list[str], dict]:
    """혼자 하는 판마다 깰 길이 있는지. 고른 난이도(solo.level)와 다르면 알린다. (거절할 것, 알릴 것, 잰 것)"""
    if "solo" not in d:
        return [], [], {}
    rows, bad, notes = fight.measure(d, facts), [], []
    pct, (low, high), names = lambda v: f"{100 * v:.0f}%", form.LEVELS[d["solo"]["level"]], d["text"]["names"]
    for row, b in zip(rows, d["solo"]["boards"]):
        at = f"solo.boards[{row['board']}] ({b['name']})"
        if row["best"] < .34:
            bad.append(f"{at}: 가장 나은 부대로도 {pct(row['best'])} 만 이깁니다. 못 깨는 판입니다. purse 를 올리거나 foe 를 줄이세요")
        elif not low <= row["share"] <= high:
            notes.append(f"{at}: 이기는 부대가 {pct(row['share'])} 라 {d['solo']['level']}({pct(low)}~{pct(high)}) 보다 "
                         + ("어렵습니다. 맞추려면 purse 를 올리세요" if row["share"] < low else "쉽습니다. 맞추려면 purse 를 내리세요"))
        if row["blind"] > .7:
            notes.append(f"{at}: 아무거나 뽑아 어택땅만 해도 {pct(row['blind'])} 이깁니다")
    always = [names[u] for u in rows[0]["single"] if all(x["single"].get(u, 0) >= .5 for x in rows)]
    if always and len(rows) > 2:
        notes.append(f"solo: {', '.join(always)} 하나만 뽑아도 모든 판을 이깁니다. 다른 답을 찾게 하려면 못 이기는 판을 넣거나 값을 올리세요")
    used = {u for x in rows for a in x["winners"] for u in a}
    idle = [names[u] for u, e in d["roster"].items() if u not in used and e["side"] != "foe"]
    if idle:
        notes.append(f"roster: 혼자 하는 판에서 이기는 부대에 한 번도 안 드는 유닛: {', '.join(idle)}")
    return bad, notes, {"rows": rows}


def errands(d: dict, facts: dict) -> float:
    """진열대에서 가장 싼 유닛으로 양쪽을 다 채울 때 시민이 오가는 시간(시계). 하나 살 때마다 제자리에서 다시 걷는다. 시민(속도 4)은 시계 1에 2칸쯤 간다."""
    spots, r, out = {u: (x, y) for u, x, y in ground.shelf_spots(d, facts)}, d["rules"], 0
    for side, cap in zip(("mine", "foe"), r["cap"]):
        sold = [u for u in spots if d["roster"][u]["side"] in ("both", side)]
        if sold:
            u = min(sold, key=lambda u: d["roster"][u]["price"])
            cash = (r["purse"] or {}).get(side, (r["purse"] or {}).get("total", 10 ** 6))
            out += min(math.ceil(cap / facts[u].get("brood", 1)), cash // d["roster"][u]["price"]) * (math.dist(d["hall"]["console"], spots[u]) * 2 / unit_facts.pace(d["hall"]["picker"]) + .5)
    return out


def flow(d: dict, facts: dict) -> tuple[list[str], dict]:
    """한 판의 길이. 알리기만 한다."""
    party, notes = {n: fight.party(d, n) for n in range(2, d["people"] + 1)}, []
    slow = [n for n, (_, _, stale) in party.items() if stale > .5]
    if slow:
        notes.append(f"{slow[0]}명 넘게 하면 절반 넘는 판이 정한 차례(turns)를 다 써서 끝납니다. 끝까지 가려내려면 turns 를 올리거나 목숨·목표를 줄이세요")
    walk = errands(d, facts)
    if walk > .75 * d["rules"]["make"]:
        notes.append(f"진열대에서 다 사려면 시계로 {walk:.0f} 쯤 걸리는데 rules.make 가 {d['rules']['make']} 입니다. 시간을 늘리거나, 여러 번 사는 싼 유닛을 console 가까이 두세요")
    solo = fight.turn_minutes(d) * len(d["solo"]["boards"]) * 1.2 if "solo" in d else 0
    return notes, {"solo_minutes": solo, "party": party}


def copied(d: dict, others: dict[str, dict]) -> list[str]:
    """예시를 조금 고친 설계인지. 글, 판, 경기장, 명단과 수치를 저마다 견준다."""
    bad = []
    lines = lambda x: set(x["text"]["messages"].values()) | set(x["text"]["briefing"]) | {x["text"]["objectives"]}
    boards = lambda x: [tuple(sorted(b["foe"].items())) for b in x.get("solo", {}).get("boards", [])]
    drawn = lambda x: {(tuple(g["size"]), g["look"]["shape"], tuple(tuple(m["at"]) for m in g["look"].get("marks", []))) for g in x["grounds"]}
    turned = lambda s: {(z, k, tuple((sx * x, sy * y) for x, y in m)) for z, k, m in s for sx in (1, -1) for sy in (1, -1)}
    numbers = lambda x: {(u, e["price"]) for u, e in x["roster"].items()}
    rule = lambda x: {(k, str(v)) for k, v in x["rules"].items()} | {("goals", *x["goals"]), ("orders", *x["orders"])}
    spots = lambda x: {(k, str(x["hall"].get(k))) for k in ("shop", "yard", "pen_mine", "pen_foe", "console", "seats", "supply")}
    for name, x in others.items():
        for what, a, b, most in (("글", lines(d), lines(x), .3), ("solo.boards", set(boards(d)), set(boards(x)), .3), ("roster 의 유닛과 값", numbers(d), numbers(x), .6),
                                 ("rules, goals, orders", rule(d), rule(x), .7), ("hall 의 자리", spots(d), spots(x), .5)):
            if len(a & b) > most * max(1, len(a)):
                bad.append(f"{what}: {len(a)}개 가운데 {len(a & b)}개가 {name} 과 똑같습니다. 이 맵의 컨셉에 맞게 새로 정하세요")
        if drawn(d) & turned(drawn(x)):
            bad.append(f"grounds 가운데 {name} 과 모양이 같은 것이 있습니다(뒤집은 것도 같은 것으로 봅니다)")
    return [b + " 사용자가 일부러 비슷하게 해 달라고 했으면 그 말을 bend.similar 에 적으세요" for b in bad]
