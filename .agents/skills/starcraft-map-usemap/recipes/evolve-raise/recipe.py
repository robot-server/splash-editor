#!/usr/bin/env python3
"""세포 하나로 시작해 먹은 동물을 따라 진화하는 협동 키우기 유즈맵의 기본 골격.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design examples/swamp/design.json out.scx

이 파일에는 놀이의 규칙과 트리거 기술, 최소 품질 검사만 있다. 구도, 진화 갈래, 유닛, 수치, 글은 설계가 정한다.
설계를 새로 쓰는 순서는 NOTES.md 에 있다. examples/ 는 보고 배우는 것이지 기본값이 아니다.
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import math
import os
import re
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
sys.path.insert(0, HERE)
import scmap  # noqa: E402
import spec  # noqa: E402
import terrain  # noqa: E402
from scmap import CliError  # noqa: E402

NURSE, WILD, SHOW = "Player 7", "Player 8", "Player 12"     # 건물을 맡아 두는 쪽, 야생, 표지판
ME = "Current Player"
CELL, SPLIT, SPLITTING = "Zerg Hydralisk", "Zerg Lurker", "Zerg Lurker Egg"
MESSENGER, EYE, HIVE, LARVA = "Terran Civilian", "Zerg Overlord", "Zerg Hive", "Zerg Larva"
# 스타게이트 버튼이 신호다. 나온 유닛은 바로 지우고 그 일을 한다.
BUTTONS = {"evolve": ["Protoss Scout", "Protoss Carrier"], "breed": ["Protoss Corsair"], "fuse": ["Protoss Arbiter"]}
# 업그레이드는 갈래의 유닛이 쓰는 것만 그 건물에서 연다. 3단계에서 시작하므로 요구 건물이 없다.
FAMILIES = {(0, 7): "Terran Engineering Bay", (1, 8): "Terran Armory", (3, 10): "Zerg Evolution Chamber",
            (3, 11): "Zerg Evolution Chamber", (5, 13): "Protoss Forge"}
# 능력치는 그대로 두고 이름만 짓는 것: 유닛과 theme.names 의 칸
NAMED = {MESSENGER: "messenger", HIVE: "hive", EYE: "nest", "Terran Beacon": "sign", "Terran Flag Beacon": "well",
         "Protoss Stargate": "hive"}
START_LEVEL = 3
LAB = (18, 9)                                 # 사람마다 하나씩 있는 건물 터의 크기 (타일)
LAB_PLAN = {"Protoss Stargate": (0, 0), "Zerg Hive": (0, 5), "Protoss Fleet Beacon": (8, 0),
            "Protoss Arbiter Tribunal": (12, 0), "Terran Engineering Bay": (8, 5), "Terran Armory": (12, 3),
            "Zerg Evolution Chamber": (15, 5), "Protoss Forge": (8, 3)}
LAB_PYLONS = ((5, 0), (5, 2), (5, 4), (5, 6), (12, 6))
TRIGGER_NAMES = {
    "Lurker Egg": "Zerg Lurker Egg", "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Tank)",
    "Rhynadon (Badlands Critter)": "Rhynadon (Badlands)", "Bengalaas (Jungle Critter)": "Bengalaas (Jungle)",
    "Scantid (Desert Critter)": "Scantid (Desert)", "Kakaru (Twilight Critter)": "Kakaru (Twilight)",
    "Ragnasaur (Ashworld Critter)": "Ragnasaur (Ash World)",
    "Ursadon (Ice World Critter)": "Ursadon (Ice World)",
    "Protoss Dark Templar (Hero)": "Dark Templar (Hero)", "Raszagal (Corsair)": "Raszagal (Dark Templar)",
    "Gerard DuGalle (BattleCruiser)": "Gerard DuGalle (Ghost)",
}
PRICE_TAG = "Mineral Field (Type 1)"          # 발판 옆에 놓는 값 표시. 남은 양이 값이다
EYE_REACH = 7                                 # 리빌러(시야 10) 하나로 발판까지 다 보이는 거리 (타일)
LURKER_TECH = 32
# 일부러 막는 기술과 까닭: 마인(3)은 값싼 새끼 하나로 큰 동물 셋을 잡게 해 준다. 시즈 모드(5)는 다른 유닛으로 바뀌어 죽은 것으로 세어진다. 은신(10)과 버로우(11)는
# 야생에 탐지가 없어 숨기만 하면 다치지 않는다. 배운 맵도 버로우와 시즈 모드를 사람에게 막아 두었다.
BLOCKED_TECH = {3, 5, 10, 11}
SCARAB_WEAPON, REAVERS = 82, ("Protoss Reaver", "Warbringer (Reaver)")
# 연구 없이 쓰는 기술이 있는 유닛. "사용 불가" 로 두면 못 쓰므로 이 유닛을 쓰면 그 기술을 연다.
NATIVE_TECH = {"Sarah Kerrigan (Ghost)": (1, 10), "Samir Duran (Ghost)": (1, 10), "Alexei Stukov (Ghost)": (1, 10),
               "Infested Duran": (1, 10, 16), "Jim Raynor (Vulture)": (3,), "Edmund Duke (Tank Mode)": (5,),
               "Jim Raynor (Marine)": (0,), "Gui Montag (Firebat)": (0,), "Tassadar (Templar)": (19, 20),
               "Aldaris (Templar)": (19, 20), "Infested Kerrigan (Infested Terran)": (16, 17, 19),
               "Hunter Killer (Hydralisk)": (11,), "Torrasque (Ultralisk)": (11,), "Devouring One (Zergling)": (11,)}

LOOPS = 12                                    # 하이퍼 트리거가 1초에 도는 바퀴 수 (Fastest, 2프레임마다)
ROWS = 23                                     # 야생의 줄 수와 단계 수를 더해 이만큼까지. 줄마다 죽음 수 칸을 하나 쓴다
BEAT = 48                                     # 되풀이하는 일(치료, 배회)은 이 바퀴 안에서 나눠 한다
ENDING = 5 * LOOPS                            # 승패 글을 읽을 시간
CHOOSE_SECONDS = 60                           # 이만큼 안 고르면 첫 자리로 정한다

# 값은 이 맵에 나올 수 없는 건물과 유닛의 죽음 수에 적는다. 빈자리, 나간 사람, P9~P12 의 죽음 수는 게임이 바꿔 주지 않으므로
# 남의 칸에 적을 때는 그 사람이 있는지 먼저 본다. 있다는 표시는 컴퓨터인 P7 의 칸에 둔다 (n번 자리는 SLOTS 의 n번째).
SLOTS = ["Terran Machine Shop", "Terran Comsat Station", "Terran Nuclear Silo", "Terran Control Tower",
         "Terran Covert Ops", "Terran Physics Lab", "Terran Science Facility", "Terran Academy", "Terran Starport", "Terran Factory",
         "Terran Barracks", "Terran Refinery", "Terran Bunker", "Terran Supply Depot",
         "Terran Missile Turret", "Terran Command Center", "Protoss Nexus", "Protoss Gateway",
         "Protoss Photon Cannon", "Protoss Assimilator",
         "Protoss Observatory", "Protoss Robotics Facility", "Protoss Shield Battery", "Protoss Cybernetics Core",
         "Protoss Templar Archives", "Protoss Citadel of Adun",
         "Protoss Robotics Support Bay", "Zerg Spawning Pool", "Zerg Spire",
         "Zerg Queen's Nest", "Zerg Nydus Canal", "Zerg Extractor", "Zerg Hatchery",
         "Zerg Lair", "Zerg Greater Spire", "Zerg Hydralisk Den", "Zerg Defiler Mound", "Zerg Creep Colony",
         "Zerg Ultralisk Cavern", "Terran Dropship", "Terran Science Vessel", "Terran Valkyrie", "Protoss Shuttle",
         "Protoss Observer"]


def load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def merge(base: dict, over: dict) -> dict:
    """바꿀 칸만 적은 파일을 설계에 덮는다. "wild+" 처럼 + 를 붙인 칸은 목록 끝에 더한다."""
    out = copy.deepcopy(base)
    for key, value in over.items():
        if key.endswith("+"):
            out[key[:-1]] = out[key[:-1]] + value
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge(out[key], value)
        else:
            out[key] = value
    return out


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return {row["name"]: {**row, "id": int(n)} for n, row in json.loads(proc.stdout).items()}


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


def load_land(design: dict, where: str):
    """설계의 지형 파일. TILESET, SIZE, land(x, y), floor(x, y) 를 내놓아야 한다."""
    path = os.path.join(where, design["terrain"])
    spec = importlib.util.spec_from_file_location("land_" + str(abs(hash(path))), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    lost = [k for k in ("TILESET", "SIZE", "VOID", "RIM", "land", "floor") if not hasattr(mod, k)]
    if lost:
        raise ValueError(f"{design['terrain']}: 지형 파일에 없습니다: {', '.join(lost)}. NOTES.md 의 '지형 파일' 표를 보세요")
    return mod


# --- 설계 읽기 ---

def forms(design: dict) -> dict[str, dict]:
    """진화할 수 있는 모습 전부. 갈래 번호(1부터), 단계(0부터)를 붙인다. 조합으로 나오는 모습은 맨 끝 단계다."""
    out = {}
    for k, line in enumerate(design["lines"], 1):
        steps = line["stages"] + ([line["fuse"]] if line.get("fuse") else [])
        for s, form in enumerate(steps):
            out[form["id"]] = {**form, "line": k, "stage": s, "fused": s == len(line["stages"])}
    for row in design.get("options", {}).get("eud_forms", {}).get("forms", []):      # 선택 항목이 정한 속도와 사거리
        if row["id"] in out:
            out[row["id"]] |= {key: row[key] for key in ("speed", "range") if key in row}
    return out


def stage_count(design: dict) -> int:
    return len(design["lines"][0]["stages"])


def body(stats: dict, form: dict) -> str:
    return trigger_name(find_unit(stats, form["unit"])["name"])


def family(stats: dict, form: dict) -> tuple[int, int]:
    """이 유닛의 방어 업그레이드와 공격 업그레이드 번호."""
    row = find_unit(stats, form["unit"])
    by_id = {r["id"]: r for r in stats.values()}
    gun = row if row["ground_weapon"] < 130 else by_id.get(row["subunit1"], row)
    return row["armor_upgrade"], gun["ground_dmg_upgrade"]


def births(design: dict) -> list[dict]:
    return [z for z in design["zones"] if z.get("births")]


def wild_id(row: dict) -> str:
    return f"{row['form']} in {row['zone']}"


THEME = {
    "title": "", "description": "", "forces.people": "", "forces.wild": "", "choose": "zones", "picked": "zone line",
    "how_eat": "", "how_clone": "clone", "how_line": "clones", "danger": "", "last_meal": "name left",
    "evolved_first": "name", "how_buttons": "evolve breed", "evolved": "name", "bred": "name", "fused": "name",
    "no_evolve": "", "no_fuse": "needs", "boss_hint": "", "gate_in": "", "gate_out": "", "spring": "",
    "dead": "", "dead_ask": "seat revive", "revived": "", "lost": "", "win": "", "objectives": "", "board": "",
    "need_item": "name count", "need_join": "",
}
TEXT_LIMIT = 260                              # 한 번에 띄우는 글자 수. 넘으면 화면에서 다 못 읽는다
COLORS = {2: "기본색", 3: "노랑", 4: "흰색", 6: "빨강", 7: "초록"}      # 게임 안 글에 쓰는 색 코드


def check_theme(design: dict) -> None:
    theme, lost, bad = design["theme"], [], spec.Faults()
    for key in THEME:
        value = theme
        for part in key.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        if not isinstance(value, str) or (not value.strip() and key != "need_join"):
            lost.append(key)
        elif len(value) > TEXT_LIMIT:
            bad.add("글", f"theme.{key}", f"글이 너무 깁니다 ({len(value)}자, {TEXT_LIMIT}자까지)")
    want = ["cell", "splitting", "split", "plankton", "messenger", "boss", "nest", "hive", "sign", "well", "evolve1", "breed",
            *forms(design), *(["evolve2"] if stage_count(design) > 2 else []),
            *(["fuse"] if design["lines"][0].get("fuse") else []), *(["guard"] if design["boss"].get("guards") else [])]
    lost += [f"names.{k}" for k in want if not theme.get("names", {}).get(k)]
    lost += [f"zone_names.{z['id']}" for z in design["zones"] if not theme.get("zone_names", {}).get(z["id"])]
    lost += [f"events.{r['say']}" for r in design["wild"] if r.get("say") and not theme.get("events", {}).get(r["say"])]
    if not theme.get("briefing"):
        lost.append("briefing")
    for key in lost:
        bad.add("글", f"theme.{key}", "빈 글입니다. NOTES.md 의 '글 칸' 표를 보고 쓰세요")
    known = {*text_values(design), "zones", "zone", "line", "name", "food", "seat", "needs", "count"}
    if not lost and design["lines"][0].get("fuse"):
        shown = set(re.findall(r"\d+", names_of(design)["fuse"]))
        if hidden := [k for k, n in fuse_needs(design).items() if n and str(n) not in shown]:
            bad.add("글", "theme.names.fuse", "합치는 데 몇 마리가 드는지 버튼에서 안 보입니다. 이름에 넣으세요: "
                    + ", ".join(f"{{{k}}}" for k in hidden))
    goal = theme.get("objectives", "")
    if isinstance(goal, str) and goal.strip() and (dull := [name for c, name in ((3, "제목은 노랑"), (7, "이기는 조건은 초록"), (6, "지는 조건은 빨강"))
                                                            if chr(c) not in goal]):
        bad.add("글", "theme.objectives", f"색이 모자랍니다: {', '.join(dull)}. \\u0003 노랑, \\u0007 초록, \\u0006 빨강, \\u0002 기본색")
    for key, text in every_text(theme, "theme") + every_text(design.get("options", {}), "options"):
        if odd := sorted({ord(c) for c in text if ord(c) < 32 and c != "\n"} - set(COLORS)):
            bad.add("글", key, f"안 쓰는 색 코드입니다: {', '.join(f'{c:#04x}' for c in odd)}. 쓰는 것은 "
                    + ", ".join(f"{c:#04x} {name}" for c, name in COLORS.items()))
        for word, mark in re.findall(r"\{([^{}|]*)\|?([^{}]*)\}", text):
            if word not in known or mark not in ("", *"이가을를은는과와로"):
                bad.add("글", key, f"모르는 칸이 있습니다: {{{word}{'|' + mark if mark else ''}}}. "
                        "조사는 이 가 을 를 은 는 과 와 로 가운데 하나입니다")
        if re.search(r"[을를이가은는과와]\([을를이가은는과와]\)", text):
            bad.add("글", key, "조사를 괄호로 쓰지 않습니다. {name|을} 처럼 적으세요")
    bad.stop()


def every_text(value, path: str) -> list[tuple[str, str]]:
    if isinstance(value, str):
        return [(path, value)]
    if not isinstance(value, (dict, list)):
        return []
    inner = value.items() if isinstance(value, dict) else enumerate(value)
    return [t for k, v in inner for t in every_text(v, f"{path}.{k}" if isinstance(value, dict) else f"{path}[{k}]")]


def check_design(design: dict, stats: dict) -> None:
    """설계가 이 놀이의 규칙을 지키는지 본다. 고칠 칸과 까닭을 모두 모아 알려 주고 멈춘다."""
    spec.check_format(design)
    import moves
    spec.gather(lambda: check_rules(design), lambda: check_units(design, stats), lambda: check_theme(design),
                lambda: moves.check(design, stats))


def check_rules(design: dict) -> None:
    bad = spec.Faults()
    no = lambda where, why: bad.add("규칙", where, why)
    seats, lines, zones = design["seats"], design["lines"], {z["id"]: z for z in design["zones"]}
    if not 4 <= len(lines) <= 12:
        no("lines", f"진화 갈래가 {len(lines)}개입니다. 4~12개로 하세요. 적으면 무엇을 먹을지 고를 것이 없습니다")
    counts = {len(ln["stages"]) for ln in lines}
    if counts - {2, 3} or len(counts) > 1:
        no("lines[].stages", f"단계 수가 {sorted(counts)} 입니다. 모든 갈래의 단계 수를 2 나 3 으로 똑같이 하세요. "
                             "다르면 어떤 갈래에서는 진화 버튼이 쓸모없습니다")
    fused = {bool(ln.get("fuse")) for ln in lines}
    if len(fused) > 1:
        no("lines[].fuse", "모든 갈래에 넣거나 모두 빼세요. 섞이면 조합 버튼이 쓸모없는 갈래가 생깁니다")
    if True in fused and "fuse" not in design["prices"]:
        no("prices.fuse", "합치는 값이 없습니다")
    for i, ln in enumerate(lines):
        if ln.get("fuse") and (len(ln["fuse"]["needs"]) != len(ln["stages"]) or sum(ln["fuse"]["needs"]) < 2):
            no(f"lines[{i}].fuse.needs", f"단계마다 하나씩 {len(ln['stages'])}개를 적고, 모두 더해 2마리 넘게 하세요")
        steps = ln["stages"] + ([ln["fuse"]] if ln.get("fuse") else [])
        for k, (low, high) in enumerate(zip(steps, steps[1:])):
            if high["hp"] <= low["hp"] or high["food"] <= low["food"]:
                no(f"lines[{i}] 의 {high['id']}", f"{low['id']} 보다 hp 와 food 가 커야 합니다. 커질수록 세지고 잡는 보람도 큽니다")
    for a, b in (("in", "back"), ("out", "arrive")):
        if max(abs(p - q) for p, q in zip(design["gate"][a], design["gate"][b])) < 5:
            no(f"gate.{b}", f"gate.{a} 와 너무 가깝습니다. 나오자마자 다시 들어가지 않게 4타일 넘게 떨어뜨리세요")
    if len(births(design)) < 2:
        no("zones[].births", "태어날 곳이 2곳 이상이어야 고를 수 있습니다")
    for i, z in enumerate(design["zones"]):
        if z.get("births") and not (0 < z.get("line", 0) <= len(lines)):
            no(f"zones[{i}].line", f"{z['id']} 에서 태어나 아무 동물도 못 먹으면 될 갈래의 번호를 1~{len(lines)} 로 적으세요")
    known, early, scary, ids = forms(design), set(), set(), []
    for i, row in enumerate(design["wild"]):
        at, ok = f"wild[{i}]", True
        if row["form"] not in known:
            no(f"{at}.form", f"진화 갈래에 없는 동물입니다: {row['form']}. 먹은 것이 되는 놀이라 갈래에 있는 것만 삽니다: {', '.join(known)}")
            ok = False
        if row["zone"] not in zones:
            no(f"{at}.zone", f"없는 구역입니다: {row['zone']}. 있는 구역: {', '.join(zones)}")
        if len(row["count"]) != seats or max(row["count"]) < 1:
            no(f"{at}.count", f"1~{seats}명일 때의 마릿수 {seats}개를 적고 하나는 1 이상이어야 합니다")
        when = row.get("from", "start")
        if when != "start" and when.get("stage", 1) > stage_count(design):
            no(f"{at}.from", f"stage 는 {stage_count(design)} 까지입니다 (합친 우두머리는 세지 않습니다)")
        if ok and when == "start":
            if known[row["form"]]["stage"] == 0:
                early.add(known[row["form"]]["line"])
            elif min(row["count"]):
                scary.add(row["zone"])
        if wild_id(row) in ids:
            no(at, f"같은 구역에 같은 동물이 또 있습니다: {wild_id(row)}. 한 줄로 합치세요")
        ids.append(wild_id(row))
    if lost := [ln["stages"][0]["id"] for k, ln in enumerate(lines, 1) if k not in early]:
        no("wild", f"처음부터 나오는 새끼가 없어 고를 수 없는 갈래: {', '.join(lost)}. from 이 없는 줄을 넣으세요")
    if calm := [z["id"] for z in births(design) if z["id"] not in scary]:
        no("wild", f"태어나는 구역에 처음부터 나보다 센 동물이 없습니다: {', '.join(calm)}. 피해 다니다 역전하는 것이 이 놀이의 "
                   "핵심입니다. 두 번째 단계 동물을 인원마다 한 마리 넘게 넣으세요")
    if not any(r.get("from", "start") != "start" for r in design["wild"]):
        no("wild[].from", "나중에 나오는 센 동물이 없습니다. from 에 stage 나 seconds 를 적은 줄을 넣어 긴장을 올리세요")
    if design["cell"]["clones"] < 3:
        no("cell.clones", "복제는 3번 이상이어야 합니다. 적으면 약한 세포로 숨어 다니는 때가 없습니다")
    back = design["backstage"]
    for key, n in (("choices", len(births(design))), ("messengers", seats), ("revives", seats), ("labs", seats)):
        if len(back[key]) != n:
            no(f"backstage.{key}", f"{n}곳이어야 합니다 (지금 {len(back[key])}곳)")
    for path, values in (("boss.percent", design["boss"]["percent"]), ("plankton.count", design["plankton"]["count"])):
        if len(values) != seats:
            no(path, f"1~{seats}명일 때의 값 {seats}개를 적으세요 (지금 {len(values)}개)")
    prices = design["prices"]
    if len(prices["evolve"]) != max(counts) - 1:
        no("prices.evolve", f"{max(counts) - 1}개입니다 (단계 사이마다 하나)")
    if not (design["cell"]["clone_food"] < prices["breed"] < prices["evolve"][0] <= prices["evolve"][-1]):
        no("prices", "값은 복제(cell.clone_food) < 번식(breed) < 진화(evolve) 차례로 비싸야 늘릴지 키울지 고민이 됩니다")
    if len(ids) > ROWS - stage_count(design):
        no("wild", f"{len(ids)}줄은 너무 많습니다. 값을 적어 둘 칸이 모자라니 {ROWS - stage_count(design)}줄까지로 줄이세요")
    bad.stop()


def roles(design: dict) -> list[tuple[str, dict]]:
    """능력치를 적는 것 전부: (설계의 칸, 능력치). 한 종류의 능력치는 맵에 하나뿐이라 야생은 따로 없다."""
    out = [("cell", {**design["cell"], "unit": CELL, "id": "cell"}), ("plankton", {**design["plankton"], "id": "plankton"})]
    for i, line in enumerate(design["lines"]):
        out += [(f"lines[{i}].stages[{k}]", s) for k, s in enumerate(line["stages"])]
        out += [(f"lines[{i}].fuse", line["fuse"])] if line.get("fuse") else []
    out.append(("boss", {**design["boss"], "id": "boss"}))
    return out + ([("boss.guards", {**design["boss"]["guards"], "id": "guard"})] if design["boss"].get("guards") else [])


def misfit(stats: dict, rid: str, row: dict, form: dict) -> str | None:
    """이 자리에 쓸 수 없는 유닛이면 까닭."""
    name, gun = row["name"], gun_of(stats, row)
    building = bool(row["staredit_group"] & 0x10) or row["speed"] == 0
    if name in scmap.CRASHING_UNITS or row["invincible"]:
        return "놓을 수 없는 유닛입니다"
    if rid != "guard" and (building or name.endswith("(Siege Mode)")):
        return "움직이지 못합니다"
    if name in {CELL, SPLIT, "Lurker Egg", EYE, MESSENGER, LARVA, HIVE, *LAB_PLAN, "Protoss Pylon",
                *(b for v in BUTTONS.values() for b in v)}:
        return "이 맵이 다른 일에 쓰는 유닛입니다"
    if name in SLOTS:
        return "이 맵이 이 유닛의 죽음 수에 값을 적어 둡니다. 죽으면 규칙이 어긋납니다"
    if row["permanent_cloak"] or "Dark Templar" in name:
        return "숨어 있어서 상대가 때리지 못합니다"
    if name in ("Infested Terran", "Zerg Infested Terran", "Zerg Scourge"):
        return "한 번 공격하면 사라집니다"
    if name in REAVERS:
        return "스캐럽을 만들 버튼이 없습니다"
    if name == "Zerg Broodling":
        return "수명이 있어 저절로 죽을 수 있습니다"
    if rid != "plankton" and gun is None:
        return "지상을 때리는 무기가 없습니다"
    if row["flyer"]:
        return "지상만 때리는 동물이 손을 못 대서 안전하게 혼자 다 잡습니다"
    if row["destroy_score"] < 1:
        return "킬 점수가 없어 누가 잡았는지 알 수 없습니다"
    if "food" in form and rid != "plankton" and family(stats, form) not in FAMILIES:
        return "공격과 방어 업그레이드를 둘 다 받지 않습니다. 먹이를 쓸 데가 줄어듭니다"
    return None


def check_units(design: dict, stats: dict) -> None:
    """놀이가 깨지는 유닛을 까닭과 함께 막는다. 같은 유닛이나 무기를 두 번 쓰면 마지막에 적은 값만 맵에 남으므로 막는다."""
    bad, users, guns, fit = spec.Faults(), {}, {}, {}
    for path, form in roles(design):
        no = lambda why: bad.add("유닛", f"{path}.unit ({form['id']})", f"{form['unit']}: {why}")
        try:
            row = find_unit(stats, form["unit"])
        except ValueError:
            no("없는 이름입니다. NOTES.md 의 유닛 표나 splash-cli unit types 에서 고르세요")
            continue
        why = None if path == "cell" else misfit(stats, form["id"], row, form)
        gun = gun_of(stats, row)
        if why:
            no(why)
        elif row["id"] in users:
            other, first = users[row["id"]]
            diff = [f"{k} {first.get(k, 0)}/{form.get(k, 0)}" for k in ("hp", "armor", "damage", "bonus")
                    if first.get(k, 0) != form.get(k, 0)]
            no(f"{other} 이 이미 씁니다. 이름과 능력치가 종류마다 맵에 하나뿐입니다"
               + (f" (다르게 적은 것: {', '.join(diff)})" if diff else "") + ". 다른 유닛을 고르세요")
        elif gun is not None and gun in guns:
            no(f"{guns[gun]} 과 같은 무기를 씁니다. 피해가 무기마다 하나뿐입니다. 다른 유닛을 고르세요")
        elif gun is not None and "damage" not in form:
            bad.add("유닛", f"{path}.damage", f"{form['unit']} 은 무기가 있습니다. 안 적으면 게임 기본 피해가 들어갑니다")
        elif gun is None and "damage" in form:
            bad.add("유닛", f"{path}.damage", f"{form['unit']} 은 무기가 없습니다. 이 칸을 빼세요")
        else:
            fit[form["id"]] = form
        users.setdefault(row["id"], (path, form))
        if gun is not None:
            guns.setdefault(gun, path)
    for k, line in enumerate(design["lines"]):
        steps = [s for s in line["stages"] + ([line["fuse"]] if line.get("fuse") else []) if s["id"] in fit]
        if len({family(stats, s) for s in steps}) > 1:
            bad.add("유닛", f"lines[{k}]", "유닛들이 받는 업그레이드가 다릅니다. 진화하면 산 업그레이드가 소용없어지니 같은 계열로 고르세요: "
                    + ", ".join(f"{s['id']} {FAMILIES[family(stats, s)]}" for s in steps))
    bad.stop()


# --- 트리거 ---

def fuse_needs(design: dict) -> dict[str, int]:
    """합칠 때 드는 마릿수: need_<동물 id>."""
    return {f"need_{s['id']}": n for line in design["lines"] if line.get("fuse") for s, n in zip(line["stages"], line["fuse"]["needs"])}


def names_of(design: dict) -> dict[str, str]:
    """theme.names. 버튼 이름에 적은 {need_<동물 id>} 를 마릿수로 바꾼다. 먹이 값은 게임이 버튼에 보여 주지만 마릿수는 안 보여 준다."""
    needs = fuse_needs(design)
    return {k: re.sub(r"\{(need_\w+)\}", lambda m: str(needs.get(m[1], m[0])), v) for k, v in design["theme"]["names"].items()}


def text_values(design: dict) -> dict:
    """모든 글에서 쓸 수 있는 값. 이름은 id 로, 값은 clone clones breed evolve fuse revive 로, 버튼 이름은 b_ 를 붙인다."""
    names, prices, cell = names_of(design), design["prices"], design["cell"]
    return {**names, **fuse_needs(design), "clone": cell["clone_food"], "clones": cell["clones"], "breed": prices["breed"],
            "evolve": prices["evolve"][0], "evolve2": prices["evolve"][-1], "revive": prices["revive"],
            "fuse": prices.get("fuse", 0), "b_evolve": names["evolve1"], "b_evolve2": names.get("evolve2", ""),
            "b_breed": names["breed"], "b_fuse": names.get("fuse", "")}


def triggers(design: dict, stats: dict, slots: Slots) -> str:
    import moves
    theme, names, known = design["theme"], names_of(design), forms(design)
    seats, lines, prices, cell = design["seats"], design["lines"], design["prices"], design["cell"]
    people, folk = [f"Player {i}" for i in range(1, seats + 1)], theme["forces"]["people"]
    unit = {k: body(stats, f) for k, f in known.items()}
    king, plankton = body(stats, design["boss"]), body(stats, design["plankton"])
    stages = stage_count(design)
    fixed = text_values(design)
    out: list[str] = []
    add = lambda *a, **k: out.append(trig(*a, **k))

    def var(name, how, n, who=ME):
        return f'Deaths("{who}", "{slots[name]}", {how}, {n})'

    def put(name, how, n, who=ME):
        return f'Set Deaths("{who}", "{slots[name]}", {how}, {n})'

    def say(text, **kw):
        return f'Display Text Message(Always Display, "{esc(fill(text, **{**fixed, **kw}))}")'

    def have(who, what, how="At least", n=1):
        return f'Command("{who}", "{what}", {how}, {n})'

    def bring(who, what, where, how="At least", n=1):
        return f'Bring("{who}", "{what}", "{where}", {how}, {n})'

    def here(j):
        return f'Deaths("{NURSE}", "{SLOTS[j - 1]}", At least, 1)'

    def ore(how, n):
        return f'Set Resources("{ME}", {how}, {n}, ore)'

    def make(who, what, n, where):
        return f'Create Unit("{who}", "{what}", {n}, "{where}")'

    def gone(what, n="All", where="Anywhere"):
        return f'Remove Unit At Location("{ME}", "{what}", {n}, "{where}")'

    def follow(what, spot="birth"):
        return f'Move Location("{ME}", "{what}", "Anywhere", "{spot}")'

    # 자리 잡기
    homes = births(design)
    for i, p in enumerate(people, 1):
        add(p, ["Always()"],
            [f'Set Alliance Status("{q}", Allied Victory)' for q in people if q != p]
            + [f'Set Alliance Status("{NURSE}", Ally)', f'Set Alliance Status("{WILD}", Enemy)',
               put("humans", "Add", 1, WILD), ore("Set To", 0), 'Center View("choose 1")',
               f'Set Mission Objectives("{esc(fill(theme["objectives"], **fixed))}")',
               say(theme["choose"], zones=", ".join(theme["zone_names"][z["id"]] for z in homes))], keep=False)
    add(NURSE, ["Always()"], [f'Set Alliance Status("{p}", Ally)' for p in people]
        + [f'Set Alliance Status("{WILD}", Enemy)'], keep=False)
    for i, p in enumerate(people, 1):          # 바퀴마다 P8 이 하나씩 줄인다. 나가면 바로 0 이 된다
        add(p, ["Always()"], [f'Set Deaths("{NURSE}", "{SLOTS[i - 1]}", Set To, 2)'])
    add(people, ["Always()"], [put("served", "Set To", 0), gone(LARVA),
                               f'Order("{ME}", "{EYE}", "Anywhere", "nest", move)'])

    # 태어날 곳 고르기. 안 고르고 있으면 첫 자리로 보낸다
    add(people, [f"Elapsed Time(At least, {scmap.game_ticks(CHOOSE_SECONDS)})", var("line", "Exactly", 0)],
        [f'Move Unit("{ME}", "{MESSENGER}", All, "Anywhere", "choose 1")'])
    for i, p in enumerate(people, 1):
        for k, z in enumerate(homes, 1):
            spot = f"{z['id']} birth {(i - 1) % len(z['births']) + 1}"
            add(p, [bring(ME, MESSENGER, f"choose {k}"), var("line", "Exactly", 0)],
                [put("line", "Set To", z["line"]), put("age", "Set To", 0),
                 make(ME, CELL, 1, spot), ore("Set To", cell["start_food"]), f'Center View("{spot}")',
                 f'Move Unit("{ME}", "{MESSENGER}", All, "Anywhere", "messenger {i}")',
                 say(theme["picked"], zone=theme["zone_names"][z["id"]],
                     line=names[lines[z["line"] - 1]["stages"][0]["id"]])], keep=False)
    add(people, [var("line", "At least", 1)], [put("age", "Add", 1)])
    hints = [(when, theme[key]) for when, key in ((4, "how_eat"), (12, "how_clone"), (22, "danger"), (34, "how_line"))]
    if opt := moves.option(design):
        hints.append((46, opt["how"]))
    for when, hint in hints:
        add(people, [var("line", "At least", 1), var("age", "At least", when * LOOPS), var("grown", "Exactly", 0)],
            [say(hint)], keep=False)

    # 먹기: 야생의 죽음 수와 내 킬 점수를 함께 보고 누가 무엇을 잡았는지 안다. 점수가 큰 것부터 본다
    meals = {plankton: (design["plankton"]["food"], None)}
    for row in design["wild"]:
        meals[unit[row["form"]]] = (known[row["form"]]["food"], row["form"])
    score = lambda u: find_unit(stats, u)["destroy_score"]
    for u, (food, form) in sorted(meals.items(), key=lambda kv: -score(kv[0])):
        ate = [f'Deaths("{WILD}", "{u}", At least, 1)', f'Score("{ME}", Kills, At least, {score(u)})']
        took = [f'Set Deaths("{WILD}", "{u}", Subtract, 1)', f'Set Score("{ME}", Subtract, {score(u)}, Kills)']
        if food:
            took += [ore("Add", food), f'Set Score("{ME}", Add, {food}, Custom)']
        if form:                               # 세포일 때 마지막으로 먹은 것이 갈래를 정한다
            first = lines[known[form]["line"] - 1]["stages"][0]["id"]
            add(people, ate + [var("grown", "Exactly", 0)],
                took + [put("line", "Set To", known[form]["line"]), say(theme["last_meal"], name=names[first], food=food)])
        add(people, ate, took)

    # 임자를 못 찾은 점수와 죽음 수는 함께 비운다. 섬의 경비를 잡은 점수가 남으면 나중에 남의 먹이를 가로챈다
    add(people, [var("beat", "Exactly", 1, WILD)], [f'Set Score("{ME}", Set To, 0, Kills)'])

    # 복제: 러커로 다 변하면 지우고 세포 둘을 놓는다
    add(people, [have(ME, SPLIT)],
        [follow(SPLIT), gone(SPLIT, 1, "birth"), make(ME, CELL, 2, "birth"), put("births", "Add", 1)])

    # 정한 만큼 복제하면 세포가 모두 합쳐져 마지막으로 먹은 동물의 새끼가 되고, 건물을 받는다
    for i, p in enumerate(people, 1):
        for k, line in enumerate(lines, 1):
            pup = line["stages"][0]["id"]
            gifts = ["Protoss Pylon", "Protoss Stargate", FAMILIES[family(stats, known[pup])]]
            gifts += ["Protoss Fleet Beacon"] if stages > 2 else []
            gifts += ["Protoss Arbiter Tribunal"] if line.get("fuse") else []
            add(p, [var("births", "At least", cell["clones"]), var("grown", "Exactly", 0), var("line", "Exactly", k),
                    have(ME, CELL)],
                [follow(CELL), gone(CELL), gone(SPLITTING), gone(SPLIT), make(ME, unit[pup], 1, "birth"),
                 put("grown", "Set To", 1), put("stage 1", "Set To", 1, WILD), put("age", "Set To", 0)]
                + [f'Give Units to Player("{NURSE}", "{ME}", "{g}", All, "lab {i}")' for g in gifts]
                + ['Center View("birth")', say(theme["evolved_first"] + moves.said(design, pup), name=names[pup])], keep=False)
        add(p, [var("grown", "Exactly", 1), var("age", "At least", 5 * LOOPS)],
            [say(theme["how_buttons"]), f'Minimap Ping("lab {i}")'], keep=False)
    add(people, [var("grown", "Exactly", 1), var("age", "At least", 40 * LOOPS)],
        [say(theme["boss_hint"]), 'Minimap Ping("gate in")'], keep=False)

    # 버튼으로 나온 유닛이 신호다. 할 일을 찾으면 지우고 하고, 못 찾으면 값을 돌려준다
    free = var("served", "Exactly", 0)
    done = put("served", "Set To", 1)
    for s in range(stages - 1):
        button = BUTTONS["evolve"][s]
        for line in lines:
            a, b = line["stages"][s]["id"], line["stages"][s + 1]["id"]
            add(people, [free, have(ME, button), have(ME, unit[a])],
                [follow(unit[a]), gone(unit[a], 1, "birth"), gone(button, 1), make(ME, unit[b], 1, "birth"), done,
                 put(f"stage {s + 2}", "Set To", 1, WILD), say(theme["evolved"] + moves.said(design, b), name=names[b])])
        add(people, [free, have(ME, button)],
            [gone(button, 1), ore("Add", prices["evolve"][s]), done, say(theme["no_evolve"])])
    breed = BUTTONS["breed"][0]
    for k, line in enumerate(lines, 1):
        pup = line["stages"][0]["id"]
        for f in [f for f in known.values() if f["line"] == k]:
            add(people, [free, have(ME, breed), var("line", "Exactly", k), have(ME, unit[f["id"]])],
                [follow(unit[f["id"]]), gone(breed, 1), make(ME, unit[pup], 1, "birth"), done,
                 say(theme["bred"], name=names[pup])])
    add(people, [free, have(ME, breed)], [gone(breed, 1), ore("Add", prices["breed"]), done])
    if lines[0].get("fuse"):
        fuse = BUTTONS["fuse"][0]
        for k, line in enumerate(lines, 1):
            hero, needs = line["fuse"]["id"], line["fuse"]["needs"]
            steps = [(unit[st["id"]], n) for st, n in zip(line["stages"], needs) if n]
            add(people, [free, have(ME, fuse)] + [have(ME, u, "At least", n) for u, n in steps],
                [follow(steps[-1][0])] + [gone(u, n) for u, n in steps]
                + [gone(fuse, 1), make(ME, unit[hero], 1, "birth"), done,
                   say(theme["fused"] + moves.said(design, hero), name=names[hero])])
            add(people, [free, have(ME, fuse), var("line", "Exactly", k)],
                [gone(fuse, 1), ore("Add", prices["fuse"]), done, say(theme["no_fuse"], needs=needs_text(line, theme))])

    # 샘과 섬 나들목
    add(people, [bring(ME, "Men", "gate in")],
        [f'Move Unit("{ME}", "Men", All, "gate in", "island")', 'Center View("island")'])
    add(people, [bring(ME, "Men", "island")], [say(theme["gate_in"])], keep=False)
    add(people, [bring(ME, "Men", "gate out")],
        [f'Move Unit("{ME}", "Men", All, "gate out", "gate back")', 'Center View("gate back")'])
    add(people, [bring(ME, "Men", "gate back")], [say(theme["gate_out"])], keep=False)
    add(people, [bring(ME, "Men", "spring")], [say(theme["spring"])], keep=False)

    # 전멸과 부활. 가진 것이 하나도 없으면 쉬고, 동료의 심부름꾼이 내 자리에 올라오면 돌아온다
    # Command 의 At least 는 다 만들어진 유닛만 센다. 나뉘는 중인 알은 At most 0 이 아닌 것으로만 알 수 있어서,
    # 살아 있다고 먼저 적고 알도 러커도 없을 때 지운다
    add(people, ["Always()"], [put("alive", "Set To", 1)])
    add(people, [have(ME, u, "At most", 0) for u in (SPLITTING, SPLIT)], [put("alive", "Set To", 0)])
    add(people, [var("alive", "Exactly", 1)], [put("empty", "Set To", 0)])
    for u in [CELL, *unit.values()]:
        add(people, [have(ME, u)], [put("alive", "Set To", 1), put("empty", "Set To", 0)])
    add(people, [var("line", "At least", 1), var("alive", "Exactly", 0)], [put("empty", "Add", 1)])
    add(people, [var("empty", "Exactly", LOOPS), var("dead", "Exactly", 0), var("humans", "At least", 2, WILD)],
        [say(theme["dead"])])
    add(people, [var("empty", "At least", LOOPS)], [put("dead", "Set To", 1)])
    add(people, [var("dead", "Exactly", 0)], [put("living", "Set To", 3, WILD)])
    for j, q in enumerate(people, 1):
        others = [p for p in people if p != q]
        if others:
            add(others, [here(j), var("dead", "Exactly", 1, q), var("empty", "Exactly", 2 * LOOPS, q), var("dead", "Exactly", 0)],
                [say(theme["dead_ask"], seat=j), f'Minimap Ping("revive {j}")'])
            for p in others:                   # 돈을 내면 심부름꾼은 제자리로 돌아간다. 서 있으면 다음에 저절로 내게 된다
                add(p, [bring(ME, MESSENGER, f"revive {j}"), here(j), var("dead", "Exactly", 1, q),
                        var("back", "Exactly", 0, q), f'Accumulate("{ME}", At least, {prices["revive"]}, ore)'],
                    [ore("Subtract", prices["revive"]), put("back", "Set To", 1, q),
                     f'Move Unit("{ME}", "{MESSENGER}", All, "revive {j}", "messenger {people.index(p) + 1}")'])
        spot = f"{homes[0]['id']} birth {(j - 1) % len(homes[0]['births']) + 1}"
        fresh = [put("back", "Set To", 0), put("dead", "Set To", 0), put("empty", "Set To", 0),
                 f'Center View("{spot}")', say(theme["revived"])]
        add(q, [var("back", "Exactly", 1), var("grown", "Exactly", 0)],
            [make(ME, CELL, 1, spot), ore("Add", cell["start_food"])] + fresh)
        for k, line in enumerate(lines, 1):
            add(q, [var("back", "Exactly", 1), var("grown", "Exactly", 1), var("line", "Exactly", k)],
                [make(ME, unit[line["stages"][0]["id"]], 1, spot)] + fresh)

    # 승패
    for state, text, end in ((1, theme["win"], "Victory()"), (2, theme["lost"], "Defeat()")):
        add(people, [var("state", "Exactly", state, WILD)], [say(text)], keep=False)
        add(people, [var("state", "Exactly", state, WILD), var("ending", "At least", ENDING, WILD)], [end], keep=False)

    # 여기부터 P8. 사람 차례가 모두 돈 다음에 돈다
    out += wild_triggers(design, stats, slots, people, folk)
    return scmap.TRIGGER_SEP.join(out + scmap.hyper_triggers(WILD))


def wild_triggers(design, stats, slots, people, folk) -> list[str]:
    import moves
    theme, known, seats = design["theme"], forms(design), design["seats"]
    unit = {k: body(stats, f) for k, f in known.items()}
    king, plankton = body(stats, design["boss"]), body(stats, design["plankton"])
    out: list[str] = moves.triggers(design, stats)             # 야생을 만드는 트리거보다 먼저 돌아야 한다
    add = lambda *a, **k: out.append(trig(*a, **k))
    var = lambda name, how, n: f'Deaths("{WILD}", "{slots[name]}", {how}, {n})'
    put = lambda name, how, n: f'Set Deaths("{WILD}", "{slots[name]}", {how}, {n})'
    count = lambda who, what, how, n, where="Anywhere": f'Bring("{who}", "{what}", "{where}", {how}, {n})'
    roam = lambda zone: f'Run AI Script At Location("JYDg", "{zone}")'

    add(WILD, ["Always()"], [f'Set Alliance Status("{NURSE}", Enemy)', "Leaderboard Computer Players(disable)",
                             f'Leader Board Points("{esc(theme["board"])}", Custom)'], keep=False)
    add(WILD, ["Always()"], [f'Set Deaths("{NURSE}", "{SLOTS[i]}", Subtract, 1)' for i in range(seats)])
    add(WILD, ["Always()"], [put("beat", "Add", 1)])
    add(WILD, [var("beat", "At least", BEAT)], [put("beat", "Set To", 0)])
    add(WILD, [var("beat", "Exactly", 0)], [f'Modify Unit Hit Points("{folk}", "Men", 100, 0, "spring")'])
    prey = dict.fromkeys([plankton, *(unit[r["form"]] for r in design["wild"])])
    add(WILD, [var("beat", "Exactly", 1)], [f'Set Deaths("{WILD}", "{u}", Set To, 0)' for u in prey])
    add(WILD, ["Always()"], [put("roam", "Add", 1)])          # 가끔 다시 돌아다니게 한다
    for k, z in enumerate(design["zones"], 1):
        add(WILD, [var("roam", "Exactly", k * LOOPS)], [roam(z["id"])])
    add(WILD, [var("roam", "At least", 30 * LOOPS)], [put("roam", "Set To", 0)])
    for n in range(1, seats + 1):
        add(WILD, [var("humans", "Exactly", n), "Elapsed Time(At least, 3)"],
            [f'Modify Unit Hit Points("{WILD}", "{king}", {design["boss"]["percent"][n - 1]}, 0, "Anywhere")'],
            keep=False)

    # 물에 떠다니는 먹이. 자리를 돌아가며 채운다
    p = design["plankton"]
    fill_up(add, var, put, "plankton", plankton, [f"plankton {k}" for k in range(1, len(p["spots"]) + 1)],
            p["count"], p["every"], [], len(p["spots"]))
    # 야생 동물. 굴 한쪽에 사람이 있으면 다른 굴에서 나온다
    for row in design["wild"]:
        rid, u, zone = wild_id(row), unit[row["form"]], row["zone"]
        when, gate = row.get("from", "start"), []
        if when != "start":
            gate = [var(f"stage {when['stage']}", "At least", 1)] if "stage" in when else \
                [f"Elapsed Time(At least, {scmap.game_ticks(when['seconds'])})"]
            if row.get("say"):
                add(people, [g.replace(ME, WILD) for g in gate], [
                    f'Display Text Message(Always Display, "{esc(fill(theme["events"][row["say"]], **text_values(design)))}")',
                    f'Minimap Ping("{zone} den 1")'], keep=False)
        if row.get("yields"):                  # 누가 그 동물이 되면 야생에서는 더 안 나온다
            gate.append(count(folk, u, "Exactly", 0))
        for n in range(1, seats + 1):
            if not row["count"][n - 1]:
                continue
            wait = max(1, round(row["every"] * LOOPS))
            total = sum(r["count"][n - 1] for r in design["wild"] if r["form"] == row["form"])
            here = [var("humans", "Exactly", n), count(WILD, u, "At most", row["count"][n - 1] - 1, zone),
                    f'Command("{WILD}", "{u}", At most, {total - 1})',   # 구역 밖으로 끌려 나간 것도 센다
                    var(f"{rid} clock", "At least", wait)]
            for den, empty in ((1, "Exactly"), (2, "At least")):
                add(WILD, here + gate + [count(folk, "Men", empty, 0 if den == 1 else 1, f"{zone} den 1")],
                    [f'Create Unit("{WILD}", "{u}", 1, "{zone} den {den}")', put(f"{rid} clock", "Set To", 0),
                     roam(zone)])
        add(WILD, ["Always()"], [put(f"{rid} clock", "Add", 1)])
        if when == "start":                    # 시작할 때는 기다리지 않고 채운다
            add(WILD, ["Elapsed Time(At most, 12)"], [put(f"{rid} clock", "Set To", round(row["every"] * LOOPS))])

    add(WILD, [var("state", "Exactly", 0), f'Deaths("{WILD}", "{king}", At least, 1)'], [put("state", "Set To", 1)])
    add(WILD, [var("state", "Exactly", 0), var("living", "Exactly", 0), "Elapsed Time(At least, 5)"],
        [put("state", "Set To", 2)])
    add(WILD, ["Always()"], [put("living", "Subtract", 1)])
    add(WILD, [var("state", "At least", 1)], [put("ending", "Add", 1)])
    return out


def fill_up(add, var, put, gid, u, stops, counts, every, gate, burst) -> None:
    """정한 수까지 자리를 돌아가며 하나씩 채운다."""
    add(WILD, ["Always()"], [put(f"{gid} clock", "Add", 1)])
    add(WILD, ["Elapsed Time(At most, 6)"], [put(f"{gid} clock", "Set To", round(every * LOOPS))])
    for n, most in enumerate(counts, 1):
        wait = max(1, round(every * LOOPS * counts[0] / most))
        add(WILD, [var("humans", "Exactly", n), var(f"{gid} clock", "At least", wait),
                   f'Command("{WILD}", "{u}", At most, {most - 1})', *gate],
            [put(f"{gid} clock", "Set To", 0), put(f"{gid} go", "Set To", 1)])
    for k, stop in enumerate(stops):
        add(WILD, [var(f"{gid} go", "Exactly", 1), var(f"{gid} spot", "Exactly", k)],
            [f'Create Unit("{WILD}", "{u}", 1, "{stop}")', put(f"{gid} go", "Set To", 0),
             put(f"{gid} spot", "Set To", (k + 1) % len(stops))])


def needs_text(line: dict, theme: dict) -> str:
    names = theme["names"]
    return theme["need_join"].join(fill(theme["need_item"], name=names[st["id"]], count=n)
                                   for st, n in zip(line["stages"], line["fuse"]["needs"]) if n)


def briefing(design: dict) -> str:
    theme = design["theme"]
    values = text_values(design)
    who, body_ = 'Briefing("All players"){\n', [f'\tShow Portrait("{CELL}", 0);\n']
    for line in theme["briefing"]:
        line = fill(line, **values)
        ms = 2500 + 90 * len(line)
        body_.append(f'\tText Message("{esc(line)}", {ms});\n\tWait({ms + 500});\n')
    goal = esc(re.sub("[\x01-\x09]", "", fill(theme["objectives"], **values)))      # 브리핑 화면은 색이 다르게 나와 빼고 적는다
    return scmap.TRIGGER_SEP.join([f'{who}\tMission Objectives("{goal}");\n}}', who + "".join(body_) + "}"])


# --- 조립 ---

def chunk(raw: bytes, name: bytes) -> int:
    """CHK 에서 이 구역의 내용이 시작하는 곳."""
    at = 0
    while raw[at:at + 4] != name:
        at += 8 + struct.unpack_from("<I", raw, at + 4)[0]
    return at + 8


def read_chk(cli) -> bytes:
    path = cli.path + ".chk"
    try:
        cli.run("chk", cli.path, path)
        with open(path, "rb") as f:
            return f.read()
    finally:
        if os.path.exists(path):
            os.unlink(path)


def set_damage(cli, damage: dict[int, tuple[int, int]]) -> None:
    """UNIx 의 무기 피해와 업그레이드마다 오르는 피해를 적는다. CLI 에 이 명령이 없어 CHK 를 고친다."""
    chk, packed, raw = cli.path + ".chk", cli.path + ".dmg.scx", bytearray(read_chk(cli))
    base = chunk(raw, b"UNIx") + 228 * 16     # 유닛 228 종의 능력치 다음이 무기 피해, 그다음이 오르는 피해다
    for weapon, (amount, bonus) in damage.items():
        struct.pack_into("<H", raw, base + 2 * weapon, amount)
        struct.pack_into("<H", raw, base + 260 + 2 * weapon, bonus)
    try:
        with open(chk, "wb") as f:
            f.write(raw)
        cli.run("roundtrip", chk, packed)
        os.replace(packed, cli.path)
    finally:
        for path in (chk, packed):
            if os.path.exists(path):
                os.unlink(path)


def button_prices(design: dict) -> list[tuple[str, str, int]]:
    """쓰는 버튼의 (설계의 칸, 유닛, 값)."""
    prices = design["prices"]
    out = [("cell.clone_food", SPLIT, design["cell"]["clone_food"]), ("prices.breed", BUTTONS["breed"][0], prices["breed"])]
    out += [(f"prices.evolve[{k}]", u, n) for k, (u, n) in enumerate(zip(BUTTONS["evolve"], prices["evolve"]))]
    return out + ([("prices.fuse", BUTTONS["fuse"][0], prices["fuse"])] if design["lines"][0].get("fuse") else [])


def set_units(cli, design: dict, stats: dict) -> None:
    names, cell, prices, damage, done = names_of(design), design["cell"], design["prices"], {}, {}

    def put(unit, name, hp, armor=0, minerals=0, seconds=1, build=False, weapon=None):
        row = find_unit(stats, unit)
        if row["id"] in done:                 # 유닛 능력치는 맵에 종류마다 하나다. 두 번 적으면 앞의 값이 사라진다
            raise ValueError(f"{unit}: {done[row['id']]} 과 {name} 이 같은 유닛의 능력치를 두 번 적었습니다")
        done[row["id"]] = name
        cli.edit("unitdef", "set", cli.path, str(row["id"]), "--default", "off", "--hp", str(hp),
                 "--shields", "0", "--armor", str(armor), "--minerals", str(minerals), "--gas", "0",
                 "--build-time", str(max(1, round(seconds * 15))), "--buildable", "all" if build else "none",
                 "--uses-default", "none", "--name", name)
        for kind in ("ground", "air") if weapon else ():
            gun = gun_of(stats, row, kind)
            if gun is not None and (kind == "ground" or gun not in damage):
                damage[gun] = weapon

    for path, form in roles(design):
        put(form["unit"], names[form["id"]], form["hp"], form.get("armor", 0),
            weapon=(form["damage"], form.get("bonus", 0)) if "damage" in form else None)
    price = {u: n for _, u, n in button_prices(design)}
    put(SPLIT, names["split"], 125, minerals=price[SPLIT], seconds=cell["clone_seconds"], build=True)
    put("Lurker Egg", names["splitting"], 200, 10)
    for k, unit in enumerate(BUTTONS["evolve"]):
        put(unit, names[f"evolve{k + 1}"] if unit in price else names["evolve1"], 100,
            minerals=price.get(unit, 0), build=unit in price)
    put(BUTTONS["breed"][0], names["breed"], 100, minerals=prices["breed"], build=True)
    fuse = BUTTONS["fuse"][0]
    put(fuse, names["fuse"] if fuse in price else names["breed"], 100, minerals=price.get(fuse, 0), build=fuse in price)
    for unit in (LARVA, EYE, "Protoss Interceptor", "Zerg Drone", "Zerg Zergling", "Zerg Scourge", "Zerg Queen",
                 "Zerg Mutalisk", "Zerg Defiler", "Zerg Ultralisk", "Zerg Infested Terran"):
        row = stats.get(unit)                  # 하이브의 애벌레와 캐리어에서 버튼이 안 뜨게 한다
        if row and row["id"] not in done:
            cli.edit("unitdef", "set", cli.path, str(row["id"]), "--buildable", "none", "--uses-default", "none")
    for unit, key in NAMED.items():
        row = find_unit(stats, unit)           # 기본값을 쓰게 두면 게임이 이름까지 건너뛴다. 끄고 원래 능력치를 그대로 적는다
        cli.edit("unitdef", "set", cli.path, str(row["id"]), "--default", "off", "--hp", str(row["hp"]),
                 "--shields", str(row["shields"]), "--armor", str(row["armor"]), "--build-time", str(row["build_time"]),
                 "--minerals", str(row["minerals"]), "--gas", str(row["gas"]), "--name", names[key])
    cli.edit("unitdef", "sync-weapons", cli.path, cli.install)
    set_damage(cli, damage)


def check_saved(cli, design: dict, stats: dict) -> int:
    """저장한 맵을 다시 읽어 설계에 적은 수치와 견준다. 모의는 설계로 하므로 다르면 난이도가 틀린다. 견준 값의 수를 돌려준다."""
    raw, bad, seen = read_chk(cli), spec.Faults(), 0
    u, g, p = chunk(raw, b"UNIx"), chunk(raw, b"UPGx"), chunk(raw, b"PUPx")
    word = lambda at, i: struct.unpack_from("<H", raw, at + 2 * i)[0]

    def same(path, want, got):
        nonlocal seen
        seen += 1
        if want != got:
            bad.add("저장된 맵이 설계와 다름", path, f"설계는 {want}, 맵은 {got}")

    for path, form in roles(design):
        row = find_unit(stats, form["unit"])
        n = row["id"]
        same(f"{path} 의 게임 기본값 쓰기", 0, raw[u + n])
        same(f"{path}.hp", form["hp"] * 256, struct.unpack_from("<I", raw, u + 228 + 4 * n)[0])
        same(f"{path} 의 보호막", 0, word(u + 228 * 5, n))
        same(f"{path}.armor", form.get("armor", 0), raw[u + 228 * 7 + n])
        if "damage" in form:
            same(f"{path}.damage", form["damage"], word(u + 228 * 16, gun_of(stats, row)))
            same(f"{path}.bonus", form.get("bonus", 0), word(u + 228 * 16 + 260, gun_of(stats, row)))
    for path, unit, cost in button_prices(design):
        same(path, cost, word(u + 228 * 10, find_unit(stats, unit)["id"]))
    same("cell.clone_seconds", round(design["cell"]["clone_seconds"] * 15), word(u + 228 * 8, find_unit(stats, SPLIT)["id"]))
    for unit, key in NAMED.items():
        row = find_unit(stats, unit)
        same(f"theme.names.{key} ({unit}) 의 체력", row["hp"] * 256, struct.unpack_from("<I", raw, u + 228 + 4 * row["id"])[0])
        same(f"theme.names.{key} ({unit}) 의 보호막", row["shields"], word(u + 228 * 5, row["id"]))
    for n in range(228):                       # 이름을 적었는데 기본값을 쓰면 게임에는 원래 이름이 나온다
        if word(u + 228 * 14, n):
            same(f"{n}번 유닛의 이름이 게임에 안 나옴 (기본값 쓰기)", 0, raw[u + n])
    prices = design["prices"]
    for up in used_upgrades(design, stats):
        same(f"prices.upgrade ({up}번)", prices["upgrade"], word(g + 62, up))
        same(f"prices.upgrade_step ({up}번)", prices["upgrade_step"], word(g + 62 + 122, up))
        same(f"prices.upgrade_levels ({up}번)", START_LEVEL + prices["upgrade_levels"], raw[p + 61 * 24 + up])
    bad.stop()
    return seen


def used_upgrades(design: dict, stats: dict) -> set[int]:
    return {u for f in forms(design).values() for u in family(stats, f)}


def native_techs(design: dict, stats: dict) -> set[int]:
    """진화 모습이 연구 없이 쓰는 기술 가운데 막지 않는 것."""
    units = {find_unit(stats, f["unit"])["name"] for f in forms(design).values()}
    return {t for u in units for t in NATIVE_TECH.get(u, ())} - BLOCKED_TECH


def set_progress(cli, design: dict, stats: dict) -> None:
    prices, used, opened = design["prices"], used_upgrades(design, stats), native_techs(design, stats) | {LURKER_TECH}
    for up in range(61):
        if up in used:
            top = START_LEVEL + prices["upgrade_levels"]
            cli.edit("upgrade", "set", cli.path, str(up), "--default-costs", "off", "--minerals", str(prices["upgrade"]),
                     "--mineral-factor", str(prices["upgrade_step"]), "--gas", "0", "--gas-factor", "0", "--time", "15",
                     "--time-factor", "0", "--start-level", str(START_LEVEL), "--max-level", str(top))
            for p in (7, 8):                   # 야생은 업그레이드하지 않는다
                cli.edit("upgrade", "set", cli.path, str(up), "--start-level", "0", "--max-level", "0",
                         "--player", str(p))
        else:
            cli.edit("upgrade", "set", cli.path, str(up), "--start-level", "0", "--max-level", "0")
    for tech in range(44):
        state = "all" if tech in opened else "none"
        cli.edit("tech", "set", cli.path, str(tech), "--available", state, "--researched", state,
                 "--uses-default", "none")


def lab_units(design: dict, stats: dict) -> list[tuple[str, int, int, bool]]:
    """건물 터 하나에 놓는 것: (건물, x, y, 처음부터 사람 것인가)."""
    want = {"Protoss Stargate", *(FAMILIES[family(stats, f)] for f in forms(design).values())}
    want |= {"Protoss Fleet Beacon"} if stage_count(design) > 2 else set()
    want |= {"Protoss Arbiter Tribunal"} if design["lines"][0].get("fuse") else set()
    out = [("Protoss Pylon", x, y, False) for x, y in LAB_PYLONS]
    return out + [(u, *LAB_PLAN[u], False) for u in LAB_PLAN if u in want] + [("Zerg Hive", *LAB_PLAN["Zerg Hive"], True)]


def boxes(design: dict) -> list[tuple[str, float, float, float, float]]:
    """로케이션 전부: (이름, 가운데 x, y, 가로, 세로). 타일 단위다."""
    back, out = design["backstage"], []
    put = lambda name, spot, w, h=None: out.append((name, spot[0], spot[1], w, h or w))
    for z in design["zones"]:
        x, y, w, h = z["box"]
        put(z["id"], (x + w / 2, y + h / 2), w, h)
        for k, spot in enumerate(z["dens"], 1):
            put(f"{z['id']} den {k}", spot, 7)
        for k, spot in enumerate(z.get("births", []), 1):
            put(f"{z['id']} birth {k}", spot, 3)
    for k, spot in enumerate(design["plankton"]["spots"], 1):
        put(f"plankton {k}", spot, 3)
    for key, name, size in (("choices", "choose", 3), ("messengers", "messenger", 2), ("revives", "revive", 3)):
        for k, spot in enumerate(back[key], 1):
            put(f"{name} {k}", spot, size)
    for k, (x, y) in enumerate(back["labs"], 1):
        put(f"lab {k}", (x + LAB[0] / 2, y + LAB[1] / 2), *LAB)
    put("nest", back["nest"], 4)
    put("birth", design["zones"][0]["dens"][0], 2)            # 진화하는 곳으로 옮겨 다닌다
    gate = design["gate"]
    for key, name in (("in", "gate in"), ("arrive", "island"), ("out", "gate out"), ("back", "gate back")):
        put(name, gate[key], 3)
    put("spring", design["spring"], 6)
    return out


def add_locations(cli, design: dict) -> None:
    w_, h_ = cli.info()["width"], cli.info()["height"]
    for name, x, y, w, h in boxes(design):
        edge = lambda v, top: str(round(min(max(v, 0), top) * 32))
        cli.edit("location", "add", cli.path, edge(x + .5 - w / 2, w_), edge(y + .5 - h / 2, h_),
                 edge(x + .5 + w / 2, w_), edge(y + .5 + h / 2, h_), "--name", name)


def place_units(cli, design: dict, land, stats: dict) -> None:
    seats, back = design["seats"], design["backstage"]
    place = lambda unit, spot, owner: cli.place(find_unit(stats, unit)["name"], *spot, owner=owner, check=False)

    def building(unit, x, y, owner):
        row = find_unit(stats, unit)
        px, py = x * 32 + row["place_w"] // 2, y * 32 + row["place_h"] // 2
        if cli.nearest_legal(row["name"], px // 32, py // 32, *land.SIZE) != (px // 32, py // 32):
            cli.stamp_footprint(row["name"], px // 32, py // 32)     # 물가나 바닥 이음매에 걸리면 바닥을 고른다
        cli.place(row["name"], px // 32, py // 32, owner=owner, sub_x=px % 32, sub_y=py % 32, check=False)

    for i in range(1, 9):
        place("Start Location", back["start"], i)
    for i in range(1, seats + 1):
        place(MESSENGER, (back["start"][0] - seats // 2 + i, back["start"][1] + 1), i)
        for k in range(2):
            place(EYE, (back["nest"][0] + k, back["nest"][1]), i)
        for unit, x, y, own in lab_units(design, stats):
            lab = back["labs"][i - 1]
            building(unit, lab[0] + x, lab[1] + y, i if own else 7)
    for spot in (*back["choices"], *back["revives"], design["gate"]["in"], design["gate"]["out"]):
        place("Terran Beacon", spot, 12)
    place("Terran Flag Beacon", design["spring"], 12)
    for x, y in back["revives"]:               # 남은 양이 값이다. 눌러 보면 숫자가 나온다
        cli.place(PRICE_TAG, x, y - 3, owner=12, sub_y=16, check=False)
    eyes = []
    for spot in back["choices"]:               # 안 가 본 곳은 검으니 고르는 발판을 밝혀 둔다
        if all(math.dist(spot, e) > EYE_REACH for e in eyes):
            eyes.append(spot)
    for spot in eyes:
        for i in range(1, seats + 1):
            place("Map Revealer", spot, i)
    for k, z in enumerate(births(design)):     # 고르는 발판 옆에 무엇이 되는지 세워 둔다
        x, y = back["choices"][k]
        place(design["lines"][z["line"] - 1]["stages"][0]["unit"], (x, y - 3), 12)
    place(design["boss"]["unit"], design["boss"]["at"], 8)
    for spot in design["boss"].get("guards", {}).get("at", []):
        name = find_unit(stats, design["boss"]["guards"]["unit"])["name"]
        if cli.nearest_legal(name, *spot, *land.SIZE) != tuple(spot):
            cli.stamp_footprint(name, *spot)
        place(name, spot, 8)
    for row in cli.units():
        if row["type"] == stats[PRICE_TAG]["id"]:
            cli.edit("unit", "set", cli.path, str(row["index"]), "--resource", str(design["prices"]["revive"]), "--invincible", "on")
        elif row["type"] != stats["Start Location"]["id"] and row["owner"] != 8:
            cli.edit("unit", "set", cli.path, str(row["index"]), "--invincible", "on")


def check_room(cli, design: dict) -> None:
    """미리 놓은 땅 유닛의 몸이 벽이나 바닥 이음매의 못 걷는 곳에 닿으면, 시작하자마자 "유닛을 놓을 수 없다" 는 글이 뜨고 안 나온다."""
    import check_map
    back, bad = design["backstage"], spec.Faults()
    where = {(x, y - 3): f"backstage.choices[{k}]" for k, (x, y) in enumerate(back["choices"])}      # 발판 위에 세워 두는 동물
    where |= {(back["start"][0] - design["seats"] // 2 + i, back["start"][1] + 1): "backstage.start" for i in range(1, design["seats"] + 1)}
    where |= {tuple(design["boss"]["at"]): "boss.at"}
    where |= {tuple(s): f"boss.guards.at[{k}]" for k, s in enumerate(design["boss"].get("guards", {}).get("at", []))}
    for name, x, y in check_map.no_room(cli.path, check_map.load(cli.path)):
        bad.add("놓을 수 없는 유닛", where.get((x, y), "--extra-objects"), f"{name} 이 타일 ({x}, {y}) 에서 벽에 닿습니다. 시작하자마자 "
                "\"유닛을 놓을 수 없다\" 는 글이 뜨고 안 나옵니다. 한두 타일 옮기세요")
    bad.stop()


def check_prices(cli) -> None:
    """올라서면 먹이가 빠지는 자리마다 값이 가까이에 보여야 한다."""
    import check_map
    if hidden := check_map.hidden_prices(check_map.load(cli.path))[0]:
        raise ValueError("값이 안 보이는 상점이 있습니다: " + "; ".join(f"{name} 먹이 {', '.join(map(str, cost))}" for name, cost in hidden)
                         + f". 6타일 안에 남은 양이 값과 같은 {PRICE_TAG} 를 놓거나 유닛 이름에 값을 넣으세요")


def add_extras(cli, extras: dict, design: dict, stats: dict) -> None:
    """사용자가 얹는 로케이션과 유닛. 자리는 타일 단위다."""
    for loc in extras.get("locations", []):
        x, y, w, h = loc["box"]
        cli.edit("location", "add", cli.path, *(str(v * 32) for v in (x, y, x + w, y + h)), "--name", loc["name"])
    import moves
    for u in extras.get("units", []):
        name = find_unit(stats, u["unit"])["name"]
        moves.check_extra(design, stats, name)
        if name in SLOTS:
            raise ValueError(f"--extra-objects 의 {u['unit']}: 이 맵이 이 유닛의 죽음 수에 값을 적어 둡니다. 다른 유닛을 쓰세요")
        cli.place(name, *u["at"], owner=u.get("owner", 12), check=False)


def extra_triggers(paths: list[str], design: dict, stats: dict) -> list[str]:
    """{people}, {wild}, {unit:id}, {name:id} 를 지금 설계에 맞게 바꿔 넣는다."""
    known, out = {**forms(design), "boss": design["boss"], "plankton": design["plankton"]}, []
    people = ",".join(f'"Player {i}"' for i in range(1, design["seats"] + 1))
    for path in paths:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        text = text.replace("{people}", people).replace("{wild}", f'"{WILD}"')
        text = re.sub(r"\{unit:(\w+)\}", lambda m: body(stats, known[m[1]]), text)
        text = re.sub(r"\{name:(\w+)\}", lambda m: names_of(design)[m[1]], text)
        out.append(text.strip())
    return out


def build(out: str, design: dict, where: str, stats: dict, more_triggers=(), more_objects=(), play: bool = True) -> Slots:
    """설계를 검사하고 맵을 만든다. 하나라도 어긋나면 맵을 내보내지 않는다."""
    import moves
    import quality
    land = quality.inspect(design, where, stats, play)[0]
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    tmp, slots, theme, seats = out + ".part.scx", Slots(), design["theme"], design["seats"]
    try:
        cli = scmap.new_map(tmp, *land.SIZE, land.TILESET, terrain=land.VOID, melee=False)
        terrain.paint(cli, land)
        terrain.decorate(cli, land, [b[1:] for b in boxes(design) if not any(b[0] == z["id"] for z in design["zones"])]
                         + [(x, y - 3, 4, 4) for x, y in design["backstage"]["revives"]])      # 값 미네랄 자리
        opt = moves.option(design)
        about = theme["description"] + ("\n" + opt["description"] if opt else "")
        cli.set_map_name(theme["title"], fill(about, **text_values(design)))
        scmap.setup_usemap_players(cli, seats, [7, 8], "zerg", "zerg")
        for force, key in ((1, "people"), (2, "wild")):
            cli.edit("force", "set", tmp, str(force), "--name", theme["forces"][key])
        add_locations(cli, design)
        set_units(cli, design, stats)
        set_progress(cli, design, stats)
        place_units(cli, design, land, stats)
        for path in more_objects:
            add_extras(cli, load_json(path), design, stats)
        text = triggers(design, stats, slots)
        cli.apply_triggers(scmap.TRIGGER_SEP.join([text, *extra_triggers(more_triggers, design, stats)]))
        cli.apply_briefing(briefing(design))
        quality.check_walk(cli, design, land)
        check_room(cli, design)
        check_prices(cli)
        check_saved(cli, design, stats)
        if opt:
            moves.check_map(cli, design, stats)
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return slots


def sketch(out: str, design: dict, where: str, stats: dict) -> tuple[str, list[str]]:
    """거절된 설계의 지형과 배치만 담은 맵. 눈으로 보고 고치라고 남긴다. 트리거가 없어 놀 수 없고, 이름에도 적는다."""
    out, lost = re.sub(r"(\.scx)?$", ".DO-NOT-USE.scx", out, count=1, flags=re.I), []
    tmp, land = out + ".part.scx", load_land(design, where)
    known, floor = {f for row in terrain.FLOORS[land.TILESET][2:] for f in row}, land.floor
    land.floor = lambda x, y: floor(x, y) if floor(x, y) in known else land.RIM

    def attempt(what, step):
        try:
            step()
        except (ValueError, KeyError, IndexError, TypeError, CliError) as e:
            lost.append(f"{what}: {type(e).__name__} {e}")

    try:
        cli = scmap.new_map(tmp, *land.SIZE, land.TILESET, terrain=land.VOID, melee=False)
        terrain.paint(cli, land)
        attempt("풀과 돌", lambda: terrain.decorate(cli, land, [b[1:] for b in boxes(design) if " " in b[0] or b[0] == "spring"]))
        attempt("로케이션", lambda: add_locations(cli, design))
        attempt("유닛 배치", lambda: place_units(cli, design, land, stats))
        cli.set_map_name("쓰지 마세요: 검사에 걸린 설계", "지형과 배치만 보려고 남긴 맵입니다. 트리거가 없어 놀 수 없습니다.")
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return out, lost


def apply_units(design: dict, pairs: list[str]) -> dict:
    """--unit 역할=유닛. 능력치는 그 역할의 값을 이어받는다."""
    design = copy.deepcopy(design)
    spots = {s["id"]: s for ln in design["lines"] for s in ln["stages"] + ([ln["fuse"]] if ln.get("fuse") else [])}
    spots |= {"boss": design["boss"], "plankton": design["plankton"]}
    for pair in pairs:
        role, sep, name = pair.partition("=")
        if not sep or role not in spots:
            raise ValueError("--unit 은 역할=유닛 꼴입니다. 역할: " + ", ".join(spots))
        spots[role]["unit"] = name.strip()
    return design


ASK = """설계가 없어서 만들지 않았습니다. 이 레시피는 뼈대만 있고 맵은 매번 새로 설계합니다.
NOTES.md 의 '새 맵을 설계하는 순서' 대로 아래를 정해 설계 파일을 쓰고 --design 으로 주세요.
  1 컨셉 한 문장과 제목        2 몇 명까지, 맵 크기, 타일셋, 구역 배치 (지형 파일)
  3 진화 갈래와 유닛           4 구역마다 사는 동물, 나중에 나오는 센 동물
  5 값과 체력, 보스            6 화면에 나오는 글 전부
examples/ 의 설계는 보고 배우는 것입니다. 베껴서 조금 고치지 마세요."""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", help="만들 맵 (.scx)")
    ap.add_argument("--design", help="설계 파일 (.json). 없으면 무엇을 정해야 하는지 알려 준다")
    ap.add_argument("--patch", action="append", default=[], metavar="파일", help="설계에 덮어쓸 칸만 적은 파일")
    ap.add_argument("--unit", action="append", default=[], metavar="역할=유닛")
    ap.add_argument("--extra-triggers", action="append", default=[], metavar="파일")
    ap.add_argument("--extra-objects", action="append", default=[], metavar="파일")
    ap.add_argument("--check", action="store_true", help="맵은 만들지 않고 설계만 검사한다")
    ap.add_argument("--look", metavar="맵", help="설계가 거절돼도 지형과 배치만 담은 맵을 남긴다. 이름에 DO-NOT-USE 가 붙는다")
    args = ap.parse_args(argv)
    if not args.design:
        print(ASK, file=sys.stderr)
        return 2
    try:
        design, where = load_json(args.design), os.path.dirname(os.path.abspath(args.design))
        for path in args.patch:
            design = merge(design, load_json(path))
        design, stats = apply_units(design, args.unit), unit_stats()
        import moves
        if args.check or not args.out:
            import quality
            print("\n".join(quality.inspect(design, where, stats)[1]))
            print("설계 검사를 통과했습니다")
            if moves.option(design):
                print(moves.notice(design, stats))
            return 0
        build(args.out, design, where, stats, args.extra_triggers, args.extra_objects)
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {e if not isinstance(e, KeyError) else f'설계에 없는 칸 {e}'}", file=sys.stderr)
        if args.look:
            try:
                path, lost = sketch(args.look, design, where, stats)
                print(f"지형만 담은 맵을 남겼습니다 (놀 수 없음): {path}", *(f"  못 그린 것 - {t}" for t in lost), sep="\n", file=sys.stderr)
            except (ValueError, KeyError, OSError, CliError, NameError) as why:
                print(f"지형도 그리지 못했습니다: {why}", file=sys.stderr)
        return 1
    print(f"만들었습니다: {args.out}")
    if moves.option(design):
        print(moves.notice(design, stats))
    return 0


if __name__ == "__main__":
    sys.exit(main())
