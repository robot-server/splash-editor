"""설계를 읽기 쉬운 한 꼴로 편다. 짧게 적은 칸을 채우고, 안 적어서 들어간 값은 모두 알려 준다.

다른 파일은 모두 여기서 편 설계만 본다. 편 설계에서는
    arenas      [{name, box, mine, foes: {이름: 자리}, goal, look}]
    stages[]    waves [{units, at: [자리 이름], after: None | {seconds} | {left}, how}], goal {kind, …}, arena(번호), fight(숫자나 None), role
    rules       order wins tries on_fail chances lives bonus win
"""
from __future__ import annotations

import copy

import facts
import layout

DARK_REST = 7                 # 시계 숫자. 게임은 100프레임마다 시야를 다시 잰다
ORDERS = {"beacon": "비콘에 먼저 올라간 차례", "seat": "자리 번호 차례", "random": "섞어서"}
FAILS = {"again": "같은 판을 다시", "skip": "다음 판으로"}
WINS = {"together": "끝까지 가면 모두 이긴다", "most": "가장 많이 깬 사람이 이긴다"}
GOALS = {"kill": "다 잡기", "target": "정한 것만 부수기", "survive": "시간까지 버티기", "reach": "정한 곳에 닿기"}
HOWS = {"attack": "하던 사람을 쫓아온다", "hold": "제자리를 지키다 가까이 오면 싸운다"}
ROLES = ("보통", "쉬는 판", "고비")
# 이름: 첫 판과 마지막 판에 필요한 손놀림, 이 맵을 할 사람들의 손놀림
DIFFICULTY = {"쉬움": (.1, .3, .45), "보통": (.2, .5, .6), "어려움": (.35, .65, .75), "아주 어려움": (.5, .8, .9)}
RULES = {"order": "beacon", "wins": 1, "tries": 1, "on_fail": "again", "win": "together"}


def norm(raw: dict) -> dict:
    """편 설계. 이미 편 것은 그대로 돌려준다. 모양이 맞는지는 quality.shape 가 먼저 본다."""
    if "_notes" in raw:
        return raw
    d = copy.deepcopy(raw)
    notes = d["_notes"] = []
    if "people" not in d:
        d["people"] = layout.MOST_PEOPLE
        notes.append(f"people 을 안 적어 사람 자리를 최대({layout.MOST_PEOPLE}명)로 했습니다")
    arenas = d.pop("arenas", None) or {"": d.pop("arena")}
    d["arenas"] = []
    for name, a in arenas.items():
        spots = dict(a["foe"]) if isinstance(a["foe"], dict) else {"": a["foe"]}
        d["arenas"].append({**a, "name": name, "foes": spots})
    order = [a["name"] for a in d["arenas"]]
    rules = d["rules"] = dict(d.get("rules", {}))
    for key, value in RULES.items():
        if key not in rules:
            rules[key] = value
            word = {"order": ORDERS, "on_fail": FAILS, "win": WINS}.get(key, {}).get(value, value)
            notes.append(f"rules.{key} 를 안 적어 {word}(으)로 했습니다")
    for key in ("chances", "lives", "bonus"):
        rules.setdefault(key, None)
    if last_try(d) and not (rules["on_fail"] == "skip" and rules["win"] == "most"):
        rules["chances"] = 1
        notes.append("rules.chances 도 lives 도 안 적어 한 명이라도 못 깨면 모두 지게 했습니다(배운 맵의 방식)")
    sec = d["seconds"]
    if "fight" not in sec:
        sec["fight"] = None
        notes.append("seconds.fight 를 안 적어 제한 시간이 없습니다(배운 맵의 방식)")
    if "ready" not in sec:
        sec["ready"] = 0
        notes.append("seconds.ready 를 안 적어 부대를 받자마자 싸웁니다(배운 맵의 방식)")
    if "difficulty" not in d:
        d["difficulty"] = "보통"
        notes.append("difficulty 를 안 적어 보통으로 맞췄습니다")
    d.setdefault("levels", {})
    if "mine" not in d["levels"]:
        d["levels"]["mine"] = {"speed": True}
        notes.append("levels.mine 을 안 적어 사람 쪽 속도·사거리 업그레이드를 끝내 두었습니다")
    if "foes" not in d["levels"]:
        d["levels"]["foes"] = {}
        notes.append("levels.foes 를 안 적어 적은 업그레이드가 없습니다")
    d.setdefault("stats", {})
    d.setdefault("bend", {})
    d.setdefault("sounds", {})
    for i, s in enumerate(d["stages"], 1):
        a = d["arenas"][order.index(s["arena"]) if "arena" in s and s["arena"] in order else 0]
        s["arena"] = d["arenas"].index(a) + 1
        first = next(iter(a["foes"]))
        waves = s["foes"] if isinstance(s["foes"], list) else [{"units": s["foes"]}]
        s["waves"] = [{"units": w["units"], "at": ([w["at"]] if isinstance(w.get("at"), str) else w.get("at")) or [first],
                       "after": w.get("after"), "how": w.get("how", "attack")} for w in waves]
        s["goal"] = {"kind": s["goal"]} if isinstance(s.get("goal"), str) else s.get("goal") or {"kind": "kill"}
        s.setdefault("role", "보통")
        s.setdefault("keep", None)
        s["fight"] = s["fight"] if "fight" in s else d["seconds"]["fight"]
        if s["goal"]["kind"] == "survive":
            s["fight"] = s["goal"]["seconds"]
        s["n"] = i
        give_power(d, a, s)
        del s["n"]
    if d["seconds"]["rest"] < DARK_REST and any(facts.needs_dark(u) for s in d["stages"] for w in s["waves"] for u in w["units"]):
        d["seconds"]["rest"] = DARK_REST
        notes.append(f"크립이나 가스가 있어야 하는 건물이 있어 seconds.rest 를 {DARK_REST} 로 늘렸습니다. 컴퓨터가 앞 판에서 보던 자리가 어두워져야 섭니다")
    return d


def give_power(d: dict, a: dict, s: dict) -> None:
    """파일런 힘이 있어야 서는 건물 곁에 파일런이 없으면 하나 놓는다. 그 건물 자리에서 네 칸쯤 떨어진, 사람 쪽에서 먼 곳이다."""
    spots, (l, t, r, b), (mx, my) = a["foes"], a["box"], a["mine"]
    near = lambda p, q: p != q and abs(p[0] - q[0]) <= 6 and abs(p[1] - q[1]) <= 3.5
    first = [w for w in s["waves"] if not w["after"]]
    have = {k for w in first if "Protoss Pylon" in w["units"] for k in w["at"]}
    want = [k for w in s["waves"] if any(facts.needs_power(u) for u in w["units"]) for k in w["at"]]
    how = next((w["how"] for w in s["waves"] if "Protoss Pylon" in w["units"]), "attack")
    for k in dict.fromkeys(want):
        if k not in spots or any(near(spots[k], spots[p]) for p in have if p in spots):
            continue
        name, (x, y) = f"{k} 파일런", spots[k]
        tries = [(x + dx, y + dy) for dx, dy in ((4, 0), (-4, 0), (0, 3.5), (0, -3.5), (4, 3), (-4, 3), (4, -3), (-4, -3))]
        ok = [p for p in tries if l + 2 <= p[0] <= r - 2 and t + 2 <= p[1] <= b - 2 and ((p[0] - mx) ** 2 + (p[1] - my) ** 2) ** .5 >= 10
              and all(abs(p[0] - q[0]) >= 3.5 or abs(p[1] - q[1]) >= 3 for q in spots.values())]
        if name not in spots and not ok:
            continue                                                    # quality 가 까닭과 함께 거절한다
        spots.setdefault(name, max(ok, key=lambda p: (p[0] - mx) ** 2 + (p[1] - my) ** 2) if ok else None)
        s["waves"].insert(0, {"units": {"Protoss Pylon": 1}, "at": [name], "after": None, "how": how})
        have.add(name)
        d["_notes"].append(f"stages[{s['n']}]: 건물이 서도록 '{k}' 자리 곁에 파일런을 하나 놓았습니다. 부수면 그 건물의 힘이 끊깁니다")


def powered(a: dict, s: dict, k: str) -> bool:
    """k 자리에 세운 건물에 파일런 힘이 닿나."""
    at, spots = a["foes"][k], a["foes"]
    return any(p != k and abs(at[0] - spots[p][0]) <= 6 and abs(at[1] - spots[p][1]) <= 3.5
               for w in s["waves"] if not w["after"] and "Protoss Pylon" in w["units"] for p in w["at"])


def total(wave: dict) -> dict[str, int]:
    """한 무리의 마릿수. 자리마다 똑같이 나온다."""
    return {u: n * len(wave["at"]) for u, n in wave["units"].items()}


def foes(stage: dict) -> dict[str, int]:
    """그 판에 나오는 적을 모두 더한 것."""
    out: dict = {}
    for w in stage["waves"]:
        for u, n in total(w).items():
            out[u] = out.get(u, 0) + n
    return out


def aim(d: dict, i: int) -> float:
    """i 번 판이 바라는 필요한 손놀림. 첫 판에서 마지막 판까지 고르게 간다."""
    first, last = levels(d)[:2]
    return first + (last - first) * (i - 1) / max(1, len(d["stages"]) - 1)


def levels(d: dict) -> tuple[float, float, float]:
    """(첫 판, 마지막 판, 할 사람의 손놀림)."""
    want = d["difficulty"]
    if isinstance(want, str):
        return DIFFICULTY[want]
    return want[0], want[1], min(.95, max(want) + .1)


def last_try(d: dict) -> bool:
    """못 깨도 넘어가고 기회도 목숨도 없는 맵인가."""
    return d["rules"]["chances"] is None and d["rules"]["lives"] is None
