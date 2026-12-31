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
LIMIT = {"players": (1, 6), "rounds": (12, 30), "goods": (6, 10), "crowd": 40}
KEYS = {
    "": ({"concept", "dilemmas", "players", "land", "units", "shop", "start_gas", "rounds", "text"}, {"options"}),
    "shop": ({"goods", "upgrades", "supply"}, set()),
    "land": ({"size", "tileset", "base", "seed", "seat", "seats", "shop", "shops"}, {"ground", "dress"}),
    "land.seat": ({"size", "floor", "shape", "muster", "front", "foe"}, {"holes", "paint"}),
    "land.shop": ({"size", "floor", "shape", "terran", "zerg", "protoss", "overlords", "wait", "go"}, {"paint", "heal", "hire", "vault"}),
    "text": ({"title", "description", "forces", "briefing", "goal", "intro", "next", "foe", "cleared", "no_cross", "no_army",
              "empty", "lost", "broke", "won", "wait", "board", "starter", "beacons"},
             {"pass_got", "pass_short", "healed", "hired", "token"}),
}
UNIT = {"unit", "name", "hp", "shields", "armor", "damage", "bonus", "air_damage", "air_bonus", "siege"}
SLOTS = {"next": {"number", "last", "foes", "hint"}, "foe": {"name", "count"}, "cleared": {"gas", "number", "last"}, "won": {"last"},
         "goal": {"last"}, "intro": {"gas", "last"}, "board": {"last"}, "briefing": {"last", "gas"}, "pass_got": set(),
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
    d.setdefault("options", {})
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
    d["cost"], d["lines"], d["room"], why = _shop(d)
    if why:
        raise Rejected({"shop": why})
    seat = d["land"]["seat"]
    mid = lambda b: (b[0] + b[2] / 2, b[1] + b[3] / 2)
    # 사람은 막힌 앞쪽(front)의 문턱까지 나가서 맞는다. 모의는 그 사이의 4분의 3을 싸움이 벌어지는 거리로 본다
    d["field"] = (_width(d), math.dist(mid(seat["muster"]), mid(seat["foe"])) * 32 * .75)
    return d


def _width(d: dict) -> float:
    """싸움터의 대략의 너비(픽셀): 걷는 넓이를 두 자리 사이의 길이로 나눈다."""
    import land
    seat = d["land"]["seat"]
    cells = land.cells(seat["shape"], seat["size"], d["land"]["seed"]) - land.cells(seat.get("holes", {}).get("shape", []), seat["size"], d["land"]["seed"])
    xs, ys = [c[0] for c in cells] or [0], [c[1] for c in cells] or [0]
    return max(6, len(cells) / max(1, max(xs) - min(xs), max(ys) - min(ys))) * 32


def _shop(d: dict):
    units, why, cost, lines, room = d["units"], [], {}, {}, {}
    for g in d["shop"]["goods"]:
        key = g.get("unit")
        if set(g) != {"unit", "price"} or key not in units:
            why.append(f"goods 는 {{unit, price}} 이고 unit 은 units 의 이름입니다: {g}")
            continue
        fact = army.GOODS.get(units[key]["unit"])
        if not fact:
            why.append(f"{units[key]['unit']} 은 팔 수 없습니다. 팔 수 있는 유닛: {', '.join(army.GOODS)}")
            continue
        if type(g["price"]) is not int or not 1 <= g["price"] <= 5000:
            why.append(f"goods.{key}.price 는 1~5000 사이 정수입니다")
            continue
        row = army.stats()[units[key]["unit"]]
        gun = army.guns(units[key]["unit"]).get("ground")
        cost[key] = {"price": g["price"], "race": fact["race"], "supply": row["supply"] / 2, "pair": fact.get("pair", 1),
                     "lines": [n for n in (gun and gun["ground_dmg_upgrade"], row["armor_upgrade"]) if n in army.LINES]}
    for u in d["shop"]["upgrades"]:
        if set(u) != {"line", "name", "price", "more", "max"} or u["line"] not in army.LINES:
            why.append(f"upgrades 는 {{line, name, price, more, max}} 이고 line 은 {', '.join(map(str, army.LINES))} 가운데 하나입니다: {u}")
            continue
        if not (1 <= u["max"] <= 20 and u["price"] >= 1 and u["more"] >= 0):
            why.append(f"강화 {u['name']}: price 는 1 이상, more 는 0 이상, max 는 1~20 입니다")
        if not any(u["line"] in c["lines"] for c in cost.values()):
            why.append(f"강화 {u['name']}({u['line']}번) 을 받는 유닛을 팔지 않습니다. 쓸모없는 버튼이 됩니다")
        lines[u["line"]] = u
    for key, c in cost.items():
        c["lines"] = [n for n in c["lines"] if n in lines]
        if not c["lines"] and units[key]["unit"] != "Terran Medic":
            why.append(f"{units[key]['name']} 이(가) 받는 강화가 하나도 없습니다. upgrades 에 넣으세요")
    low, high = LIMIT["goods"]
    if not low <= len(cost) <= high:
        why.append(f"파는 유닛은 {low}~{high}종입니다(지금 {len(cost)})")
    for race, name in army.RACES.items():
        n = sum(c["race"] == race for c in cost.values())
        if n < 2:
            why.append(f"{name} 유닛이 {n}종입니다. 세 종족을 섞어 사는 것이 이 놀이의 핵심이라 종족마다 두 가지 이상 팝니다")
        room[race] = d["shop"]["supply"].get(race, 0)
        if type(room[race]) is not int or room[race] % 8 or not 16 <= room[race] <= 200:
            why.append(f"supply.{race} 는 16~200 사이의 8의 배수입니다. 게임이 인구 건물 하나에 8씩 줍니다(지금 {room[race]})")
        big = max((c["supply"] for c in cost.values() if c["race"] == race), default=0)
        if big * 2 > room[race]:
            why.append(f"supply.{race} {room[race]} 로는 인구 {big:g}짜리를 둘도 못 삽니다")
    room["zerg"] += HIVES                             # 하이브 하나가 1씩 더 준다
    return cost, lines, room, why


HIVES = 3


def rules(d: dict) -> dict:
    """놀이의 뼈대에서 벗어난 것."""
    why: dict = {"players": [], "rounds": [], "units": [], "options.passes": [], "concept, dilemmas": []}
    low, high = LIMIT["players"]
    if type(d["players"]) is not int or not low <= d["players"] <= high:
        why["players"].append(f"players 는 {low}~{high} 입니다")
    if not str(d["concept"]).strip() or len(d["dilemmas"]) < 2:
        why["concept, dilemmas"].append("컨셉 한 문장과 고민 두 가지 이상을 먼저 적으세요")
    rows, bad = d["rounds"], why["rounds"]
    low, high = LIMIT["rounds"]
    if not low <= len(rows) <= high:
        bad.append(f"라운드는 {low}~{high}개입니다(지금 {len(rows)}). 적으면 쌓아 가는 맛이 없고, 많으면 한 번 진 것이 너무 아픕니다")
    if type(d["start_gas"]) is not int or d["start_gas"] < 1:
        bad.append("start_gas 는 1 이상 정수입니다")
    seen, foes = {}, set()
    for n, r in enumerate(rows, 1):
        extra = set(r) - {"gas", "foes", "hint"}
        if extra or not r.get("foes") or "hint" not in r:
            bad.append(f"{n}라운드: gas, foes, hint 를 적습니다" + (f" (모르는 칸 {sorted(extra)})" if extra else ""))
            continue
        if n < len(rows) and (type(r.get("gas")) is not int or r["gas"] < 1):
            bad.append(f"{n}라운드: 깨면 받는 gas 를 1 이상 정수로 적으세요")
        if n == len(rows) and "gas" in r:
            bad.append("마지막 라운드의 gas 는 쓸 데가 없으니 빼세요")
        for f in r["foes"]:
            if set(f) != {"unit", "count"} or f["unit"] not in d["units"] or type(f["count"]) is not int or f["count"] < 1:
                bad.append(f"{n}라운드: foes 는 {{unit, count}} 이고 unit 은 units 의 이름입니다: {f}")
                continue
            foes.add(f["unit"])
        total = sum(f.get("count", 0) for f in r["foes"])
        if total > LIMIT["crowd"]:
            bad.append(f"{n}라운드: 적 {total}마리는 한곳에 다 못 나옵니다({LIMIT['crowd']}마리까지)")
        if len(r["foes"]) > 4:
            bad.append(f"{n}라운드: 적은 네 종류까지입니다. 더 섞으면 무엇을 살지 읽히지 않습니다")
        mark = tuple(sorted((f["unit"], f["count"]) for f in r["foes"]))
        if mark in seen:
            bad.append(f"{n}라운드가 {seen[mark]}라운드와 같습니다")
        seen[mark] = n
    pays = [r.get("gas", 0) for r in rows[:-1]]
    if pays and max(pays) > 6 * min(pays):
        bad.append(f"라운드마다 주는 gas 가 {min(pays)}~{max(pays)} 로 벌어집니다. 이 놀이는 잘하든 못하든 비슷하게 받습니다(6배까지)")
    kinds = {frozenset(f["unit"] for f in r["foes"]) for r in rows if r.get("foes")}
    if len(kinds) < len(rows) * .6:
        bad.append(f"적의 짝이 {len(kinds)}가지뿐입니다. 라운드의 60% 넘게 서로 다른 짝으로 하세요. 다음 적을 보고 고르는 것이 재미입니다")
    if len(foes) < 6:
        bad.append(f"적이 {len(foes)}종입니다. 여섯 종 넘게 쓰세요")
    sky = [n for n, r in enumerate(rows, 1) if any(army.stats()[d["units"][f["unit"]]["unit"]]["flyer"] for f in r["foes"] if f.get("unit") in d["units"])]
    if len(sky) < 2:
        bad.append("공중 적이 나오는 라운드가 둘은 있어야 합니다. 하늘을 못 쏘는 유닛만 사도 되면 고를 것이 없습니다")
    elif sky[0] < 4:
        bad.append(f"{sky[0]}라운드부터 공중 적이 나옵니다. 4라운드부터 넣으세요. 하늘을 쏠 유닛을 갖출 틈이 필요합니다")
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
        if key not in foes and key not in d["cost"] and key != (d["options"].get("passes") or {}).get("unit"):
            why["units"].append(f"{key} 를 팔지도 않고 적으로도 안 씁니다. 빼세요")
    for weapon, rows_ in guns.items():
        if len(rows_) > 1:
            why["units"].append(f"{', '.join(k for v in rows_.values() for k in v)} 는 무기({weapon}번)를 함께 써서 damage, bonus 가 같아야 합니다")
    plain = [k for k, u in d["units"].items() if all(u[x] == army.stats()[u["unit"]][x] for x in ("hp", "shields", "armor"))
             and not {"damage", "bonus", "siege"} & set(d["_raw"]["units"][k])]
    if len(plain) > len(d["units"]) / 2:
        why["units"].append(f"능력치가 원래 그대로인 유닛이 절반을 넘습니다({', '.join(plain)}). 이 맵의 역할에 맞게 고치세요")
    _options(d, why["options.passes"])
    return why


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
    if opt["unit"] in d["cost"] or not row["hero"] or row["flyer"] or army.foe_fault(row["name"]) or row["supply"]:
        bad.append(f"용병 {row['name']} 은 못 씁니다. 상점에서 안 파는, 땅에서 싸우고 인구를 안 먹는 영웅이어야 합니다")
    if any(f["unit"] == opt["unit"] for r in d["rounds"] for f in r["foes"]):
        bad.append("용병과 같은 유닛이 적으로 나옵니다. 능력치를 따로 정할 수 없으니 다른 유닛으로 하세요")
    bad += [f"passes 를 켜면 land.shop.{k} 를 적어야 합니다" for k in ("heal", "hire", "vault") if k not in d["land"]["shop"]]
    bad += [f"passes 를 켜면 text.{k} 를 적어야 합니다" for k in ("pass_got", "pass_short", "healed", "hired", "token") if not d["text"].get(k)]


# --- 글 ---

JOSA = {j: pair for pair in (("을", "를"), ("이", "가"), ("은", "는"), ("과", "와"), ("으로", "로")) for j in pair}


def fill(text: str, **kw) -> str:
    """자리표에 값을 넣고 숫자 바로 뒤의 조사를 읽는 소리에 맞춘다."""
    def pick(m):
        with_, without = JOSA[m[3]]
        return m[1] + m[2] + (with_ if m[1] in ("036" if with_ == "으로" else "013678") else without)
    return re.sub(r"(\d)([\x01-\x1f]*)(으로|[을를이가은는과와로])(?![가-힣])", pick, text.format(**kw))


def foes_line(d: dict, n: int) -> str:
    t = d["text"]["foe"]
    return ", ".join(fill(t, name=d["units"][f["unit"]]["name"], count=f["count"]) for f in d["rounds"][n]["foes"])


def words(d: dict) -> list[str]:
    out, text = [], d["text"]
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
    rows += [(f"강화 {l} name", "name", u["name"]) for l, u in d["lines"].items()]
    long = {"name": 14, "hint": 60, "title": 30, "board": 24, "description": 200, "goal": 400, "intro": 240, "next": 160}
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
    for key, need in (("next", ("number", "foes", "hint")), ("foe", ("name", "count")), ("cleared", ("gas",)), ("board", ())):
        out += [f"text.{key} 에 {{{n}}} 이 없어 플레이어가 고를 때 볼 것이 빠집니다" for n in need if f"{{{n}}}" not in str(text.get(key))]
    out += [f"text.forces 는 players, foes 두 칸입니다"] if set(text["forces"]) != {"players", "foes"} else []
    want = {"go"} | ({"heal", "hire"} if d["options"].get("passes") else set())
    if set(text["beacons"]) != want:
        out.append(f"text.beacons 는 {', '.join(sorted(want))} 칸입니다. 비콘 옆 자리의 이름입니다")
    if len(text["briefing"]) < 3:
        out.append("text.briefing 은 세 문장 넘게 나눠 적으세요")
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
    rounds = {tuple(sorted((kind.get(f["unit"]), f["count"]) for f in r["foes"])) for r in raw["rounds"]}
    values = {(u.get("unit"), u.get("hp"), u.get("damage")) for u in raw["units"].values()}
    seat = raw["land"]["seat"]
    flat = {json.dumps(p, sort_keys=True) for p in seat["shape"] + seat.get("holes", {}).get("shape", [])}
    return {"글": texts, "라운드의 적": rounds, "유닛 능력치": values, "싸움터 모양": flat}


def _strings(v):
    if isinstance(v, str):
        yield v
    for x in (v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()):
        yield from _strings(x)


def fresh(d: dict) -> list[str]:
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
                out.append(f"{what}의 {same:.0%} 가 examples/{name} 과 같습니다(40% 까지). 이 맵의 컨셉에 맞춰 새로 정하세요")
    return out
