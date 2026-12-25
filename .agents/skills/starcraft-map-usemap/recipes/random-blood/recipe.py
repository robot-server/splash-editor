#!/usr/bin/env python3
"""저절로 나오는 랜덤 유닛으로 싸우고 영웅을 뽑아 조합하는 4인 난투 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py out.scx
    python3 recipe.py out.scx --unit 연사="Terran Ghost" --theme my-theme.json --goal 200
    python3 recipe.py out.scx --extra more.json --extra-triggers more.txt

유닛과 능력치는 data/units.json, 규칙 수치는 data/rules.json, 보이는 글은
data/theme.json 에 있다. 셋 다 목록이라 한 줄 더하면 하나 늘어난다. 설계 까닭과 옵션 표는 NOTES.md, 균형 모의는 simulate.py 다.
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

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import scmap  # noqa: E402
from scmap import CliError  # noqa: E402

SIZE, MID = 96, 48
SEATS = 4                    # 사람은 P1~P4, 그 자리가 비면 P5~P8 컴퓨터가 맡는다
CAMP = (19, 19)              # 1번 자리의 진영 가운데. 나머지는 90도씩 돌린다
TOWERS = ((27, 18), (18, 27))
HOME = (48, 9)               # 상점 유닛이 서는 곳
SHOP_ROW = (48.5, 6)         # 비콘 줄의 가운데
# 상점 칸마다 이름이 달라야 해서 비콘 종류를 하나씩 쓴다. 그래서 여섯 칸까지다.
BEACONS = ("Protoss Beacon", "Terran Beacon", "Zerg Beacon",
           "Terran Flag Beacon", "Protoss Flag Beacon", "Zerg Flag Beacon")
ACTIONS = ("draw", "reroll", "merge", "rally", "heal", "units")
NEUTRAL = "Player 12"        # 처음에 수비탑을 들고 있고, 판 전체의 값도 여기에 적는다
CLOCK = "Player 8"           # 하이퍼 트리거와 판 진행을 맡는다. Wait 는 여기서만 쓴다

PLAZA = 10                   # 광장 로케이션의 한 변 (타일)
BEAT = 30                    # 사람이 나간 것으로 보기까지의 트리거 바퀴 수
ENDING = 30                  # 승패 글을 읽을 시간 (바퀴)
THINK = 120                  # 컴퓨터가 합체를 살피고 다시 돌격하는 간격 (바퀴)
FIRST_SQUAD = 9              # 첫 부대 종류를 정하는 때 (Elapsed Time, 실제로는 약 6초)
ROLL_BITS = (1, 2, 3)        # 기본 유닛 종류 (8종까지)
TIER_BITS = (4, 5, 6, 7)     # 영웅 등급 (16분의 몇)
PICK_BITS = (8, 9, 10)       # 등급 안에서 고르기 (등급마다 8명까지)
MOOD_BIT = 11                # 컴퓨터가 모을지 보낼지


# 플레이어마다 하나씩 쓰는 값. 이 맵에 나올 수 없는 건물의 죽음 수에 적는다.
SLOTS = {
    "beat": "Terran Machine Shop", "active": "Terran Comsat Station",
    "act": "Terran Nuclear Silo", "type": "Terran Control Tower",
    "clock": "Terran Covert Ops", "steps": "Terran Physics Lab",
    "lag": "Terran Science Facility", "roll": "Terran Armory",
    "dry": "Terran Engineering Bay", "tier": "Terran Academy",
    "wave": "Terran Starport", "sent": "Terran Factory", "hold": "Terran Barracks",
    "think": "Terran Refinery", "won": "Terran Bunker",
    "plaza": "Zerg Hive", "made": "Zerg Lair",
    # 아래 셋은 판 전체의 값이라 P12 칸에 적는다
    "top": "Terran Supply Depot", "over": "Terran Missile Turret",
    "round": "Zerg Hatchery",
}
DRAW, PICK, MERGE = 1, 2, 3  # act 의 값: 등급 뽑기, 등급 안에서 고르기, 조합


# --- 자료 ---

def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def data(name: str) -> dict:
    return load_json(os.path.join(HERE, "data", name))


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return json.loads(proc.stdout)


def fighters(units: dict) -> dict:
    return {**units["squads"], **units["heroes"]}


def gun_of(stats: dict, uid: int) -> int | None:
    """지상을 때리는 무기 번호. 전차와 골리앗은 포탑 쪽에 달려 있다."""
    for n in (uid, stats[str(uid)]["subunit1"]):
        if str(n) in stats and stats[str(n)]["ground_weapon"] < 130:
            return stats[str(n)]["ground_weapon"]
    return None


def resolve(units: dict, stats: dict) -> dict[str, int]:
    """역할마다 유닛 번호를 찾고, 놀이가 깨지는 유닛을 막는다."""
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    ids, guns = {}, {}
    for role, spec in {**fighters(units), "tower": units["tower"],
                       "chooser": units["chooser"]}.items():
        name = spec["unit"]
        if name not in by_name:
            raise ValueError(f"{role}: 모르는 유닛입니다: {name} (splash-cli unit types 참고)")
        uid = by_name[name]
        row, gun, why = stats[str(uid)], gun_of(stats, uid), None
        building = bool(row["staredit_group"] & 0x10)
        if name in scmap.CRASHING_UNITS or row["invincible"]:
            why = "더미 유닛입니다"
        elif role == "tower":
            if not building or gun is None:
                why = "지상을 때리는 건물이 아닙니다"
            elif name == "Terran Bunker":
                why = "보병이 들어가야 공격합니다"
        elif building or row["speed"] == 0 or name.endswith("(Siege Mode)"):
            why = "움직이지 못합니다"
        elif row["flyer"]:
            why = "공중 유닛입니다. 지상만 때리는 부대가 잡지 못합니다"
        elif role == "chooser":
            pass
        elif row["permanent_cloak"] or "Dark Templar" in name:
            why = "늘 숨어 있는데 이 맵에는 탐지 수단이 없습니다"
        elif name in ("Zerg Lurker", "Infested Terran"):
            why = "명령 없이 나가 싸우지 못하거나 한 번 공격하면 사라집니다"
        elif gun is None:
            why = "지상을 때리는 무기가 없습니다"
        if why:
            raise ValueError(f"{role}: {name} 은 쓸 수 없습니다 — {why}")
        if uid in ids.values():
            other = next(r for r, i in ids.items() if i == uid)
            raise ValueError(f"{role} 과 {other} 이 같은 유닛({name})입니다. "
                             "이름과 능력치가 종류마다 하나라 나눌 수 없습니다")
        if role != "chooser":
            if gun in guns:
                raise ValueError(f"{role} 과 {guns[gun]} 이 같은 무기를 씁니다. "
                                 "피해가 무기마다 하나라 따로 정할 수 없습니다")
            guns[gun] = role
        ids[role] = uid
    return ids


def check(rules: dict, units: dict) -> None:
    """목록을 늘리거나 줄여도 놀이가 성립하는지 본다."""
    def need(ok, why):
        if not ok:
            raise ValueError(why)
    step, goal = rules["gold"]["kill_step"], rules["goal_kills"]
    need(50 <= goal <= 600 and goal % step == 0, f"목표 킬은 50~600 사이의 {step} 배수여야 합니다")
    need(rules["squad"]["cap"] <= 50, "한 사람이 거느리는 수가 너무 많습니다 (50 이하)")
    need(2 <= len(units["squads"]) <= 8, "기본 유닛은 2~8종이어야 합니다")
    weights = rules["draw"]["weights"]
    need(sum(weights) == 16, f"영웅 등급 확률의 합은 16 이어야 합니다 (지금 {sum(weights)})")
    heroes = units["heroes"]
    for tier, weight in enumerate(weights, 1):
        pool = drawable(units, tier)
        need(len(pool) <= 8, f"{tier}등급에서 뽑을 영웅은 8명까지입니다")
        need(pool or not weight, f"{tier}등급에 뽑을 영웅이 없습니다")
    need(drawable(units, 2), "2등급에 뽑을 영웅이 있어야 합니다 (확정 뽑기가 씁니다)")
    for m in units["merges"]:
        for role in [*m["from"], m["to"]]:
            need(role in heroes, f"조합식에 없는 영웅이 있습니다: {role}")
        need(sum(m["from"].values()) >= 2, "조합에는 영웅이 둘 이상 필요합니다")
        need(m["to"] not in m["from"], f"조합 결과가 재료에 들어 있습니다: {m['to']}")
    reach = {m["to"] for m in units["merges"]} | {r for t in range(1, len(weights) + 1)
                                                  if weights[t - 1] for r in drawable(units, t)}
    need(set(heroes) <= reach, "얻을 길이 없는 영웅: " + ", ".join(set(heroes) - reach))
    shop = rules["shop"]
    need(1 <= len(shop) <= len(BEACONS), f"상점은 {len(BEACONS)}칸까지입니다")
    need(len({s["id"] for s in shop}) == len(shop), "상점 id 가 겹칩니다")
    need(any(s["do"] == "draw" for s in shop), "상점에 영웅 뽑기(draw)가 있어야 합니다")
    for s in shop:
        need(s["do"] in ACTIONS, f"모르는 상점 동작입니다: {s['do']} ({', '.join(ACTIONS)})")
        if s["do"] == "units":
            need(s["role"] in fighters(units), f"상점의 {s['id']}: 모르는 역할 {s['role']}")


def drawable(units: dict, tier: int) -> list[str]:
    return [r for r, h in units["heroes"].items() if h["tier"] == tier and h.get("draw", True)]


def show_names(units: dict, theme: dict) -> dict[str, str]:
    """역할마다 화면에 보일 이름. 역할 이름을 따로 적지 않았으면 유닛 이름에서 만든다."""
    out = {}
    for role, spec in {**fighters(units), "tower": units["tower"],
                       "chooser": units["chooser"]}.items():
        name = theme["unit_names"].get(spec["unit"], spec["unit"].split(" (")[0])
        if "tier" in spec:
            name = theme["hero_name"].format(stars="★" * spec["tier"], tier=spec["tier"], name=name)
        out[role] = theme["names"].get(role, name)
    twice = {n for n in out.values() if list(out.values()).count(n) > 1}
    if twice:
        raise ValueError(f"이름이 겹칩니다: {', '.join(sorted(twice))}. 테마의 names 에 따로 적어 주세요")
    return out


def values(rules: dict, units: dict, theme: dict) -> dict:
    """모든 글에서 쓸 수 있는 자리표."""
    gold, names = rules["gold"], show_names(units, theme)
    lines = [theme["recipe"].format(
        parts=" + ".join(theme["part"].format(name=names[r], count=n) for r, n in m["from"].items()),
        to=names[m["to"]]) for m in units["merges"]]
    return {"goal": rules["goal_kills"], "squad": rules["squad"]["size"],
            "camp": rules["squad"]["camp_cap"], "step": gold["kill_step"],
            "per_step": gold["per_step"], "wave": gold["wave"],
            "sure": rules["draw"]["pity_after"] + 1, "chooser": names["chooser"],
            "recipes": "\n".join(lines)}


def pads(rules: dict) -> list[tuple[dict, str, tuple[float, float]]]:
    """상점 칸마다 (규칙, 비콘, 1번 자리에서의 타일 좌표)."""
    shop = rules["shop"]
    gap = min(5, 19 / len(shop))
    return [(s, BEACONS[i], (SHOP_ROW[0] + (i - (len(shop) - 1) / 2) * gap, SHOP_ROW[1]))
            for i, s in enumerate(shop)]


def seat(x: float, y: float, turn: int) -> tuple[float, float]:
    """1번 자리의 타일 좌표를 90도씩 돌려 다른 자리의 좌표로 바꾼다."""
    dx, dy = x - MID, y - MID
    for _ in range(turn):
        dx, dy = -dy, dx
    return MID + dx, MID + dy


# --- 지형 ---

def ground(x: int, y: int) -> str | None:
    """그 자리의 지형 이름. 물이면 None."""
    spots = [seat(x, y, k) for k in range(4)]
    near = lambda cx, cy, r: any(math.hypot(a - cx, b - cy) <= r for a, b in spots)
    u, v = abs(x - MID), abs(y - MID)
    wave = (1.3 * math.sin(max(u, v) * .55 + min(u, v) * .21)
            + 1.1 * math.sin(max(u, v) * .47 - min(u, v) * .3))
    # ISOM 은 좌우 경계를 상하보다 넓게 편다. 좌우 가게 섬은 그만큼 얇게 잡아야 물이 남는다.
    top, bottom = abs(x - MID) <= 9.5, min(y, 2 * MID - y)
    side, edge = abs(y - MID) <= 10, min(x, 2 * MID - x)
    if (top and abs(bottom - 7) <= 3) or (side and edge <= 7) or near(*CAMP, 4.5):
        return "Ruins"
    if near(*CAMP, 10 + wave * .5):
        return "Dirt"
    if math.hypot(u / 5, (v - 19) / 3.5) <= 1 or math.hypot((u - 18) / 3.5, v / 4.5) <= 1:
        return None                          # 광장 네 변의 연못. 큰길을 갈라 준다
    r = math.hypot(u * 1.1, v)
    if r <= 5.5:
        return "Ruins"
    if r <= 24 + wave:
        if near(37, 37, 5 + wave * .5):
            return "Jungle"
        return "Mud" if r <= 11 + wave * .5 else "Dirt"
    # 진영에서 가운데로 가는 길
    if any(abs(a - b) <= 9 + wave * .8 and 19 <= a <= 48 for a, b in spots):
        return "Dirt"
    return None


def lay_terrain(cli) -> None:
    """물 위에 흙을 먼저 깔고 진흙·수풀·폐허를 얹는다. ISOM 이 물가와 경계를 이어 준다."""
    types = cli.terrain_types()
    missing = {"Dirt", "Mud", "Jungle", "Ruins"} - set(types)
    if missing:
        raise ValueError(f"이 타일셋에는 없는 지형입니다: {', '.join(sorted(missing))}")
    strokes = []
    for layer in ("Dirt", "Mud", "Jungle", "Ruins"):
        for y in range(SIZE):
            for i in range(y % 2, SIZE // 2, 2):
                here = ground(2 * i, y)
                if here == layer or (layer == "Dirt" and here):
                    strokes.append((2 * i, y, types[layer], 1))
    cli.isom_batch(strokes)


def decorate(cli, tileset: int) -> int:
    """밟고 지나가는 풀과 돌을 흩는다. 길을 막는 두대드는 scmap 이 걸러 낸다."""
    rooms = [(28, 22, 40, 52), (22, 34, 10, 28), (64, 34, 10, 28)]
    clear = []
    for k in range(SEATS):
        x, y = seat(*CAMP, k)
        rooms.append((int(x) - 9, int(y) - 9, 18, 18))
        clear.append((int(x) - 5, int(y) - 5, 10, 10))
    clear.append((MID - 4, MID - 4, 8, 8))
    return scmap.decorate_rim(cli, tileset, rooms, random.Random(7), keep_clear=clear,
                              band=26, density=.12, want_tiles=260)


# --- 트리거 ---

def esc(text: str) -> str:
    """테마의 글을 트리거 글 안에 넣을 꼴로 바꾼다."""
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


ME = "Current Player"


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


def triggers(rules: dict, units: dict, theme: dict) -> str:
    people = [f"Player {i}" for i in range(1, SEATS + 1)]
    computers = [f"Player {i + SEATS}" for i in range(1, SEATS + 1)]
    everyone = people + computers
    names, fixed = show_names(units, theme), values(rules, units, theme)
    heroes = units["heroes"]
    unit = {r: s["unit"] for r, s in fighters(units).items()}
    tower, chooser = units["tower"]["unit"], units["chooser"]["unit"]
    gold, goal, squad = rules["gold"], rules["goal_kills"], rules["squad"]
    steps = goal // gold["kill_step"]
    playing = var("active", "Exactly", 1)
    out = []
    add = lambda *a, **k: out.append(trig(*a, **k))

    def say(text, **kw):
        return f'Display Text Message(Always Display, "{esc(text.format(**{**fixed, **kw}))}")'

    def go(i):
        """본진에 있는 유닛을 모두 광장으로 어택땅 시킨다."""
        return f'Order("{ME}", "Men", "camp {i}", "center", attack)'

    # 자리 잡기. 사람은 들어와 있는 동안 박자를 채우고, 끊기면 컴퓨터가 그 자리를 잇는다.
    add(people, ["Always()"], [put("beat", "Set To", BEAT)])
    for p in everyone:
        add([p], ["Always()"], [f'Set Alliance Status("{q}", Enemy)' for q in everyone if q != p],
            keep=False)
    for i, (man, machine) in enumerate(zip(people, computers), 1):
        take = f'Give Units to Player("{NEUTRAL}", "{ME}", "{tower}", All, "camp {i}")'
        start = [put("active", "Set To", 1), ore("Set To", gold["start"]), take]
        add([man], ["Always()"],
            start + [f'Create Unit("{ME}", "{chooser}", 1, "shop {i}")',
                     f'Set Invincibility("{ME}", "{chooser}", "shop {i}", enable)',
                     f'Center View("camp {i}")', f'Minimap Ping("shop {i}")',
                     f'Set Mission Objectives("{esc(theme["objectives"].format(**fixed))}")',
                     say(theme["intro"]), say(theme["shop_hint"])], keep=False)
        add([machine], ["Elapsed Time(At least, 2)", var("beat", "Exactly", 0, man)],
            start + [take.replace(NEUTRAL, man),
                     f'Remove Unit("{NEUTRAL}", "Men")', f'Remove Unit("{man}", "Men")',
                     "Leaderboard Computer Players(enable)"], keep=False)

    # 킬을 세어 돈을 주고, 선두가 몇 걸음 갔는지 적는다.
    for n in range(1, steps + 1):
        add(everyone, [playing, var("steps", "Exactly", n - 1),
                       f'Kill("{ME}", "Any unit", At least, {n * gold["kill_step"]})'],
            [put("steps", "Set To", n), ore("Add", gold["per_step"])])
        add(everyone, [playing, var("steps", "At least", n), var("top", "Exactly", n - 1, NEUTRAL)],
            [put("top", "Set To", n, NEUTRAL)])
    helped = everyone if rules["computer"]["catch_up"] else people
    gap = rules["catch_up"]["gap"]
    add(everyone, ["Always()"], [put("lag", "Set To", 0)])
    for level in (1, 2):
        for top in range(gap * level, steps + 1):
            add(helped, [var("top", "Exactly", top, NEUTRAL),
                         var("steps", "At most", top - gap * level)],
                [put("lag", "Set To", level)])
    add(people, [playing, var("lag", "At least", 1)], [say(theme["behind"])], keep=False)
    for role, hero in heroes.items():
        back = rules["refund"][min(hero["tier"], len(rules["refund"])) - 1]
        add(everyone, [playing, f'Deaths("{ME}", "{unit[role]}", At least, 1)'],
            [f'Set Deaths("{ME}", "{unit[role]}", Subtract, 1)', ore("Add", back)])

    # 광장에 유닛이 서 있으면 돈이 들어온다. 본진에 웅크리고 있는 데 대가가 따르게 한다.
    plaza = rules["plaza"]
    add(everyone, [playing], [put("plaza", "Add", 1)])
    due = [playing, var("plaza", "At least", plaza["cycles"])]
    add(everyone, due + [f'Bring("{ME}", "Men", "center", At least, 1)'], [ore("Add", plaza["pay"])])
    add(everyone, due, [put("plaza", "Set To", 0)])

    # 시계가 0 이 될 때마다 돈을 받고 유닛 종류를 다시 정한다.
    wave = [playing, var("wave", "Exactly", 1)]
    for level, extra in enumerate(rules["catch_up"]["gold"]):
        if extra:
            add(helped, wave + [var("lag", "Exactly", level)], [ore("Add", extra)])
    # 컴퓨터는 이때마다 꽉 채워 나갈지, 나오는 대로 보낼지 반반으로 정한다.
    add(computers, wave, shuffle([MOOD_BIT]))
    for value in (0, 1):
        add(computers, wave + bits([MOOD_BIT], value), [put("hold", "Set To", value)])
    for who, pay in ((people, gold["wave"]), (computers, rules["computer"]["wave"])):
        add(who, wave, [ore("Add", pay), put("roll", "Set To", 1), put("wave", "Set To", 0)])
    # 첫 유닛은 안내를 읽을 틈을 두고 정한다.
    add(everyone, [playing, var("type", "Exactly", 0), f"Elapsed Time(At least, {FIRST_SQUAD})"],
        [put("roll", "Set To", 1)])
    # 종류 수보다 큰 값이 나오거나 지금과 같은 종류면 다음 바퀴에 다시 굴린다.
    add(everyone, [playing, var("roll", "Exactly", 1)], shuffle(ROLL_BITS))
    for k, role in enumerate(units["squads"], 1):
        for other in (var("type", "At most", k - 1), var("type", "At least", k + 1)):
            add(everyone, [playing, var("roll", "Exactly", 1), other] + bits(ROLL_BITS, k - 1),
                [put("type", "Set To", k), put("roll", "Set To", 0),
                 say(theme["new_squad"], name=names[role])])

    # 상점. 한 번 살 때마다 제자리로 돌아가서, 한 번 밟으면 한 번만 산다.
    for i, man in enumerate(people, 1):
        back = f'Move Unit("{ME}", "{chooser}", All, "Anywhere", "shop {i}")'
        for s, _, _ in pads(rules):
            step_on = [f'Bring("{ME}", "{chooser}", "pad {i} {s["id"]}", At least, 1)']
            price, do = s["price"], s["do"]
            if price:
                add([man], step_on + [f'Accumulate("{ME}", At most, {price - 1}, ore)'],
                    [back, say(theme["no_money"], price=price)])
                step_on.append(f'Accumulate("{ME}", At least, {price}, ore)')
            paid = [back] + ([ore("Subtract", price)] if price else [])
            if do == "draw":
                add([man], step_on + [var("act", "Exactly", 0)], paid + [put("act", "Set To", DRAW)])
            elif do == "reroll":
                add([man], step_on + [var("roll", "Exactly", 0), var("type", "At least", 1)],
                    paid + [put("roll", "Set To", 1)])
            elif do == "merge":
                add([man], step_on + [var("act", "Exactly", 0)], paid + [put("act", "Set To", MERGE)])
            elif do == "rally":
                add([man], step_on + [var("hold", "Exactly", 0)],
                    paid + [put("hold", "Set To", 1), say(theme["rally_hold"])])
                add([man], step_on + [var("hold", "Exactly", 1)],
                    paid + [put("hold", "Set To", 0), go(i), say(theme["rally_go"])])
            elif do == "heal":
                add([man], step_on,
                    paid + [f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "camp {i}")',
                            say(theme["healed"])])
            elif do == "units":
                add([man], step_on,
                    paid + [f'Create Unit("{ME}", "{unit[s["role"]]}", {s["count"]}, "spawn {i}")',
                            put("sent", "Set To", 1),
                            say(theme["bought"], name=names[s["role"]], count=s["count"])])

    # 컴퓨터는 같은 값을 내고 뽑고, 정해진 간격으로 조합하고 광장으로 다시 보낸다.
    price = next(s["price"] for s in rules["shop"] if s["do"] == "draw")
    add(computers, [playing, var("act", "Exactly", 0), f'Accumulate("{ME}", At least, {price}, ore)'],
        [ore("Subtract", price), put("act", "Set To", DRAW)])
    add(computers, [playing], [put("think", "Add", 1)])
    for i, machine in enumerate(computers, 1):
        think = [playing, var("think", "At least", THINK), var("act", "Exactly", 0)]
        add([machine], think + [var("hold", "Exactly", 0)], [go(i)])
        add([machine], think + [f'Bring("{ME}", "Men", "camp {i}", At least, {squad["camp_cap"]})'],
            [go(i)])
    add(computers, [playing, var("think", "At least", THINK), var("act", "Exactly", 0)],
        [put("think", "Set To", 0), put("act", "Set To", MERGE)])

    # 영웅 뽑기. 등급을 먼저 정하고 그 등급 안에서 고른다. 고르기만 다시 굴리므로 등급마다
    # 영웅 수가 달라도 등급 확률은 그대로다.
    drawing = [playing, var("act", "Exactly", DRAW)]
    add(everyone, drawing, shuffle(TIER_BITS))
    table = [t for t, w in enumerate(rules["draw"]["weights"], 1) for _ in range(w)]
    for value, tier in enumerate(table):
        add(everyone, drawing + bits(TIER_BITS, value), [put("tier", "Set To", tier)])
    add(everyone, drawing + [var("tier", "Exactly", 1),
                             var("dry", "At least", rules["draw"]["pity_after"])],
        [put("tier", "Set To", 2)])
    add(everyone, drawing, [put("act", "Set To", PICK)])
    picking = [playing, var("act", "Exactly", PICK)]
    add(everyone, picking, shuffle(PICK_BITS))
    for i in range(1, SEATS + 1):
        pair = [people[i - 1], computers[i - 1]]
        for t in range(1, len(rules["draw"]["weights"]) + 1):
            pool = drawable(units, t)
            size = max(1, len(pool) - 1).bit_length() if len(pool) > 1 else 0
            for k, role in enumerate(pool):
                add(pair, picking + [var("tier", "Exactly", t)] + bits(PICK_BITS[:size], k),
                    [f'Create Unit("{ME}", "{unit[role]}", 1, "spawn {i}")',
                     put("act", "Set To", 0), put("sent", "Set To", 1),
                     put("dry", "Add", 1) if t == 1 else put("dry", "Set To", 0),
                     say(theme["drawn"][min(t, len(theme["drawn"])) - 1], name=names[role])])
        for m in units["merges"]:
            add(pair, [playing, var("act", "Exactly", MERGE)]
                + [f'Command("{ME}", "{unit[r]}", At least, {n})' for r, n in m["from"].items()],
                [f'Remove Unit At Location("{ME}", "{unit[r]}", {n}, "Anywhere")'
                 for r, n in m["from"].items()]
                + [f'Create Unit("{ME}", "{unit[m["to"]]}", 1, "spawn {i}")',
                   put("act", "Set To", 0), put("sent", "Set To", 1), put("made", "Add", 1),
                   say(theme["merged"], name=names[m["to"]])])
    add(people, [var("act", "Exactly", MERGE)], [say(theme["no_pair"])])
    add(everyone, [var("act", "Exactly", MERGE)], [put("act", "Set To", 0)])

    # 기본 유닛 내보내기. 뒤처진 정도만큼 시계가 빨리 찬다. 본진이 꽉 차면 나오지 않는다.
    for level, extra in enumerate(rules["catch_up"]["speed"]):
        add(everyone, [playing, var("lag", "Exactly", level)], [put("clock", "Add", 2 + extra)])
    for i in range(1, SEATS + 1):
        pair = [people[i - 1], computers[i - 1]]
        for k, role in enumerate(units["squads"], 1):
            add(pair, [playing, var("clock", "At least", squad["cycles"] * 2),
                       var("type", "Exactly", k),
                       f'Bring("{ME}", "Men", "Anywhere", At most, {squad["cap"]})',
                       f'Bring("{ME}", "Men", "camp {i}", At most, {squad["camp_cap"] - 1})'],
                [f'Create Unit("{ME}", "{unit[role]}", {squad["size"]}, "spawn {i}")',
                 put("clock", "Set To", 0), put("sent", "Set To", 1)])
        add(pair, [playing, var("sent", "Exactly", 1), var("hold", "Exactly", 0)],
            [f'Order("{ME}", "Men", "spawn {i}", "center", attack)'])
    add(everyone, ["Always()"], [put("sent", "Set To", 0)])

    # 승패. 글을 읽을 틈을 두고 끝낸다. 진 사람에게는 무엇이 모자랐는지 알려 준다.
    add(everyone, [playing, var("over", "Exactly", 0, NEUTRAL),
                   f'Kill("{ME}", "Any unit", At least, {goal})'],
        [put("over", "Set To", 1, NEUTRAL), put("won", "Set To", 1)], keep=False)
    told = var("over", "At least", 2, NEUTRAL)
    lost = var("won", "Exactly", 0)
    add(people, [var("won", "Exactly", 1), told], [say(theme["won"])], keep=False)
    add(people, [lost, told, var("made", "Exactly", 0)], [say(theme["lost_no_merge"])], keep=False)
    add(people, [lost, told, var("made", "At least", 1)], [say(theme["lost"])], keep=False)
    for won, end in ((1, "Victory()"), (0, "Defeat()")):
        add(people, [var("won", "Exactly", won), var("over", "At least", ENDING, NEUTRAL)], [end],
            keep=False)

    # 판 진행. 사람 쪽이 모두 돈 다음에 돈다.
    board = esc(theme["board"].format(**fixed))
    add([CLOCK], ["Always()"],
        ["Leaderboard Computer Players(disable)", f'Leader Board Kills("{board}", "Any unit")',
         f'Set Countdown Timer(Set To, {rules["wave_clock"]})'], keep=False)
    add([CLOCK], ["Elapsed Time(At least, 3)", "Countdown Timer(Exactly, 0)"],
        [f'Set Countdown Timer(Set To, {rules["wave_clock"]})', put("round", "Add", 1, NEUTRAL)]
        + [put("wave", "Set To", 1, p) for p in everyone])
    add([CLOCK], ["Always()"], [put("beat", "Subtract", 1, p) for p in people])
    add([CLOCK], [var("over", "At least", 1, NEUTRAL)], [put("over", "Add", 1, NEUTRAL)])
    return scmap.TRIGGER_SEP.join(out + scmap.hyper_triggers(CLOCK))


def briefing(rules: dict, units: dict, theme: dict) -> str:
    who = 'Briefing("All players"){\n'
    fill = values(rules, units, theme)
    goal = esc(theme["objectives"].format(**fill))
    body = [f'\tShow Portrait("{units["heroes"][units["portrait"]]["unit"]}", 0);\n']
    for line in theme["briefing"]:
        line = line.format(**fill)
        ms = 3000 + 90 * len(line)          # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}',
                                   who + "".join(body) + "}"])


# --- 조립 ---

def patch_chk(cli, damage: dict[int, int]) -> None:
    """CLI 에 명령이 없거나 수백 번 불러야 하는 것을 CHK 에서 한 번에 고친다.

    - 무기 피해(UNIx)
    - 생산·업그레이드·기술을 모두 막는다. 연구하거나 생산할 건물이 없는 맵이라, 열어 두면
      누를 수 없는 버튼(마인, 버로우, SCV 의 건설)만 화면에 남는다.
    """
    chk = cli.path + ".chk"
    packed = cli.path + ".dmg.scx"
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

        for weapon, amount in damage.items():      # 유닛 228 종의 능력치 다음이 무기 피해다
            struct.pack_into("<H", raw, body[b"UNIx"] + 228 * 16 + 2 * weapon, amount)
        # PUNI: 플레이어별 가능 12x228, 기본 가능 228, 기본 따름 12x228
        fill(b"PUNI", 0, 13 * 228, 0)
        fill(b"PUNI", 13 * 228, 12 * 228, 1)
        # PUPx: 플레이어별 최대·시작 24x61, 기본 최대·시작 2x61, 기본 따름 12x61
        fill(b"PUPx", 0, 26 * 61, 0)
        fill(b"PUPx", 26 * 61, 12 * 61, 1)
        # PTEx: 플레이어별 가능·연구됨 24x44, 기본 가능·연구됨 2x44, 기본 따름 12x44
        fill(b"PTEx", 0, 26 * 44, 0)
        fill(b"PTEx", 26 * 44, 12 * 44, 1)
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, packed)
        os.replace(packed, cli.path)
    finally:
        for path in (chk, packed):
            if os.path.exists(path):
                os.unlink(path)


def set_units(cli, units, theme, rules, ids, stats, looks) -> None:
    names, damage = show_names(units, theme), {}
    for role, spec in {**fighters(units), "tower": units["tower"],
                       "chooser": units["chooser"]}.items():
        row = stats[str(ids[role])]
        cli.edit("unitdef", "set", cli.path, str(ids[role]), "--default", "off",
                 "--hp", str(spec.get("hp", max(1, row["hp"]))),
                 "--shields", "0" if "hp" in spec else str(row["shields"]),
                 "--armor", str(spec.get("armor", row["armor"])),
                 "--minerals", "0", "--gas", "0", "--build-time", "1", "--name", names[role])
        if "damage" in spec:
            damage[gun_of(stats, ids[role])] = spec["damage"]
    by_name = {row["name"]: n for n, row in stats.items()}
    fill = values(rules, units, theme)
    for s, beacon, _ in pads(rules):
        if s["id"] not in theme["pads"]:
            raise ValueError(f"테마의 pads 에 글이 없습니다: {s['id']}")
        cli.edit("unitdef", "set", cli.path, by_name[beacon], "--name",
                 theme["pads"][s["id"]].format(**fill, price=s["price"]))
    for look in looks:                      # 더 얹은 유닛의 이름과 능력치
        uid = by_name[look["unit"]]
        if int(uid) in ids.values():
            raise ValueError(f"{look['unit']} 은 이미 레시피가 씁니다. units.json 에서 고치세요")
        row = stats[uid]
        args = ["--name", look["name"]] if "name" in look else []
        if {"hp", "armor", "damage"} & set(look):
            args += ["--default", "off", "--hp", str(look.get("hp", row["hp"])), "--shields", "0",
                     "--armor", str(look.get("armor", row["armor"])), "--minerals", "0",
                     "--gas", "0", "--build-time", "1"]
        if args:
            cli.edit("unitdef", "set", cli.path, uid, *args)
        gun = gun_of(stats, int(uid))
        if "damage" in look:
            if gun is None or gun in damage:
                raise ValueError(f"{look['unit']} 은 피해를 따로 정할 수 없습니다 (무기가 없거나 함께 씁니다)")
            damage[gun] = look["damage"]
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    patch_chk(cli, damage)


def add_locations(cli, rules: dict, more: list[dict]) -> None:
    """로케이션 이름은 화면에 안 보이고 트리거에서만 쓰므로 테마가 아니라 영문으로 못 박는다."""
    def box(name, x, y, w, h):
        edges = [str(round(v * 32)) for v in (x - w / 2, y - h / 2, x + w / 2, y + h / 2)]
        cli.edit("location", "add", cli.path, *edges, "--name", name)

    used = {"Anywhere", "center"}
    box("center", MID, MID, PLAZA, PLAZA)
    for k in range(SEATS):
        for name, spot, w in [("camp", CAMP, 18), ("spawn", CAMP, 6), ("shop", HOME, 2)]:
            box(f"{name} {k + 1}", *seat(*spot, k), w, w)
            used.add(f"{name} {k + 1}")
        for s, _, spot in pads(rules):
            box(f"pad {k + 1} {s['id']}", *seat(*spot, k), 2, 2)
            used.add(f"pad {k + 1} {s['id']}")
    for loc in more:
        if loc["name"] in used:
            raise ValueError(f"이미 쓰는 로케이션 이름입니다: {loc['name']}")
        used.add(loc["name"])
        box(loc["name"], *loc["at"], *loc["size"])


def place_units(cli, rules: dict, units: dict, more: list[dict]) -> None:
    keep = lambda v: int(math.floor(v))
    for k in range(SEATS):
        x, y = seat(*CAMP, k)
        for owner in (k + 1, k + 1 + SEATS):
            cli.place("Start Location", keep(x), keep(y), owner=owner, check=False)
        for spot in TOWERS:
            tx, ty = seat(*spot, k)
            cli.place(units["tower"]["unit"], keep(tx), keep(ty), owner=12, check=False)
        for _, beacon, spot in pads(rules):
            px, py = seat(*spot, k)
            cli.place(beacon, keep(px), keep(py), owner=12, check=False)
    for row in cli.units():
        if row["type_name"] == units["tower"]["unit"]:
            cli.edit("unit", "set", cli.path, str(row["index"]), "--invincible", "on")
    for one in more:
        cli.place(one["unit"], *one["at"], owner=one.get("owner", 12))
        if one.get("invincible"):
            last = max(row["index"] for row in cli.units())
            cli.edit("unit", "set", cli.path, str(last), "--invincible", "on")


def build(out: str, rules: dict, units: dict, theme: dict, stats: dict,
          extra: dict | None = None, extra_triggers: str = "") -> dict:
    """맵을 만든다. extra 와 extra_triggers 는 골격 위에 얹는 것이다 (NOTES.md "더 얹을 때")."""
    extra = extra or {}
    unknown = set(extra) - {"locations", "units", "looks"}
    if unknown:
        raise ValueError(f"extra 에서 모르는 항목입니다: {', '.join(sorted(unknown))}")
    check(rules, units)
    ids = resolve(units, stats)
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    tmp = out + ".part.scx"
    try:
        cli = scmap.new_map(tmp, SIZE, SIZE, rules["tileset"], terrain="Water", melee=False)
        lay_terrain(cli)
        decorate(cli, rules["tileset"])
        fill = values(rules, units, theme)
        cli.set_map_name(theme["title"].format(**fill), theme["description"].format(**fill))
        scmap.setup_usemap_players(cli, SEATS, [5, 6, 7, 8], "terran", "zerg")
        for force, key in ((1, "people"), (2, "computers")):
            cli.edit("force", "set", tmp, str(force), "--name", theme["forces"][key],
                     "--random-allies", "off", "--allied-victory", "off", "--shared-vision", "off")
        add_locations(cli, rules, extra.get("locations", []))
        set_units(cli, units, theme, rules, ids, stats, extra.get("looks", []))
        place_units(cli, rules, units, extra.get("units", []))
        scmap.reveal_for_all(cli, SEATS)
        text = triggers(rules, units, theme)
        if extra_triggers.strip():
            text += scmap.TRIGGER_SEP + extra_triggers.strip()
        cli.apply_triggers(text)
        cli.apply_briefing(briefing(rules, units, theme))
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return ids


def apply_units(units: dict, pairs: list[str]) -> dict:
    """--unit 역할=유닛. 체력과 피해는 그 역할의 값을 이어받는다."""
    units = copy.deepcopy(units)
    for pair in pairs:
        role, sep, name = pair.partition("=")
        spot = next((units[g][role] for g in ("squads", "heroes") if role in units[g]),
                    units[role] if role in ("tower", "chooser") else None)
        if not sep or spot is None:
            raise ValueError("--unit 은 역할=유닛 꼴입니다. 역할: "
                             + ", ".join([*fighters(units), "tower", "chooser"]))
        spot["unit"] = name.strip()
    return units


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", help="만들 맵 (.scx)")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛")
    ap.add_argument("--units", help="유닛·능력치 파일 (기본 data/units.json)")
    ap.add_argument("--rules", help="규칙 수치 파일 (기본 data/rules.json)")
    ap.add_argument("--theme", help="보이는 글 파일 (기본 data/theme.json)")
    ap.add_argument("--goal", type=int, help="이기는 데 필요한 킬 수")
    ap.add_argument("--merge", type=int, help="한 종류로 하는 조합에 필요한 영웅 수")
    ap.add_argument("--extra", action="append", default=[], metavar="JSON",
                    help="더 얹을 로케이션·유닛·이름과 능력치 (여러 번 가능)")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="TXT",
                    help="레시피 트리거 뒤에 붙일 트리거 글 (여러 번 가능)")
    args = ap.parse_args(argv)
    try:
        rules = load_json(args.rules) if args.rules else data("rules.json")
        units = load_json(args.units) if args.units else data("units.json")
        theme = load_json(args.theme) if args.theme else data("theme.json")
        if args.goal is not None:
            rules["goal_kills"] = args.goal
        if args.merge is not None:
            for m in units["merges"]:
                if len(m["from"]) == 1:
                    m["from"] = {role: args.merge for role in m["from"]}
        extra: dict = {}
        for path in args.extra:
            for key, rows in load_json(path).items():
                extra.setdefault(key, []).extend(rows)
        more = []
        for path in args.extra_triggers:
            with open(path, encoding="utf-8") as f:
                more.append(f.read().strip())
        build(args.out, rules, apply_units(units, args.unit), theme, unit_stats(), extra,
              scmap.TRIGGER_SEP.join(more))
    except (OSError, ValueError, KeyError, CliError) as e:
        print(f"실패: {e}", file=sys.stderr)
        return 1
    print(f"만들었습니다: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
