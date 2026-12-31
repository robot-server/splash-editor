"""설계가 최소 품질에 닿는지 잰다. 어긋나면 무엇이 왜 안 되는지와 고칠 칸을 돌려준다.

기준값의 근거는 NOTES.md 의 '최소 품질' 절에 있다.
"""
from __future__ import annotations

import difflib
import os
import re
import string
from collections import Counter, deque

import engine
import fight
import layout
import turns
from layout import ARENA, BEACON, FOE, LOBBY, MINE, pad, scmap
import spawn_spots

KEYS = {"concept", "choices", "people", "map", "terrain", "decor", "arena", "lobby", "line", "marker", "stages", "chances",
        "seconds", "sounds", "theme", "units"}
OPTIONAL = {"decor", "units", "sounds"}
STAGE = {"n", "title", "mine", "foe", "tip"}
MESSAGES = {                                    # 글 칸과 채워 넣을 수 있는 값
    "welcome": set(), "place": {"place"}, "stage": STAGE, "turn": STAGE, "next": set(), "go": set(), "win": set(), "win_other": {"color"},
    "wiped": set(), "timeout": set(), "hand_over": set(), "lose_other": {"color"}, "left": {"left"}, "last": {"left"}, "gone": set(), "victory": set(), "defeat": set()}
COMMON = {"total", "chances", "people", "line", "ready", "fight"}
BEACONS = ("Terran Beacon", "Zerg Beacon", "Protoss Beacon")
SOUNDS = ("stage", "win", "lose", "victory", "defeat")
SECONDS = {"line": (10, 60), "ready": (4, 15), "fight": (90, 240), "rest": (3, 10), "ending": (5, 20)}     # 시계의 숫자
STAY = 2                                        # unit-stats 의 ai_human_idle: 시키지 않으면 제자리에 서 있다 (크리터는 166)
LONGEST_LINE = 45
# 칸마다 꼭 있어야 하는 것과 있어도 되는 것. 뜻과 단위는 NOTES.md 의 '설계 파일 형식' 에 있다
FORMS = {
    "map": ("size tileset", ""),
    "terrain": ("base path pad", "pad_size order under shapes links"),
    "arena": ("box mine foe look", ""),
    "arena.look": ("shape floor", "rim rim_width marks"),
    "arena.look.marks[]": ("type at size", "shape once"),
    "lobby": ("box spots beacon", "shape floor marks beacon_unit"),
    "lobby.marks[]": ("type at size", "shape"),
    "stages[]": ("title tip mine foes", "fight"),
    "seconds": (" ".join(SECONDS), ""),
    "sounds": ("", " ".join(SOUNDS)),
    "units": ("fighters", ""),
    "units.fighters{}": ("", "tech upgrade speed foe_speed reach body energy support stealth detector flyer cpu once hangar becomes"),
}
STATS = {"hp", "shields", "armor", "damage", "weapon", "cooldown", "range"}

STAGES, CHANCES, MOST = (8, 40), (1, 15), 30    # 판 수, 기회, 한 부대의 가장 많은 수
NEED = (.12, .6)                                # 필요한 손놀림의 폭. 이보다 낮으면 어택땅으로 깨지고, 높으면 고수만 깬다
OPENING, OPENING_NEED = 2, .35                  # 첫 판들은 이보다 쉬워야 한다
STEP = .22                                      # 잇단 두 판의 차이. 넘으면 갑자기 어려워지거나 맥이 빠진다
PLAIN, ABLE = .35, .75                          # 어느 판이든 어택땅은 이 비율 아래로, 손놀림 .8 은 이 비율 위로 깬다
PEOPLE = (("잘함", .8), ("웬만큼", .6), ("서툴게", .3), ("어택땅만", 0))
STEADY, CLEAR_STEADY, CLUMSY, CLEAR_CLUMSY, CLEAR_PLAIN = .6, (.5, .97), .3, .3, .01      # 끝까지 가는 비율
MINUTES = (5, 40)
WAIT_MEAN = 200                                 # 꽉 찼을 때 다음 차례까지 기다리는 평균 초
ROOMY = 3                                       # 제한 시간은 모의에서 걸린 초의 이만큼은 되어야 한다. 숨어서 끄는 것만 막고, 싸우는 사람은 쫓기지 않는다
FIELD, FULL_FIELD, APART = (24, 18), 3400, (18, 40)     # 경기장 네모의 최소 긴 쪽과 짧은 쪽, 가장 큰 넓이, 두 자리의 거리
MOST_ONE_FLOOR = .80
ROOM_AREA, PAD_AREA = 40, 40                    # 대기실의 최소 넓이, 차례 칸의 최대 넓이 (타일)


# --- 맵을 만들기 전에 보는 것 ---

def cells(v, path: str):
    """FORMS 의 자리 하나에 드는 (이름, 값) 들. arena.look.marks[] 는 무늬마다 하나씩 나온다."""
    head, _, rest = path.partition(".")
    name = head.rstrip("[]{}")
    if name not in v:
        return
    v = v[name]
    items = ([(f"{name}[{i}]", x) for i, x in enumerate(v, 1)] if head.endswith("[]")
             else [(f"{name}.{k}", x) for k, x in v.items()] if head.endswith("{}") else [(name, v)])
    for label, x in items:
        if rest:
            yield from ((f"{label}.{a}", b) for a, b in cells(x, rest))
        else:
            yield label, x


def forms(d: dict) -> list[str]:
    """칸 이름이 맞는지. 번호는 1부터 센다."""
    bad = []
    for path, (need, may) in FORMS.items():
        for label, v in cells(d, path):
            if not isinstance(v, dict):
                bad.append(f"{label}: {{…}} 꼴이어야 합니다")
                continue
            bad += [f"{label}.{k} 칸이 없습니다" for k in need.split() if k not in v]
            for k in set(v) - set(need.split()) - set(may.split()):
                bad.append(f"{label}.{k}: " + (
                    "이 골격은 유닛 능력치를 바꾸지 않습니다. 능력치는 맵 전체에서 유닛 종류마다 하나뿐이라 판마다 다르게 할 수 없습니다. "
                    "세기는 stages 의 수로 맞추세요" if k in STATS else "모르는 칸입니다. 철자를 보세요"))
    return bad


def shape(d: dict) -> list[str]:
    """빠진 항목과 원본의 핵심에서 벗어난 항목."""
    bad = [f"설계에 {k} 칸이 없습니다. NOTES.md 의 '새 맵을 설계하는 순서' 를 보세요" for k in sorted(KEYS - OPTIONAL - set(d))]
    bad += [f"모르는 항목 {k}: 이 놀이의 규칙에 없는 것입니다. 규칙을 더하려면 --extra-triggers 로 얹으세요" for k in sorted(set(d) - KEYS)]
    bad = bad or forms(d)
    if bad:
        return bad
    people, n = d["people"], len(d["stages"])
    if people not in range(1, layout.MOST_PEOPLE + 1):
        return [f"people 은 1~{layout.MOST_PEOPLE} 입니다. P7 은 적이면서 진행을 맡는 컴퓨터입니다"]
    for key, items in (("line", d["line"]), ("lobby.spots", d["lobby"]["spots"])):
        if len(items) != people:
            bad.append(f"{key} 는 사람 수만큼({people}개) 적어야 합니다. 지금 {len(items)}개")
    if len(d["choices"]) < 2:
        bad.append("choices 에 플레이어가 계속 하는 고민을 두 가지 이상 적어 주세요")
    bad += [f"seconds.{k} 는 시계 숫자로 {lo}~{hi} 안이어야 합니다. 지금 {d['seconds'][k]}"
            for k, (lo, hi) in SECONDS.items() if not lo <= d["seconds"][k] <= hi]
    lo, hi = SECONDS["fight"]
    bad += [f"stages[{i}].fight 는 {lo}~{hi} 안이어야 합니다" for i, s in enumerate(d["stages"], 1) if not lo <= s.get("fight", lo) <= hi]
    if not STAGES[0] <= n <= STAGES[1]:
        bad.append(f"stages 는 {STAGES[0]}~{STAGES[1]}개여야 합니다. 지금 {n}개")
    if n < 2 * people:
        bad.append(f"stages 가 {n}개면 {people}명일 때 두 번씩도 못 합니다. {2 * people}개 이상으로 늘리거나 people 을 줄이세요")
    if not CHANCES[0] <= d["chances"] <= CHANCES[1]:
        bad.append(f"chances 는 {CHANCES[0]}~{CHANCES[1]} 입니다")
    return bad


def stages(d: dict, units: dict) -> list[str]:
    """판마다 줄 수 있는 부대인지, 판끼리 겹치지 않는지."""
    fighters, names, bad, stats = units["fighters"], d["theme"].get("names", {}), [], fight.tables(units)
    for i, s in enumerate(d["stages"], 1):
        known = True
        for side in ("mine", "foes"):
            if not s[side]:
                bad.append(f"stages[{i}].{side}: 부대가 없습니다")
                known = False
            for u, n in s[side].items():
                if u not in fighters:
                    known = False
                    bad.append(f"stages[{i}].{side} 의 {u}: " + units["blocked"].get(
                        u, "units.json 에 없습니다. " + (f"혹시 {close[0]} 인가요? " if (close := difflib.get_close_matches(u, fighters, 1)) else "")
                        + "없는 유닛을 쓰려면 설계의 units.fighters 에 그 유닛의 사실을 한 줄 적으세요"))
                elif u not in names:
                    bad.append(f"theme.names 에 {u} 의 이름을 적어 주세요")
                else:                            # 시즈 모드는 탱크 이름을 그대로 쓰지만 아콘은 제 이름이 있어야 한다
                    bad += [f"theme.names 에 {b} 의 이름도 적어 주세요. {u} 둘이 합쳐지면 나옵니다" for b in fighters[u].get("becomes", [])
                            if b.split(" (")[0] != u.split(" (")[0] and b not in names]
                if type(n) is not int or n < 1:
                    known = False
                    bad.append(f"stages[{i}].{side} 의 {u}: 수는 1 이상의 정수여야 합니다")
            if known and sum(s[side].values()) > MOST:
                bad.append(f"stages[{i}].{side}: {MOST}마리를 넘으면 나오는 자리에 다 서지 못합니다")
        if not known:
            continue
        fact = lambda u: fighters[u]
        useless = [u for u in s["foes"] if (fact(u).get("cpu") is False or fact(u).get("support")) and not fact(u).get("detector")]
        if useless:
            bad.append(f"stages[{i}].foes 의 {', '.join(useless)}: 컴퓨터가 제대로 못 쓰는 유닛입니다. 다른 유닛으로 바꾸세요")
        for side, other in (("mine", "foes"), ("foes", "mine")):
            army, foes = s[side], s[other]
            killers = [u for u in army if not fact(u).get("support")]
            if not killers:
                bad.append(f"stages[{i}].{side}: 상대를 잡을 수 있는 유닛이 없습니다")
                continue
            if any(fact(u).get("stealth") for u in foes) and not any(fact(u).get("detector") for u in army):
                bad.append(f"stages[{i}]: {other} 에 숨는 유닛이 있는데 {side} 에 볼 유닛이 없습니다. Protoss Observer 나 Zerg Overlord 를 넣으세요")
            for air in {bool(fact(u).get("flyer")) for u in foes if not fact(u).get("support")}:
                if not any(stats[side == "foes"][u]["guns"][air] or u in ("Protoss High Templar", "Zerg Lurker") and not air for u in killers):
                    bad.append(f"stages[{i}].{side}: 상대의 {'공중' if air else '지상'} 유닛을 때릴 수 없습니다")
    kinds = [(frozenset(s["mine"]), frozenset(s["foes"])) for s in d["stages"]]
    for i, (a, b) in enumerate(zip(kinds, kinds[1:]), 1):
        if a[0] == b[0]:
            bad.append(f"stages[{i}] 와 [{i + 1}] 이 같은 유닛을 줍니다. 판이 바뀔 때마다 손을 다르게 써야 합니다. 차례를 바꾸거나 유닛을 바꾸세요")
    for pair, n in Counter(kinds).items():
        if n > 1:
            bad.append(f"{' + '.join(sorted(pair[0]))} 대 {' + '.join(sorted(pair[1]))} 판이 {n}번 있습니다(stages {[i for i, k in enumerate(kinds, 1) if k == pair]}). 받는 유닛과 적의 종류가 똑같은 판은 하나만 두세요")
    fresh = len({a for a, _ in kinds})
    if fresh < .6 * len(kinds):
        bad.append(f"{len(kinds)}판에 받는 부대의 종류가 {fresh}가지뿐입니다. {-(-6 * len(kinds) // 10)}가지 이상으로 늘리세요")
    return list(dict.fromkeys(bad))


def texts(d: dict) -> list[str]:
    bad, theme = [], d["theme"]
    need = {"title", "description", "forces", "objectives", "briefing", "board", "colors", "names", "marker", "beacon", "messages"}
    bad += [f"theme.{k} 칸이 없습니다" for k in sorted(need - set(theme))]
    if bad:
        return bad
    bad += [f"theme.{k}: 쓰이지 않는 글입니다" for k in sorted(set(theme) - need)]
    bad += [f"theme.messages.{k} 칸이 없습니다" for k in sorted(set(MESSAGES) - set(theme["messages"]))]
    bad += [f"theme.messages.{k}: 쓰이지 않는 글입니다" for k in sorted(set(theme["messages"]) - set(MESSAGES))]
    bad += [f"theme.forces.{k} 칸이 없습니다" for k in ("people", "computer") if k not in theme["forces"]]
    if len(theme["colors"]) < d["people"]:
        bad.append("theme.colors 에 사람 수만큼 색 이름을 적어 주세요")
    if not {"\x06", "\x07"} <= set(theme["objectives"]):
        bad.append("theme.objectives: 이기는 조건은 초록(\\u0007), 지는 조건은 빨강(\\u0006)으로 띄우세요. 제목은 노랑, 숫자는 흰색입니다")
    allowed = {f"theme.messages.{k}": COMMON | v for k, v in MESSAGES.items()}

    def walk(path, v):
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{path}.{k}", x)
        elif isinstance(v, list):
            for k, x in enumerate(v, 1):
                walk(f"{path}[{k}]", x)
        else:
            if not v.strip():
                bad.append(f"{path}: 빈 글입니다")
            if re.search(r"[을이은와과으]\([를가는과와로]\)", v):
                bad.append(f"{path}: '을(를)' 같은 표기가 있습니다. 조사가 필요 없게 고쳐 쓰세요")
            if set(re.findall(r"[\x00-\x1f]", v)) - set("\n\x02\x03\x04\x06\x07"):
                bad.append(f"{path}: 색 코드는 \\u0002(기본) \\u0003(노랑) \\u0004(흰색) \\u0006(빨강) \\u0007(초록) 만 씁니다")
            if not path.startswith("stages"):
                try:
                    fields = {f for _, f, _, _ in string.Formatter().parse(v) if f is not None}
                except ValueError:
                    fields = {v}
                for f in fields - allowed.get(path, COMMON):
                    bad.append(f"{path}: {{{f}}} 는 이 칸에 채워 넣을 수 없는 값입니다")
            for line in v.split("\n"):
                if len(re.sub(r"[\x00-\x1f]", "", line)) > LONGEST_LINE and not path.startswith(("theme.description", "theme.briefing")):
                    bad.append(f"{path}: 한 줄이 {LONGEST_LINE}자를 넘습니다. 줄을 나누세요")
    walk("theme", theme)
    walk("stages", [{k: s[k] for k in ("title", "tip")} for s in d["stages"]])
    if not bad and all(u in theme["names"] for s in d["stages"] for u in [*s["mine"], *s["foes"]]):     # 유닛 이름과 수를 채워 넣은 뒤의 길이
        script = engine.Script(d, {"fighters": {u: {} for s in d["stages"] for u in [*s["mine"], *s["foes"]]}})
        for i, s in enumerate(d["stages"], 1):
            words = script.fill | {"n": i, "title": s["title"], "tip": s["tip"], "mine": script.army_text(s["mine"]), "foe": script.army_text(s["foes"])}
            for key in ("stage", "turn"):
                lines = theme["messages"][key].format(**words).split("\n")
                bad += [f"theme.messages.{key}: {i}판에서 '{x[:20]}…' 줄이 {LONGEST_LINE}자를 넘습니다. 이름을 줄이거나 줄을 나누세요"
                        for x in lines if len(re.sub(r"[\x00-\x1f]", "", x)) > LONGEST_LINE]
    return bad


def looks(d: dict) -> list[str]:
    """그릴 수 있는 설계인지: 맵 크기, 지형 이름, 모양 이름."""
    bad, (w, h), look = [], d["map"]["size"], d["arena"]["look"]
    if w not in (64, 96, 128, 192, 256) or h not in (64, 96, 128, 192, 256):
        bad.append("map.size 는 64, 96, 128, 192, 256 가운데서 고르세요")
    drawn = [("arena.look.shape", look["shape"]), ("lobby.shape", d["lobby"].get("shape", "round"))]
    drawn += [(f"arena.look.marks[{i}].shape", m.get("shape", "oval")) for i, m in enumerate(look.get("marks", []), 1)]
    drawn += [(f"lobby.marks[{i}].shape", m.get("shape", "oval")) for i, m in enumerate(d["lobby"].get("marks", []), 1)]
    drawn += [(f"terrain.shapes[{n}].outline", s["outline"]) for n, s in enumerate(d["terrain"].get("shapes", []), 1)]
    bad += [f"{at}: {s} 모양이 없습니다. {', '.join(layout.OUTLINES)} 가운데서 고르세요" for at, s in drawn if s not in layout.OUTLINES]
    if d["map"]["tileset"] not in range(8):
        return bad + ["map.tileset 은 0~7 입니다"]
    known = known_terrain(d["map"]["tileset"])
    return bad + [f"map.tileset {d['map']['tileset']} 에 {t} 지형이 없습니다. 쓸 수 있는 것: {', '.join(sorted(known))}"
                  for t in layout.used_types(d) if known and t not in known]


def unfit(row: dict) -> list[str]:
    """줄 서는 유닛으로 못 쓰는 까닭들."""
    return [why for wrong, why in (
        (row["ai_human_idle"] != STAY, "가만히 두면 돌아다니거나 제자리에 없습니다"), (row["flyer"], "납니다"), (row["spellcaster"], "마법을 씁니다"),
        (row["permanent_cloak"], "안 보입니다"), (not row["staredit_group"] & 8, "걷는 유닛이 아닙니다"),
        (row["ground_weapon"] < 130 or row["air_weapon"] < 130 or row["subunit1"] != 228, "무기가 있습니다")) if wrong]


def plan(d: dict) -> list[str]:
    """구도: 겹치거나 맵 밖으로 나간 것, 줄 서는 유닛."""
    bad, (w, h), m = [], d["map"]["size"], d["marker"]
    row = next((r for r in fight.raw_table().values() if r["name"] == m), None)
    if any(m in s[side] for s in d["stages"] for side in ("mine", "foes")):
        bad.append(f"marker 의 {m} 이 판에도 나옵니다. 다른 유닛을 고르세요")
    if row is None:
        bad.append(f"marker 의 {m}: 그런 유닛이 없습니다")
    elif why := unfit(row):
        bad.append(f"marker 의 {m}: {', '.join(why)}. 줄 서는 유닛은 싸우지 않고 가만히 서 있어야 합니다. Terran Civilian 을 쓰세요")
    if d["lobby"].get("beacon_unit", "Terran Beacon") not in BEACONS:
        bad.append(f"lobby.beacon_unit 은 {', '.join(BEACONS)} 가운데서 고르세요")
    boxes = layout.boxes(d)
    for name, (l, t, r, b) in boxes.items():
        if not (0 <= l < r <= w and 0 <= t < b <= h):
            bad.append(f"{layout.label(name)} 이 맵 밖으로 나갑니다: {l:g},{t:g} - {r:g},{b:g}")
    solid = [ARENA, LOBBY] + [pad(k) for k in range(1, d["people"] + 1)]
    for i, a in enumerate(solid):
        for c in solid[i + 1:]:
            if over(boxes[a], boxes[c]):
                bad.append(f"{layout.label(a)} 와 {layout.label(c)} 가 겹칩니다"
                           + (f". 경기장은 네모 밖 {layout.RING}칸까지 비워 둡니다" if a == ARENA else ""))
    room = boxes[LOBBY]
    for k, (x, y) in enumerate([d["lobby"]["beacon"], *d["lobby"]["spots"]]):
        if not (room[0] + 1 <= x <= room[2] - 1 and room[1] + 1 <= y <= room[3] - 1):
            bad.append(f"lobby.{f'spots[{k}]' if k else 'beacon'} 이 lobby.box 밖이나 끝에 있습니다")
        elif k and boxes[BEACON][0] - 1 <= x <= boxes[BEACON][2] + 1 and boxes[BEACON][1] - 1 <= y <= boxes[BEACON][3] + 1:
            bad.append(f"lobby.spots[{k}] 가 비콘 위입니다. 시작하자마자 줄을 섭니다")
    far = [((x - d["lobby"]["beacon"][0]) ** 2 + (y - d["lobby"]["beacon"][1]) ** 2) ** .5 for x, y in d["lobby"]["spots"]]
    if max(far) - min(far) > 3:
        bad.append(f"lobby.spots 에서 비콘까지가 {min(far):.0f}~{max(far):.0f}칸으로 다릅니다. 먼저 올라간 차례대로 서므로 3칸 안으로 맞추세요")
    l, t, r, b = d["arena"]["box"]
    long, short = max(r - l, b - t), min(r - l, b - t)
    if long < FIELD[0] or short < FIELD[1]:
        bad.append(f"arena.box 가 {FIELD[0]}x{FIELD[1]}칸보다 작습니다. 손을 쓸 자리가 없습니다")
    if long * short > FULL_FIELD:
        bad.append(f"arena.box 가 {long * short:g}칸입니다. {FULL_FIELD}칸을 넘으면 도망만 다닐 수 있고 구경하기도 어렵습니다")
    (mx, my), (fx, fy) = d["arena"]["mine"], d["arena"]["foe"]
    gap = ((mx - fx) ** 2 + (my - fy) ** 2) ** .5
    if not APART[0] <= gap <= APART[1]:
        bad.append(f"arena.mine 과 arena.foe 가 {gap:.0f}칸 떨어져 있습니다. {APART[0]}~{APART[1]}칸으로 맞추세요")
    return bad


def known_terrain(tileset: int) -> set[str]:
    return {v for v in scmap.group_terrain_name(tileset).values() if v}


def over(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def balance(d: dict, units: dict, games: int = 16) -> tuple[list[str], dict]:
    """판마다 필요한 손놀림이 좁은 폭 안에서 고르게 오르는지와, 기회 안에 끝까지 갈 확률."""
    rows, bad = fight.measure(d, units, games), []
    near = lambda v, *edges: any(abs(v - e) < .06 for e in edges)
    for r in rows:                               # 판 수가 적으면 크게 흔들린다. 기준 가까이면 늘려 다시 잰다
        if near(r["need"], *NEED) or r["stage"] <= OPENING and near(r["need"], OPENING_NEED) or near(r["wins"][0][1], PLAIN) or near(r["wins"][-1][1], ABLE):
            r |= fight.measure(d, units, 3 * games, [r["stage"]])[0]
    for r in rows:
        i, s, ask = r["stage"], d["stages"][r["stage"] - 1], f"fight.py --stage {r['stage']} --tune 이 알맞은 수를 알려 줍니다"
        plain, able = r["wins"][0][1], r["wins"][-1][1]
        if r["need"] < NEED[0] or plain > PLAIN:
            bad.append(f"stages[{i}]: 너무 쉽습니다. 어택땅만 해도 {100 * plain:.0f}%, 필요한 손놀림 {r['need']:.2f}(기준 {NEED[0]} 이상). foes 를 늘리거나 mine 을 줄이세요. {ask}")
        elif r["need"] > NEED[1] or able < ABLE:
            bad.append(f"stages[{i}]: 너무 어렵습니다. 잘해도 {100 * able:.0f}%, 필요한 손놀림 {r['need']:.2f}(기준 {NEED[1]} 이하). foes 를 줄이거나 mine 을 늘리세요. {ask}")
        elif i <= OPENING and r["need"] > OPENING_NEED:
            bad.append(f"stages[{i}]: 첫 판들은 더 쉬워야 합니다. 필요한 손놀림 {r['need']:.2f}(기준 {OPENING_NEED} 이하). {ask}")
        cap = s.get("fight", d["seconds"]["fight"]) * scmap.GAME_TIME_UNIT
        if ROOMY * r["seconds"] > cap and able >= ABLE:
            bad.append(f"stages[{i}]: 싸움이 시계 숫자로 평균 {r['seconds'] / scmap.GAME_TIME_UNIT:.0f} 인데 제한이 {cap / scmap.GAME_TIME_UNIT:.0f} 입니다. "
                       f"사람은 모의보다 느리므로 {ROOMY}배는 되어야 합니다. seconds.fight 나 stages[{i}].fight 를 늘리거나 foes 를 줄이세요")
    for a, b in zip(rows, rows[1:]):
        if abs(b["need"] - a["need"]) > STEP:
            bad.append(f"stages[{a['stage']}] 와 [{b['stage']}] 의 필요한 손놀림이 {a['need']:.2f} 에서 {b['need']:.2f} 로 뜁니다(기준 {STEP} 이하). 차례를 바꾸거나 수를 다시 맞추세요")
    half = len(rows) // 2
    mean = lambda part: sum(r["need"] for r in part) / max(1, len(part))
    if len(rows) >= STAGES[0] and mean(rows[half:]) <= mean(rows[:half]):
        bad.append(f"뒤쪽 판이 앞쪽보다 쉽습니다(필요한 손놀림 평균 {mean(rows[:half]):.2f} → {mean(rows[half:]):.2f}). 쉬운 판을 앞으로 옮기세요")
    clear = {hand: fight.chance(rows, d["chances"], hand) for _, hand in PEOPLE}
    lo, hi = CLEAR_STEADY
    if not bad:                                  # 판마다의 어긋남을 고치면 이 값도 달라진다
        if clear[STEADY] < lo:
            bad.append(f"웬만큼 손을 써도 {100 * clear[STEADY]:.0f}% 만 끝까지 갑니다(기준 {100 * lo:.0f}%). chances 를 늘리세요")
        if clear[STEADY] > hi:
            bad.append(f"웬만큼만 해도 {100 * clear[STEADY]:.0f}% 가 끝까지 갑니다(기준 {100 * hi:.0f}%). chances 를 줄이세요")
        if clear[CLUMSY] > CLEAR_CLUMSY:
            bad.append(f"서툴러도 {100 * clear[CLUMSY]:.0f}% 가 끝까지 갑니다(기준 {100 * CLEAR_CLUMSY:.0f}%). chances 를 줄이세요")
        if clear[0] > CLEAR_PLAIN:
            bad.append(f"어택땅만 해도 {100 * clear[0]:.0f}% 가 끝까지 갑니다. chances 를 줄이거나 foes 를 늘리세요")
    return bad, {"stages": rows, "clear": clear}


def flow(d: dict, units: dict, table: list[dict], extra: str = "", games: int = 3) -> tuple[list[str], dict]:
    """1명부터 끝까지 돌려 차례가 막히지 않고, 기다리는 시간이 길지 않은지."""
    rows, bad, people = turns.parse(engine.Script(d, units).text(extra)), [], d["people"]
    odds = [fight.win_at(r, STEADY) for r in table]
    seconds, report = [r["seconds"] for r in table], {"minutes": {}, "wait": {}, "turn": 0., "turns": {}}
    for case in turns.CASES:
        for p in range(1, people + 1) if case in ("보통", "줄 안 섬") else {1, 2, people}:
            if p > people:
                continue
            played = [turns.play(rows, d, case, p, g, odds, seconds) for g in range(games)]
            for g in played:
                if not g.present <= set(g.result) or g.problems:
                    bad.append(f"{p}명 '{case}' 에서 차례가 막히거나 어긋납니다: {(g.problems or ['끝나지 않음'])[0]}")
                    break
            if case == "보통":
                waits = [w for g in played for w in g.waits()] or [0]
                report["minutes"][p] = sum(g.minutes for g in played) / games
                report["wait"][p] = sum(waits) / len(waits)
    # 끝까지 다 깼을 때의 길이. 중간에 지면 이보다 짧다
    whole = turns.play(rows, d, "보통", people, 0, [1] * len(odds), seconds)
    report["whole"] = whole.minutes
    each = [t["to"] - t["from"] for t in whole.turns if "to" in t]
    report["turn"] = sum(each) / len(each)
    sec = d["seconds"]
    longest = max(s.get("fight", sec["fight"]) for s in d["stages"])
    report["worst"] = longest * turns.SECOND
    if report["wait"][people] > WAIT_MEAN:
        bad.append(f"{people}명이면 다음 차례까지 평균 {report['wait'][people]:.0f}초를 기다립니다(기준 {WAIT_MEAN}초). 오래 걸리는 판의 수를 줄이거나 people 을 줄이세요")
    if not MINUTES[0] <= report["whole"] <= MINUTES[1]:
        bad.append(f"끝까지 깨면 약 {report['whole']:.0f}분입니다. stages 를 더하거나 빼서 {MINUTES[0]}~{MINUTES[1]}분으로 맞추세요")
    return bad, report


# --- 만든 맵을 다시 읽어 설계와 견주는 것 ---

def sections(cli) -> dict[bytes, bytes]:
    """맵의 CHK 를 이름 → 바이트로. 같은 이름이 여럿이면 마지막 것."""
    path, out, at = cli.path + ".read.chk", {}, 0
    try:
        cli.run("chk", cli.path, path)
        with open(path, "rb") as f:
            raw = f.read()
    finally:
        if os.path.exists(path):
            os.unlink(path)
    while at + 8 <= len(raw):
        size = int.from_bytes(raw[at + 4:at + 8], "little")
        out[raw[at:at + 4]] = raw[at + 8:at + 8 + size]
        at += 8 + size
    return out


def original(row: dict) -> tuple:
    """UNIx 에 적히는 차례의 원래 값: 체력, 방패, 방어력, 생산 시간, 미네랄, 가스."""
    return row["hp"] * 256, row["shields"], row["armor"], row["build_time"], row["minerals"], row["gas"]


def named(cli, raw: bytes, names: dict[str, str]) -> list[str]:
    """지은 이름이 게임에 나오고 능력치와 무기 피해는 원래 그대로인지. raw 는 UNIx.

    게임은 "기본값 사용" 이 켜진 유닛을 이름까지 통째로 건너뛴다. 끄면 맵에 적힌 능력치와 무기 피해를 쓴다.
    """
    bad, stats, at, columns = [], fight.raw_table(), 228, []
    for size in (4, 2, 1, 2, 2, 2):
        columns.append([int.from_bytes(raw[at + i * size:at + (i + 1) * size], "little") for i in range(228)])
        at += 228 * size
    at += 228 * 2                                # 이름의 문자열 번호
    word = lambda i: int.from_bytes(raw[at + i * 2:at + i * 2 + 2], "little")
    ids = {r["name"]: int(n) for n, r in stats.items()}
    for unit, name in names.items():
        i = ids[unit]
        if raw[i]:
            bad.append(f"{unit}: 기본값 사용이 켜져 있어 게임에 '{name}' 대신 원래 이름이 나옵니다")
        elif tuple(c[i] for c in columns) != original(stats[str(i)]):
            bad.append(f"{unit}: 능력치가 원래 값과 다릅니다")
        shown = re.search(r"표시 이름\s*: (.*) \[맵 이름\]", cli.run("unitdef", "get", cli.path, str(i)))
        if not shown or shown[1] != name:
            bad.append(f"{unit}: 맵에 적힌 이름이 '{name}' 이 아닙니다")
    named_ids = {ids[u] for u in names}
    bad += [f"{stats[str(i)]['name']}: 이름을 안 지었는데 기본값이 꺼져 있습니다" for i in range(228) if raw[i] != 1 and i not in named_ids]
    for r in stats.values():
        for kind in ("ground", "air"):
            w = r[f"{kind}_weapon"]
            if w < 130 and (word(w), word(130 + w)) != (r[f"{kind}_damage"], r[f"{kind}_bonus"]):
                bad.append(f"{r['name']}: 무기 {w} 의 피해가 {word(w)}(+{word(130 + w)}) 로 적혀 있습니다. 원래는 {r[f'{kind}_damage']}(+{r[f'{kind}_bonus']})")
    return bad


def readback(cli, d: dict, units: dict, tables: dict, own: list[str], names: dict[str, str]) -> list[str]:
    """저장된 맵에 설계의 값이 그대로 들어 있는지. 어긋나면 설계가 아니라 골격이나 도구의 잘못이다.

    own 은 골격이 만든 트리거 글들. 사용자가 얹은 트리거는 그 뒤에 있어 여기서 안 본다.
    """
    bad = []
    plain = lambda t: [x.strip() for x in re.sub(r"\b(en|dis)abled\b", r"\1able", t.replace("\r", "")).split(scmap.TRIGGER_SEP.strip()) if x.strip()]
    saved = cli.trigger_text()
    mine, theirs = plain(scmap.TRIGGER_SEP.join(own)), plain(saved)
    wrong = [(x, y) for x, y in zip(mine, theirs) if x != y]
    if wrong or len(mine) > len(theirs):
        bad.append(f"트리거 {len(wrong) + max(0, len(mine) - len(theirs))}개가 보낸 것과 다르게 저장됐습니다. 첫째: {wrong[:1]}")
    # 판마다의 부대: 설계의 숫자와 맵의 숫자를 바로 견준다
    every = turns.parse(saved)
    where = lambda row: next((int(a[3]) for n, a in row["when"] if n == "Deaths" and a[1] == engine.HOST_VARS["stage"]), None)
    got = {(where(row), a[3]): {} for row in every for n, a in row["do"] if n == "Create Unit" and a[3] in (MINE, FOE)}
    for row in every:
        for n, a in row["do"]:
            if n == "Create Unit" and a[3] in (MINE, FOE):
                got[where(row), a[3]][a[1]] = int(a[2])
    for i, s in enumerate(d["stages"], 1):
        if (got.get((i, MINE)), got.get((i, FOE))) != (s["mine"], s["foes"]):
            bad.append(f"맵의 {i}판 부대가 stages 와 다릅니다: {got.get((i, MINE))} 대 {got.get((i, FOE))}")
    roam = {r["name"].split(" (")[0] for r in fight.raw_table().values() if "Critter" in r["name"]}
    bad += [f"사람에게 {u} 유닛을 줍니다. 크리터는 저 혼자 돌아다닙니다" for u in sorted(
        {a[1] for row in every if min(row["owners"], default=8) <= d["people"] for n, a in row["do"] if n == "Create Unit" and a[1].split(" (")[0] in roam})]
    found = {m[5]: tuple(map(int, m.groups()[:4])) for m in re.finditer(
        r"^\s*\d+\s+\((\d+), (\d+)\) - \((\d+), (\d+)\)\s+\([^)]*\)\s+(.+?)\s*$", cli.run("location", "list", cli.path), re.M)}
    bad += [f"로케이션 {name} 의 자리가 설계와 다릅니다: {found.get(name)}" for name, box in layout.boxes(d).items()
            if found.get(name) != tuple(round(v * 32) for v in box)]
    raw = sections(cli)
    bad += [f"{k.decode()} 표가 설계의 유닛과 다릅니다" for k, v in tables.items() if raw.get(k) != v]
    return bad + named(cli, raw[b"UNIx"], names)


# --- 지형을 깔고 나서 보는 것 ---

def flood(grid, start) -> dict:
    """start 에서 걸어서 갈 수 있는 칸과 거리(걸음 수, 미니타일)."""
    if not (0 <= start[1] < len(grid) and 0 <= start[0] < len(grid[0]) and grid[start[1]][start[0]]):
        return {}
    dist, todo = {start: 0}, deque([start])
    while todo:
        x, y = todo.popleft()
        for at in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if at not in dist and 0 <= at[1] < len(grid) and 0 <= at[0] < len(grid[0]) and grid[at[1]][at[0]]:
                dist[at] = dist[x, y] + 1
                todo.append(at)
    return dist


def terrain(cli, d: dict, units: dict) -> list[str]:
    bad, (w, h) = [], d["map"]["size"]
    grid = scmap.walk_grid(cli, d["map"]["tileset"], 0, 0, w, h)
    cell = lambda spot: (int(spot[0] * 4), int(spot[1] * 4))
    bodies = {v["name"]: v["body"] for v in fight.raw_table().values()}
    stands = lambda u, x, y: any(spawn_spots.stands(grid, bodies[u], round(x * 32) + i, round(y * 32) + j) for i in (0, -8, 8, -16, 16) for j in (0, -8, 8, -16, 16))
    owner = {}

    def claim(name, spot, box=None):
        """이 자리와 이어진 땅. 다른 곳과 이어져 있으면 안 되고, box 밖으로 나가도 안 된다."""
        name = layout.label(name)
        land = flood(grid, cell(spot))
        if not land:
            bad.append(f"{'사람 부대 자리(arena.mine)' if spot is a['mine'] else name}: 가운데가 걸을 수 없는 지형입니다" + (". terrain.pad_size 를 [4, 2] 로 키워 보세요" if "line[" in name else ""))
        for other in {owner[c] for c in land if c in owner} - {name}:
            bad.append(f"{name} 이 {other} 와 걸어서 이어집니다. 사이에 못 걷는 지형을 두세요")
        owner.update(dict.fromkeys(land, name))
        if box and any(not (box[0] <= x / 4 < box[2] and box[1] <= y / 4 < box[3]) for x, y in land):
            bad.append(f"{name}: 걸을 수 있는 땅이 네모 밖으로 나갑니다. 네모를 키우거나 땅을 줄이거나 옆과 더 띄우세요")
        return land

    boxes, a = layout.boxes(d), d["arena"]
    land = claim(ARENA, a["mine"], boxes[ARENA])
    if land:
        l, t, r, b = a["box"]
        if cell(a["foe"]) not in land:
            bad.append("arena.mine 에서 arena.foe 로 걸어갈 수 없습니다. arena.look.marks 의 장애물을 치우세요")
        if len(land) / 16 < .5 * (r - l) * (b - t):
            bad.append(f"경기장에서 걸을 수 있는 땅이 네모의 {100 * len(land) / 16 / ((r - l) * (b - t)):.0f}% 뿐입니다. arena.look.marks 의 못 걷는 지형을 줄이세요")
        for side, spot in (("mine", a["mine"]), ("foes", a["foe"])):
            x, y = cell(spot)
            open_ = sum((x + i, y + j) in land for i in range(-18, 18) for j in range(-18, 18))
            if open_ < 36 * 36 * .85:
                bad.append(f"arena.{'mine' if side == 'mine' else 'foe'} 둘레가 막혀 있어 부대가 다 못 섭니다. 9x9칸을 비우세요")
        name_of, tiles = scmap.group_terrain_name(d["map"]["tileset"]), cli.tiles(0, 0, w, h)
        walked = Counter(name_of.get(tiles[y][x] >> 4) for x, y in {(x // 4, y // 4) for x, y in land})
        floor = max((k for k in walked if k), key=walked.get, default=None)         # 이름 없는 것은 지형 사이를 잇는 조각
        if floor and walked[floor] > MOST_ONE_FLOOR * walked.total():
            bad.append(f"경기장 바닥이 거의 {floor} 한 가지입니다({100 * walked[floor] / walked.total():.0f}%). arena.look 의 rim 이나 marks 로 다른 지형을 섞으세요")
    room = claim(LOBBY, d["lobby"]["beacon"], boxes[LOBBY])
    if room and len(room) / 16 < ROOM_AREA:
        bad.append(f"대기실이 {len(room) / 16:.0f}칸뿐입니다. lobby.box 를 키워 {ROOM_AREA}칸 이상으로 넓히세요")
    for k, spot in enumerate(d["lobby"]["spots"], 1):
        if cell(spot) not in room or not stands(d["marker"], *spot):
            bad.append(f"lobby.spots[{k}] 에서 비콘까지 걸어갈 수 없습니다")
    for k, at in enumerate(d["line"], 1):
        at = layout.snap(at)
        ground = claim(pad(k), at, boxes[pad(k)])
        if ground and not stands(d["marker"], *at):
            bad.append(f"{layout.label(pad(k))}: 땅이 작아 줄 서는 유닛이 벽에 걸립니다. terrain.pad_size 를 [4, 2] 로 키우세요")
        elif len(ground) / 16 > PAD_AREA:
            bad.append(f"{layout.label(pad(k))}: 칸이 {len(ground) / 16:.0f}칸으로 넓습니다. {PAD_AREA}칸 아래로 줄이세요")
    return bad


def sounds(cli, d: dict) -> list[str]:
    bad = []
    for key, path in d.get("sounds", {}).items():
        try:
            cli.run("has-asset", cli.install, path)
        except scmap.CliError:
            bad.append(f"sounds.{key}: 스타에 {path} 소리가 없습니다")
    return bad


def copied(d: dict, others: dict) -> list[str]:
    """예시를 조금 고친 설계인지. others 는 {이름: 설계}. 똑같은 설계(예시 그 자체)는 본다고 치지 않는다."""
    bad = []
    words = lambda x: {v for v in leaves(x["theme"]) + leaves([[s["title"], s["tip"]] for s in x["stages"]]) if len(v) > 12}
    spots = lambda x: {repr(v) for v in [x["arena"]["box"], x["lobby"]["box"], *x["line"]]}
    fights = lambda x: {repr((sorted(s["mine"].items()), sorted(s["foes"].items()))) for s in x["stages"]}
    kinds = lambda x: {repr((sorted(s["mine"]), sorted(s["foes"]))) for s in x["stages"]}
    for name, other in others.items():
        if d == other:
            continue
        for what, pick, most in (("글", words, .2), ("자리", spots, .3), ("판의 부대", fights, .2), ("판의 유닛 짝", kinds, .4)):
            mine = pick(d)
            same = len(mine & pick(other)) / max(1, len(mine))
            if same > most:
                bad.append(f"예시 {name} 와 {what} 쪽이 {100 * same:.0f}% 같습니다. 예시를 고치지 말고 컨셉에 맞춰 새로 정하세요")
    return bad


def leaves(v):
    return [v] if isinstance(v, str) else [x for y in (v.values() if isinstance(v, dict) else v) for x in leaves(y)]
