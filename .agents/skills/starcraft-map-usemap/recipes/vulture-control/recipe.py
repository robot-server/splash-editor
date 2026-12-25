#!/usr/bin/env python3
"""거리를 벌리며 쏘는 단계별 컨트롤 맵을 설계 파일에서 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design my.json --check          # 품질만 잰다
    python3 recipe.py --design my.json out.scx          # 재고, 통과하면 만든다
    python3 recipe.py --design my.json out.scx --extra-triggers bonus.txt

여기 있는 것은 골격이다: 진행·재도전·보상 트리거와 품질 검사. 구도, 단계, 수치, 글은 모두 설계
파일에서 온다. 설계하는 순서는 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import json
import random
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import balance  # noqa: E402
import design as plan  # noqa: E402
import scmap  # noqa: E402
from scmap import CliError  # noqa: E402

SYSTEM = "Player 8"          # 적을 부리고 단계를 넘기는 컴퓨터
CHASE = (0, 0, 2, 2)         # 쫓을 사람을 따라다니는 로케이션. 처음 자리는 뜻이 없다
ORDER = """\
설계 파일을 --design 으로 주세요. 정해진 맵은 없습니다. 이 차례로 정합니다 (자세한 것은 NOTES.md).
  1. concept, dilemmas   어떤 상황이고 무엇을 고민하는가
  2. roles               조종 유닛(player)과 적의 종류, 능력치
  3. size, tileset, terrain, places, shops   구도, 길, 시작 자리와 적이 나오는 자리, 강화 건물
  4. stages              단계마다 무엇이 몇, 어디서, 오래 끌면 무엇이 더 오는가
  5. reward, upgrades, retries, players, prep_seconds   보상과 강화값, 재도전
  6. text                화면에 나오는 글 전부
examples/ 의 설계는 보고 배우는 것이지 고쳐 쓰는 바탕이 아닙니다."""

# 단계 안의 박자. 한 바퀴에 하나씩 오른다. 준비가 끝난 다음이 SPAWN 이다.
RESET, READY = 1, 2
SETTLE = 2                   # 적을 만든 뒤 세기 시작할 때까지 두는 바퀴 수
WON, LOST = 200, 201
SW_CLEARED, SW_RETRY = 1, 2            # 7번부터는 비어 있다. 얹는 트리거가 쓴다
SLOTS = ("phase", "stage", "retry", "clock")
FREE = ("free1", "free2", "free3", "free4")
SW_PICK = {2: (3,), 3: (4,), 4: (5, 6)}   # 뒤 사람이 표적을 가져갈 확률을 가른다

THRUSTERS = 17               # 속업
FEET = {"Terran Armory": (3, 2), "Terran Engineering Bay": (4, 3), plan.FACILITY: (4, 3),
        plan.SHOP: (2, 2)}   # 건물이 덮는 칸


# --- 자료 ---

def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return json.loads(proc.stdout)


def resolve(d: dict, stats: dict) -> dict[str, int]:
    """역할마다 유닛 번호를 찾고, 놀이가 깨지는 유닛을 막는다."""
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    ids: dict[str, int] = {}
    for role, spec in d["roles"].items():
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
        elif role == "player" and gun["ground_dmg_upgrade"] not in plan.LABS:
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


def values(d: dict) -> dict:
    """모든 글에서 쓸 수 있는 자리표."""
    return {"reward": d["reward"], "stages": len(d["stages"]), "players": d["players"],
            "retries": d["retries"]}


# --- 트리거 ---

def triggers(d: dict, slots: dict) -> str:
    people = [f"Player {i}" for i in range(1, d["players"] + 1)]
    me, roles = d["roles"]["player"]["unit"], d["roles"]
    spawn = d["prep_cycles"] + 1
    fight = spawn + SETTLE
    last = len(d["stages"])
    text, fixed = d["text"], values(d)
    starts = {s["start"] for s in d["stages"]}
    rewards = set(plan.rewards(d)[:-1])

    def var(name, how, n):
        return f'Deaths("{SYSTEM}", "{slots[name]}", {how}, {n})'

    def put(name, how, n):
        return f'Set Deaths("{SYSTEM}", "{slots[name]}", {how}, {n})'

    def say(line, **kw):
        return f'Display Text Message(Always Display, "{esc(line.format(**{**fixed, **kw}))}")'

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
                        + [f'Set Mission Objectives("{esc(text["objectives"].format(**fixed))}")',
                           say(text["intro"])], keep=False))

    # 사람 쪽. 실제로 들어온 사람의 트리거만 돌므로 빈자리는 따로 치우지 않아도 된다.
    for n, stage in enumerate(d["stages"], 1):
        here = [var("stage", "Exactly", n)]
        if n == 1 or len(starts) > 1:           # 시작 자리가 하나면 모든 단계가 함께 쓴다
            when = here if len(starts) > 1 else []
            begin = stage["start"]
            out.append(trig(people, [at(RESET), *when, f'Command("Current Player", "{me}", Exactly, 0)'],
                            [f'Create Unit("Current Player", "{me}", 1, "{begin}")']))
            out.append(trig(people, [at(READY), *when],
                            [f'Move Unit("Current Player", "{me}", All, "arena", "{begin}")',
                             f'Modify Unit Hit Points("Current Player", "{me}", 100, 0, "arena")',
                             f'Modify Unit Shield Points("Current Player", "{me}", 100, 0, "arena")',
                             f'Center View("{begin}")']))
        if n < last and (n == 1 or len(rewards) > 1):
            # 깬 바퀴에는 stage 가 벌써 다음 번호다.
            when = [var("stage", "Exactly", n + 1)] if len(rewards) > 1 else []
            out.append(trig(people, [at(RESET), *when, f'Switch("Switch {SW_CLEARED}", set)'],
                            [f'Set Resources("Current Player", Add, {stage["reward"]}, ore)',
                             say(text["cleared"], reward=stage["reward"])]))
    for left in range(d["retries"]):
        out.append(trig(people, [at(RESET), f'Switch("Switch {SW_RETRY}", set)',
                                 var("retry", "Exactly", left)],
                        [say(text["retry"], left=left)]))
    for n, stage in enumerate(d["stages"], 1):
        here = var("stage", "Exactly", n)
        out.append(trig(people, [at(READY + 1), here],
                        [say(text["stage_line"], number=n, title=stage["title"], tip=stage["tip"])]))
        out += arrive([at(spawn), here], stage["foes"])
        if stage.get("late"):
            tick = [at(fight), here, var("clock", "Exactly", stage["late"]["every"])]
            out.append(trig(people, tick, [say(text["late"])]))
            out += arrive(tick, stage["late"]["foes"])

    # 표적 고르기. 뒤 사람이 앞사람의 명령을 덮으므로 스위치로 확률을 나눈다.
    for i, p in enumerate(people, 1):
        out.append(trig([p], [at(fight), f'Command("Current Player", "{me}", At least, 1)']
                        + [f'Switch("Switch {s}", set)' for s in SW_PICK.get(i, ())],
                        [f'Move Location("Current Player", "{me}", "arena", "chase")',
                         f'Order("{SYSTEM}", "Any unit", "arena", "chase", attack)']))
    out.append(trig(people, [at(WON)], [say(text["victory"]), "Victory()"], keep=False))
    out.append(trig(people, [at(LOST)], [say(text["failed"]), "Defeat()"], keep=False))

    # 진행 쪽. 사람 트리거가 모두 돈 다음에 돌아서, 박자마다 사람이 한 번씩 본다.
    sys_ = [SYSTEM]
    out.append(trig(sys_, ["Always()"],
                    [f'Set Switch("Switch {s}", randomize)'
                     for group in SW_PICK.values() for s in group]))
    out.append(trig(sys_, [at(READY)],
                    [f'Set Switch("Switch {s}", clear)' for s in (SW_CLEARED, SW_RETRY)]
                    + [put("clock", "Set To", 0)]))
    # 증원 시계. 증원을 부른 바퀴에 0 으로 돌리고 싸우는 동안 하나씩 올린다.
    for n, stage in enumerate(d["stages"], 1):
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
                    [put("retry", "Set To", d["retries"]), put("stage", "Set To", 1),
                     put("phase", "Set To", RESET)], keep=False))
    return scmap.TRIGGER_SEP.join(out)


def fill_extra(text: str, d: dict, slots: dict) -> str:
    """얹는 트리거 글의 {{이름}} 을 이 맵의 실제 값으로 바꾼다. 이름은 NOTES 에 있다."""
    spawn = d["prep_cycles"] + 1
    known = dict(slots, system=SYSTEM, RESET=RESET, READY=READY, SPAWN=spawn,
                 FIGHT=spawn + SETTLE, WON=WON, LOST=LOST, CLEARED=f"Switch {SW_CLEARED}",
                 RETRY=f"Switch {SW_RETRY}", last_stage=len(d["stages"]),
                 people=",".join(f'"Player {i}"' for i in range(1, d["players"] + 1)))
    known.update({"unit:" + role: spec["unit"] for role, spec in d["roles"].items()})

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


def check_extra(extra: dict, d: dict, stats: dict) -> None:
    names = {row["name"] for row in stats.values()}
    (width, height), ours = d["size"], {"arena", "chase", *d["places"]}
    for name, (x, y, w, h) in extra["locations"]:
        if name in ours:
            raise ValueError(f"레시피가 쓰는 로케이션 이름입니다: {name}")
        if w < 1 or h < 1 or x + w > width or y + h > height:
            raise ValueError(f"로케이션이 맵({width}x{height}) 밖으로 나갑니다: {name}")
    for unit, _, _, owner in extra["units"]:
        if unit not in names:
            raise ValueError(f"모르는 유닛입니다: {unit}")
        if owner == 8:
            raise ValueError("8번(적) 유닛은 미리 놓을 수 없습니다. 적이 0 이 되어야 단계가 "
                             "끝나므로 영영 못 깹니다. 설계의 단계에 넣으세요")


def briefing(d: dict) -> str:
    who = 'Briefing("All players"){\n'
    goal = esc(d["text"]["objectives"].format(**values(d)))
    out = [f'{who}\tMission Objectives("{goal}");\n}}']
    body = [f'\tShow Portrait("{d["roles"]["player"]["unit"]}", 0);\n']
    for line in d["text"]["briefing"]:
        # 글자 수만큼 읽을 시간을 준다. 글보다 조금 길게 쉬어 다음 글과 겹치지 않는다.
        line = line.format(**values(d))
        ms = 3000 + 90 * len(line)
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    out.append(who + "".join(body) + "}")
    return scmap.TRIGGER_SEP.join(out)


# --- 조립 ---

def lay_terrain(cli, d: dict, grid) -> None:
    pal = scmap.Palette(cli, d["tileset"], random.Random(0))
    tile = {role: pal.tile(role) for role in plan.WALK + ("wall",)}
    cli.paste_tiles(0, 0, [[tile[r] for r in row] for row in grid])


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


def open_upgrades(d: dict, ids: dict, stats: dict) -> dict[int, dict]:
    """조종 유닛이 쓰는 업그레이드 번호 -> {price, step, max}. 이것만 연다."""
    shop = d["shop"]
    out = {balance.weapon(stats, ids["player"])["ground_dmg_upgrade"]: shop["attack"],
           stats[str(ids["player"])]["armor_upgrade"]: shop["armor"]}
    if "speed" in shop:
        out[THRUSTERS] = shop["speed"]
    return out


def inspect(d: dict, stats: dict) -> tuple[dict, list]:
    """셈하지 않고 알 수 있는 잘못을 모두 찾는다. (유닛 번호, 지형 격자) 를 돌려준다."""
    why = plan.check_rules(d)
    if why:
        raise plan.Rejected(why)
    ids = {}
    try:
        ids = resolve(d, stats)
    except ValueError as e:
        raise plan.Rejected([str(e)]) from None
    lab = plan.LABS[balance.weapon(stats, ids["player"])["ground_dmg_upgrade"]]
    d["lab"] = lab
    if "speed" in d["shop"] and d["roles"]["player"]["unit"] not in balance.SPEED_UNITS:
        why.append(f"속업은 {', '.join(sorted(balance.SPEED_UNITS))} 만 듣습니다. upgrades 에서 speed 를 빼세요")
    grid = plan.paint(d)
    why += plan.check_text(d)
    why += plan.check_terrain(d, grid, lambda x, y, name: scmap.footprint_cells(x, y, *FEET[name]))
    why += plan.check_fresh(d, os.path.join(HERE, "examples"))
    if why:
        raise plan.Rejected(why)
    return ids, grid


def ring(d: dict, stats: dict, ids: dict, grid) -> balance.Arena:
    walk = [[r != "wall" for r in row] for row in grid]
    return balance.Arena(stats, d, ids, walk, {k: plan.centre(b) for k, b in d["places"].items()})


def measure(d: dict, stats: dict, ids: dict, grid, seeds: int = 16) -> dict:
    """난이도와 고르는 재미를 모의로 잰다."""
    return balance.survey(ring(d, stats, ids, grid), d["shop"], plan.rewards(d), seeds)


def tiles_to_px(box) -> list[str]:
    x, y, w, h = box
    return [str(v * 32) for v in (x, y, x + w, y + h)]


def build(out: str, d: dict, stats: dict, extra: dict | None = None) -> dict:
    """검사를 거친 설계로 맵을 만든다. 난이도는 부르는 쪽이 measure 로 먼저 잰다."""
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    ids, grid = inspect(d, stats)
    extra = extra or parse_extra()
    check_extra(extra, d, stats)
    roles, n, text = d["roles"], d["players"], d["text"]
    region = plan.bounds(plan.arena(d, grid))
    tmp = out + ".part.scx"
    try:
        cli = scmap.new_map(tmp, *d["size"], d["tileset"], melee=False)
        lock_everything(cli)                    # 맵이 작을 때 먼저 한다. 수백 번 쓰기 때문이다
        lay_terrain(cli, d, grid)
        cli.set_map_name(text["title"], text["description"].format(**values(d)).replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [8], "terran", "zerg")
        for f, key in ((1, "players"), (2, "foes")):
            cli.edit("force", "set", tmp, str(f), "--name", text["forces"][key])
        for name, box in (("arena", region), ("chase", CHASE), *d["places"].items(),
                          *extra["locations"]):
            cli.edit("location", "add", tmp, *tiles_to_px(box), "--name", name)

        # 능력치. 하나라도 정한 유닛은 기본값이 꺼지므로 나머지 칸도 설치본 값으로 채운다.
        for role, spec in roles.items():
            args = []
            if spec.get("stats"):
                row = dict(stats[str(ids[role])], **spec["stats"])
                for key, opt in (("hp", "--hp"), ("shields", "--shields"), ("armor", "--armor"),
                                 ("minerals", "--minerals"), ("gas", "--gas"),
                                 ("build_time", "--build-time")):
                    args += [opt, str(row[key])]
            if role in text.get("unit_names", {}):
                args += ["--name", text["unit_names"][role]]
            if args:
                cli.edit("unitdef", "set", tmp, str(ids[role]), *args)
        cli.edit("unitdef", "sync-weapons", tmp, cli.install)
        for up, row in open_upgrades(d, ids, stats).items():
            cli.edit("upgrade", "set", tmp, str(up), "--default-costs", "off",
                     "--minerals", str(row["price"]), "--mineral-factor", str(row["step"]),
                     "--gas", "0", "--gas-factor", "0", "--time", str(plan.RESEARCH_SECONDS * 15),
                     "--time-factor", "0", "--max-level", str(row["max"]), "--start-level", "0")

        x, y, w, h = d["places"][d["stages"][0]["start"]]
        for p in range(1, n + 1):
            cli.place("Start Location", x + w * p // (n + 1), y + h // 2, owner=p, check=False)
        x, y, w, h = d["places"][d["stages"][0]["foes"][0]["at"]]
        cli.place("Start Location", x + w // 2, y + h // 2, owner=8, check=False)
        first = len(cli.units())
        for p in range(1, n + 1):
            for name, bx, by in plan.buildings(d, p - 1):
                # place() 는 지을 수 있는 가까운 자리로 옮겨 겹칠 수 있다. 바닥만 깔고 자리는 그대로 쓴다.
                cli.stamp_footprint(name, bx, by)
                cli.place(name, bx, by, owner=p, check=False)
        for i in range(first, len(cli.units())):
            cli.edit("unit", "set", tmp, str(i), "--invincible", "on")
        scmap.reveal_rect(cli, n, *region)
        for unit, x, y, owner in extra["units"]:
            cli.place(unit, x, y, owner=owner)

        # 죽은 수를 변수로 쓰는 칸은 이 맵에서 태어날 수 있는 유닛을 피해 고른다.
        made = {spec["unit"] for spec in roles.values()} | {d["lab"], plan.FACILITY, plan.SHOP}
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
        parts = [triggers(d, slots)] + [fill_extra(x, d, slots) for x in extra["triggers"]]
        cli.apply_triggers(scmap.TRIGGER_SEP.join(parts))
        cli.apply_briefing(briefing(d))
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return ids


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (.json)")
    ap.add_argument("--check", action="store_true", help="맵을 만들지 않고 품질만 잰다")
    ap.add_argument("--quick", action="store_true",
                    help="--check 에서 모의를 빼고 지형·글·숫자만 본다")
    ap.add_argument("--stage", type=int, metavar="번호",
                    help="--check 에서 그 단계 하나만 강화 조합과 사람 수별로 본다")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="파일",
                    help="레시피 트리거 뒤에 붙일 트리거 글. 여러 번 줄 수 있다")
    ap.add_argument("--extra-location", action="append", default=[], metavar="이름=x,y,너비,높이")
    ap.add_argument("--extra-unit", action="append", default=[], metavar="유닛@x,y,주인번호")
    args = ap.parse_args(argv)
    if not args.design:
        print(ORDER, file=sys.stderr)
        return 2
    if bool(args.out) == args.check or ((args.quick or args.stage) and not args.check):
        ap.error("만들 맵이나 --check 가운데 하나를 주세요. --quick 과 --stage 는 --check 와 함께 씁니다")
    try:
        d, stats = plan.load(args.design), unit_stats()
        extra = parse_extra(args.extra_triggers, args.extra_location, args.extra_unit)
        ids, grid = inspect(d, stats)
        if args.quick:
            print("지형, 글, 숫자는 걸리는 것이 없습니다. 난이도는 --quick 없이 재세요.")
            return 0
        if args.stage:
            if not 1 <= args.stage <= len(d["stages"]):
                raise ValueError(f"단계는 1~{len(d['stages'])} 입니다")
            print(balance.probe(ring(d, stats, ids, grid), d["shop"], plan.rewards(d), args.stage - 1))
            return 0
        found = measure(d, stats, ids, grid)
        print(balance.table(found, d))
        why = balance.problems(found, d)
        if why:
            raise plan.Rejected(why)
        print("걸리는 것이 없습니다.")
        if args.out:
            build(args.out, d, stats, extra)
            print(f"만들었습니다: {args.out}\n렌더를 보고 NOTES 의 '눈으로 볼 것'을 확인하세요.")
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {e!r}" if isinstance(e, KeyError) else f"실패: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
