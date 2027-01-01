#!/usr/bin/env python3
"""협동 단계 컨트롤: 거리를 벌리며 쏘는 단계별 컨트롤 맵을 설계 파일에서 만든다.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design my.json --check          # 품질만 잰다
    python3 recipe.py --design my.json out.scx          # 재고, 통과하면 만든다
    python3 recipe.py --design my.json out.scx --extra-triggers bonus.txt

여기 있는 것은 뼈대다: 단계가 넘어가고 보상하고 이기고 지는 트리거와 최소 품질 검사. 적이 나오는 법, 목표, 끝, 상점,
목숨, 땅, 글은 모두 설계 파일에서 온다. 설계하는 순서는 NOTES.md 에 있다.
"""
from __future__ import annotations

import argparse
import json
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
import fix_names  # noqa: E402
import land  # noqa: E402
import scmap  # noqa: E402
import spawn_spots  # noqa: E402
import unit_facts  # noqa: E402
from scmap import CliError  # noqa: E402

SYSTEM = "Player 8"          # 적을 부리고 단계를 넘기는 컴퓨터. 판 전체의 값도 모두 여기에 둔다
EYE = "Map Revealer"
ORDER = """\
설계 파일을 --design 으로 주세요. 정해진 맵은 없습니다. 이 차례로 정합니다 (자세한 것은 NOTES.md).
  1. concept, dilemmas, goal   어떤 상황이고 무엇을 고민하는가. 얼마나 자주 깨는가
  2. rules                     목숨, 쉬는 시간, 체력을 채우는지, 죽은 사람이 돌아오는지
  3. roles, crew               무엇을 몇 기 모는가. 적의 종류와 능력치
  4. size, tileset, palette, terrain, places, decor   땅을 까는 법, 경기장 모양, 자리, 장식
  5. stages                    단계마다 무엇이 어디서 언제 어떻게 몇 마리 오고, 무엇을 하면 깨는가
  6. shop, reward              무엇을 얼마에 파는가. 깰 때마다 얼마를 받는가
  7. text, sounds              화면에 나오는 글과 소리
examples/ 의 설계는 꼴을 보는 것이지 고쳐 쓰는 바탕이 아닙니다."""

# 단계 안의 박자. 한 바퀴에 하나씩 오르고, REST 에서만 쉬는 시간만큼 머문다.
RESET, READY, REST, SPAWN = 1, 2, 3, 4
FIGHT = SPAWN + 2            # 적을 만든 바퀴에 바로 세면 아직 0 일 수 있어 한 바퀴 띄운다
WON, LOST = 200, 201
BEAT = balance.CYCLE / balance.FPS          # 트리거 한 바퀴의 초
SLOTS = ("phase", "stage", "clock", "wave", "lives", "again", "turn", "heads")
FREE = ("free1", "free2", "free3", "free4")
# 죽은 수를 변수로 쓰는 유닛. 이 놀이에서 태어날 일이 없는 건물이라 저절로 오르지 않는다
SHELVES = ("Terran Comsat Station", "Terran Nuclear Silo", "Terran Covert Ops", "Terran Physics Lab", "Terran Refinery", "Terran Control Tower",
           "Protoss Robotics Support Bay", "Protoss Observatory", "Protoss Fleet Beacon", "Protoss Arbiter Tribunal", "Protoss Assimilator",
           "Zerg Defiler Mound", "Zerg Queen's Nest", "Zerg Ultralisk Cavern", "Zerg Nydus Canal", "Zerg Extractor")
MINES, BURROW = 3, 11        # 기술 번호
AMMO = 8                     # 한 번에 채우는 인터셉터·스캐럽 수. 게임이 그 유닛의 한도까지만 받는다


# --- 자료 ---

def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return json.loads(proc.stdout)


def guns(stats: dict, uid: int) -> set:
    """유닛과 포탑, 쏘아 보내는 탄이 쓰는 무기 번호."""
    return {stats[str(i)][k] for i in holders(stats, uid) for k in ("ground_weapon", "air_weapon")} - {130}


def holders(stats: dict, uid: int) -> list[int]:
    """무기가 적힌 유닛들: 자기, 포탑, 인터셉터나 스캐럽."""
    row = stats[str(uid)]
    ammo = unit_facts.AMMO.get(row["name"])
    return [uid] + [row["subunit1"]] * (row["subunit1"] != 228) + ([unit_facts.table()[ammo]["id"]] if ammo else [])


def why_not(d: dict, role: str, row: dict) -> str | None:
    """이 유닛을 이 역할로 못 쓰는 까닭. 게임이 막거나 놀이가 안 될 때만 있다. 이름이 아니라 유닛의 사실로 가른다."""
    name, mine = row["name"], role in {c["role"] for c in d["crew"]}
    ways = {f["how"] for s in d["stages"] for f in s["foes"] if f["role"] == role}
    if unit_facts.limits(name):
        return " ".join(unit_facts.limits(name))
    if row["invincible"] or unit_facts.pace(name) is None:
        return "죽지 않거나 움직이지 않는 물건입니다"
    if not row["staredit_group"] & 8:
        return "건물이라 몰 수도 없고, 다 잡았는지 세지도 못합니다"
    if not unit_facts.pace(name) and (mine or ways != {"hold"}):
        return "움직이지 못합니다" + ("" if mine else ". 그 자리에서 쏘는 적으로 쓰려면 foes 의 how 를 hold 로 하세요")
    if mine and not (unit_facts.gun(name) or unit_facts.gun(name, "air")):
        return "때리는 무기가 없어 쏘고 빠질 수 없습니다"
    if mine and name in unit_facts.DIES:
        return "한 번 공격하면 사라져 몰 수가 없습니다"
    if mine and name == "Zerg Lurker":
        return "묻혀야 공격해서 쏘고 빠질 수 없습니다"
    return None


def matches(d: dict) -> list[str]:
    """단계마다 서로 때릴 수 있는가. 어느 자리에 혼자 앉아도 깰 수 있고, 가만히 있으면 져야 한다."""
    out, unit = [], lambda role: d["roles"][role]["unit"]
    fly = lambda role: unit_facts.table()[unit(role)]["flyer"]
    hits = lambda a, b: unit_facts.gun(unit(a), "air" if fly(b) else "ground")
    layer = lambda role: "하늘" if fly(role) else "땅"
    crew = list(dict.fromkeys(c["role"] for c in d["crew"]))
    for n, s in enumerate(d["stages"], 1):
        foes = list(dict.fromkeys(f["role"] for f in s["foes"]))
        must = {"kill": foes, "target": [s["goal"].get("role")], "survive": []}[s["goal"]["kind"]]
        for me in crew:
            for f in must:
                if f in foes and not hits(me, f):
                    out.append(f"{n}단계: {me}({unit(me)}) 는 {layer(f)}을 못 쏴서 {f}({unit(f)}) 를 못 잡습니다. "
                               "그 자리에 혼자 앉으면 못 깹니다. 한쪽을 서로 때릴 수 있는 유닛으로 바꾸세요")
            if not any(hits(f, me) for f in foes):
                out.append(f"{n}단계: {layer(me)}에 있는 {me}({unit(me)}) 를 때릴 수 있는 적이 없어 가만히 있어도 안 집니다. "
                           f"{layer(me)}을 쏘는 적을 넣으세요")
    return out


def resolve(d: dict, stats: dict) -> dict[str, int]:
    """역할마다 유닛 번호를 찾고, 게임이 막거나 놀이가 깨지는 것만 거절한다. 챙길 것과 알릴 것은 d["_tell"] 에 더한다."""
    by_name = {row["name"]: int(n) for n, row in stats.items()}
    ids: dict[str, int] = {}
    bad, shot = [], {}
    for role, spec in d["roles"].items():
        name = spec["unit"]
        if name not in by_name:
            bad.append(f"{role}: 모르는 유닛입니다: {name} (splash-cli unit types 참고)")
            continue
        uid = by_name[name]
        why = why_not(d, role, stats[str(uid)])
        if why:
            bad.append(f"{role}: {name} 은 쓸 수 없습니다 — {why}")
            continue
        if uid in ids.values():
            other = next(r for r, i in ids.items() if i == uid)
            bad.append(f"{role} 과 {other} 이 같은 유닛({name})입니다. 능력치와 이름이 유닛 종류마다 하나라 "
                       "마지막에 적은 값만 맵에 남습니다. 한쪽을 다른 유닛으로 바꾸세요")
            continue
        for g in guns(stats, uid):
            if g in shot and ("damage" in str(spec) or "damage" in str(d["roles"][shot[g]])):
                bad.append(f"{role} 과 {shot[g]} 이 같은 무기를 써서 damage 를 따로 줄 수 없습니다")
            shot[g] = role
        ids[role] = uid
    d["_air"] = {role for role, uid in ids.items() if stats[str(uid)]["flyer"]}
    if not bad:
        bad += matches(d)
    for row in d["shop"]["lines"]:
        if row["kind"] in ("attack", "armor") and not bad and not any(row["kind"] in v for v in labs(d, stats, ids)):
            bad.append(f"{plan.KINDS[row['kind']]}을 연구할 건물이 없는 유닛입니다. 테란·프로토스·저그의 보통 무기를 쓰는 유닛으로 바꾸거나 줄을 빼세요")
    if bad:
        raise plan.Rejected({"roles": bad})
    for role in ids:
        name = d["roles"][role]["unit"]
        if unit_facts.rough(name) and not (name == "Zerg Lurker"):
            d["_tell"].append(f"{role}({name}) 은 {unit_facts.rough(name)}. 난이도 모의가 힘을 잘 못 재니 게임에서 확인하세요")
        elif not (unit_facts.gun(name) or unit_facts.gun(name, "air")):
            d["_tell"].append(f"{role}({name}) 은 때리지 않는 적입니다. 길만 오갑니다")
    if hidden(d) and d["rules"]["sight"] == "own":
        d["_tell"].append("숨거나 묻힌 적이 있어, 적의 시야를 함께 받아 보이고 맞게 했습니다")
    if sneaks(d):
        d["_tell"].append("늘 숨어 있는 유닛을 모는 사람이 있어, 적이 사람들의 시야를 받아 보고 쏘게 했습니다")
    return ids


def hidden(d: dict) -> bool:
    """사람이 그냥은 못 보는 적이 있는가."""
    return any(f["how"] == "burrow" or unit_facts.table()[d["roles"][f["role"]]["unit"]]["permanent_cloak"] for s in d["stages"] for f in s["foes"])


def sneaks(d: dict) -> bool:
    """적이 그냥은 못 보는 유닛을 모는 사람이 있는가."""
    return any(unit_facts.table()[d["roles"][c["role"]]["unit"]]["permanent_cloak"] for c in d["crew"])


def labs(d: dict, stats: dict, ids: dict) -> list[dict]:
    """사람마다 {attack: 공업 번호, armor: 방업 번호}. 연구할 건물이 있는 것만."""
    out = []
    for seat in d["crew"]:
        uid = ids[seat["role"]]
        pair = {"attack": balance.gun_of(stats, uid)["upgrade"], "armor": stats[str(uid)]["armor_upgrade"]}
        out.append({k: v for k, v in pair.items() if v in plan.LABS})
    return out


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
    return {"reward": d["reward"], "stages": len(d["stages"]), "players": d["players"], "lives": d["rules"]["lives"], "rest": d["rules"]["rest"]}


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
    people, rules, text, stages = [f"Player {i}" for i in range(1, d["players"] + 1)], d["rules"], d["text"], d["stages"]
    unit = {p: d["roles"][c["role"]]["unit"] for p, c in zip(people, d["crew"])}
    squads: dict = {}                           # (유닛, 수) -> 같은 것을 모는 사람들
    for p, c in zip(people, d["crew"]):
        squads.setdefault((unit[p], c["count"]), []).append(p)
    fixed, last, pays, out = values(d), len(stages), plan.rewards(d), []
    starts = [s["start"] for s in stages]
    name_of = lambda f: d["roles"][f["role"]]["unit"]

    def var(name, how, n, who=SYSTEM):
        return f'Deaths("{who}", "{slots[name]}", {how}, {n})'

    def put(name, how, n, who=SYSTEM):
        return f'Set Deaths("{who}", "{slots[name]}", {how}, {n})'

    def say(line, **kw):
        return f'Display Text Message(Always Display, "{esc(fill(line, **{**fixed, **kw}))}")'

    def play(key):
        return [f'Play WAV("{esc(d["sounds"][key])}", 0)'] if key in d["sounds"] else []

    def add(owners, conditions, actions, keep=True):
        out.append(trig(owners, conditions, actions, keep))

    def per_stage(rows):
        """단계마다의 값이 모두 같으면 [(조건 없음, 값)], 아니면 [(그 단계라는 조건, 값)]."""
        return [([], rows[0])] if len(set(rows)) == 1 else [([var("stage", "Exactly", n)], v) for n, v in enumerate(rows, 1)]

    at = lambda n: var("phase", "Exactly", n)
    mine = lambda how, n, u: f'Command("Current Player", "{u}", {how}, {n})'
    sys_ = [SYSTEM]

    # 처음 한 번. AI 스크립트는 8번과 시야를 나눠, 늘 숨어 있는 적도 보이고 때릴 수 있게 한다.
    for p in people:
        board = [f'Leader Board Kills("{esc(fill(text.get("board", ""), **fixed))}", "Any unit")', "Leaderboard Computer Players(disabled)"]
        add([p], ["Always()"],
            [f'Set Alliance Status("{q}", Allied Victory)' for q in people if q != p]
            + ['Run AI Script("+Vi7")'] * (rules["sight"] == "arena" or hidden(d)) + board * ("board" in text)
            + ([f'Set Resources("Current Player", Set To, {rules["start_ore"]}, ore)'] if rules["start_ore"] else [])
            + [f'Set Mission Objectives("{esc(fill(text["objectives"], **fixed))}")', say(text["intro"])] + play("start"), keep=False)

    if sneaks(d):                                               # 늘 숨어 있는 유닛도 적이 보고 쏘게 사람들의 시야를 준다
        add([SYSTEM], ["Always()"], [f'Run AI Script("+Vi{i}")' for i in range(len(people))], keep=False)
    full = lambda u: f'Modify Unit Hanger Count("Current Player", "{u}", {AMMO}, 0, "Anywhere")'
    for (u, _), who in squads.items():                          # 인터셉터와 스캐럽은 버튼으로 못 만드니 늘 채워 준다
        if u in unit_facts.AMMO:
            add(who, ["Always()"], [full(u)])
    loaded = sorted({name_of(f) for s in stages for f in s["foes"]} & set(unit_facts.AMMO))
    if loaded:
        add([SYSTEM], ["Always()"], [full(u) for u in loaded])

    # 사람 쪽. 실제로 들어온 사람의 트리거만 돌므로 빈자리는 따로 치우지 않아도 된다.
    births = [[]] if rules["revive"] else [[var("stage", "Exactly", 1)], [var("again", "Exactly", 1)]]
    for (u, count), who in squads.items():
        for when in births:
            for cond, start in per_stage(starts):
                for have in range(count - 1, -1, -1):           # 많이 남은 쪽부터 봐야 한 바퀴에 두 번 만들지 않는다
                    add(who, [at(RESET), mine("Exactly", have, u)] + when + cond,
                        [f'Create Unit("Current Player", "{u}", {count - have}, "{start}")'])
    for cond, pay in per_stage([pays[0]] + pays[:-1]):          # 여기 오면 stage 는 벌써 다음 번호다
        won = [f'Set Resources("Current Player", Add, {pay}, ore)'] if pay else []
        add(people, [at(RESET), var("again", "Exactly", 0)] + (cond or [var("stage", "At least", 2)]),
            won + [say(text["cleared"], reward=pay)] + play("cleared"))
        if cond == [var("stage", "Exactly", 1)]:
            out.pop()
    for left in range(rules["lives"]):
        add(people, [at(RESET), var("again", "Exactly", 1), var("lives", "Exactly", left)], [say(text["retry"], left=left)] + play("retry"))
    for (u, count), who in squads.items():
        for n, (cond, start) in enumerate(per_stage(starts)):
            moved = not cond or rules["regroup"] or n == 0 or starts[n] != starts[n - 1]
            go = [f'Move Unit("Current Player", "{u}", All, "Anywhere", "{start}")', f'Center View("{start}")']
            if moved and (rules["regroup"] or cond):
                add(who, [at(READY)] + cond, go)
        if rules["heal"]:
            add(who, [at(READY)], [f'Modify Unit Hit Points("Current Player", "{u}", 100, 0, "Anywhere")',
                                   f'Modify Unit Shield Points("Current Player", "{u}", 100, 0, "Anywhere")'])
    if rules["rest"]:
        add(people, [at(READY)], [say(text["resting"])])
    for i, p in enumerate(people):                              # 과학 시설을 띄워 경기장으로 몰고 오면 되돌린다
        if not plan.flying(d) and any(b[0] == plan.FACILITY for b in plan.buildings(d, i)):
            for k in range(1, len(set(starts)) + 1):
                add([p], [f'Bring("Current Player", "{plan.FACILITY}", "arena{k}", At least, 1)'],
                    [f'Move Unit("Current Player", "{plan.FACILITY}", All, "arena{k}", "shop{i + 1}")'])
    for n, stage in enumerate(stages, 1):
        here = [at(SPAWN), var("stage", "Exactly", n)]
        add(people, here, [say(text["stage_line"], number=n, title=fill(stage["title"], **fixed), tip=fill(stage["tip"], **fixed))] + play("stage"))
    shops_(d, squads, add, say, put)
    add(people, ["Always()"], [put("heads", "Add", 1)])         # 지금 남아 있는 사람 수. 8번이 바퀴 끝에 지운다
    hunted = any(f["how"] == "hunt" for s in stages for f in s["foes"])
    if hunted:                                                  # 쫓는 적은 돌아가며 한 사람을 노린다
        for i, p in enumerate(people, 1):
            add([p], [var("turn", "Exactly", i), mine("At least", 1, unit[p])], [f'Move Location("Current Player", "{unit[p]}", "Anywhere", "hunt")'])
    add(people, [at(WON)], [say(text["victory"])] + play("victory") + ["Victory()"], keep=False)
    add(people, [at(LOST)], [say(text["failed"])] + play("failed") + ["Defeat()"], keep=False)

    # 진행 쪽. 사람 트리거가 모두 돈 다음에 돌아서, 박자마다 사람이 한 번씩 본다.
    def send(when, rows, then, sent):
        """적을 내보낸다. 늘 나오는 수를 먼저 내보내고, 같은 바퀴에 사람 수만큼 더한다.
        더한 것이 "몇 마리 남았을 때" 를 깨지 않게, 더하는 쪽은 then 이 적어 둔 sent 로 알아본다."""
        plus: dict = {}
        for f in rows:
            for heads, n in plan.steps(d, f):
                make = (lambda a: f'Create Unit with Properties("{SYSTEM}", "{name_of(f)}", {n}, "{a}", 1)') if f["how"] == "burrow" \
                    else (lambda a: f'Create Unit("{SYSTEM}", "{name_of(f)}", {n}, "{a}")')
                plus.setdefault(heads, []).extend(make(a) for a in f["at"])
        add(sys_, when, plus.pop(1) + then)
        for heads in sorted(plus):
            add(sys_, sent + [var("heads", "At least", heads)], plus[heads])

    lit, spots = list(dict.fromkeys(starts)), eyes(d)
    for n, stage in enumerate(stages, 1):
        flow, here = plan.waves(stage), var("stage", "Exactly", n)
        lamps = [f'Create Unit("{SYSTEM}", "{EYE}", 1, "{e}")' for e in spots if e.startswith(f'eye{lit.index(stage["start"]) + 1}_')]
        for k in range(0, len(lamps), 50):                      # 목숨을 쓰고 다시 하면 겹치니 먼저 치운다
            add(sys_, [at(SPAWN), here], [f'Remove Unit("{SYSTEM}", "{EYE}")'] * (not k) + lamps[k:k + 50])
        timer = [f'Set Countdown Timer(Set To, {stage["goal"]["seconds"]})'] if stage["goal"]["kind"] == "survive" else []
        send([at(SPAWN), here], flow[0][1], timer + [put("wave", "Set To", 1), put("clock", "Set To", 0)], [at(SPAWN), here])
        for k, (when, rows) in enumerate(flow[1:], 1):          # 뒤에 오는 떼는 차례대로만 온다
            due = f'Command("{SYSTEM}", "Men", At most, {when["left"]})' if "left" in when else var("clock", "At least", max(1, round(when["seconds"] / BEAT)))
            send([at(FIGHT), here, var("wave", "Exactly", k), due], rows, [put("wave", "Set To", k + 1), put("phase", "Set To", SPAWN + 1)],
                 [at(SPAWN + 1), here, var("wave", "Exactly", k + 1)])
    if any(len(plan.waves(s)) > 1 for s in stages):
        add(sys_, [var("phase", "At least", SPAWN + 1), var("phase", "At most", FIGHT)], [put("clock", "Add", 1)])
    # 적의 움직임. 순찰은 두 자리 사이를 끝없이 오가다가 가까운 사람을 스스로 문다.
    legs: dict = {}
    for n, stage in enumerate(stages, 1):
        for f in stage["foes"]:
            if f["how"] == "patrol":
                for a in f["at"]:
                    legs.setdefault((name_of(f), a, stage["start"]), []).append(n)
    ways = {(a, b) for _, a, b in legs}
    if len(ways) == 1 and all(f["how"] == "patrol" for s in stages for f in s["foes"]):
        a, b = next(iter(ways))
        add(sys_, ["Always()"], [f'Order("{SYSTEM}", "Men", "{x}", "{y}", patrol)' for x, y in ((a, b), (b, a))])
    else:
        for n, stage in enumerate(stages, 1):
            rows = [(u, a, b) for (u, a, b), when in legs.items() if n in when]
            back = {(u, b): a for u, a, b in rows}              # 여러 곳에서 온 적은 돌아갈 때 한곳으로 모인다
            if rows:
                add(sys_, [var("stage", "Exactly", n)], [f'Order("{SYSTEM}", "{u}", "{a}", "{b}", patrol)' for u, a, b in rows]
                    + [f'Order("{SYSTEM}", "{u}", "{b}", "{a}", patrol)' for (u, b), a in back.items()])
            chase = sorted({name_of(f) for f in stage["foes"] if f["how"] == "hunt"})
            if chase:
                add(sys_, [at(FIGHT), var("stage", "Exactly", n)], [f'Order("{SYSTEM}", "{u}", "Anywhere", "hunt", attack)' for u in chase])
    if hunted:
        add(sys_, ["Always()"], [put("turn", "Add", 1)])
        add(sys_, [var("turn", "At least", d["players"] + 1)], [put("turn", "Set To", 1)])
    # 박자는 판정보다 먼저 올린다. 판정이 RESET 을 적은 바퀴에 곧바로 READY 로 넘어가면 사람 트리거가 RESET 을 한 번도 못 본다.
    # 뒤쪽 박자부터 적어야 한 바퀴에 두 번 오르지 않는다.
    add(sys_, [var("phase", "At least", SPAWN), var("phase", "At most", FIGHT - 1)], [put("phase", "Add", 1)])
    add(sys_, [at(REST)] + ["Countdown Timer(At most, 0)"] * bool(rules["rest"]), [put("phase", "Add", 1)])
    add(sys_, [at(READY)], ([f'Set Countdown Timer(Set To, {rules["rest"]})'] if rules["rest"] else []) + [put("phase", "Add", 1)])
    add(sys_, [at(RESET)], [put("phase", "Add", 1)])
    gone = f'Remove Unit("{SYSTEM}", "Men")'
    for n, stage in enumerate(stages, 1):
        goal, flow = stage["goal"], plan.waves(stage)
        if goal["kind"] == "survive":                           # 시간이 다 돼도 아무도 없으면 진 것이다
            some = ["Countdown Timer(At most, 0)"]
        else:
            sent = len(flow) if goal["kind"] == "kill" else max(k for k, (_, rows) in enumerate(flow, 1) if any(f["role"] == goal["role"] for f in rows))
            left = "Men" if goal["kind"] == "kill" else d["roles"][goal["role"]]["unit"]
            some = [f'Command("{SYSTEM}", "{left}", Exactly, 0)'] + [var("wave", "At least", sent)] * (sent > 1)
        clear = [] if goal["kind"] == "kill" else [gone]
        step = [put("phase", "Set To", WON)] if n == last else [put("stage", "Add", 1), put("again", "Set To", 0), put("phase", "Set To", RESET)]
        if goal["kind"] == "survive":
            wiped(d, people, unit, add, at, var, put, gone, [var("stage", "Exactly", n)])
        add(sys_, [at(FIGHT), var("stage", "Exactly", n)] + some, clear + step)
    # 단계를 깨면서 함께 죽은 것은 위에서 이미 통과로 넘어갔다.
    wiped(d, people, unit, add, at, var, put, gone, [])
    add(sys_, ["Elapsed Time(At least, 3)"],
        [put("stage", "Set To", 1), put("lives", "Set To", rules["lives"]), put("phase", "Set To", RESET)], keep=False)
    add(sys_, ["Always()"], [put("heads", "Set To", 0)])
    return scmap.TRIGGER_SEP.join(out)


def wiped(d, people, unit, add, at, var, put, gone, more) -> None:
    """모두 죽었을 때. 목숨이 있으면 하나 쓰고 그 단계를 처음부터 다시 한다."""
    dead = [at(FIGHT), *more, *[f'Command("{p}", "{unit[p]}", Exactly, 0)' for p in people]]
    add([SYSTEM], dead + [var("lives", "Exactly", 0)] * bool(d["rules"]["lives"]), [put("phase", "Set To", LOST)])
    if d["rules"]["lives"]:
        add([SYSTEM], dead + [var("lives", "At least", 1)],
            [gone, put("lives", "Subtract", 1), put("again", "Set To", 1), put("phase", "Set To", RESET)])


def shops_(d, squads, add, say, put) -> None:
    """경기장 안의 비콘. 돈이 되면 하나 사고 그 경기장의 시작 자리로 돌아간다. 모자라면 그대로 서 있다가 돈이 모이는 순간 산다."""
    for k, b in enumerate(d["shop"]["beacons"], 1):
        spot, cost, home = f"spot{k}", b["price"], plan.home(d, b)
        for (u, _), who in squads.items():
            get = {"heal": [f'Modify Unit {x} Points("Current Player", "{u}", 100, 0, "Anywhere")' for x in ("Hit", "Shield")],
                   "life": [put("lives", "Add", 1)], "unit": [f'Create Unit("Current Player", "{u}", 1, "{spot}")']}[b["sell"]]
            add(who, [f'Bring("Current Player", "{u}", "{spot}", At least, 1)', f'Accumulate("Current Player", At least, {cost}, ore)'],
                [f'Set Resources("Current Player", Subtract, {cost}, ore)', *get, f'Move Unit("Current Player", "{u}", All, "{spot}", "{home}")', say(d["text"][f"sold_{b['sell']}"])])


def fill_extra(text: str, d: dict, slots: dict) -> str:
    """얹는 트리거 글의 {{이름}} 을 이 맵의 실제 값으로 바꾼다. 이름은 NOTES 에 있다."""
    known = dict(slots, system=SYSTEM, RESET=RESET, READY=READY, REST=REST, SPAWN=SPAWN, FIGHT=FIGHT,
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


def arenas(d: dict) -> list:
    """시작 자리마다 그 경기장을 두르는 칸 네모. 그려진 땅에서 잰다."""
    ground = land.make(d)[1]
    return [land.bounds(plan.field(d, ground, s)) for s in dict.fromkeys(s["start"] for s in d["stages"])]


def eyes(d: dict) -> dict:
    """뒤의 경기장을 밝힐 자리. 그 단계가 열릴 때 8번이 여기에 시야 유닛을 만든다. 미리 놓아 둘 컴퓨터 자리가 따로 필요 없다."""
    if d["rules"]["sight"] != "arena" or len({s["start"] for s in d["stages"]}) < 2:
        return {}
    out = {}
    for k, (x, y, w, h) in enumerate(arenas(d)[1:], 2):
        spots = [(min(a, x + w - 1), min(b, y + h - 1)) for b in range(y + 7, y + h + 7, 14) for a in range(x + 7, x + w + 7, 14)]
        out.update({f"eye{k}_{i}": (*at, 1, 1) for i, at in enumerate(dict.fromkeys(spots), 1)})
    if len(out) > 150:
        raise ValueError("뒤의 경기장이 너무 넓어 다 못 밝힙니다. 경기장을 줄이거나 rules.sight 를 own 으로 하세요")
    return out


def rooms(d: dict) -> dict:
    """레시피가 만드는 로케이션 이름과 칸 네모. arena1~ 은 땅을 그린 뒤에야 안다."""
    out = {**d["places"], **{f"shop{i}": (*at, *d["shop"]["size"]) for i, at in enumerate(d["shop"].get("at", [])[:d["players"]], 1)},
           **{f"spot{k}": (b["at"][0] - 1, b["at"][1] - 1, 3, 3) for k, b in enumerate(d["shop"]["beacons"], 1)}, **eyes(d)}
    if any(f["how"] == "hunt" for s in d["stages"] for f in s["foes"]):
        x, y, _, _ = d["places"][d["stages"][0]["start"]]
        out["hunt"] = (x, y, 3, 3)
    return out


def check_extra(extra: dict, d: dict, stats: dict) -> None:
    names = {row["name"] for row in stats.values()}
    (width, height), ours = d["size"], {"arena1", *rooms(d)}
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
    body = [f'\tShow Portrait("{d["roles"][d["crew"][0]["role"]]["unit"]}", 0);\n']
    for line in d["text"]["briefing"]:
        # 글자 수만큼 읽을 시간을 준다. 글보다 조금 길게 쉬어 다음 글과 겹치지 않는다.
        line = plain(fill(line, **values(d)))
        ms = 3000 + 90 * len(line)
        body.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    out.append(who + "".join(body) + "}")
    return scmap.TRIGGER_SEP.join(out)


# --- 조립 ---

def lock_everything(cli, d: dict) -> None:
    """업그레이드·기술·생산을 모두 막는다. 쓰는 것은 부른 쪽이 다시 연다.

    생산을 막아도 트리거의 Create Unit 은 된다. 사람 쪽 생산을 막아 두고 그 유닛을
    트리거로 만드는 유즈맵이 여럿이다.
    영웅은 기술을 연구하지 않아도 쓰지만 여기서 막으면 못 쓴다. 마인은 설계가 바랄 때만 연다.
    """
    on = {MINES: "all"} if d["rules"]["mines"] else {}
    if any(f["how"] == "burrow" for s in d["stages"] for f in s["foes"]):
        on[BURROW] = "8"
    for up in range(61):
        cli.edit("upgrade", "set", cli.path, str(up), "--max-level", "0", "--start-level", "0")
    for tech in range(44):
        who = on.get(tech, "none")
        cli.edit("tech", "set", cli.path, str(tech), "--available", who, "--researched", who, "--uses-default", "none")
    for unit in range(228):
        cli.edit("unitdef", "set", cli.path, str(unit), "--buildable", "none", "--uses-default", "none")


def open_upgrades(d: dict) -> dict[int, dict]:
    """맵에서 여는 업그레이드 번호 -> shop 의 줄."""
    return {k: v for i in range(d["players"]) for k, v in plan.upgrades(d, i).items()}


def inspect(d: dict, stats: dict, others=()) -> tuple[dict, land.Ground]:
    """셈하지 않고 알 수 있는 잘못을 모두 찾는다. (유닛 번호, 그려진 땅) 을 돌려준다. 알려 줄 것은 d["_tell"] 에 더한다.

    한 가지가 틀려도 나머지를 마저 봐서, 고칠 것을 한 번에 다 알려 준다.
    """
    why = {"players, reward, shop, stages": plan.check_rules(d)}
    ids, ground, tell = {}, None, plan.advice(d)
    try:
        ids = resolve(d, stats)
        d["_labs"] = labs(d, stats, ids)
    except plan.Rejected as e:
        why.update(e.why)
        d.setdefault("_air", set())
        d["_labs"] = [{}] * d["players"]
    where = "palette, terrain, places, decor, shop"
    why[where] = land.faults(d)
    if not why[where] and not why["players, reward, shop, stages"]:
        big = max([stats[str(i)]["body"][0] + stats[str(i)]["body"][2] for role, i in ids.items() if role not in d["_air"]], default=32)
        ground = land.make(d)[1]
        why[where], more = plan.check_terrain(d, ground, 1 + big // 32, lambda x, y, name: scmap.footprint_cells(x, y, *plan.FEET[name]))
        tell += more
    why["text 와 stages 의 title, tip"], more = plan.check_text(d)
    tell += more
    why["sounds"] = [f"sounds.{k}: 설치본에 {v} 가 없습니다. splash-cli has-asset 으로 있는 소리를 찾아 적으세요" for k, v in d["sounds"].items() if not heard(v)]
    same = plan.check_fresh(d, os.path.join(HERE, "examples"), others)
    why["닮은 곳"] = [] if "similar" in d["bend"] else same
    d["_tell"] = list(dict.fromkeys(d["_tell"] + tell + (same if "similar" in d["bend"] else [])))
    if any(why.values()):
        raise plan.Rejected(why)
    return ids, ground


def heard(path: str) -> bool:
    """스타에 원래 있는 소리인가. 없으면 게임에서 조용히 안 난다."""
    return subprocess.run([scmap.find_cli(), "has-asset", scmap.find_install(), path], capture_output=True, stdin=subprocess.DEVNULL).returncode == 0


def ring(d: dict, stats: dict, ids: dict, ground) -> balance.Arena:
    return balance.Arena(stats, d, ids, ground.walk, lambda unit, kind: plan.EXTRA.get((unit, kind), (0, 0, 0, None))[3])


def measure(d: dict, stats: dict, ids: dict, ground, seeds: int = 16) -> dict:
    """난이도와 고르는 재미를 모의로 잰다."""
    return balance.survey(ring(d, stats, ids, ground), seeds)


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


def set_damage(cli, d: dict, stats: dict, ids: dict) -> None:
    """무기 피해는 CLI 에 고치는 명령이 없어 UNIx 표에 직접 적는다. 나머지 바이트는 그대로 둔다."""
    rows = {g: spec["stats"] for role, spec in d["roles"].items() if {"damage", "bonus"} & set(spec.get("stats", {})) for g in guns(stats, ids[role])}
    if not rows:
        return
    body = bytearray(chunks(cli.path)[b"UNIx"])
    for g, row in rows.items():
        for at, key in ((3648, "damage"), (3908, "bonus")):
            if key in row:
                struct.pack_into("<H", body, at + g * 2, row[key])
    for role, uid in ids.items():               # 포탑과 탄의 기본값도 꺼야 그 무기의 피해가 먹는다
        if guns(stats, uid) & set(rows):
            for part in holders(stats, uid)[1:]:
                body[part] = 0
    raw, packed = cli.path + ".raw.chk", cli.path + ".packed.scx"
    try:
        cli.run("chk", cli.path, raw)
        with open(raw, "rb") as f:
            data = bytearray(f.read())
        at = data.index(b"UNIx" + struct.pack("<I", len(body))) + 8
        data[at:at + len(body)] = body
        with open(raw, "wb") as f:
            f.write(data)
        cli.run("roundtrip", raw, packed)
        os.replace(packed, cli.path)
    finally:
        for path in (raw, packed):
            if os.path.exists(path):
                os.unlink(path)


def differences(path: str, d: dict, stats: dict, ids: dict) -> list[str]:
    """설계(와 모의가 쓴 값)가 맵에 그대로 들어갔는지. 다른 것을 한 줄씩 적는다."""
    c, out = chunks(path), []
    unix, upgrades, tops, trig_ = c[b"UNIx"], c[b"UPGx"], c[b"PUPx"], c[b"TRIG"]

    def same(what, want, got):
        if want != got:
            out.append(f"{what}: 설계는 {want}, 맵은 {got}")

    for role, spec in d["roles"].items():
        uid, row, gun = ids[role], stats[str(ids[role])], balance.gun_of(stats, ids[role])
        want = balance.fighter(stats, uid, spec.get("stats"))
        if unix[uid]:                           # 기본값을 따르면 게임은 설치본 값을 쓴다
            got = row["hp"], row["shields"], row["armor"]
        else:
            got = (struct.unpack_from("<I", unix, 228 + uid * 4)[0] / 256,
                   struct.unpack_from("<H", unix, 1140 + uid * 2)[0], unix[1596 + uid])
            if gun:
                own = spec.get("stats", {})
                same(f"{role} 의 무기 피해와 강화마다 느는 피해", (own.get("damage", gun["damage"]), own.get("bonus", gun["bonus"])),
                     tuple(struct.unpack_from("<H", unix, at + gun["number"] * 2)[0] for at in (3648, 3908)))
        for what, a, b in zip(("hp", "shields", "armor"), (want["hp"], want["sh"], want["armor"]), got):
            same(f"{role}({spec['unit']}) 의 {what}", a, b)
    for up, line in open_upgrades(d).items():
        price = [struct.unpack_from("<H", upgrades, 62 + 122 * k + up * 2)[0] for k in range(6)]
        same(f"업그레이드 {up} 의 끝 단계와 처음 단계", (line["max"], line["start"]), (tops[24 * 61 + up], tops[25 * 61 + up]))
        same(f"업그레이드 {up} 의 값과 시간", (0, [line["price"], line["step"], 0, 0, 0, 0]), (upgrades[up], price))
    made: Counter = Counter()                   # 8번이 만드는 적 (유닛, 수)
    for at in range(0, len(trig_), 2400):
        for k in range(64):
            act = trig_[at + 320 + k * 32:at + 352 + k * 32]
            if act[26] in (11, 44) and struct.unpack_from("<I", act, 16)[0] == 7:
                made[struct.unpack_from("<H", act, 24)[0], act[27]] += 1
    want = Counter((ids[f["role"]], n) for s in d["stages"] for f in s["foes"] for _ in f["at"] for _, n in plan.steps(d, f))
    for (uid, count), n in (want - made).items():
        out.append(f"{stats[str(uid)]['name']} {count}마리를 만드는 트리거가 {n}개 모자랍니다")
    return out


def keep_land(out: str, d: dict) -> str:
    """거절된 설계의 지형만 담은 맵. 눈으로 보는 데만 쓴다."""
    path = re.sub(r"\.scx$", "", out, flags=re.I) + "-REJECTED.scx"
    with open(path, "wb") as f:
        f.write(land.make(d)[0])
    cli = scmap.Cli(path, scmap.find_install())
    cli.set_map_name("거절된 설계 (쓰지 마세요)", "지형을 보려고 남긴 맵입니다. 할 수 없습니다.")
    for name, box in d["places"].items():
        cli.edit("location", "add", path, *tiles_to_px(box), "--name", name)
    x, y = land.cell(d["places"][d["stages"][0]["start"]])
    cli.place("Start Location", x, y, owner=1, check=False)
    return path


def tiles_to_px(box) -> list[str]:
    x, y, w, h = box
    return [str(v * 32) for v in (x, y, x + w, y + h)]


def build(out: str, d: dict, stats: dict, extra: dict | None = None, others=()) -> dict:
    """검사를 거친 설계로 맵을 만든다. 난이도는 부르는 쪽이 measure 로 먼저 잰다."""
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    ids, ground = inspect(d, stats, others)
    extra = extra or parse_extra()
    check_extra(extra, d, stats)
    roles, n, text, rules = d["roles"], d["players"], d["text"], d["rules"]
    boxes = arenas(d)
    tmp = out + ".part.scx"
    try:
        with open(tmp, "wb") as f:
            f.write(land.make(d)[0])
        cli = scmap.Cli(tmp, scmap.find_install())
        lock_everything(cli, d)
        cli.set_map_name(fill(text["title"], **values(d)),
                         fill(text["description"], **values(d)).replace("\n", "\r\n"))
        scmap.setup_usemap_players(cli, n, [8], "terran", "zerg")
        for f, key in ((1, "players"), (2, "foes")):
            cli.edit("force", "set", tmp, str(f), "--name", fill(text["forces"][key], **values(d)))
        for name, box in ((*[(f"arena{k}", b) for k, b in enumerate(boxes, 1)], *rooms(d).items(), *extra["locations"])):
            cli.edit("location", "add", tmp, *tiles_to_px(box), "--name", name)
        if any(f["how"] == "burrow" for s in d["stages"] for f in s["foes"]):
            cli.edit("preset", "set", tmp, "0", "--burrowed", "on")       # CLI 는 0부터, 트리거는 1부터 센다

        # 능력치. 하나라도 정한 유닛은 기본값이 꺼지므로 나머지 칸도 설치본 값으로 채운다.
        for role, spec in roles.items():
            args = []
            if spec.get("stats") or role in text.get("names", {}):
                row = dict(stats[str(ids[role])], **spec.get("stats", {}))
                args = ["--default", "off"]
                for key, opt in (("hp", "--hp"), ("shields", "--shields"), ("armor", "--armor"),
                                 ("minerals", "--minerals"), ("gas", "--gas"), ("build_time", "--build-time")):
                    args += [opt, str(row[key])]
            if role in text.get("names", {}):
                args += ["--name", fill(text["names"][role], **values(d))]
            if args:
                cli.edit("unitdef", "set", tmp, str(ids[role]), *args)
        cli.edit("unitdef", "sync-weapons", tmp, cli.install)
        for up, line in open_upgrades(d).items():
            cli.edit("upgrade", "set", tmp, str(up), "--default-costs", "off",
                     "--minerals", str(line["price"]), "--mineral-factor", str(line["step"]), "--gas", "0",
                     "--gas-factor", "0", "--time", "0", "--time-factor", "0",
                     "--max-level", str(line["max"]), "--start-level", str(line["start"]))
            for i in range(n):                  # 같은 건물을 쓰지만 이 강화가 안 듣는 유닛을 모는 사람에게는 버튼을 닫는다
                lab = plan.LABS.get(up, ("",))[0]
                if up not in plan.upgrades(d, i) and lab in {b[0] for b in plan.buildings(d, i)}:
                    cli.edit("upgrade", "set", tmp, str(up), "--player", str(i + 1), "--max-level", "0", "--start-level", "0")

        x, y, w, h = d["places"][d["stages"][0]["start"]]
        for p in range(1, n + 1):
            cli.place("Start Location", x + w * p // (n + 1), y + h // 2, owner=p, check=False)
        x, y = land.cell(d["places"][d["stages"][0]["foes"][0]["at"][0]])
        cli.place("Start Location", x, y, owner=8, check=False)
        first = len(cli.units())
        for p in range(1, n + 1):
            for name, bx, by in plan.buildings(d, p - 1):
                # place() 는 지을 수 있는 가까운 자리로 옮겨 겹칠 수 있다. 바닥만 깔고 자리는 그대로 쓴다.
                cli.stamp_footprint(name, bx, by)
                cli.place(name, bx, by, owner=p, check=False)
        for i in range(first, len(cli.units())):
            cli.edit("unit", "set", tmp, str(i), "--invincible", "on")
        for k, b in enumerate(d["shop"]["beacons"], 1):
            cli.place("Terran Beacon", *b["at"], owner=12, check=False)
            if not scmap.place_price_mineral(cli, b["at"][0] + 3, b["at"][1], b["price"]):
                raise plan.Rejected({"shop": [f"beacons {k}번째 옆에 값을 보여 줄 미네랄을 놓을 자리가 없습니다. 벽에서 더 떼세요"]})
        if rules["sight"] == "arena":           # 지금 싸우는 곳만 밝힌다. 뒤의 경기장은 그 단계가 열릴 때 밝아진다
            scmap.reveal_rect(cli, n, *boxes[0])
        for unit, x, y, owner in extra["units"]:
            cli.place(unit, x, y, owner=owner)

        # 얹은 것이 쓰는 유닛은 변수로 쓰지 않는다
        taken = {unit for unit, *_ in extra["units"]} | {name for i in range(n) for name, _, _ in plan.buildings(d, i)} | set(re.findall(r'"([^"]+)"', "\n".join(extra["triggers"])))
        slots = dict(zip(SLOTS + FREE, (u for u in SHELVES if u not in taken)))
        parts = [triggers(d, slots)] + [fill_extra(x, d, slots) for x in extra["triggers"]]
        cli.apply_triggers(scmap.TRIGGER_SEP.join(parts))
        cli.apply_briefing(briefing(d))
        fix_names.apply(tmp)
        set_damage(cli, d, stats, ids)
        spawn_spots.nudge(tmp)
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
    ap.add_argument("--quick", action="store_true", help="--check 에서 모의를 빼고 지형·글·숫자만 본다")
    ap.add_argument("--stage", type=int, metavar="번호", help="--check 에서 그 단계 하나만 강화 조합별로 본다")
    ap.add_argument("--against", action="append", default=[], metavar="설계", help="앞서 만든 설계. 이것과도 닮았는지 본다. 여러 번 줄 수 있다")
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
        ids, ground = inspect(d, stats, args.against)
        notes = d["_tell"]
        if args.stage:
            if not 1 <= args.stage <= len(d["stages"]):
                raise ValueError(f"단계는 1~{len(d['stages'])} 입니다")
            arena = ring(d, stats, ids, ground)
            for arena.people in plan.sizes(d):
                print(f"== {arena.people}명\n" + balance.probe(arena, args.stage - 1))
            return 0
        if not args.quick:
            found = measure(d, stats, ids, ground)
            print(balance.table(found, d))
            why, more = balance.problems(found, d)
            notes = notes + more
            if why:
                raise plan.Rejected({"난이도 (goal, stages 의 count, roles 의 stats)": why})
        print("\n".join(f"알림: {x}" for x in dict.fromkeys(notes)))
        print("지형, 글, 숫자는 걸리는 것이 없습니다. 난이도는 --quick 없이 재세요." if args.quick else "걸리는 것이 없습니다.")
        if args.out:
            build(args.out, d, stats, extra, args.against)
            print(f"만들었습니다: {args.out}\n그림으로 뽑아 NOTES 의 '눈으로 볼 것'을 확인하세요.")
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
