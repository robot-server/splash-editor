"""설계 파일(JSON)을 읽어 빠진 칸을 알려 주고, 셈하지 않고도 알 수 있는 잘못을 걸러 낸다. 칸의 뜻은 NOTES.md 에 있다."""
from __future__ import annotations

import copy
import json
import math
import os
import re

import army

STARTER = "Terran Civilian"          # 출전 비콘으로 보내는 유닛. 제자리에서 기다린다
TOKEN = "Data Disc"                  # 선택 항목 치료권. 가진 수만큼 상점 구석에 쌓인다
LIMIT = {"players": (1, 6), "rounds": (3, 60), "goods": (2, 16), "crowd": 40}
LEVELS = ("쉬움", "보통", "어려움", "아주 어려움")
BEND = {"mono": "한 유닛이나 한 종족만 사도 깨지는 맵을 만든다", "similar": "예시와 비슷해도 만든다", "bare": "바닥이 한 가지인 싸움터를 그대로 만든다"}
KEYS = {
    "": ({"concept", "dilemmas", "level", "players", "rules", "sounds", "land", "units", "shop", "start_gas", "rounds", "text"}, {"options", "pay", "bend"}),
    "rules": ({"win", "lives", "prep", "limit", "watch", "light", "board"}, {"retry_gas"}),
    "shop": ({"goods", "upgrades", "extras"}, {"supply"}),
    "land": ({"size", "tileset", "base", "seed", "seat", "seats", "shop", "shops"}, {"ground", "dress"}),
    "land.seat": ({"size", "floor", "shape", "muster", "front", "foe"}, {"holes", "paint", "gates"}),
    "land.shop": ({"size", "floor", "shape", "wait", "go"}, {"terran", "zerg", "protoss", "overlords", "places", "paint", "heal", "hire", "vault"}),
    "text": ({"title", "description", "forces", "briefing", "goal", "intro", "next", "foe", "cleared", "no_cross", "no_army",
              "empty", "lost", "broke", "won", "starter", "beacons"},
             {"wait", "board", "then", "wave", "retry", "hurry", "late", "soon", "short", "price", "reward", "flawless",
              "pass_got", "pass_short", "healed", "hired", "token"}),
}
RULES = {"win": ("together", "race"), "watch": ("after", "always", "never"), "light": ("field", "none"), "board": ("round", "gas", "kills", "none")}
SOUNDS = ("start", "wave", "clear", "win", "lose")
UNIT = {"unit", "name", "hp", "shields", "armor", "damage", "bonus", "air_damage", "air_bonus", "siege"}
SLOTS = {"next": {"number", "last", "foes", "hint"}, "foe": {"name", "count"}, "cleared": {"gas", "number", "last"}, "won": {"last"},
         "goal": {"last"}, "intro": {"gas", "last"}, "board": {"last"}, "briefing": {"last", "gas"}, "pass_got": set(), "then": {"foes"},
         "wave": {"foes"}, "retry": {"left", "gas"}, "hurry": {"seconds"}, "soon": {"seconds"}, "short": {"name", "price"},
         "reward": {"units"}, "flawless": {"gas"},
         "pass_short": {"heal", "hire"}, "hired": {"name", "hire"}, "healed": {"heal"}, "description": {"last"}}
COLORS = "\x02\x03\x04\x06\x07\n"


class Rejected(ValueError):
    """품질 기준에 못 미치는 설계. {고칠 칸: 까닭들}."""

    def __init__(self, why: dict):
        why = {k: v for k, v in why.items() if v}
        super().__init__("이 설계로는 맵을 만들지 않습니다." + "".join(
            f"\n[{part}]" + "".join("\n- " + w for w in rows) for part, rows in why.items()))
        self.why = why


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        try:
            raw = json.load(f)
        except json.JSONDecodeError as e:
            raise Rejected({"설계 파일": [f"JSON 이 깨졌습니다: {e}"]}) from None
    return prepare(raw, os.path.realpath(path))


def _shape(d: dict) -> list[str]:
    out = []
    for where, (need, may) in KEYS.items():
        row = d
        for part in filter(None, where.split(".")):
            row = row.get(part) if isinstance(row, dict) else None
        if not isinstance(row, dict):
            out.append(f"{where} 칸이 없습니다")
            continue
        name = (where + ".") if where else ""
        out += [f"{name}{k} 칸이 없습니다" for k in sorted(need - set(row))]
        out += [f"{name}{k} 는 모르는 칸입니다" for k in sorted(set(row) - need - may) if not k.startswith("_")]
    return out


def prepare(raw: dict, path: str = "") -> dict:
    """빠진 능력치를 설치본 값으로 채우고 셈에 쓸 칸(cost, lines, room, field)을 더한다."""
    d = copy.deepcopy(raw)
    why = _shape(d)
    if why:
        raise Rejected({"설계 파일의 칸 (NOTES 의 '설계 파일 형식')": why})
    d["_path"], d["_raw"] = path, raw
    for k in ("options", "pay", "bend"):
        d.setdefault(k, {})
    d["shop"].setdefault("supply", {})
    units, table, why = d["units"], army.stats(), []
    for key, u in units.items():
        bad = set(u) - UNIT
        if bad or "unit" not in u or "name" not in u:
            why.append(f"units.{key}: unit 과 name 은 꼭 적고, 다른 칸은 {', '.join(sorted(UNIT))} 만 씁니다" + (f" (모르는 칸 {sorted(bad)})" if bad else ""))
            continue
        row = table.get(u["unit"])
        if row is None:
            why.append(f"units.{key}: 모르는 유닛입니다: {u['unit']} (splash-cli unit types 의 영어 이름)")
            continue
        for k, low, high in (("hp", 1, 9999), ("shields", 0, 9999), ("armor", 0, 100)):
            u.setdefault(k, row[k])
            if type(u[k]) is not int or not low <= u[k] <= high:
                why.append(f"units.{key}.{k} 는 {low}~{high} 사이 정수입니다(지금 {u[k]})")
        g = army.guns(u["unit"])
        ground, air = g.get("ground"), g.get("air")
        first = ground or air
        if "damage" in u and not first:
            why.append(f"units.{key}: 때리지 않는 유닛이라 damage 를 적을 수 없습니다")
        elif first:
            kind = "ground" if ground else "air"
            u["ground_damage"] = (u.get("damage", first[f"{kind}_damage"]), u.get("bonus", first[f"{kind}_bonus"]))
            u["air_damage_"] = u["ground_damage"]
            if ground and air and ground["ground_weapon"] != air["air_weapon"]:      # 하늘을 때리는 무기가 따로 있다
                u["air_damage_"] = (u.get("air_damage", air["air_damage"]), u.get("air_bonus", air["air_bonus"]))
            elif "air_damage" in u:
                why.append(f"units.{key}: 땅과 하늘을 같은 무기로 쏴서 air_damage 를 따로 못 적습니다")
        if u["unit"].endswith("(Tank Mode)") and u["unit"] in army.GOODS:
            far = army.by_id(army.SIEGE + 1)
            u["siege"] = tuple(u.get("siege", (far["ground_damage"], far["ground_bonus"])))
        u["air_damage"] = u.pop("air_damage_", (0, 0))
    same: dict = {}
    for key, u in units.items():
        same.setdefault(u.get("unit"), []).append(key)
    why += [f"units: {', '.join(keys)} 가 같은 유닛({name})입니다. 능력치와 이름은 유닛 종류마다 하나라 한 칸으로 합치세요"
            for name, keys in same.items() if len(keys) > 1]
    if why:
        raise Rejected({"units": why})
    why = _shop(d)
    if why:
        raise Rejected({"shop": why})
    seat = d["land"]["seat"]
    mid = lambda b: (b[0] + b[2] / 2, b[1] + b[3] / 2)
    # 사람은 막힌 앞쪽(front)의 문턱까지 나가서 맞는다. 모의는 그 사이의 4분의 3을 싸움이 벌어지는 거리로 본다
    a, b = mid(seat["muster"]), mid(seat["foe"])
    turn = math.atan2(b[1] - a[1], b[0] - a[0])
    d["gates"] = {}                                   # 나오는 자리마다 우리 자리에서 본 방향과 거리. 앞(foe)이 (거리, 0) 이다
    for name, box in {"foe": seat["foe"], **seat.get("gates", {})}.items():
        x, y = mid(box)[0] - a[0], mid(box)[1] - a[1]
        d["gates"][name] = tuple(round(v * 24, 1) for v in (x * math.cos(turn) + y * math.sin(turn), y * math.cos(turn) - x * math.sin(turn)))
    d["field"] = (_width(d), math.dist(mid(seat["muster"]), mid(seat["foe"])) * 32 * .75)
    return d


def _width(d: dict) -> float:
    """싸움터의 대략의 너비(픽셀): 걷는 넓이를 두 자리 사이의 길이로 나눈다."""
    import land
    seat = d["land"]["seat"]
    cells = land.cells(seat["shape"], seat["size"], d["land"]["seed"]) - land.cells(seat.get("holes", {}).get("shape", []), seat["size"], d["land"]["seed"])
    xs, ys = [c[0] for c in cells] or [0], [c[1] for c in cells] or [0]
    return max(6, len(cells) / max(1, max(xs) - min(xs), max(ys) - min(ys))) * 32


def _shop(d: dict) -> list[str]:
    """파는 것을 하나의 꼴로 바꾼다. d 에 cost(파는 것), made(건물에서 뽑는 유닛 -> 파는 것), value(유닛 하나의 값어치),
    lines(강화), extras(한 번 하면 끝나는 업그레이드 -> 값, 0 은 처음부터), room(종족마다 인구) 을 넣는다."""
    units, why, cost, lines, S = d["units"], [], {}, {}, d["shop"]
    for g in S["goods"]:
        if type(g.get("price")) is not int or not 1 <= g["price"] <= 5000:
            why.append(f"goods 의 price 는 1~5000 사이 정수입니다: {g}")
            continue
        if set(g) == {"pack", "name", "price", "at"}:
            pack = [tuple(p) for p in g["pack"]]
            key, name = "세트 " + g["name"], g["name"]
        elif set(g) in ({"unit", "price"}, {"unit", "price", "at"}):
            pack = [(g["unit"], 1)]
            key, name = g["unit"], units.get(g["unit"], {}).get("name")
        else:
            why.append(f"goods 는 {{unit, price}}(건물에서 뽑음), {{unit, price, at}}(비콘), {{pack: [[이름표, 수], …], name, price, at}}(비콘에서 세트) 가운데 하나입니다: {g}")
            continue
        lost = [k for k, n in pack if k not in units or type(n) is not int or not 1 <= n <= 12]
        if lost or not pack:
            why.append(f"goods: units 에 없는 이름이거나 수가 1~12 가 아닙니다: {lost or g}")
            continue
        if key in cost:
            why.append(f"goods: {name} 을 두 번 팝니다")
            continue
        fact = army.GOODS.get(units[pack[0][0]]["unit"])
        if "at" not in g and not fact:
            why.append(f"{units[pack[0][0]]['unit']} 은 건물에서 못 뽑습니다. at 을 적어 비콘으로 파세요. 건물에서 뽑는 유닛: {', '.join(army.GOODS)}")
            continue
        for k, _ in pack:
            row = army.stats()[units[k]["unit"]]
            if units[k]["unit"] != "Terran Medic" and (not army.guns(units[k]["unit"]) or row["id"] > 104 or units[k]["unit"] == "Zerg Scourge"):
                why.append(f"{units[k]['unit']} 은 팔 수 없습니다. 총이나 칼로 싸우는 유닛만 승산을 잽니다. 마법 유닛, 리버와 캐리어, 자폭하는 유닛, 건물은 안 됩니다")
        by = "at" not in g
        if by:
            pack = [(pack[0][0], fact.get("pair", 1))]
        rows = [army.stats()[units[k]["unit"]] for k, _ in pack]
        need = {n for k, _ in pack for r in [army.stats()[units[k]["unit"]]]
                for n in (*(g_[f"{s}_dmg_upgrade"] for s, g_ in army.guns(units[k]["unit"]).items()), r["armor_upgrade"]) if n in army.LINES}
        cost[key] = {"name": name, "price": g["price"], "units": pack, "at": g.get("at"), "race": fact["race"] if by else None,
                     "supply": sum(r["supply"] / 2 * n for r, (_, n) in zip(rows, pack)), "pair": sum(n for _, n in pack), "lines": sorted(need)}
    low, high = LIMIT["goods"]
    if not low <= len(cost) <= high:
        why.append(f"파는 것은 {low}~{high}가지입니다(지금 {len(cost)})")
    for u in S["upgrades"]:
        if set(u) != {"line", "name", "price", "more", "max"} or u["line"] not in army.LINES:
            why.append(f"upgrades 는 {{line, name, price, more, max}} 이고 line 은 {', '.join(map(str, army.LINES))} 가운데 하나입니다: {u}")
            continue
        if not (1 <= u["max"] <= 20 and u["price"] >= 1 and u["more"] >= 0):
            why.append(f"강화 {u['name']}: price 는 1 이상, more 는 0 이상, max 는 1~20 입니다")
        if not any(u["line"] in c["lines"] for c in cost.values()):
            why.append(f"강화 {u['name']}({u['line']}번) 을 받는 유닛을 팔지 않습니다. 쓸모없는 버튼이 됩니다")
        lines[u["line"]] = u
    for c in cost.values():
        c["lines"] = [n for n in c["lines"] if n in lines]
    d["cost"], d["lines"] = cost, lines
    d["made"] = {c["units"][0][0]: c for c in cost.values() if not c["at"]}
    d["value"] = {}
    for c in sorted(cost.values(), key=lambda c: len(c["units"])):
        for k, _ in c["units"]:
            d["value"].setdefault(k, c["price"] / c["pair"])
    # 한 번 하면 끝나는 업그레이드
    can = {x for x, (*_, who, _lab, _what) in army.EXTRAS.items() if any(units[k]["unit"] in who for k in d["value"])}
    want = S["extras"]
    if want == "ready":
        want = {x: "ready" for x in can}
    if not isinstance(want, dict) or set(want) != can or any(v not in ("ready", "none") and (type(v) is not int or v < 1) for v in want.values()):
        why.append("extras 는 \"ready\"(모두 처음부터 됨)이거나, 파는 유닛이 받는 것마다 \"ready\"·\"none\"(안 됨)·값(가스로 삼)을 적습니다. "
                   f"이 상점에서는 {', '.join(sorted(can)) or '없음(빈 {})'}" + (f" (모르는 것 {sorted(set(want) - can)})" if isinstance(want, dict) and set(want) - can else ""))
        want = {}
    d["extras"] = {x: 0 if v == "ready" else v for x, v in want.items() if v != "none"}
    room = d["room"] = {r: 0 for r in army.RACES}
    for race, name in army.RACES.items():
        mine = [c for c in d["made"].values() if c["race"] == race]
        n = S["supply"].get(race, 0)
        if not mine:
            if race in S["supply"]:
                why.append(f"supply.{race}: {name} 유닛을 건물에서 안 뽑습니다. 빼세요")
            continue
        room[race] = n
        if type(n) is not int or n % 8 or not 8 <= n <= 200:
            why.append(f"supply.{race} 는 8~200 사이의 8의 배수입니다. 게임이 인구 건물 하나에 8씩 줍니다(지금 {n})")
        elif max(c["supply"] for c in mine) > n:
            why.append(f"supply.{race} {n} 로는 {max(mine, key=lambda c: c['supply'])['name']} 을 하나도 못 삽니다")
    if room["zerg"]:
        room["zerg"] += hives(d)                      # 하이브 하나가 1씩 더 준다
    return why


def hives(d: dict) -> int:
    """저그를 뽑으면 애벌레가 모자라지 않게 여럿, 강화만 하면 하나."""
    spot = d["land"]["shop"].get("zerg") or {}
    return spot.get("hives", 3) if any(c["race"] == "zerg" for c in d["made"].values()) else 1


def waves(r: dict) -> list[tuple]:
    """라운드를 [(앞 무리 뒤 몇 초. None 이면 앞 무리를 다 잡은 뒤, 적 목록)] 으로."""
    return [(0, r["foes"])] + [(None if w["after"] == "clear" else w["after"], w["foes"]) for w in r.get("more", [])]


def every_foe(r: dict) -> list[dict]:
    return [f for _, foes in waves(r) for f in foes]


def owned(d: dict) -> set:
    """사람이 가질 수 있는 유닛의 이름표. 사는 것, 보상, 용병."""
    opt = d["options"].get("passes")
    return set(d["value"]) | {k for r in d["rounds"] for k, _ in r.get("reward", {}).get("units", [])} | ({opt["unit"]} if opt else set())


def rules(d: dict) -> dict:
    """맵이 안 돌아가거나 놀 수 없게 되는 것."""
    why: dict = {k: [] for k in ("level, bend", "players", "rules", "rounds", "units", "pay", "options.passes", "concept, dilemmas")}
    low, high = LIMIT["players"]
    if type(d["players"]) is not int or not low <= d["players"] <= high:
        why["players"].append(f"players 는 {low}~{high} 입니다")
    if not str(d["concept"]).strip() or len(d["dilemmas"]) < 2:
        why["concept, dilemmas"].append("컨셉 한 문장과 고민 두 가지 이상을 먼저 적으세요")
    if d["level"] not in LEVELS:
        why["level, bend"].append(f"level 은 {', '.join(LEVELS)} 가운데 하나입니다")
    for k, v in d["bend"].items():
        if k not in BEND or not str(v).strip():
            why["level, bend"].append(f"bend.{k}: 풀 수 있는 것과 사용자가 한 말을 적습니다. " + ", ".join(f"{a}({b})" for a, b in BEND.items()))
    R, bad = d["rules"], why["rules"]
    for k, may in RULES.items():
        if R[k] not in may:
            bad.append(f"rules.{k} 는 {', '.join(may)} 가운데 하나입니다")
    for k, what in (("prep", "사는 시간. 지나면 저절로 시작한다"), ("limit", "한 라운드의 시간 제한")):
        if type(R[k]) is not int or R[k] and not 20 <= R[k] <= 900:
            bad.append(f"rules.{k} 는 20~900 초이거나 0(없음)입니다({what})")
    if type(R["lives"]) is not int or not 1 <= R["lives"] <= 9:
        bad.append("rules.lives 는 1~9 입니다. 1 이면 전멸하는 순간 집니다")
    elif (R["lives"] > 1) != ("retry_gas" in R):
        bad.append("rules.retry_gas(다시 할 때 받는 가스)는 lives 가 2 이상일 때만 적습니다")
    elif R["lives"] > 1 and (type(R["retry_gas"]) is not int or R["retry_gas"] < min(c["price"] for c in d["cost"].values())):
        bad.append("rules.retry_gas 로 가장 싼 유닛도 못 삽니다. 다시 할 수가 없습니다")
    if not isinstance(d["sounds"], dict) or set(d["sounds"]) - set(SOUNDS):
        why["rules"].append(f"sounds 는 {', '.join(SOUNDS)} 가운데 소리를 낼 때만 적는 표입니다. 소리가 없으면 {{}}")
    rows, bad = d["rounds"], why["rounds"]
    low, high = LIMIT["rounds"]
    if not low <= len(rows) <= high:
        bad.append(f"라운드는 {low}~{high}개입니다(지금 {len(rows)})")
    if type(d["start_gas"]) is not int or d["start_gas"] < 1:
        bad.append("start_gas 는 1 이상 정수입니다")
    seen, foes = {}, set()
    for n, r in enumerate(rows, 1):
        extra = set(r) - {"gas", "foes", "more", "reward", "hint"}
        if extra or not r.get("foes") or "hint" not in r:
            bad.append(f"{n}라운드: gas, foes, hint 를 적습니다. 더 적을 수 있는 것은 more, reward" + (f" (모르는 칸 {sorted(extra)})" if extra else ""))
            continue
        if n < len(rows) and (type(r.get("gas")) is not int or r["gas"] < 0):
            bad.append(f"{n}라운드: 깨면 받는 gas 를 0 이상 정수로 적으세요")
        if n == len(rows) and ("gas" in r or "reward" in r):
            bad.append("마지막 라운드의 gas 와 reward 는 쓸 데가 없으니 빼세요")
        if any(set(w) != {"after", "foes"} or not w["foes"] or w["after"] != "clear" and (type(w["after"]) is not int or not 3 <= w["after"] <= 300) for w in r.get("more", [])):
            bad.append(f"{n}라운드: more 는 [{{after, foes}}] 이고 after 는 3~300 초이거나 \"clear\"(앞 무리를 다 잡으면)입니다")
            continue
        how: dict = {}
        for _, group in waves(r):
            for f in group:
                if set(f) - {"unit", "count", "gate", "move"} or f.get("unit") not in d["units"] or type(f.get("count")) is not int or f["count"] < 1:
                    bad.append(f"{n}라운드: 적은 {{unit, count}} 이고 unit 은 units 의 이름입니다. gate 와 move 도 적을 수 있습니다: {f}")
                    continue
                if f.get("gate", "foe") not in d["gates"]:
                    bad.append(f"{n}라운드: {f['gate']} 은 land.seat.gates 에 없습니다")
                if f.get("move", "hunt") not in ("hunt", "stand"):
                    bad.append(f"{n}라운드: move 는 hunt(우리를 찾아온다)나 stand(나온 자리에서 기다린다)입니다")
                how.setdefault(f["unit"], set()).add(f.get("move", "hunt"))
                foes.add(f["unit"])
            total = sum(f.get("count", 0) for f in group)
            if total > LIMIT["crowd"]:
                bad.append(f"{n}라운드: 한 무리에 적 {total}마리는 한꺼번에 못 나옵니다({LIMIT['crowd']}마리까지). more 로 나누세요")
        for k in (k for k, v in how.items() if len(v) > 1):
            bad.append(f"{n}라운드: {k} 가 hunt 와 stand 를 함께 합니다. 움직임은 라운드 안에서 유닛 종류마다 하나입니다")
        gift = r.get("reward", {})
        if set(gift) - {"units", "heal"} or any(k not in d["units"] or type(c) is not int or not 1 <= c <= 12 for k, c in gift.get("units", [])):
            bad.append(f"{n}라운드: reward 는 {{units: [[이름표, 수], …], heal: true}} 입니다")
        mark = json.dumps([r["foes"], r.get("more")], sort_keys=True)
        if mark in seen:
            bad.append(f"{n}라운드가 {seen[mark]}라운드와 같습니다")
        seen[mark] = n
    if set(d["pay"]) - {"kills", "flawless"} or "kills" in d["pay"] and set(d["pay"]["kills"]) != {"points", "gas"}:
        why["pay"].append("pay 는 {kills: {points, gas}, flawless: 가스} 입니다. 하나만 적어도 됩니다")
    elif d["pay"] and not all(type(v) is int and v >= 1 for v in (*d["pay"].get("kills", {}).values(), d["pay"].get("flawless", 1))):
        why["pay"].append("pay 의 points, gas, flawless 는 1 이상 정수입니다")
    if "flawless" in d["pay"] and len(owned(d)) > 12:
        why["pay"].append("flawless 는 가질 수 있는 유닛이 12종까지일 때만 셀 수 있습니다")
    guns: dict = {}
    for key, u in d["units"].items():
        if key in foes:
            fault = army.foe_fault(u["unit"])
            if fault:
                why["units"].append(f"{key}({u['unit']}) 는 적으로 못 씁니다. {fault}")
        if u["unit"] == STARTER:
            why["units"].append(f"{STARTER} 은 출전시키는 유닛이라 다른 일에 못 씁니다")
        for kind, g in army.guns(u["unit"]).items():
            guns.setdefault(g[f"{kind}_weapon"], {}).setdefault(tuple(u[f"{kind}_damage"]), []).append(key)
        if key not in foes | owned(d):
            why["units"].append(f"{key} 를 팔지도 주지도 않고 적으로도 안 씁니다. 빼세요")
    for weapon, rows_ in guns.items():
        if len(rows_) > 1:
            why["units"].append(f"{', '.join(k for v in rows_.values() for k in v)} 는 무기({weapon}번)를 함께 써서 damage, bonus 가 같아야 합니다")
    shoots = any(army.guns(d["units"][k]["unit"]).get("air") for k in d["value"])
    for n, r in enumerate(rows, 1):
        if not shoots and any(army.stats()[d["units"][f["unit"]]["unit"]]["flyer"] for f in (every_foe(r) if r.get("foes") else []) if f.get("unit") in d["units"]):
            bad.append(f"{n}라운드에 공중 적이 오는데 하늘을 쏘는 유닛을 하나도 안 팝니다")
            break
    _options(d, why["options.passes"])
    return why


def notes(d: dict) -> list[str]:
    """거절할 것은 아니지만 알고 만들어야 하는 것."""
    out, rows, stat = [], d["rounds"], army.stats()
    fly = lambda k: stat[d["units"][k]["unit"]]["flyer"]
    foes = {f["unit"] for r in rows for f in every_foe(r)}
    if not any(map(fly, foes)):
        idle = [c["name"] for c in d["cost"].values() if all(not army.guns(d["units"][k]["unit"]).get("ground") for k, _ in c["units"]) and "Medic" not in d["units"][c["units"][0][0]]["unit"]]
        out.append("공중 적이 없습니다. 하늘을 쏘는 것이 장점인 유닛은 값을 낮추세요" + (f". {', '.join(idle)} 은 쏠 것이 없습니다" if idle else ""))
    if len(foes) < 4:
        out.append(f"적이 {len(foes)}종입니다. 수나 나오는 방식이 바뀌지 않으면 무엇을 살지 고를 까닭이 적습니다")
    if not 12 <= len(rows) <= 30:
        out.append(f"{len(rows)}라운드입니다. 짧으면 쌓아 가는 맛이 적고, 길면 한 번 진 것이 아픕니다")
    pays = [r.get("gas", 0) for r in rows[:-1]]
    if pays and max(pays) > 6 * max(1, min(pays)):
        out.append(f"라운드마다 주는 gas 가 {min(pays)}~{max(pays)} 로 크게 벌어집니다")
    if d["bend"].get("mono") is None and len({c["race"] for c in d["made"].values()}) == 1 and not any(c["at"] for c in d["cost"].values()):
        out.append("한 종족만 팝니다. 종족을 섞는 재미 대신 유닛끼리의 상성이 뚜렷해야 합니다")
    ghost = [d["units"][k]["name"] for k in sorted(foes | owned(d)) if stat[d["units"][k]["unit"]]["permanent_cloak"]]
    if ghost:
        out.append(f"숨는 유닛({', '.join(ghost)})은 서로 시야를 나눠 늘 보이게 합니다. 숨는 것은 겉모습뿐입니다")
    air = [d["units"][k]["name"] for k in sorted(owned(d)) if fly(k)]
    if air:
        safe = [str(n) for n, r in enumerate(rows, 1) if not any(army.guns(d["units"][f["unit"]]["unit"]).get("air") for f in every_foe(r))]
        out.append(f"하늘을 나는 내 유닛({', '.join(air)})은 물이나 벽 위에서 쏠 수 있습니다. 모의는 이 이득을 모릅니다"
                   + (f". {', '.join(safe)}라운드에는 하늘을 쏘는 적이 없어 거저 깨집니다" if safe else ""))
    if any(f.get("move") == "stand" for r in rows for f in every_foe(r)):
        out.append("서 있는 적은 사거리가 긴 유닛으로 하나씩 꾀어낼 수 있습니다. 모의보다 쉽습니다")
    a = d["gates"]
    out += [f"gates.{k} 가 우리 자리에서 {math.hypot(*v) / 24:.0f}칸입니다. 나오자마자 맞습니다" for k, v in a.items() if math.hypot(*v) < 14 * 24]
    if d["land"]["seat"].get("gates") and not any(f.get("gate") for r in rows for f in every_foe(r)):
        out.append("land.seat.gates 를 적었는데 거기서 나오는 적이 없습니다")
    if "zerg" in d["land"]["shop"] and any(c["race"] == "zerg" for c in d["made"].values()) and "hives" not in d["land"]["shop"]["zerg"]:
        out.append("land.shop.zerg.hives 를 안 적어 하이브를 셋 놓습니다(애벌레 아홉)")
    return out


def _options(d: dict, bad: list) -> None:
    for k in d["options"]:
        if k != "passes":
            bad.append(f"options.{k} 는 없는 항목입니다. 쓸 수 있는 것: passes")
    opt = d["options"].get("passes")
    if opt is None:
        return
    if set(opt) != {"heal", "hire", "unit"} or opt["unit"] not in d["units"]:
        bad.append("passes 는 {heal, hire, unit} 이고 unit 은 units 의 이름입니다")
        return
    if not (1 <= opt["heal"] < opt["hire"] <= 12):
        bad.append("heal(치료 값) 은 1 이상, hire(용병 값) 은 그보다 크고 12 이하입니다")
    row = army.stats()[d["units"][opt["unit"]]["unit"]]
    if opt["unit"] in d["value"] or army.foe_fault(row["name"]) or row["supply"]:
        bad.append(f"용병 {row['name']} 은 못 씁니다. 상점에서 안 파는, 인구를 안 먹는 영웅이어야 합니다")
    if any(f["unit"] == opt["unit"] for r in d["rounds"] for f in every_foe(r)):
        bad.append("용병과 같은 유닛이 적으로 나옵니다. 능력치를 따로 정할 수 없으니 다른 유닛으로 하세요")
    bad += [f"passes 를 켜면 land.shop.{k} 를 적어야 합니다" for k in ("heal", "hire", "vault") if k not in d["land"]["shop"]]


# --- 글 ---

JOSA = {j: pair for pair in (("을", "를"), ("이", "가"), ("은", "는"), ("과", "와"), ("으로", "로")) for j in pair}


def fill(text: str, **kw) -> str:
    """자리표에 값을 넣고 숫자 바로 뒤의 조사를 읽는 소리에 맞춘다."""
    def pick(m):
        with_, without = JOSA[m[3]]
        return m[1] + m[2] + (with_ if m[1] in ("036" if with_ == "으로" else "013678") else without)
    return re.sub(r"(\d)([\x01-\x1f]*)(으로|[을를이가은는과와로])(?![가-힣])", pick, text.format(**kw))


def group_line(d: dict, group: list) -> str:
    return ", ".join(fill(d["text"]["foe"], name=d["units"][f["unit"]]["name"], count=f["count"]) for f in group)


def foes_line(d: dict, n: int) -> str:
    """그 라운드의 적 전부. 나중에 오는 무리는 text.then 의 꼴로 뒤에 붙는다."""
    first, *more = [group_line(d, g) for _, g in waves(d["rounds"][n])]
    return first + "".join(fill(d["text"]["then"], foes=g) for g in more)


def needed(d: dict) -> dict[str, str]:
    """켠 것 때문에 꼭 있어야 하는 글 칸 -> 까닭."""
    R, out = d["rules"], {}
    add = lambda on, why, *keys: on and out.update({k: why for k in keys})
    add(R["win"] == "together" and d["players"] > 1, "rules.win 이 together", "wait")
    add(R["board"] != "none", "rules.board 를 켬", "board")
    add(R["lives"] > 1, "rules.lives 가 2 이상", "retry")
    add(R["limit"], "rules.limit 를 켬", "hurry", "late")
    add(R["prep"], "rules.prep 을 켬", "soon")
    add(any(r.get("more") for r in d["rounds"]), "라운드에 more 가 있음", "then", "wave")
    add(any(c["at"] for c in d["cost"].values()), "비콘으로 파는 것이 있음", "short", "price")
    add(any(r.get("reward") for r in d["rounds"]), "라운드에 reward 가 있음", "reward")
    add("flawless" in d["pay"], "pay.flawless 를 켬", "flawless")
    add(d["options"].get("passes"), "options.passes 를 켬", "pass_got", "pass_short", "healed", "hired", "token")
    return out


def words(d: dict) -> list[str]:
    out, text, need = [], d["text"], needed(d)
    out += [f"text.{k} 를 적어야 합니다. {why}" for k, why in need.items() if k not in text]
    out += [f"text.{k} 는 안 나오는 글입니다. 빼세요" for k in sorted(KEYS["text"][1] - set(need)) if k in text]
    rows = []
    for k, v in text.items():
        if isinstance(v, dict):
            rows += [(f"text.{k}.{a}", k, b) for a, b in v.items()]
        elif isinstance(v, list):
            rows += [(f"text.{k}[{i}]", k, b) for i, b in enumerate(v)]
        else:
            rows.append((f"text.{k}", k, v))
    rows += [(f"rounds[{n}].hint", "hint", r.get("hint", "")) for n, r in enumerate(d["rounds"], 1)]
    rows += [(f"units.{k}.name", "name", u["name"]) for k, u in d["units"].items()]
    rows += [(f"goods {c['name']}", "name", c["name"]) for c in d["cost"].values()]
    rows += [(f"강화 {l} name", "name", u["name"]) for l, u in d["lines"].items()]
    long = {"name": 14, "hint": 60, "title": 30, "board": 24, "description": 200, "goal": 400, "intro": 240, "next": 260, "price": 12}
    for where, key, v in rows:
        if not isinstance(v, str) or not v.strip(COLORS + " "):
            out.append(f"{where} 이 비었습니다")
            continue
        if any(ord(c) < 32 and c not in COLORS for c in v):
            out.append(f"{where} 에 쓰지 않는 색·조절 문자가 있습니다. 색은 02(기본) 03(노랑) 04(흰색) 06(빨강) 07(초록) 만 씁니다")
        extra = set(re.findall(r"\{(\w*)\}", v)) - SLOTS.get(key, set())
        if extra:
            out.append(f"{where} 에 모르는 자리표가 있습니다: {', '.join(sorted(extra))} (쓸 수 있는 것: {', '.join(sorted(SLOTS.get(key, set()))) or '없음'})")
        if re.search(r"[가-힣]\((?:을|를|이|가|은|는|과|와|으로|로)\)|(?:을|를|이|가|은|는)\((?:을|를|이|가|은|는)\)", v):
            out.append(f"{where} 에 조사를 둘 다 적었습니다. 하나만 쓰세요")
        plain = "".join(c for c in v if ord(c) >= 32)
        if len(plain) > long.get(key, 160):
            out.append(f"{where} 이 {len(plain)}자로 깁니다({long.get(key, 160)}자까지)")
    for key, must in (("next", ("number", "foes", "hint")), ("foe", ("name", "count")), ("then", ("foes",)), ("wave", ("foes",)), ("short", ("price",))):
        out += [f"text.{key} 에 {{{n}}} 이 없어 플레이어가 고를 때 볼 것이 빠집니다" for n in must if key in text and f"{{{n}}}" not in str(text[key])]
    out += [f"text.forces 는 players, foes 두 칸입니다"] if set(text["forces"]) != {"players", "foes"} else []
    want = {"go"} | ({"heal", "hire"} if d["options"].get("passes") else set()) | ({"buy"} if any(c["at"] for c in d["cost"].values()) else set())
    if set(text["beacons"]) != want:
        out.append(f"text.beacons 는 {', '.join(sorted(want))} 칸입니다. 비콘 옆 자리의 이름입니다")
    if not text["briefing"]:
        out.append("text.briefing 이 비었습니다")
    for code, what in (("\x03", "제목은 노랑(03)"), ("\x07", "이기는 조건은 초록(07)"), ("\x06", "지는 조건은 빨강(06)")):
        if code not in text["goal"]:
            out.append(f"text.goal 에 색이 빠졌습니다. {what}으로 띄우세요")
    if "가스" not in text["goal"] + text["intro"]:
        out.append("text.goal 이나 intro 에 가스로 유닛을 산다고 적으세요")
    return out


# --- 예시를 베낀 설계 막기 ---

def _marks(raw: dict) -> dict:
    """견줄 것: 글, 라운드 짝, 유닛 값, 땅."""
    texts = {re.sub(r"[\x00-\x1f\s]+", " ", v).strip() for v in _strings(raw["text"]) if len(v) > 5}
    texts |= {r.get("hint", "") for r in raw["rounds"]}
    kind = {k: u.get("unit") for k, u in raw["units"].items()}
    rounds = {tuple(sorted((kind.get(f["unit"]), f["count"]) for f in every_foe(r))) for r in raw["rounds"]}
    goods = {json.dumps([[kind.get(k), c] for k, c in g.get("pack", [[g.get("unit"), 1]])] + [g["price"]]) for g in raw["shop"]["goods"]}
    values = {(u.get("unit"), u.get("hp"), u.get("damage")) for u in raw["units"].values()}
    seat = raw["land"]["seat"]
    flat = {json.dumps(p, sort_keys=True) for p in seat["shape"] + seat.get("holes", {}).get("shape", [])}
    return {"글": texts, "라운드의 적": rounds, "유닛 능력치": values, "파는 것과 값": goods, "싸움터 모양": flat}


def _strings(v):
    if isinstance(v, str):
        yield v
    for x in (v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()):
        yield from _strings(x)


def fresh(d: dict) -> list[str]:
    if "similar" in d["bend"]:
        return []
    out, folder = [], os.path.join(os.path.dirname(os.path.realpath(__file__)), "examples")
    if d["_path"].startswith(os.path.join(folder, "options") + os.sep):
        return out                                    # 선택 항목의 본보기는 예시 하나에 그 항목만 얹은 것이다
    mine = _marks(d["_raw"])
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
        path = os.path.join(folder, name)
        if not name.endswith(".json") or os.path.realpath(path) == d["_path"]:
            continue
        with open(path, encoding="utf-8") as f:
            other = json.load(f)
        if "rounds" not in other:
            continue
        for what, theirs in _marks(other).items():
            same = len(mine[what] & theirs) / (len(mine[what]) or 1)
            if same > .4:
                out.append(f"{what}의 {same:.0%} 가 examples/{name} 과 같습니다(40% 까지). 이 맵의 컨셉에 맞춰 새로 정하세요. 사용자가 일부러 비슷하게 해 달라고 했으면 그 말을 bend.similar 에 적으세요")
    return out
