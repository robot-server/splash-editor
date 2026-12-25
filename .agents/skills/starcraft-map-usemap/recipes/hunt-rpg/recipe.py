#!/usr/bin/env python3
"""사냥하며 강해져 부품을 모으고 탈출하는 1~4인 협동 RPG 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py out.scx [--theme 내글.json] [--game 내판.json] [--unit ling=마린]
                              [--extra-triggers 더할트리거.txt] [--extra-objects 더할것.json]

구역·적·몸·보상·마지막 물결은 data/game.json, 보이는 글은 data/theme.json 의 목록이다.
설계 까닭과 옵션 표, 더 얹는 법은 NOTES.md, 난이도 모의는 balance.py 다.
"""
from __future__ import annotations

import argparse
import copy
import itertools
import json
import os
import re
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, *[os.pardir] * 5))
sys.path[:0] = [HERE, os.path.join(ROOT, "tools", "mapgen")]
import scmap     # noqa: E402
import terrain   # noqa: E402
from scmap import CliError  # noqa: E402

FOE, SHIP = 8, 7
SYS, CREW = f"Player {FOE}", f"Player {SHIP}"
ME = "Current Player"
CPS = 12                      # 하이퍼 트리거에서 1초에 도는 바퀴 수(Fastest 어림값)
TIMER = 0.672                 # Countdown Timer 한 칸의 실제 초
START_LEVEL = 3               # 3단계에서 시작해야 요구 건물 없이 계속 올라간다
HUNT, LAST, WON, NO_TIME, NO_SHIP, NO_PARTY = 1, 2, 3, 4, 5, 6      # phase
ALIVE, DEAD, FRESH, OUT = 1, 2, 3, 5                                # state (0 은 빈자리)
READ = 5                      # 승패 글을 읽는 초
# 공격 업그레이드 번호 -> 연구 건물. 방어는 유닛의 armor_upgrade 를 쓴다
LABS = {13: "Protoss Forge", 7: "Terran Engineering Bay", 8: "Terran Armory",
        10: "Zerg Evolution Chamber", 11: "Zerg Evolution Chamber"}
# 죽음 수를 변수로 쓰는 칸. 이 맵에 나타나지 않는 건물만 고르고, 나타나면 건너뛴다
POOL = ["Terran Command Center", "Terran Comsat Station", "Terran Nuclear Silo", "Terran Supply Depot",
        "Terran Refinery", "Terran Barracks", "Terran Academy", "Terran Factory", "Terran Starport",
        "Terran Control Tower", "Terran Science Facility", "Terran Covert Ops", "Terran Physics Lab",
        "Terran Machine Shop", "Terran Missile Turret", "Terran Bunker", "Ion Cannon", "Zerg Hatchery",
        "Zerg Lair", "Zerg Hive", "Zerg Nydus Canal", "Zerg Hydralisk Den", "Zerg Defiler Mound",
        "Zerg Greater Spire", "Zerg Queen's Nest", "Zerg Ultralisk Cavern", "Zerg Spire",
        "Zerg Spawning Pool", "Zerg Extractor", "Protoss Nexus", "Protoss Robotics Facility",
        "Protoss Assimilator", "Protoss Observatory", "Protoss Gateway", "Protoss Citadel of Adun",
        "Protoss Cybernetics Core", "Protoss Templar Archives", "Protoss Stargate",
        "Protoss Fleet Beacon", "Protoss Arbiter Tribunal", "Protoss Robotics Support Bay",
        "Protoss Shield Battery", "Infested Command Center", "Zerg Cerebrate", "Protoss Temple",
        "Xel'Naga Temple", "Warp Gate", "Psi Disrupter", "Power Generator", "Overmind Cocoon"]


# --- 자료 ---

def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def data(name: str) -> dict:
    return load_json(os.path.join(HERE, "data", name))


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return json.loads(proc.stdout)


def by_name(stats: dict) -> dict:
    return {row["name"]: {**row, "id": int(n)} for n, row in stats.items()}


def gun_of(stats: dict, row: dict) -> dict | None:
    """지상을 때리는 무기가 달린 줄. 골리앗은 포탑 쪽에 달려 있다."""
    for r in (row, stats.get(str(row["subunit1"]))):
        if r and r["ground_weapon"] < 130:
            return r
    return None


def roles(game: dict) -> dict:
    """싸우는 역할 이름 -> 설정. 이름은 몸·적·보스를 통틀어 하나뿐이어야 한다."""
    out = {b["id"]: b for b in game["bodies"]}
    for group in ("foes", "bosses"):
        for key, spec in game[group].items():
            if key in out:
                raise ValueError(f"역할 이름이 겹칩니다: {key}")
            out[key] = spec
    return out


def check(game: dict, stats: dict) -> dict:
    """놀이가 깨지는 설정을 막고, 역할마다 유닛 줄과 무기 줄을 돌려준다."""
    rows, known, cast, guns, scores, lab = by_name(stats), data("units.json"), {}, {}, {}, set()
    for role, spec in roles(game).items():
        name = spec["unit"]
        if name not in known:
            raise ValueError(f"{role}: {name} 은 쓸 수 없습니다. 걸어 다니며 지상을 때리고 늘 보이는 "
                             "유닛만 됩니다. 목록은 data/units.json 입니다")
        row = rows[name]
        gun = gun_of(stats, row)
        for other, seen in cast.items():
            if seen[0]["id"] == row["id"]:
                raise ValueError(f"{role} 과 {other} 이 같은 유닛({name})입니다. "
                                 "체력과 이름이 종류마다 하나라 나눌 수 없습니다")
        if gun["ground_weapon"] in guns:
            raise ValueError(f"{role} 과 {guns[gun['ground_weapon']]} 이 같은 무기를 씁니다. "
                             "피해가 무기마다 하나라 따로 정할 수 없습니다")
        guns[gun["ground_weapon"]] = role
        if spec in game["bodies"]:
            lab.add((gun["ground_dmg_upgrade"], row["armor_upgrade"]))
        else:
            same = scores.setdefault(row["destroy_score"], (role, spec))
            if same[0] != role and role in game["foes"]:
                raise ValueError(f"{role} 과 {same[0]} 은 죽었을 때 점수({row['destroy_score']})가 같습니다. "
                                 "돈을 점수로 나눠 주므로 구별할 수 없습니다. 다른 유닛을 고르세요")
        cast[role] = (row, gun)
    if len(lab) != 1:
        raise ValueError("몸끼리 공격·방어 업그레이드가 다릅니다. 몸을 바꾸면 올려 둔 강화가 사라지니 "
                         "같은 계열(모두 프로토스 지상, 또는 모두 테란 보병)로 맞추세요")
    if not 1 <= game["players"] <= 4:
        raise ValueError("players 는 1~4 입니다")
    for key in ("time_limit", "lives", "boss_hp"):
        if len(game[key]) < game["players"]:
            raise ValueError(f"{key} 에는 인원마다 값이 하나씩 있어야 합니다")
    ids = [z["id"] for z in game["zones"]]
    if len(set(ids)) != len(ids) or not 1 <= len(ids) <= 6:
        raise ValueError("구역은 1~6개이고 id 가 서로 달라야 합니다")
    for key, group in (("boss", "zones"), ("part", "zones")):
        used = [z[key] for z in game[group]]
        if len(set(used)) != len(used):
            raise ValueError(f"구역마다 {key} 가 달라야 합니다")
    for z in game["zones"]:
        if z["foe"] not in game["foes"] or z["boss"] not in game["bosses"]:
            raise ValueError(f"구역 {z['id']}: 모르는 적이나 보스입니다")
    walls = [z["wall"]["unit"] for z in game["zones"] if "wall" in z]
    if len(set(walls)) != len(walls):
        raise ValueError("벽마다 유닛 종류가 달라야 체력과 방어력을 따로 정할 수 있습니다")
    for w in game["final"]["waves"]:
        if w["foe"] not in game["foes"] or w["gate"] not in game["final"]["gates"]:
            raise ValueError("마지막 물결에 모르는 적이나 방향이 있습니다")
        if w["left"] >= game["final"]["seconds"]:
            raise ValueError("물결은 버티는 시간 안에 나와야 합니다")
    for u in game["upgrades"]:
        if u["price"] < START_LEVEL * u["step"]:
            raise ValueError(f"강화 {u['key']}: 3단계에서 시작하므로 price 는 step 의 세 배 이상이어야 "
                             "적은 값 그대로 나옵니다")
    for b in game["bodies"][1:]:
        if not set(b["from"]) <= {x["id"] for x in game["bodies"]}:
            raise ValueError(f"몸 {b['id']}: 모르는 앞 단계입니다")
    return cast


def upgrades(game: dict, cast: dict) -> dict[int, dict]:
    """여는 업그레이드 번호 -> 값과 끝 단계."""
    row, gun = cast[game["bodies"][0]["id"]]
    which = {"attack": gun["ground_dmg_upgrade"], "armor": row["armor_upgrade"]}
    return {which[u["key"]]: u for u in game["upgrades"]}


# --- 글 ---

PARTICLES = {"이": ("이", "가"), "을": ("을", "를"), "은": ("은", "는"), "과": ("과", "와"),
             "으로": ("으로", "로")}


def fill(text: str, **values) -> str:
    """{이름} 을 채운다. {이름|이} 는 받침을 보고 조사까지 붙인다."""
    def put(m):
        word, pair = str(values[m[1]]), PARTICLES.get(m[2])
        if not pair:
            return word
        code = ord(word[-1]) - 0xAC00 if word else -1
        tail = code % 28 if 0 <= code < 11172 else 0
        return word + (pair[0] if tail and not (m[2] == "으로" and tail == 8) else pair[1])
    # 넣을 값이 비어 있는 줄은 통째로 뺀다 (벽이 없는 판의 "벽을 부숴야 가는 곳" 같은 줄)
    empty = [k for k, v in values.items() if v == ""]
    lines = [ln for ln in text.split("\n") if not any("{" + k + "}" in ln for k in empty)]
    return re.sub(r"\{(\w+)(?:\|(\w+))?\}", put, "\n".join(lines))


def names(game: dict, theme: dict) -> dict:
    """역할마다 화면에 쓰는 이름. 테마가 정하지 않으면 유닛의 흔한 한국어 이름을 쓴다."""
    known = data("units.json")
    return {role: theme["names"].get(role, known[spec["unit"]][0]) for role, spec in roles(game).items()}


def common(game: dict, theme: dict) -> dict:
    """어느 글에서나 쓸 수 있는 값."""
    label = names(game, theme)
    place = lambda z: f"{theme['zones'][z['id']]['name']}({label[z['foe']]})"
    return {"parts": len(game["zones"]), "forge": theme["names"]["forge"], "first": label[game["bodies"][0]["id"]],
            "easy": ", ".join(place(z) for z in game["zones"] if "wall" not in z),
            "locked": ", ".join(place(z) for z in game["zones"] if "wall" in z)}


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


# --- 트리거 ---

def trig(owners, conditions, actions, keep=True) -> str:
    who = ",".join(f'"{o}"' for o in owners)
    body = list(actions) + (["Preserve Trigger()"] if keep else [])
    if len(conditions) > 16 or len(body) > 64:
        raise ValueError(f"트리거 하나에 조건 {len(conditions)}개, 동작 {len(body)}개는 너무 많습니다")
    return (f"Trigger({who}){{\nConditions:\n" + "".join(f"\t{c};\n" for c in conditions)
            + "\nActions:\n" + "".join(f"\t{a};\n" for a in body) + "}")


def play_units(game: dict) -> set[str]:
    out = {spec["unit"] for spec in roles(game).values()} | {game["ship"]["unit"], game["forge"]["power"]}
    out |= {game["forge"]["unit"], "Start Location"} | {z["part"] for z in game["zones"]}
    out |= {z["wall"]["unit"] for z in game["zones"] if "wall" in z}
    return out | {b["pad"] for b in game["bodies"] if "pad" in b}


def slots(game: dict, extra_units=()) -> dict[str, str]:
    """값 이름 -> 죽음 수를 빌려 쓰는 유닛. 남는 칸은 더 얹을 때 쓴다."""
    want = ["state", "body", "wait", "hush", "rest", "beat"]
    want += [f"carry {z['id']}" for z in game["zones"]]
    want += ["phase", "heads", "lives", "done", "board", "alive", "tick", "end", "boost"]
    want += [f"part {z['id']}" for z in game["zones"]]
    want += [f"cure {z['id']}" for z in game["zones"] if z["reward"]["kind"] == "heal"]
    want += [f"camp {z['id']} {i}" for z in game["zones"] for i in range(1, len(z["camps"]) + 1)]
    free = [u for u in POOL if u not in play_units(game) | set(extra_units)]
    # 사람 칸(앞쪽)과 Player 8 칸(뒤쪽)은 같은 유닛을 써도 주인이 달라 섞이지 않는다
    people = 6 + len(game["zones"])
    if max(people, len(want) - people) > len(free):
        raise ValueError("구역이나 진영이 너무 많아 값을 적을 칸이 모자랍니다")
    return {**dict(zip(want[:people], free)), **dict(zip(want[people:], free))}


def spare(game: dict, slot: dict, taken=()) -> list[str]:
    """아무도 안 쓰는 죽음 수 칸. 추가로 놓는 유닛(taken)도 뺀다."""
    return [u for u in POOL if u not in slot.values() and u not in play_units(game) | set(taken)]


def named(text: str, slot: dict, free: list[str]) -> str:
    """추가 트리거 글의 "{phase}" 같은 이름을 실제 칸으로 바꾼다. "{free 1}" 부터는 빈 칸이다."""
    def put(m):
        key = m[1]
        if key.startswith("free "):
            return f'"{free[int(key[5:]) - 1]}"'
        if key not in slot:
            raise ValueError(f"추가 트리거의 {{{key}}} 는 모르는 이름입니다. --show-names 로 보세요")
        return f'"{slot[key]}"'
    return re.sub(r'"\{([\w -]+)\}"', put, text)


def triggers(game: dict, theme: dict, cast: dict, slot: dict, extra: str = "", taken=()) -> str:
    people = [f"Player {i}" for i in range(1, game["players"] + 1)]
    zones, bodies, name = game["zones"], game["bodies"], names(game, theme)
    zt, parts = theme["zones"], len(game["zones"])
    base = common(game, theme)
    ship = game["ship"]["unit"]
    out: list[str] = []
    crowd = range(1, game["players"] + 1)
    secs = lambda s: max(1, round(s * CPS))
    clock = lambda s: round(s / TIMER)

    def add(owners, conditions, actions, keep=True):
        out.append(trig(owners, conditions, actions, keep))

    def my(key, how, n, who=ME):
        return f'Deaths("{who}", "{slot[key]}", {how}, {n})'

    def our(key, how, n):
        return my(key, how, n, SYS)

    def put(key, how, n, who=ME):
        return f'Set Deaths("{who}", "{slot[key]}", {how}, {n})'

    def ours(key, how, n):
        return put(key, how, n, SYS)

    def say(key, **kw):
        return f'Display Text Message(Always Display, "{esc(fill(theme[key], **base, **kw))}")'

    def objectives(key, **kw):
        return f'Set Mission Objectives("{esc(fill(theme[key], **base, **kw))}")'

    def at(where, how="At least", n=1, who=ME, unit="Men"):
        return f'Bring("{who}", "{unit}", "{where}", {how}, {n})'

    def ore(how, n, who=ME):
        return f'Set Resources("{who}", {how}, {n}, ore)'

    def drop(z):
        return [ours(f"part {z['id']}", "Set To", 1),
                f'Create Unit("{CREW}", "{z["part"]}", 1, "lair {z["id"]}")']

    def left_over(subset):
        return ", ".join(zt[z["id"]]["name"] for z in subset)

    hunting = our("phase", "Exactly", HUNT)
    first = bodies[0]

    # 1. 들어오기. 실제로 들어온 사람의 트리거만 돈다.
    add(people, ["Always()"],
        [f'Run AI Script("+Vi{i - 1}")' for i in crowd]
        + [f'Set Alliance Status("{p}", Ally)' for p in people + [CREW]]
        + [f'Set Alliance Status("{SYS}", Enemy)', put("state", "Set To", DEAD), put("wait", "Set To", 0),
           put("body", "Set To", 1), ore("Set To", game["start_ore"]), ours("heads", "Add", 1),
           'Center View("home")', objectives("goal", left=left_over(zones)), say("intro")], keep=False)
    add(people, ["Always()"], [put("beat", "Set To", 3 * CPS), put("hush", "Subtract", 1)])
    easy = [z for z in zones if "wall" not in z]
    add(people, [f"Elapsed Time(At least, {clock(14)})"],
        [say("first")] + [f'Minimap Ping("zone {z["id"]}")' for z in easy], keep=False)

    # 2. 부품: 줍고, 나르고, 배에 단다. 들고 있다 죽으면 보스 자리로 돌아간다.
    dying = [my("state", "Exactly", ALIVE), f'Command("{ME}", "Men", Exactly, 0)']
    for z in zones:
        zid, text = z["id"], zt[z["id"]]
        kw = {"part": text["part"], "zone": text["name"], "boss": name[z["boss"]]}
        add(people, [our(f"part {zid}", "Exactly", 1), at(f"lair {zid}")],
            [ours(f"part {zid}", "Set To", 2), put(f"carry {zid}", "Set To", 1),
             f'Remove Unit("{CREW}", "{z["part"]}")', say("picked", **kw), 'Minimap Ping("home")'])
        add(people, [my(f"carry {zid}", "Exactly", 1), at("home")],
            [put(f"carry {zid}", "Set To", 0), ours(f"part {zid}", "Set To", 3),
             f'Create Unit("{CREW}", "{z["part"]}", 1, "slot {zid}")'])
        add(people, dying + [my(f"carry {zid}", "Exactly", 1)],
            [put(f"carry {zid}", "Set To", 0)] + drop(z) + [say("dropped", **kw)])

    # 3. 죽음과 부활. 부활은 모두가 함께 쓴다.
    add(people, dying + [our("lives", "At least", 1)],
        [ours("lives", "Subtract", 1), ours("board", "Set To", 1), put("state", "Set To", DEAD),
         put("wait", "Set To", secs(game["respawn"])), say("died", seconds=game["respawn"])])
    add(people, dying, [put("state", "Set To", OUT), say("out")])
    add(people, [my("state", "At least", DEAD), my("state", "At most", FRESH)], [put("wait", "Subtract", 1)])
    # 만든 유닛이 정말 섰는지 1초 뒤에 본다. 자리가 막혔으면 부활을 쓰지 않고 다시 만든다.
    done = [my("state", "Exactly", FRESH), my("wait", "Exactly", 0)]
    add(people, done + [f'Command("{ME}", "Men", At least, 1)'], [put("state", "Set To", ALIVE)])
    add(people, done + [f'Command("{ME}", "Men", Exactly, 0)'], [put("state", "Set To", DEAD)])
    for k, body in enumerate(bodies, 1):
        add(people, [my("state", "Exactly", DEAD), my("wait", "Exactly", 0), my("body", "Exactly", k),
                     our("phase", "At least", HUNT), our("phase", "At most", LAST)],
            [f'Create Unit("{ME}", "{body["unit"]}", 1, "start")', put("state", "Set To", FRESH),
             put("wait", "Set To", CPS), 'Center View("start")'])

    # 4. 회복. 배 옆에 잠깐 서 있어야 차므로 문턱에서 치고 빠지기만 할 수는 없다.
    add(people, [at("home", "Exactly", 0)], [put("rest", "Set To", 0)])
    add(people, [at("home"), hunting], [put("rest", "Add", 1)])
    add(people, [at("home"), hunting, my("rest", "At least", secs(game["ship"]["heal_wait"]))],
        [put("rest", "Set To", 0), f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "home")',
         f'Modify Unit Shield Points("{ME}", "Men", 100, 0, "home")'])
    for z in zones:
        if z["reward"]["kind"] == "heal":
            add(people, [our(f"cure {z['id']}", "At least", secs(z["reward"]["value"]))],
                [f'Modify Unit Hit Points("{ME}", "Men", 100, 0, "Anywhere")'])

    # 5. 비콘에서 새 몸을 산다.
    order = {b["id"]: k for k, b in enumerate(bodies, 1)}
    for body in bodies[1:]:
        k, spot = order[body["id"]], [at(f"pad {body['id']}"), my("state", "Exactly", ALIVE)]
        kw = {"name": name[body["id"]], "price": body["price"]}
        for old in body["from"]:
            has = spot + [my("body", "Exactly", order[old])]
            add(people, has + [f'Accumulate("{ME}", At least, {body["price"]}, ore)'],
                [ore("Subtract", body["price"]), f'Remove Unit At Location("{ME}", "Men", All, "Anywhere")',
                 put("body", "Set To", k), f'Create Unit("{ME}", "{body["unit"]}", 1, "start")',
                 put("state", "Set To", FRESH), put("wait", "Set To", CPS), put("hush", "Set To", secs(4)),
                 'Center View("start")', say("bought", **kw)])
            add(people, has + [my("hush", "Exactly", 0), f'Accumulate("{ME}", At most, {body["price"] - 1}, ore)'],
                [put("hush", "Set To", secs(5)), say("poor", **kw)])
        for old in bodies:
            if old["id"] in body["from"]:
                continue
            early = order[old["id"]] == 1
            add(people, spot + [my("body", "Exactly", order[old["id"]]), my("hush", "Exactly", 0)],
                [put("hush", "Set To", secs(5)), say("too_early" if early else "no_need", **kw)])

    # 6. 잡은 만큼 돈을 준다. 킬 점수를 큰 것부터 깎으며 누가 무엇을 잡았는지 안다.
    gains = sorted({sum(c) for n in range(parts + 1) for c in itertools.combinations(
        [z["reward"]["value"] for z in zones if z["reward"]["kind"] == "pay"], n)})
    prey = [(cast[z["boss"]][0]["destroy_score"], z["boss"], 0) for z in zones]
    # 보스는 한 번만 죽으니, 부품이 떨어지기 전 바퀴에만 보스 점수로 읽는다
    fresh = {z["boss"]: our(f"part {z['id']}", "Exactly", 0) for z in zones}
    prey += [(cast[r][0]["destroy_score"], r, spec["pay"]) for r, spec in game["foes"].items()]
    for score, role, pay in sorted(prey, key=lambda p: (-p[0], p[2])):
        hit = [f'Score("{ME}", Kills, At least, {score})', f'Deaths("{SYS}", "{cast[role][0]["name"]}", At least, 1)']
        cut = f'Set Score("{ME}", Subtract, {score}, Kills)'
        for more in gains if pay else [0]:
            total = round(pay * (100 + more) / 100)
            share = round(total * game["share"] / 100)
            add(people, hit + ([our("boost", "Exactly", more)] if pay else [fresh[role]]),
                [cut] + ([ore("Add", total - share)] + [ore("Add", share, p) for p in people] if pay else []))

    # 7. 그때그때 알려 주는 글.
    for z in zones:
        zid, text = z["id"], zt[z["id"]]
        kw = {"zone": text["name"], "hint": fill(text["hint"], foe=name[z["foe"]]), "boss": name[z["boss"]], "part": text["part"]}
        reward = fill(theme["rewards"][z["reward"]["kind"]], value=z["reward"]["value"])
        add(people, [hunting, at(f"zone {zid}")], [say("enter", **kw)], keep=False)
        if "wall" in z:
            add(people, [hunting, f'Command("{SYS}", "{z["wall"]["unit"]}", Exactly, 0)'],
                [say("wall_open", **kw), f'Minimap Ping("wall {zid}")'], keep=False)
        pay = game["bosses"][z["boss"]]["pay"]
        add(people, [f'Deaths("{SYS}", "{cast[z["boss"]][0]["name"]}", At least, 1)'],
            [ore("Add", pay), say("boss_down", pay=pay, **kw), f'Minimap Ping("lair {zid}")'], keep=False)
        cash = [ore("Add", z["reward"]["value"])] if z["reward"]["kind"] == "cash" else []
        add(people, [our(f"part {zid}", "Exactly", 3)], cash + [say("delivered", reward=reward, **kw)], keep=False)
    for n in range(1, parts):
        for left in itertools.combinations(zones, n):
            where = left_over(left)
            add(people, [hunting] + [our(f"part {z['id']}", "At most" if z in left else "Exactly", 2 if z in left else 3)
                                     for z in zones],
                [objectives("goal", left=where), say("next", left=where)], keep=False)
    if min(game["time_limit"]) > 600:
        add(people, [hunting, f"Countdown Timer(At most, {clock(300)})"], [say("hurry")], keep=False)
    add(people, [our("phase", "Exactly", LAST)],
        [say("final"), objectives("goal_final"), 'Center View("home")', 'Minimap Ping("home")'], keep=False)
    for w in game["final"]["waves"]:
        add(people, [our("phase", "Exactly", LAST), f"Countdown Timer(At most, {clock(w['left'])})"],
            [say("wave", gate=theme["gates"][w["gate"]], foe=name[w["foe"]]),
             f'Minimap Ping("gate {w["gate"]}")'], keep=False)
    for phase, key, end in ((WON, "won", "Victory()"), (NO_TIME, "lost_time", "Defeat()"),
                            (NO_SHIP, "lost_ship", "Defeat()"), (NO_PARTY, "lost_party", "Defeat()")):
        add(people, [our("phase", "Exactly", phase)], [say(key)], keep=False)
        add(people, [our("phase", "Exactly", phase), our("end", "At least", secs(READ))], [end], keep=False)

    # 8. 배를 가진 컴퓨터와 적 컴퓨터. 사람 트리거가 모두 돈 다음에 돈다.
    add([CREW], ["Always()"], [f'Set Alliance Status("{p}", Ally)' for p in people]
        + [f'Set Alliance Status("{SYS}", Enemy)'] + [f'Run AI Script("+Vi{i - 1}")' for i in crowd], keep=False)
    add([SYS], ["Always()"], [f'Set Alliance Status("{p}", Enemy)' for p in people + [CREW]]
        + ["Leaderboard Computer Players(disable)"], keep=False)
    camps = [(z, i, f"camp {z['id']} {i}") for z in zones for i in range(1, len(z["camps"]) + 1)]
    for h in crowd:
        add([SYS], ["Elapsed Time(At least, 2)", our("phase", "Exactly", 0), our("heads", "Exactly", h)],
            [ours("phase", "Set To", HUNT), ours("lives", "Set To", game["lives"][h - 1]), ours("board", "Set To", 1),
             f"Set Countdown Timer(Set To, {clock(game['time_limit'][h - 1])})"]
            + [ours(key, "Set To", secs(z["respawn"])) for z, _, key in camps]
            + [a for z in zones for a in (
                f'Create Unit("{SYS}", "{cast[z["boss"]][0]["name"]}", 1, "lair {z["id"]}")',
                f'Modify Unit Hit Points("{SYS}", "{cast[z["boss"]][0]["name"]}", {game["boss_hp"][h - 1]}, 1, "lair {z["id"]}")')],
            keep=False)
    add([SYS], ["Always()"], [ours("tick", "Add", 1)])
    add([SYS], [our("tick", "At least", CPS)], [ours("tick", "Set To", 0)])
    beat = our("tick", "Exactly", 0)

    # 진영 채우기. 가까이 사람이 있으면 다시 나오지 않는다.
    for z, i, key in camps:
        foe, full = cast[z["foe"]][0]["name"], secs(z["respawn"])
        # 같은 적이 나오는 구역이 여럿이면 함께 센다
        room = sum(o["pack"] * len(o["camps"]) for o in zones if o["foe"] == z["foe"])
        near = [at(key + " near", "Exactly", 0, p) for p in people]
        for h in crowd:
            cap = z["pack"] * h
            short = [hunting, our("heads", "Exactly", h), at(key, "At most", cap - 1, SYS, foe),
                     f'Command("{SYS}", "{foe}", At most, {room * h - h})']
            add([SYS], short + [our(key, "At most", full - 1)], [ours(key, "Add", 1)])
            add([SYS], short + near + [our(key, "At least", full)],
                [f'Create Unit("{SYS}", "{foe}", {h}, "{key}")', ours(key, "Set To", full - 3)])
            add([SYS], [our("heads", "Exactly", h), at(key, "At least", cap, SYS, foe)], [ours(key, "Set To", 0)])
    # 배까지 쫓아온 적과 제 구역을 벗어난 보스는 돌려보낸다. 배 옆에서 공짜로 잡지 못하게 한다.
    for z in zones:
        foe, boss = cast[z["foe"]][0]["name"], cast[z["boss"]][0]["name"]
        add([SYS], [hunting, beat, at("yard", "At least", 1, SYS, foe)],
            [f'Order("{SYS}", "{foe}", "yard", "camp {z["id"]} 1", move)'])
        add([SYS], [hunting, beat, f'Command("{SYS}", "{boss}", At least, 1)', at(f"zone {z['id']}", "Exactly", 0, SYS, boss)],
            [f'Order("{SYS}", "{boss}", "Anywhere", "lair {z["id"]}", move)'])

    # 보스가 죽으면 부품이 나오고, 배에 달면 보상을 준다.
    for z in zones:
        zid, kind, value = z["id"], z["reward"]["kind"], z["reward"]["value"]
        add([SYS], [f'Deaths("{SYS}", "{cast[z["boss"]][0]["name"]}", At least, 1)', our(f"part {zid}", "Exactly", 0)], drop(z))
        gift = {"lives": [ours("lives", "Add", value)], "pay": [ours("boost", "Add", value)],
                "time": [f"Set Countdown Timer(Add, {clock(value)})"]}.get(kind, [])
        add([SYS], [our(f"part {zid}", "Exactly", 3)],
            [ours("done", "Add", 1), ours("board", "Set To", 1)] + gift, keep=False)
        if kind == "heal":
            add([SYS], [our(f"cure {zid}", "At least", secs(value))], [ours(f"cure {zid}", "Set To", 0)])
            add([SYS], [our(f"part {zid}", "Exactly", 3)], [ours(f"cure {zid}", "Add", 1)])

    # 나간 사람: 들고 있던 부품을 돌려놓고 자리를 비운다.
    add([SYS], ["Always()"], [put("beat", "Subtract", 1, p) for p in people] + [ours("alive", "Set To", 0)])
    for p in people:
        gone = [my("beat", "Exactly", 0, p), my("state", "At least", 1, p)]
        for z in zones:
            add([SYS], gone + [my(f"carry {z['id']}", "Exactly", 1, p)],
                [put(f"carry {z['id']}", "Set To", 0, p)] + drop(z))
        add([SYS], gone, [put("state", "Set To", 0, p), f'Remove Unit("{p}", "Men")'])
        add([SYS], [my("state", "At least", ALIVE, p), my("state", "At most", FRESH, p)], [ours("alive", "Add", 1)])

    # 마지막 방어. 판정을 먼저 두어, 시계를 새로 건 바퀴에 끝나지 않게 한다.
    over = lambda phase: [ours("phase", "Set To", phase)]
    final = our("phase", "Exactly", LAST)
    add([SYS], [final, "Countdown Timer(Exactly, 0)", f'Command("{CREW}", "{ship}", At least, 1)'], over(WON))
    add([SYS], [final, f'Command("{CREW}", "{ship}", Exactly, 0)'], over(NO_SHIP))
    for phase in (HUNT, LAST):
        add([SYS], [our("phase", "Exactly", phase), our("alive", "Exactly", 0)], over(NO_PARTY))
    add([SYS], [hunting, our("done", "At least", parts)],
        over(LAST) + [f"Set Countdown Timer(Set To, {clock(game['final']['seconds'])})",
                      f'Set Invincibility("{CREW}", "{ship}", "Anywhere", disable)', f'Remove Unit("{SYS}", "Men")'])
    add([SYS], [hunting, "Countdown Timer(Exactly, 0)"], over(NO_TIME))
    for w in game["final"]["waves"]:
        foe, gate = cast[w["foe"]][0]["name"], f"gate {w['gate']}"
        for h in crowd:
            count = max(1, round(w["count"] * game["final"]["crowd"][h - 1]))
            add([SYS], [final, our("heads", "Exactly", h), f"Countdown Timer(At most, {clock(w['left'])})"],
                [f'Create Unit("{SYS}", "{foe}", {count}, "{gate}")',
                 f'Order("{SYS}", "{foe}", "{gate}", "home", attack)'], keep=False)
    for gate in game["final"]["gates"]:
        add([SYS], [final, beat], [f'Order("{SYS}", "Men", "gate {gate}", "home", attack)'])
    add([SYS], [our("phase", "At least", WON)], [ours("end", "Add", 1)])

    # 순위표 제목에 부품 수와 남은 부활을 적는다. 바뀔 때만 다시 쓴다.
    top = game["lives"][game["players"] - 1] + sum(z["reward"]["value"] for z in zones if z["reward"]["kind"] == "lives")
    for lives in range(max([top] + game["lives"]) + 1):
        for n in range(parts + 1):
            title = esc(fill(theme["board"], done=n, lives=lives, **base))
            add([SYS], [our("board", "Exactly", 1), our("lives", "Exactly", lives), our("done", "Exactly", n)],
                [f'Leader Board Kills("{title}", "Any unit")', ours("board", "Set To", 0)])
    extra = named(extra, slot, spare(game, slot, taken))
    return scmap.TRIGGER_SEP.join(out + ([extra.strip()] if extra.strip() else []) + scmap.hyper_triggers(SYS))


def briefing(game: dict, theme: dict) -> str:
    base = common(game, theme)
    left = ", ".join(theme["zones"][z["id"]]["name"] for z in game["zones"])
    who = 'Briefing("All players"){\n'
    body = [f'\tShow Portrait("{game["bodies"][0]["unit"]}", 0);\n']
    for line in theme["briefing"]:
        line = fill(line, **base)
        ms = 3000 + 90 * len(line)          # 글자 수만큼 읽을 시간을 준다
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    goal = esc(fill(theme["goal"], left=left, **base))
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + "".join(body) + "}"])


# --- 배치 ---

def lab_site(build_on, x: int, y: int, left: bool) -> tuple[int, int]:
    """연구 건물 3x2 와 그 안쪽 발전기 2x2 가 함께 들어갈 가장 가까운 자리(건물 가운데 픽셀)."""
    for dy, dx in sorted(itertools.product(range(-3, 4), range(-3, 4)), key=lambda d: abs(d[0]) + abs(d[1])):
        if terrain.flat(build_on, x + dx - 1 - (0 if left else 2), y + dy - 1, 5, 2):
            return (x + dx) * 32 + 16, (y + dy) * 32
    raise ValueError(f"({x},{y}) 둘레에 강화 건물을 놓을 땅이 없습니다")


def layout(game: dict, cli) -> dict:
    """로케이션 상자와 놓을 것의 자리(픽셀). 진영과 보스 자리는 실제로 걸을 수 있는 곳으로 맞춘다."""
    size, (sx, sy) = game["size"], game["ship"]["at"]
    grid = scmap.walk_grid(cli, game["tileset"], 0, 0, size, size)
    build_on = terrain.build_grid(cli, game["tileset"], size)
    centre = lambda t: (int(t[0] * 32 + 16), int(t[1] * 32 + 16))

    def box(at, wide, high=None):
        x, y = centre(at)
        w, h = wide * 16, (high or wide) * 16
        return tuple(int(v) for v in (max(0, x - w), max(0, y - h), min(size * 32, x + w), min(size * 32, y + h)))

    units = []                                  # (유닛, x, y, 주인, 무적)
    units.append((game["ship"]["unit"], sx * 32 + 16, (sy - 3) * 32, SHIP, True))
    solid = [(sx * 32 - 60, (sy - 3) * 32 - 48, sx * 32 + 92, (sy - 3) * 32 + 48)]
    for p, (dx, dy) in enumerate([(-8, -4), (8, -4), (-9, 3), (9, 3)][:game["players"]], 1):
        x, y = lab_site(build_on, sx + dx, sy + dy, dx < 0)
        units.append((game["forge"]["unit"], x, y, p, True))
        solid.append((x - 48, y - 32, x + 48, y + 32))
        if game["forge"]["power"]:
            units.append((game["forge"]["power"], x + (64 + 16) * (1 if dx < 0 else -1), y, p, True))
            solid.append((x - 112, y - 32, x + 112, y + 32))
    boxes = {"home": box((sx, sy + .5), 11, 8), "start": box((sx, sy + 1.5), 5, 3), "yard": box((sx, sy), 26, 22)}
    paid = game["bodies"][1:]
    for i, body in enumerate(paid):
        px = sx + round((i - (len(paid) - 1) / 2) * 4.5)
        boxes[f"pad {body['id']}"] = box((px, sy + 6), 3, 2)
        units.append((body["pad"], px * 32 + 16, (sy + 6) * 32 + 16, 12, False))
        units.append((body["unit"], px * 32 + 16, (sy + 8) * 32 + 16, 12, True))
    blocks, walls = [], {}
    for z in game["zones"]:
        if "wall" in z:
            line = terrain.wall_line(grid, build_on, z["wall"]["at"])
            walls[z["id"]] = [(x * 32 + 32, y * 32 + 32) for x, y in line]
            blocks += [(x - 24, y - 24, x + 24, y + 24) for x, y in walls[z["id"]]]
            boxes[f"wall {z['id']}"] = (min(x for x, _ in line) * 32, min(y for _, y in line) * 32 - 32,
                                        max(x for x, _ in line) * 32 + 64, max(y for _, y in line) * 32 + 96)
    start = centre((sx, sy + 1))
    area = terrain.reach_map(grid, start, solid)
    for n, z in enumerate(game["zones"]):
        zid, taken = z["id"], []
        for i, spot in enumerate(z["camps"], 1):
            spot = terrain.settle(area, spot, 4, away=[(t, 6) for t in taken])
            taken.append(spot)
            boxes[f"camp {zid} {i}"] = box(spot, 5)
            boxes[f"camp {zid} {i} near"] = box(spot, 13)
        lair = terrain.settle(area, z["lair"], 3, away=[(t, 6) for t in taken])
        boxes[f"lair {zid}"] = box(lair, 3)
        far = max(z["radius"] + 1, *(max(abs(q[0] - z["at"][0]), abs(q[1] - z["at"][1])) + 3 for q in taken + [lair]))
        boxes[f"zone {zid}"] = box(z["at"], 2 * far)
        boxes[f"slot {zid}"] = box((sx - len(game["zones"]) + .5 + 2 * n, sy - 6), 1)
        if zid in walls:
            units += [(z["wall"]["unit"], x, y, FOE, False) for x, y in walls[zid]]
    for gate, spot in game["final"]["gates"].items():
        boxes[f"gate {gate}"] = box(terrain.settle(area, spot, 5), 6)
    return {"grid": grid, "area": area, "boxes": boxes, "units": units, "walls": walls, "start": start,
            "solid": solid, "blocks": blocks}


def verify_layout(game: dict, plan: dict) -> None:
    """벽이 길을 정말 막는지, 벽이 없어지면 모두 이어지는지 본다."""
    shut = terrain.reach_map(plan["grid"], plan["start"], plan["solid"] + plan["blocks"])
    mid = lambda b: ((b[0] + b[2]) // 16, (b[1] + b[3]) // 16)
    for z in game["zones"]:
        for key in [f"lair {z['id']}"] + [f"camp {z['id']} {i}" for i in range(1, len(z["camps"]) + 1)]:
            spot = mid(plan["boxes"][key])
            if spot not in plan["area"]:
                raise ValueError(f"{key} 에 걸어갈 수 없습니다")
            if (spot in shut) == ("wall" in z):
                raise ValueError(f"구역 {z['id']}: 벽이 " + ("길을 막지 못합니다" if "wall" in z else "없는데 막혔습니다"))
    for key in [f"pad {b['id']}" for b in game["bodies"][1:]] + ["start"]:
        if mid(plan["boxes"][key]) not in shut:
            raise ValueError(f"{key} 에 걸어갈 수 없습니다")


# --- CHK ---

def patch(cli, game: dict, cast: dict, damage: dict) -> None:
    """생산·기술·업그레이드를 모두 막고 쓰는 것만 연다. 무기 피해도 적는다.

    CLI 에 기본값 표와 무기 피해를 정하는 명령이 없어 CHK 를 한 번에 고친다.
    """
    chk, packed = cli.path + ".chk", cli.path + ".fix.scx"
    try:
        cli.run("chk", cli.path, chk)
        with open(chk, "rb") as f:
            raw = bytearray(f.read())
        at, where = 0, {}
        while at + 8 <= len(raw):
            size = struct.unpack_from("<I", raw, at + 4)[0]
            where[bytes(raw[at:at + 4])] = (at + 8, size)
            at += 8 + size
        pos, _ = where[b"PUNI"]
        raw[pos:pos + 2964] = bytes(2964)
        raw[pos + 2964:pos + 2964 + 2736] = b"\1" * 2736
        pos, _ = where[b"PTEx"]
        raw[pos:pos + 1144] = bytes(1144)
        raw[pos + 1144:pos + 1144 + 528] = b"\1" * 528
        pos, _ = where[b"PUPx"]
        raw[pos:pos + 1586] = bytes(1586)
        raw[pos + 1586:pos + 1586 + 732] = b"\1" * 732
        for up, spec in upgrades(game, cast).items():
            for p in range(game["players"]):
                raw[pos + p * 61 + up] = START_LEVEL + spec["levels"]
                raw[pos + 732 + p * 61 + up] = START_LEVEL
                raw[pos + 1586 + p * 61 + up] = 0
        pos = where[b"UNIx"][0] + 228 * 16
        for weapon, (amount, bonus) in damage.items():
            struct.pack_into("<H", raw, pos + 2 * weapon, amount)
            struct.pack_into("<H", raw, pos + 260 + 2 * weapon, bonus)
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, packed)
        os.replace(packed, cli.path)
    finally:
        for path in (chk, packed):
            if os.path.exists(path):
                os.unlink(path)


def set_units(cli, game: dict, theme: dict, cast: dict, stats: dict) -> None:
    label, rows, damage = names(game, theme), by_name(stats), {}

    def unit(name, shown=None, **spec):
        row = rows[name]
        value = {k: spec.get(k, row[k]) for k in ("hp", "shields", "armor")}
        args = [x for k, v in value.items() for x in (f"--{k}", str(v))]
        cli.edit("unitdef", "set", cli.path, str(row["id"]), "--default", "off", *args,
                 "--minerals", "0", "--gas", "0", "--build-time", "1", *(["--name", shown] if shown else []))

    for role, spec in roles(game).items():
        gun = cast[role][1]
        # 3단계에서 시작하므로 몸의 피해에서 그만큼을 빼 두면 시작 피해가 적은 값이 된다
        less = START_LEVEL * spec["bonus"] if "bonus" in spec else 0
        damage[gun["ground_weapon"]] = (max(0, spec["damage"] - less), spec.get("bonus", 0))
        # 실드가 없는 유닛으로 바꾸면 그만큼을 체력에 얹는다
        shields = spec.get("shields", 0)
        bare = shields if not rows[spec["unit"]]["shields"] else 0
        unit(spec["unit"], label[role], hp=spec["hp"] + bare, shields=shields - bare, armor=spec["armor"])
    unit(game["ship"]["unit"], theme["names"]["ship"], hp=game["ship"]["hp"], armor=game["ship"]["armor"])
    unit(game["forge"]["unit"], theme["names"]["forge"])
    if game["forge"]["power"]:
        unit(game["forge"]["power"], theme["names"]["power"])
    for z in game["zones"]:
        text = theme["zones"][z["id"]]
        unit(z["part"], text["part"])
        if "wall" in z:
            unit(z["wall"]["unit"], text["wall"], hp=z["wall"]["hp"], armor=z["wall"]["armor"])
    for body in game["bodies"][1:]:
        shown = fill(theme["pads"], name=label[body["id"]], price=body["price"])
        cli.edit("unitdef", "set", cli.path, str(rows[body["pad"]]["id"]), "--name", shown)
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    for up, spec in upgrades(game, cast).items():
        # 3단계에서 시작해도 첫 값이 price 가 되도록 앞의 세 번 치를 뺀다
        cli.edit("upgrade", "set", cli.path, str(up), "--default-costs", "off",
                 "--minerals", str(spec["price"] - START_LEVEL * spec["step"]),
                 "--mineral-factor", str(spec["step"]), "--gas", "0", "--gas-factor", "0",
                 "--time", str(spec["seconds"]), "--time-factor", "0")
    patch(cli, game, cast, damage)


# --- 조립 ---

def adapt(game: dict, cast: dict) -> None:
    """몸의 계열에 맞는 연구 건물을 고른다. 프로토스 건물은 발전기가 있어야 돌아간다."""
    lab = LABS[cast[game["bodies"][0]["id"]][1]["ground_dmg_upgrade"]]
    game["forge"] = {"unit": lab, "power": game["forge"]["power"] if lab.startswith("Protoss") else None}


def build(out: str, game: dict, theme: dict, stats: dict, extra_triggers: str = "",
          extra_objects: dict | None = None) -> dict:
    game, extra = copy.deepcopy(game), extra_objects or {}
    cast = check(game, stats)
    adapt(game, cast)
    missing = [z["id"] for z in game["zones"] if z["id"] not in theme["zones"]]
    if missing:
        raise ValueError(f"테마의 zones 에 글이 없는 구역입니다: {', '.join(missing)}")
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    tmp = out + ".part.scx"
    try:
        size, n = game["size"], game["players"]
        cli = scmap.new_map(tmp, size, size, game["tileset"], terrain=terrain.BASE, melee=False)
        terrain.draw(cli, game)
        plan = layout(game, cli)
        verify_layout(game, plan)
        sx, sy = game["ship"]["at"]
        busy = [(sx - 13, sy - 9, sx + 14, sy + 11)]
        busy += [(b[0] // 32 - 1, b[1] // 32, b[2] // 32 + 1, b[3] // 32) for k, b in plan["boxes"].items()
                 if k.startswith("wall")]
        terrain.decorate(cli, game, busy, want=700)
        cli.set_map_name(fill(theme["title"], **common(game, theme)),
                         fill(theme["description"], **common(game, theme)).replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [SHIP, FOE], "protoss" if game["forge"]["power"] else "terran", "zerg")
        cli.edit("player", "set", tmp, str(SHIP), "--race", "terran", "--slot", "computer", "--force", "1")
        for force, key in ((1, "people"), (2, "foes")):
            cli.edit("force", "set", tmp, str(force), "--name", theme["forces"][key], "--random-allies", "off")
        set_units(cli, game, theme, cast, stats)
        more = [(u["unit"], int(u["at"][0] * 32 + 16), int(u["at"][1] * 32 + 16), u.get("owner", 12), u.get("invincible", False))
                for u in extra.get("units", [])]
        rows = by_name(stats)
        begin = [("Start Location", sx * 32 + 16, (sy + 1) * 32 + 16, p, False) for p in [*range(1, n + 1), SHIP, FOE]]
        rooms = [(key, b) for key, b in plan["boxes"].items()]
        rooms += [(row["name"], [int(v * 32) for v in row["box"]]) for row in extra.get("locations", [])]
        # 숫자 여섯 칸은 체력·실드·마나 %, 자원, 격납고, 상태다. 상태 16 은 무적이다
        terrain.paste(cli, [f"unit {x} {y} {rows[name]['id']} {owner - 1} 100 100 100 0 0 {16 if safe else 0} -1 nydus"
                            for name, x, y, owner, safe in begin + plan["units"] + more]
                      + [f"location {b[0]} {b[1]} {b[2]} {b[3]} 0 {key}" for key, b in rooms])
        taken = [u["unit"] for u in extra.get("units", [])]
        slot = slots(game, taken)
        cli.apply_triggers(triggers(game, theme, cast, slot, extra_triggers, taken))
        cli.apply_briefing(briefing(game, theme))
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return {"slots": slot, "plan": plan, "cast": cast}


def swap_units(game: dict, pairs: list[str]) -> dict:
    """--unit 역할=유닛. 체력·피해·값은 그 역할의 것을 이어받는다. 한국어 이름도 된다."""
    game, known = copy.deepcopy(game), data("units.json")
    korean = {v[0]: k for k, v in known.items()}
    table = roles(game)
    for pair in pairs:
        role, sep, name = (s.strip() for s in pair.partition("="))
        if not sep or role not in table:
            raise ValueError(f"--unit 은 역할=유닛 꼴입니다. 역할: {', '.join(table)}")
        table[role]["unit"] = korean.get(name, name)
    return game


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--theme", help="보이는 글 파일 (기본 data/theme.json)")
    ap.add_argument("--game", help="구역·적·몸·수치 파일 (기본 data/game.json)")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛")
    ap.add_argument("--players", type=int, help="사람 자리 수 (1~4)")
    ap.add_argument("--minutes", type=float, help="혼자일 때 부품을 모으는 시간(실제 분). 여럿일 때는 같은 비율로 바뀐다")
    ap.add_argument("--extra-triggers", help="레시피 트리거 뒤에 붙일 트리거 글 파일")
    ap.add_argument("--extra-objects", help="더할 로케이션과 유닛 (NOTES.md 의 '더 얹을 때')")
    ap.add_argument("--show-names", action="store_true", help="추가 트리거에서 쓸 값·로케이션 이름을 보인다")
    args = ap.parse_args(argv)
    try:
        game = load_json(args.game) if args.game else data("game.json")
        theme = load_json(args.theme) if args.theme else data("theme.json")
        if args.players:
            game["players"] = args.players
        if args.minutes:
            game["time_limit"] = [round(args.minutes * 60 * t / game["time_limit"][0]) for t in game["time_limit"]]
        game = swap_units(game, args.unit)
        extra = ""
        if args.extra_triggers:
            with open(args.extra_triggers, encoding="utf-8") as f:
                extra = f.read()
        things = load_json(args.extra_objects) if args.extra_objects else {}
        if args.show_names:
            taken = [u["unit"] for u in things.get("units", [])]
            table = slots(game, taken)
            for key, unit in table.items():
                print(f"{key:<20} {unit}")
            print("빈 칸:", ", ".join(spare(game, table, taken)))
            return 0
        if not args.out:
            ap.error("만들 맵 경로가 필요합니다")
        build(args.out, game, theme, unit_stats(), extra, things)
    except (ValueError, KeyError, CliError) as e:
        print(f"실패: {e}", file=sys.stderr)
        return 1
    print(f"만들었습니다: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
