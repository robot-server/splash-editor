#!/usr/bin/env python3
"""저절로 나오는 무작위 부대로 싸우고 영웅을 뽑아 합치는 4인 난투 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py out.scx
    python3 recipe.py out.scx --unit 연사="Terran Ghost" --theme my-theme.json --goal 200

유닛과 능력치는 data/units.json, 규칙 수치는 data/rules.json, 보이는 글은
data/theme.json 에 있다. 설계 까닭과 옵션 표는 NOTES.md, 균형 모의는 simulate.py 다.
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
HOME = (48, 9)               # 일꾼이 서는 곳
PADS = {"hero": (41, 6), "reroll": (46, 6), "merge": (51, 6), "rally": (56, 6)}
BEACONS = {"hero": "Protoss Beacon", "reroll": "Terran Beacon",
           "merge": "Zerg Beacon", "rally": "Terran Flag Beacon"}
NEUTRAL = "Player 12"        # 처음에 수비탑을 들고 있고, 판 전체의 값도 여기에 적는다
CLOCK = "Player 8"           # 하이퍼 트리거와 판 진행을 맡는다. Wait 는 여기서만 쓴다

BEAT = 30                    # 사람이 나간 것으로 보기까지의 트리거 바퀴 수
ENDING = 30                  # 승패 글을 읽을 시간 (바퀴)
THINK = 120                  # 컴퓨터가 합체를 살피고 다시 돌격하는 간격 (바퀴)
FIRST_SQUAD = 9              # 첫 부대 종류를 정하는 때 (Elapsed Time, 실제로는 약 6초)
ROLL_BITS = (1, 2, 3)
DRAW_BITS = (4, 5, 6, 7, 8, 9)

# 플레이어마다 하나씩 쓰는 값. 이 맵에 나올 수 없는 건물의 죽음 수에 적는다.
SLOTS = {
    "beat": "Terran Machine Shop", "active": "Terran Comsat Station",
    "act": "Terran Nuclear Silo", "type": "Terran Control Tower",
    "clock": "Terran Covert Ops", "steps": "Terran Physics Lab",
    "lag": "Terran Science Facility", "roll": "Terran Armory",
    "dry": "Terran Engineering Bay", "tier": "Terran Academy",
    "wave": "Terran Starport", "sent": "Terran Factory", "hold": "Terran Barracks",
    "think": "Terran Refinery", "won": "Terran Bunker",
    "top": "Terran Supply Depot", "over": "Terran Missile Turret",
}
DRAW, MERGE = 1, 3           # act 의 값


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
    if len(units["squads"]) != 6 or len(units["heroes"]) != 9:
        raise ValueError("부대는 6종, 영웅은 9종(등급 3 x 계열 3)이어야 합니다")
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


def check_rules(rules: dict) -> None:
    step = rules["gold"]["kill_step"]
    if not 50 <= rules["goal_kills"] <= 600 or rules["goal_kills"] % step:
        raise ValueError(f"목표 킬은 50~600 사이의 {step} 배수여야 합니다")
    if rules["squad"]["cap"] * SEATS > 200:
        raise ValueError("한 사람이 거느리는 수가 너무 많습니다 (50 이하)")
    if rules["merge"] < 2:
        raise ValueError("합체에는 두 명 이상이 필요합니다")


def values(rules: dict) -> dict:
    """모든 글에서 쓸 수 있는 자리표."""
    step = rules["gold"]["kill_step"]
    return {"goal": rules["goal_kills"], "squad": rules["squad"]["size"],
            "hero": rules["prices"]["hero"], "reroll": rules["prices"]["reroll"],
            "merge": rules["merge"], "step": step, "sure": rules["pity_after"] + 1,
            "gap": rules["catch_up"]["gap"] * step}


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
    names, fixed = theme["names"], values(rules)
    squads, heroes = list(units["squads"]), list(units["heroes"])
    tiers = [heroes[i:i + 3] for i in (0, 3, 6)]
    unit = {r: s["unit"] for r, s in fighters(units).items()}
    tower, chooser = units["tower"]["unit"], units["chooser"]["unit"]
    gold, goal = rules["gold"], rules["goal_kills"]
    steps = goal // gold["kill_step"]
    playing = var("active", "Exactly", 1)
    out = []
    add = lambda *a, **k: out.append(trig(*a, **k))

    def say(text, **kw):
        return f'Display Text Message(Always Display, "{esc(text.format(**fixed, **kw))}")'

    # 자리 잡기. 사람은 들어와 있는 동안 박자를 채우고, 끊기면 컴퓨터가 그 자리를 잇는다.
    add(people, ["Always()"], [put("beat", "Set To", BEAT)])
    for p in everyone:
        add([p], ["Always()"], [f'Set Alliance Status("{q}", Enemy)' for q in everyone if q != p],
            keep=False)
    for i, (man, machine) in enumerate(zip(people, computers), 1):
        take = f'Give Units to Player("{NEUTRAL}", "{ME}", "{tower}", All, "진영 {i}")'
        start = [put("active", "Set To", 1), ore("Set To", gold["start"]), take]
        add([man], ["Always()"],
            start + [f'Create Unit("{ME}", "{chooser}", 1, "가게 {i}")',
                     f'Set Invincibility("{ME}", "{chooser}", "가게 {i}", enable)',
                     f'Center View("진영 {i}")', f'Minimap Ping("가게 {i}")',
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
    for tier, group in enumerate(tiers):
        for role in group:
            add(everyone, [playing, f'Deaths("{ME}", "{unit[role]}", At least, 1)'],
                [f'Set Deaths("{ME}", "{unit[role]}", Subtract, 1)',
                 ore("Add", rules["refund"][tier])])

    # 시계가 0 이 될 때마다 돈을 받고 부대 종류를 다시 정한다.
    for level, extra in enumerate(rules["catch_up"]["gold"]):
        if extra:
            add(helped, [playing, var("wave", "Exactly", 1), var("lag", "Exactly", level)],
                [ore("Add", extra)])
    for who, pay in ((people, gold["wave"]), (computers, rules["computer"]["wave"])):
        add(who, [playing, var("wave", "Exactly", 1)],
            [ore("Add", pay), put("roll", "Set To", 1), put("wave", "Set To", 0)])
    # 첫 부대는 안내를 읽을 틈을 두고 정한다.
    add(everyone, [playing, var("type", "Exactly", 0), f"Elapsed Time(At least, {FIRST_SQUAD})"],
        [put("roll", "Set To", 1)])
    # 스위치 셋은 0~7 이라 6, 7 이거나 지금과 같은 종류면 다음 바퀴에 다시 굴린다.
    add(everyone, [playing, var("roll", "Exactly", 1)], shuffle(ROLL_BITS))
    for k, role in enumerate(squads, 1):
        for other in (var("type", "At most", k - 1), var("type", "At least", k + 1)):
            add(everyone, [playing, var("roll", "Exactly", 1), other] + bits(ROLL_BITS, k - 1),
                [put("type", "Set To", k), put("roll", "Set To", 0),
                 say(theme["new_squad"], name=names[role])])

    # 가게. 일꾼은 한 번 살 때마다 제자리로 돌아가서 한 번 밟으면 한 번만 산다.
    for i, man in enumerate(people, 1):
        def on(pad):
            return [f'Bring("{ME}", "{chooser}", "{i} {pad}", At least, 1)']
        back = [f'Move Unit("{ME}", "{chooser}", All, "Anywhere", "가게 {i}")']
        hero, reroll = rules["prices"]["hero"], rules["prices"]["reroll"]
        for pad, price, buy in (("hero", hero, put("act", "Set To", DRAW)),
                                ("reroll", reroll, put("roll", "Set To", 1))):
            free = var("act" if pad == "hero" else "roll", "Exactly", 0)
            add([man], on(pad) + [f'Accumulate("{ME}", At most, {price - 1}, ore)'],
                back + [say(theme["no_money"])])
            add([man], on(pad) + [free, f'Accumulate("{ME}", At least, {price}, ore)'],
                back + [ore("Subtract", price), buy])
        add([man], on("merge") + [var("act", "Exactly", 0)], back + [put("act", "Set To", MERGE)])
        add([man], on("rally") + [var("hold", "Exactly", 0)],
            back + [put("hold", "Set To", 1), say(theme["rally_hold"])])
        add([man], on("rally") + [var("hold", "Exactly", 1)],
            back + [put("hold", "Set To", 0), say(theme["rally_go"])])

    # 컴퓨터는 같은 값을 내고 뽑고, 정해진 간격으로 합치고 다시 돌격한다.
    add(computers, [playing, var("act", "Exactly", 0),
                    f'Accumulate("{ME}", At least, {rules["prices"]["hero"]}, ore)'],
        [ore("Subtract", rules["prices"]["hero"]), put("act", "Set To", DRAW)])
    add(computers, [playing], [put("think", "Add", 1)])
    add(computers, [playing, var("think", "At least", THINK), var("act", "Exactly", 0)],
        [put("think", "Set To", 0), put("act", "Set To", MERGE),
         f'Order("{ME}", "Men", "Anywhere", "광장", attack)'])

    # 영웅 뽑기: 네 비트로 등급(12:3:1), 두 비트로 계열. 계열이 3 이면 다음 바퀴에 다시.
    drawing = [playing, var("act", "Exactly", DRAW)]
    b = DRAW_BITS
    add(everyone, drawing, shuffle(b) + [put("tier", "Set To", 1)])
    add(everyone, drawing + bits(b[:2], 3), [put("tier", "Set To", 2)])
    add(everyone, drawing + bits(b[:4], 15), [put("tier", "Set To", 3)])
    add(everyone, drawing + [var("tier", "Exactly", 1), var("dry", "At least", rules["pity_after"])],
        [put("tier", "Set To", 2)])
    for i in range(1, SEATS + 1):
        pair = [people[i - 1], computers[i - 1]]
        for t, group in enumerate(tiers, 1):
            for line, role in enumerate(group):
                add(pair, drawing + [var("tier", "Exactly", t)] + bits(b[4:], line),
                    [f'Create Unit("{ME}", "{unit[role]}", 1, "나오는 곳 {i}")',
                     put("act", "Set To", 0), put("sent", "Set To", 1),
                     put("dry", "Add", 1) if t == 1 else put("dry", "Set To", 0),
                     say(theme["drawn"][t - 1], name=names[role])])
        for t in (0, 1):
            for line in range(3):
                old, new = tiers[t][line], tiers[t + 1][line]
                add(pair, [playing, var("act", "Exactly", MERGE),
                           f'Command("{ME}", "{unit[old]}", At least, {rules["merge"]})'],
                    [f'Remove Unit At Location("{ME}", "{unit[old]}", {rules["merge"]}, "Anywhere")',
                     f'Create Unit("{ME}", "{unit[new]}", 1, "나오는 곳 {i}")',
                     put("act", "Set To", 0), put("sent", "Set To", 1),
                     say(theme["merged"], name=names[new])])
    add(people, [var("act", "Exactly", MERGE)], [say(theme["no_pair"])])
    add(everyone, [var("act", "Exactly", MERGE)], [put("act", "Set To", 0)])

    # 부대 내보내기. 뒤처진 정도만큼 시계가 빨리 찬다.
    for level, extra in enumerate(rules["catch_up"]["speed"]):
        add(everyone, [playing, var("lag", "Exactly", level)], [put("clock", "Add", 2 + extra)])
    full = rules["squad"]["cycles"] * 2
    for i in range(1, SEATS + 1):
        pair = [people[i - 1], computers[i - 1]]
        for k, role in enumerate(squads, 1):
            add(pair, [playing, var("clock", "At least", full), var("type", "Exactly", k),
                       f'Bring("{ME}", "Men", "Anywhere", At most, {rules["squad"]["cap"]})'],
                [f'Create Unit("{ME}", "{unit[role]}", {rules["squad"]["size"]}, "나오는 곳 {i}")',
                 put("clock", "Set To", 0), put("sent", "Set To", 1)])
        add(pair, [playing, var("sent", "Exactly", 1), var("hold", "Exactly", 0)],
            [f'Order("{ME}", "Men", "나오는 곳 {i}", "광장", attack)'])
    add(everyone, ["Always()"], [put("sent", "Set To", 0)])

    # 승패. 글을 읽을 틈을 두고 끝낸다.
    add(everyone, [playing, var("over", "Exactly", 0, NEUTRAL),
                   f'Kill("{ME}", "Any unit", At least, {goal})'],
        [put("over", "Set To", 1, NEUTRAL), put("won", "Set To", 1)], keep=False)
    for won, text, end in ((1, theme["won"], "Victory()"), (0, theme["lost"], "Defeat()")):
        mine = [var("won", "Exactly", won)]
        add(people, mine + [var("over", "At least", 2, NEUTRAL)], [say(text)], keep=False)
        add(people, mine + [var("over", "At least", ENDING, NEUTRAL)], [end], keep=False)

    # 판 진행. 사람 쪽이 모두 돈 다음에 돈다.
    board = esc(theme["board"].format(**fixed))
    add([CLOCK], ["Always()"],
        ["Leaderboard Computer Players(disable)", f'Leader Board Kills("{board}", "Any unit")',
         f'Set Countdown Timer(Set To, {rules["wave_clock"]})'], keep=False)
    add([CLOCK], ["Elapsed Time(At least, 3)", "Countdown Timer(Exactly, 0)"],
        [f'Set Countdown Timer(Set To, {rules["wave_clock"]})']
        + [put("wave", "Set To", 1, p) for p in everyone])
    add([CLOCK], ["Always()"], [put("beat", "Subtract", 1, p) for p in people])
    add([CLOCK], [var("over", "At least", 1, NEUTRAL)], [put("over", "Add", 1, NEUTRAL)])
    return scmap.TRIGGER_SEP.join(out + scmap.hyper_triggers(CLOCK))


def briefing(rules: dict, units: dict, theme: dict) -> str:
    who = 'Briefing("All players"){\n'
    goal = esc(theme["objectives"].format(**values(rules)))
    body = [f'\tShow Portrait("{units["heroes"]["돌격2"]["unit"]}", 0);\n']
    for line in theme["briefing"]:
        line = line.format(**values(rules))
        ms = 3000 + 90 * len(line)          # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}',
                                   who + "".join(body) + "}"])


# --- 조립 ---

def set_damage(cli, damage: dict[int, int]) -> None:
    """UNIx 의 무기 피해를 적는다. CLI 에 무기 피해를 정하는 명령이 없어 CHK 를 고친다."""
    chk = cli.path + ".chk"
    packed = cli.path + ".dmg.scx"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        at = 0
        while raw[at:at + 4] != b"UNIx":
            at += 8 + struct.unpack_from("<I", raw, at + 4)[0]
        base = at + 8 + 228 * 16            # 유닛 228 종의 능력치 다음이 무기 피해다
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


def set_units(cli, units: dict, theme: dict, rules: dict, ids: dict, stats: dict) -> None:
    names, damage = theme["names"], {}
    for role, spec in {**fighters(units), "tower": units["tower"],
                       "chooser": units["chooser"]}.items():
        row = stats[str(ids[role])]
        cli.edit("unitdef", "set", cli.path, str(ids[role]), "--default", "off",
                 "--hp", str(spec.get("hp", max(1, row["hp"]))),
                 "--shields", "0" if "hp" in spec else str(row["shields"]),
                 "--armor", str(spec.get("armor", row["armor"])),
                 "--minerals", "0", "--gas", "0", "--build-time", "1", "--buildable", "none",
                 "--uses-default", "none", "--name", names[role])
        if "damage" in spec:
            damage[gun_of(stats, ids[role])] = spec["damage"]
    by_name = {row["name"]: n for n, row in stats.items()}
    for pad, beacon in BEACONS.items():
        cli.edit("unitdef", "set", cli.path, by_name[beacon], "--name",
                 theme["pads"][pad].format(**values(rules)))
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    set_damage(cli, damage)


def add_locations(cli) -> None:
    def box(name, x, y, w, h):
        edges = [str(round(v * 32)) for v in (x - w / 2, y - h / 2, x + w / 2, y + h / 2)]
        cli.edit("location", "add", cli.path, *edges, "--name", name)

    box("광장", MID, MID, 6, 6)
    for k in range(SEATS):
        box(f"진영 {k + 1}", *seat(*CAMP, k), 18, 18)
        box(f"나오는 곳 {k + 1}", *seat(*CAMP, k), 6, 6)
        box(f"가게 {k + 1}", *seat(*HOME, k), 2, 2)
        for pad, spot in PADS.items():
            box(f"{k + 1} {pad}", *seat(*spot, k), 2, 2)


def place_units(cli, units: dict) -> None:
    keep = lambda v: int(math.floor(v))
    for k in range(SEATS):
        x, y = seat(*CAMP, k)
        for owner in (k + 1, k + 1 + SEATS):
            cli.place("Start Location", keep(x), keep(y), owner=owner, check=False)
        for spot in TOWERS:
            tx, ty = seat(*spot, k)
            cli.place(units["tower"]["unit"], keep(tx), keep(ty), owner=12, check=False)
        for pad, spot in PADS.items():
            px, py = seat(*spot, k)
            cli.place(BEACONS[pad], keep(px), keep(py), owner=12, check=False)
    for row in cli.units():
        if row["type_name"] == units["tower"]["unit"]:
            cli.edit("unit", "set", cli.path, str(row["index"]), "--invincible", "on")


def build(out: str, rules: dict, units: dict, theme: dict, stats: dict) -> dict:
    check_rules(rules)
    ids = resolve(units, stats)
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    tmp = out + ".part.scx"
    try:
        cli = scmap.new_map(tmp, SIZE, SIZE, rules["tileset"], terrain="Water", melee=False)
        lay_terrain(cli)
        decorate(cli, rules["tileset"])
        fill = values(rules)
        cli.set_map_name(theme["title"], theme["description"].format(**fill))
        scmap.setup_usemap_players(cli, SEATS, [5, 6, 7, 8], "terran", "zerg")
        for force, key in ((1, "people"), (2, "computers")):
            cli.edit("force", "set", tmp, str(force), "--name", theme["forces"][key],
                     "--random-allies", "off", "--allied-victory", "off", "--shared-vision", "off")
        add_locations(cli)
        set_units(cli, units, theme, rules, ids, stats)
        for tech in range(44):              # 마인·버로우·각성제처럼 규칙에 없는 기술을 막는다
            cli.edit("tech", "set", tmp, str(tech), "--available", "none",
                     "--researched", "none", "--uses-default", "none")
        place_units(cli, units)
        scmap.reveal_for_all(cli, SEATS)
        cli.apply_triggers(triggers(rules, units, theme))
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
    ap.add_argument("--merge", type=int, help="합치는 데 필요한 같은 영웅 수")
    args = ap.parse_args(argv)
    try:
        rules = load_json(args.rules) if args.rules else data("rules.json")
        units = load_json(args.units) if args.units else data("units.json")
        theme = load_json(args.theme) if args.theme else data("theme.json")
        if args.goal is not None:
            rules["goal_kills"] = args.goal
        if args.merge is not None:
            rules["merge"] = args.merge
        build(args.out, rules, apply_units(units, args.unit), theme, unit_stats())
    except (ValueError, KeyError, CliError) as e:
        print(f"실패: {e}", file=sys.stderr)
        return 1
    print(f"만들었습니다: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
