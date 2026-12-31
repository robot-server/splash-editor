"""설계 파일을 읽고, 셈하지 않고도 알 수 있는 잘못을 한꺼번에 걸러 낸다. 칸의 뜻은 NOTES.md 에 있다."""
from __future__ import annotations

import copy
import json
import os
import re

import balance
import fight

SYSTEM, NEUTRAL = 8, 12
TILESETS = ("badlands", "space", "installation", "ash", "jungle", "desert", "ice", "twilight")
SIZES = (64, 96, 128, 192, 256)
SLOTS = (16, 32, 64)                            # 복권 칸의 합. 스위치로 고르므로 2의 거듭제곱이어야 확률이 정확하다
BEACONS = {"scratch": "Terran Beacon", "go": "Zerg Beacon", "odds": "Protoss Beacon"}
TRADES = ("Terran Flag Beacon", "Zerg Flag Beacon", "Protoss Flag Beacon")
# 업그레이드 번호 → (건물, 2단계부터 있어야 하는 건물, 부르는 이름). 저그 것은 해처리에서 라바가 나와 넣지 않는다.
LABS = {7: ("Terran Engineering Bay", "Terran Science Facility", "보병 공업"),
        0: ("Terran Engineering Bay", "Terran Science Facility", "보병 방업"),
        8: ("Terran Armory", "Terran Science Facility", "차량 공업"),
        1: ("Terran Armory", "Terran Science Facility", "차량 방업"),
        9: ("Terran Armory", "Terran Science Facility", "공중 공업"),
        2: ("Terran Armory", "Terran Science Facility", "공중 방업"),
        13: ("Protoss Forge", "Protoss Templar Archives", "지상 공업"),
        5: ("Protoss Forge", "Protoss Templar Archives", "지상 방업"),
        14: ("Protoss Cybernetics Core", "Protoss Fleet Beacon", "프로토스 공중 공업"),
        6: ("Protoss Cybernetics Core", "Protoss Fleet Beacon", "프로토스 공중 방업")}
LIFTS = ("Terran Engineering Bay", "Terran Science Facility")
FEET = {"Terran Engineering Bay": (4, 3), "Terran Science Facility": (4, 3), "Terran Armory": (3, 2),
        "Protoss Forge": (3, 2), "Protoss Templar Archives": (3, 2), "Protoss Cybernetics Core": (3, 2), "Protoss Fleet Beacon": (3, 2),
        "Protoss Pylon": (2, 2)}

NEED = ("concept", "dilemmas", "players", "map", "places", "units", "tickets", "pool", "blank", "bonus", "pay",
        "upgrades", "prep", "stages", "text")
MAY = ("skill", "stats", "options")
PLACES = ("start", "foe", "half", "home", "ready", "scratch", "go", "odds", "trades", "yards")
# 글 칸마다 쓸 수 있는 자리표와 길이
TEXT = {
    "title": ((), 30), "description": ((), 160), "intro": ((), 120), "first": ((), 80), "goal": ((), 120), "stage": (("n", "foes", "next"), 60),
    "last": ((), 20), "won_unit": (("name",), 30), "blank": ((), 30), "pity": ((), 60), "bonus": ((), 80),
    "pay": (("ore",), 40), "trade": (("cost", "gain"), 40), "odds_head": ((), 60), "odds_blank": (("part",), 30),
    "call": ((), 80), "fight": ((), 40), "half": ((), 60), "out": ((), 60), "board": ((), 30), "won": ((), 80),
    "lost": ((), 120)}
NAMES = ("ticket", "token", "starter", "scratch", "go", "odds", "trade")
FIXED = ("stages", "players", "kills", "pay_kills", "ore", "pity", "prep", "blank_part", "slots")
COLORS = set("\x02\x03\x04\x06\x07\n")


class Rejected(ValueError):
    """품질 기준에 못 미치는 설계. {고칠 칸: 까닭들} 을 받아 칸별로 묶어 보여 준다."""

    def __init__(self, why: dict[str, list[str]]):
        super().__init__("이 설계로는 맵을 만들지 않습니다." + "".join(
            f"\n[{part}]" + "".join("\n- " + w for w in dict.fromkeys(rows)) for part, rows in why.items() if rows))
        self.why = why


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write(path: str, change) -> None:
    """설계 파일을 고쳐 다시 적는다. 짧은 목록과 묶음은 한 줄에 둔다."""
    d = load(path)
    change(d)

    def lay(v, deep=0):
        flat = json.dumps(v, ensure_ascii=False)
        if not isinstance(v, (dict, list)) or len(flat) + deep < 118 and deep:
            return flat
        pad = " " * (deep + 1)
        rows = [f"{json.dumps(k, ensure_ascii=False)}: {lay(x, deep + 1)}" for k, x in v.items()] if isinstance(v, dict) \
            else [lay(x, deep + 1) for x in v]
        a, b = "{}" if isinstance(v, dict) else "[]"
        return f"{a}\n{pad}" + f",\n{pad}".join(rows) + f"\n{' ' * deep}{b}"
    with open(path, "w", encoding="utf-8") as f:
        f.write(lay(d) + "\n")


# --- 설계에서 정해지는 것 ---

def slots(d: dict) -> int:
    return d["blank"] + sum(p["weight"] for p in d["pool"])


def called(d: dict, unit: str) -> str:
    """그 유닛을 부르는 이름."""
    return d["text"].get("unit_names", {}).get(unit) or fight.facts()[unit]["ko"]


def pulled(d: dict) -> list[str]:
    """사람이 가질 수 있는 싸우는 유닛. 바뀐 뒤의 모습도 넣는다. 혼자서 못 싸우는 것은 뺀다."""
    f, out = fight.facts(), []
    for p in d["pool"]:
        if not f[p["unit"]].get("support"):
            out += [p["unit"], *f[p["unit"]].get("forms", ())]
        if f[p["unit"]].get("spell") == "mind":     # 뺏은 적도 싸운다
            out += [u for s in d["stages"] for u in s["foes"]]
    return list(dict.fromkeys(out))


def buildings(d: dict) -> list[str]:
    """한 사람의 마당에 놓을 건물."""
    out = []
    for u in d["upgrades"]["ids"]:
        lab, deep, _ = LABS[u]
        out += [lab] + ([deep] if d["upgrades"]["max"] > 1 else [])
    if any(b.startswith("Protoss") for b in out):
        out.append("Protoss Pylon")
    return list(dict.fromkeys(out))


def yard(d: dict, p: int) -> list[tuple[str, float, float]]:
    """그 사람의 건물마다 (이름, 가운데 타일 x, y). 한 칸은 4x3 이고 한 줄에 yard_columns 채씩 놓는다."""
    x, y = d["places"]["yards"][p]
    wide = d["places"].get("yard_columns", 2)
    out = []
    for i, b in enumerate(buildings(d)):
        w, h = FEET[b]
        out.append((b, x + i % wide * 4 + w / 2, y + i // wide * 3 + h / 2))
    return out


def yards(d: dict) -> tuple[float, float, float, float]:
    """마당을 모두 덮는 네모."""
    spots = [(x, y) for p in range(d["players"]) for _, x, y in yard(d, p)] or [d["places"]["home"]]
    return min(x for x, _ in spots) - 2, min(y for _, y in spots) - 2, max(x for x, _ in spots) + 2, max(y for _, y in spots) + 2


def signs(d: dict) -> list[tuple[float, float]]:
    """보너스 비콘마다 받을 복권 수만큼 세워 두는 견본의 자리. 비콘 위쪽에 한 줄로 선다."""
    return [(x + (k - (gain - 1) / 2) * .9, y - 2.3) for (x, y), (_, gain) in zip(d["places"]["trades"], d["bonus"]["trades"]) for k in range(gain)]


def around(at, w: float, h: float) -> tuple[float, float, float, float]:
    return at[0] - w / 2, at[1] - h / 2, at[0] + w / 2, at[1] + h / 2


def look(d: dict) -> tuple[float, float]:
    """시작할 때 화면 가운데에 두는 곳. 복권이 나오는 곳과 긁는 비콘이 함께 보여야 무엇을 할지 바로 안다."""
    a, b = d["places"]["home"], d["places"]["scratch"]
    return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2


def boxes(d: dict) -> dict[str, tuple[float, float, float, float]]:
    """로케이션 이름과 네모(타일). arena 와 out 은 지형을 잰 뒤 land.py 가 더한다."""
    pl = d["places"]
    x, y, w, h = pl["half"]
    out = {"start": around(pl["start"], 6, 6), "foe": around(pl["foe"], 6, 6), "half": (x, y, x + w, y + h),
           "home": around(pl["home"], 4, 4), "ready": around(pl["ready"], 2, 2), "scratch": around(pl["scratch"], 3, 2),
           "go": around(pl["go"], 3, 2), "odds": around(pl["odds"], 3, 2), "look": around(look(d), 2, 2)}
    out.update({f"trade {i}": around(at, 4, 3) for i, at in enumerate(pl["trades"], 1)})
    out.update({f"yard {p}": around(yard(d, p - 1)[0][1:], 2, 2) for p in range(1, d["players"] + 1) if buildings(d)})
    return out


# --- 글 ---

# 숫자는 끝자리 읽는 소리로 조사를 고른다. 받침 있음: 0 1 3 6 7 8, 그 가운데 ㄹ 받침: 1 7 8
JOSA = {j: pair for pair in (("을", "를"), ("이", "가"), ("은", "는"), ("과", "와"), ("으로", "로")) for j in pair}


def josa(text: str) -> str:
    """숫자 바로 뒤의 조사를 소리에 맞춘다. 사이에 낀 색 글자는 그대로 둔다."""
    def pick(m):
        with_, without = JOSA[m[3]]
        closed = m[1] in ("036" if with_ == "으로" else "013678")
        return m[1] + m[2] + (with_ if closed else without)
    return re.sub(r"(\d)([\x01-\x1f]*)(으로|[을를이가은는과와로])(?![가-힣])", pick, text)


def fixed(d: dict) -> dict:
    """어느 글에서나 쓸 수 있는 자리표."""
    return {"stages": len(d["stages"]), "players": d["players"], "kills": d["bonus"]["kills"],
            "pay_kills": d["pay"]["kills"], "ore": d["pay"]["ore"], "pity": d["tickets"]["pity"], "prep": d["prep"],
            "blank_part": d["blank"], "slots": slots(d)}


def fill(d: dict, text: str, **kw) -> str:
    return josa(text.format(**{**fixed(d), **kw}))


def listing(d: dict, foes: dict[str, int]) -> str:
    """적의 이름과 수를 한 줄로."""
    return ", ".join(f"{called(d, u)} {n}" for u, n in foes.items())


def odds(d: dict) -> list[str]:
    """무엇이 얼마나 나오나. 칸을 세어 만들므로 실제 확률과 늘 같다."""
    rows = [f"{called(d, p['unit'])} {p['weight']}" for p in sorted(d["pool"], key=lambda p: -p["weight"])]
    return [", ".join(rows[i:i + 6]) for i in range(0, len(rows), 6)] + [fill(d, d["text"]["odds_blank"], part=d["blank"])]


# --- 검사 ---

def number(why, where, value, low, high, whole=True) -> bool:
    ok = isinstance(value, int if whole else (int, float)) and not isinstance(value, bool) and low <= value <= high
    if not ok:
        why.append(f"{where}: {low}~{high} 사이의 {'정수' if whole else '수'}여야 합니다 (지금 {value!r})")
    return ok


def shape(d: dict) -> list[str]:
    """칸이 다 있고 모르는 칸이 없는가. 여기서 걸리면 나머지를 볼 수 없다."""
    out = [f"{k} 칸이 없습니다" for k in NEED if k not in d]
    out += [f"{k} 는 모르는 칸입니다" for k in d if k not in NEED + MAY and k[0] != "_"]

    def keys(where, got, must, may=()):
        if not isinstance(got, dict):
            out.append(f"{where} 는 묶음({{}})이어야 합니다")
            return
        out.extend(f"{where} 에 {k} 칸이 없습니다" for k in must if k not in got)
        out.extend(f"{where}.{k} 는 모르는 칸입니다" for k in got if k not in must and k not in may)
    if out:
        return out
    keys("map", d["map"], ("size", "tileset", "ground", "paint"), ("wobble", "order", "doodads"))
    keys("places", d["places"], PLACES, ("yard_columns", "shows"))
    keys("units", d["units"], ("ticket", "token", "starter"))
    keys("tickets", d["tickets"], ("start", "each", "pity"))
    keys("bonus", d["bonus"], ("kills", "trades"))
    keys("pay", d["pay"], ("kills", "ore", "start"))
    keys("upgrades", d["upgrades"], ("ids", "cost", "step", "max"))
    keys("text", d["text"], (*TEXT, "forces", "names", "briefing"), ("unit_names",))
    if isinstance(d["text"], dict):
        keys("text.names", d["text"].get("names", {}), NAMES[:-1], NAMES[-1:])
        keys("text.forces", d["text"].get("forces", {}), ("players", "foes"))
    for i, p in enumerate(d["pool"], 1):
        keys(f"pool {i}번째", p, ("unit", "weight"))
    for i, s in enumerate(d["stages"], 1):
        keys(f"{i}단계", s, ("foes", "tip"), ("need", "grow"))
    if d.get("options"):
        out.append("options: 이 레시피에는 선택 항목이 없습니다. 비워 두거나 칸을 지우세요")
    return out


def check_rules(d: dict) -> dict[str, list[str]]:
    """숫자와 유닛의 앞뒤가 맞는가."""
    f, dat, why = fight.facts(), fight.dat(), {}
    put = lambda k: why.setdefault(k, [])
    if not str(d["concept"]).strip() or len(d["dilemmas"]) < 2:
        put("concept, dilemmas").append("컨셉 한 문장과 고민 두 가지 이상을 먼저 적으세요")
    people = d["players"] if number(put("players"), "players", d["players"], 1, 6) else 6
    if d["map"]["tileset"] not in TILESETS:
        put("map").append(f"tileset 은 {', '.join(TILESETS)} 가운데 하나입니다")
    if any(v not in SIZES for v in d["map"]["size"]):
        put("map").append(f"size 는 {SIZES} 가운데서 고릅니다")

    t, rows = d["tickets"], put("tickets")
    for key, low, high in (("start", 2, 20), ("each", 1, 10)):
        if not isinstance(t[key], list) or not t[key]:
            rows.append(f"{key} 는 사람 수마다의 목록입니다. 예: [6, 4, 4, 3]")
        else:
            for v in t[key]:
                number(rows, key, v, low, high)
    number(rows, "pity", t["pity"], 2, 5)

    rows, units = put("pool, blank"), [p["unit"] for p in d["pool"]]
    for u in units:
        if u not in f or f[u].get("pull") is False:
            rows.append(f"{u} 은 복권에 넣을 수 없습니다. NOTES 의 유닛 표에서 고르세요")
    if len(set(units)) < len(units):
        rows.append("같은 유닛이 두 번 있습니다. weight 를 더해 한 줄로 적으세요")
    if not 8 <= len(units) <= 20:
        rows.append(f"나오는 유닛은 8~20가지입니다 (지금 {len(units)}). 적으면 단계마다 답이 뻔하고, 많으면 외울 수 없습니다")
    for p in d["pool"]:
        number(rows, f"{p['unit']} 의 weight", p["weight"], 1, 12)
    if slots(d) not in SLOTS:
        rows.append(f"weight 와 blank 를 더하면 {slots(d)} 입니다. {', '.join(map(str, SLOTS))} 가운데 하나로 맞추세요")
    elif not .08 <= d["blank"] / slots(d) <= .3:
        rows.append(f"꽝이 {d['blank'] / slots(d):.0%} 입니다. 8~30% 로 두세요. 없으면 긁을 때 두근거리지 않고, 많으면 운에 끌려다닙니다")
    known = [p for p in d["pool"] if p["unit"] in f]
    air = sum(p["weight"] for p in known if fight.One(p["unit"], True, {}, {}).air or f[p["unit"]].get("spell"))
    if known and air < .4 * sum(p["weight"] for p in known):
        rows.append(f"하늘을 때리는 유닛이 {air / sum(p['weight'] for p in known):.0%} 뿐입니다. 40% 는 되어야 공중 단계에서 운만으로 지지 않습니다")
    weak = sum(p["weight"] for p in known if f[p["unit"]].get("support"))
    if weak > slots(d) * .1:
        rows.append(f"메딕과 디파일러는 혼자 못 싸워 꽝이나 같습니다. 모두 합쳐 10% 까지만 넣으세요 (지금 {weak / slots(d):.0%})")

    rows, trades = put("bonus"), d["bonus"]["trades"]
    number(rows, "kills", d["bonus"]["kills"], 4, 30)
    if not 2 <= len(trades) <= 3 or any(len(x) != 2 or min(x) < 1 for x in trades):
        rows.append("trades 는 [보너스 수, 복권 수] 가 2~3개입니다")
    else:
        rates = [gain / cost for cost, gain in trades]
        if [c for c, _ in trades] != sorted({c for c, _ in trades}) or trades[-1][0] > 4:
            rows.append("trades 는 드는 보너스가 적은 것부터 적고, 가장 많은 것이 4개 이하여야 합니다")
        if any(b <= a for a, b in zip(rates, rates[1:])):
            rows.append("trades: 보너스를 모아서 바꿀수록 하나당 복권이 많아야 합니다. 그래야 아낄 까닭이 생깁니다")
        if len(d["places"]["trades"]) != len(trades):
            rows.append(f"places.trades 가 {len(d['places']['trades'])}곳인데 trades 는 {len(trades)}개입니다")

    rows = put("pay, upgrades")
    number(rows, "pay.kills", d["pay"]["kills"], 1, 20)
    number(rows, "pay.ore", d["pay"]["ore"], 1, 500)
    number(rows, "pay.start", d["pay"]["start"], 0, 1000)
    up = d["upgrades"]
    if not 1 <= len(up["ids"]) <= len(LABS) or len(set(up["ids"])) < len(up["ids"]):
        rows.append(f"upgrades.ids 는 서로 다른 번호 1~{len(LABS)}개입니다")
    for u in up["ids"]:
        if u not in LABS:
            rows.append(f"업그레이드 {u} 은 쓸 수 없습니다. " + ", ".join(f"{k} {v[2]}" for k, v in LABS.items()))
            continue
        if not balance.takers(d, u):
            rows.append(f"{LABS[u][2]}({u}): 받는 유닛이 하나도 안 나옵니다. 빼세요")
    if not balance.mains(d):
        rows.append("받는 유닛이 15% 가 안 됩니다. upgrades.ids 에 많이 나오는 유닛의 업그레이드가 하나는 있어야 살 만합니다")
    for u, (lab, _, name) in LABS.items():      # 나온 유닛의 공업이나 방업이 안 되면 고장으로 보인다
        who = [called(d, p["unit"]) for p in known if u in fight.upgrades_of(p["unit"])[0] or u == fight.upgrades_of(p["unit"])[1]]
        if who and u not in up["ids"]:
            rows.append(f"{name}({u}): {', '.join(who)} 이 나오는데 살 수 없습니다. upgrades.ids 에 {u} 을 넣으세요")
    if all(u in LABS for u in up["ids"]):       # 파일런에서 멀면 전기가 끊겨 못 산다
        spots = [(b, x, y) for b, x, y in yard({**d, "places": {**d["places"], "yards": [[0, 0]]}}, 0)]
        for _, px, py in [k for k in spots if k[0] == "Protoss Pylon"]:
            if far := [b for b, x, y in spots if b.startswith("Protoss") and (abs(x - px) > 6 or abs(y - py) > 3.5)]:
                rows.append(f"{', '.join(far)} 이 파일런에서 멀어 전기가 안 들어옵니다. 프로토스 번호를 upgrades.ids 의 뒤쪽에 모으거나 yard_columns 를 바꾸세요")
    number(rows, "upgrades.cost", up["cost"], 1, 1000)
    number(rows, "upgrades.step", up["step"], 0, 1000)
    number(rows, "upgrades.max", up["max"], 1, 12)
    number(rows, "prep", d["prep"], 40, 240)

    rows, mine = put("units"), d["units"]
    fights = {*units, *(x for u in units if u in f for x in f[u].get("forms", ())), *(u for s in d["stages"] for u in s["foes"])}
    for role in ("ticket", "token", "starter"):
        u = mine[role]
        row = dat.get(u)
        if row is None:
            rows.append(f"{role}: 모르는 유닛입니다: {u}")
        elif row["flyer"] or row["speed"] == 0 or row["ai_human_idle"] != 2 or row["build_time"] == 0 and not row["hero"] and u != "Terran Civilian":
            rows.append(f"{role}: {u} 은 비콘까지 걸어가 가만히 서 있는 땅 유닛이 아닙니다")
        elif u in fights:
            rows.append(f"{role}: {u} 은 복권이나 적으로도 나옵니다. 이름이 섞이고 지는 때를 셀 수 없으니 다른 유닛으로 바꾸세요")
        elif u in ("Terran SCV", "Zerg Drone", "Protoss Probe"):
            rows.append(f"{role}: 일꾼은 쓸모없는 건물 짓기 버튼이 뜹니다")
    if len({mine[r] for r in ("ticket", "token", "starter")}) < 3:
        rows.append("ticket, token, starter 는 서로 다른 유닛이어야 합니다")

    rows = put("stages")
    if not 12 <= len(d["stages"]) <= 30:
        rows.append(f"단계는 12~30개입니다 (지금 {len(d['stages'])})")
    for i, s in enumerate(d["stages"], 1):
        if not s["foes"]:
            rows.append(f"{i}단계: 적이 없습니다")
        for u, n in s["foes"].items():
            if u not in f or f[u].get("foe") is False:
                rows.append(f"{i}단계: {u} 은 적으로 쓸 수 없습니다. NOTES 의 유닛 표에서 고르세요")
            number(rows, f"{i}단계 {u}", n, 1, 40)
        if len(s["foes"]) > 3:
            rows.append(f"{i}단계: 적은 세 종류까지입니다. 많으면 임무 창에서 한눈에 안 들어옵니다")
        if "grow" in s:
            number(rows, f"{i}단계 grow", s["grow"], 0, 2, whole=False)
        if not why.get("tickets") and (most := max(sum(balance.crowd(d, s, k).values()) for k in range(1, people + 1))) > 80:
            rows.append(f"{i}단계: 사람이 많으면 적이 {most}마리입니다. 80마리까지여야 한곳에 다 나옵니다. foes 의 수나 grow 를 줄이거나 더 센 적으로 바꾸세요")
    kinds = [frozenset(s["foes"]) for s in d["stages"]]
    if len(set(kinds)) < len(kinds) * .7:
        rows.append("적의 구성이 너무 자주 되풀이됩니다. 종류의 조합이 단계 수의 70% 는 되어야 합니다")
    if any(a == b for a, b in zip(kinds, kinds[1:])):
        rows.append("바로 앞 단계와 적의 종류가 같은 단계가 있습니다. 미리 보고 준비할 것이 없습니다")
    flying = [i for i, s in enumerate(d["stages"], 1) if all(u in dat and dat[u]["flyer"] for u in s["foes"])]
    if not .1 <= len(flying) / len(d["stages"]) <= .35:
        rows.append(f"공중 적만 나오는 단계가 {len(flying)}개입니다. 단계 수의 10~35% 로 두어야 아낄 까닭과 고민이 생깁니다")
    crowds = [sum(s["foes"].values()) for s in d["stages"]]
    for good, what in ((max(crowds) >= 8, "떼로 오는 단계(혼자일 때 8마리 이상)"), (min(crowds) <= 2, "센 것 한둘만 오는 단계(혼자일 때 1~2마리)")):
        if not good:
            rows.append(f"{what}가 없습니다. 하나는 넣으세요")
    for u, own in (d.get("stats") or {}).items():
        if u not in f:
            put("stats").append(f"모르는 유닛입니다: {u}")
            continue
        for k, v in own.items():
            if k not in ("hp", "shields", "armor"):
                put("stats").append(f"{u}.{k} 는 고칠 수 없습니다. hp, shields, armor 만 됩니다")
            else:
                number(put("stats"), f"{u}.{k}", v, 1 if k == "hp" else 0, 9999 if k != "armor" else 100)
    if d.get("skill", "보통") not in ("서툶", "보통", "잘함"):
        put("skill").append("skill 은 서툶, 보통, 잘함 가운데 하나입니다")
    return {k: v for k, v in why.items() if v}


def check_text(d: dict) -> list[str]:
    out, t = [], d["text"]
    rows = [(k, t[k], may, top) for k, (may, top) in TEXT.items()]
    rows += [(f"names.{k}", t["names"].get(k, ""), ("cost", "gain") if k == "trade" else (), 24) for k in NAMES]
    rows += [(f"forces.{k}", v, (), 20) for k, v in t["forces"].items()]
    rows += [(f"briefing[{i}]", v, (), 160) for i, v in enumerate(t["briefing"])]
    rows += [(f"unit_names.{k}", v, (), 16) for k, v in t.get("unit_names", {}).items()]
    rows += [(f"{i}단계 tip", s["tip"], (), 60) for i, s in enumerate(d["stages"], 1)]
    for key, value, may, top in rows:
        if not isinstance(value, str) or not "".join(c for c in value if ord(c) >= 32).strip():
            out.append(f"{key} 이 비었습니다")
            continue
        if re.search(r"[을를이가은는과와]\([을를이가은는과와]\)|\(으\)로", value):
            out.append(f"{key}: 조사를 둘 다 적었습니다. 받침에 맞게 하나만 쓰세요")
        if any(ord(c) < 32 and c not in COLORS for c in value):
            out.append(f"{key}: 쓸 수 없는 색 글자가 있습니다. \\u0002 \\u0003 \\u0004 \\u0006 \\u0007 만 됩니다")
        if left := set(re.findall(r"\{(\w*)\}", value)) - set(may) - set(FIXED):
            out.append(f"{key}: 모르는 자리표 {', '.join(sorted(left))}")
        if (n := len(re.sub(r"[\x00-\x1f]|\{\w*\}", "", value))) > top:
            out.append(f"{key}: {n}자입니다. {top}자까지로 줄이세요")
        if re.search(r"\d\s*(초|분)(?![가-힣])", value) and key != "description":
            out.append(f"{key}: 시간을 숫자로 적지 마세요. 화면의 시계는 실제 초보다 빨리 줄어듭니다")
    for key, must in (("stage", ("foes", "next")), ("trade", ("cost", "gain")), ("won_unit", ("name",))):
        out += [f"{key} 에 {{{k}}} 가 있어야 합니다" for k in must if f"{{{k}}}" not in str(t[key])]
    if not all(c in str(t["goal"]) for c in "\x06\x07") or "\x03" not in str(t["stage"]):
        out.append("임무 창의 글에 색이 없습니다. stage 의 제목은 노랑(\\u0003), goal 의 이기는 조건은 초록(\\u0007), 지는 조건은 빨강(\\u0006)으로 적으세요")
    if sum(any(c in str(s["tip"]) for c in "\x03\x04\x06\x07") for s in d["stages"]) < len(d["stages"]) * .7:
        out.append("tip 에 색이 거의 없습니다. 좋은 유닛은 흰색(\\u0004), 할 일은 노랑(\\u0003)으로 한 곳만 띄우고 \\u0002 로 돌아오세요")
    if not 3 <= len(t["briefing"]) <= 8:
        out.append("briefing 은 3~8칸입니다")
    if not re.search("업그레이드|강화|공업|방업", " ".join([*map(str, t["briefing"]), str(t["intro"])])):
        out.append("briefing 이나 intro 에 업그레이드 안내가 없습니다. 무엇으로 어디서 사는지, 끝까지 남는다는 것을 적으세요")
    tips = [s["tip"] for s in d["stages"]]
    if len(set(tips)) < len(tips):
        out.append("같은 tip 이 있습니다. 단계마다 그 적에게 맞는 말을 적으세요")
    return out


# --- 예시를 베꼈는가 ---

def trace(d: dict) -> dict[str, set]:
    """견줄 것들. 구도는 뒤집거나 돌려도 같은 것으로 본다."""
    (w, h), pl = d["map"]["size"], d["places"]
    pts = [pl[k] for k in ("start", "foe", "home", "scratch", "go", "odds")] + pl["trades"]
    spots = [(round(x / w, 1), round(y / h, 1)) for x, y in pts]
    ways = [lambda x, y: (x, y), lambda x, y: (1 - x, y), lambda x, y: (x, 1 - y), lambda x, y: (1 - x, 1 - y)]
    ways += [lambda x, y, g=g: g(y, x) for g in ways[:4]]
    text = [v for v in [*(d["text"][k] for k in TEXT), *d["text"]["briefing"], *(s["tip"] for s in d["stages"])]]
    return {"places": [frozenset((i, *(round(v, 1) for v in g(*s))) for i, s in enumerate(spots)) for g in ways],
            "단계": {(f"{i}단계", u) for i, s in enumerate(d["stages"], 1) for u in s["foes"]},
            "복권": {(p["unit"], p["weight"]) for p in d["pool"]},
            "글": {re.sub(r"[\W\x00-\x1f]|\{\w*\}", "", v) for v in text if len(v) > 8}}


def check_fresh(d: dict, folder: str) -> list[str]:
    """예시와 너무 닮았는가. 예시 자신은 봐준다."""
    out, mine = [], trace(d)
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
        path = os.path.join(folder, name)
        if not name.endswith(".json"):
            continue
        other = load(path)
        if "places" not in other or other["concept"] == d["concept"] and other["text"]["title"] == d["text"]["title"]:
            continue
        theirs = trace(other)
        for k, top in (("단계", .4), ("복권", .5), ("글", .2)):
            same = len(mine[k] & theirs[k]) / max(1, len(mine[k]))
            if same > top:
                both = sorted(" ".join(map(str, x)) if isinstance(x, tuple) else x[:20] for x in mine[k] & theirs[k])
                out.append(f"{name}: {k}이 {same:.0%} 같습니다 ({top:.0%} 까지). 예시는 꼴을 보는 것이니 새로 정하세요. 겹친 것: {', '.join(both[:12])}")
        same = max(len(g & theirs["places"][0]) for g in mine["places"]) / len(theirs["places"][0])
        if same > .6:
            out.append(f"{name}: 자리가 {same:.0%} 같습니다. 뒤집거나 돌린 것도 같은 것으로 봅니다. 구도를 새로 그리세요")
    return out


def check(d: dict, folder: str | None = None) -> None:
    """걸리는 것을 모두 모아 한 번에 알린다."""
    bad = shape(d)
    if bad:
        raise Rejected({"칸": bad})
    why = check_rules(d)
    why["text"] = check_text(d)
    if folder:
        why["예시와 닮은 곳"] = check_fresh(d, folder)
    if any(why.values()):
        raise Rejected(why)


def ready(d: dict) -> dict:
    """손대도 되는 사본."""
    return copy.deepcopy(d)
