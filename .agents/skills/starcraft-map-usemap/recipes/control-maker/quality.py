"""최소 품질 검사. 어긋난 것을 한꺼번에, 설계의 어느 칸을 고칠지까지 돌려준다. 기준의 근거는 NOTES.md 에 있다."""
from __future__ import annotations

import collections
import math
import re
import string

import fight
import ground
from ground import SIDES, arena, box_of, scmap, start_spot

MOST_PEOPLE, MOST_ROSTER, MOST_UNITS, MOST_PLACES = 6, 20, 1500, 254
LONGEST_LINE = 46
BEST, SHARE, BLIND, SINGLE = .7, (.08, .75), .6, .3          # 판마다: 가장 나은 부대, 이기는 부대의 비율, 아무거나, 한 종류만
RUN = (.45, .98)                                             # 잘하는 사람이 혼자 끝까지 갈 확률
LAZY = .2                                                    # 아무거나 뽑아 어택땅으로 끝까지 갈 확률
SOLO_MINUTES, PARTY_MINUTES, STALE = (10, 60), (5, 75), .4

COMMON = {"lives", "cap", "make", "fight", "ready", "max_turns", "boards"}
MESSAGES = {
    "your_turn": set(), "their_turn": {"color"}, "solo_rule": set(), "solo_board": {"n", "name", "foe", "purse"},
    "foe_fixed": set(), "not_foe": set(), "full": set(), "not_ready": set(), "cleared_mine": set(), "cleared_foe": set(),
    "ground": {"name"}, "flip0": set(), "flip1": set(), "late": set(), "late_solo": set(), "late_other": {"color"}, "ready": set(),
    "clear": set(), "wiped": set(), "time_up": set(), "gave_up": set(), "solo_fail": set(), "solo_clear": set(), "kept": set(),
    "lost_life": set(), "own_trap": set(), "nobody": set(), "out": set(), "win": set(), "lose": set(), "tie": set(),
    "solo_win": set(), "solo_lose": set()}
LABELS = ("civilian", "start_spot", "button", "to_mine", "to_foe", "start", "clear_mine", "clear_foe", "ground", "flip", "give_up", "supply")
SHAPE = {
    "concept": str, "choices": list, "people": int, "map": {"size": list, "tileset": int},
    "terrain": {"base": str}, "grounds": list, "roster": dict, "solo": {"boards": list},
    "hall": {"box": list, "floor": str, "shop": list, "yard": list, "pen_mine": list, "pen_foe": list, "supply": list,
             "console": list, "seats": list, "give_up": list, "buttons": {b: list for b in ground.BUTTONS}},
    "rules": {k: int for k in ("lives", "cap", "make", "ready", "fight", "rest", "max_turns")},
    "text": {"title": str, "description": str, "objectives": str, "briefing": list, "board": str, "colors": list,
             "forces": {"people": str, "computer": str}, "names": dict, "labels": {k: str for k in LABELS},
             "messages": {k: str for k in MESSAGES}}}
MAY = {"": {"decor"}, "terrain": {"order", "under", "shapes"}, "hall": {"shop_floor", "pen_floor", "mine_floor", "foe_floor", "pad_width"}}
GROUND = {"name": str, "size": list, "at": list, "a": list, "b": list, "look": {"shape": str, "floor": str}}
BOARD = {"name": str, "foe": dict, "purse": int, "ground": int}


def shape(d: dict) -> list[str]:
    """칸이 다 있고 꼴이 맞는지."""
    bad = []

    def walk(at, want, got, may=()):
        if isinstance(want, dict):
            if not isinstance(got, dict):
                bad.append(f"{at}: 묶음({{ }})이어야 합니다")
                return
            for k, v in want.items():
                if k not in got:
                    bad.append(f"{at + '.' if at else ''}{k}: 빠졌습니다")
                else:
                    walk(f"{at + '.' if at else ''}{k}", v, got[k], MAY.get(f"{at + '.' if at else ''}{k}", ()))
            bad.extend(f"{at + '.' if at else ''}{k}: 모르는 칸입니다" for k in got if k not in want and k not in may)
        elif not isinstance(got, want) or isinstance(got, bool):
            bad.append(f"{at}: {want.__name__} 이어야 합니다")

    walk("", SHAPE, d, MAY[""])
    if bad:
        return bad
    for n, g in enumerate(d["grounds"], 1):
        walk(f"grounds[{n}]", GROUND, {k: ({x: y for x, y in v.items() if x != "marks"} if k == "look" else v) for k, v in g.items()})
    for n, b in enumerate(d["solo"]["boards"], 1):
        walk(f"solo.boards[{n}]", BOARD, b, {"flip"})
    hall = d["hall"]
    for k, size in (("box", 4), ("shop", 4), ("yard", 4), ("pen_mine", 4), ("pen_foe", 4), ("supply", 4), ("console", 2), ("seats", 2), ("give_up", 2)):
        if len(hall[k]) != size:
            bad.append(f"hall.{k}: 숫자 {size}개여야 합니다")
    return bad


def texts(d: dict) -> list[str]:
    bad, t = [], d["text"]
    for u in d["roster"]:
        if u not in t["names"]:
            bad.append(f"text.names: {u} 의 이름이 없습니다")
    if len(t["colors"]) != d["people"]:
        bad.append(f"text.colors: 사람 수({d['people']})만큼 적으세요")

    def walk(at, v, allowed=COMMON):
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{at}.{k}", x, COMMON | MESSAGES[k] if at == "text.messages" else COMMON)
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
    walk("text", t)
    if bad:
        return bad
    # 색: README 의 표에 있는 코드만 쓰고, 목표와 알림은 색으로 갈리게
    colors = lambda v: {ord(c) for c in v if ord(c) < 32 and c != "\n"}
    shown = {"text.objectives": t["objectives"]} | {f"text.messages.{k}": v for k, v in t["messages"].items()}
    bad += [f"{at}: 색은 \\u0002 기본, \\u0003 노랑, \\u0004 흰색, \\u0006 빨강, \\u0007 초록만 씁니다"
            for at, v in shown.items() if colors(v) - {2, 3, 4, 6, 7}]
    bad += [f"text.objectives: {what} 색으로 적으세요" for code, what in (
        (3, "제목은 노랑(\\u0003)"), (6, "지는 조건은 빨강(\\u0006)"), (7, "이기는 조건은 초록(\\u0007)")) if code not in colors(t["objectives"])]
    plain = [at for at, v in shown.items() if not colors(v) & {3, 6, 7} and len(colors(v)) < 2]
    if plain:
        bad.append(f"색으로 띄운 낱말이 없는 글이 {len(plain)}개입니다: {', '.join(plain[:6])}. 눈에 먼저 들어올 낱말 하나를 칠하세요")
    return bad


def roster(d: dict, units: dict) -> list[str]:
    bad, facts, r = [], units["units"], d["rules"]
    unknown = [u for u in d["roster"] if u not in facts]
    if unknown:
        return [f"roster: 쓸 수 없는 유닛입니다: {', '.join(unknown)}. units.json 의 이름을 쓰세요"]
    if not 6 <= len(d["roster"]) <= MOST_ROSTER:
        bad.append(f"roster: 6~{MOST_ROSTER}종이어야 합니다. 적으면 판이 다 비슷해집니다")
    bad += [f"roster.{u}: 값은 1 이상의 정수여야 합니다" for u, p in d["roster"].items() if not isinstance(p, int) or p < 1]
    bad += [f"roster: {u} 은(는) {facts[u]['from']} 에서 변태합니다. 그 유닛도 넣으세요".replace("은(는) ", "")
            for u in d["roster"] if facts[u]["from"] in facts and facts[u]["from"] not in d["roster"]]
    foes = [u for u in d["roster"] if facts[u]["foe"]]
    if len(foes) < 4:
        bad.append("roster: 적으로 넣을 수 있는 유닛이 4종은 있어야 합니다")
    stats = fight.table({u: facts[u] for u in d["roster"]})
    if any(facts[u].get("flyer") for u in foes) and sum(bool(stats[u]["guns"][1]) for u in d["roster"]) < 2:
        bad.append("roster: 공중 유닛을 적으로 넣을 수 있는데 하늘을 쏘는 유닛이 2종이 안 됩니다")
    for key, (low, high) in {"lives": (1, 9), "cap": (8, 40), "make": (45, 360), "ready": (5, 30), "fight": (45, 300), "rest": (3, 15),
                             "max_turns": (6, 60)}.items():
        if not low <= r[key] <= high:
            bad.append(f"rules.{key}: {low}~{high} 사이로 정하세요")
    for n, b in enumerate(d["solo"]["boards"], 1):
        at = f"solo.boards[{n}]"
        wrong = [u for u in b["foe"] if u not in foes]
        if wrong:
            bad.append(f"{at}.foe: 적으로 못 넣는 유닛입니다: {', '.join(wrong)}. roster 에 있고 units.json 의 foe 가 true 여야 합니다")
        if not 1 <= sum(b["foe"].values()) <= r["cap"]:
            bad.append(f"{at}.foe: 1~{r['cap']}기여야 합니다 (rules.cap)")
        if not 1 <= b["ground"] <= len(d["grounds"]):
            bad.append(f"{at}.ground: 1~{len(d['grounds'])} 입니다")
        if b.get("flip", 0) not in (0, 1):
            bad.append(f"{at}.flip: 0 이나 1 입니다")
    if len(d["solo"]["boards"]) < 6:
        bad.append("solo.boards: 6판 이상 적으세요")
    kinds = {tuple(sorted(b["foe"])) for b in d["solo"]["boards"]}
    if len(kinds) < len(d["solo"]["boards"]) * .7:
        bad.append("solo.boards: 적의 구성이 같은 판이 많습니다. 열 판에 일곱 판은 구성이 달라야 합니다")
    return bad


def looks(d: dict) -> list[str]:
    bad, sizes = [], (64, 96, 128, 192, 256)
    if d["map"]["tileset"] not in range(8):
        return ["map.tileset 은 0~7 입니다"]
    if any(v not in sizes for v in d["map"]["size"]):
        bad.append("map.size 는 64, 96, 128, 192, 256 가운데서 고르세요")
    known = set(scmap.terrain_types_table(d["map"]["tileset"]))
    bad += [f"map.tileset {d['map']['tileset']} 에 {t} 지형이 없습니다. 쓸 수 있는 것: {', '.join(sorted(known))}"
            for t in ground.used_types(d) if t not in known]
    shapes = [g["look"]["shape"] for g in d["grounds"]] + [m.get("shape", "oval") for g in d["grounds"] for m in g["look"].get("marks", [])]
    return bad + [f"{s} 모양이 없습니다. {', '.join(ground.OUTLINES)} 가운데서 고르세요" for s in shapes if s not in ground.OUTLINES]


def plan(d: dict, units: dict) -> list[str]:
    """자리가 겹치지 않고 맵 안에 있는지."""
    bad, (w, h), hall = [], d["map"]["size"], d["hall"]
    if not 2 <= d["people"] <= MOST_PEOPLE:
        return [f"people: 2~{MOST_PEOPLE} 입니다"]
    if not 1 <= len(d["grounds"]) <= 3:
        return ["grounds: 1~3개입니다"]
    areas = {"hall.box": tuple(hall["box"])}
    for g, gr in enumerate(d["grounds"], 1):
        if len(gr["at"]) < d["people"]:
            return [f"grounds[{g}].at: 사람 수({d['people']})만큼 적으세요"]
        if any(v % 2 for xy in gr["at"] for v in xy) or any(v % 2 for v in gr["size"]):
            bad.append(f"grounds[{g}]: at 과 size 는 짝수여야 합니다. 바닥 그림이 두 칸 한 짝입니다")
        if gr["size"][0] < 28 or gr["size"][1] < 20:
            bad.append(f"grounds[{g}].size: 28x20 이상이어야 컨트롤할 자리가 있습니다")
        far = math.dist(gr["a"], gr["b"])
        if far < 18:
            bad.append(f"grounds[{g}]: a 와 b 가 {far:.0f}칸입니다. 준비 시간에 싸움이 붙지 않게 18칸 이상 떼세요")
        for side in SIDES:
            if not (6 <= gr[side][0] <= gr["size"][0] - 6 and 5 <= gr[side][1] <= gr["size"][1] - 5):
                bad.append(f"grounds[{g}].{side}: 경기장 끝에서 가로 6칸, 세로 5칸 안쪽이어야 합니다")
        for p in range(1, d["people"] + 1):
            areas[f"grounds[{g}].at[{p}]"] = box_of(d, g, p)
    names = list(areas)
    for i, a in enumerate(names):
        l, t, r, b = areas[a]
        if l < 0 or t < 0 or r > w or b > h:
            bad.append(f"{a}: 맵 밖으로 나갑니다")
        for c in names[i + 1:]:
            x = areas[c]
            if l - 4 < x[2] and x[0] < r + 4 and t - 4 < x[3] and x[1] < b + 4:
                bad.append(f"{a} 와 {c} 사이는 4칸 이상 띄우세요")
    l, t, r, b = hall["box"]
    parts = {k: tuple(hall[k]) for k in ("shop", "yard", "pen_mine", "pen_foe", "supply")}
    spots = [hall["console"], *hall["buttons"].values()]
    parts["buttons"] = (min(s[0] for s in spots) - 2, min(s[1] for s in spots) - 1, max(s[0] for s in spots) + 2, max(s[1] for s in spots) + 1)
    spots = [hall["seats"], hall["give_up"]]
    parts["seats"] = (min(s[0] for s in spots) - 2, min(s[1] for s in spots) - 1, max(s[0] for s in spots) + 2, max(s[1] for s in spots) + 1)
    names = list(parts)
    for i, a in enumerate(names):
        x = parts[a]
        if x[0] < l or x[1] < t or x[2] > r or x[3] > b:
            bad.append(f"hall.{a}: hall.box 밖으로 나갑니다")
        for c in names[i + 1:]:
            y = parts[c]
            if x[0] - 3 < y[2] and y[0] < x[2] + 3 and x[1] - 2 < y[3] and y[1] < x[3] + 2:
                bad.append(f"hall.{a} 와 hall.{c} 사이는 가로 3칸, 세로 2칸 이상 띄우세요")
    yard = hall["yard"]
    if yard[2] - yard[0] < 2 * hall.get("pad_width", 5) + 10 or yard[3] - yard[1] < 6:
        bad.append("hall.yard: 가운데 마당이 10칸은 남게 넓히세요. 양 끝 5칸씩은 내 편 칸과 적 칸입니다")
    near = [(a, c) for i, a in enumerate(hall["buttons"]) for c in list(hall["buttons"])[i + 1:]
            if abs(hall["buttons"][a][0] - hall["buttons"][c][0]) < 4 and abs(hall["buttons"][a][1] - hall["buttons"][c][1]) < 4]
    bad += [f"hall.buttons.{a} 와 {c} 를 4칸 이상 떼세요. 시민이 엉뚱한 것을 밟습니다" for a, c in near]
    bad += [f"hall.buttons.{k}: 시민이 서는 console 에서 4칸 이상 떼세요" for k, v in hall["buttons"].items() if math.dist(v, hall["console"]) < 4]
    if math.dist(hall["seats"], hall["give_up"]) < 5:
        bad.append("hall.give_up: seats 에서 5칸 이상 떼세요")
    try:
        shop = ground.shop_of(d, units)
        mid = lambda b: (b["x"] + b["w"] / 2, b["y"] + b["h"] / 2)
        pylons = [mid(b) for b in shop if b["unit"] == "Protoss Pylon"]
        dark = [b["unit"] for b in shop if b["unit"].startswith("Protoss") and not any(
            abs(mid(b)[0] - x) <= 6 and abs(mid(b)[1] - y) <= 4 for x, y in pylons)]
        if dark:
            bad.append(f"hall.shop: {', '.join(dark)} 에 파일런 전기가 안 닿습니다. ground.shop_of 의 배치를 확인하세요")
        count = len(ground.boxes(d, shop))
        if count > MOST_PLACES:
            bad.append(f"로케이션이 {count}개입니다. {MOST_PLACES}개까지입니다. grounds 를 줄이세요")
    except ground.NoRoom as e:
        bad.append(str(e))
    most = d["people"] * (2 * d["rules"]["cap"] + len(ground.lookouts(d)) + 1) + 120
    if most > MOST_UNITS:
        bad.append(f"한꺼번에 나올 유닛이 {most}기입니다. 게임이 못 만들 수 있으니 {MOST_UNITS}기 아래로 rules.cap 이나 grounds 를 줄이세요")
    return bad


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


def terrain(cli, d: dict, units: dict) -> list[str]:
    """깔린 땅을 걸어 본다."""
    bad, (w, h), hall = [], d["map"]["size"], d["hall"]
    grid = scmap.walk_grid(cli, d["map"]["tileset"], 0, 0, w, h)
    cell = lambda s: (int(s[0] * 4), int(s[1] * 4))
    part = lambda b: [row[int(b[0] * 4):int(b[2] * 4)] for row in grid[int(b[1] * 4):int(b[3] * 4)]]
    near = lambda s, r: [(x, y) for y in range(int((s[1] - r) * 4), int((s[1] + r) * 4)) for x in range(int((s[0] - r) * 4), int((s[0] + r) * 4))]
    lands = {}
    for g, gr in enumerate(d["grounds"], 1):
        at, first = f"grounds[{g}]", part(box_of(d, g, 1))
        bad += [f"{at}.at[{p}]: 베낀 땅이 첫 경기장과 다릅니다" for p in range(2, d["people"] + 1) if part(box_of(d, g, p)) != first]
        spots = [start_spot(d, g, 1, s) for s in SIDES]
        for side, s in zip(SIDES, spots):
            free = sum(grid[y][x] for x, y in near(s, 4)) / 1024
            if free < .9:
                bad.append(f"{at}.{side}: 둘레 8x8칸의 {100 * free:.0f}% 만 걸을 수 있습니다. 90% 는 비워야 부대가 다 나옵니다. 자리를 옮기거나 장애물을 떼세요")
        land = flood(grid, [cell(spots[0])])
        lands[at] = land
        if cell(spots[1]) not in land:
            bad.append(f"{at}: a 에서 b 로 걸어갈 수 없습니다. 막는 marks 를 줄이세요")
        l, t, r, b = (4 * v for v in box_of(d, g, 1))
        if any(not (l <= x < r and t <= y < b) for x, y in land):
            bad.append(f"{at}: 땅이 경기장 상자 밖으로 이어집니다. size 를 키우거나 물가의 marks 를 안쪽으로 옮기세요")
        size = len(land) / 16
        if size < 380:
            bad.append(f"{at}: 걸을 수 있는 땅이 {size:.0f}칸입니다. 380칸은 있어야 치고 빠질 자리가 나옵니다")
        plain = sum(bool(v) for row in first for v in row) / (len(first) * len(first[0]))
        if plain > .85:
            bad.append(f"{at}: 상자의 {100 * plain:.0f}% 가 그냥 땅입니다. 모양이나 장애물을 넣어 싸울 자리를 고르게 하세요")
    yard = hall["yard"]
    mid = (yard[1] + yard[3]) / 2
    field = flood(grid, [cell(((yard[0] + yard[2]) / 2, mid))])
    wide = hall.get("pad_width", 5)
    for name, x in (("왼쪽(내 편)", yard[0] + wide / 2), ("오른쪽(적)", yard[2] - wide / 2)):
        if cell((x, mid)) not in field:
            bad.append(f"hall.yard: 가운데에서 {name} 칸으로 걸어갈 수 없습니다")
    desk = flood(grid, [cell(hall["console"])])
    bad += [f"hall.buttons.{k}: console 에서 걸어갈 수 없습니다" for k, v in hall["buttons"].items() if cell(v) not in desk]
    bench = flood(grid, [cell(hall["seats"])])
    if cell(hall["give_up"]) not in bench:
        bad.append("hall.give_up: seats 에서 걸어갈 수 없습니다")
    for k in ("shop", "pen_mine", "pen_foe"):
        l, t, r, b = (int(v * 4) for v in hall[k])
        if any(l <= x < r and t <= y < b for x, y in field):
            bad.append(f"hall.yard 의 땅이 hall.{k} 와 이어져 있습니다. 가로 12~16칸, 세로 6칸쯤 떼세요")
    zones = {"hall.yard": field, "hall.console": desk, "hall.seats": bench} | lands
    names = list(zones)
    bad += [f"{a} 와 {b} 의 땅이 이어져 있습니다. 더 떼세요" for i, a in enumerate(names) for b in names[i + 1:] if zones[a] & zones[b]]
    for k in ("pen_mine", "pen_foe"):
        open_ = sum(map(sum, part(hall[k]))) / 16
        if open_ < d["rules"]["cap"] * 1.2:
            bad.append(f"hall.{k}: 설 자리가 {open_:.0f}칸입니다. rules.cap 의 1.2배({d['rules']['cap'] * 1.2:.0f}칸)는 있어야 견본이 다 보입니다")
    spots = [cell((b["x"] + b["w"] / 2, b["y"] + b["h"] + .5)) for b in ground.shop_of(d, units)]
    if sum(not grid[y][x] for x, y in spots) > 0:
        bad.append("hall.shop: 건물 아래가 막혀 유닛이 못 나올 수 있습니다. 상자를 넓히거나 바닥을 바꾸세요")
    return bad


def balance(d: dict, units: dict) -> tuple[list[str], dict]:
    rows, bad = fight.measure(d, units), []
    boards, r = d["solo"]["boards"], d["rules"]
    pct = lambda v: f"{100 * v:.0f}%"
    for row, b in zip(rows, boards):
        at = f"solo.boards[{row['board']}] ({b['name']})"
        if row["best"] < BEST:
            bad.append(f"{at}: 가장 나은 부대로도 {pct(row['best'])} 만 이깁니다. purse 를 올리거나 foe 를 줄이세요")
        elif not SHARE[0] <= row["share"] <= SHARE[1]:
            bad.append(f"{at}: 짤 수 있는 부대의 {pct(row['share'])} 가 이깁니다. {pct(SHARE[0])}~{pct(SHARE[1])} 여야 고르는 맛이 있습니다. "
                       + ("purse 를 올리세요" if row["share"] < SHARE[0] else "purse 를 내리세요"))
        if row["blind"] > BLIND:
            bad.append(f"{at}: 아무거나 뽑아 어택땅만 해도 {pct(row['blind'])} 이깁니다. purse 를 내리거나 foe 를 섞으세요")
    skill = [.8 * x["best"] + .2 * x["share"] for x in rows]
    run, lazy = fight.clear_chance(skill, r["lives"]), fight.clear_chance([x["blind"] for x in rows], r["lives"])
    names = d["text"]["names"]
    single = {u: fight.clear_chance([x["single"].get(u, 0) for x in rows], r["lives"]) for u in rows[0]["single"]}
    if not RUN[0] <= run <= RUN[1]:
        bad.append(f"solo: 잘하는 사람이 {len(rows)}판을 다 깰 확률이 {pct(run)} 입니다. {pct(RUN[0])}~{pct(RUN[1])} 여야 합니다. purse 나 rules.lives 를 고치세요")
    if lazy > LAZY:
        bad.append(f"solo: 아무거나 뽑아 어택땅만 해도 {pct(lazy)} 는 끝까지 갑니다. {pct(LAZY)} 아래로 purse 를 줄이세요")
    bad += [f"solo: {names[u]} 만 뽑아도 {pct(v)} 는 끝까지 갑니다. 이 유닛이 못 이기는 판을 넣거나 roster 의 값을 올리세요" for u, v in single.items() if v > SINGLE]
    used = {u for x in rows for a in x["winners"] for u in a}
    bad += [f"roster.{u}: 어느 판에서도 이기는 부대에 안 들어갑니다. 값을 내리거나 빼세요" for u in d["roster"] if u not in used]
    return bad, {"rows": rows, "run": run, "lazy": lazy, "single": max(single.values(), default=0)}


def flow(d: dict, rows: list[dict]) -> tuple[list[str], dict]:
    """한 판이 너무 짧거나 길지 않은지."""
    bad, turn = [], fight.turn_minutes(d)
    solo = turn * len(rows) * 1.3
    if not SOLO_MINUTES[0] <= solo <= SOLO_MINUTES[1]:
        bad.append(f"혼자 하면 {solo:.0f}분쯤입니다. {SOLO_MINUTES[0]}~{SOLO_MINUTES[1]}분이 되게 boards 수나 rules.make 를 고치세요")
    party = {n: fight.party(d, n) for n in range(2, d["people"] + 1)}
    for n, (turns, minutes, stale) in party.items():
        if not PARTY_MINUTES[0] <= minutes <= PARTY_MINUTES[1]:
            bad.append(f"{n}명이면 {minutes:.0f}분쯤입니다. {PARTY_MINUTES[0]}~{PARTY_MINUTES[1]}분이 되게 rules.lives 나 rules.make 를 고치세요")
        if stale > STALE:
            bad.append(f"{n}명이면 {100 * stale:.0f}% 는 차례를 다 써서 끝납니다. rules.max_turns 를 올리거나 rules.lives 를 줄이세요")
    return bad, {"solo_minutes": solo, "party": party}


def copied(d: dict, others: dict[str, dict]) -> list[str]:
    """예시를 조금 고친 설계인지."""
    bad = []
    lines = lambda x: {v.strip() for k, v in x["text"]["messages"].items()} | set(x["text"]["briefing"]) | {x["text"]["objectives"]}
    boards = lambda x: [tuple(sorted(b["foe"].items())) for b in x["solo"]["boards"]]
    drawn = lambda x: {(tuple(g["size"]), g["look"]["shape"], tuple(tuple(m["at"]) for m in g["look"].get("marks", []))) for g in x["grounds"]}
    turned = lambda s: {(z, k, tuple((sx * x, sy * y) for x, y in m)) for z, k, m in s for sx in (1, -1) for sy in (1, -1)}
    for name, x in others.items():
        same = lines(d) & lines(x)
        if len(same) > .3 * len(lines(d)):
            bad.append(f"글 {len(same)}개가 {name} 과 똑같습니다. 이 맵의 컨셉에 맞게 새로 쓰세요")
        same = [b for b in boards(d) if b in boards(x)]
        if len(same) > .3 * len(boards(d)):
            bad.append(f"solo.boards 의 {len(same)}판이 {name} 과 똑같습니다")
        if drawn(d) & turned(drawn(x)):
            bad.append(f"grounds 가운데 {name} 과 모양이 같은 것이 있습니다(뒤집은 것도 같은 것으로 봅니다)")
        if all(d["hall"][k] == x["hall"][k] for k in ("shop", "yard", "console")):
            bad.append(f"hall 의 자리가 {name} 과 똑같습니다")
    return bad
