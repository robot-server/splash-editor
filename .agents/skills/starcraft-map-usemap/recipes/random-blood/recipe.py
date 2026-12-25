#!/usr/bin/env python3
"""랜덤 유닛으로 싸우고 킬을 모아 영웅을 뽑는 난투(블러드) 맵의 골격.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design my-design.json out.scx
    python3 recipe.py --design my-design.json --unit 연사="Terran Ghost" out.scx
    python3 recipe.py --design my-design.json --extra more.json --extra-triggers more.txt out.scx

여기에는 트리거를 만드는 기술과 놀이가 되는지 재는 검사만 있다. 구도, 지형, 유닛, 수치,
글은 모두 설계 파일에서 온다. 설계를 쓰는 순서는 NOTES.md 에 있다. 검사에 하나라도 걸리면
맵을 내보내지 않고 까닭을 알려 준다.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import random
import struct
import subprocess
import sys
from collections import deque

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import scmap  # noqa: E402
import simulate  # noqa: E402
from scmap import CliError  # noqa: E402

NEUTRAL = "Player 12"        # 판 전체의 값을 적는 곳
ME = "Current Player"
CYCLE = 2 / 23.81            # 하이퍼 트리거가 있을 때 트리거 한 바퀴의 초
START = 9                    # 첫 유닛을 정하는 때 (Elapsed Time, 약 6초). 안내를 읽을 틈이다
ENDING = 4.0                 # 승패 글을 읽을 시간 (초)
LEAVING = 25.0               # 벙커가 부서진 뒤 나갈 때까지 (초)
ROLL_BITS = (1, 2, 3, 4)     # 기본 유닛 종류 (16종까지)
TIER_BITS = (5, 6, 7, 8)     # 영웅 등급 (16분의 몇)
PICK_BITS = (9, 10, 11)      # 등급 안에서 고르기 (등급마다 8명까지)
AIM_BITS = (12, 13, 14, 15)  # 컴퓨터가 어디로 갈지

# 플레이어마다 하나씩 쓰는 값. 이 맵에 나올 수 없는 건물의 죽음 수에 적는다.
SLOTS = {
    "on": "Terran Machine Shop", "bye": "Terran Comsat Station", "act": "Terran Nuclear Silo",
    "type": "Terran Control Tower", "clock": "Terran Covert Ops", "steps": "Terran Physics Lab",
    "roll": "Terran Science Facility", "tier": "Terran Academy", "owed": "Terran Starport",
    "aim": "Terran Factory", "think": "Terran Barracks", "won": "Terran Refinery",
    "over": "Terran Supply Depot",            # 판 전체의 값이라 P12 칸에 적는다
}
DRAW, PICK = 1, 2            # act 의 값: 등급 뽑기, 등급 안에서 고르기

# 업그레이드마다 연구하는 건물
LABS = {0: "Terran Engineering Bay", 7: "Terran Engineering Bay",
        1: "Terran Armory", 2: "Terran Armory", 8: "Terran Armory", 9: "Terran Armory",
        3: "Zerg Evolution Chamber", 10: "Zerg Evolution Chamber", 11: "Zerg Evolution Chamber",
        4: "Zerg Spire", 12: "Zerg Spire", 5: "Protoss Forge", 13: "Protoss Forge",
        6: "Protoss Cybernetics Core", 14: "Protoss Cybernetics Core"}
POWERED = ("Protoss Forge", "Protoss Cybernetics Core")     # 파일런이 있어야 돌아간다
FIRST_LEVEL = 3              # 2·3단계의 요구 건물에 걸리지 않게 3단계에서 시작한다

# 연구하지 않아도 쓰는 기술 {유닛: 기술}. "사용 불가" 로 막으면 이 유닛도 못 쓴다.
# OpenBW 의 unit_can_use_tech 에서 옮겼고 게임에서 확인하지는 않았다.
OWN_TECH = {10: [0], 20: [0], 19: [3], 23: [5], 25: [5], 9: [6, 7], 22: [2, 6, 7], 28: [8], 29: [8],
            102: [8], 34: [34], 103: [11], 52: [11, 14, 15, 16], 53: [11], 54: [11], 45: [12, 13, 17, 18],
            49: [12, 13, 17, 18], 46: [14, 15, 16], 51: [16, 17, 19], 104: [16], 79: [19, 20],
            87: [19, 20], 86: [21, 22], 98: [25]}
MINES, VULTURE = 3, 2

# 일꾼이 지을 수 있는 것과 먼저 있어야 하는 건물, 지을 수 있는 일꾼
BUILDS = {"Protoss Pylon": (None, "Protoss Probe"),
          "Protoss Photon Cannon": ("Protoss Forge", "Protoss Probe"),
          "Terran Missile Turret": ("Terran Engineering Bay", "Terran SCV")}
WORKERS = ("Protoss Probe", "Terran SCV", "Zerg Drone")
DEPOT = "Protoss Nexus"      # 커맨드 센터는 떠올라 버리고 해처리는 크립과 라바가 생긴다. 어느 일꾼이든 넥서스를 쓴다

PARTS = {"concept", "dilemmas", "players", "map", "rules", "units", "text"}


class Refused(ValueError):
    """설계가 최소 품질에 못 미친다."""


def need(ok, why: str) -> None:
    if not ok:
        raise Refused(why)


def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return json.loads(proc.stdout)


# --- 설계를 읽고 재기: 맵을 만들지 않고 알 수 있는 것 ---

def fighters(units: dict) -> dict:
    return {**units["squads"], **units["heroes"]}


def named(units: dict) -> dict:
    """이름과 능력치를 새로 붙이는 유닛 모두."""
    return {**fighters(units), "core": units["core"], "chooser": units["chooser"]}


def drawable(units: dict, tier: int) -> list[str]:
    return [r for r, h in units["heroes"].items() if h["tier"] == tier and h.get("draw", True)]


def guns_of(stats: dict, uid: int) -> tuple[int | None, int | None]:
    """지상 무기와 공중 무기 번호. 전차와 골리앗은 포탑 쪽에 달려 있다."""
    out = []
    for key in ("ground_weapon", "air_weapon"):
        found = None
        for n in (uid, stats[str(uid)]["subunit1"]):
            if found is None and str(n) in stats and stats[str(n)][key] < 130:
                found = stats[str(n)][key]
        out.append(found)
    return out[0], out[1]


def resolve(units: dict, stats: dict) -> dict[str, int]:
    """역할마다 유닛 번호를 찾고, 놀이가 깨지는 유닛을 막는다."""
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    ids, guns = {}, {}
    can_hit_air = 0
    for role, spec in named(units).items():
        name = spec["unit"]
        need(name in by_name, f"{role}: 모르는 유닛입니다: {name} (splash-cli unit types 참고)")
        uid = by_name[name]
        row, (gun, flak), why = stats[str(uid)], guns_of(stats, uid), None
        building = bool(row["staredit_group"] & 0x10)
        if name in scmap.CRASHING_UNITS or row["invincible"]:
            why = "더미 유닛입니다"
        elif role == "core":
            if not building or gun is not None or name in LABS.values() or name == DEPOT:
                why = "지키는 건물은 스스로 공격하지 않고 다른 일도 없는 건물이어야 합니다"
        elif building or row["speed"] == 0 or name.endswith("(Siege Mode)"):
            why = "움직이지 못합니다"
        elif role == "chooser":
            if gun is not None:
                why = "비콘에 올리는 유닛은 공격하지 않는 유닛이어야 합니다"
        elif row["permanent_cloak"] or row["cloakable"] or "Dark Templar" in name:
            why = "숨을 수 있는데 이 맵에는 탐지 수단이 없습니다"
        elif name in ("Zerg Lurker", "Infested Terran", "Zerg Scourge"):
            why = "명령 없이 나가 싸우지 못하거나 한 번 공격하면 사라집니다"
        elif gun is None:
            why = "지상을 때리는 무기가 없습니다"
        elif row["flyer"] and role in units["squads"]:
            why = "기본 유닛은 지상 유닛이어야 합니다. 공중은 영웅만 됩니다"
        need(not why, f"{role}: {name} 은 쓸 수 없습니다 — {why}")
        if uid in ids.values():
            other = next(r for r, i in ids.items() if i == uid)
            raise Refused(f"{role} 과 {other} 이 같은 유닛({name})입니다. "
                          "이름과 능력치가 종류마다 하나라 나눌 수 없습니다")
        if role not in ("chooser", "core"):
            for g in {gun, flak} - {None}:
                need(g not in guns, f"{role} 과 {guns.get(g)} 이 같은 무기를 씁니다. "
                                    "피해가 무기마다 하나라 따로 정할 수 없습니다")
                guns[g] = role
            can_hit_air += role in units["squads"] and flak is not None
        ids[role] = uid
    flyers = [r for r in units["heroes"] if stats[str(ids[r])]["flyer"]]
    need(not flyers or 2 * can_hit_air >= len(units["squads"]),
         f"공중 영웅({', '.join(flyers)})이 있으면 기본 유닛의 절반은 공중을 때릴 수 있어야 합니다")
    techs = open_techs(units, ids)
    need(not (MINES in techs and VULTURE in ids.values()),
         "레이너 벌처가 마인을 쓰려면 마인을 열어야 하는데, 그러면 계속 나오는 기본 벌처도 마인을 "
         "세 개씩 깔아 맵이 마인으로 찹니다. 둘 중 하나를 다른 유닛으로 바꾸세요")
    return ids


def open_techs(units: dict, ids: dict) -> list[int]:
    """명단의 유닛이 원래 쓰는 기술. 이것만 열고, 회색으로 뜨지 않게 연구된 것으로 둔다."""
    return sorted({t for r in fighters(units) for t in OWN_TECH.get(ids[r], [])})


def upgrades(units: dict, stats: dict, ids: dict) -> dict[int, list[str]]:
    """명단의 유닛이 받는 공격·방어 업그레이드와 받는 역할."""
    out: dict[int, list[str]] = {}
    for role, spec in fighters(units).items():
        gun, flak = guns_of(stats, ids[role])
        body = stats[str(ids[role])]
        turret = stats.get(str(body["subunit1"]), body)
        found = {body["armor_upgrade"]}
        if spec.get("bonus", 1):
            for key, g in (("ground_dmg_upgrade", gun), ("air_dmg_upgrade", flak)):
                if g is not None:
                    found.add(body[key] if body[key] in LABS else turret[key])
        for up in found & set(LABS):
            out.setdefault(up, []).append(role)
    return dict(sorted(out.items()))


def check(design: dict, stats: dict) -> dict[str, int]:
    """설계만 보고 놀이가 되는지 잰다."""
    missing = PARTS - set(design)
    need(not missing, f"설계에 없는 항목: {', '.join(sorted(missing))}. NOTES.md 의 설계 순서를 보세요")
    need(set(design) <= PARTS, "이 골격에 없는 항목입니다: " + ", ".join(sorted(set(design) - PARTS))
         + ". 규칙을 더하려면 --extra-triggers 를 씁니다")
    need(len(design["concept"]) >= 10, "concept 에 플레이어가 처한 상황을 한 문장으로 적으세요")
    need(2 <= len(design["dilemmas"]) <= 4, "dilemmas 에 계속 하게 되는 고민을 두세 가지 적으세요")
    plan, rules, units = design["map"], design["rules"], design["units"]
    people, computers = design["players"]["humans"], design["players"]["computers"]
    seats = people + computers
    known = {"goal", "spawn", "tickets", "buy", "draw", "upgrade", "computer"}
    need(set(rules) == known, "rules 의 항목은 " + ", ".join(sorted(known)) + " 입니다. "
         "다르면 원본의 놀이에서 벗어납니다: " + ", ".join(sorted(set(rules) ^ known)))

    # 구도: 저마다 제 방이 있고 가운데에서 만난다
    need(people >= 1 and computers >= 2, "혼자 와도 싸울 상대가 있게 컴퓨터를 둘 이상 두세요")
    need(5 <= seats <= 8, f"방은 5~8개여야 난투가 됩니다 (지금 {seats}개)")
    need(len(plan["rooms"]) == seats, f"방 자리는 {seats}개여야 합니다 (지금 {len(plan['rooms'])}개)")
    w, h = plan["size"]
    fx, fy, fw, fh = plan["field"]
    need(0 <= fx and 0 <= fy and fx + fw <= w and fy + fh <= h, "field 가 맵 밖으로 나갑니다")
    for i, (x, y) in enumerate(plan["rooms"], 1):
        need(fx + 6 <= x <= fx + fw - 6 and fy + 6 <= y <= fy + fh - 6, f"{i}번 방이 field 안에 있어야 합니다")
        for j, (a, b) in enumerate(plan["rooms"][:i - 1], 1):
            need(math.hypot(a - x, b - y) >= 18, f"{j}번과 {i}번 방이 너무 가깝습니다 (18칸 이상)")
        need(math.hypot(x - plan["center"][0], y - plan["center"][1]) >= 18,
             f"{i}번 방이 가운데와 너무 가깝습니다 (18칸 이상)")
    for name, box in {**booth_boxes(design), "yard": plan["yard"]}.items():
        x, y, bw, bh = box
        need(0 <= x and 0 <= y and x + bw <= w and y + bh <= h, f"{name} 이 맵 밖으로 나갑니다: {box}")
        need(x >= fx + fw or x + bw <= fx or y >= fy + fh or y + bh <= fy, f"{name} 이 field 와 겹칩니다")
    boxes = [*booth_boxes(design).items(), ("yard", plan["yard"])]
    for i, (a, p) in enumerate(boxes):
        for b, q in boxes[:i]:
            need(p[0] >= q[0] + q[2] + 10 or q[0] >= p[0] + p[2] + 10 or p[1] >= q[1] + q[3] + 6
                 or q[1] >= p[1] + p[3] + 6, f"{a} 와 {b} 가 붙어 있습니다. 지형 경계가 번지므로 "
                 "옆으로 10칸, 위아래로 6칸 이상 띄우세요")

    # 규칙
    goal, every = rules["goal"], rules["tickets"]["every"]
    need(goal % every == 0 and 20 <= goal // every <= 80,
         f"목표 킬은 시민을 주는 킬 수({every})의 20~80배여야 합니다. 뽑기가 너무 적거나 많습니다")
    bonus = rules["tickets"]["bonus_every"]
    need(bonus % every == 0, "tickets.bonus_every 는 tickets.every 의 배수여야 합니다")
    need(0.8 <= rules["spawn"]["seconds"] <= 5, "유닛은 0.8~5초마다 하나씩 나와야 합니다")
    need(15 <= rules["spawn"]["cap"] <= 60, "한 사람이 거느리는 수는 15~60 입니다. 많으면 1700 제한에 걸립니다")
    up = rules["upgrade"]
    need(1 <= up["levels"] <= 50 and up["ore"] >= FIRST_LEVEL * up["step"],
         f"업그레이드는 1~50단계이고, 첫 값(ore)은 단계마다 오르는 값(step)의 {FIRST_LEVEL}배 이상이어야 합니다")
    need(3 <= len(units["squads"]) <= 12, "기본 유닛은 3~12종이어야 합니다")
    weights = rules["draw"]["weights"]
    need(sum(weights) == 16 and 2 <= len(weights) <= 4,
         f"등급은 2~4개이고 확률의 합은 16 이어야 합니다 (지금 {weights})")
    heroes = units["heroes"]
    for tier, weight in enumerate(weights, 1):
        pool = drawable(units, tier)
        need(len(pool) <= 8, f"{tier}등급에서 뽑을 영웅은 8명까지입니다")
        need(bool(pool) == bool(weight), f"{tier}등급의 확률과 뽑을 영웅이 맞지 않습니다")
    pool = [r for r, h in heroes.items() if h.get("draw", True)]
    need(len(pool) >= 8, f"뽑을 영웅이 적어 뽑는 재미가 없습니다 (8명 이상, 지금 {len(pool)}명)")
    need(units["merges"], "모으면 합쳐지는 조합식이 하나는 있어야 합니다")
    for m in units["merges"]:
        for role in [*m["from"], m["to"]]:
            need(role in heroes, f"조합식에 없는 영웅이 있습니다: {role}")
        need(sum(m["from"].values()) >= 2, "조합에는 영웅이 둘 이상 필요합니다")
        need(m["to"] not in m["from"], f"조합 결과가 재료에 들어 있습니다: {m['to']}")
        power = lambda r: heroes[r]["hp"] * heroes[r]["damage"]
        need(power(m["to"]) > max(power(r) for r in m["from"]), f"조합한 {m['to']} 이 재료보다 약합니다")
    for s in units["specials"]:
        need(s["hero"] in heroes, f"specials 에 없는 영웅이 있습니다: {s['hero']}")
        need(s["kills"] < goal, f"목표 킬({goal})보다 늦게 나오는 특별 영웅은 볼 수 없습니다")
    reach = {*pool, *(m["to"] for m in units["merges"]), *(s["hero"] for s in units["specials"])}
    need(set(heroes) <= reach, "얻을 길이 없는 영웅: " + ", ".join(set(heroes) - reach))

    ids = resolve(units, stats)
    # 미네랄: 일꾼 영웅이 나와야 캐고, 캐야 업그레이드를 누를 수 있다
    miss = 1.0
    draws = goal // every // 2
    workers = [r for r in pool if heroes[r]["unit"] in WORKERS]
    for r in workers:
        tier = heroes[r]["tier"]
        miss -= weights[tier - 1] / 16 / len(drawable(units, tier))
    need(workers and miss ** draws <= .2,
         "판의 절반이 지나도 일꾼 영웅을 못 뽑을 때가 많아 업그레이드를 누를 수 없습니다. "
         f"일꾼({', '.join(WORKERS)})을 흔한 등급에 두거나 하나 더 넣으세요")
    labs = {LABS[u] for u in upgrades(units, stats, ids)}
    for b in units["build"]:
        need(b["unit"] in BUILDS, f"일꾼이 지을 수 있는 것은 {', '.join(BUILDS)} 입니다: {b['unit']}")
        lab, worker = BUILDS[b["unit"]]
        need(lab is None or lab in labs, f"{b['unit']} 을 지으려면 {lab} 이 필요한데 이 명단에는 없습니다")
        need(worker in {heroes[r]["unit"] for r in workers}, f"{b['unit']} 을 지을 {worker} 가 명단에 없습니다")
    need(all(b["unit"] != "Protoss Photon Cannon" for b in units["build"])
         or any(b["unit"] == "Protoss Pylon" for b in units["build"]), "캐논을 지으려면 파일런도 지을 수 있어야 합니다")
    check_text(design)
    cols, items = int(plan["yard"][2] // 5), len(yard_items(design, stats, ids))
    need(cols >= 3, "yard 의 폭은 15칸 이상이어야 합니다")
    tall = people * math.ceil(items / cols) * 4
    need(tall <= plan["yard"][3], f"업그레이드 건물이 한 사람에 {items}개라 yard 의 높이가 {tall}칸은 되어야 합니다")
    return ids


# 글 칸과 그 칸이 꼭 알려야 하는 값
SLOTS_OF_TEXT = {
    "title": (), "description": ("goal",), "people": (), "computers": (), "board": ("goal",),
    "objectives": ("goal", "core", "every", "recipes"), "recipe": ("parts", "to"), "part": ("name", "count"),
    "intro": ("core",), "new_squad": ("name",), "ticket": ("kills",), "drawn": ("rank", "name", "note"),
    "special": ("name",), "merged": ("name",), "no_money": ("price",), "bought": (),
    "out_me": ("core",), "out_other": ("player",), "won": ("goal",), "won_last": (), "lost": ("goal",),
    "pad_attack": (), "pad_center": (), "pad_draw": (), "pad_reset": (), "pad_buy": ("price",),
}


def check_text(design: dict) -> None:
    text = design["text"]
    want = {*SLOTS_OF_TEXT, "ranks", "briefing", "tips", "unit_names"}
    need(set(text) == want, "text 의 칸이 다릅니다: " + ", ".join(sorted(set(text) ^ want)))
    for slot, values in SLOTS_OF_TEXT.items():
        need(text[slot].strip(), f"text.{slot} 이 비어 있습니다")
        for v in values:
            need("{" + v + "}" in text[slot], f"text.{slot} 에 {{{v}}} 가 없어 알려야 할 것이 빠집니다")
    need(len(text["ranks"]) >= max(h["tier"] for h in design["units"]["heroes"].values()),
         "text.ranks 에 등급마다 이름을 적으세요")
    need(3 <= len(text["briefing"]) <= 8, "text.briefing 은 3~8문장입니다")
    need(len(text["tips"]) >= 3, "text.tips 에 판 중간에 알려 줄 것을 셋 이상 적으세요")
    names = show_names(design)
    twice = {n for n in names.values() if list(names.values()).count(n) > 1}
    need(not twice, f"이름이 겹칩니다: {', '.join(sorted(twice))}")
    for role, hero in design["units"]["heroes"].items():
        need(hero.get("note", "").strip(), f"{role}: note 에 무엇을 잘하는 영웅인지 한 줄 적으세요")
    everything = json.dumps([text, design["units"]], ensure_ascii=False)
    for bad in ("을(를)", "이(가)", "은(는)", "와(과)"):
        need(bad not in everything, f"화면 글에 {bad} 를 쓰지 않습니다. 조사가 필요 없게 고쳐 쓰세요")


def show_names(design: dict) -> dict[str, str]:
    """역할마다 화면에 보일 이름. --unit 으로 바꾼 역할은 unit_names 에서 찾는다."""
    table = design["text"]["unit_names"]
    return {role: spec.get("name") or table.get(spec["unit"], spec["unit"].split(" (")[0])
            for role, spec in named(design["units"]).items()}


def values(design: dict) -> dict:
    """모든 글에서 쓸 수 있는 자리표."""
    text, rules, names = design["text"], design["rules"], show_names(design)
    lines = [text["recipe"].format(
        parts=" + ".join(text["part"].format(name=names[r], count=n) for r, n in m["from"].items()),
        to=names[m["to"]]) for m in design["units"]["merges"]]
    return {"goal": rules["goal"], "every": rules["tickets"]["every"], "price": rules["buy"]["price"],
            "bonus": rules["tickets"]["bonus_every"], "core": names["core"], "chooser": names["chooser"],
            "recipes": "\n".join(lines)}


# --- 자리: 방과 가운데는 설계가 정하고, 거기에 딸린 자리는 여기서 셈한다 ---

def aim_pads(design: dict) -> list[tuple[float, float]]:
    """공격할 곳을 고르는 비콘. 0 은 가운데, 나머지는 방의 방향대로 둘러놓아 맵을 줄인 꼴이다."""
    cx, cy, _ = design["map"]["center"]
    ax, ay = design["map"]["booths"]["attack"]
    far = max(max(abs(x - cx), abs(y - cy)) for x, y in design["map"]["rooms"])
    return [(ax, ay)] + [(ax + (x - cx) / far * 6, ay + (y - cy) / far * 6) for x, y in design["map"]["rooms"]]


def booth_boxes(design: dict) -> dict[str, list[float]]:
    booths = design["map"]["booths"]
    need(set(booths) == {"attack", "hero", "shop"}, "booths 는 attack, hero, shop 셋입니다")
    return {name: [x - w / 2, y - h / 2, w, h] for name, (w, h) in
            {"attack": (20, 19), "hero": (15, 8), "shop": (17, 8)}.items() for x, y in [booths[name]]}


def spots(design: dict) -> dict[str, tuple[float, float, float, float]]:
    """로케이션 이름과 가운데 좌표, 크기 (타일). 화면에 안 보이는 이름이라 영문으로 못 박는다."""
    plan = design["map"]
    cx, cy, size = plan["center"]
    fx, fy, fw, fh = plan["field"]
    hero, shop = plan["booths"]["hero"], plan["booths"]["shop"]
    out = {"field": (fx + fw / 2, fy + fh / 2, fw, fh), "center": (cx, cy, size, size)}
    for i, (x, y) in enumerate(plan["rooms"], 1):
        out[f"room {i}"] = (x, y, 16, 16)
        out[f"base {i}"] = (x, y, 7, 7)
    for i, (x, y) in enumerate(aim_pads(design)):
        out[f"aim {i}"] = (x, y, 2, 2)
        if i:
            out[f"pen {i}"] = (x, y + 2, 2, 1.5)
    out.update({"attack home": (plan["booths"]["attack"][0] + 2.5, plan["booths"]["attack"][1] + 2, 2, 2),
                "tickets": (hero[0] - 4, hero[1], 4, 4), "hero booth": (*hero, 15, 8),
                "pad draw": (hero[0] + 4, hero[1], 2, 2), "shop home": (*shop, 2, 2),
                "pad reset": (shop[0] - 5, shop[1], 2, 2), "pad buy": (shop[0] + 5, shop[1], 2, 2)})
    return out


def yard_items(design: dict, stats: dict, ids: dict) -> list[str]:
    """사람마다 받는 업그레이드 건물. 전기가 필요한 건물은 파일런 바로 옆에 오게 줄을 세운다."""
    labs = list(dict.fromkeys(LABS[u] for u in upgrades(design["units"], stats, ids)))
    powered = [n for n in labs if n in POWERED]
    if powered:
        powered.insert(1, "Protoss Pylon")
    return powered + [n for n in labs if n not in POWERED]


# --- 지형 ---

def painter(design: dict):
    """설계의 ground 목록을 읽어 (x, y) -> 지형 이름(빈 곳은 None)을 돌려준다.

    위에서부터 차례로 덧칠한다. terrain 이 null 이면 도려낸다. each 가 "room" 이면 방마다
    한 번씩 그리고, 이때 자리는 [방에서 가운데로 간 비율, 옆으로 벗어난 칸] 으로 적는다.
    """
    plan = design["map"]
    cx, cy, _ = plan["center"]

    def wave(x, y, amount):
        return amount * (math.sin(x * .55 + y * .21) + .8 * math.sin(y * .47 - x * .3))

    def turn(spot, room):
        t, side = spot
        dx, dy = cx - room[0], cy - room[1]
        far = math.hypot(dx, dy)
        return room[0] + dx * t - dy / far * side, room[1] + dy * t + dx / far * side

    marks = []
    for op in plan["ground"]:
        need(op["shape"] in ("ellipse", "box", "path", "ring"), f"모르는 모양입니다: {op['shape']}")
        for room in plan["rooms"] if op.get("each") == "room" else [None]:
            place = (lambda s, r=room: turn(s, r)) if room else tuple
            points = [place(p) for p in (op["points"] if op["shape"] == "path" else [op["at"]])]
            marks.append((op["terrain"], op["shape"], points, op.get("size"), op.get("width", 0), op.get("rough", 0)))
    floor = plan["floor"]
    for x, y, w, h in [*booth_boxes(design).values(), plan["yard"]]:
        marks.append((floor, "box", [(x + w / 2, y + h / 2)], [w, h], 0, 0))

    def inside(x, y, shape, points, size, width, rough):
        extra = wave(x, y, rough) if rough else 0
        if shape == "path":
            best = 1e9
            for (ax, ay), (bx, by) in zip(points, points[1:]):
                vx, vy = bx - ax, by - ay
                t = max(0, min(1, ((x - ax) * vx + (y - ay) * vy) / (vx * vx + vy * vy or 1)))
                best = min(best, math.hypot(x - ax - t * vx, y - ay - t * vy))
            return best <= width / 2 + extra
        dx, dy = x - points[0][0], y - points[0][1]
        if shape == "box":
            return abs(dx) <= size[0] / 2 + extra and abs(dy) <= size[1] / 2 + extra
        r = math.hypot(dx / size[0], dy / size[1])
        mean = (size[0] + size[1]) / 2
        if shape == "ring":
            return abs(r - 1) * mean <= width / 2 + extra
        return (r - 1) * mean <= extra

    def at(x, y):
        found = None
        for terrain, *rest in marks:
            if inside(x, y, *rest):
                found = terrain
        return found
    return at


def lay_terrain(cli, design: dict) -> None:
    """바탕 위에 layers 의 첫 지형을 먼저 깔고 나머지를 얹는다. 경계는 ISOM 이 이어 준다."""
    plan = design["map"]
    types = cli.terrain_types()
    used = {plan["base"], plan["floor"], *plan["layers"], *(op["terrain"] for op in plan["ground"])} - {None}
    need(used <= set(types), "이 타일셋에는 없는 지형입니다: " + ", ".join(sorted(used - set(types)))
         + f" (있는 것: {', '.join(types)})")
    need(used - {plan["base"]} <= set(plan["layers"]), "layers 에 빠진 지형: "
         + ", ".join(sorted(used - {plan["base"]} - set(plan["layers"]))))
    at = painter(design)
    w, h = plan["size"]
    here = {(x, y): at(x, y) for y in range(h) for x in range(y % 2 * 2, w, 4)}
    strokes = []
    for n, layer in enumerate(plan["layers"]):
        strokes += [(x, y, types[layer], 1) for (x, y), t in here.items() if t == layer or (n == 0 and t)]
    cli.isom_batch(strokes)


def decorate(cli, design: dict, routes: list[tuple[int, int]]) -> int:
    """풀과 돌을 흩는다. 방에서 가운데로 가는 가장 짧은 길(routes)과 방, 가운데는 비워 둔다."""
    plan = design["map"]
    fx, fy, fw, fh = plan["field"]
    rooms = [(fx + fw * i // 3, fy + fh * j // 3, fw // 3, fh // 3) for j in range(3) for i in range(3)]
    clear = [(int(x) - 8, int(y) - 8, 16, 16) for x, y in plan["rooms"]]
    cx, cy, size = plan["center"]
    clear.append((int(cx - size / 2), int(cy - size / 2), int(size), int(size)))
    clear += [(x - 3, y - 3, 7, 7) for x, y in routes[::3]]
    return scmap.decorate_rim(cli, plan["tileset"], rooms, random.Random(7), keep_clear=clear,
                              band=60, density=.25, want_tiles=900)


class Paths:
    """땅에서 길을 잰다. walk 는 걸을 수 있는 타일의 표다."""

    def __init__(self, design: dict, walk: list[list[bool]]):
        self.design, self.walk = design, walk
        self.w, self.h = design["map"]["size"]
        # 양옆이 막힌 좁은 틈을 뺀 땅. 큰 유닛이 끼지 않고 지나갈 수 있는 곳이다
        self.wide = [[all(0 <= y + j < self.h and 0 <= x + i < self.w and walk[y + j][x + i]
                          for i in (-1, 0, 1) for j in (-1, 0, 1)) for x in range(self.w)] for y in range(self.h)]

    def flood(self, grid, spot) -> dict:
        start = (int(spot[0]), int(spot[1]))
        seen, queue = {start: 0.0}, deque([start])
        while queue:
            x, y = queue.popleft()
            for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= b < self.h and 0 <= a < self.w and grid[b][a] and (a, b) not in seen:
                    seen[a, b] = seen[x, y] + 1
                    queue.append((a, b))
        return seen

    def steps(self, a, b, trail: list | None = None) -> float:
        """걸어서 몇 칸인지. 여덟 방향으로 잰다. trail 을 주면 지나간 칸을 담는다."""
        import heapq
        start, goal = (int(a[0]), int(a[1])), (int(b[0]), int(b[1]))
        best, heap, came = {start: 0.0}, [(0.0, start)], {}
        while heap:
            d, (x, y) = heapq.heappop(heap)
            if (x, y) == goal:
                spot = goal
                while trail is not None and spot in came:
                    trail.append(spot)
                    spot = came[spot]
                return d
            if d > best[x, y]:
                continue
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    p = x + i, y + j
                    if p != (x, y) and 0 <= p[0] < self.w and 0 <= p[1] < self.h and self.wide[p[1]][p[0]]:
                        nd = d + math.hypot(i, j)
                        if nd < best.get(p, 1e9):
                            best[p] = nd
                            came[p] = x, y
                            heapq.heappush(heap, (nd, p))
        return math.inf

    def routes(self) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        for room in self.design["map"]["rooms"]:
            self.steps(room, self.design["map"]["center"], out)
        return out

    def walks(self) -> dict[tuple[int, int], float]:
        """(0, 방) 은 가운데까지, (방, 방) 은 방끼리 걷는 칸. 0 은 가운데다."""
        nodes = [self.design["map"]["center"], *self.design["map"]["rooms"]]
        out = {}
        for i, a in enumerate(nodes):
            for j, b in enumerate(nodes[:i]):
                out[i, j] = out[j, i] = self.steps(a, b)
        return out


def sketch(design: dict) -> Paths:
    """지형을 깔지 않고 설계의 그림만으로 어림한 길. 모의만 돌릴 때 쓴다."""
    at = painter(design)
    w, h = design["map"]["size"]
    return Paths(design, [[at(x, y) is not None for x in range(w)] for y in range(h)])


class Ground(Paths):
    """다 깔린 지형을 읽어 길과 터를 잰다."""

    def __init__(self, cli, design: dict):
        w, h = design["map"]["size"]
        self.tileset = design["map"]["tileset"]
        self.tiles = cli.tiles(0, 0, w, h)
        props = scmap.tileset_tiles(cli, self.tileset)
        self.build = [[bool(props.get(v, (0,) * 5)[2]) for v in row] for row in self.tiles]
        mini = scmap.walk_grid(cli, self.tileset, 0, 0, w, h)
        super().__init__(design, [[all(mini[y * 4 + j][x * 4 + i] for i in range(4) for j in range(4))
                                   for x in range(w)] for y in range(h)])

    def check(self) -> dict:
        """길, 막힌 곳, 자리마다의 거리, 지형의 변화를 재고 걷는 거리를 돌려준다."""
        plan = self.design["map"]
        center = plan["center"][:2]
        out = []
        for i, room in enumerate(plan["rooms"], 1):
            d = self.steps(room, center)
            need(d < math.inf, f"{i}번 방에서 가운데로 가는 길이 끊겼거나 세 칸보다 좁습니다. ground 의 path 를 "
                               "넓히거나 도려낸 곳을 옮기세요")
            need(self.rect(int(room[0]) - 2, int(room[1]) - 1, 5, 3), f"{i}번 방 한가운데가 건물을 지을 수 없는 "
                 "지형입니다. 지을 수 있는 지형으로 바꾸세요 (NOTES.md 의 지형 표)")
            near = sum(self.wide[y][x] for y in range(self.h) for x in range(self.w)
                       if math.hypot(x - room[0], y - room[1]) <= 6)
            need(near >= 80, f"{i}번 방이 좁아 유닛이 끼입니다 (벙커 둘레 6칸 안에 넓은 땅 {near}칸, 80칸 이상)")
            out.append(d)
        need(max(out) <= min(out) * 1.12, "방마다 가운데까지 거리가 달라 자리 운이 생깁니다: "
             + ", ".join(f"{d:.0f}" for d in out) + "칸. 12% 안으로 맞추세요")
        near = self.walks()
        for (a, b), d in near.items():
            need(not (a and b) or d >= .6 * min(out), f"{a}번과 {b}번 방이 바로 붙어 있습니다. 방 사이를 막거나 띄우세요")
        x, y, bw, bh = (int(v) for v in plan["yard"])
        need(self.rect(x + 1, y + 1, bw - 2, bh - 2), "yard 가 건물을 지을 수 없는 지형입니다. "
             "floor 를 지을 수 있는 지형으로 바꾸세요 (NOTES.md 의 지형 표)")
        land = self.flood(self.walk, center)
        islands = {name: (x + w / 2, y + h / 2) for name, (x, y, w, h) in
                   {**booth_boxes(self.design), "yard": plan["yard"]}.items()}
        for name, spot in islands.items():
            here = self.flood(self.walk, spot)
            need(not set(here) & set(land), f"{name} 이 싸움터와 이어져 있습니다. 사이를 더 띄우세요")
            for other, there in islands.items():
                need(other == name or (int(there[0]), int(there[1])) not in here, f"{name} 과 {other} 가 이어져 있습니다")
        # 비콘을 오가는 유닛이 정말 갈 수 있는지
        where = spots(self.design)
        for a, group in (("attack home", [n for n in where if n.startswith("aim ")]),
                         ("tickets", ["pad draw"]), ("shop home", ["pad reset", "pad buy"])):
            here = self.flood(self.walk, where[a])
            for b in group:
                need((int(where[b][0]), int(where[b][1])) in here, f"{a} 에서 {b} 로 갈 수 없습니다")
        kinds: dict[str, int] = {}
        names = scmap.group_terrain_name(self.tileset)
        for x, y in land:
            name = names.get(self.tiles[y][x] >> 4, "?")
            kinds[name] = kinds.get(name, 0) + 1
        top = max(kinds.values()) / len(land)
        need(top <= .72, f"싸움터의 {top:.0%} 가 한 가지 지형이라 빈 벌판으로 보입니다. ground 에 다른 지형을 더 얹으세요")
        fw, fh = plan["field"][2:]
        need(.25 <= len(land) / (fw * fh) <= .8, f"걸을 수 있는 땅이 싸움터의 {len(land) / (fw * fh):.0%} 입니다 "
             "(25~80%). 방과 길을 나누는 빈 곳이 있어야 구도가 삽니다")
        return near

    def rect(self, x, y, w, h, pad=0) -> bool:
        return all(0 <= b < self.h and 0 <= a < self.w and self.build[b][a] and self.walk[b][a]
                   for b in range(y - pad, y + h + pad) for a in range(x - pad, x + w + pad))

    def mine(self, room, patches: int):
        """방 안에서 미네랄을 받는 건물과 미네랄 자리를 찾는다. 되도록 가운데에서 먼 쪽이다."""
        cx, cy, _ = self.design["map"]["center"]
        x0, y0 = int(room[0]), int(room[1])
        apart = lambda a, b, w, h: max(a - x0, x0 - a - w + 1, b - y0, y0 - b - h + 1)
        homes = sorted(((x, y) for x in range(x0 - 12, x0 + 9) for y in range(y0 - 11, y0 + 9)
                        if apart(x, y, 4, 3) >= 4 and self.rect(x, y, 4, 3)),
                       key=lambda p: -math.hypot(p[0] + 2 - cx, p[1] + 1.5 - cy))
        for hx, hy in homes:
            taken, found = [], []
            cells = [(x, y) for x in range(hx - 9, hx + 12) for y in range(hy - 6, hy + 9)
                     if self.rect(x, y, 2, 1) and apart(x, y, 2, 1) >= 4
                     and (x - (hx + 4) >= 3 or hx - (x + 2) >= 3 or y - (hy + 3) >= 3 or hy - (y + 1) >= 3)]
            cells.sort(key=lambda p: (max(hx - p[0] - 2, p[0] - hx - 4, 0) + max(hy - p[1] - 1, p[1] - hy - 3, 0),
                                      -math.hypot(p[0] - cx, p[1] - cy)))
            for x, y in cells:
                if len(found) < patches and all(x + 2 <= a or a + 2 <= x or y != b for a, b in taken):
                    if max(abs(x + 1 - hx - 2), abs(y - hy - 1)) <= 7:
                        found.append((x, y))
                        taken.append((x, y))
            if len(found) == patches:
                return (hx, hy), found
        raise Refused(f"({x0}, {y0}) 방에 미네랄과 건물을 놓을 터가 없습니다. 방을 넓히거나 지을 수 있는 지형으로 까세요")


# --- 트리거 ---

def esc(text: str) -> str:
    """설계의 글을 트리거 글 안에 넣을 꼴로 바꾼다."""
    out = []
    for ch in text:
        if ch == "\n":
            out.append("\\r\\n")
        elif ch in '"\\':
            out.append("\\" + ch)
        elif ord(ch) < 32:
            out.append(f"\\x{ord(ch):02X}")
        else:
            out.append(ch)
    return "".join(out)


def trig(owners, conditions: list[str], actions: list[str], keep: bool = True) -> str:
    who = ",".join(f'"{o}"' for o in owners)
    body = actions + (["Preserve Trigger()"] if keep else [])
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


def var(name: str, how: str, n: int, who: str = ME) -> str:
    return f'Deaths("{who}", "{SLOTS[name]}", {how}, {n})'


def put(name: str, how: str, n: int, who: str = ME) -> str:
    return f'Set Deaths("{who}", "{SLOTS[name]}", {how}, {n})'


def ore(how: str, n: int) -> str:
    return f'Set Resources("{ME}", {how}, {n}, ore)'


def bits(switches, value: int) -> list[str]:
    """스위치 묶음이 이 값일 때."""
    return [f'Switch("Switch {s}", {"set" if value >> i & 1 else "not set"})'
            for i, s in enumerate(switches)]


def shuffle(switches) -> list[str]:
    return [f'Set Switch("Switch {s}", randomize)' for s in switches]


def cycles(seconds: float) -> int:
    return max(1, round(seconds / CYCLE))


def triggers(design: dict) -> str:
    rules, units, text = design["rules"], design["units"], design["text"]
    humans = design["players"]["humans"]
    seats = humans + design["players"]["computers"]
    everyone = [f"Player {i}" for i in range(1, seats + 1)]
    people, computers = everyone[:humans], everyone[humans:]
    clock = everyone[-1]                    # 하이퍼 트리거와 판 진행을 맡는다. Wait 는 여기서만 쓴다
    names, fixed = show_names(design), values(design)
    heroes, squads = units["heroes"], units["squads"]
    unit = {r: s["unit"] for r, s in named(units).items()}
    chooser, core = unit["chooser"], unit["core"]
    goal, tickets, price = rules["goal"], rules["tickets"], rules["buy"]["price"]
    playing = var("on", "Exactly", 1)
    pulse = var("clock", "At least", cycles(rules["spawn"]["seconds"]))
    out: list[str] = []
    add = lambda *a, **k: out.append(trig(*a, **k))

    def say(line, **kw):                    # 그 트리거를 도는 플레이어에게만 보인다
        return f'Display Text Message(Always Display, "{esc(line.format(**{**fixed, **kw}))}")'

    def tell(p, line, **kw):                # 컴퓨터에게는 글을 띄우지 않는다
        return [say(line, **kw)] if p in people else []

    def bring(what, where, how, n, who=ME):
        return f'Bring("{who}", "{what}", "{where}", {how}, {n})'

    def create(what, n, where):
        return f'Create Unit("{ME}", "{what}", {n}, "{where}")'

    def order(what, a, b):
        return f'Order("{ME}", "{what}", "{a}", "{b}", attack)'

    # 자리 잡기
    for p in everyone:
        add([p], ["Always()"], [f'Set Alliance Status("{q}", Enemy)' for q in everyone if q != p]
            + [put("on", "Set To", 1)], keep=False)
    for i, p in enumerate(people, 1):
        add([p], ["Always()"], [
            f'Center View("base {i}")', f'Set Mission Objectives("{esc(text["objectives"].format(**fixed))}")',
            say(text["intro"]), 'Minimap Ping("attack home")'], keep=False)
    for i, p in enumerate(computers):       # 컴퓨터끼리 한꺼번에 마음을 바꾸지 않게 어긋나게 시작한다
        add([p], ["Always()"], [put("think", "Set To", i * cycles(rules["computer"]["think"]) // len(computers))],
            keep=False)
    for n, line in enumerate(text["tips"], 1):
        add(people, [playing, f"Elapsed Time(At least, {round(n * 45 / .672)})"], [say(line)], keep=False)

    # 기본 유닛. 한 번 정해지면 리셋할 때까지 같은 유닛이 계속 나온다.
    add(everyone, [playing, f"Elapsed Time(At least, {START})"], [put("roll", "Set To", 1)], keep=False)
    add(everyone, [playing, var("roll", "Exactly", 1)], shuffle(ROLL_BITS))
    for i, p in enumerate(everyone, 1):
        for k, role in enumerate(squads):
            # 비콘 옆에 견본을 세워 누가 무슨 유닛인지 모두가 보게 한다
            add([p], [playing, var("roll", "Exactly", 1)] + bits(ROLL_BITS, k),
                [put("type", "Set To", k + 1), put("roll", "Set To", 0), create(unit[role], 1, f"pen {i}"),
                 f'Set Invincibility("{ME}", "{unit[role]}", "pen {i}", enable)']
                + tell(p, text["new_squad"], name=names[role]))
    add(everyone, [playing], [put("clock", "Add", 1)])
    for i, p in enumerate(everyone, 1):
        for k, role in enumerate(squads, 1):
            add([p], [playing, pulse, var("type", "Exactly", k),
                      bring("Men", "field", "At most", rules["spawn"]["cap"] - 1)],
                [create(unit[role], 1, f"base {i}")])

    # 킬을 모으면 시민을 받는다. 컴퓨터는 시민 없이 바로 뽑는다.
    for n in range(1, goal // tickets["every"]):
        kills = n * tickets["every"]
        count = 1 + (tickets["bonus"] if kills % tickets["bonus_every"] == 0 else 0)
        add(everyone, [playing, var("steps", "Exactly", n - 1), f'Kill("{ME}", "Any unit", At least, {kills})'],
            [put("steps", "Set To", n), put("owed", "Add", count), say(text["ticket"], kills=kills, count=count)])
    for s in units["specials"]:
        add(everyone, [playing, f'Kill("{ME}", "Any unit", At least, {s["kills"]})'],
            [create(unit[s["hero"]], 1, "center"), 'Minimap Ping("center")',
             say(text["special"], name=names[s["hero"]], kills=s["kills"])], keep=False)
    add(people, [playing, var("owed", "At least", 1)],
        [create(chooser, 1, "tickets"), put("owed", "Subtract", 1), 'Minimap Ping("hero booth")',
         f'Set Invincibility("{ME}", "{chooser}", "hero booth", enable)'])
    add(computers, [playing, var("owed", "At least", 1), var("act", "Exactly", 0)],
        [put("owed", "Subtract", 1), put("act", "Set To", DRAW)])

    # 비콘
    add(people, [playing, bring(chooser, "pad draw", "At least", 1), var("act", "Exactly", 0)],
        [f'Remove Unit At Location("{ME}", "{chooser}", 1, "pad draw")', put("act", "Set To", DRAW)])
    back = f'Move Unit("{ME}", "{chooser}", All, "%s", "shop home")'
    add(people, [playing, bring(chooser, "pad reset", "At least", 1), var("type", "At least", 1)],
        [back % "pad reset"] + [f'Kill Unit("{ME}", "{unit[r]}")' for r in squads]
        + [put("type", "Set To", 0), put("roll", "Set To", 1)])
    add(people, [playing, bring(chooser, "pad buy", "At least", 1), f'Accumulate("{ME}", At least, {price}, ore)'],
        [back % "pad buy", ore("Subtract", price), put("owed", "Add", 1), say(text["bought"])])
    add(people, [playing, bring(chooser, "pad buy", "At least", 1)], [back % "pad buy", say(text["no_money"])])
    for k in range(seats + 1):              # 시민이 서 있는 동안 기본 유닛이 모두 그리로 간다
        add(people, [playing, pulse, bring(chooser, f"aim {k}", "At least", 1)],
            [order(unit[r], "field", f"room {k}" if k else "center") for r in squads])

    # 영웅 뽑기. 등급을 먼저 정하고 그 안에서 고른다. 고르기만 다시 굴리므로 등급 확률은 그대로다.
    drawing = [playing, var("act", "Exactly", DRAW)]
    add(everyone, drawing, shuffle(TIER_BITS))
    table = [t for t, w in enumerate(rules["draw"]["weights"], 1) for _ in range(w)]
    for value, tier in enumerate(table):
        add(everyone, drawing + bits(TIER_BITS, value), [put("tier", "Set To", tier), put("act", "Set To", PICK)])
    picking = [playing, var("act", "Exactly", PICK)]
    add(everyone, picking, shuffle(PICK_BITS))
    for i, p in enumerate(everyone, 1):
        for t in range(1, len(rules["draw"]["weights"]) + 1):
            pool = drawable(units, t)
            size = (len(pool) - 1).bit_length()
            for k, role in enumerate(pool):
                add([p], picking + [var("tier", "Exactly", t)] + bits(PICK_BITS[:size], k),
                    [create(unit[role], 1, f"base {i}"), put("act", "Set To", 0)]
                    + tell(p, text["drawn"], rank=text["ranks"][t - 1], name=names[role], note=heroes[role]["note"]))
        # 재료가 모두 살아 있으면 저절로 합쳐진다
        for m in units["merges"]:
            add([p], [playing] + [f'Command("{ME}", "{unit[r]}", At least, {n})' for r, n in m["from"].items()],
                [f'Remove Unit At Location("{ME}", "{unit[r]}", {n}, "Anywhere")' for r, n in m["from"].items()]
                + [create(unit[m["to"]], 1, f"base {i}")] + tell(p, text["merged"], name=names[m["to"]]))
    full = [unit[r] for r, h in heroes.items() if h.get("energy")]
    if full:
        add(everyone, [playing, pulse], [f'Modify Unit Energy("{ME}", "{u}", 100, 0, "Anywhere")' for u in full])

    # 컴퓨터는 이따금 갈 곳을 다시 고른다. 살아 있는 방이 아니면 가운데로 간다.
    add(computers, [playing], [put("think", "Add", 1)])
    thinking = [playing, var("think", "At least", cycles(rules["computer"]["think"]))]
    add(computers, thinking, shuffle(AIM_BITS) + [put("aim", "Set To", 0)])
    for k, p in enumerate(everyone, 1):
        add(computers, thinking + bits(AIM_BITS, k - 1) + [var("on", "Exactly", 1, p)], [put("aim", "Set To", k)])
    for k in range(seats + 1):
        to = f"room {k}" if k else "center"
        add(computers, thinking + [var("aim", "Exactly", k)], [order("Men", "field", to)])
        for i, p in enumerate(computers, humans + 1):
            if i != k:
                add([p], [playing, pulse, var("aim", "Exactly", k)], [order("Men", f"base {i}", to)])
    add(computers, thinking, [put("think", "Set To", 0)])
    add(everyone, [pulse], [put("clock", "Set To", 0)])

    # 벙커가 부서지면 탈락한다. 나간 사람은 거느린 유닛이 0 이 되므로 같은 조건에 걸린다.
    for i, p in enumerate(everyone, 1):
        add([clock], ["Elapsed Time(At least, 5)", var("on", "Exactly", 1, p),
                      f'Command("{p}", "{core}", At most, 0)'],
            [put("on", "Set To", 0, p), put("bye", "Set To", 1, p),
             f'Kill Unit("{p}", "Men")', f'Kill Unit("{p}", "Buildings")'], keep=False)
        others = [q for q in people if q != p]
        if others:
            add(others, [var("bye", "At least", 1, p)], [say(text["out_other"], player=i), f'Minimap Ping("room {i}")'],
                keep=False)
    add(people, [var("bye", "At least", 1)], [say(text["out_me"])], keep=False)
    add([clock], ["Always()"], [f'Leader Board Kills("{esc(text["board"].format(**fixed))}", "Any unit")',
                                "Leaderboard Computer Players(enable)"], keep=False)
    for p in people:
        add([clock], [var("bye", "At least", 1, p)], [put("bye", "Add", 1, p)])
    add(people, [var("bye", "At least", cycles(LEAVING)), var("over", "Exactly", 0, NEUTRAL)], ["Defeat()"], keep=False)

    # 먼저 목표 킬을 채우거나 혼자 남으면 이긴다
    going = [playing, var("over", "Exactly", 0, NEUTRAL)]
    add(everyone, going + [f'Kill("{ME}", "Any unit", At least, {goal})'],
        [put("over", "Set To", 1, NEUTRAL), put("won", "Set To", 1)], keep=False)
    for p in people:
        add([p], going + ["Elapsed Time(At least, 10)"] + [var("on", "Exactly", 0, q) for q in everyone if q != p],
            [put("over", "Set To", 1, NEUTRAL), put("won", "Set To", 2)], keep=False)
    told = var("over", "At least", 2, NEUTRAL)
    for won, line in ((1, "won"), (2, "won_last"), (0, "lost")):
        add(people, [var("won", "Exactly", won), told], [say(text[line])], keep=False)
        add(people, [var("won", "Exactly", won), var("over", "At least", cycles(ENDING), NEUTRAL)],
            ["Victory()" if won else "Defeat()"], keep=False)
    add([clock], [var("over", "At least", 1, NEUTRAL)], [put("over", "Add", 1, NEUTRAL)])
    return scmap.TRIGGER_SEP.join(out + scmap.hyper_triggers(clock))


def briefing(design: dict) -> str:
    text, fill = design["text"], values(design)
    who = 'Briefing("All players"){\n'
    goal = esc(text["objectives"].format(**fill))
    body = [f'\tShow Portrait("{design["units"]["heroes"][design["units"]["portrait"]]["unit"]}", 0);\n']
    for line in text["briefing"]:
        line = line.format(**fill)
        ms = 3000 + 90 * len(line)          # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + "".join(body) + "}"])


# --- 조립 ---

def patch_chk(cli, design: dict, stats: dict, ids: dict, looks: list[dict]) -> None:
    """무기 피해, 업그레이드, 기술, 생산을 CHK 에서 한 번에 고친다.

    모두 막은 뒤 이 명단이 쓰는 것만 연다. 속도·사거리 업그레이드는 끝난 것으로 두어
    버튼 없이 효과만 받는다(레이너 벌처와 토라스크도 받는다).
    """
    units, up = design["units"], design["rules"]["upgrade"]
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    chk, packed = cli.path + ".chk", cli.path + ".dmg.scx"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        body, at = {}, 0
        while at + 8 <= len(raw):
            body[bytes(raw[at:at + 4])] = at + 8
            at += 8 + struct.unpack_from("<I", raw, at + 4)[0]

        def fill(name, offset, size, value):
            start = body[name] + offset
            raw[start:start + size] = bytes([value]) * size

        def word(name, offset, value):
            struct.pack_into("<H", raw, body[name] + offset, value)

        for spec, uid in [(s, ids[r]) for r, s in fighters(units).items()] \
                + [(s, by_name[s["unit"]]) for s in [*units["build"], *looks] if "damage" in s]:
            for gun in set(guns_of(stats, uid)) - {None}:    # 능력치 228종 다음이 무기 피해, 그다음이 업그레이드분
                word(b"UNIx", 228 * 16 + 2 * gun, spec["damage"])
                word(b"UNIx", 228 * 16 + 130 * 2 + 2 * gun, spec.get("bonus", 1))
        # PUNI: 플레이어별 가능 12x228, 기본 가능 228, 기본 따름 12x228
        fill(b"PUNI", 0, 13 * 228, 0)
        fill(b"PUNI", 13 * 228, 12 * 228, 1)
        for b in units["build"]:
            fill(b"PUNI", 12 * 228 + by_name[b["unit"]], 1, 1)
        # PUPx: 플레이어별 최대·시작 24x61, 기본 최대·시작 2x61, 기본 따름 12x61
        fill(b"PUPx", 0, 24 * 61, 0)
        fill(b"PUPx", 24 * 61, 16, 0)
        fill(b"PUPx", 24 * 61 + 16, 45, 1)
        fill(b"PUPx", 25 * 61, 16, 0)
        fill(b"PUPx", 25 * 61 + 16, 45, 1)
        fill(b"PUPx", 26 * 61, 12 * 61, 1)
        for n in upgrades(units, stats, ids):
            fill(b"PUPx", 24 * 61 + n, 1, FIRST_LEVEL + up["levels"])
            fill(b"PUPx", 25 * 61 + n, 1, FIRST_LEVEL)
            # UPGx: 기본값 따름 61(+1), 미네랄, 단계마다 더하는 미네랄, 가스, 더하는 가스, 시간, 더하는 시간
            fill(b"UPGx", n, 1, 0)
            # 게임은 3단계에서 4단계로 갈 때 이미 세 번 오른 값을 받는다. 첫 값이 ore 가 되게 뺀다
            for k, value in enumerate((max(0, up["ore"] - FIRST_LEVEL * up["step"]), up["step"], 0, 0, 30, 0)):
                word(b"UPGx", 62 + k * 122 + 2 * n, value)
        # PTEx: 플레이어별 가능·연구됨 24x44, 기본 가능·연구됨 2x44, 기본 따름 12x44
        fill(b"PTEx", 0, 26 * 44, 0)
        fill(b"PTEx", 26 * 44, 12 * 44, 1)
        for t in open_techs(units, ids):
            fill(b"PTEx", 24 * 44 + t, 1, 1)
            fill(b"PTEx", 25 * 44 + t, 1, 1)
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, packed)
        os.replace(packed, cli.path)
    finally:
        for path in (chk, packed):
            if os.path.exists(path):
                os.unlink(path)


BEACONS = {"pad_attack": "Terran Beacon", "pad_center": "Terran Flag Beacon", "pad_draw": "Protoss Beacon",
           "pad_reset": "Zerg Beacon", "pad_buy": "Protoss Flag Beacon"}


def set_units(cli, design: dict, stats: dict, ids: dict, looks: list[dict]) -> None:
    by_name = {row["name"]: n for n, row in stats.items()}
    names, fill = show_names(design), values(design)
    units, text = design["units"], design["text"]

    def shape(uid, spec, name=None, ore_cost=0, build_time=1):
        row = stats[str(uid)]
        cli.edit("unitdef", "set", cli.path, str(uid), "--default", "off",
                 "--hp", str(spec.get("hp", max(1, row["hp"]))), "--shields", "0",
                 "--armor", str(spec.get("armor", row["armor"])), "--minerals", str(ore_cost), "--gas", "0",
                 "--build-time", str(build_time), *(["--name", name] if name else []))

    for role, spec in named(units).items():
        shape(ids[role], spec, names[role])
    for spec in units["build"]:
        shape(by_name[spec["unit"]], spec, spec["name"], spec["ore"], 150)
    for slot, beacon in BEACONS.items():
        cli.edit("unitdef", "set", cli.path, by_name[beacon], "--name", text[slot].format(**fill))
    for look in looks:                      # 더 얹은 유닛의 이름과 능력치
        uid = by_name[look["unit"]]
        need(int(uid) not in ids.values(), f"{look['unit']} 은 이미 설계가 씁니다. 설계의 units 에서 고치세요")
        if {"hp", "armor", "damage"} & set(look):
            shape(uid, look, look.get("name"))
        elif "name" in look:
            cli.edit("unitdef", "set", cli.path, uid, "--name", look["name"])
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    patch_chk(cli, design, stats, ids, looks)


def add_locations(cli, design: dict, more: list[dict]) -> None:
    where = spots(design)
    w, h = design["map"]["size"]
    for loc in more:
        need(loc["name"] not in where and loc["name"] != "Anywhere", f"이미 쓰는 로케이션 이름입니다: {loc['name']}")
        where[loc["name"]] = (*loc["at"], *loc["size"])
    for name, (x, y, bw, bh) in where.items():
        edges = [max(0, x - bw / 2), max(0, y - bh / 2), min(w, x + bw / 2), min(h, y + bh / 2)]
        cli.edit("location", "add", cli.path, *(str(round(v * 32)) for v in edges), "--name", name)


def place_units(cli, design: dict, stats: dict, ids: dict, land: Ground, more: list[dict]) -> None:
    plan, units, where = design["map"], design["units"], spots(design)
    humans = design["players"]["humans"]
    safe: list[str] = []                    # 다치지 않게 할 유닛

    def put_at(what, x, y, owner, invincible=False):
        tx, ty = math.floor(x), math.floor(y)
        cli.place(what, tx, ty, owner=owner, check=False, sub_x=round((x - tx) * 32), sub_y=round((y - ty) * 32))
        if invincible:
            safe.append(what)

    sizes = {row["name"]: (row["place_w"], row["place_h"]) for row in stats.values()}

    def building(what, x, y, owner, invincible=False):
        """건물을 타일 격자에 맞춰 놓는다."""
        bw, bh = sizes[what]
        put_at(what, *(math.floor(v) + n % 2 / 2 for v, n in ((x, bw), (y, bh))), owner, invincible)

    chooser, core = units["chooser"]["unit"], units["core"]["unit"]
    for p, (x, y) in enumerate(plan["rooms"], 1):
        put_at("Start Location", x, y, p)
        building(core, x, y, p)
        put_at(BEACONS["pad_attack"], *where[f"aim {p}"][:2], p)
        if p > humans:
            continue
        for name in ("attack home", "shop home"):
            put_at(chooser, where[name][0] + (p % 3 - 1) * .4, where[name][1] + (p // 3 - 1) * .4, p, True)
        (hx, hy), patches = land.mine((x, y), units["depot"]["patches"])
        building(DEPOT, hx + 2, hy + 1.5, p, True)
        for a, b in patches:
            put_at("Mineral Field (Type 1)", a + 1, b + .5, 12)
    put_at(BEACONS["pad_center"], *where["aim 0"][:2], 12)
    for slot, name in (("pad_draw", "pad draw"), ("pad_reset", "pad reset"), ("pad_buy", "pad buy")):
        put_at(BEACONS[slot], *where[name][:2], 12)
    yx, yy, yw, _ = plan["yard"]            # 사람마다 줄을 바꿔 새로 시작한다
    items, cols = yard_items(design, stats, ids), int(yw // 5)
    lines = math.ceil(len(items) / cols)
    for p in range(1, humans + 1):
        for n, what in enumerate(items):
            building(what, yx + n % cols * 5 + 2.5, yy + ((p - 1) * lines + n // cols) * 4 + 2, p, True)
    for one in more:
        cli.place(one["unit"], *one["at"], owner=one.get("owner", 12))
        if one.get("invincible"):
            safe.append(one["unit"])
    for row in cli.units():
        if row["type_name"] in safe:
            cli.edit("unit", "set", cli.path, str(row["index"]), "--invincible", "on")
        elif row["type_name"] == "Mineral Field (Type 1)":
            cli.set_resource(row["index"], units["depot"]["ore"])


def build(out: str, design: dict, stats: dict, extra: dict | None = None, extra_triggers: str = "",
          games: int = simulate.GAMES) -> dict:
    """맵을 만든다. games 가 0 이면 모의를 건너뛴다(테스트용). 검사에 걸리면 Refused 를 낸다."""
    extra = extra or {}
    unknown = set(extra) - {"locations", "units", "looks"}
    need(not unknown, f"extra 에서 모르는 항목입니다: {', '.join(sorted(unknown))}")
    need(out.lower().endswith(".scx"), "브루드워 맵이라 출력은 .scx 여야 합니다")
    ids = check(design, stats)
    plan, text, humans = design["map"], design["text"], design["players"]["humans"]
    computers = design["players"]["computers"]
    looks = extra.get("looks", [])
    tmp = out + ".part.scx"
    try:
        cli = scmap.new_map(tmp, *plan["size"], plan["tileset"], terrain=plan["base"], melee=False)
        lay_terrain(cli, design)
        Ground(cli, design).check()         # 장식을 얹기 전에 구도부터 본다
        decorate(cli, design, Ground(cli, design).routes())
        land = Ground(cli, design)
        walks = land.check()
        report = simulate.judge(design, stats, walks, games) if games else {}
        need(not report.get("why"), "모의 대전에서 걸렸습니다.\n  - " + "\n  - ".join(report.get("why", [])))
        fill = values(design)
        cli.set_map_name(text["title"].format(**fill), text["description"].format(**fill))
        scmap.setup_usemap_players(cli, humans, list(range(humans + 1, humans + computers + 1)), "terran", "zerg")
        for force, key in ((1, "people"), (2, "computers")):
            cli.edit("force", "set", tmp, str(force), "--name", text[key], "--random-allies", "off",
                     "--allied-victory", "off", "--shared-vision", "off")
        add_locations(cli, design, extra.get("locations", []))
        set_units(cli, design, stats, ids, looks)
        place_units(cli, design, stats, ids, land, extra.get("units", []))
        scmap.reveal_for_all(cli, humans, spacing=18)
        body = triggers(design)
        if extra_triggers.strip():
            body += scmap.TRIGGER_SEP + extra_triggers.strip()
        cli.apply_triggers(body)
        cli.apply_briefing(briefing(design))
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {"ids": ids, "walks": [walks[0, i] for i in range(1, len(plan["rooms"]) + 1)], **report}


def apply_units(design: dict, pairs: list[str]) -> dict:
    """--unit 역할=유닛. 체력과 피해는 그 역할의 값을 이어받고 이름은 unit_names 에서 찾는다."""
    design = copy.deepcopy(design)
    units = design["units"]
    for pair in pairs:
        role, sep, name = pair.partition("=")
        spot = next((units[g][role] for g in ("squads", "heroes") if role in units[g]),
                    units[role] if role in ("core", "chooser") else None)
        need(sep and spot is not None, "--unit 은 역할=유닛 꼴입니다. 역할: " + ", ".join(named(units)))
        spot["unit"] = name.strip()
        spot.pop("name", None)
    return design


GUIDE = """설계 파일이 없습니다. 이 레시피는 정해진 맵을 만들지 않습니다.
NOTES.md 의 "새 맵을 설계하는 순서" 를 따라 설계를 쓰고 --design 으로 주세요. 정할 것:
  concept, dilemmas  플레이어가 처한 상황 한 문장과 계속 하게 되는 고민 두세 가지
  players            사람 자리와 컴퓨터 수 (합이 방의 수)
  map                크기, 타일셋, 방 자리, 가운데, 길과 지형, 상점 자리
  rules              목표 킬, 유닛이 나오는 간격, 뽑기 확률, 업그레이드 값
  units              기본 유닛, 영웅, 조합식, 벙커, 일꾼과 미네랄
  text               화면에 보이는 모든 글
examples/ 는 보고 배우는 것입니다. 베껴서 조금 고치지 말고 새로 설계하세요."""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (.json)")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛")
    ap.add_argument("--extra", action="append", default=[], metavar="JSON",
                    help="더 얹을 로케이션·유닛·이름과 능력치 (여러 번 가능)")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="TXT",
                    help="레시피 트리거 뒤에 붙일 트리거 글 (여러 번 가능)")
    args = ap.parse_args(argv)
    if not args.design or not args.out:
        print(GUIDE, file=sys.stderr)
        return 2
    try:
        extra: dict = {}
        for path in args.extra:
            for key, rows in load_json(path).items():
                extra.setdefault(key, []).extend(rows)
        more = []
        for path in args.extra_triggers:
            with open(path, encoding="utf-8") as f:
                more.append(f.read().strip())
        got = build(args.out, apply_units(load_json(args.design), args.unit), unit_stats(), extra,
                    scmap.TRIGGER_SEP.join(more))
    except (OSError, ValueError, KeyError, CliError) as e:
        why = f"설계에 없는 항목: {e}" if isinstance(e, KeyError) else e
        print(f"맵을 내보내지 않았습니다: {why}", file=sys.stderr)
        return 1
    print(f"만들었습니다: {args.out}")
    print("  방에서 가운데까지: " + ", ".join(f"{d:.0f}" for d in got["walks"]) + "칸")
    for line in got.get("lines", []):
        print("  " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
