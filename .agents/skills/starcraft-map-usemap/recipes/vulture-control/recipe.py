#!/usr/bin/env python3
"""거리를 벌리며 쏘는 단계별 컨트롤 맵을 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py out.scx
    python3 recipe.py out.scx --unit shooter="Terran Marine" --theme my-theme.json
    python3 recipe.py --check-balance --unit heavy="Protoss Archon"
    python3 recipe.py out.scx --extra-triggers examples/bonus.txt

유닛·수·능력치는 data/course.json, 보이는 글은 data/theme.json 에 있다.
설계 까닭과 옵션 표는 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import balance  # noqa: E402
import scmap  # noqa: E402
from scmap import CliError  # noqa: E402

SYSTEM = "Player 8"          # 적을 부리고 단계를 넘기는 컴퓨터
SIZE = 64
ARENA = (5, 4, 54, 40)       # 타일 x, y, 너비, 높이
CORNER = 6                   # 구석을 깎는 깊이. 구석에 몰려 갇히지 않게 한다
PILLARS = [(20, 15), (43, 15), (20, 32), (43, 32)]   # 마름모 기둥의 가운데
PILLAR_ROWS = (1, 2, 3, 2, 1)                        # 줄마다 가운데에서 뻗는 칸 수
CENTRE, RING = (32, 23), (9, 7)                      # 가운데 원의 중심과 반지름
START = (27, 34, 10, 5)
SPAWNS = {"north": (26, 6, 12, 6), "west": (7, 16, 8, 13), "east": (49, 16, 8, 13)}
BAYS = [(3 + 15 * i, 48, 13, 11) for i in range(4)]
CHASE = (0, 0, 2, 2)         # 쫓을 사람을 따라다니는 로케이션. 처음 자리는 뜻이 없다

# 단계 안의 박자. 한 바퀴에 하나씩 오른다. prep_cycles 다음이 SPAWN 이다.
RESET, READY = 1, 2
SETTLE = 2                   # 적을 만든 뒤 세기 시작할 때까지 두는 바퀴 수
WON, LOST = 200, 201
SW_CLEARED, SW_RETRY = 1, 2            # 7번부터는 비어 있다. 얹는 트리거가 쓴다
SLOTS = ("phase", "stage", "retry", "clock")
FREE = ("free1", "free2", "free3", "free4")
SW_PICK = {2: (3,), 3: (4,), 4: (5, 6)}   # 뒤 사람이 표적을 가져갈 확률을 가른다

# 공격 강화 번호 -> 그것을 연구하는 건물
LABS = {8: "Terran Armory", 7: "Terran Engineering Bay"}
FACILITY = "Terran Science Facility"      # 둘째 단계부터 필요하다
SHOP = "Terran Machine Shop"              # 속도 강화. 공장 없이 혼자 놓아도 연구한다
THRUSTERS = 17


# --- 자료 ---

def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return json.loads(proc.stdout)


def resolve(course: dict, stats: dict) -> dict[str, int]:
    """역할마다 유닛 번호를 찾고, 놀이가 깨지는 유닛을 막는다."""
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    ids: dict[str, int] = {}
    for role, spec in course["roles"].items():
        name = spec["unit"]
        if name not in by_name:
            raise ValueError(f"{role}: 모르는 유닛입니다: {name} (splash-cli unit types 참고)")
        uid = by_name[name]
        row, gun = stats[str(uid)], balance.weapon(stats, uid)
        why = None
        if name in scmap.CRASHING_UNITS or row["invincible"]:
            why = "포탑·소모품 같은 더미 유닛입니다"
        elif row["flyer"]:
            why = "공중 유닛입니다. 지형이 뜻을 잃고 지상 무기로 못 잡는 짝이 생깁니다"
        elif row["speed"] == 0 or name.endswith("(Siege Mode)"):
            why = "움직이지 못합니다"
        elif row["permanent_cloak"] or balance.name_is_cloaked(name):
            why = "늘 숨어 있는데 이 맵에는 탐지 수단이 없습니다"
        elif name == "Zerg Lurker":
            why = "버로우하지 않으면 공격하지 못합니다"
        elif gun is None:
            why = "지상을 때리는 무기가 없습니다"
        elif role == "player" and gun["ground_dmg_upgrade"] not in LABS:
            why = "정비소에서 강화할 수 있는 테란 보병·차량 무기가 아닙니다"
        elif role == "player" and row["armor_upgrade"] not in (0, 1):
            why = "방업을 올릴 건물이 정비소에 없습니다"
        elif role == "player" and name == "Infested Terran":
            why = "한 번 공격하면 사라집니다"
        if why:
            raise ValueError(f"{role}: {name} 은 쓸 수 없습니다 — {why}")
        if uid in ids.values():
            other = next(r for r, i in ids.items() if i == uid)
            raise ValueError(f"{role} 과 {other} 이 같은 유닛({name})입니다. "
                             "능력치와 이름이 유닛 종류마다 하나라 나눌 수 없습니다")
        ids[role] = uid
    return ids


def check_course(course: dict, theme: dict) -> None:
    if not 1 <= course["players"] <= 4:
        raise ValueError("players 는 1~4 입니다 (정비소가 네 칸입니다)")
    for stage in course["stages"]:
        if stage["id"] not in theme["stages"]:
            raise ValueError(f"테마에 단계 글이 없습니다: {stage['id']}")
        late = stage.get("late")
        if late and not (late["every"] >= 1 and late["foes"]):
            raise ValueError(f"단계 {stage['id']}: late 에는 every(1 이상)와 foes 가 있어야 합니다")
        for foe in stage["foes"] + (late["foes"] if late else []):
            if foe["role"] not in course["roles"] or foe["role"] == "player":
                raise ValueError(f"단계 {stage['id']}: 모르는 적 역할 {foe['role']}")
            if foe["at"] not in SPAWNS:
                raise ValueError(f"단계 {stage['id']}: 모르는 자리 {foe['at']}")


# --- 글 ---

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


def has_speed(course: dict) -> bool:
    return course["roles"]["player"]["unit"] in balance.SPEED_UNITS


def values(course: dict, theme: dict) -> dict:
    """모든 글에서 쓸 수 있는 자리표."""
    return {"upgrades": theme["upgrades"]["with_speed" if has_speed(course) else "plain"],
            "reward": course["reward"], "stages": len(course["stages"]),
            "players": course["players"]}


# --- 트리거 ---

def triggers(course: dict, theme: dict, slots: dict) -> str:
    people = [f"Player {i}" for i in range(1, course["players"] + 1)]
    me, roles = course["roles"]["player"]["unit"], course["roles"]
    spawn = course["prep_cycles"] + 1
    fight = spawn + SETTLE
    last = len(course["stages"])
    reward, fixed = course["reward"], values(course, theme)

    def var(name, how, n):
        return f'Deaths("{SYSTEM}", "{slots[name]}", {how}, {n})'

    def put(name, how, n):
        return f'Set Deaths("{SYSTEM}", "{slots[name]}", {how}, {n})'

    def say(text, **kw):
        return f'Display Text Message(Always Display, "{esc(text.format(**fixed, **kw))}")'

    at = lambda n: var("phase", "Exactly", n)
    out = []

    def arrive(when, foes):
        """사람마다 만드는 적과, 인원과 상관없이 한 번만 만드는 적(shared)."""
        made = []
        for owners, group in ((people, [f for f in foes if not f.get("shared")]),
                              ([SYSTEM], [f for f in foes if f.get("shared")])):
            if group:
                made.append(trig(owners, when, [
                    f'Create Unit("{SYSTEM}", "{roles[f["role"]]["unit"]}", '
                    f'{f["count"]}, "{f["at"]}")' for f in group]))
        return made

    # 처음 한 번
    for p in people:
        out.append(trig([p], ["Always()"],
                        [f'Set Alliance Status("{q}", Allied Victory)' for q in people if q != p]
                        + [f'Set Mission Objectives("{esc(theme["objectives"].format(**fixed))}")',
                           say(theme["intro"])], keep=False))

    # 사람 쪽. 실제로 들어온 사람의 트리거만 돌므로 빈자리는 따로 치우지 않아도 된다.
    out.append(trig(people, [at(RESET), f'Command("Current Player", "{me}", Exactly, 0)'],
                    [f'Create Unit("Current Player", "{me}", 1, "start")']))
    out.append(trig(people, [at(RESET), f'Switch("Switch {SW_CLEARED}", set)'],
                    [f'Set Resources("Current Player", Add, {reward}, ore)',
                     say(theme["cleared"])]))
    for left in range(course["retries"]):
        out.append(trig(people, [at(RESET), f'Switch("Switch {SW_RETRY}", set)',
                                 var("retry", "Exactly", left)],
                        [say(theme["retry"], left=left)]))
    out.append(trig(people, [at(READY)],
                    [f'Move Unit("Current Player", "{me}", All, "arena", "start")',
                     f'Modify Unit Hit Points("Current Player", "{me}", 100, 0, "arena")',
                     f'Modify Unit Shield Points("Current Player", "{me}", 100, 0, "arena")',
                     'Center View("start")']))
    for n, stage in enumerate(course["stages"], 1):
        text = theme["stages"][stage["id"]]
        out.append(trig(people, [at(READY + 1), var("stage", "Exactly", n)],
                        [say(theme["stage_line"], number=n, **text)]))
        here = var("stage", "Exactly", n)
        out += arrive([at(spawn), here], stage["foes"])
        if stage.get("late"):
            tick = [at(fight), here, var("clock", "Exactly", stage["late"]["every"])]
            out.append(trig(people, tick, [say(theme["late"])]))
            out += arrive(tick, stage["late"]["foes"])

    # 표적 고르기. 뒤 사람이 앞사람의 명령을 덮으므로 스위치로 확률을 나눈다.
    for i, p in enumerate(people, 1):
        out.append(trig([p], [at(fight), f'Command("Current Player", "{me}", At least, 1)']
                        + [f'Switch("Switch {s}", set)' for s in SW_PICK.get(i, ())],
                        [f'Move Location("Current Player", "{me}", "arena", "chase")',
                         f'Order("{SYSTEM}", "Any unit", "arena", "chase", attack)']))
    out.append(trig(people, [at(WON)], [say(theme["victory"]), "Victory()"], keep=False))
    out.append(trig(people, [at(LOST)], [say(theme["failed"]), "Defeat()"], keep=False))

    # 진행 쪽. 사람 트리거가 모두 돈 다음에 돌아서, 박자마다 사람이 한 번씩 본다.
    sys_ = [SYSTEM]
    out.append(trig(sys_, ["Always()"],
                    [f'Set Switch("Switch {s}", randomize)'
                     for group in SW_PICK.values() for s in group]))
    out.append(trig(sys_, [at(READY)],
                    [f'Set Switch("Switch {s}", clear)' for s in (SW_CLEARED, SW_RETRY)]
                    + [put("clock", "Set To", 0)]))
    # 증원 시계. 증원을 부른 바퀴에 0 으로 돌리고 싸우는 동안 하나씩 올린다.
    for n, stage in enumerate(course["stages"], 1):
        if stage.get("late"):
            out.append(trig(sys_, [var("stage", "Exactly", n),
                                   var("clock", "At least", stage["late"]["every"])],
                            [put("clock", "Set To", 0)]))
    out.append(trig(sys_, [at(fight)], [put("clock", "Add", 1)]))
    # 박자는 판정보다 먼저 올린다. 판정이 RESET 을 적은 바퀴에 곧바로 READY 로 넘어가면
    # 사람 트리거가 RESET 을 한 번도 못 보기 때문이다.
    out.append(trig(sys_, [var("phase", "At least", READY), var("phase", "At most", fight - 1)],
                    [put("phase", "Add", 1)]))
    out.append(trig(sys_, [at(RESET)], [put("phase", "Set To", READY)]))
    empty = f'Command("{SYSTEM}", "Any unit", Exactly, 0)'
    out.append(trig(sys_, [at(fight), empty, var("stage", "Exactly", last)],
                    [put("phase", "Set To", WON)]))
    out.append(trig(sys_, [at(fight), empty],
                    [put("stage", "Add", 1), put("phase", "Set To", RESET),
                     f'Set Switch("Switch {SW_CLEARED}", set)']))
    # 단계를 깨면서 함께 죽은 것은 위에서 이미 통과로 넘어갔다.
    wiped = [at(fight)] + [f'Command("{p}", "{me}", Exactly, 0)' for p in people]
    out.append(trig(sys_, wiped + [var("retry", "Exactly", 0)],
                    [put("phase", "Set To", LOST)]))
    out.append(trig(sys_, wiped,
                    [f'Remove Unit("{SYSTEM}", "Any unit")', put("retry", "Subtract", 1),
                     put("phase", "Set To", RESET), f'Set Switch("Switch {SW_RETRY}", set)']))
    out.append(trig(sys_, ["Elapsed Time(At least, 3)"],
                    [put("retry", "Set To", course["retries"]), put("stage", "Set To", 1),
                     put("phase", "Set To", RESET)], keep=False))
    return scmap.TRIGGER_SEP.join(out)


def fill_extra(text: str, course: dict, slots: dict) -> str:
    """얹는 트리거 글의 {{이름}} 을 이 맵의 실제 값으로 바꾼다. 이름은 NOTES 에 있다."""
    spawn = course["prep_cycles"] + 1
    known = dict(slots, system=SYSTEM, RESET=RESET, READY=READY, SPAWN=spawn,
                 FIGHT=spawn + SETTLE, WON=WON, LOST=LOST, CLEARED=f"Switch {SW_CLEARED}",
                 RETRY=f"Switch {SW_RETRY}", last_stage=len(course["stages"]),
                 people=",".join(f'"Player {i}"' for i in range(1, course["players"] + 1)))
    known.update({"unit:" + role: spec["unit"] for role, spec in course["roles"].items()})

    def swap(m):
        if m[1] not in known:
            if m[1] in FREE:
                raise ValueError(f"{m[0]} 로 쓸 빈 칸이 없습니다. 이 유닛 구성에서는 "
                                 f"{sum(k in known for k in FREE)}개만 남습니다. 스위치를 쓰세요")
            raise ValueError(f"얹는 트리거에 모르는 자리표가 있습니다: {m[0]}")
        return str(known[m[1]])

    return re.sub(r"\{\{([^{}]+)\}\}", swap, text)


def parse_extra(triggers=(), locations=(), units=()) -> dict:
    """명령줄 값을 build 가 받는 꼴로 바꾼다."""
    extra = {"triggers": [], "locations": [], "units": []}
    for path in triggers:
        with open(path, encoding="utf-8") as f:
            extra["triggers"].append(f.read().strip())
    for text in locations:
        m = re.fullmatch(r"(.+)=(\d+),(\d+),(\d+),(\d+)", text)
        if not m:
            raise ValueError(f"--extra-location 은 이름=x,y,너비,높이 (타일) 꼴입니다: {text}")
        extra["locations"].append((m[1], tuple(map(int, m.groups()[1:]))))
    for text in units:
        m = re.fullmatch(r"(.+)@(\d+),(\d+),(\d+)", text)
        if not m:
            raise ValueError(f"--extra-unit 은 유닛@x,y,주인번호 (타일) 꼴입니다: {text}")
        extra["units"].append((m[1], *map(int, m.groups()[1:])))
    return extra


def check_extra(extra: dict, stats: dict) -> None:
    names = {row["name"] for row in stats.values()}
    ours = {"arena", "start", "chase", *SPAWNS}
    for name, (x, y, w, h) in extra["locations"]:
        if name in ours:
            raise ValueError(f"레시피가 쓰는 로케이션 이름입니다: {name}")
        if w < 1 or h < 1 or x + w > SIZE or y + h > SIZE:
            raise ValueError(f"로케이션이 맵({SIZE}x{SIZE}) 밖으로 나갑니다: {name}")
    for unit, _, _, owner in extra["units"]:
        if unit not in names:
            raise ValueError(f"모르는 유닛입니다: {unit}")
        if owner == 8:
            raise ValueError("8번(적) 유닛은 미리 놓을 수 없습니다. 적이 0 이 되어야 단계가 "
                             "끝나므로 영영 못 깹니다. course.json 의 단계에 넣으세요")


def briefing(course: dict, theme: dict) -> str:
    who = 'Briefing("All players"){\n'
    goal = esc(theme["objectives"].format(**values(course, theme)))
    out = [f'{who}\tMission Objectives("{goal}");\n}}']
    body = [f'\tShow Portrait("{course["roles"]["player"]["unit"]}", 0);\n']
    for line in theme["briefing"]:
        # 글자 수만큼 읽을 시간을 준다. 글보다 조금 길게 쉬어 다음 글과 겹치지 않는다.
        line = line.format(**values(course, theme))
        ms = 3000 + 90 * len(line)
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    out.append(who + "".join(body) + "}")
    return scmap.TRIGGER_SEP.join(out)


# --- 조립 ---

def lay_terrain(cli, tileset: int) -> None:
    import random
    pal = scmap.Palette(cli, tileset, random.Random(0))
    scmap.cover_map(cli, pal, SIZE, SIZE)
    x, y, w, h = ARENA
    scmap.room(cli, pal, x, y, w, h)
    for i in range(CORNER):                     # 네 구석을 계단으로 깎는다
        cut = CORNER - i
        for row in (y + i, y + h - 1 - i):
            for col in (x, x + w - cut):
                pal.fill(cli, "wall", col, row, cut, 1)
    # 적이 나오는 곳과 시작 자리에서 가운데로 이어지는 길, 그리고 가운데 원
    cx, cy = CENTRE
    pal.fill(cli, "path", SPAWNS["west"][0], cy - 1, SPAWNS["east"][0] - SPAWNS["west"][0], 3)
    pal.fill(cli, "path", cx - 1, SPAWNS["north"][1], 3, START[1] - SPAWNS["north"][1])
    for scale, role in ((1, "path"), (.72, "floor"), (.3, "pad")):
        for dy in range(-RING[1], RING[1] + 1):
            inside = scale ** 2 - (dy / RING[1]) ** 2
            if inside >= 0:
                half = round(RING[0] * inside ** .5)
                pal.fill(cli, role, cx - half, cy + dy, 2 * half + 1, 1)
    for px, py in PILLARS:
        for role, grow in (("rim", 1), ("wall", 0)):
            rows = [(k - 2, half) for k, half in enumerate(PILLAR_ROWS)]
            if grow:
                rows = [(-3, 0)] + rows + [(3, 0)]
            for dy, half in rows:
                pal.fill(cli, role, px - half - grow, py + dy, 2 * (half + grow), 1)
    for x, y, w, h in (START, *SPAWNS.values()):   # 모서리를 한 칸씩 깎은 발판
        pal.fill(cli, "pad", x + 1, y, w - 2, h)
        pal.fill(cli, "pad", x, y + 1, w, h - 2)
    for box in BAYS:
        scmap.room(cli, pal, *box, role="path")


def lock_everything(cli) -> None:
    """업그레이드·기술·생산을 모두 막는다. 쓰는 것은 부른 쪽이 다시 연다.

    생산을 막아도 트리거의 Create Unit 은 된다. 사람 쪽 생산을 막아 두고 그 유닛을
    트리거로 만드는 유즈맵이 여럿이다.
    영웅은 기술을 연구하지 않아도 쓰지만 여기서 막으면 못 쓴다. 마인도 일부러 막는다.
    """
    for up in range(61):
        cli.edit("upgrade", "set", cli.path, str(up), "--max-level", "0", "--start-level", "0")
    for tech in range(44):
        cli.edit("tech", "set", cli.path, str(tech), "--available", "none",
                 "--researched", "none", "--uses-default", "none")
    for unit in range(228):
        cli.edit("unitdef", "set", cli.path, str(unit), "--buildable", "none",
                 "--uses-default", "none")


def top_level(course: dict) -> int:
    """올릴 수 있는 끝. 단계가 적어 다 살 수 없는 만큼은 열지 않는다."""
    return min(course["upgrade_max"], max(1, len(course["stages"]) - 1))


def open_upgrades(course: dict, ids: dict, stats: dict) -> dict[int, int]:
    """조종 유닛이 쓰는 업그레이드 번호 -> 최대 단계. 이것만 연다."""
    top = top_level(course)
    levels = {balance.weapon(stats, ids["player"])["ground_dmg_upgrade"]: top,
              stats[str(ids["player"])]["armor_upgrade"]: top}
    if has_speed(course):
        levels[THRUSTERS] = 1
    return levels


def tiles_to_px(box) -> list[str]:
    x, y, w, h = box
    return [str(v * 32) for v in (x, y, x + w, y + h)]


def build(out: str, course: dict, theme: dict, stats: dict, extra: dict | None = None) -> dict:
    check_course(course, theme)
    extra = extra or parse_extra()
    check_extra(extra, stats)
    ids = resolve(course, stats)
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    roles, n = course["roles"], course["players"]
    tmp = out + ".part.scx"
    try:
        cli = scmap.new_map(tmp, SIZE, SIZE, course["tileset"], melee=False)
        lock_everything(cli)                    # 맵이 작을 때 먼저 한다. 수백 번 쓰기 때문이다
        lay_terrain(cli, course["tileset"])
        cli.set_map_name(theme["title"], theme["description"].format(**values(course, theme)).replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [8], "terran", "zerg")
        for f, key in ((1, "players"), (2, "foes")):
            cli.edit("force", "set", tmp, str(f), "--name", theme["forces"][key])

        for name, box in (("arena", ARENA), ("start", START), ("chase", CHASE),
                          *SPAWNS.items(), *extra["locations"]):
            cli.edit("location", "add", tmp, *tiles_to_px(box), "--name", name)

        # 능력치. 하나라도 정한 유닛은 기본값이 꺼지므로 나머지 칸도 설치본 값으로 채운다.
        for role, spec in roles.items():
            args = []
            if spec["stats"]:
                row = dict(stats[str(ids[role])], **spec["stats"])
                for key, opt in (("hp", "--hp"), ("shields", "--shields"), ("armor", "--armor"),
                                 ("minerals", "--minerals"), ("gas", "--gas"),
                                 ("build_time", "--build-time")):
                    args += [opt, str(row[key])]
            if role in theme.get("unit_names", {}):
                args += ["--name", theme["unit_names"][role]]
            if args:
                cli.edit("unitdef", "set", tmp, str(ids[role]), *args)
        cli.edit("unitdef", "sync-weapons", tmp, cli.install)

        gun = balance.weapon(stats, ids["player"])
        for up, top in open_upgrades(course, ids, stats).items():
            cli.edit("upgrade", "set", tmp, str(up), "--default-costs", "off",
                     "--minerals", str(course["reward"]), "--mineral-factor", "0",
                     "--gas", "0", "--gas-factor", "0", "--time", "60", "--time-factor", "0",
                     "--max-level", str(top), "--start-level", "0")

        lab = LABS[gun["ground_dmg_upgrade"]]
        for p in range(1, n + 1):
            cli.place("Start Location", START[0] + 2 * p, START[1] + 2, owner=p)
        cli.place("Start Location", 32, 9, owner=8)
        first = len(cli.units())
        for p, (x, y, w, h) in enumerate(BAYS[:n], 1):
            # place() 는 지을 수 있는 가까운 자리로 옮긴다. 먼저 깐 건물 바닥에 둘째가 끌려가
            # 겹치므로 바닥만 깔고 자리는 그대로 쓴다.
            spots = [(lab, x + 3, y + 4)]
            if top_level(course) > 1:
                spots.append((FACILITY, x + 9, y + 4))
            if has_speed(course):
                spots.append((SHOP, x + 6, y + 8))
            for name, bx, by in spots:
                cli.stamp_footprint(name, bx, by)
                cli.place(name, bx, by, owner=p, check=False)
        for i in range(first, len(cli.units())):
            cli.edit("unit", "set", tmp, str(i), "--invincible", "on")
        scmap.reveal_rect(cli, n, *ARENA)

        for unit, x, y, owner in extra["units"]:
            cli.place(unit, x, y, owner=owner)

        # 죽은 수를 변수로 쓰는 칸은 이 맵에서 태어날 수 있는 유닛을 피해 고른다.
        made = {spec["unit"] for spec in roles.values()} | {lab, FACILITY, SHOP}
        made |= {unit for unit, *_ in extra["units"]}
        written = set(re.findall(r'"([^"]+)"', "\n".join(extra["triggers"])))
        made |= written & {row["name"] for row in stats.values()}
        pool = scmap.MapResources(in_play=made)
        slots = {key: pool.counter(key) for key in SLOTS}
        for key in FREE:                        # 유닛에 따라 남는 칸이 넷보다 적을 수 있다
            try:
                slots[key] = pool.counter(key)
            except CliError:
                break
        parts = [triggers(course, theme, slots)]
        parts += [fill_extra(text, course, slots) for text in extra["triggers"]]
        cli.apply_triggers(scmap.TRIGGER_SEP.join(parts))
        cli.apply_briefing(briefing(course, theme))
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return ids


def survey(course: dict, stats: dict, **kw) -> dict:
    centre = lambda b: ((b[0] + b[2] / 2) * 32, (b[1] + b[3] / 2) * 32)
    x, y, w, h = ARENA
    geo = (((x + 1) * 32, (y + 1) * 32, (x + w - 1) * 32, (y + h - 1) * 32),
           centre(START), {k: centre(b) for k, b in SPAWNS.items()})
    return balance.survey(stats, course, resolve(course, stats), geo, **kw)


def apply_units(course: dict, pairs: list[str]) -> dict:
    """--unit 역할=유닛. 바꾼 역할은 앞 유닛에 맞춘 능력치를 버리지 않고 이어받는다."""
    course = copy.deepcopy(course)
    for pair in pairs:
        role, sep, unit = pair.partition("=")
        if not sep or role not in course["roles"]:
            raise ValueError(f"--unit 은 역할=유닛 꼴입니다. 역할: {', '.join(course['roles'])}")
        course["roles"][role]["unit"] = unit.strip()
    return course


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛")
    ap.add_argument("--course", default=os.path.join(HERE, "data", "course.json"),
                    help="단계·수·능력치 파일")
    ap.add_argument("--theme", default=os.path.join(HERE, "data", "theme.json"),
                    help="보이는 글 파일")
    ap.add_argument("--players", type=int, help="사람 자리 수 (1~4)")
    ap.add_argument("--retries", type=int, help="재도전 횟수")
    ap.add_argument("--player-hp", type=int, help="조종 유닛 체력. 쉽게 하려면 올린다")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="파일",
                    help="레시피 트리거 뒤에 붙일 트리거 글. 여러 번 줄 수 있다")
    ap.add_argument("--extra-location", action="append", default=[], metavar="이름=x,y,너비,높이")
    ap.add_argument("--extra-unit", action="append", default=[], metavar="유닛@x,y,주인번호")
    ap.add_argument("--check-balance", action="store_true",
                    help="깰 수 있는지, 강화를 고르는 것이 결과를 바꾸는지 셈한다")
    ap.add_argument("--skill", default="보통", choices=list(balance.SKILLS),
                    help="--check-balance 에서 볼 솜씨")
    args = ap.parse_args(argv)
    if not args.out and not args.check_balance:
        ap.error("만들 맵이나 --check-balance 가 필요합니다")
    try:
        course = apply_units(load_json(args.course), args.unit)
        if args.players is not None:
            course["players"] = args.players
        if args.retries is not None:
            course["retries"] = args.retries
        stats = unit_stats()
        if args.player_hp is not None:
            role = course["roles"]["player"]
            row = stats[str(resolve(course, stats)["player"])]
            role["stats"] = dict({"shields": row["shields"], "armor": row["armor"]},
                                 **(role["stats"] or {}), hp=args.player_hp)
        extra = parse_extra(args.extra_triggers, args.extra_location, args.extra_unit)
        if args.check_balance:
            found = survey(course, stats, skill=args.skill)
            print(balance.table(found, course))
            for line in balance.problems(found) or ["걸리는 것 없음"]:
                print("→ " + line)
        if args.out:
            build(args.out, course, load_json(args.theme), stats, extra)
            print(f"만들었습니다: {args.out}")
            if args.unit and not args.check_balance:
                print("유닛을 바꿨습니다. --check-balance 로 깰 수 있는지 보세요.")
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
