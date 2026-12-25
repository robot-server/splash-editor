"""설계의 최소 품질을 잰다. 하나라도 어긋나면 까닭과 고칠 방향을 적어 멈춘다.

check_form  글·수치·원본의 핵심이 다 있는가 (맵을 만들기 전)
check_units 바꾼 유닛으로도 놀이가 되는가
check_map   길·빈터·자리의 공평함을 재고, 물자 놓을 자리를 정한다
check_play  한 판을 짧게 모의해 난이도와 "한 가지 방법만으로 이기는가" 를 본다
"""
from __future__ import annotations

import collections
import json
import os
import random
import re

from engine import BEACON, COLORS, GHOST, ITEMS, allot, scmap, sign

# ------------------------------------------------------------------ 기준값 (까닭은 NOTES.md)
RANGE = {
    "players": (4, 6, "여럿이 흩어져 시작하는 협동 놀이다"),
    "clock.total": (1500, 3000, "한 판은 25~50분이다"),
    "clock.day": (60, 180, "낮은 물자를 모을 만큼, 밤을 잊지 않을 만큼이어야 한다"),
    "clock.night": (60, 180, "밤은 버티기 벅차되 지루하지 않아야 한다"),
    "hunger": (0.25, 1.0, "식량은 가만히 있어도 줄어야 한다"),
    "infection.contact": (2, 10, "스치기만 해도 감염되거나, 붙어 있어도 괜찮으면 안 된다"),
    "infection.time": (60, 240, "치료제를 구하러 갈 시간은 있고 마음은 급해야 한다"),
    "absent_loot": (0.05, 0.25, "빈자리만큼 물자와 동료를 덜어야 혼자서도 아쉬운 것이 있다"),
    "revive.grace": (15, 60, "혼자 하는 사람이 부활시키러 갈 시간이다"),
    "stipend.max": (3, 15, "지원금은 여러 번 올려야 쓸모가 커진다"),
    "upgrade.levels": (3, 20, "장비는 여러 번 올릴 수 있어야 한다"),
}
GOOD = {"익숙한 한 명": (50, 98), "서툰 한 명": (10, 85), "익숙한 여럿": (50, 98), "서툰 여럿": (8, 80)}   # 탈출한 사람의 비율(%)
LAZY = 20                       # 한 가지 방법만 되풀이했을 때 이겨도 되는 한계(%)
OPEN_MAX = 24                   # 벽 하나 없는 정사각형 빈터의 한계(타일)
MESSAGES = {                    # 칸마다 꼭 채워 넣는 값
    "start": (), "day": (), "night": ("밤",), "got_cash": ("수",), "got_ammo": ("수",), "got_food": ("수",), "got_heal": (),
    "got_cure": (), "cure_later": (), "joined": ("이름",), "low_ammo": (), "no_ammo": (), "ammo_back": (), "low_food": (),
    "starved": (), "infected": ("초",), "sick_warn": ("초",), "turned": (), "dead": (), "revived": (), "poor": ("값",),
    "prices": (), "no_need": (), "sold_out": (), "dead_shop": (), "stipend": ("수",), "den_in": (), "den_out": (), "rescue_soon": ("분",),
    "rescue": (), "all_dead": ("초",), "boarded": (), "win": (), "lose": (),
}
MAY = {"low_ammo": ("수",), "low_food": ("수",), "revived": ("수",), "den_in": ("이름",), "den_out": ("이름",)}
SOUNDS = ("pick", "medic", "join", "warn", "sick", "dead", "deny", "buy", "night", "day", "rescue")
ROLES = ("hero", "shopper", "upgrader", "rescue", *ITEMS)
JOSA = re.compile(r"을\(를\)|이\(가\)|은\(는\)|와\(과\)|으\(로\)|\(으\)로")


class Bad(SystemExit):
    pass


def reject(problems):
    """어긋난 것을 한꺼번에 알려 준다."""
    if problems:
        raise Bad("설계가 품질 기준에 못 미쳐 맵을 만들지 않았습니다.\n" + "\n".join(f"- {p}" for p in dict.fromkeys(problems)))


def dig(d, path):
    for k in path.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def player_units(d):
    """사람이 다루게 되는 유닛."""
    roles = {"hero", "shopper", "upgrader", *d["recruits"]}
    for item in d["shop"]["items"]:
        roles |= set(item["give"]) - {"cash", "stipend", *ITEMS}
    units = {d["units"][r] for r in roles if r in d["units"]}
    if "Terran SCV" in units and "barricade" in d["units"]:
        units.add(d["units"]["barricade"])
    return units | {x["unit"] for x in d["extra_units"] if x["owner"] <= d["players"]}


# ------------------------------------------------------------------ 1. 글과 수치

def texts(d):
    """(어디, 글) 목록. 맵에 나타나는 글은 여기 다 있다."""
    out = [(k, d.get(k)) for k in ("title", "description", "objectives", "leaderboard")]
    out += [(f"briefing {i + 1}번째", t) for i, t in enumerate(d.get("briefing", []))]
    out += [(f"messages.{k}", d.get("messages", {}).get(k)) for k in MESSAGES]
    out += [(f"names.{k}", d.get("names", {}).get(k)) for k in d.get("units", {})]
    out += [(f"forces.{k}", d.get("forces", {}).get(k)) for k in ("survivors", "infected")]
    out += [(f"shop.{i.get('key')}.bought", i.get("bought")) for i in d.get("shop", {}).get("items", [])]
    out += [(f"dens.{i + 1}번째 이름", x.get("name")) for i, x in enumerate(d["dens"])]
    out += [(f"nights.{i + 1}번째 warn", n["warn"]) for i, n in enumerate(d.get("nights", [])) if "warn" in n]
    return out


def check_form(d):
    no = []
    need = ("concept", "dilemmas", "map", "players", "units", "stats", "names", "foes", "biters", "final_form", "recruits", "clock",
            "nights", "start", "hunger", "pickups", "infection", "stipend", "upgrade", "revive", "shop", "starts", "rescue", "gates",
            "areas", "sight", "chase", "sounds", "messages", "briefing", "forces")
    lost = [k for k in need if k not in d]
    if lost:
        reject([f"설계에 없는 칸이 있습니다: {', '.join(lost)}. NOTES.md 의 설계 순서를 보세요."])
    if len(d["dilemmas"]) < 2:
        no.append("dilemmas 가 두 개보다 적습니다. 플레이어가 무엇을 두고 고르는지 먼저 적으세요.")
    for path, (lo, hi, why) in RANGE.items():
        v = dig(d, path)
        if not isinstance(v, (int, float)) or not lo <= v <= hi:
            no.append(f"{path} = {v} 는 {lo}~{hi} 를 벗어납니다. {why}.")
    for where, text in texts(d):
        if not isinstance(text, str) or not text.strip():
            no.append(f"{where} 글이 비었습니다.")
            continue
        if JOSA.search(text):
            no.append(f"{where} 에 괄호 조사가 있습니다. 조사가 필요 없게 고쳐 쓰세요: {text}")
        key = where.partition(".")[2]
        marks = set(re.findall(r"\{([^}]*)\}", text)) - set(COLORS)
        want = set(MESSAGES.get(key, ())) if where.startswith("messages.") else set()
        may = want | set(MAY.get(key, ())) if where.startswith("messages.") else set()
        if want - marks:
            no.append(f"{where} 에 {{{'}, {'.join(sorted(want - marks))}}} 가 빠졌습니다. 플레이어가 숫자를 알아야 합니다.")
        if marks - may:
            no.append(f"{where} 에 모르는 자리가 있습니다: {sorted(marks - may)}")
    for k in SOUNDS:
        if k not in d["sounds"]:
            no.append(f"sounds.{k} 가 없습니다.")
        elif d["sounds"][k][0].lower().startswith("staredit"):
            no.append(f"sounds.{k} 는 맵에 넣는 소리 경로입니다. 스타에 원래 있는 소리만 쓰세요.")
    units = d["units"]
    for r in [*ROLES, *d["recruits"], *d["foes"], *d["biters"], d["final_form"]]:
        if r not in units:
            no.append(f"units 에 {r} 역할이 없습니다.")
    for r in ("hero", "shopper", *d["recruits"], *d["foes"]):
        if r not in d["stats"]:
            no.append(f"stats 에 {r} 의 체력이 없습니다.")
    # 원본의 핵심
    core = [(len(d["foes"]) >= 3 and set(d["biters"]) <= set(d["foes"]) and d["biters"],
             "적은 세 가지가 넘고 그중 하나는 닿으면 감염시켜야 합니다."),
            (len(d["recruits"]) >= 2, "도시에서 구하는 동료가 두 가지는 있어야 합니다. 힘이 느는 길 가운데 하나입니다."),
            (len(d["gates"]) >= 6, "좀비가 나오는 가장자리 자리(gates)는 여섯 군데가 넘어야 합니다. 한쪽만 막고 버티면 안 됩니다."),
            (len(d["starts"]) == d["players"] == len(d["shop"]["desks"]), "starts 와 shop.desks 는 사람 수만큼 있어야 합니다."),
            (d["revive"]["cost"] > 0, "두 번째 부활부터는 돈이 들어야 합니다."),
            (d["start"]["ammo"] > 0 and d["start"]["food"] > 0, "탄약과 식량을 조금은 들고 시작해야 합니다."),
            (all(len(d["pickups"].get(k, ())) == 4 for k in ("cash", "ammo", "food")), "pickups 의 cash·ammo·food 는 네 가지 양을 적습니다.")]
    no += [why for ok, why in core if not ok]
    gives = [k for i in d["shop"]["items"] for k in i["give"]]
    for k in ("food", "ammo", "cure", "heal", "stipend"):
        if k not in gives:
            no.append(f"상점에 {k} 가 없습니다. 주워서 못 구한 것을 돈으로 사는 길이 있어야 합니다.")
    for i in d["shop"]["items"]:
        unknown = set(i["give"]) - {"cash", "stipend", *ITEMS} - set(units)
        if unknown or i["cost"] <= 0:
            no.append(f"상점 물건 {i['key']} 의 값이나 주는 것이 이상합니다: {sorted(unknown)}")
        if any("SCV" in units.get(k, "") for k in i["give"]) and "barricade" not in units:
            no.append("SCV 를 팔려면 지을 것(barricade 역할)이 있어야 합니다. 없으면 건설 버튼이 쓸모없습니다.")
        if units.get(next(iter(i["give"]))) == "Spider Mine" and not i.get("sign"):
            no.append(f"상점 물건 {i['key']} 에 sign(견본 유닛)을 적으세요. 지뢰는 땅에 묻혀 견본으로 안 보입니다.")
        if str(i["cost"]) not in re.findall(r"\d+", d["messages"].get("prices", "")):
            no.append(f"messages.prices 에 {i['key']} 의 값 {i['cost']} 이 없습니다. 비콘에는 글자가 없어 값표를 꼭 알려야 합니다.")
    if str(d["revive"]["cost"]) not in re.findall(r"\d+", d["messages"].get("prices", "")):
        no.append(f"messages.prices 에 부활 값 {d['revive']['cost']} 이 없습니다.")
    # 긴장이 오르는가
    c, nights = d["clock"], d["nights"]
    power = [sum(n["pack"].values()) * n["cap"] / n["every"] for n in nights]
    if any(b < a * 0.8 for a, b in zip(power, power[1:])) or power[-1] < 2.5 * power[0]:
        no.append("밤이 갈수록 떼가 커져야 합니다. nights 의 cap·pack 을 늘리거나 every 를 줄이세요 "
                  f"(지금 크기 {', '.join(str(round(p)) for p in power)}).")
    for i, n in enumerate(nights, 1):
        bad = (set(n["pack"]) | set(n.get("special", {}))) - set(d["foes"])
        if bad:
            no.append(f"{i}번째 밤에 모르는 적이 있습니다: {sorted(bad)}")
        if n["cap"] * d["players"] > 400:
            no.append(f"{i}번째 밤의 상한 {n['cap']} x {d['players']}명은 400 을 넘습니다. 유닛이 너무 많으면 더 만들어지지 않습니다.")
    turn = c["total"] % (c["day"] + c["night"])
    if turn <= c["day"] + 15:
        no.append(f"구조대가 낮에 옵니다. 마지막이 싱거워지니 clock.total 을 밤에 끝나게 맞추세요 (예: {c['total'] - turn + c['day'] + c['night'] - 10}).")
    count = c["total"] // (c["day"] + c["night"]) + 1
    if not count - 3 <= len(nights) <= count + 1 or count < 5:
        no.append(f"밤이 {count}번 오는데 nights 는 {len(nights)}개입니다. 밤은 다섯 번이 넘고, 내용은 {count - 3}개 넘게 적으세요.")
    # 지형 밑그림
    m = d["map"]
    w, h = m["size"]
    if w not in (64, 96, 128, 192, 256) or h not in (64, 96, 128, 192, 256) or w * h < 96 * 128:
        no.append("맵 크기는 96x128 이 넘어야 돌아다닐 도시가 됩니다. 가로·세로는 96, 128, 192, 256 중에서 고르세요.")
    if len(m["rows"]) != h // 2 or any(len(r) != w // 2 for r in m["rows"]):
        no.append(f"map.rows 는 {w // 2}칸 x {h // 2}줄이어야 합니다 (지금 {len(m['rows'][0])} x {len(m['rows'])}).")
    unknown = {ch for r in m["rows"] for ch in r} - set(m["legend"]) - {"."}
    if unknown or set(m["order"]) - set(m["legend"]):
        no.append(f"map.legend 에 없는 글자가 있습니다: {sorted(unknown | (set(m['order']) - set(m['legend'])))}")
    x0, y0, x1, y1 = m["street"]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if abs(d["rescue"][0] - cx) > (x1 - x0) * 0.2 or abs(d["rescue"][1] - cy) > (y1 - y0) * 0.2:
        no.append(f"구조 자리는 거리의 가운데({cx:.0f},{cy:.0f}) 가까이에 두세요. 흩어진 사람이 마지막에 가운데로 모입니다.")
    for g in d["gates"]:
        if min(g[0] - x0, x1 - 1 - g[0], g[1] - y0, y1 - 1 - g[1]) > 8:
            no.append(f"gates 의 {g} 는 거리의 가장자리에서 8칸 넘게 떨어졌습니다.")
    quarter = {(g[0] > cx, g[1] > cy) for g in d["gates"]}
    if len(quarter) < 4:
        no.append("gates 가 네 방향에 고루 있지 않습니다. 한쪽으로 물러나 버티면 이깁니다.")
    near = min(max(abs(a[0] - b[0]), abs(a[1] - b[1])) for i, a in enumerate(d["starts"]) for b in d["starts"][:i])
    if near < 14:
        no.append(f"시작 자리끼리 {near}칸밖에 안 떨어졌습니다. 14칸 넘게 흩어 놓으세요.")
    keys = [i["key"] for i in d["shop"]["items"]]
    if len(set(keys)) != len(keys):
        no.append("상점 물건의 key 가 겹칩니다.")
    reject(no)


# ------------------------------------------------------------------ 2. 유닛

def check_units(d, stats):
    no, units = [], d["units"]
    everyone = [*units.items(), *[("box", b["unit"]) for b in d["boxes"]], *[("prop", b["unit"]) for b in d["props"]]]
    everyone += [("sign", sign(d, i)) for i in d["shop"]["items"]]
    for role, unit in everyone:
        if unit not in stats:
            reject([f"모르는 유닛입니다: {unit} ({role})"])
    walks = lambda s: not s["flyer"] and not s["staredit_group"] & 0x10
    for role, unit in units.items():
        s = stats[unit]
        if role in ("hero", *d["foes"], d["final_form"]):
            if not walks(s) or not s["ground_damage"]:
                no.append(f"{role}: {unit} 은 걸어 다니며 지상을 때리는 유닛이 아닙니다. 조종 유닛과 적은 그래야 합니다.")
            elif unit == "Zerg Broodling":
                no.append(f"{role}: 미리 놓은 브루들링은 75초 뒤에 저절로 죽습니다. 저글링을 쓰세요.")
            elif role in d["foes"] and s["permanent_cloak"]:
                no.append(f"{role}: {unit} 은 눈에 안 보여 피할 수 없습니다.")
            elif role in d["biters"] and s["ground_range"] > 40:
                no.append(f"{role}: {unit} 은 멀리서 때려 감염시키지 못합니다. 붙어서 때리는 유닛을 쓰세요.")
            elif role in d["foes"] and s["ground_damage"] >= 200:
                no.append(f"{role}: {unit} 의 한 방({s['ground_damage']})에 조종 유닛이 죽습니다.")
        elif role in d["recruits"] and (not walks(s) or s["staredit_group"] & 0x10):
            no.append(f"{role}: 동료는 걸어 다니는 유닛이어야 합니다 ({unit}).")
        elif role in ITEMS and not 212 <= int(next(k for k, v in RAW.items() if v["name"] == unit)) <= 227 \
                and unit not in ("Khalis Crystal", "Uraj Crystal"):
            no.append(f"{role}: {unit} 은 줍는 물건이 아닙니다. 미네랄 덩이·가스통·크리스탈 같은 유닛을 쓰세요.")
    fixed = {"shopper": ("Terran Civilian",), "upgrader": ("Terran Engineering Bay",), "barricade": ("Terran Supply Depot",)}
    for role, ok in fixed.items():
        if role in units and units[role] not in ok:
            no.append(f"{role} 은 {ok[0]} 만 됩니다. " + {"shopper": "싸우지 않고 버튼이 없는 유닛이어야 상점에서 헷갈리지 않습니다.",
                      "upgrader": "보병 공격·방어 업그레이드 버튼이 있는 건물입니다.", "barricade": "SCV 가 조건 없이 짓는 건물입니다."}[role])
    if not stats[units["rescue"]]["flyer"]:
        no.append("rescue 는 땅의 적이 때리지 못하는 공중 유닛이어야 합니다.")
    if stats[units["hero"]]["ground_dmg_upgrade"] != 7:
        no.append("hero 는 엔지니어링 베이의 보병 공격 업그레이드를 받는 유닛이어야 합니다. 아니면 장비 버튼이 쓸모없습니다.")
    both = [u for u, n in collections.Counter(units.values()).items() if n > 1]
    if both:
        no.append(f"두 역할이 같은 유닛을 씁니다: {both}")
    clash = set(units.values()) & {BEACON, GHOST, "Map Revealer", "Start Location"}
    if clash:
        no.append(f"골격이 다른 데 쓰는 유닛입니다: {sorted(clash)}")
    scenery = {b["unit"] for b in [*d["boxes"], *d["props"]]} & set(units.values())
    if scenery:
        no.append(f"상자·건물과 역할이 같은 유닛을 씁니다: {sorted(scenery)}")
    reject(no)
    allot(d, stats)                      # 변수 칸이 모자라면 여기서 멈춘다


RAW = {}


def raw_stats(c):
    RAW.update(json.loads(c.run("unit-stats", c.install, "--json")))


# ------------------------------------------------------------------ 3. 길과 자리

class Ground:
    """걸을 수 있는 자리. 타일마다 8픽셀 눈금 16칸이 다 비어야 걷는 칸으로 친다."""

    def __init__(self, d, b):
        self.w, self.h = d["map"]["size"]
        grid = scmap.walk_grid(b.c, d["map"]["tileset"], 0, 0, self.w, self.h)
        self.land = [[all(grid[4 * y + j][4 * x + i] for j in range(4) for i in range(4)) for x in range(self.w)] for y in range(self.h)]
        self.flat = [[bool((p := b.c._prop_at(x, y)) and p[2]) for x in range(self.w)] for y in range(self.h)]
        self.open = [row[:] for row in self.land]
        for x in [*d["boxes"], *d["props"], *[{"unit": d["units"]["upgrader"], "at": at} for at in d["shop"]["desks"]]]:
            s = b.stats[x["unit"]]
            for xx, yy in scmap.footprint_cells(*x["at"], s["place_w"], s["place_h"]):
                if 0 <= xx < self.w and 0 <= yy < self.h:
                    self.open[yy][xx] = False

    def roomy(self, x, y):
        """물건은 (x-1, y-1) 부터 2x2 라 네 칸이 다 평평해야 하고, 맵 끝에는 못 놓는다."""
        return 2 <= x < self.w - 2 and 2 <= y < self.h - 2 and all(self.flat[y + j][x + i] for j in (-1, 0) for i in (-1, 0))

    def far(self, at):
        """at 에서 걸어서 몇 칸인지. 못 가는 칸은 빠진다."""
        start = tuple(at)
        if not self.open[start[1]][start[0]]:
            return {}
        dist, queue = {start: 0}, collections.deque([start])
        while queue:
            x, y = queue.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                q = (x + dx, y + dy)
                if 0 <= q[0] < self.w and 0 <= q[1] < self.h and q not in dist and self.open[q[1]][q[0]]:
                    dist[q] = dist[(x, y)] + 1
                    queue.append(q)
        return dist


def fixed_spots(d):
    """(이름, 자리, 반지름) — 물자나 장식이 덮으면 안 되는 곳."""
    out = [("시작 자리", s, 3) for s in d["starts"]] + [("구조 자리", d["rescue"], 4)] + [("gate", g, 3) for g in d["gates"]]
    out += [("상점", d["shop"]["lobby"], 4), ("부활", d["shop"]["revive"], 3)] + [("상점", i["at"], 3) for i in d["shop"]["items"]]
    out += [("책상", s, 3) for s in d["shop"]["desks"]]
    for den in d["dens"]:
        out += [("소굴", den[k], 3) for k in ("door", "exit", "inside", "outside", "nest")]
    return out + [("상자", b["at"], 3) for b in d["boxes"]] + [("건물", b["at"], 3) for b in d["props"]]


def keep_clear(d, plan):
    spots = [(at, r) for _n, at, r in fixed_spots(d)] + [(at, 1) for _r, at in plan]
    return {(x, y) for at, r in spots for x in range(at[0] - r, at[0] + r + 1) for y in range(at[1] - r, at[1] + r + 1)}


def walls(d, base):
    """밑그림에서 못 가는 덩어리마다 (칸 수, 가로, 세로)."""
    rows, x0, y0, x1, y1 = d["map"]["rows"], *d["map"]["street"]
    solid = {(i, r) for r in range(y0 // 2, y1 // 2) for i in range(x0 // 2, x1 // 2)
             if rows[r][i] != "." and not any((2 * i + a, 2 * r + b) in base for a in (0, 1) for b in (0, 1))}
    out = []
    while solid:
        todo, lump = [solid.pop()], []
        while todo:
            x, y = todo.pop()
            lump.append((x, y))
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q in solid:
                    solid.remove(q)
                    todo.append(q)
        xs, ys = [p[0] for p in lump], [p[1] for p in lump]
        out.append((len(lump), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1))
    return out


def check_spots(d, b):
    """건물과 비콘이 적어 둔 자리에 그대로 놓이는지 본다. 못 놓으면 가까운 빈 자리를 알려 준다."""
    no, u = [], d["units"]
    todo = [("장비 건물", u["upgrader"], at) for at in d["shop"]["desks"]]
    todo += [("부활 비콘", BEACON, d["shop"]["revive"])] + [(f"상점 {i['key']}", BEACON, i["at"]) for i in d["shop"]["items"]]
    todo += [(f"소굴 {x['name']} {k}", BEACON, x[k]) for x in d["dens"] for k in ("door", "exit")]
    todo += [("boxes", x["unit"], x["at"]) for x in d["boxes"]] + [("props", x["unit"], x["at"]) for x in d["props"]]
    todo += [("extra_units", u.get(x["unit"], x["unit"]), x["at"]) for x in d["extra_units"]]
    taken = {}
    for what, unit, at in todo:
        near = b.c.nearest_legal(unit, *at, b.w, b.h)
        if near != tuple(at):
            no.append(f"{what}: {unit} 을 {tuple(at)} 에 놓을 수 없습니다. 가까운 빈 자리는 {near} 입니다.")
            continue
        s = b.stats[unit]
        for cell in scmap.footprint_cells(*at, max(1, s["place_w"]), max(1, s["place_h"])):
            if cell in taken:
                no.append(f"{what} {tuple(at)} 가 {taken[cell]} 과 겹칩니다.")
                break
            taken[cell] = f"{what} {tuple(at)}"
    reject(no)


def check_map(d, b):
    no, report = [], []
    check_spots(d, b)
    g = Ground(d, b)
    x0, y0, x1, y1 = d["map"]["street"]
    base = g.far(d["starts"][0])
    if not base:
        reject([f"첫 시작 자리 {d['starts'][0]} 가 막힌 땅입니다."])
    for name, at in [*[(f"시작 자리 {i + 1}", s) for i, s in enumerate(d["starts"])], ("구조 자리", d["rescue"]),
                     *[(f"gate {i + 1}", s) for i, s in enumerate(d["gates"])],
                     *[(f"{x['name']} 입구", x[k]) for x in d["dens"] for k in ("door", "outside")]]:
        if tuple(at) not in base:
            no.append(f"{name} {tuple(at)} 는 첫 시작 자리에서 걸어갈 수 없습니다. 지형에 길을 내거나 자리를 옮기세요.")
    for i, x in enumerate(d["boxes"]):
        if not any((x["at"][0] + dx, x["at"][1] + dy) in base for dx in range(-4, 5) for dy in range(-3, 4)) and not any(
                den["box"][0] <= x["at"][0] < den["box"][2] and den["box"][1] <= x["at"][1] < den["box"][3] for den in d["dens"]):
            no.append(f"boxes {i + 1}번째({x['unit']}, {tuple(x['at'])}) 곁에 갈 수 없습니다.")
    shop = g.far(d["shop"]["lobby"])
    for name, at in [("부활 비콘", d["shop"]["revive"]), *[(f"상점 {i['key']}", i["at"]) for i in d["shop"]["items"]]]:
        if tuple(at) not in shop:
            no.append(f"{name} {tuple(at)} 는 상점 대기실에서 걸어갈 수 없습니다.")
    for i in d["shop"]["items"]:
        if (i["at"][0], i["at"][1] - 2) not in shop:
            no.append(f"상점 {i['key']} 의 견본을 세울 자리(비콘 두 칸 위)가 막혔습니다. 비콘을 옮기세요.")
    if tuple(d["starts"][0]) in shop:
        no.append("상점이 거리와 이어져 있습니다. 심부름꾼이 좀비를 만나지 않게 벽으로 떼어 놓으세요.")
    inside = {}
    for den in d["dens"]:
        room = g.far(den["inside"])
        inside[den["name"]] = room
        bx = den["box"]
        if tuple(den["exit"]) not in room or tuple(den["nest"]) not in room:
            no.append(f"소굴 {den['name']} 안에서 나가는 비콘이나 적이 나오는 자리로 갈 수 없습니다.")
        if tuple(d["starts"][0]) in room:
            no.append(f"소굴 {den['name']} 이 거리와 이어져 있습니다. 입구 비콘으로만 드나들어야 합니다.")
        if bx[0] < x1 and bx[2] > x0 and bx[1] < y1 and bx[3] > y0:
            no.append(f"소굴 {den['name']} 이 map.street 와 겹칩니다. 아침마다 그 안의 적까지 사라집니다.")
        for a, z in (("door", "outside"), ("exit", "inside")):
            if max(abs(den[a][0] - den[z][0]), abs(den[a][1] - den[z][1])) < 4:
                no.append(f"소굴 {den['name']} 의 {a} 와 {z} 가 너무 가깝습니다. 옮기자마자 되돌아갑니다. 4칸 넘게 떼세요.")
    # 빈터와 벽 모양
    best, row = 0, [0] * (x1 - x0 + 1)
    solid = 0
    for y in range(y0, y1):
        new = [0] * (x1 - x0 + 1)
        for x in range(x0, x1):
            if (x, y) in base:
                new[x - x0 + 1] = 1 + min(row[x - x0 + 1], row[x - x0], new[x - x0])
                best = max(best, new[x - x0 + 1])
            else:
                solid += 1
        row = new
    share = 100 * solid / ((x1 - x0) * (y1 - y0))
    lumps = [w for w in walls(d, base) if w[0] >= 6]
    odd = sum(1 for n, w, h in lumps if n < w * h)
    report.append(f"지형: 막힌 땅 {share:.0f}%, 가장 큰 빈터 {best}x{best}, 벽 덩어리 {len(lumps)}개(네모 아닌 것 {odd}개)")
    if best > OPEN_MAX:
        no.append(f"{best}x{best} 타일이 텅 비어 있습니다. {OPEN_MAX}x{OPEN_MAX} 보다 큰 빈터에는 건물이나 벽을 넣으세요.")
    if not 20 <= share <= 65:
        no.append(f"거리에서 막힌 땅이 {share:.0f}% 입니다. 20~65% 여야 골목이 생기고 돌아다닐 데도 남습니다.")
    if len(lumps) < 6 or len({(w, h) for _n, w, h in lumps}) < 5 or odd * 4 < len(lumps):
        no.append(f"벽 덩어리 {len(lumps)}개 가운데 네모가 아닌 것이 {odd}개입니다. 여섯 개 넘게, 크기도 다섯 가지 넘게, "
                  "넷에 하나는 꺾인 모양으로 그리세요.")
    letters = collections.Counter(ch for r in d["map"]["rows"] for ch in r)
    if sum(1 for n in letters.values() if n * 50 >= sum(letters.values())) < 4:
        no.append("바닥 종류가 네 가지보다 적습니다. 길·맨땅·물처럼 동네를 알아볼 바닥을 더 쓰세요.")
    if no:
        reject(no)
    # 물자 놓을 자리
    rng = random.Random(d["map"]["seed"])
    luck = {(x, y): rng.random() for y in range(g.h) for x in range(g.w)}     # 경계 타일이 조금 달라져도 나머지 자리는 그대로다
    busy = keep_clear(d, [])
    plan, goods = [], []
    for a in d["areas"]:
        ax0, ay0, ax1, ay1 = a["box"]
        den = next((x for x in d["dens"] if x["box"][0] <= ax0 and ax1 <= x["box"][2] and x["box"][1] <= ay0 and ay1 <= x["box"][3]), None)
        reach = inside[den["name"]] if den else base
        cells = [(x, y) for x in range(ax0, ax1) for y in range(ay0, ay1) if (x, y) in reach and g.roomy(x, y) and (x, y) not in busy]
        cells.sort(key=luck.get)
        spots, mine = [], []
        want = sum(sum(a.get(k, {}).values()) for k in ("items", "recruits", "foes"))
        for role, n in {**a.get("items", {}), **a.get("recruits", {}), **a.get("foes", {})}.items():
            if role not in d["units"]:
                reject([f"areas 의 {a['name']} 에 모르는 역할이 있습니다: {role}"])
            if role in d["foes"] and not den:
                no.append(f"areas 의 {a['name']} 은 거리인데 적이 있습니다. 첫 낮은 안전해야 하니 적은 소굴에만 두세요.")
            for _ in range(n):
                while cells and cells[-1] in busy:
                    cells.pop()
                if not cells:
                    no.append(f"{a['name']} {tuple(a['box'])} 에 {want}개를 놓아야 하는데 {len(spots)}개까지만 들어갑니다. 넓히거나 수를 줄이세요.")
                    break
                at = cells.pop()
                busy |= {(at[0] + dx, at[1] + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
                spots.append(at)
                mine.append((role, at))
        plan += mine
        goods.append((a, den, mine))
    rng.shuffle(plan)                    # 빈자리 몫은 맵에 놓인 차례로 덜어 내니, 섞어 두어야 한 동네만 비지 않는다
    count = collections.Counter(r for r, _ in plan)
    helpers = sum(count[r] for r in d["recruits"])
    if helpers < 2 * d["players"]:
        no.append(f"도시에 있는 동료가 {helpers}명입니다. 사람마다 둘은 돌아가게 {2 * d['players']}명 넘게 두세요.")
    if min(count[k] for k in ITEMS) == 0:
        no.append(f"거리에 없는 물자가 있습니다: {[k for k in ITEMS if not count[k]]}")
    if len(plan) + len(d["boxes"]) + len(d["props"]) + max(n["cap"] for n in d["nights"]) * d["players"] > 1400:
        no.append("유닛이 1400개를 넘을 수 있습니다. 스타는 1700개까지라 여유가 있어야 떼가 나옵니다.")
    # 자리마다 조건이 같은가
    near, home = [], []
    for s in d["starts"]:
        dist = g.far(s)
        near.append(sum(1 for r, at in plan if r in ITEMS and dist.get(at, 999) <= 30))
        home.append(dist.get(tuple(d["rescue"]), 999))
    report.append(f"시작 자리: 30칸 안 물자 {near}, 구조 자리까지 {home}칸")
    if min(near) < 5 or min(near) * 2.5 < max(near):
        no.append(f"시작 자리마다 가까운 물자가 {near} 로 차이가 큽니다. 적은 쪽 동네의 물자를 늘리세요 (적은 쪽이 많은 쪽의 40% 이상, 5개 이상).")
    if min(home) * 2.5 < max(home):
        no.append(f"구조 자리까지의 거리가 {home} 로 차이가 큽니다. 시작 자리를 옮기세요.")
    reject(no)
    # 모의에 쓸 거리표: 동네마다 물자가 가장 많이 모인 칸을 대표로 삼는다.
    nodes = []
    for a, den, mine in goods:
        if mine:
            mid = [sum(p[1][i] for p in mine) / len(mine) for i in (0, 1)]
            at = min((p[1] for p in mine), key=lambda q: abs(q[0] - mid[0]) + abs(q[1] - mid[1]))
            nodes.append({"name": a["name"], "at": tuple(den["outside"]) if den else at, "den": den, "goods": collections.Counter(p[0] for p in mine)})
    for x in d["boxes"]:                                       # 부수면 나오는 것은 가까운 동네 몫으로 친다
        if x.get("drop") and nodes:
            n = min(nodes, key=lambda q: abs(q["at"][0] - x["at"][0]) + abs(q["at"][1] - x["at"][1]))
            n.setdefault("boxed", collections.Counter()).update(x["drop"])
    spots = [*[n["at"] for n in nodes], *map(tuple, d["starts"]), tuple(d["rescue"])]
    d["_geo"] = {"nodes": nodes, "dist": [[t.get(q, 400) for q in spots] for t in map(g.far, spots)],
                 "gate": sum(base.values()) / len(base) * 0.6}
    return plan, report


def check_paths(d, b):
    """장식까지 놓은 뒤에도 갈 곳이 다 이어지는지 다시 본다."""
    g = Ground(d, b)
    base = g.far(d["starts"][0])
    cut = [tuple(at) for at in [*d["starts"], *d["gates"], d["rescue"], *[x["door"] for x in d["dens"]]] if tuple(at) not in base]
    if cut:
        reject([f"장식이 길을 막았습니다: {cut}. map.seed 를 바꾸세요."])


# ------------------------------------------------------------------ 4. 한 판 모의

class Game:
    """동네 사이를 걷고, 줍고, 싸우고, 사는 것만 1초씩 흉내 낸다. 화면 조작은 skill 하나로 뭉뚱그린다."""

    def __init__(self, d, stats, people, seed, skill=1.0, stay=None, shop=True, helpers=True, fight=True):
        self.d, self.s, self.rng = d, stats, random.Random(seed)
        self.skill, self.stay, self.buys, self.helpers, self.fight = skill, stay, shop, helpers, fight
        geo = d["_geo"]
        self.nodes = [{**n, "goods": collections.Counter(n["goods"]), "boxed": collections.Counter(n.get("boxed", {}))} for n in geo["nodes"]]
        self.dist, self.delay = geo["dist"], geo["gate"] / 3.2
        self.cost = {}
        for item in d["shop"]["items"]:
            for k, v in item["give"].items():
                self.cost.setdefault(k, (item["cost"], v, item.get("limit", 99), item["key"]))
        self.rescue_at = len(self.nodes) + d["players"]
        gone = d["absent_loot"] * (d["players"] - people)      # 빈자리 몫은 시작할 때 걷힌다
        for n in self.nodes:
            for k in ("cash", "ammo", "food", *d["recruits"]):
                n["goods"][k] = sum(self.rng.random() >= gone for _ in range(n["goods"][k]))
        order = list(range(d["players"]))
        self.rng.shuffle(order)
        self.team = [self.person(len(self.nodes) + i) for i in order[:people]]
        self.dps = {r: self.power(u) for r, u in d["units"].items()}

    def person(self, home):
        st = self.d["start"]
        return {"at": home, "home": home, "road": 0, "money": st["money"], "ammo": st["ammo"], "food": st["food"],
                "hp": self.d["stats"]["hero"]["hp"], "pals": [], "foes": {}, "coming": [], "sick": 0, "bite": 0.0, "stipend": 0,
                "gun": 0, "armor": 0, "work": 0, "dead": 0, "lives": 0, "out": False, "bought": collections.Counter(), "why": None}

    def fit(self, kind, foe):
        """피해 종류와 몸집. 진동형은 큰 적에게, 폭발형은 작은 적에게 덜 듣는다."""
        size = self.s[self.d["units"][foe]]["size"]
        return {1: (1, .5, .75, 1), 2: (1, 1, .5, .25)}.get(kind, (1, 1, 1, 1))[size]

    def power(self, unit):
        x = self.s[unit]
        if x["subunit1"] != 228 and not x["ground_damage"]:           # 골리앗·탱크는 포탑이 쏜다
            x = RAW.get(str(x["subunit1"]), x)
        return x["ground_damage"], max(1, x["ground_hits"]), 23.8 / max(1, x["ground_cooldown"]), x["ground_range"], x["ground_bonus"], x["ground_dmg_type"]

    def buy(self, p, what):
        if what not in self.cost or not self.buys:
            return False
        cost, n, limit, key = self.cost[what]
        if p["money"] < cost or p["bought"][key] >= limit:
            return False
        p["money"] -= cost
        p["bought"][key] += 1
        p["work"] = 4 / self.skill
        if what in ("ammo", "food"):
            p[what] += n
        elif what == "cure":
            p["sick"] = 0
        elif what == "heal":
            p["hp"] = self.d["stats"]["hero"]["hp"]
        elif what == "stipend":
            p["stipend"] += 1
        else:
            p["pals"] += [[what, self.d["stats"].get(what, {"hp": 60})["hp"]] for _ in range(min(n, 2))]
        return True

    def choose(self, p, left):
        """지금 가장 아쉬운 것을 사거나 주우러 간다."""
        d, hp = self.d, self.d["stats"]["hero"]["hp"]
        if p["sick"] and self.buy(p, "cure") or p["hp"] < 0.35 * hp and self.buy(p, "heal"):
            return
        if p["food"] < 200 and self.buy(p, "food") or p["ammo"] < 30 and self.buy(p, "ammo"):
            return
        if self.buys and not p["sick"]:
            st = d["stipend"]
            pay = left / st["every"] * st["amount"]
            if p["stipend"] < st["max"] and p["stipend"] < 9 * self.skill ** 1.5 and pay > 1.6 * self.cost["stipend"][0] and self.buy(p, "stipend"):
                return
            up = d["upgrade"]
            for k, key in (("gun", "weapon"), ("armor", "armor")):
                if p[k] < up["levels"] and p[k] <= min(p["gun"], p["armor"]) and p["money"] >= up[key] + 500:
                    p["money"] -= up[key]
                    p[k] += 1
                    return
            for what in self.cost:
                if what not in (*ITEMS, "stipend") and d["units"].get(what) in self.s and p["money"] >= self.cost[what][0] + 600 and self.buy(p, what):
                    return
        if self.stay == "home":
            return
        go = self.rescue_at if self.stay == "rescue" else None
        if go is None and left < self.dist[p["at"]][self.rescue_at] / 2.4 + 40:
            go = self.rescue_at
        if go is not None:
            if p["at"] != go:
                p["road"], p["at"] = self.dist[p["at"]][go] / 2.6, go
            return
        want = {"cash": 1.0, "ammo": 3.0 if p["ammo"] < 60 else 0.8, "food": 3.5 if p["food"] < 400 else 1.0,
                "heal": 6 if p["hp"] < 0.5 * hp else 0.1, "cure": 40 if p["sick"] else 0.02}
        best = None
        for i, n in enumerate(self.nodes):
            strong = p["hp"] > 0.7 * hp and len(p["pals"]) >= 2 and p["ammo"] > 80
            if n["den"] and (not strong or p["sick"]):
                continue
            worth = sum(min(12, n["goods"][k]) * v for k, v in want.items()) + (sum(4 * n["goods"][r] for r in d["recruits"]) if self.helpers else 0)
            worth += 0.6 * sum(min(12, n["boxed"][k]) * v for k, v in want.items())
            if worth > 0.3:
                score = worth / (self.dist[p["at"]][i] / 2.6 + 12) * self.rng.uniform(0.7, 1.3)
                best = max(best or (0, 0), (score, i))
        if best and best[1] != p["at"]:
            p["road"], p["at"] = self.dist[p["at"]][best[1]] / 2.6, best[1]
            if self.nodes[best[1]]["den"]:
                self.enter(p, self.nodes[best[1]])
        elif best:
            self.grab(p, self.nodes[best[1]], want)

    def enter(self, p, n):
        for r in self.d["foes"]:
            if n["goods"][r]:
                p["foes"][r] = p["foes"].get(r, 0) + n["goods"].pop(r)

    def grab(self, p, n, want):
        d = self.d
        p["work"] = 2.0 / self.skill
        for r in d["recruits"]:
            if self.helpers and n["goods"][r]:
                n["goods"][r] -= 1
                p["pals"].append([r, d["stats"][r]["hp"]])
                return
        bag = n["goods"] if any(n["goods"][k] for k in want if want[k] > 0.05) else n["boxed"]
        if bag is n["boxed"]:
            p["work"] = 5.0 / self.skill
        k = max((k for k in want if bag[k]), key=lambda k: want[k] * self.rng.uniform(0.5, 1.5), default=None)
        if k is None:
            return
        bag[k] -= 1
        if k in ("cash", "ammo", "food"):
            p["money" if k == "cash" else k] += self.rng.choice(d["pickups"][k])
        elif k == "heal":
            p["hp"] = d["stats"]["hero"]["hp"]
        else:
            p["sick"] = 0

    def battle(self, p, busy):
        d, foes = self.d, p["foes"]
        hero = d["stats"]["hero"]
        size = sum(foes.values())
        if size <= 0:
            p["bite"] = max(0, p["bite"] - 1)
            return
        aim = (0.55 if busy else 0.9) * (0.75 + 0.25 * self.skill)
        up = 3 + p["gun"]
        shot = [(self.dps["hero"], aim)] + [(self.dps[r], 0.6) for r, _h in p["pals"]]
        if p["ammo"] > 0 and self.fight:
            for (dmg, hits, rate, _r, bonus, kind), eff in shot:
                if not dmg or not foes:
                    continue
                r = max(foes, key=foes.get)
                st = d["stats"][r]
                each = max(0.5, dmg + bonus * up - st.get("armor", 0)) * self.fit(kind, r) * hits * rate * eff
                killed = min(foes[r], each / st["hp"])
                foes[r] -= killed
                p["ammo"] -= killed
                if foes[r] <= 0.02:
                    del foes[r]
            p["ammo"] = max(0, p["ammo"])
        body = 1 + len(p["pals"])
        room, hurt, biters = 7 + 2 * body, 0.0, 0.0
        for r, n in sorted(foes.items(), key=lambda x: -self.dps[x[0]][3]):
            dmg, hits, rate, reach, _b, _k = self.dps[r]
            touch = min(n, room)
            room -= touch
            miss = (0.55 if reach > 40 else 0.26) / self.skill * (1.6 if busy or p["ammo"] <= 0 else 1)
            hurt += touch * max(0.5, dmg - hero.get("armor", 0) - 3 - p["armor"]) * hits * rate * min(0.9, miss)
            if r in d["biters"]:
                biters += touch
        mine = hurt / (1 + 0.9 * len(p["pals"]))
        p["hp"] -= mine
        rest = hurt - mine
        for pal in p["pals"]:
            pal[1] -= rest / len(p["pals"])
        p["pals"] = [x for x in p["pals"] if x[1] > 0]
        if any(d["units"][r] == "Terran Medic" for r, _h in p["pals"]):
            p["hp"] = min(hero["hp"], p["hp"] + 3)
        p["bite"] += min(1.0, biters * 0.12 / self.skill / (1 + 0.5 * len(p["pals"]))) - 0.35
        p["bite"] = max(0, p["bite"])
        if p["bite"] >= d["infection"]["contact"] and not p["sick"]:
            p["sick"], p["bite"] = d["infection"]["time"], 0

    def play(self):
        d, c, t, empty = self.d, self.d["clock"], 0, 0
        while t < c["total"] + 240:
            t += 1
            left = c["total"] - t
            turn = min(t, c["total"] - 1) % (c["day"] + c["night"])
            night = turn >= c["day"]
            spec = d["nights"][min(t // (c["day"] + c["night"]), len(d["nights"]) - 1)]
            live = [p for p in self.team if not p["dead"] and not p["out"]]
            for p in self.team:
                p["pay"] = p.get("pay", 0) + 1
                if p["pay"] >= d["stipend"]["every"]:
                    p["pay"] = 0
                    p["money"] += p["stipend"] * d["stipend"]["amount"]
            for p in live:
                den = p["at"] < len(self.nodes) and self.nodes[p["at"]]["den"]
                p["food"] -= 1 / d["hunger"]
                if turn == 0 and not den:
                    p["foes"], p["coming"] = {}, []
                if den and t % den["pack"]["every"] == 0 and sum(p["foes"].values()) < den["pack"]["cap"]:
                    for r, n in den["pack"]["foes"].items():
                        p["foes"][r] = p["foes"].get(r, 0) + n
                if night and not den:
                    many = sum(p["foes"].values()) + sum(sum(x[1].values()) for x in p["coming"])
                    if t % spec["every"] == 0 and many < spec["cap"]:
                        p["coming"].append((t + self.delay * self.rng.uniform(0.5, 1.4), spec["pack"]))
                    if turn == c["day"] and spec.get("special"):
                        p["coming"].append((t + self.delay, spec["special"]))
                if p["coming"] and p["coming"][0][0] <= t:
                    for r, n in p["coming"].pop(0)[1].items():
                        p["foes"][r] = p["foes"].get(r, 0) + n
                self.battle(p, p["work"] > 0 or p["road"] > 0)
                if p["sick"]:
                    p["sick"] -= 1
                    if not p["sick"]:
                        p["hp"], p["why"] = 0, "감염"
                if p["food"] <= 0:
                    p["hp"], p["why"] = 0, "굶음"
                if p["hp"] <= 0:
                    p.update(dead=1, sick=0, bite=0, foes={}, coming=[], road=0, work=0)
                    p["why"] = p["why"] or "전투"
                    continue
                if left <= 0 and p["at"] == self.rescue_at and p["road"] <= 0:
                    p["out"] = True
                    continue
                p["road"], p["work"] = max(0, p["road"] - 1), max(0, p["work"] - 1)
                if not p["road"] and not p["work"]:
                    self.choose(p, left)
            for p in self.team:                                     # 부활
                if p["dead"]:
                    p["dead"] += 1
                    r = d["revive"]
                    if p["dead"] > 6 / self.skill and self.buys and (not p["lives"] or p["money"] >= r["cost"]):
                        p["money"] -= r["cost"] if p["lives"] else 0
                        p.update(dead=0, lives=p["lives"] + 1, hp=d["stats"]["hero"]["hp"], at=p["home"], food=max(0, p["food"]) + r["food"], why=None)
            walking = [p for p in self.team if not p["dead"] and not p["out"]]
            if not walking:
                if any(p["out"] for p in self.team):
                    return True, t
                empty += 1
                if empty >= d["revive"]["grace"]:
                    return False, t
            else:
                empty = 0
        return any(p["out"] for p in self.team), t


def rate(d, stats, people, games, **how):
    """(탈출한 사람의 비율 %, 진 판이 끝난 때의 가운데 값). 여럿일 때 한 명만 타도 이기지만, 못 탄 사람이 많으면 어려운 맵이다."""
    share, lost = 0, []
    for s in range(games):
        game = Game(d, stats, people, 1000 * people + s, **how)
        won, t = game.play()
        share += sum(p["out"] for p in game.team) / people / games
        if not won:
            lost.append(t)
    lost.sort()
    return 100 * share, lost[len(lost) // 2] / 60 if lost else None


def check_play(d, stats, quick=None):
    few = quick or int(os.environ.get("ZOMBIE_GAMES", 30))
    team = d["players"]
    no, report = [], []
    for name, people, games, how in (("익숙한 한 명", 1, few, {}), ("서툰 한 명", 1, few, {"skill": 0.6}),
                                     ("익숙한 여럿", team, max(4, few // 3), {}), ("서툰 여럿", team, max(4, few // 3), {"skill": 0.6})):
        win, when = rate(d, stats, people, games, **how)
        lo, hi = GOOD[name]
        report.append(f"모의 {name}({people}인): {win:.0f}% 탈출" + (f", 지는 때 {when:.0f}분쯤" if when else ""))
        if win < lo:
            no.append(f"{name}: {win:.0f}% 만 탈출합니다({lo}~{hi}% 여야 합니다). 떼(cap·pack)를 줄이거나 every 를 늘리고, "
                      + ("지는 때가 늦으니 뒤쪽 밤을 먼저 고치세요." if when and when * 60 > d["clock"]["total"] * 0.6 else "처음 탄약·식량이나 거리의 물자를 늘리세요."))
        elif win > hi:
            no.append(f"{name}: {win:.0f}% 가 탈출합니다({lo}~{hi}% 여야 합니다). 뒤쪽 밤의 cap·pack 을 키우거나 물자를 줄이세요."
                      + (" 혼자일 때만 그러면 absent_loot 을 올리세요." if people == 1 else ""))
    for name, how in (("시작 자리에서 버티기", {"stay": "home"}), ("구조 자리에서 버티기", {"stay": "rescue"}),
                      ("싸우지 않고 줍기만", {"fight": False}), ("상점 안 쓰기", {"shop": False})):
        win, _when = rate(d, stats, 1, max(6, few // 3), **how)
        report.append(f"모의 {name}(1인): {win:.0f}% 탈출")
        if win > LAZY:
            no.append(f"{name}만 해도 {win:.0f}% 가 이깁니다({LAZY}% 까지). " + {
                "시작 자리에서 버티기": "처음 식량·탄약을 줄이거나 hunger 를 빠르게 하세요.",
                "구조 자리에서 버티기": "처음 식량·탄약을 줄이거나 hunger 를 빠르게 하세요.",
                "싸우지 않고 줍기만": "적의 수나 피해를 늘리세요.",
                "상점 안 쓰기": "거리의 식량·탄약을 줄여 돈을 쓸 까닭을 만드세요."}[name])
    reject(no)
    return report
