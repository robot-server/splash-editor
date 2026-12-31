#!/usr/bin/env python3
"""거리를 벌리며 쏘는 단계별 컨트롤 맵을 설계 파일에서 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design my.json --check          # 품질만 잰다
    python3 recipe.py --design my.json out.scx          # 재고, 통과하면 만든다
    python3 recipe.py --design my.json out.scx --extra-triggers bonus.txt

여기 있는 것은 골격이다: 단계가 넘어가고 보상하고 이기고 지는 트리거와 품질 검사. 구도, 단계, 수치, 글은 모두 설계
파일에서 온다. 설계하는 순서는 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import json
import random
import os
import re
import struct
import subprocess
import sys
from collections import Counter

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
import balance  # noqa: E402
import design as plan  # noqa: E402
import scmap  # noqa: E402
from scmap import CliError  # noqa: E402

SYSTEM = "Player 8"          # 적을 부리고 단계를 넘기는 컴퓨터
ORDER = """\
설계 파일을 --design 으로 주세요. 정해진 맵은 없습니다. 이 차례로 정합니다 (자세한 것은 NOTES.md).
  1. concept, dilemmas   어떤 상황이고 무엇을 고민하는가
  2. roles               조종 유닛(player)과 적의 종류, 능력치
  3. size, tileset, terrain, places, shops   경기장 모양, 사람 자리(start)와 적 자리(foe), 강화 건물
  4. stages              단계마다 무엇이 몇 마리 오는가. 떼로 시작해 1대1로 끝난다
  5. reward, players     깰 때마다 받는 미네랄, 사람 수
  6. text                화면에 나오는 글 전부
examples/ 의 설계는 보고 배우는 것이지 고쳐 쓰는 바탕이 아닙니다."""

# 단계 안의 박자. 한 바퀴에 하나씩 오른다. 준비라고 따로 두는 시간은 없다.
RESET, READY, SPAWN = 1, 2, 3
FIGHT = SPAWN + 2            # 적을 만든 바퀴에 바로 세면 아직 0 일 수 있어 한 바퀴 띄운다
WON, LOST = 200, 201
SLOTS = ("phase", "stage")
FREE = ("free1", "free2", "free3", "free4")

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
    bad = []
    for role, spec in d["roles"].items():
        name = spec["unit"]
        if name not in by_name:
            bad.append(f"{role}: 모르는 유닛입니다: {name} (splash-cli unit types 참고)")
            continue
        uid = by_name[name]
        row, gun = stats[str(uid)], balance.weapon(stats, uid)
        why = None
        if name in scmap.CRASHING_UNITS or row["invincible"] or "(Unused)" in name or name == "Spider Mine":
            why = "포탑·소모품 같은 더미 유닛입니다"
        elif row["flyer"]:
            why = "공중 유닛입니다. 지형이 뜻을 잃고 지상 무기로 못 잡는 짝이 생깁니다"
        elif row["speed"] == 0 or name.endswith("(Siege Mode)"):
            why = "움직이지 못합니다"
        elif role == "player" and row["permanent_cloak"]:
            why = "적이 못 봅니다"
        elif name == "Zerg Lurker":
            why = "버로우하지 않으면 공격하지 못합니다"
        elif gun is None:
            why = "지상을 때리는 무기가 없습니다"
        elif role == "player" and gun["ground_dmg_upgrade"] not in plan.LABS:
            why = "정비소에서 강화할 수 있는 테란 보병·차량 무기가 아닙니다"
        elif role == "player" and row["armor_upgrade"] not in (0, 1):
            why = "방업을 올릴 건물이 정비소에 없습니다"
        elif name == "Infested Terran":
            why = "한 번 공격하면 사라집니다. 맞고 버티거나 피하는 싸움이 되지 않습니다"
        if why:
            bad.append(f"{role}: {name} 은 쓸 수 없습니다 — {why}")
            continue
        if uid in ids.values():
            other = next(r for r, i in ids.items() if i == uid)
            bad.append(f"{role} 과 {other} 이 같은 유닛({name})입니다. 능력치와 이름이 유닛 종류마다 하나라 "
                       "마지막에 적은 값만 맵에 남습니다. 한쪽을 다른 유닛으로 바꾸세요")
            continue
        ids[role] = uid
    if bad:
        raise plan.Rejected({"roles": bad})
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
    return {"reward": d["reward"], "stages": len(d["stages"]), "players": d["players"]}


# 숫자는 끝자리 읽는 소리로 조사를 고른다. 받침 있음: 0(영·십·백·천·만) 1 3 6 7 8, 그 가운데 ㄹ 받침: 1 7 8
JOSA = {j: pair for pair in (("을", "를"), ("이", "가"), ("은", "는"), ("과", "와"), ("으로", "로")) for j in pair}


def josa(text: str) -> str:
    """숫자 바로 뒤의 조사를 소리에 맞춘다. 사이에 낀 색 글자는 그대로 둔다. "1이나" 처럼 이어지는 말은 안 건드린다."""
    def pick(m):
        with_, without = JOSA[m[3]]
        closed = m[1] in ("036" if with_ == "으로" else "013678")
        return m[1] + m[2] + (with_ if closed else without)
    return re.sub(r"(\d)([\x01-\x1f]*)(으로|[을를이가은는과와로])(?![가-힣])", pick, text)


def fill(text: str, **kw) -> str:
    """자리표에 값을 넣고 숫자 뒤 조사를 맞춘다. 맵에 들어가는 글은 모두 여기를 지난다."""
    return josa(text.format(**kw))


def plain(text: str) -> str:
    """색을 뺀 글. 브리핑 화면은 같은 코드라도 색이 다르게 나온다."""
    return re.sub(r"[\x01-\x09\x0b-\x1f]", "", text)


# --- 트리거 ---

def triggers(d: dict, slots: dict) -> str:
    people = [f"Player {i}" for i in range(1, d["players"] + 1)]
    me, roles = d["roles"]["player"]["unit"], d["roles"]
    last = len(d["stages"])
    text, fixed = d["text"], values(d)

    def var(name, how, n):
        return f'Deaths("{SYSTEM}", "{slots[name]}", {how}, {n})'

    def put(name, how, n):
        return f'Set Deaths("{SYSTEM}", "{slots[name]}", {how}, {n})'

    def say(line, **kw):
        return f'Display Text Message(Always Display, "{esc(fill(line, **{**fixed, **kw}))}")'

    at = lambda n: var("phase", "Exactly", n)
    out = []

    # 처음 한 번. AI 스크립트는 8번과 시야를 나눠, 늘 숨어 있는 적도 보이고 때릴 수 있게 한다.
    for p in people:
        out.append(trig([p], ["Always()"],
                        [f'Set Alliance Status("{q}", Allied Victory)' for q in people if q != p]
                        + ['Run AI Script("+Vi7")',
                           f'Set Mission Objectives("{esc(fill(text["objectives"], **fixed))}")',
                           say(text["intro"])], keep=False))

    # 사람 쪽. 실제로 들어온 사람의 트리거만 돌므로 빈자리는 따로 치우지 않아도 된다.
    out.append(trig(people, [at(RESET), f'Command("Current Player", "{me}", Exactly, 0)'],
                    [f'Create Unit("Current Player", "{me}", 1, "start")']))
    out.append(trig(people, [at(RESET), var("stage", "At least", 2)],
                    [f'Set Resources("Current Player", Add, {d["reward"]}, ore)', say(text["cleared"])]))
    out.append(trig(people, [at(READY)],
                    [f'Move Unit("Current Player", "{me}", All, "arena", "start")',
                     f'Modify Unit Hit Points("Current Player", "{me}", 100, 0, "arena")',
                     f'Modify Unit Shield Points("Current Player", "{me}", 100, 0, "arena")',
                     'Center View("start")']))
    for i, p in enumerate(people, 1):           # 과학 시설을 띄워 경기장으로 몰고 오면 되돌린다
        out.append(trig([p], [f'Bring("Current Player", "{plan.FACILITY}", "arena", At least, 1)'],
                        [f'Move Unit("Current Player", "{plan.FACILITY}", All, "arena", "shop{i}")']))
    for n, stage in enumerate(d["stages"], 1):
        out.append(trig(people, [at(SPAWN), var("stage", "Exactly", n)],
                        [say(text["stage_line"], number=n, title=fill(stage["title"], **fixed),
                             tip=fill(stage["tip"], **fixed))]))
    out.append(trig(people, [at(WON)], [say(text["victory"]), "Victory()"], keep=False))
    out.append(trig(people, [at(LOST)], [say(text["failed"]), "Defeat()"], keep=False))

    # 진행 쪽. 사람 트리거가 모두 돈 다음에 돌아서, 박자마다 사람이 한 번씩 본다.
    sys_ = [SYSTEM]
    for n, stage in enumerate(d["stages"], 1):
        out.append(trig(sys_, [at(SPAWN), var("stage", "Exactly", n)],
                        [f'Create Unit("{SYSTEM}", "{roles[f["role"]]["unit"]}", {f["count"]}, "foe")'
                         for f in stage["foes"]]))
    # 적은 두 자리 사이를 끝없이 오가다가 가까운 사람을 스스로 문다.
    out.append(trig(sys_, ["Always()"],
                    [f'Order("{SYSTEM}", "Any unit", "foe", "start", patrol)',
                     f'Order("{SYSTEM}", "Any unit", "start", "foe", patrol)']))
    # 박자는 판정보다 먼저 올린다. 판정이 RESET 을 적은 바퀴에 곧바로 READY 로 넘어가면
    # 사람 트리거가 RESET 을 한 번도 못 보기 때문이다.
    out.append(trig(sys_, [var("phase", "At least", RESET), var("phase", "At most", FIGHT - 1)],
                    [put("phase", "Add", 1)]))
    empty = f'Command("{SYSTEM}", "Any unit", Exactly, 0)'
    out.append(trig(sys_, [at(FIGHT), empty, var("stage", "Exactly", last)],
                    [put("phase", "Set To", WON)]))
    out.append(trig(sys_, [at(FIGHT), empty],
                    [put("stage", "Add", 1), put("phase", "Set To", RESET)]))
    # 단계를 깨면서 함께 죽은 것은 위에서 이미 통과로 넘어갔다.
    out.append(trig(sys_, [at(FIGHT)] + [f'Command("{p}", "{me}", Exactly, 0)' for p in people],
                    [put("phase", "Set To", LOST)]))
    out.append(trig(sys_, ["Elapsed Time(At least, 3)"],
                    [put("stage", "Set To", 1), put("phase", "Set To", RESET)], keep=False))
    return scmap.TRIGGER_SEP.join(out)


def fill_extra(text: str, d: dict, slots: dict) -> str:
    """얹는 트리거 글의 {{이름}} 을 이 맵의 실제 값으로 바꾼다. 이름은 NOTES 에 있다."""
    known = dict(slots, system=SYSTEM, RESET=RESET, READY=READY, SPAWN=SPAWN, FIGHT=FIGHT,
                 WON=WON, LOST=LOST, last_stage=len(d["stages"]),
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


def rooms(d: dict) -> dict:
    """레시피가 만드는 로케이션 이름과 칸 네모. arena 는 지형을 그린 뒤에야 안다."""
    return {**d["places"], **{f"shop{i}": (*at, *d["shops"]["size"])
                              for i, at in enumerate(d["shops"]["at"][:d["players"]], 1)}}


def check_extra(extra: dict, d: dict, stats: dict) -> None:
    names = {row["name"] for row in stats.values()}
    (width, height), ours = d["size"], {"arena", *rooms(d)}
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
    goal = esc(plain(fill(d["text"]["objectives"], **values(d))))
    out = [f'{who}\tMission Objectives("{goal}");\n}}']
    body = [f'\tShow Portrait("{d["roles"]["player"]["unit"]}", 0);\n']
    for line in d["text"]["briefing"]:
        # 글자 수만큼 읽을 시간을 준다. 글보다 조금 길게 쉬어 다음 글과 겹치지 않는다.
        line = plain(fill(line, **values(d)))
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


def open_upgrades(d: dict, ids: dict, stats: dict) -> dict[int, int]:
    """조종 유닛이 쓰는 업그레이드 번호 -> 끝 단계. 이것만 연다."""
    shop = d["shop"]
    out = {balance.weapon(stats, ids["player"])["ground_dmg_upgrade"]: shop["attack"],
           stats[str(ids["player"])]["armor_upgrade"]: shop["armor"]}
    if "speed" in shop:
        out[THRUSTERS] = shop["speed"]
    return out


def inspect(d: dict, stats: dict) -> tuple[dict, list]:
    """셈하지 않고 알 수 있는 잘못을 모두 찾는다. (유닛 번호, 지형 격자) 를 돌려준다.

    한 가지가 틀려도 나머지를 마저 봐서, 고칠 것을 한 번에 다 알려 준다.
    """
    why = {"players, reward, stages": plan.check_rules(d)}
    ids, grid = {}, None
    try:
        ids = resolve(d, stats)
        if "player" in ids:
            d["lab"] = plan.LABS[balance.weapon(stats, ids["player"])["ground_dmg_upgrade"]]
    except plan.Rejected as e:
        why.update(e.why)
    if all(v in plan.SIZES for v in d["size"]):
        try:
            grid = plan.paint(d)
            why["terrain, places, shops"] = plan.check_terrain(
                d, grid, lambda x, y, name: scmap.footprint_cells(x, y, *FEET[name]))
        except plan.Rejected as e:
            why.update(e.why)
    why["text 와 stages 의 title, tip"] = plan.check_text(d)
    why["예시와 닮은 곳"] = plan.check_fresh(d, os.path.join(HERE, "examples"))
    if any(why.values()):
        raise plan.Rejected(why)
    return ids, grid


def ring(d: dict, stats: dict, ids: dict, grid) -> balance.Arena:
    walk = [[r != "wall" for r in row] for row in grid]
    return balance.Arena(stats, d, ids, walk, {k: plan.centre(b) for k, b in d["places"].items()})


def measure(d: dict, stats: dict, ids: dict, grid, seeds: int = 16) -> dict:
    """난이도와 고르는 재미를 모의로 잰다."""
    return balance.survey(ring(d, stats, ids, grid), seeds)


# --- 저장한 맵을 다시 읽어 견주기 ---

def chunks(path: str) -> dict[bytes, bytes]:
    """맵 안의 CHK 를 구역 이름 -> 바이트로. 적을 때 쓴 명령을 거치지 않고 바이트를 본다."""
    raw = path + ".chk"
    try:
        done = subprocess.run([scmap.find_cli(), "chk", path, raw], capture_output=True)
        if done.returncode:
            raise CliError(done.stderr.decode("utf-8", "replace").strip())
        with open(raw, "rb") as f:
            data = f.read()
    finally:
        if os.path.exists(raw):
            os.unlink(raw)
    out, i = {}, 0
    while i + 8 <= len(data):
        size = struct.unpack_from("<I", data, i + 4)[0]
        out[data[i:i + 4]] = data[i + 8:i + 8 + size]
        i += 8 + size
    return out


def differences(path: str, d: dict, stats: dict, ids: dict) -> list[str]:
    """설계(와 모의가 쓴 값)가 맵에 그대로 들어갔는지. 다른 것을 한 줄씩 적는다."""
    c, out = chunks(path), []
    unix, upgrades, tops, trig_ = c[b"UNIx"], c[b"UPGx"], c[b"PUPx"], c[b"TRIG"]

    def same(what, want, got):
        if want != got:
            out.append(f"{what}: 설계는 {want}, 맵은 {got}")

    for role, spec in d["roles"].items():
        uid, row, gun = ids[role], stats[str(ids[role])], balance.weapon(stats, ids[role])
        want = balance.fighter(stats, uid, spec.get("stats"))
        if unix[uid]:                           # 기본값을 따르면 게임은 설치본 값을 쓴다
            got = row["hp"], row["shields"], row["armor"]
        else:
            got = (struct.unpack_from("<I", unix, 228 + uid * 4)[0] / 256,
                   struct.unpack_from("<H", unix, 1140 + uid * 2)[0], unix[1596 + uid])
            arm = gun["ground_weapon"]
            same(f"{role} 의 무기 피해와 강화마다 느는 피해", (want["dmg"], gun["ground_bonus"]),
                 tuple(struct.unpack_from("<H", unix, at + arm * 2)[0] for at in (3648, 3908)))
        for what, a, b in zip(("hp", "shields", "armor"), (want["hp"], want["sh"], want["armor"]), got):
            same(f"{role}({spec['unit']}) 의 {what}", a, b)
    for up, top in open_upgrades(d, ids, stats).items():
        price = [struct.unpack_from("<H", upgrades, 62 + 122 * k + up * 2)[0] for k in range(6)]
        same(f"업그레이드 {up} 의 끝 단계", top, tops[24 * 61 + up])
        same(f"업그레이드 {up} 의 값과 시간", (0, [plan.PRICE, 0, 0, 0, 0, 0]), (upgrades[up], price))
    made: Counter = Counter()                   # 8번이 만드는 적 (유닛, 수)
    for at in range(0, len(trig_), 2400):
        for k in range(64):
            act = trig_[at + 320 + k * 32:at + 352 + k * 32]
            if act[26] == 44 and struct.unpack_from("<I", act, 16)[0] == 7:
                made[struct.unpack_from("<H", act, 24)[0], act[27]] += 1
    want = Counter((ids[f["role"]], f["count"]) for s in d["stages"] for f in s["foes"])
    for (uid, count), n in (want - made).items():
        out.append(f"{stats[str(uid)]['name']} {count}마리를 만드는 트리거가 {n}개 모자랍니다")
    return out


def keep_land(out: str, d: dict) -> str:
    """거절된 설계의 지형만 담은 맵. 눈으로 보는 데만 쓴다."""
    path = re.sub(r"\.scx$", "", out, flags=re.I) + "-REJECTED.scx"
    cli = scmap.new_map(path, *d["size"], d["tileset"], melee=False)
    lay_terrain(cli, d, plan.paint(d))
    cli.set_map_name("거절된 설계 (쓰지 마세요)", "지형을 보려고 남긴 맵입니다. 할 수 없습니다.")
    for owner, name in ((1, "start"), (8, "foe")):
        x, y = plan.cell(d["places"][name])
        cli.place("Start Location", x, y, owner=owner, check=False)
    return path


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
        cli.set_map_name(fill(text["title"], **values(d)),
                         fill(text["description"], **values(d)).replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [8], "terran", "zerg")
        for f, key in ((1, "players"), (2, "foes")):
            cli.edit("force", "set", tmp, str(f), "--name", fill(text["forces"][key], **values(d)))
        for name, box in (("arena", region), *rooms(d).items(),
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
                args += ["--name", fill(text["unit_names"][role], **values(d))]
            if args:
                cli.edit("unitdef", "set", tmp, str(ids[role]), *args)
        cli.edit("unitdef", "sync-weapons", tmp, cli.install)
        for up, top in open_upgrades(d, ids, stats).items():
            cli.edit("upgrade", "set", tmp, str(up), "--default-costs", "off",
                     "--minerals", str(plan.PRICE), "--mineral-factor", "0", "--gas", "0",
                     "--gas-factor", "0", "--time", "0", "--time-factor", "0",
                     "--max-level", str(top), "--start-level", "0")

        x, y, w, h = d["places"]["start"]
        for p in range(1, n + 1):
            cli.place("Start Location", x + w * p // (n + 1), y + h // 2, owner=p, check=False)
        x, y, w, h = d["places"]["foe"]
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
        wrong = differences(tmp, d, stats, ids)
        if wrong:
            raise plan.Rejected({"저장한 맵이 설계와 다릅니다": wrong})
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
    ap.add_argument("--keep-rejected", action="store_true",
                    help="거절돼도 지형만 담은 맵을 <이름>-REJECTED.scx 로 남긴다. 눈으로 보는 데만 쓴다")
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
    d = None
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
            print(balance.probe(ring(d, stats, ids, grid), args.stage - 1))
            return 0
        found = measure(d, stats, ids, grid)
        print(balance.table(found, d))
        why = balance.problems(found, d)
        if why:
            raise plan.Rejected({"난이도 (stages 의 count, roles 의 stats)": why})
        print("걸리는 것이 없습니다.")
        if args.out:
            build(args.out, d, stats, extra)
            print(f"만들었습니다: {args.out}\n렌더를 보고 NOTES 의 '눈으로 볼 것'을 확인하세요.")
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {e!r}" if isinstance(e, KeyError) else f"실패: {e}", file=sys.stderr)
        if isinstance(e, plan.Rejected) and args.keep_rejected and args.out and d:
            try:
                print(f"지형만 남겼습니다: {keep_land(args.out, d)}", file=sys.stderr)
            except (ValueError, KeyError, OSError, CliError) as why:
                print(f"지형도 그릴 수 없어 남기지 못했습니다: {why}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
