#!/usr/bin/env python3
"""세포 하나로 시작해 먹고 늘리고 갈래를 골라 진화하는 1~4인 협동 키우기 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py out.scx
    python3 recipe.py out.scx --unit bat="Kukulza (Mutalisk)" --theme my-theme.json --wake 900

진화 나무는 data/tree.json, 먹이와 포식자는 data/creatures.json, 규칙 수치는 data/rules.json,
보이는 글은 data/theme.json 에 있다. 설계 까닭과 옵션 표는 NOTES.md, 난이도 모의는 simulate.py 다.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import random
import re
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
sys.path.insert(0, HERE)
import scmap  # noqa: E402
import terrain  # noqa: E402
from scmap import CliError  # noqa: E402

SEATS = 4
PEOPLE = [f"Player {i}" for i in range(1, SEATS + 1)]
NURSE, WILD, SHOW = "Player 7", "Player 8", "Player 12"   # 알 주인, 먹이와 포식자, 전시
ME = "Current Player"
CELL, SPLIT, SPLITTING = "Zerg Hydralisk", "Zerg Lurker", "Zerg Lurker Egg"
NEST_UNIT, EYE_UNIT = "Mature Crysalis", "Zerg Overlord"
PAD_UNIT, BUSH_UNIT = "Zerg Beacon", "Zerg Flag Beacon"
TRIGGER_NAMES = {
    "Lurker Egg": "Zerg Lurker Egg", "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Tank)",
    "Rhynadon (Badlands Critter)": "Rhynadon (Badlands)", "Bengalaas (Jungle Critter)": "Bengalaas (Jungle)",
    "Scantid (Desert Critter)": "Scantid (Desert)", "Kakaru (Twilight Critter)": "Kakaru (Twilight)",
    "Ragnasaur (Ashworld Critter)": "Ragnasaur (Ash World)",
    "Ursadon (Ice World Critter)": "Ursadon (Ice World)",
    "Protoss Dark Templar (Hero)": "Dark Templar (Hero)", "Raszagal (Corsair)": "Raszagal (Dark Templar)",
    "Gerard DuGalle (BattleCruiser)": "Gerard DuGalle (Ghost)",
}
LURKER_TECH = 32
SCARAB_WEAPON, REAVERS = 82, ("Protoss Reaver", "Warbringer (Reaver)")

NEST = (48, 86)
SPAWN = (48, 80)                              # 세포가 태어나는 곳
BUSHES = ((16, 82), (80, 81), (17, 55), (79, 53))
SPARE_PADS = ((28, 57), (68, 57), (20, 26), (76, 26))     # 진화 갈래를 더할 때 쓰는 빈자리
INNER, OUTER = 5, 14                          # 수풀에서 숨는 칸, 포식자가 물러나는 칸 (타일)

LOOPS = 12                                    # 하이퍼 트리거가 1초에 도는 바퀴 수 (Fastest, 2프레임마다)
BEAT = 6                                      # 순찰과 수풀 명령은 이 바퀴마다 한 번
ENDING = 5 * LOOPS                            # 승패 글을 읽을 시간
FOODS = [1 << k for k in range(9, -1, -1)]    # 킬 점수 10 = 먹이 1. 큰 것부터 바꿔 준다
AWAKE = "Switch 1"

# 값은 이 맵에 나올 수 없는 건물의 죽음 수에 적는다.
SLOTS = ["Terran Machine Shop", "Terran Comsat Station", "Terran Nuclear Silo", "Terran Control Tower",
         "Terran Covert Ops", "Terran Physics Lab", "Terran Science Facility", "Terran Armory",
         "Terran Engineering Bay", "Terran Academy", "Terran Starport", "Terran Factory",
         "Terran Barracks", "Terran Refinery", "Terran Bunker", "Terran Supply Depot",
         "Terran Missile Turret", "Terran Command Center", "Protoss Nexus", "Protoss Gateway",
         "Protoss Forge", "Protoss Stargate", "Protoss Photon Cannon", "Protoss Assimilator",
         "Protoss Observatory", "Protoss Fleet Beacon", "Protoss Arbiter Tribunal",
         "Protoss Robotics Facility", "Protoss Shield Battery", "Protoss Cybernetics Core",
         "Protoss Templar Archives", "Protoss Citadel of Adun", "Protoss Pylon",
         "Protoss Robotics Support Bay", "Zerg Spawning Pool", "Zerg Evolution Chamber", "Zerg Spire",
         "Zerg Queen's Nest", "Zerg Nydus Canal", "Zerg Ultralisk Cavern"]


# --- 자료 ---

def load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def data(name: str):
    return load_json(os.path.join(HERE, "data", name))


def merge(base: dict, over: dict) -> dict:
    """바꿀 칸만 적은 파일을 기본값에 덮는다."""
    out = copy.deepcopy(base)
    for key, value in over.items():
        out[key] = merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return {row["name"]: {**row, "id": int(n)} for n, row in json.loads(proc.stdout).items()}


def roles(tree: list, wild: dict) -> dict[str, dict]:
    """능력치를 정하는 모든 역할. 진화 나무, 먹이, 포식자, 왕."""
    return {r["id"]: r for r in [*tree, *wild["prey"], *wild["hunters"], wild["boss"]]}


def trigger_name(unit: str) -> str:
    """unit-stats 와 트리거가 다르게 부르는 이름을 트리거 쪽으로 맞춘다."""
    return TRIGGER_NAMES.get(unit, unit)


def find_unit(stats: dict, name: str) -> dict:
    for key in stats:
        if name in (key, trigger_name(key)):
            return stats[key]
    raise ValueError(f"모르는 유닛입니다: {name} (splash-cli unit types 참고)")


def gun_of(stats: dict, row: dict, kind: str = "ground") -> int | None:
    if row["name"] in REAVERS:
        return SCARAB_WEAPON if kind == "ground" else None
    by_id = {r["id"]: r for r in stats.values()}
    for r in (row, by_id.get(row["subunit1"])):
        if r and r[f"{kind}_weapon"] < 130:
            return r[f"{kind}_weapon"]
    return None


def food_of(row: dict) -> int:
    """잡으면 받는 먹이. 킬 점수는 맵이 못 바꾸므로 유닛 종류가 정한다."""
    return row["destroy_score"] // 10


def check(tree: list, wild: dict, rules: dict, theme: dict, stats: dict) -> dict[str, dict]:
    """역할마다 유닛을 찾고, 놀이가 깨지는 구성을 까닭과 함께 막는다."""
    found, users, guns = {}, {}, {}
    every = roles(tree, wild)
    if len(every) != len(tree) + len(wild["prey"]) + len(wild["hunters"]) + 1:
        raise ValueError("id 가 겹칩니다. 진화 나무와 포식자의 id 는 모두 달라야 합니다")
    forms = {n["id"] for n in tree}
    prey, hunters = {p["id"] for p in wild["prey"]}, {h["id"] for h in wild["hunters"]}
    if tree[0]["unit"] != CELL:
        raise ValueError(f"맨 처음 모습은 {CELL} 이어야 합니다. 러커로 변태할 수 있는 유닛이 이것뿐입니다")
    for rid, spec in every.items():
        row = find_unit(stats, spec["unit"])
        name, gun, air, why = row["name"], gun_of(stats, row), gun_of(stats, row, "air"), None
        if name in scmap.CRASHING_UNITS or row["invincible"] or row["staredit_group"] & 0x10:
            why = "걸어 다니는 유닛이 아닙니다"
        elif row["speed"] == 0 or name.endswith("(Siege Mode)"):
            why = "움직이지 못합니다"
        elif name in (SPLIT, EYE_UNIT):
            why = "이 맵이 다른 일에 쓰는 유닛입니다"
        elif row["permanent_cloak"] or "Dark Templar" in name:
            why = "숨어 있어서 상대가 때리지 못합니다"
        elif name in ("Infested Terran", "Zerg Scourge"):
            why = "한 번 공격하면 사라집니다"
        elif rid not in prey and gun is None:
            why = "지상을 때리는 무기가 없습니다"
        elif rid in forms and row["flyer"]:
            why = "나는 모습은 못 씁니다. 왕지네와 집게벌레가 때리지 못해 안전하게 혼자 다 잡습니다"
        elif rid == wild["boss"]["id"] and (row["flyer"] or name in REAVERS):
            why = "왕은 모두가 때릴 수 있고 스스로 공격해야 합니다"
        elif rid in forms and name in REAVERS:
            why = "스캐럽을 만들 버튼이 없어 공격하지 못합니다"
        elif (rid in prey or rid in hunters) and food_of(row) < 1:
            why = "킬 점수가 없어 잡아도 먹이가 안 나옵니다"
        elif row["id"] in users:
            why = f"{users[row['id']]} 역할이 이미 씁니다. 이름과 체력이 종류마다 하나입니다"
        elif "damage" in spec and gun in guns:
            why = f"{guns[gun]} 역할과 같은 무기를 씁니다. 피해가 무기마다 하나입니다"
        if why:
            raise ValueError(f"{rid}: 쓸 수 없는 유닛입니다: {name}. {why}")
        if rid not in theme["names"]:
            raise ValueError(f"테마의 names 에 {rid} 이름이 없습니다")
        users[row["id"]] = rid
        if "damage" in spec:
            guns[gun] = guns[air] = rid
        found[rid] = row
    for node in tree[1:]:
        for need in {**node.get("needs", {}), **node.get("needs_two", {})}:
            if need not in forms:
                raise ValueError(f"{node['id']}: 진화 나무에 없는 모습이 필요하다고 적혀 있습니다: {need}")
        if bool(node.get("needs")) == bool(node.get("needs_two")):
            raise ValueError(f"{node['id']}: needs 와 needs_two 가운데 하나만 적습니다")
        if not node.get("gives", 1) <= node.get("limit", 0) <= 12:
            raise ValueError(f"{node['id']}: limit(거느릴 수 있는 수)은 gives 이상 12 이하로 적습니다")
        if node["id"] not in theme["traits"]:
            raise ValueError(f"테마의 traits 에 {node['id']} 설명이 없습니다")
    for group in [*wild["prey"], *wild["hunters"]]:
        if len(group["count"]) != SEATS or sum(group["count"]) == 0:
            raise ValueError(f"{group['id']}: count 는 1~{SEATS}인 마릿수 {SEATS}개입니다")
    if len(wild["prey"]) * 3 + len(wild["hunters"]) * 2 + len(BUSHES) + 8 > len(SLOTS):
        raise ValueError("먹이와 포식자 종류가 너무 많습니다")
    if not 300 <= rules["wake_clock"] <= 6000:
        raise ValueError("왕이 깨어나는 시계는 300~6000 이어야 합니다")
    return found


def give_pads(tree: list) -> list:
    """자리를 안 적은 갈래에 빈자리를 준다."""
    tree = copy.deepcopy(tree)
    taken = [tuple(n["pad"]) for n in tree if n.get("pad")]
    free = [p for p in SPARE_PADS if p not in taken]
    for node in tree[1:]:
        if not node.get("pad"):
            if not free:
                raise ValueError("진화 자리가 모자랍니다. 갈래에 pad 를 직접 적으세요")
            node["pad"] = list(free.pop(0))
    return tree


def small_forms(tree: list) -> list[dict]:
    """수풀에 숨을 수 있는 모습. 나머지는 몸집이 커서 못 숨는다."""
    return [n for n in tree if n.get("hides", n["id"] == tree[0]["id"])]


# --- 글 ---

def josa(word: str, mark: str) -> str:
    pairs = {"이": "이가", "가": "이가", "을": "을를", "를": "을를", "은": "은는", "는": "은는",
             "과": "과와", "와": "과와"}
    last = word[-1]
    code = (ord(last) - 0xAC00) % 28 if "가" <= last <= "힣" else 0
    if mark == "로":
        return "으로" if code not in (0, 8) else "로"      # 받침이 없거나 ㄹ 이면 "로"
    tail = code > 0
    return pairs[mark][0 if tail else 1]


def fill(text: str, **values) -> str:
    """{name} 은 값으로, {name|이} 는 받침에 맞는 조사를 붙인 값으로 바꾼다."""
    def swap(m):
        word = str(values[m[1]])
        return word + (josa(word, m[2]) if m[2] else "")
    return re.sub(r"\{(\w+)(?:\|(\w))?\}", swap, text)


def esc(text: str) -> str:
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


def needs_text(node: dict, theme: dict) -> str:
    names = theme["names"]
    if "needs_two" in node:
        items = [fill(theme["need_item"], name=names[k], count=n) if n > 1 else names[k]
                 for k, n in node["needs_two"].items()]
        return fill(theme["need_two"], list=", ".join(items))
    return theme["need_join"].join(fill(theme["need_item"], name=names[k], count=n)
                                   for k, n in node["needs"].items())


def fixed_values(rules: dict, tree: list, theme: dict) -> dict:
    """모든 글에서 쓸 수 있는 값. 유닛 이름은 {cell}, {king|이} 처럼 id 로 부른다."""
    return {**theme["names"], "clone": rules["clone_food"], "rebirth": rules["rebirth_seconds"],
            "first": tree[1]["needs"].get(tree[0]["id"], 1)}


# --- 트리거 ---

def trig(owners, conditions: list[str], actions: list[str], keep: bool = True) -> str:
    owners = [owners] if isinstance(owners, str) else owners
    who = ",".join(f'"{o}"' for o in owners)
    body = actions + (["Preserve Trigger()"] if keep else [])
    if len(conditions) > 16 or len(body) > 64:
        raise ValueError("트리거 하나에 조건은 16개, 동작은 64개까지입니다")
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


class Slots:
    """이름으로 부르는 죽음 수 칸."""

    def __init__(self):
        self.names: dict[str, str] = {}

    def __getitem__(self, name: str) -> str:
        if name not in self.names:
            self.names[name] = SLOTS[len(self.names)]
        return self.names[name]


def triggers(tree: list, wild: dict, rules: dict, theme: dict, stats: dict, slots: Slots) -> str:
    names, fixed = theme["names"], fixed_values(rules, tree, theme)
    unit = {rid: trigger_name(find_unit(stats, r["unit"])["name"]) for rid, r in roles(tree, wild).items()}
    folk = theme["forces"]["people"]           # 트리거는 세력을 이름으로 가리킨다
    boss, king = wild["boss"], unit[wild["boss"]["id"]]
    cell = unit[tree[0]["id"]]
    out: list[str] = []
    add = lambda *a, **k: out.append(trig(*a, **k))

    def var(name, how, n, who=WILD):
        return f'Deaths("{who}", "{slots[name]}", {how}, {n})'

    def put(name, how, n, who=WILD):
        return f'Set Deaths("{who}", "{slots[name]}", {how}, {n})'

    def say(text, **kw):
        return f'Display Text Message(Always Display, "{esc(fill(text, **{**fixed, **kw}))}")'

    def bring(who, what, where, how, n):
        return f'Bring("{who}", "{what}", "{where}", {how}, {n})'

    def ore(how, n):
        return f'Set Resources("{ME}", {how}, {n}, ore)'

    def order(what, here, there, how):
        return f'Order("{WILD}", "{what}", "{here}", "{there}", {how})'

    # 자리 잡기
    for i, p in enumerate(PEOPLE, 1):
        add(p, ["Always()"],
            [f'Set Alliance Status("{q}", Allied Victory)' for q in PEOPLE if q != p]
            + [f'Set Alliance Status("{NURSE}", Ally)', f'Set Alliance Status("{WILD}", Enemy)',
               put("humans", "Add", 1), ore("Set To", rules["start_food"]),
               f'Create Unit("{ME}", "{cell}", 1, "spawn {i}")',
               f'Create Unit("{ME}", "{EYE_UNIT}", {rules["eyes"]}, "eyes {i}")',
               f'Set Invincibility("{ME}", "{EYE_UNIT}", "Anywhere", enable)',
               f'Center View("spawn {i}")',
               f'Set Mission Objectives("{esc(fill(theme["objectives"], **fixed))}")',
               say(theme["intro"])], keep=False)
    add(NURSE, ["Always()"], [f'Set Alliance Status("{p}", Ally)' for p in PEOPLE]
        + [f'Set Alliance Status("{WILD}", Enemy)'], keep=False)
    for when, key in ((9, "how_clone"), (24, "how_hide"), (45, "how_evolve")):
        add(PEOPLE, [f"Elapsed Time(At least, {when})"], [say(theme[key])], keep=False)

    # 먹이: 킬 점수를 깎아 미네랄로 바꾼다
    for n in FOODS:
        add(PEOPLE, [f'Score("{ME}", Kills, At least, {n * 10})'],
            [f'Set Score("{ME}", Subtract, {n * 10}, Kills)', ore("Add", n),
             f'Set Score("{ME}", Add, {n}, Custom)'])

    # 복제: 러커로 다 변하면 지우고 세포 둘을 놓는다
    add(PEOPLE, [bring(ME, SPLIT, "Anywhere", "At least", 1)],
        [f'Move Location("{ME}", "{SPLIT}", "Anywhere", "birth")',
         f'Remove Unit At Location("{ME}", "{SPLIT}", 1, "birth")',
         f'Create Unit("{ME}", "{cell}", 2, "birth")'])

    # 진화
    children = {n["id"]: [m for m in tree[1:] if n["id"] in {**m.get("needs", {}), **m.get("needs_two", {})}]
                for n in tree}
    top = max(n["stage"] for n in tree)
    add(PEOPLE, [var("hint", "At least", 1, ME)], [put("hint", "Subtract", 1, ME)])
    for node in tree[1:]:
        pad, food = f"pad {node['id']}", node["food"]
        if "needs_two" in node:
            pool = list(node["needs_two"].items())
            ways = [dict(two) for k, a in enumerate(pool) for two in ((a, b) for b in pool[k + 1:])]
        else:
            ways = [node["needs"]]
        name, trait, body = names[node["id"]], fill(theme["traits"][node["id"]], **fixed), unit[node["id"]]
        gives, limit = node.get("gives", 1), node["limit"]
        for way in ways:
            after = [f'Minimap Ping("pad {m["id"]}")' for m in children[node["id"]]]
            add(PEOPLE, [bring(ME, unit[k], pad, "At least", n) for k, n in way.items()]
                + [f'Accumulate("{ME}", At least, {food}, ore)',
                   f'Command("{ME}", "{body}", At most, {limit - gives})'],
                [f'Remove Unit At Location("{ME}", "{unit[k]}", {n}, "{pad}")' for k, n in way.items()]
                + [ore("Subtract", food),
                   f'Create Unit("{ME}", "{body}", {gives}, "{pad}")',
                   say(theme["evolved"], name=name, trait=trait), put("hint", "Set To", 6 * LOOPS, ME)]
                + ([put("top", "Set To", 1, ME)] if node["stage"] == top else [])
                + ([say(theme["next_pads"])] + after if after else []))
        add(PEOPLE, [bring(ME, "Men", pad, "At least", 1), var("hint", "Exactly", 0, ME),
                     f'Command("{ME}", "{body}", At least, {limit - gives + 1})'],
            [say(theme["pad_full"], name=name, limit=limit), put("hint", "Set To", 6 * LOOPS, ME)])
        add(PEOPLE, [bring(ME, "Men", pad, "At least", 1), var("hint", "Exactly", 0, ME)],
            [say(theme["pad_hint"], name=name, needs=needs_text(node, theme), food=food, trait=trait),
             put("hint", "Set To", 6 * LOOPS, ME)])

    # 세포가 하나도 없으면 알에서 하나 나온다
    none = [f'Command("{ME}", "{u}", Exactly, 0)' for u in (cell, SPLIT, SPLITTING)]
    for u in (cell, SPLIT, SPLITTING):
        add(PEOPLE, [f'Command("{ME}", "{u}", At least, 1)'], [put("empty", "Set To", 0, ME)])
    add(PEOPLE, none + [var("empty", "Exactly", LOOPS, ME)], [say(theme["no_cell"])])
    add(PEOPLE, none, [put("empty", "Add", 1, ME)])
    for i, p in enumerate(PEOPLE, 1):
        add(p, none + [var("empty", "At least", rules["rebirth_seconds"] * LOOPS, ME)],
            [f'Create Unit("{ME}", "{cell}", 1, "spawn {i}")', put("empty", "Set To", 0, ME),
             say(theme["rebirth"])])

    # 쫓기던 것을 처음 잡았을 때
    for h in wild["hunters"]:
        add(PEOPLE, [f'Kill("{ME}", "{unit[h["id"]]}", At least, 1)'],
            [say(theme["beaten"], name=names[h["id"]], food=food_of(find_unit(stats, h["unit"])))], keep=False)

    # 왕과 승패
    add(PEOPLE, ["Elapsed Time(At least, 5)", f'Countdown Timer(At most, {rules["warn_clock"]})',
                 f'Switch("{AWAKE}", not set)'], [say(theme["warn"])], keep=False)
    add(PEOPLE, [f'Switch("{AWAKE}", set)'],
        [say(theme["awake"]), 'Minimap Ping("den")'], keep=False)
    for state, text, end in ((1, theme["win"], "Victory()"), (2, theme["lose"], "Defeat()")):
        add(PEOPLE, [var("state", "Exactly", state)], [say(text)], keep=False)
        if state == 2:                         # 왜 졌는지 한 줄 더
            for had, why in ((0, "lose_small"), (1, "lose_big")):
                add(PEOPLE, [var("state", "Exactly", state), var("top", "Exactly", had, ME)],
                    [say(theme[why])], keep=False)
        add(PEOPLE, [var("state", "Exactly", state), var("ending", "At least", ENDING)], [end], keep=False)

    # 여기부터 P8. 사람 차례가 모두 돈 다음에 돈다
    now = lambda k: var("beat", "Exactly", k)
    flyers = {h["id"] for h in wild["hunters"] if find_unit(stats, h["unit"])["flyer"]}
    start = [f'Set Alliance Status("{NURSE}", Enemy)', f'Set Countdown Timer(Set To, {rules["wake_clock"]})',
             "Leaderboard Computer Players(disable)", f'Leader Board Points("{esc(theme["board"])}", Custom)']
    for g in wild["prey"]:
        start += [f'Create Unit("{WILD}", "{unit[g["id"]]}", 1, "{g["id"]} {k}")'
                  for k in range(1, len(g["spots"]) + 1)]
    add(WILD, ["Always()"], start, keep=False)
    add(WILD, ["Always()"], [put("beat", "Add", 1)])
    add(WILD, [var("beat", "At least", BEAT)], [put("beat", "Set To", 0)])

    for g in [*wild["prey"], *wild["hunters"]]:
        gid, u = g["id"], unit[g["id"]]
        stops = g.get("spots") or [g["route"][0]]
        if "route" in g:                       # 포식자는 시작하고 조금 뒤에 처음 나온다
            add(WILD, [f'Elapsed Time(At least, {scmap.game_ticks(g.get("first", 15))})'],
                [put(f"{gid} clock", "Set To", round(g["every"] * LOOPS))], keep=False)
        add(WILD, ["Always()"], [put(f"{gid} clock", "Add", 1)])
        for n in range(1, SEATS + 1):
            wait = max(1, round(g["every"] * LOOPS * g["count"][0] / g["count"][n - 1]))
            add(WILD, [var("humans", "Exactly", n), var(f"{gid} clock", "At least", wait),
                       f'Command("{WILD}", "{u}", At most, {g["count"][n - 1] - 1})'],
                [put(f"{gid} clock", "Set To", 0), put(f"{gid} go", "Set To", 1)])
        for k in range(1, len(stops) + 1):
            last = k == len(stops)
            conds = [var(f"{gid} go", "Exactly", 1)]
            acts = [f'Create Unit("{WILD}", "{u}", 1, "{gid} {k}")', put(f"{gid} go", "Set To", 0)]
            if len(stops) > 1:
                conds.append(var(f"{gid} spot", "Exactly", k - 1))
                acts.append(put(f"{gid} spot", "Set To", 0 if last else k))
            add(WILD, conds, acts)
        if "route" in g:
            if u in REAVERS:
                add(WILD, [now(1)], [f'Modify Unit Hanger Count("{WILD}", "{u}", 5, 0, "Anywhere")'])
            size = len(g["route"])
            for k in range(1, size + 1):
                here, there = f"{gid} {k}", f"{gid} {k % size + 1}"
                add(WILD, [now(0), bring(WILD, u, here, "At least", 1)], [order(u, here, there, "attack")])

    # 수풀: 작은 것만 들어 있으면 포식자가 물러난다. 숨어서 쏘는 것을 막으려고 물러날 때 상처가 낫는다
    for b, spot in enumerate(BUSHES, 1):
        safe = f"bush {b}"
        add(WILD, ["Always()"], [put(safe, "Set To", 0)])
        for what in [unit[n["id"]] for n in small_forms(tree)] + [SPLITTING]:
            add(WILD, [now(2), bring(folk, what, f"bush {b} in", "At least", 1)], [put(safe, "Set To", 1)])
        for node in tree:
            if node not in small_forms(tree):
                add(WILD, [var(safe, "Exactly", 1), bring(folk, unit[node["id"]], f"bush {b} out", "At least", 1)],
                    [put(safe, "Set To", 0)])
        for h in wild["hunters"]:
            stop = min(range(len(h["route"])), key=lambda k: retreat_cost(h["route"][k], spot))
            u = unit[h["id"]]
            add(WILD, [var(safe, "Exactly", 1), bring(WILD, u, f"bush {b} out", "At least", 1)],
                [f'Modify Unit Hit Points("{WILD}", "{u}", 100, 0, "bush {b} out")',
                 order(u, f"bush {b} out", f"{h['id']} {stop + 1}", "move")])

    # 왕: 자는 동안 아무도 없으면 상처가 낫고, 시계가 0 이 되면 알로 간다
    asleep, awake = f'Switch("{AWAKE}", not set)', f'Switch("{AWAKE}", set)'
    add(WILD, ["Always()"], [put("poked", "Set To", 0)])
    for node in tree:
        add(WILD, [asleep, bring(folk, unit[node["id"]], "den", "At least", 1)], [put("poked", "Set To", 1)])
    for n in range(1, SEATS + 1):
        add(WILD, [asleep, now(3), var("poked", "Exactly", 0), var("humans", "Exactly", n)],
            [f'Modify Unit Hit Points("{WILD}", "{king}", {boss["percent"][n - 1]}, 0, "Anywhere")'])
    add(WILD, ["Elapsed Time(At least, 5)", "Countdown Timer(Exactly, 0)", asleep],
        [f'Set Switch("{AWAKE}", set)',
         f'Set Invincibility("{NURSE}", "{NEST_UNIT}", "Anywhere", disable)',
         order(king, "Anywhere", "king 1", "attack")], keep=False)
    for k in range(1, len(boss["route"])):
        add(WILD, [awake, now(4), bring(WILD, king, f"king {k}", "At least", 1)],
            [order(king, f"king {k}", f"king {k + 1}", "attack")])
    add(WILD, [var("state", "Exactly", 0), f'Deaths("{WILD}", "{king}", At least, 1)'],
        [put("state", "Set To", 1)])
    add(WILD, [var("state", "Exactly", 0), "Elapsed Time(At least, 5)",
               f'Command("{NURSE}", "{NEST_UNIT}", Exactly, 0)'], [put("state", "Set To", 2)])
    add(WILD, [var("state", "At least", 1)], [put("ending", "Add", 1)])
    return scmap.TRIGGER_SEP.join(out + scmap.hyper_triggers(WILD))


def retreat_cost(point, bush) -> float:
    """물러날 길목. 수풀 바깥 칸을 벗어나는 것 가운데 가장 가까운 곳."""
    d = max(abs(point[0] - bush[0]), abs(point[1] - bush[1]))
    return d if d > OUTER / 2 + 2 else 999 - d


def briefing(rules: dict, tree: list, theme: dict) -> str:
    who = 'Briefing("All players"){\n'
    body = [f'\tShow Portrait("{CELL}", 0);\n']
    for line in theme["briefing"]:
        line = fill(line, **fixed_values(rules, tree, theme))
        ms = 2500 + 90 * len(line)
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    goal = esc(fill(theme["objectives"], **fixed_values(rules, tree, theme)))
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + "".join(body) + "}"])


# --- 조립 ---

def set_damage(cli, damage: dict[int, int]) -> None:
    """UNIx 의 무기 피해를 적는다. CLI 에 이 명령이 없어 CHK 를 고친다."""
    chk, packed = cli.path + ".chk", cli.path + ".dmg.scx"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        at = 0
        while raw[at:at + 4] != b"UNIx":
            at += 8 + struct.unpack_from("<I", raw, at + 4)[0]
        base = at + 8 + 228 * 16              # 유닛 228 종의 능력치 다음이 무기 피해다
        for weapon, amount in damage.items():
            struct.pack_into("<H", raw, base + 2 * weapon, amount)
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, packed)
        os.replace(packed, cli.path)
    finally:
        for path in (chk, packed):
            if os.path.exists(path):
                os.unlink(path)


def set_units(cli, tree, wild, rules, theme, stats) -> None:
    names, damage = theme["names"], {}

    def put(row, name, hp, shields=0, armor=0, minerals=0, seconds=1):
        cli.edit("unitdef", "set", cli.path, str(row["id"]), "--default", "off", "--hp", str(hp),
                 "--shields", str(shields), "--armor", str(armor), "--minerals", str(minerals), "--gas", "0",
                 "--build-time", str(max(1, round(seconds * 15))), "--buildable",
                 "all" if row["name"] == SPLIT else "none", "--uses-default", "none", "--name", name)

    for rid, spec in roles(tree, wild).items():
        row = find_unit(stats, spec["unit"])
        put(row, names[rid], spec["hp"], spec.get("shields", 0), spec.get("armor", 0))
        if "damage" in spec:
            for kind in ("ground", "air"):
                gun = gun_of(stats, row, kind)
                if gun is not None:
                    damage[gun] = spec["damage"]
    put(stats[SPLIT], names["split"], 125, minerals=rules["clone_food"], seconds=rules["clone_seconds"])
    put(stats["Lurker Egg"], names["splitting"], 60)
    put(stats[NEST_UNIT], names["nest"], rules["nest_hp"])
    put(stats[EYE_UNIT], names["eye"], 200)
    for u, key in ((PAD_UNIT, "pad"), (BUSH_UNIT, "bush")):
        cli.edit("unitdef", "set", cli.path, str(stats[u]["id"]), "--name", names[key])
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    set_damage(cli, damage)


def add_locations(cli, tree, wild) -> None:
    def box(name, spot, w, h=None):
        x, y, h = spot[0] + .5, spot[1] + .5, h or w
        edge = lambda v: str(round(min(max(v, 0), terrain.SIZE) * 32))
        cli.edit("location", "add", cli.path, edge(x - w / 2), edge(y - h / 2), edge(x + w / 2),
                 edge(y + h / 2), "--name", name)

    for i in range(1, SEATS + 1):
        box(f"spawn {i}", (SPAWN[0] - 9 + 6 * (i - 1), SPAWN[1]), 3)
        box(f"eyes {i}", (30 + 12 * (i - 1), 93), 2)
    box("birth", (SPAWN[0], SPAWN[1] - 3), 2)          # 러커가 생긴 곳으로 옮겨 다닌다
    for node in tree[1:]:
        box(f"pad {node['id']}", node["pad"], 5, 4)
    for g in [*wild["prey"], *wild["hunters"]]:
        for k, spot in enumerate(g.get("spots") or g["route"], 1):
            box(f"{g['id']} {k}", spot, 3 if "spots" in g else 5)
    for b, spot in enumerate(BUSHES, 1):
        box(f"bush {b} in", spot, INNER)
        box(f"bush {b} out", spot, OUTER)
    box("den", wild["boss"]["den"], 20, 16)
    for k, spot in enumerate(wild["boss"]["route"], 1):
        box(f"king {k}", spot, 5)


def place_units(cli, tree, wild, stats) -> None:
    def fixed(unit, spot, owner):
        cli.place(find_unit(stats, unit)["name"], *spot, owner=owner, check=False)

    for i in range(1, 9):
        fixed("Start Location", (SPAWN[0] - 9 + 6 * ((i - 1) % 4), SPAWN[1]), i)
    fixed(NEST_UNIT, NEST, 7)
    fixed(wild["boss"]["unit"], wild["boss"]["den"], 8)
    for node in tree[1:]:
        x, y = node["pad"]
        fixed(PAD_UNIT, (x, y), 12)
        fixed(node["unit"], (x + 4, y), 12)     # 여기서 무엇이 되는지 보여 주는 전시
    for spot in BUSHES:
        fixed(BUSH_UNIT, spot, 12)
    for row in cli.units():
        if row["owner"] in (7, 12) and row["type"] not in (stats["Start Location"]["id"],):
            cli.edit("unit", "set", cli.path, str(row["index"]), "--invincible", "on")


def decorate(cli, tree) -> int:
    """걷기를 막지 않는 풀과 돌을 흩는다. 물가와 수풀에는 촘촘히 놓는다.

    하나씩 놓으면 맵을 수백 번 열고 닫으므로 자리를 모두 정한 뒤 한 번에 붙인다.
    """
    size, rng = terrain.SIZE, random.Random(11)
    safe, kind_of = scmap.doodad_walk_table(terrain.TILESET), scmap.group_terrain_name(terrain.TILESET)
    rows = cli.tiles(0, 0, size, size)
    kind = [[kind_of.get(t >> 4) for t in row] for row in rows]
    pool: dict[str, list[dict]] = {}
    for d in cli.doodad_catalogue():
        info = safe.get(d["id"], {})
        if info.get("walk") and info.get("tiles") and d["w"] * d["h"] <= 12:
            pool.setdefault(d["kind"], []).append(d)
    clear = [(NEST[0] - 4, NEST[1] - 3, 8, 6)] + [(n["pad"][0] - 3, n["pad"][1] - 2, 9, 5) for n in tree[1:]]
    clear += [(x - 2, y - 1, 4, 3) for x, y in BUSHES]
    used = {(x + i, y + j) for x, y, w, h in clear for i in range(w) for j in range(h)}

    def density(x, y):
        if any(max(abs(x - a), abs(y - b)) <= 5 for a, b in BUSHES):
            return .5
        shore = any(not terrain.land(min(max(x + i, 0), size - 1), min(max(y + j, 0), size - 1))
                    for i, j in ((4, 0), (-4, 0), (0, 4), (0, -4)))
        return .13 if shore else .09 if y < 34 else .05

    lines = []
    for y in range(2, size - 5):
        for x in range(2, size - 5):
            choices = pool.get(kind[y][x])
            if not choices or rng.random() > density(x, y):
                continue
            d = rng.choice(choices)
            cells = [(x + i, y + j) for i in range(d["w"]) for j in range(d["h"])]
            if any(c in used or kind[c[1]][c[0]] != d["kind"] for c in cells):
                continue
            used.update(cells)
            ax, ay = scmap.doodad_anchor(x, y, d["w"], d["h"])
            lines.append((ax, ay, d["id"], d["w"], d["h"]))
    path = cli.path + ".objects"
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"splash-objects 1\n{size} {size}\n")
            for ax, ay, n, w, h in lines:
                f.write(f"doodad {ax * 32 + 16 * (w % 2)} {ay * 32 + 16 * (h % 2)} {n} 0 1\n")
        cli.edit("object", "paste", cli.path, "0", "0", path, "--install", cli.install)
        cli.edit("doodad", "to-terrain", cli.path, "--install", cli.install)
    finally:
        if os.path.exists(path):
            os.unlink(path)
    cli._tile_grid = None
    return len(lines)


def add_extras(cli, extras: dict, stats: dict) -> None:
    """사용자가 얹는 로케이션과 유닛. 자리는 타일 단위다."""
    for loc in extras.get("locations", []):
        x, y, w, h = loc["box"]
        cli.edit("location", "add", cli.path, *(str(v * 32) for v in (x, y, x + w, y + h)), "--name", loc["name"])
    for u in extras.get("units", []):
        cli.place(find_unit(stats, u["unit"])["name"], *u["at"], owner=u.get("owner", 12), check=False)


def extra_triggers(paths: list[str], tree, wild, theme, stats) -> list[str]:
    """{people}, {wild}, {unit:id}, {name:id} 를 지금 구성에 맞게 바꿔 넣는다."""
    every, out = roles(tree, wild), []
    for path in paths:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        text = text.replace("{people}", ",".join(f'"{p}"' for p in PEOPLE)).replace("{wild}", f'"{WILD}"')
        text = re.sub(r"\{unit:(\w+)\}", lambda m: trigger_name(find_unit(stats, every[m[1]]["unit"])["name"]), text)
        text = re.sub(r"\{name:(\w+)\}", lambda m: theme["names"][m[1]], text)
        out.append(text.strip())
    return out


def build(out: str, tree: list, wild: dict, rules: dict, theme: dict, stats: dict,
          more_triggers=(), more_objects=()) -> Slots:
    tree = give_pads(tree)
    check(tree, wild, rules, theme, stats)
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    tmp, slots = out + ".part.scx", Slots()
    try:
        cli = scmap.new_map(tmp, terrain.SIZE, terrain.SIZE, terrain.TILESET, terrain="Water", melee=False)
        terrain.paint(cli)
        decorate(cli, tree)
        cli.set_map_name(theme["title"], fill(theme["description"], **fixed_values(rules, tree, theme)))
        scmap.setup_usemap_players(cli, SEATS, [7, 8], "zerg", "zerg")
        for force, key in ((1, "people"), (2, "computers")):
            cli.edit("force", "set", tmp, str(force), "--name", theme["forces"][key])
        add_locations(cli, tree, wild)
        set_units(cli, tree, wild, rules, theme, stats)
        for tech in range(44):
            state = "all" if tech == LURKER_TECH else "none"
            cli.edit("tech", "set", tmp, str(tech), "--available", state, "--researched", state,
                     "--uses-default", "none")
        place_units(cli, tree, wild, stats)
        for path in more_objects:
            add_extras(cli, load_json(path), stats)
        text = triggers(tree, wild, rules, theme, stats, slots)
        cli.apply_triggers(scmap.TRIGGER_SEP.join([text, *extra_triggers(more_triggers, tree, wild, theme, stats)]))
        cli.apply_briefing(briefing(rules, tree, theme))
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return slots


def add_forms(tree: list, rows: list) -> list:
    """진화 나무에 갈래를 더한다. 이미 있는 id 면 적은 칸만 바꾼다."""
    tree = copy.deepcopy(tree)
    for row in rows:
        old = next((n for n in tree if n["id"] == row["id"]), None)
        if old:
            old.update(copy.deepcopy(row))
        else:
            tree.append(copy.deepcopy(row))
    return tree


def apply_units(tree: list, wild: dict, pairs: list[str]) -> tuple[list, dict]:
    """--unit 역할=유닛. 능력치는 그 역할의 값을 이어받는다."""
    tree, wild = copy.deepcopy(tree), copy.deepcopy(wild)
    every = roles(tree, wild)
    for pair in pairs:
        role, sep, name = pair.partition("=")
        if not sep or role not in every:
            raise ValueError("--unit 은 역할=유닛 꼴입니다. 역할: " + ", ".join(every))
        every[role]["unit"] = name.strip()
    return tree, wild


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", help="만들 맵 (.scx)")
    ap.add_argument("--tree", help="진화 나무 파일 (기본 data/tree.json)")
    ap.add_argument("--add-form", action="append", default=[], metavar="파일",
                    help="진화 나무에 더하거나 바꿀 줄만 적은 파일 (예 examples/crab.json)")
    ap.add_argument("--creatures", help="먹이와 포식자 파일 (기본 data/creatures.json)")
    ap.add_argument("--rules", help="바꿀 규칙 수치만 적은 파일")
    ap.add_argument("--theme", help="바꿀 글만 적은 파일")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛")
    ap.add_argument("--wake", type=int, help="늪의 왕이 깨어나는 시계 값 (화면에 보이는 초)")
    ap.add_argument("--boss-hp", type=int, metavar="퍼센트", help="왕 체력을 기본의 몇 %%로 할지")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="파일")
    ap.add_argument("--extra-objects", action="append", default=[], metavar="파일")
    args = ap.parse_args(argv)
    try:
        tree = load_json(args.tree) if args.tree else data("tree.json")
        for path in args.add_form:
            tree = add_forms(tree, load_json(path))
        wild = load_json(args.creatures) if args.creatures else data("creatures.json")
        rules = merge(data("rules.json"), load_json(args.rules) if args.rules else {})
        theme = merge(data("theme.json"), load_json(args.theme) if args.theme else {})
        if args.wake is not None:
            rules["wake_clock"] = args.wake
        if args.boss_hp is not None:
            wild["boss"]["hp"] = max(1, wild["boss"]["hp"] * args.boss_hp // 100)
        tree, wild = apply_units(tree, wild, args.unit)
        build(args.out, tree, wild, rules, theme, unit_stats(), args.extra_triggers, args.extra_objects)
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {e}", file=sys.stderr)
        return 1
    print(f"만들었습니다: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
