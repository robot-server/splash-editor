"""설계가 놀 수 있는 맵이 되는지 잰다. 못 노는 것은 거절하고(돌려주는 목록), 취향은 알려 주기만 한다(d["_notes"]).

거절: 끝이 안 남, 막힌 곳, 고른 난이도와 다름, 안 읽히는 글, 엔진이 못 하는 것. 기준의 근거는 NOTES.md 의 '거절과 알림' 절에 있다.
shape 만 적은 그대로의 설계를 보고, 나머지는 모두 편 설계(plan.norm)를 본다.
"""
from __future__ import annotations

import difflib
import os
import re
import string
from collections import Counter, deque

import engine
import facts
import fight
import layout
import plan
import turns
from layout import ARENA, BEACON, GOAL, LOBBY, MINE, loc, pad, scmap
import spawn_spots

NEED_KEYS = {"concept", "choices", "map", "terrain", "line", "marker", "stages", "seconds", "theme"}
MAY_KEYS = {"people", "arena", "arenas", "lobby", "decor", "sounds", "units", "rules", "difficulty", "levels", "stats", "bend"}
BEND = {"people": "사람 자리를 줄임", "similar": "예시나 앞서 만든 맵과 비슷하게", "repeat": "같은 부대를 되풀이", "field": "경기장 크기와 거리", "length": "판 수와 길이",
        "wait": "오래 기다림", "steps": "들쭉날쭉한 난이도", "floor": "바닥 한 가지"}
STAGE = {"n", "title", "mine", "foe", "tip"}
MESSAGES = {                                    # 글 칸과 채워 넣을 수 있는 값
    "welcome": set(), "place": {"place"}, "stage": STAGE, "turn": STAGE, "next": set(), "go": set(), "win": set(), "win_other": {"color"},
    "wiped": set(), "hand_over": set(), "lose_other": {"color"}, "gone": set(), "victory": set(), "defeat": set(), "nobody": set(),
    "timeout": set(), "left": {"left"}, "last": {"left"}, "out": set(), "bonus": set(), "wave": set(), "keep_lost": set()}
COMMON = {"total", "chances", "lives", "people", "line", "ready", "fight"}
SOUNDS = ("stage", "win", "lose", "victory", "defeat")
BEACONS = ("Terran Beacon", "Zerg Beacon", "Protoss Beacon")
SECONDS = {"line": (5, 120), "ready": (0, 60), "rest": (2, 60)}      # 시계의 숫자
FIGHT = (8, 900)
STAY = 2                                        # unit-stats 의 ai_human_idle: 시키지 않으면 제자리에 서 있다 (크리터는 166)
LONGEST_LINE = 45
# 칸마다 꼭 있어야 하는 것과 있어도 되는 것. 뜻과 단위는 NOTES.md 의 '설계 파일 형식' 에 있다
ARENA_FORM = {"": ("box mine foe look", "goal goal_size"), ".look": ("shape floor", "rim rim_width marks"), ".look.marks[]": ("type at size", "shape pair")}
FORMS = {
    "map": ("size tileset", ""),
    "terrain": ("base path pad", "rect pad_size order under shapes links"),
    **{f"arena{k}": v for k, v in ARENA_FORM.items()}, **{f"arenas{{}}{k}": v for k, v in ARENA_FORM.items()},
    "lobby": ("box spots beacon", "shape floor marks beacon_unit"),
    "lobby.marks[]": ("type at size", "shape"),
    "stages[]": ("title tip mine foes", "goal keep arena fight role"),
    "rules": ("", "order wins tries on_fail chances lives bonus win"),
    "levels": ("", "mine foes"), "levels.mine": ("", "speed weapon armor"), "levels.foes": ("", "speed weapon armor"),
    "stats{}": ("", "hp shields armor damage bonus"),
    "seconds": ("rest", "line ready fight"),
    "sounds": ("", " ".join(SOUNDS)),
    "bend": ("", " ".join(BEND)),
    "units": ("fighters", ""),
    "units.fighters{}": ("", "tech upgrade speed foe_speed reach body energy support stealth detector flyer cpu once hangar becomes unmeasured leaves carries splash"),
}
MOST_STAGES, MOST = 60, 30                      # 트리거가 너무 많아지지 않게, 한 자리에 한꺼번에 설 수 있게
BAND, STEP = .2, .22                            # 바라는 손놀림에서 이만큼까지 어긋나도 된다. 잇단 두 판의 차이가 이보다 크면 알린다
POSSIBLE = {"보통": .3, "쉬는 판": .8, "고비": .12}      # 빈틈없는 손으로 이만큼은 깨야 한다
CLEAR = .1                                      # 이 맵을 할 사람들이 끝까지 가는 비율이 이보다 낮으면 못 노는 맵이다
ROOMY = 3                                       # 제한 시간은 모의에서 걸린 초의 이만큼은 되어야 한다. 숨어서 끄는 것만 막고, 싸우는 사람은 쫓기지 않는다
FIELD, ROOM_AREA, PAD_AREA = (14, 9), 40, 40    # 경기장 네모의 최소 긴 쪽과 짧은 쪽, 대기실의 최소 넓이, 차례 칸의 최대 넓이 (타일)


def note(d: dict, text: str, bend: str | None = None) -> None:
    """알림. 사용자가 그렇게 해 달라고 했으면(bend) 조용하다."""
    if bend not in d["bend"] and text not in d["_notes"]:
        d["_notes"].append(text)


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
                close = difflib.get_close_matches(k, (need + " " + may).split(), 1)
                bad.append(f"{label}.{k}: 모르는 칸입니다." + (f" {close[0]} 인가요?" if close else "") + (f" 쓸 수 있는 것: {need} {may}".rstrip()))
    return bad


def shape(d: dict) -> list[str]:
    """적은 그대로의 설계가 모양이 맞는지. 여기를 지나야 plan.norm 으로 편다."""
    if "_notes" in d:
        return []
    bad = [f"설계에 {k} 칸이 없습니다. NOTES.md 의 '새 맵을 설계하는 순서' 를 보세요" for k in sorted(NEED_KEYS - set(d))]
    bad += [f"모르는 항목 {k}: 규칙을 더하려면 --extra-triggers 로 얹으세요" for k in sorted(set(d) - NEED_KEYS - MAY_KEYS)]
    if ("arena" in d) == ("arenas" in d):
        bad.append("경기장은 arena(하나)나 arenas({이름: 경기장}) 가운데 하나로 적으세요")
    bad = bad or forms(d)
    if bad:
        return bad
    people, rules, names = d.get("people", layout.MOST_PEOPLE), d.get("rules", {}), list(d.get("arenas", {}))
    if people not in range(1, layout.MOST_PEOPLE + 1):
        return [f"people 은 1~{layout.MOST_PEOPLE} 입니다. P8 은 적이면서 진행을 맡는 컴퓨터입니다"]
    if people < layout.MOST_PEOPLE and not str(d.get("bend", {}).get("people", "")).strip():
        bad.append(f"people 이 {people} 이라 빈자리가 남습니다. {layout.MOST_PEOPLE}명으로 하거나(안 적어도 됩니다), 사용자가 바랐거나 컨셉에 꼭 필요하면 그 까닭을 bend.people 에 적으세요")
    for key, table in (("order", plan.ORDERS), ("on_fail", plan.FAILS), ("win", plan.WINS)):
        if rules.get(key, plan.RULES[key]) not in table:
            bad.append(f"rules.{key} 는 " + ", ".join(f"{k}({v})" for k, v in table.items()) + " 가운데서 고르세요")
    whole = lambda v, lo, hi: type(v) is int and lo <= v <= hi
    for key, lo in (("wins", 0), ("tries", 0), ("chances", 1), ("lives", 1), ("bonus", 1)):
        if rules.get(key) is not None and not whole(rules[key], lo, 60):
            bad.append(f"rules.{key} 는 {lo}~60 의 정수입니다")
    beacon = rules.get("order", "beacon") == "beacon"
    if beacon and "lobby" not in d:
        bad.append("rules.order 가 beacon 이면 비콘이 있는 lobby 를 적으세요. 대기실 없이 하려면 order 를 seat 나 random 으로 하세요")
    if beacon and "line" not in d["seconds"]:
        bad.append("seconds.line(줄 서는 시간)을 적으세요")
    for key, items in [("line", d["line"])] + ([("lobby.spots", d["lobby"]["spots"])] if beacon and "lobby" in d else []):
        if len(items) != people:
            bad.append(f"{key} 는 사람 수만큼({people}개) 적어야 합니다. 지금 {len(items)}개")
    if len(d["choices"]) < 2:
        bad.append("choices 에 플레이어가 계속 하는 고민을 두 가지 이상 적어 주세요")
    bad += [f"seconds.{k} 는 시계 숫자로 {lo}~{hi} 안이어야 합니다. 지금 {d['seconds'][k]}"
            for k, (lo, hi) in SECONDS.items() if k in d["seconds"] and not lo <= d["seconds"][k] <= hi]
    want = d.get("difficulty", "보통")
    if not (want in plan.DIFFICULTY if isinstance(want, str) else isinstance(want, list) and len(want) == 2 and all(0 <= v <= 1 for v in want)):
        bad.append(f"difficulty 는 {', '.join(plan.DIFFICULTY)} 이나 [첫 판, 마지막 판] 의 필요한 손놀림(0~1)입니다")
    if not 2 <= len(d["stages"]) <= MOST_STAGES:
        bad.append(f"stages 는 2~{MOST_STAGES}개여야 합니다. 지금 {len(d['stages'])}개")
    for i, s in enumerate(d["stages"], 1):
        at = f"stages[{i}]"
        limit = s.get("fight", d["seconds"].get("fight"))
        if limit is not None and not whole(limit, *FIGHT):
            bad.append(f"{at}.fight 는 {FIGHT[0]}~{FIGHT[1]} 이거나 null(제한 없음)입니다")
        if s.get("role", "보통") not in plan.ROLES:
            bad.append(f"{at}.role 은 {', '.join(plan.ROLES)} 가운데서 고르세요")
        if "arena" in s and s["arena"] not in names:
            bad.append(f"{at}.arena: {s['arena']} 이라는 경기장이 arenas 에 없습니다. 있는 것: {', '.join(names) or '없음'}")
        spots = d["arena"]["foe"] if "arena" in d else d["arenas"][s.get("arena", names[0])]["foe"] if s.get("arena", names[0]) in names else {}
        waves = s["foes"] if isinstance(s["foes"], list) else [{"units": s["foes"]}]
        for k, w in enumerate(waves, 1):
            here = f"{at}.foes[{k}]"
            if not isinstance(w, dict) or not isinstance(w.get("units"), dict) or set(w) - {"units", "at", "after", "how"}:
                bad.append(f"{here}: {{units, at, after, how}} 로 적으세요. units 는 {{유닛 이름: 마릿수}} 입니다")
                continue
            for spot in [w["at"]] if isinstance(w.get("at"), str) else w.get("at", []):
                if not isinstance(spots, dict) or spot not in spots:
                    bad.append(f"{here}.at: {spot} 이라는 자리가 경기장의 foe 에 없습니다. foe 를 {{이름: [x, y]}} 로 여럿 적으세요")
            if w.get("how", "attack") not in plan.HOWS:
                bad.append(f"{here}.how 는 " + ", ".join(f"{a}({b})" for a, b in plan.HOWS.items()) + " 가운데서 고르세요")
            after = w.get("after")
            if after is not None and not (isinstance(after, dict) and len(after) == 1 and (whole(after.get("seconds"), 1, 900) or whole(after.get("left"), 0, 60))):
                bad.append(f"{here}.after 는 {{\"seconds\": 시계 숫자}} 나 {{\"left\": 남은 적의 수}} 입니다")
        if waves and isinstance(waves[0], dict) and waves[0].get("after"):
            bad.append(f"{at}.foes[1]: 첫 무리는 부대와 함께 나옵니다. after 를 빼세요")
        goal = {"kind": s["goal"]} if isinstance(s.get("goal"), str) else s.get("goal") or {"kind": "kill"}
        form = {"kill": (set(), set()), "target": ({"unit"}, set()), "survive": ({"seconds"}, set()), "reach": (set(), {"unit", "need"})}.get(goal.get("kind"))
        if form is None:
            bad.append(f"{at}.goal.kind 는 " + ", ".join(f"{a}({b})" for a, b in plan.GOALS.items()) + " 가운데서 고르세요")
        elif not form[0] <= set(goal) - {"kind"} <= form[0] | form[1]:
            bad.append(f"{at}.goal: {goal['kind']} 에는 {', '.join(sorted(form[0])) or '더 적을 것이 없'}{' 이(가) 있어야 합니다' if form[0] else '습니다'}")
        elif goal["kind"] == "survive" and not whole(goal["seconds"], *FIGHT):
            bad.append(f"{at}.goal.seconds 는 {FIGHT[0]}~{FIGHT[1]} 입니다")
    return bad


def rules(d: dict) -> list[str]:
    """이기고 지는 것이 나는 규칙인지."""
    bad, r = [], d["rules"]
    if r["chances"] and r["lives"]:
        bad.append("rules.chances(함께 쓰는 기회)와 rules.lives(저마다의 목숨)는 하나만 적으세요")
    if r["bonus"] and not r["chances"]:
        bad.append("rules.bonus 는 기회를 돌려주는 것이라 rules.chances 가 있어야 합니다")
    if d["people"] > 1 and not r["wins"] and not r["tries"]:
        bad.append("rules.wins 와 rules.tries 가 둘 다 0 이면 첫 사람만 끝까지 합니다. 하나는 1 이상으로 하세요")
    people, n = d["people"], len(d["stages"])
    if n < 2 * people:
        note(d, f"판이 {n}개라 {people}명이면 두 번씩 못 하는 사람이 있습니다", "length")
    if r["win"] == "most" and people > 1:
        note(d, f"가장 많이 깬 사람이 이깁니다. 사람 수가 판 수({n})를 나누지 못하면 한 번 더 하는 사람이 있습니다")
    if any(s["fight"] is None for s in d["stages"]):
        note(d, "제한 시간이 없는 판이 있습니다. 하던 사람이 자리를 비우면 모두가 기다립니다")
    return bad


def stages(d: dict, units: dict) -> list[str]:
    """판마다 줄 수 있는 부대인지, 목표를 이룰 수 있는지, 엔진이 할 수 있는 것인지."""
    fighters, names, bad = units["fighters"], d["theme"].get("names", {}), rules(d)
    fact = lambda u: fighters.get(u, {})
    every = {r["name"] for r in fight.raw_table().values()}
    clean = True
    for i, s in enumerate(d["stages"], 1):
        sides = [("mine", s["mine"], [s["mine"]]), ("foes", plan.foes(s), [w["units"] for w in s["waves"]])]
        for side, army, heaps in sides:
            if not army and not (side == "foes" and s["goal"]["kind"] in ("reach", "survive")):
                bad.append(f"stages[{i}].{side}: 부대가 없습니다")
                clean = False
            for u, n in army.items():
                if u not in fighters and (side == "mine" or u in units["blocked"] or u not in every):
                    clean, close = False, difflib.get_close_matches(u, every, 1)
                    bad.append(f"stages[{i}].{side} 의 {u}: " + (units["blocked"].get(u) or (
                        "건물은 사람 부대로 못 줍니다. foes 에 넣거나 유닛으로 바꾸세요" if u in every
                        else "그런 이름의 유닛이 없습니다. " + (f"혹시 {close[0]} 인가요?" if close else "이름은 scripts/unit_facts.py 로 봅니다"))))
                    continue
                if side == "mine" and "Critter" in u:
                    bad.append(f"stages[{i}].mine 의 {u}: 크리터는 저 혼자 돌아다녀 몰 수가 없습니다. 적이나 부술 목표로는 됩니다")
                if u not in names:
                    bad.append(f"theme.names 에 {u} 의 이름을 적어 주세요")
                elif side == "mine":             # 시즈 모드는 탱크 이름을 그대로 쓰지만 아콘은 제 이름이 있어야 한다
                    bad += [f"theme.names 에 {b} 의 이름도 적어 주세요. {u} 둘이 합쳐지면 나옵니다" for b in fact(u).get("becomes", [])
                            if b.split(" (")[0] != u.split(" (")[0] and b not in names]
            if any(type(n) is not int or n < 1 for h in heaps for n in h.values()):
                clean = False
                bad.append(f"stages[{i}].{side}: 수는 1 이상의 정수여야 합니다")
            elif any(sum(h.values()) > MOST for h in heaps):
                bad.append(f"stages[{i}].{side}: 한 자리에 {MOST}마리를 넘으면 다 서지 못합니다. 자리나 때를 나누세요")
    bad += buildings(d)
    bad += [f"stats 의 {u}: 맵에 나오지 않는 유닛입니다" for u in d["stats"] if not any(u in s["mine"] or u in plan.foes(s) for s in d["stages"])]
    if clean:                                    # 능력치 표는 모든 판의 유닛을 함께 읽는다
        bad += [x for i, s in enumerate(d["stages"], 1) for x in duel(d, units, i, s)] + weapons(d)
    kinds = [(frozenset(s["mine"]), frozenset(plan.foes(s))) for s in d["stages"]]
    for i, (a, b) in enumerate(zip(kinds, kinds[1:]), 1):
        if a[0] == b[0]:
            note(d, f"stages[{i}] 와 [{i + 1}] 이 같은 유닛을 줍니다", "repeat")
    for pair, n in Counter(kinds).items():
        if n > 1:
            note(d, f"{' + '.join(sorted(pair[0]))} 대 {' + '.join(sorted(pair[1]))} 판이 {n}번 있습니다(stages {[i for i, k in enumerate(kinds, 1) if k == pair]})", "repeat")
    return list(dict.fromkeys(bad))


def buildings(d: dict) -> list[str]:
    """적의 건물이 정말 서는지. 안 서면 그 판이 나오자마자 깨진다."""
    bad = []
    try:
        engine.moved(d)
    except ValueError as e:
        bad.append(f"stages: {e}. 건물 종류를 줄이세요")
    for i, s in enumerate(d["stages"], 1):
        a = d["arenas"][s["arena"] - 1]
        for w in s["waves"]:
            for u in w["units"]:
                if facts.needs_power(u):
                    bad += [f"stages[{i}].foes 의 {u}: 파일런 힘이 안 닿아 서지 않습니다. '{k}' 자리 둘레 여섯 칸 안에 파일런을 둘 자리가 없으니, 그 자리를 경기장 안쪽으로 옮기거나 "
                            f"arena.foe 에 가까운 자리를 하나 더 적고 Protoss Pylon 을 넣으세요" for k in w["at"] if not plan.powered(a, s, k)]
                if facts.needs_dark(u):
                    if w["after"]:
                        bad.append(f"stages[{i}].foes 의 {u}: 크립이나 가스가 있어야 하는 건물은 싸우는 중에 안 섭니다. after 없는 첫 무리에 넣으세요")
                    note(d, f"stages[{i}] 의 {u}: 크립이나 가스 없이 트리거로 세웁니다. 게임에서 정말 서는지 보세요. 안 서면 그 판이 바로 깨집니다")
            if sum(n for u, n in w["units"].items() if fight.is_building(u)) > 1:
                note(d, f"stages[{i}].foes: 한 자리에 건물이 둘 이상입니다. 겹쳐 서거나 하나만 설 수 있으니 자리를 나누세요")
    return bad


def duel(d: dict, units: dict, i: int, s: dict) -> list[str]:
    """한 판이 목표대로 될 수 있는지."""
    bad, fact, goal, foes = [], lambda u: units["fighters"].get(u, {}), s["goal"], plan.foes(s)
    kind, a, stats = goal["kind"], d["arenas"][s["arena"] - 1], fight.tables(d, units)
    useless = [u for u in foes if (fact(u).get("cpu") is False or fact(u).get("support")) and not fact(u).get("detector")]
    if useless:
        note(d, f"stages[{i}].foes 의 {', '.join(useless)}: 컴퓨터는 이 유닛의 마법이나 기술을 못 씁니다. 걸어오기만 합니다")
    both = {u for w in s["waves"] if w["how"] == "hold" for u in w["units"]} & {u for w in s["waves"] if w["how"] == "attack" for u in w["units"]}
    if both:
        bad.append(f"stages[{i}].foes: {', '.join(sorted(both))} 가 한 판에서 지키기도 하고 쫓아오기도 합니다. 명령은 유닛 종류마다 내려지니 다른 유닛으로 나누세요")
    if s["keep"] and s["keep"] not in s["mine"]:
        bad.append(f"stages[{i}].keep 의 {s['keep']} 이 mine 에 없습니다")
    if kind == "target" and goal["unit"] not in foes:
        bad.append(f"stages[{i}].goal.unit 의 {goal['unit']} 이 foes 에 없습니다")
        return bad
    if kind == "reach":
        if "goal" not in a:
            bad.append(f"stages[{i}] 는 닿기 판인데 그 경기장에 goal 자리가 없습니다")
        if "unit" in goal and goal["unit"] not in s["mine"]:
            bad.append(f"stages[{i}].goal.unit 의 {goal['unit']} 이 mine 에 없습니다")
        have = s["mine"].get(goal["unit"], 0) if "unit" in goal else sum(s["mine"].values())
        if goal.get("need", 1) > have:
            bad.append(f"stages[{i}].goal.need 가 받는 수({have})보다 많습니다")
    must = {u: n for u, n in foes.items() if kind == "kill" or kind == "target" and u == goal["unit"]}
    killers = lambda army: [u for u in army if not fact(u).get("support")]
    if must and not killers(s["mine"]):
        return bad + [f"stages[{i}].mine: 상대를 잡을 수 있는 유닛이 없습니다"]
    if must and not killers(must):
        return bad + [f"stages[{i}].foes: 잡아야 할 유닛이 없습니다"]
    sees = lambda army: any(fact(u).get("detector") for u in army)
    if any(fact(u).get("stealth") for u in must) and not sees(s["mine"]):
        bad.append(f"stages[{i}]: foes 에 숨는 유닛이 있는데 mine 에 볼 유닛이 없습니다. Protoss Observer 나 Zerg Overlord 를 넣으세요")
    if any(fact(u).get("stealth") for u in s["mine"]) and not sees(foes) and s["role"] != "쉬는 판":
        bad.append(f"stages[{i}]: mine 에 숨는 유닛이 있는데 foes 에 볼 유닛이 없습니다. 맞지 않고 이깁니다. Protoss Observer 나 Zerg Overlord 를 넣거나 role 을 쉬는 판으로 하세요")
    solid = [u for u in killers(must) if fight.row_of(u)["invincible"]]
    if solid:
        bad.append(f"stages[{i}].foes 의 {', '.join(solid)}: 무적이라 잡을 수 없습니다")

    def hits(army, side, air) -> bool:
        """때릴 수 있는 유닛이 있나. 컴퓨터는 마법을 못 쓰고 러커를 땅에 안 묻는다."""
        able = [u for u in killers(army) if not (side and u in useless and (u == "Zerg Lurker" or not any(stats[1][u]["guns"])))]
        return any(stats[side][u]["guns"][air] or fact(u).get("unmeasured") or u in ("Protoss High Templar", "Zerg Lurker") and not air for u in able)
    for air in {bool(fact(u).get("flyer")) for u in killers(must)}:
        if not hits(s["mine"], 0, air):
            bad.append(f"stages[{i}].mine: 상대의 {'공중' if air else '지상'} 유닛을 때릴 수 없습니다")
    airs = {bool(fact(u).get("flyer")) for u in s["mine"]}
    if foes and s["role"] != "쉬는 판" and not all(hits(foes, 1, air) for air in airs):
        bad.append(f"stages[{i}].foes: 사람의 {'공중' if not hits(foes, 1, True) and True in airs else '지상'} 유닛을 때릴 수 없습니다. 맞지 않고 이깁니다")
    return bad


def weapons(d: dict) -> list[str]:
    """stats.damage 는 무기에 적힌다. 같은 무기를 쓰는 다른 유닛까지 바뀌므로 알린다."""
    bad, seen = [], {u for s in d["stages"] for u in [*s["mine"], *plan.foes(s)]}
    ids = lambda u: {g[f"{k}_weapon"] for k in ("ground", "air") if (g := fight.gun_of(u, k))}
    for u, own in d["stats"].items():
        if not {"damage", "bonus"} & set(own):
            continue
        if not ids(u):
            bad.append(f"stats.{u}.damage: 무기가 없는 유닛입니다")
        shared = [v for v in seen - {u} if ids(v) & ids(u)]
        if shared:
            bad.append(f"stats.{u}.damage: {', '.join(shared)} 도 같은 무기를 써서 함께 바뀝니다. 한쪽을 다른 유닛으로 바꾸세요")
    return bad


def texts(d: dict) -> list[str]:
    bad, theme = [], d["theme"]
    need = {"title", "description", "forces", "objectives", "briefing", "board", "colors", "names", "marker", "messages"} | ({"beacon"} if d["rules"]["order"] == "beacon" else set())
    bad += [f"theme.{k} 칸이 없습니다" for k in sorted(need - set(theme))]
    if bad:
        return bad
    bad += [f"theme.{k}: 쓰이지 않는 글입니다" for k in sorted(set(theme) - need - {"beacon"})]
    r, every = d["rules"], d["stages"]
    extra = {"timeout": any(s["fight"] and s["goal"]["kind"] != "survive" for s in every), "left": (r["chances"] or r["lives"] or 0) > 2 or r["bonus"],
             "last": (r["chances"] or r["lives"] or 0) > 1, "out": r["lives"], "bonus": r["bonus"], "keep_lost": any(s["keep"] for s in every),
             "wave": any(w["after"] for s in every for w in s["waves"]), "nobody": r["win"] == "most"}
    must = {k for k in MESSAGES if extra.get(k, True)}
    bad += [f"theme.messages.{k} 칸이 없습니다" for k in sorted(must - set(theme["messages"]))]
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
    army = lambda s: [*s["mine"], *plan.foes(s)]
    if not bad and all(u in theme["names"] for s in every for u in army(s)):     # 유닛 이름과 수를 채워 넣은 뒤의 길이
        script = engine.Script(d, {"fighters": {}})
        for i in range(1, len(every) + 1):
            for key in ("stage", "turn"):
                lines = theme["messages"][key].format(**script.fill | script.words(i)).split("\n")
                bad += [f"theme.messages.{key}: {i}판에서 '{x[:20]}…' 줄이 {LONGEST_LINE}자를 넘습니다. 이름을 줄이거나 줄을 나누세요"
                        for x in lines if len(re.sub(r"[\x00-\x1f]", "", x)) > LONGEST_LINE]
    return bad


def looks(d: dict) -> list[str]:
    """그릴 수 있는 설계인지: 맵 크기, 지형 이름, 모양 이름."""
    bad, (w, h), ts, room = [], d["map"]["size"], d["map"]["tileset"], d.get("lobby", {})
    if w not in (64, 96, 128, 192, 256) or h not in (64, 96, 128, 192, 256):
        bad.append("map.size 는 64, 96, 128, 192, 256 가운데서 고르세요")
    drawn = [("lobby.shape", room.get("shape", "round"))]
    for a in d["arenas"]:
        at = f"arenas.{a['name']}" if a["name"] else "arena"
        drawn += [(f"{at}.look.shape", a["look"]["shape"])] + [(f"{at}.look.marks[{i}].shape", m.get("shape", "oval")) for i, m in enumerate(a["look"].get("marks", []), 1)]
    drawn += [(f"lobby.marks[{i}].shape", m.get("shape", "oval")) for i, m in enumerate(room.get("marks", []), 1)]
    drawn += [(f"terrain.shapes[{n}].outline", s["outline"]) for n, s in enumerate(d["terrain"].get("shapes", []), 1)]
    bad += [f"{at}: {s} 모양이 없습니다. {', '.join(layout.OUTLINES)} 가운데서 고르세요" for at, s in drawn if s not in layout.OUTLINES]
    if ts not in range(8):
        return bad + ["map.tileset 은 0~7 입니다"]
    if bad:
        return bad
    known, used = known_terrain(ts), layout.used_types(d)
    if layout.WALL in used and ts not in layout.WALLS:
        bad.append(f"타일셋 {ts} 에는 building(건물 벽)이 없습니다. {', '.join(map(str, layout.WALLS))} 에서 됩니다. 여기서는 void 나 못 걷는 지형을 벽으로 쓰세요")
    return bad + [f"map.tileset {ts} 에 {t} 지형이 없습니다. 쓸 수 있는 것: {', '.join(sorted(known))}, void" for t in used if t not in known | {layout.WALL, layout.VOID}]


def unfit(row: dict) -> list[str]:
    """줄 서는 유닛으로 못 쓰는 까닭들. 무적이고 모두 한편이라 가까이서 때리는 유닛은 괜찮다."""
    turret = fight.raw_table().get(str(row["subunit1"]), row)
    return [why for wrong, why in (
        (row["ai_human_idle"] != STAY, "가만히 두면 돌아다니거나 제자리에 없습니다"), (row["flyer"], "납니다"), (row["spellcaster"], "마법을 씁니다"),
        (row["permanent_cloak"], "안 보입니다"), (not row["staredit_group"] & 8, "걷는 유닛이 아닙니다"), (row["name"] == "Infested Terran", "터집니다"),
        (any(g["ground_weapon"] < 130 and g["ground_range"] > 64 for g in (row, turret)), "멀리서 쏴서 싸움에 끼어듭니다")) if wrong]


def layout_plan(d: dict) -> list[str]:
    """구도: 겹치거나 맵 밖으로 나간 것, 줄 서는 유닛."""
    bad, (w, h), m, beacon = [], d["map"]["size"], d["marker"], d["rules"]["order"] == "beacon"
    row = next((r for r in fight.raw_table().values() if r["name"] == m), None)
    if any(m in s["mine"] or m in plan.foes(s) for s in d["stages"]):
        bad.append(f"marker 의 {m} 이 판에도 나옵니다. 다른 유닛을 고르세요")
    if row is None:
        bad.append(f"marker 의 {m}: 그런 유닛이 없습니다")
    elif why := unfit(row):
        bad.append(f"marker 의 {m}: {', '.join(why)}. 걷고, 제자리에 서 있고, 멀리 쏘지 않는 유닛을 고르세요(시민, 저글링, 질럿, 파이어뱃 따위)")
    boxes = layout.boxes(d)
    for name, (l, t, r, b) in boxes.items():
        if not (0 <= l < r <= w and 0 <= t < b <= h):
            bad.append(f"{layout.label(name)} 이 맵 밖으로 나갑니다: {l:g},{t:g} - {r:g},{b:g}")
    fields = [loc(ARENA, a) for a in range(1, len(d["arenas"]) + 1)]
    solid = fields + ([LOBBY] if beacon else []) + [pad(k) for k in range(1, d["people"] + 1)]
    for i, a in enumerate(solid):
        for c in solid[i + 1:]:
            if over(boxes[a], boxes[c]):
                bad.append(f"{layout.label(a)} 와 {layout.label(c)} 가 겹칩니다" + (f". 경기장은 네모 밖 {layout.RING}칸까지 비워 둡니다" if a in fields else ""))
    if beacon:
        bad += lobby(d, boxes)
    for a in d["arenas"]:
        at = f"arenas.{a['name']}" if a["name"] else "arena"
        l, t, r, b = a["box"]
        long, short = max(r - l, b - t), min(r - l, b - t)
        if long < FIELD[0] or short < FIELD[1]:
            bad.append(f"{at}.box 가 {FIELD[0]}x{FIELD[1]}칸보다 작습니다. 부대가 설 자리가 없습니다")
        if long * short > 3400:
            note(d, f"{at}.box 가 {long * short:g}칸으로 넓습니다. 도망만 다닐 수 있고 구경하기도 어렵습니다", "field")
        spots = [("mine", a["mine"])] + [(f"foe.{k}" if k else "foe", v) for k, v in a["foes"].items()] + ([("goal", a["goal"])] if "goal" in a else [])
        for name, (x, y) in spots:
            if not (l + 1 <= x <= r - 1 and t + 1 <= y <= b - 1):
                bad.append(f"{at}.{name} 가 경기장 네모 밖이나 끝에 있습니다")
            gap = ((a["mine"][0] - x) ** 2 + (a["mine"][1] - y) ** 2) ** .5
            if name.startswith("foe") and gap < 10:
                bad.append(f"{at}.mine 과 {name} 가 {gap:.0f}칸 떨어져 있습니다. 준비하기도 전에 싸움이 붙으니 10칸 넘게 떼세요")
            elif name.startswith("foe") and not 16 <= gap <= 45:
                note(d, f"{at}.mine 과 {name} 가 {gap:.0f}칸 떨어져 있습니다. 가까우면 준비할 틈이 없고 멀면 걸어오는 동안 기다립니다", "field")
    return bad


def lobby(d: dict, boxes: dict) -> list[str]:
    bad, room, (bx, by) = [], boxes[LOBBY], d["lobby"]["beacon"]
    if d["lobby"].get("beacon_unit", "Terran Beacon") not in BEACONS:
        bad.append(f"lobby.beacon_unit 은 {', '.join(BEACONS)} 가운데서 고르세요")
    for k, (x, y) in enumerate([d["lobby"]["beacon"], *d["lobby"]["spots"]]):
        if not (room[0] + 1 <= x <= room[2] - 1 and room[1] + 1 <= y <= room[3] - 1):
            bad.append(f"lobby.{f'spots[{k}]' if k else 'beacon'} 이 lobby.box 밖이나 끝에 있습니다")
        elif k and boxes[BEACON][0] - 1 <= x <= boxes[BEACON][2] + 1 and boxes[BEACON][1] - 1 <= y <= boxes[BEACON][3] + 1:
            bad.append(f"lobby.spots[{k}] 가 비콘 위입니다. 시작하자마자 줄을 섭니다")
    far = [((x - bx) ** 2 + (y - by) ** 2) ** .5 for x, y in d["lobby"]["spots"]]
    if max(far) - min(far) > 3:
        note(d, f"lobby.spots 에서 비콘까지가 {min(far):.0f}~{max(far):.0f}칸으로 다릅니다. 먼저 올라간 차례대로 서므로 가까운 사람이 유리합니다")
    return bad


def known_terrain(tileset: int) -> set[str]:
    return {v for v in scmap.group_terrain_name(tileset).values() if v}


def over(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def balance(d: dict, units: dict, games: int = 16) -> tuple[list[str], dict]:
    """판마다 필요한 손놀림이 설계가 고른 난이도에 맞는지, 이 맵을 할 사람들이 끝까지 갈 수 있는지."""
    rows, bad, r_, player = fight.measure(d, units, games), [], d["rules"], plan.levels(d)[2]
    lows, highs = {}, {}
    blind = {r["stage"] for r in rows if r.get("blind")}
    for i in sorted(blind):
        note(d, f"stages[{i}] 의 난이도를 못 쟀습니다: {fight.unmeasured(d, units, d['stages'][i - 1])}. 바라는 난이도만큼이라고 치고 나머지를 쟀습니다. 게임에서 해 보고 수를 맞추세요")
    for i, s in enumerate(d["stages"], 1):
        want = plan.aim(d, i)
        lows[i], highs[i] = {"보통": (want - BAND, want + BAND), "쉬는 판": (0, want + .05), "고비": (want - .05, 1.01)}[s["role"]]
    for r in [r for r in rows if r["stage"] not in blind]:      # 판 수가 적으면 크게 흔들린다. 기준 가까이면 늘려 다시 잰다
        i = r["stage"]
        if min(abs(r["need"] - lows[i]), abs(r["need"] - highs[i])) < .06 or abs(r["wins"][-1][1] - POSSIBLE[d["stages"][i - 1]["role"]]) < .15:
            r |= fight.measure(d, units, 3 * games, [i])[0]
    for r in [r for r in rows if r["stage"] not in blind]:
        i, s, ask = r["stage"], d["stages"][r["stage"] - 1], f"fight.py --stage {r['stage']} --tune 이 알맞은 수를 알려 줍니다"
        best, need, want = r["wins"][-1][1], r["need"], f"{max(0, lows[r['stage']]):.2f}~{min(1, highs[r['stage']]):.2f}"
        if best < POSSIBLE[s["role"]]:
            bad.append(f"stages[{i}]: 빈틈없이 해도 {100 * best:.0f}% 만 깹니다. 못 깨는 판입니다. foes 를 줄이거나 mine 을 늘리세요. {ask}")
        elif need > highs[i]:
            bad.append(f"stages[{i}]: 고른 난이도보다 어렵습니다. 필요한 손놀림 {need:.2f}(바라는 폭 {want}). foes 를 줄이거나, 일부러면 role 을 고비로 하세요. {ask}")
        elif need < lows[i]:
            bad.append(f"stages[{i}]: 고른 난이도보다 쉽습니다. 필요한 손놀림 {need:.2f}(바라는 폭 {want}). foes 를 늘리거나, 일부러면 role 을 쉬는 판으로 하세요. {ask}")
        if s["fight"] and s["goal"]["kind"] != "survive" and best >= POSSIBLE[s["role"]] and ROOMY * r["seconds"] > (cap := s["fight"] * scmap.GAME_TIME_UNIT):
            bad.append(f"stages[{i}]: 싸움이 시계 숫자로 평균 {r['seconds'] / scmap.GAME_TIME_UNIT:.0f} 인데 제한이 {cap / scmap.GAME_TIME_UNIT:.0f} 입니다. "
                       f"사람은 모의보다 느리므로 {ROOMY}배는 되어야 합니다. seconds.fight 나 stages[{i}].fight 를 늘리거나 foes 를 줄이세요")
    plain = [r for r in rows if d["stages"][r["stage"] - 1]["role"] == "보통" and r["stage"] not in blind]
    for a, b in zip(plain, plain[1:]):
        if abs(b["need"] - a["need"]) > STEP:
            note(d, f"stages[{a['stage']}] 와 [{b['stage']}] 의 필요한 손놀림이 {a['need']:.2f} 에서 {b['need']:.2f} 로 뜁니다", "steps")
    tries = r_["chances"] or (r_["lives"] or 0) * d["people"]
    clear = {h: fight.chance(rows, tries, h, r_["on_fail"] == "skip") for h in (0, .35, player, .95)} if tries else {}
    if clear and not bad:                        # 판마다의 어긋남을 고치면 이 값도 달라진다
        if clear[player] < CLEAR:
            bad.append(f"이 맵을 할 사람(손놀림 {player})이 끝까지 가는 비율이 {100 * clear[player]:.0f}% 입니다. rules 의 chances 나 lives 를 늘리세요")
        if clear[player] > .97:
            note(d, f"이 맵을 할 사람(손놀림 {player})은 거의 다 끝까지 갑니다({100 * clear[player]:.0f}%). 긴장을 바라면 기회를 줄이세요")
    return bad, {"stages": rows, "clear": clear}


def flow(d: dict, units: dict, table: list[dict], extra: str = "", games: int = 3) -> tuple[list[str], dict]:
    """1명부터 끝까지 돌려 차례가 막히지 않는지. 기다리는 시간과 길이는 알려 준다."""
    rows, bad, people = turns.parse(engine.Script(d, units).text(extra)), [], d["people"]
    odds = [fight.win_at(r, plan.levels(d)[2]) for r in table]
    seconds, report = [r["seconds"] for r in table], {"wait": {}}
    endless = any(s["fight"] is None for s in d["stages"])                         # 제한 시간이 없으면 안 싸우고 버티는 판은 안 끝난다. rules 가 이미 알렸다
    for case in turns.CASES:
        if endless and case == "시간만 끔":
            continue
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
                report["wait"][p] = sum(waits) / len(waits)
    whole = turns.play(rows, d, "보통", people, 0, [1] * len(odds), seconds)      # 끝까지 다 깼을 때의 길이. 중간에 지면 이보다 짧다
    report["whole"] = whole.minutes
    each = [t["to"] - t["from"] for t in whole.turns if "to" in t]
    report["turn"] = sum(each) / len(each)
    if report["wait"][people] > 200:
        note(d, f"{people}명이면 다음 차례까지 평균 {report['wait'][people]:.0f}초를 구경합니다. 오래 걸리는 판이나 rules.wins 를 줄이면 짧아집니다", "wait")
    if not 4 <= report["whole"] <= 40:
        note(d, f"끝까지 깨면 약 {report['whole']:.0f}분입니다", "length")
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


def wanted(d: dict, row: dict) -> tuple:
    """UNIx 에 적혀야 하는 값: 체력, 방패, 방어력, 생산 시간, 미네랄, 가스. 설계의 stats 가 없으면 원래 값이다."""
    own = d["stats"].get(row["name"], {})
    return own.get("hp", row["hp"]) * 256, own.get("shields", row["shields"]), own.get("armor", row["armor"]), row["build_time"], row["minerals"], row["gas"]


def named(cli, d: dict, raw: bytes, names: dict[str, str]) -> list[str]:
    """지은 이름이 게임에 나오고 능력치와 무기 피해가 설계와 같은지. raw 는 UNIx.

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
        elif tuple(c[i] for c in columns) != wanted(d, stats[str(i)]):
            bad.append(f"{unit}: 능력치가 설계와 다릅니다")
        shown = re.search(r"표시 이름\s*: (.*) \[맵 이름\]", cli.run("unitdef", "get", cli.path, str(i)))
        if not shown or shown[1] != name:
            bad.append(f"{unit}: 맵에 적힌 이름이 '{name}' 이 아닙니다")
    named_ids = {ids[u] for u in names}
    bad += [f"{stats[str(i)]['name']}: 이름을 안 지었는데 기본값이 꺼져 있습니다" for i in range(228) if raw[i] != 1 and i not in named_ids]
    own = {fight.gun_of(u, k)[f"{k}_weapon"]: v for u, v in d["stats"].items() for k in ("ground", "air") if fight.gun_of(u, k)}
    turrets = {stats[str(stats[str(ids[u])]["subunit1"])]["name"] for u in d["stats"] if stats[str(ids[u])]["subunit1"] != 228}
    bad = [b for b in bad if not any(b.startswith(t + ": 이름을 안") for t in turrets)]
    for r in stats.values():
        for kind in ("ground", "air"):
            w = r[f"{kind}_weapon"]
            want = (own.get(w, {}).get("damage", r[f"{kind}_damage"]), own.get(w, {}).get("bonus", r[f"{kind}_bonus"]))
            if w < 130 and (word(w), word(130 + w)) != want:
                bad.append(f"{r['name']}: 무기 {w} 의 피해가 {word(w)}(+{word(130 + w)}) 로 적혀 있습니다. 바라는 값은 {want[0]}(+{want[1]})")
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
    # 판마다의 부대: 설계의 숫자와 맵의 숫자를 바로 견준다. 뒤에 나오는 무리도 같은 판에 더한다
    at = engine.moved(d)
    every, sees = turns.parse(saved), lambda row, name: next((int(a[3]) for n, a in row["when"] if n == "Deaths" and a[1] == at.get(engine.HOST_VARS[name], engine.HOST_VARS[name])), None)
    got: dict = {}
    for row in every:
        for n, a in row["do"]:
            if n == "Create Unit" and turns.zone(a[3])[0] in ("mine", "foe"):
                heap = got.setdefault((sees(row, "stage"), *turns.zone(a[3])), {})
                heap[a[1]] = heap.get(a[1], 0) + int(a[2])
    for i, s in enumerate(d["stages"], 1):
        for side, want in (("mine", s["mine"]), ("foe", plan.foes(s))):
            if got.get((i, side, str(s["arena"])), {}) != want:
                bad.append(f"맵의 {i}판 {side} 부대가 stages 와 다릅니다: {got.get((i, side, str(s['arena'])))}")
    roam = {r["name"].split(" (")[0] for r in fight.raw_table().values() if "Critter" in r["name"]}
    bad += [f"사람에게 {u} 유닛을 줍니다. 크리터는 저 혼자 돌아다닙니다" for u in sorted(
        {a[1] for row in every if min(row["owners"], default=8) <= d["people"] for n, a in row["do"] if n == "Create Unit" and a[1].split(" (")[0] in roam})]
    found = {m[5]: tuple(map(int, m.groups()[:4])) for m in re.finditer(
        r"^\s*\d+\s+\((\d+), (\d+)\) - \((\d+), (\d+)\)\s+\([^)]*\)\s+(.+?)\s*$", cli.run("location", "list", cli.path), re.M)}
    bad += [f"로케이션 {name} 의 자리가 설계와 다릅니다: {found.get(name)}" for name, box in layout.boxes(d).items()
            if found.get(name) != tuple(round(v * 32) for v in box)]
    raw = sections(cli)
    host = 1 << int(engine.HOST.split()[1]) - 1
    if any(b & host or b & (1 << d["people"]) - 1 != (1 << d["people"]) - 1 for b in raw.get(b"MASK", b"")):
        bad.append("시야 가리개가 다릅니다. 사람에게는 모두 검고 컴퓨터에게는 모두 걷혀 있어야 합니다")
    bad += [f"{k.decode()} 표가 설계의 유닛과 다릅니다" for k, v in tables.items() if raw.get(k) != v]
    return bad + named(cli, d, raw[b"UNIx"], names)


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
    owner, boxes, tiles = {}, layout.boxes(d), cli.tiles(0, 0, w, h)
    facts, name_of = scmap.tileset_tiles(cli, d["map"]["tileset"]), scmap.group_terrain_name(d["map"]["tileset"])

    def claim(name, spot, box):
        """이 자리와 이어진 땅. 다른 곳과 이어져 있으면 안 되고, box 밖으로 나가도 안 된다."""
        name = layout.label(name)
        land = flood(grid, cell(spot))
        if not land:
            bad.append(f"{name}: 가운데가 걸을 수 없는 지형입니다" + (". terrain.pad_size 를 키워 보세요" if "차례 칸" in name else ""))
        for other in {owner[c] for c in land if c in owner} - {name}:
            bad.append(f"{name} 이 {other} 와 걸어서 이어집니다. 사이에 못 걷는 지형을 두세요")
        owner.update(dict.fromkeys(land, name))
        if any(not (box[0] <= x / 4 < box[2] and box[1] <= y / 4 < box[3]) for x, y in land):
            bad.append(f"{name}: 걸을 수 있는 땅이 네모 밖으로 나갑니다. 네모를 키우거나 땅을 줄이거나 옆과 더 띄우세요")
        return land

    for i, a in enumerate(d["arenas"], 1):
        at, here = f"arenas.{a['name']}" if a["name"] else "arena", [s for s in d["stages"] if s["arena"] == i]
        land = claim(loc(ARENA, i), a["mine"], boxes[loc(ARENA, i)])
        if not land:
            bad[-1] = f"{at}.mine: 걸을 수 없는 지형입니다"
            continue
        heaps = {"mine": [s["mine"] for s in here]} | {k: [w["units"] for s in here for w in s["waves"] if k in w["at"]] for k in a["foes"]}
        for key, spot in [("mine", a["mine"])] + list(a["foes"].items()) + ([("goal", a["goal"])] if "goal" in a else []):
            name = "mine" if key == "mine" else "goal" if key == "goal" and "goal" in a and spot is a["goal"] else f"foe.{key}" if key else "foe"
            x, y = cell(spot)
            if (x, y) not in land:
                bad.append(f"{at}.mine 에서 {at}.{name} 로 걸어갈 수 없습니다. look.marks 의 장애물을 치우세요")
                continue
            area = max((sum(n * (sum(bodies[u][::2]) + 4) * (sum(bodies[u][1::2]) + 4) for u, n in army.items() if not units["fighters"].get(u, {}).get("flyer"))
                        for army in heaps.get(key, [])), default=0) / 64
            reach = max(8, int((1.6 * area) ** .5 / 2) + 3)                       # 미니타일. 몸 넓이의 1.6배가 들어갈 네모
            open_ = sum((x + p, y + q) in land for p in range(-reach, reach) for q in range(-reach, reach))
            if open_ < max(1.3 * area, 200):
                bad.append(f"{at}.{name} 둘레가 좁아 부대가 다 못 섭니다. {reach // 2 + 1}x{reach // 2 + 1}칸쯤을 비우세요")
            for u in {u for army in heaps.get(key, []) for u in army if fight.is_building(u)}:       # 트리거로 세우는 건물은 지을 수 있는 땅이어야 나온다
                l, t, r, b = bodies[u]
                spots = {(int(spot[0] + dx / 32), int(spot[1] + dy / 32)) for dx in (-l - 16, 0, r + 16) for dy in (-t - 16, 0, b + 16)}
                if any(not facts.get(tiles[q][p], (0, 0, 0))[2] for p, q in spots):
                    bad.append(f"{at}.{name}: 여기 바닥에는 건물을 못 지어서 {u} 이 나오지 않습니다. 지을 수 있는 바닥으로 바꾸세요(NOTES.md '4. 땅')")
        walked = Counter(name_of.get(tiles[y][x] >> 4) for x, y in {(x // 4, y // 4) for x, y in land})
        floor = max((k for k in walked if k), key=walked.get, default=None)         # 이름 없는 것은 지형 사이를 잇는 조각
        if floor and walked[floor] > .8 * walked.total() and walked.total() > 500:
            note(d, f"{at} 바닥이 거의 {floor} 한 가지입니다({100 * walked[floor] / walked.total():.0f}%). 넓은데 한 가지면 휑해 보입니다", "floor")
    if d["rules"]["order"] == "beacon":
        room = claim(LOBBY, d["lobby"]["beacon"], boxes[LOBBY])
        if room and len(room) / 16 < ROOM_AREA:
            bad.append(f"대기실이 {len(room) / 16:.0f}칸뿐입니다. lobby.box 를 키워 {ROOM_AREA}칸 이상으로 넓히세요")
        for k, spot in enumerate(d["lobby"]["spots"], 1):
            if cell(spot) not in room or not stands(d["marker"], *spot):
                bad.append(f"lobby.spots[{k}] 에서 비콘까지 걸어갈 수 없습니다")
    for k, at in enumerate(d["line"], 1):
        at = layout.pad_at(d, at)
        ground = claim(pad(k), at, boxes[pad(k)])
        if ground and not stands(d["marker"], *at):
            bad.append(f"{layout.label(pad(k))}: 땅이 작아 줄 서는 유닛이 벽에 걸립니다. terrain.pad_size 를 [4, 2] 로 키우세요")
        elif len(ground) / 16 > PAD_AREA:
            bad.append(f"{layout.label(pad(k))}: 칸이 {len(ground) / 16:.0f}칸으로 넓습니다. {PAD_AREA}칸 아래로 줄이세요")
    return bad


def sounds(cli, d: dict) -> list[str]:
    bad = []
    for key, path in d["sounds"].items():
        try:
            cli.run("has-asset", cli.install, path)
        except scmap.CliError:
            bad.append(f"sounds.{key}: 스타에 {path} 소리가 없습니다")
    return bad


def copied(d: dict, others: dict) -> list[str]:
    """예시나 앞서 만든 설계를 조금 고친 것인지. others 는 {이름: 편 설계}. 똑같은 설계(예시 그 자체)는 본다고 치지 않는다."""
    bad, bare = [], lambda x: {k: v for k, v in x.items() if k != "_notes"}
    words = lambda x: {v for v in leaves(x["theme"]) + leaves([[s["title"], s["tip"]] for s in x["stages"]]) if len(v) > 12}
    spots = lambda x: {repr(v) for v in [*(a["box"] for a in x["arenas"]), *x["line"]]}
    fights = lambda x: {repr((sorted(s["mine"].items()), sorted(plan.foes(s).items()))) for s in x["stages"]}
    kinds = lambda x: {repr((sorted(s["mine"]), sorted(plan.foes(s)), s["goal"]["kind"])) for s in x["stages"]}
    for name, other in others.items():
        if bare(d) == bare(other):
            continue
        for what, pick, most in (("글", words, .2), ("자리", spots, .3), ("판의 부대", fights, .2), ("판의 유닛 짝", kinds, .4)):
            mine = pick(d)
            same = len(mine & pick(other)) / max(1, len(mine))
            if same > most:
                bad.append(f"{name} 와 {what} 쪽이 {100 * same:.0f}% 같습니다. 고쳐 쓰지 말고 컨셉에 맞춰 새로 정하세요. 사용자가 비슷하게 해 달라고 했으면 bend.similar 에 그 말을 적습니다")
    return bad


def leaves(v):
    return [v] if isinstance(v, str) else [x for y in (v.values() if isinstance(v, dict) else v) for x in leaves(y)]
