#!/usr/bin/env python3
"""세포 하나로 시작해 먹은 동물을 따라 진화하는 협동 키우기 유즈맵의 기본 골격.

    export SPLASH_CLI=/path/to/splash-cli SC_INSTALL=/path/to/StarCraft
    python3 recipe.py --design examples/swamp/design.json out.scx

설계 파일을 읽어 맵으로 조립한다. 트리거는 rules.py, 설계 검사는 checks.py, 난이도는 quality.py 와 simulate.py 에 있다.
구도, 끝맺음, 진화 갈래와 방법, 유닛, 수치, 글은 설계가 정한다.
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
import unit_facts  # noqa: E402
import terrain  # noqa: E402
from scmap import CliError  # noqa: E402

WILD = "Player 8"                             # 야생. 사람에게 줄 건물도 그때까지 맡아 둔다. 나머지 일곱 자리는 모두 사람이다
ME = "Current Player"
HYDRA, SPLIT, SPLITTING = "Zerg Hydralisk", "Zerg Lurker", "Zerg Lurker Egg"
MESSENGER, EYE, HIVE, LARVA = "Terran Civilian", "Zerg Overlord", "Zerg Hive", "Zerg Larva"
# 스타게이트 버튼이 신호다. 나온 유닛은 바로 지우고 그 일을 한다.
BUTTONS = {"evolve1": "Protoss Scout", "evolve2": "Protoss Carrier", "breed": "Protoss Corsair", "fuse": "Protoss Arbiter"}
PATRON = {"Protoss Carrier": "Protoss Fleet Beacon", "Protoss Arbiter": "Protoss Arbiter Tribunal"}      # 그 버튼이 열리는 데 필요한 건물
# 업그레이드는 갈래의 유닛이 쓰는 것만 그 건물에서 연다. (방어, 공격) 번호마다 건물
FAMILIES = {(0, 7): "Terran Engineering Bay", (1, 8): "Terran Armory", (3, 10): "Zerg Evolution Chamber",
            (3, 11): "Zerg Evolution Chamber", (5, 13): "Protoss Forge", (2, 9): "Terran Armory", (4, 12): "Zerg Spire",
            (6, 14): "Protoss Cybernetics Core"}
# 2단계부터 있어야 하는 건물. 하이브와 플릿 비콘은 건물 터에 있다
NEEDS = {"Terran Engineering Bay": "Terran Science Facility", "Terran Armory": "Terran Science Facility", "Protoss Forge": "Protoss Templar Archives"}
LAB = (18, 9)                                 # 사람마다 하나씩 있는 건물 터의 크기 (타일)
LAB_PLAN = {"Protoss Stargate": (0, 0), "Zerg Hive": (0, 5), "Protoss Fleet Beacon": (8, 0),
            "Protoss Arbiter Tribunal": (12, 0), "Terran Engineering Bay": (8, 5), "Terran Armory": (12, 3),
            "Zerg Evolution Chamber": (15, 5), "Protoss Forge": (8, 3), "Zerg Spire": (15, 0), "Protoss Cybernetics Core": (15, 3)}
LAB_PYLONS = ((5, 0), (5, 2), (5, 4), (5, 6), (12, 6))
ALTAR, FUSE_ALTAR = "Protoss Beacon", "Zerg Beacon"            # 놀이터에 두는 발판: 늘리기, 새끼, 진화 / 합치기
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
LURKER_TECH, BURROW = 32, 11
WORKERS = {"Terran SCV", "Zerg Drone", "Protoss Probe"}
# 일부러 막는 기술과 까닭: 마인(3)은 값싼 새끼 하나로 큰 동물 셋을 잡게 해 준다. 시즈 모드(5)는 다른 유닛으로 바뀌어 죽은 것으로 세어진다. 은신(9, 10)과 버로우(11)는
# 야생에 탐지가 없어 숨기만 하면 다치지 않는다. 배운 맵도 버로우와 시즈 모드를 사람에게 막아 두었다.
BLOCKED_TECH = {3, 5, 9, 10, 11}
SCARAB_WEAPON, REAVERS = 82, ("Protoss Reaver", "Warbringer (Reaver)")
# 연구 없이 쓰는 기술이 있는 유닛. "사용 불가" 로 두면 못 쓰므로 이 유닛을 쓰면 그 기술을 연다.
NATIVE_TECH = {"Sarah Kerrigan (Ghost)": (1, 10), "Samir Duran (Ghost)": (1, 10), "Alexei Stukov (Ghost)": (1, 10),
               "Infested Duran": (1, 10, 16), "Jim Raynor (Vulture)": (3,), "Edmund Duke (Tank Mode)": (5,),
               "Jim Raynor (Marine)": (0,), "Gui Montag (Firebat)": (0,), "Tassadar (Templar)": (19, 20),
               "Aldaris (Templar)": (19, 20), "Infested Kerrigan (Infested Terran)": (16, 17, 19),
               "Tom Kazansky (Wraith)": (9,), "Hunter Killer (Hydralisk)": (11,), "Torrasque (Ultralisk)": (11,), "Devouring One (Zergling)": (11,)}

LOOPS = 12                                    # 하이퍼 트리거가 1초에 도는 바퀴 수 (Fastest, 2프레임마다)
BEAT = 48                                     # 되풀이하는 일(치료, 배회)은 이 바퀴 안에서 나눠 한다
ENDING = 5 * LOOPS                            # 승패 글을 읽을 시간

# 값은 이 맵에 나올 수 없는 건물과 유닛의 죽음 수에 적는다. 빈자리, 나간 사람, P9~P12 의 죽음 수는 게임이 바꿔 주지 않으므로
# 남의 칸에 적을 때는 그 사람이 있는지 먼저 본다. 있다는 표시(here n)도 P8 의 칸에 둔다.
SLOTS = ["Terran Machine Shop", "Terran Comsat Station", "Terran Nuclear Silo", "Terran Control Tower",
         "Terran Covert Ops", "Terran Physics Lab", "Terran Academy", "Terran Starport", "Terran Factory",
         "Terran Barracks", "Terran Refinery", "Terran Bunker", "Terran Supply Depot",
         "Terran Missile Turret", "Terran Command Center", "Protoss Nexus", "Protoss Gateway",
         "Protoss Photon Cannon", "Protoss Assimilator",
         "Protoss Observatory", "Protoss Robotics Facility", "Protoss Shield Battery", "Protoss Citadel of Adun",
         "Protoss Robotics Support Bay", "Zerg Spawning Pool", "Zerg Queen's Nest", "Zerg Nydus Canal", "Zerg Extractor", "Zerg Hatchery",
         "Zerg Lair", "Zerg Greater Spire", "Zerg Hydralisk Den", "Zerg Defiler Mound", "Zerg Creep Colony",
         "Zerg Ultralisk Cavern", "Terran Dropship", "Terran Science Vessel", "Terran Valkyrie", "Protoss Shuttle",
         "Protoss Observer", "Infested Command Center", "Zerg Overmind", "Zerg Cerebrate", "Ion Cannon", "Psi Disrupter", "Protoss Temple",
         "Stasis Cell/Prison", "Power Generator", "Xel'Naga Temple", "Warp Gate", "Norad II (Crashed Battlecruiser)", "Jump Gate",
         "Left Upper Level Door", "Right Upper Level Door", "Left Pit Door", "Right Pit Door", "Floor Missile Trap", "Right Wall Missile Trap"]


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
    if row["name"] in unit_facts.AMMO:         # 캐리어의 무기는 인터셉터에 적혀 있다
        row = stats[unit_facts.AMMO[row["name"]]]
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
    """이름으로 부르는 죽음 수 칸. 사람 칸과 야생(P8) 칸은 서로 달라 같은 유닛 번호를 따로 쓴다."""

    def __init__(self):
        self.people: dict[str, str] = {}
        self.world: dict[str, str] = {}
        self.avoid: set[str] = set()           # 맵에 나오는 유닛. 죽으면 값이 바뀌므로 건너뛴다

    def at(self, who: str, name: str) -> str:
        names = self.world if who == WILD else self.people
        if name not in names:
            free = [u for u in SLOTS if u not in self.avoid and u not in names.values()]
            if not free:
                raise ValueError(f"값을 적어 둘 칸이 모자랍니다({len(names)}칸). wild 나 prey 의 줄을 줄이세요")
            names[name] = free[0]
        return names[name]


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
    """진화할 수 있는 모습 전부. 갈래 번호(1부터), 단계(0부터)를 붙인다. 합쳐서 나오는 모습은 그 갈래의 맨 끝 단계다."""
    out = {}
    for k, line in enumerate(design["lines"], 1):
        for s, form in enumerate(line["stages"] + ([line["fuse"]] if line.get("fuse") else [])):
            out[form["id"]] = {**form, "line": k, "stage": s, "fused": s == len(line["stages"])}
    for row in design.get("options", {}).get("eud_forms", {}).get("forms", []):      # 선택 항목이 정한 속도와 사거리
        if row["id"] in out:
            out[row["id"]] |= {key: row[key] for key in ("speed", "range") if key in row}
    return out


def creatures(design: dict) -> dict[str, dict]:
    """야생에 나올 수 있는 것 전부: 진화할 모습과, 사람이 될 수 없는 beasts(갈래 0)."""
    return {**forms(design), **{b["id"]: {**b, "line": 0, "stage": 9, "fused": False} for b in design.get("beasts", [])}}


def steps(design: dict) -> int:
    """가장 긴 갈래에서 진화하는 횟수."""
    return max(len(line["stages"]) for line in design["lines"]) - 1


def fused(design: dict) -> bool:
    return any(line.get("fuse") for line in design["lines"])


def upgrades(design: dict) -> dict | None:
    """업그레이드 설정. 안 적은 단계는 0 에서 255 까지다."""
    return {"levels": 255, "start": 0, **design["upgrades"]} if design.get("upgrades") else None


def crowd(design: dict) -> list[float]:
    """지금 있는 사람 수(1명부터)마다 야생의 수에 곱하는 값."""
    scale = design.get("scale") or [100 + 30 * k for k in range(design["seats"])]
    return [scale[-1] / 100] * design["seats"] if design.get("headcount") == "off" else [s / 100 for s in scale]


def crowded(design: dict, count: int, people: int) -> int:
    """혼자일 때 count 마리인 것을 people 명이 할 때의 수."""
    return max(count, round(count * crowd(design)[people - 1]))


def row_count(design: dict, row: dict, people: int) -> int:
    """야생 한 줄이 people 명일 때 몇 마리인가."""
    if "more" not in row:
        return crowded(design, row["count"], people)
    return row["count"] + row["more"] * ((design["seats"] if design.get("headcount") == "off" else people) - 1)


def guard_count(design: dict, guards: dict, people: int) -> int:
    """people 명일 때 주인을 지키는 수. 체력 대신 이 수로 맞춘다."""
    solo, most = guards.get("solo"), len(guards["at"])
    people = design["seats"] if design.get("headcount") == "off" else people
    return most if solo is None else min(most, people - 1 if solo == 0 else crowded(design, solo, people))


def evolve_price(design: dict, s: int) -> int:
    prices = design["prices"]["evolve"]
    return prices[min(s, len(prices) - 1)]


def spoken(design: dict) -> set[str]:
    """설계가 고른 유닛 전부 (트리거에 쓰는 이름)."""
    out = {trigger_name(form["unit"]) for _path, form in roles(design)} | {messenger(design)}
    return out | ({trigger_name(design["healer"]["unit"])} if design.get("healer") else set())


def messenger(design: dict) -> str:
    """태어날 곳을 고르고 동료를 살릴 때 발판에 올리는 유닛."""
    return trigger_name(design["backstage"].get("messenger", MESSENGER))


def eye(design: dict) -> str | None:
    """저그 인구를 주는 오버로드. 러커로 변할 때만 꼭 있어야 하므로, 설계가 오버로드를 다른 일에 쓰면 뺀다."""
    return EYE if design["cell"]["clone_how"] == "morph" or EYE not in spoken(design) else None


def button_units(design: dict) -> dict[str, str]:
    """버튼이 되는 스타게이트 유닛. 설계가 동물로 쓰는 것은 남는 것으로 바꾼다. 모자라면 그 칸이 빠진다."""
    if design["grow"]["how"] != "button":
        return {}
    need = [f"evolve{k + 1}" for k in range(min(2, len(design["prices"].get("evolve", []))) if steps(design) else 0)] + ["breed"] + ["fuse"] * fused(design)
    used = spoken(design)
    out = {k: BUTTONS[k] for k in need if BUTTONS[k] not in used}
    spare = [u for u in BUTTONS.values() if u not in used and u not in out.values()]
    return out | dict(zip([k for k in need if k not in out], spare))


def evolve_button(design: dict, s: int) -> str:
    """값이 하나면 버튼도 하나로 묶는다."""
    return button_units(design)["evolve1" if len(design["prices"]["evolve"]) == 1 else f"evolve{s + 1}"]


def body(stats: dict, form: dict) -> str:
    return trigger_name(find_unit(stats, form["unit"])["name"])


def family(stats: dict, form: dict) -> tuple[int, int]:
    """이 유닛의 방어 업그레이드와 공격 업그레이드 번호."""
    row = find_unit(stats, form["unit"])
    by_id = {r["id"]: r for r in stats.values()}
    row = {**row, "ground_weapon": 0, "ground_dmg_upgrade": stats[unit_facts.AMMO[row["name"]]]["ground_dmg_upgrade"]} if row["name"] in unit_facts.AMMO else row
    gun = row if row["ground_weapon"] < 130 else by_id.get(row["subunit1"], row)
    return row["armor_upgrade"], 13 if row["name"] in REAVERS else gun["ground_dmg_upgrade"]      # 리버는 포지에서 방어만 듣는다


def births(design: dict) -> list[dict]:
    return [z for z in design["zones"] if z.get("births")]


def wild_id(row: dict) -> str:
    return f"{row['form']} in {row['zone']}"


def roles(design: dict) -> list[tuple[str, dict]]:
    """능력치를 적는 것 전부: (설계의 칸, 능력치). 한 종류의 능력치는 맵에 하나뿐이라 야생은 따로 없다."""
    out = [("cell", {**design["cell"], "id": "cell"})]
    for key in ("prey", "beasts", "bosses"):
        out += [(f"{key}[{i}]", b) for i, b in enumerate(design.get(key, []))]
    out += [(f"bosses[{i}].guards", b["guards"]) for i, b in enumerate(design.get("bosses", [])) if "guards" in b]
    for i, line in enumerate(design["lines"]):
        out += [(f"lines[{i}].stages[{k}]", s) for k, s in enumerate(line["stages"])]
        out += [(f"lines[{i}].fuse", line["fuse"])] if line.get("fuse") else []
    return out


def fuse_needs(design: dict) -> dict[str, int]:
    """합칠 때 드는 마릿수: need_<동물 id>."""
    return {f"need_{s['id']}": n for line in design["lines"] if line.get("fuse") for s, n in zip(line["stages"], line["fuse"]["needs"])}


def names_of(design: dict) -> dict[str, str]:
    """theme.names. 이름에 적은 {need_<동물 id>} 와 {spring_price} 를 수로 바꾼다. 마릿수와 샘의 값은 이름에서 보인다."""
    needs = {**fuse_needs(design), **({"spring_price": design["spring_price"]} if "spring_price" in design else {})}
    return {k: re.sub(r"\{(need_\w+|spring_price)\}", lambda m: str(needs.get(m[1], m[0])), v) for k, v in design["theme"]["names"].items()}


def text_values(design: dict) -> dict:
    """모든 글에서 쓸 수 있는 값. 이름은 id 로, 값은 clone clones breed evolve evolve2.. fuse revive goal spring 으로, 버튼 이름은 b_ 를 붙인다."""
    names, prices, cell, goal = names_of(design), design["prices"], design["cell"], design["goal"]
    out = {**names, **fuse_needs(design), "clone": cell["clone_food"], "clones": cell["clones"], "breed": prices["breed"]}
    for s in range(steps(design)):
        out["evolve" + (str(s + 1) if s else "")] = evolve_price(design, s)
    clock = goal.get("seconds") if goal["kind"] == "survive" else design.get("limit")
    out |= {"b_evolve": names.get("evolve1"), "b_evolve2": names.get("evolve2"), "b_breed": names.get("breed"), "b_fuse": names.get("fuse"),
            "fuse": prices.get("fuse"), "revive": design.get("revive", {}).get("price"), "lives": design.get("revive", {}).get("lives"),
            "seats": design["seats"], "goal": goal.get("food"), "goal_apex": goal.get("apex"), "spring_price": design.get("spring_price"), "minutes": clock and round(clock / 60)}
    return {k: v for k, v in out.items() if v is not None}


def needs_text(design: dict, line: dict) -> str:
    theme, names = design["theme"], names_of(design)
    return theme["need_join"].join(fill(theme["need_item"], name=names[st["id"]], count=n)
                                   for st, n in zip(line["stages"], line["fuse"]["needs"]) if n)


def named(design: dict) -> dict[str, str]:
    """능력치는 그대로 두고 이름만 짓는 것: 유닛과 theme.names 의 칸."""
    out = {messenger(design): "messenger"} | ({EYE: "nest"} if eye(design) else {})
    out |= {HIVE: "hive"} if design["grow"]["how"] == "button" or design.get("upgrades") else {}
    out |= {"Terran Beacon": "sign"} if len(births(design)) > 1 or design.get("gate") or design["backstage"].get("revives") else {}
    out |= {"Protoss Stargate": "hive"} if design["grow"]["how"] == "button" else {ALTAR: "altar"}
    out |= {ALTAR: "altar"} if design["cell"]["clone_how"] == "beacon" else {}
    out |= {FUSE_ALTAR: "fuse"} if design["grow"]["how"] == "beacon" and fused(design) else {}
    out |= {trigger_name(design["healer"]["unit"]): design["healer"]["id"]} if design.get("healer") else {}
    return out | ({"Terran Flag Beacon": "well"} if design.get("springs") else {})


def cloaked(design: dict, stats: dict) -> list[str]:
    """숨어 있는 것: 늘 숨는 유닛과 땅에 묻히는 러커."""
    every = [form for _path, form in roles(design)] + ([design["healer"]] if design.get("healer") else [])
    return [body(stats, f) for f in every if find_unit(stats, f["unit"])["permanent_cloak"] or trigger_name(f["unit"]) == SPLIT]


def briefing(design: dict) -> str:
    theme = design["theme"]
    values = text_values(design)
    find = trigger_name(design["cell"]["unit"])
    who, body_ = 'Briefing("All players"){\n', [f'\tShow Portrait("{find}", 0);\n']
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
    prices, out = design["prices"], []
    if design["cell"]["clone_how"] == "morph":
        out.append(("cell.clone_food", SPLIT, design["cell"]["clone_food"]))
    if design["grow"]["how"] == "button":
        unit = button_units(design)
        out.append(("prices.breed", unit["breed"], prices["breed"]))
        out += [(f"prices.evolve[{k}]", unit[f"evolve{k + 1}"], n) for k, n in enumerate(prices["evolve"] if steps(design) else [])]
        out += [("prices.fuse", unit["fuse"], prices["fuse"])] if fused(design) else []
    return out


def set_units(cli, design: dict, stats: dict) -> None:
    names, cell, damage, done = names_of(design), design["cell"], {}, {}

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
    if SPLIT in price:
        put(SPLIT, names["split"], 125, minerals=price[SPLIT], seconds=cell["clone_seconds"], build=True)
        put("Lurker Egg", names["splitting"], 200, 10)
    for key, unit in button_units(design).items():
        put(unit, names[key], 100, minerals=price[unit], build=True)
    # 안 쓰는 버튼, 하이브의 애벌레와 캐리어의 버튼, 다른 유닛으로 변하는 버튼을 없앤다
    builders = [n for n in stats if unit_facts.building(n)] if spoken(design) & WORKERS else []      # 일꾼이 있으면 짓는 버튼도 없앤다
    for unit in (*builders, *BUTTONS.values(), SPLIT, LARVA, EYE, "Protoss Interceptor", "Zerg Drone", "Zerg Zergling", "Zerg Scourge", "Zerg Queen", "Zerg Hydralisk",
                 "Zerg Mutalisk", "Zerg Guardian", "Zerg Devourer", "Zerg Defiler", "Zerg Ultralisk", "Zerg Infested Terran", "Zerg Greater Spire", "Terran Covert Ops",
                 "Terran Physics Lab"):
        row = stats.get(unit)
        if row and row["id"] not in done:
            cli.edit("unitdef", "set", cli.path, str(row["id"]), "--buildable", "none", "--uses-default", "none")
    for unit, key in named(design).items():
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
    if design["cell"]["clone_how"] == "morph":
        same("cell.clone_seconds", round(design["cell"]["clone_seconds"] * 15), word(u + 228 * 8, find_unit(stats, SPLIT)["id"]))
    for unit, key in named(design).items():
        row = find_unit(stats, unit)
        same(f"theme.names.{key} ({unit}) 의 체력", row["hp"] * 256, struct.unpack_from("<I", raw, u + 228 + 4 * row["id"])[0])
        same(f"theme.names.{key} ({unit}) 의 보호막", row["shields"], word(u + 228 * 5, row["id"]))
    for n in range(228):                       # 이름을 적었는데 기본값을 쓰면 게임에는 원래 이름이 나온다
        if word(u + 228 * 14, n):
            same(f"{n}번 유닛의 이름이 게임에 안 나옴 (기본값 쓰기)", 0, raw[u + n])
    for up in used_upgrades(design, stats):
        more = upgrades(design)
        same(f"upgrades.price ({up}번)", more["price"], word(g + 62, up))
        same(f"upgrades.step ({up}번)", more["step"], word(g + 62 + 122, up))
        same(f"upgrades.levels ({up}번)", more["levels"], raw[p + 61 * 24 + up])
    bad.stop()
    return seen


def used_upgrades(design: dict, stats: dict) -> set[int]:
    return {u for f in forms(design).values() for u in family(stats, f)} if design.get("upgrades") else set()


def native_techs(design: dict, stats: dict) -> set[int]:
    """진화 모습이 연구 없이 쓰는 기술 가운데 막지 않는 것."""
    units = {find_unit(stats, f["unit"])["name"] for f in forms(design).values()}
    return {t for u in units for t in NATIVE_TECH.get(u, ())} - BLOCKED_TECH


def set_progress(cli, design: dict, stats: dict) -> None:
    more, used = upgrades(design), used_upgrades(design, stats)
    opened = native_techs(design, stats) | ({LURKER_TECH} if design["cell"]["clone_how"] == "morph" else set())
    opened |= {BURROW} if any(trigger_name(f["unit"]) == SPLIT for f in forms(design).values()) else set()      # 러커는 묻혀야 때린다
    for up in range(61):
        if up in used:
            cli.edit("upgrade", "set", cli.path, str(up), "--default-costs", "off", "--minerals", str(more["price"]),
                     "--mineral-factor", str(more["step"]), "--gas", "0", "--gas-factor", "0", "--time", "15",
                     "--time-factor", "0", "--start-level", str(more["start"]), "--max-level", str(more["levels"]))
            cli.edit("upgrade", "set", cli.path, str(up), "--start-level", "0", "--max-level", "0", "--player", "8")      # 야생은 하지 않는다
        else:
            cli.edit("upgrade", "set", cli.path, str(up), "--start-level", "0", "--max-level", "0")
    for tech in range(44):
        state = "all" if tech in opened else "none"
        cli.edit("tech", "set", cli.path, str(tech), "--available", state, "--researched", state,
                 "--uses-default", "none")


def lab_units(design: dict, stats: dict) -> list[tuple[str, int, int, bool]]:
    """건물 터 하나에 놓는 것: (건물, x, y, 처음부터 사람 것인가)."""
    homes = {FAMILIES[family(stats, line["stages"][0])] for line in design["lines"]} if design.get("upgrades") else set()
    want = set(homes)
    if design["grow"]["how"] == "button":
        want |= {"Protoss Stargate"} | {PATRON[u] for u in button_units(design).values() if u in PATRON}
    want |= {"Protoss Fleet Beacon"} if "Protoss Cybernetics Core" in homes else set()
    if not want:                               # 버튼도 업그레이드도 없으면 건물이 필요 없다
        return []
    out = [("Protoss Pylon", x, y, False) for x, y in LAB_PYLONS]
    return out + [(u, *LAB_PLAN[u], False) for u in LAB_PLAN if u in want] + [("Zerg Hive", *LAB_PLAN["Zerg Hive"], True)]


def altar_spots(design: dict) -> list[tuple[str, list, str, int]]:
    """놀이터의 발판: (로케이션 이름, 자리, 발판 유닛, 값)."""
    at, prices, out = design["grow"].get("spots", {}), design["prices"], []
    if design["cell"]["clone_how"] == "beacon":
        out.append(("grow clone", at.get("clone"), ALTAR, design["cell"]["clone_food"]))
    if design["grow"]["how"] == "beacon":
        out.append(("grow breed", at.get("breed"), ALTAR, prices["breed"]))
        out += [(f"grow evolve {s + 1}", spot, ALTAR, evolve_price(design, s)) for s, spot in enumerate(at.get("evolve", [])[:steps(design)])]
        out += [("grow fuse", at.get("fuse"), FUSE_ALTAR, prices.get("fuse"))] if fused(design) else []
    return [row for row in out if row[1]]      # 빠진 자리는 checks 가 따로 알려 준다


def price_tags(design: dict) -> list[tuple[list, int]]:
    """값을 보여 줄 미네랄: (발판 자리, 값). 발판의 3타일 위에 놓고 남은 양이 값이다."""
    out = [(spot, price) for _name, spot, _unit, price in altar_spots(design)]
    out += [(spot, design["revive"]["price"]) for spot in design["backstage"].get("revives", [])] if design.get("revive", {}).get("price") else []
    return out + ([(spot, design["spring_price"]) for spot in design["springs"]] if design.get("spring_price") else [])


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
    for p in design["prey"]:
        for k, spot in enumerate(p["spots"], 1):
            put(f"{p['id']} {k}", spot, 3)
    for key, name, size in (("choices", "choose", 3), ("messengers", "messenger", 2), ("revives", "revive", 3)):
        for k, spot in enumerate(back.get(key, []), 1):
            put(f"{name} {k}", spot, size)
    for k, (x, y) in enumerate(back.get("labs", []), 1):
        put(f"lab {k}", (x + LAB[0] / 2, y + LAB[1] / 2), *LAB)
    put("nest", back["nest"], 4)
    put("birth", design["zones"][0]["dens"][0], 2)            # 진화하는 곳으로 옮겨 다닌다
    for name, spot, _unit, _price in altar_spots(design):
        put(name, spot, 3)
    if gate := design.get("gate"):
        for key, name in (("in", "gate in"), ("arrive", "island"), ("out", "gate out"), ("back", "gate back")):
            put(name, gate[key], 3)
    for k, spot in enumerate(design.get("springs", []), 1):
        put(f"spring {k}", spot, 6)
    for b in design.get("bosses", []):         # 돌아다니는 것을 따라다니는 자리
        if not b.get("stays"):
            put(f"{b['id']} spot", b["at"], 3)
    if design.get("healer"):
        put("healer", design["healer"]["at"], 3)
    for b in design.get("bosses", []):         # 사람 수에 따라 없앨 수도 있는 부하의 자리
        if "solo" in b.get("guards", {}):
            for k, spot in enumerate(b["guards"]["at"], 1):
                if k > guard_count(design, b["guards"], 1):
                    put(f"{b['guards']['id']} {k}", spot, 2)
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
        cli.place(row["name"], x + row["place_w"] // 2, y + row["place_h"] // 2, owner=owner, sub_x=row["place_w"] % 2 * 16,
                  sub_y=row["place_h"] % 2 * 16, check=False)

    for i in range(1, 9):
        place("Start Location", back["start"], i)
    for i in range(1, seats + 1):
        place(messenger(design), (back["start"][0] - seats // 2 + i, back["start"][1] + 1), i)
        for k in range(2 if eye(design) else 0):
            place(EYE, (back["nest"][0] + k, back["nest"][1]), i)
        for unit, x, y, own in lab_units(design, stats):
            building(unit, back["labs"][i - 1][0] + x, back["labs"][i - 1][1] + y, i if own else 8)
        need = {NEEDS[u] for u, *_ in lab_units(design, stats) if u in NEEDS} if design.get("upgrades") else set()
        for unit in sorted(need | ({"Protoss Pylon"} if "Protoss Templar Archives" in need else set())):
            building(unit, back["yard"][0] - (0 if unit == "Protoss Pylon" else 3 if "Science" in unit else -2), back["yard"][1] - 1, i)
    gate = [design["gate"]["in"], design["gate"]["out"]] if design.get("gate") else []
    for spot in (*back.get("choices", []), *back.get("revives", []), *gate):
        place("Terran Beacon", spot, 12)
    for _name, spot, unit, _price in altar_spots(design):
        place(unit, spot, 12)
    for spot in design.get("springs", []):
        place("Terran Flag Beacon", spot, 12)
    tags = {}
    for (x, y), price in price_tags(design):   # 남은 양이 값이다. 눌러 보면 숫자가 나온다
        cli.place(PRICE_TAG, x, y - 3, owner=12, sub_y=16, check=False)
        tags[(x * 32, (y - 3) * 32 + 16)] = price
    eyes = []
    for spot in back.get("choices", []):       # 안 가 본 곳은 검으니 고르는 발판을 밝혀 둔다
        if all(math.dist(spot, e) > EYE_REACH for e in eyes):
            eyes.append(spot)
    for spot in eyes:
        for i in range(1, seats + 1):
            place("Map Revealer", spot, i)
    for z, (x, y) in zip(births(design), back.get("choices", [])):      # 고르는 발판 옆에 무엇이 되는지 세워 둔다
        place(design["lines"][z["line"] - 1]["stages"][0]["unit"], (x, y - 3), 12)
    for b in design.get("bosses", []):
        place(b["unit"], b["at"], 8)
        for spot in b.get("guards", {}).get("at", []):
            place(b["guards"]["unit"], spot, 8)
        for form, spots in ((b, [b["at"]]), (b.get("guards"), b.get("guards", {}).get("at", []))):
            if form and find_unit(stats, form["unit"])["flags"] & 0x80000:      # 파일런이 있어야 켜지는 건물 밑에 하나씩 겹쳐 둔다
                for spot in spots:
                    place("Protoss Pylon", spot, 8)
                    cli.edit("unit", "set", cli.path, str(max(row["index"] for row in cli.units())), "--invincible", "on")
    if healer := design.get("healer"):
        place(healer["unit"], healer["at"], 8)
        cli.edit("unit", "set", cli.path, str(max(row["index"] for row in cli.units())), "--invincible", "on")
    held = {find_unit(stats, u)["id"] for u, *_ in lab_units(design, stats)}      # 야생이 맡아 둔 건물도 무적이다
    for row in cli.units():
        if row["type"] == stats[PRICE_TAG]["id"]:
            cli.edit("unit", "set", cli.path, str(row["index"]), "--resource", str(tags[(row["x"], row["y"])]), "--invincible", "on")
        elif row["type"] != stats["Start Location"]["id"] and (row["owner"] != 8 or row["type"] in held):
            cli.edit("unit", "set", cli.path, str(row["index"]), "--invincible", "on")


def check_room(cli, design: dict) -> None:
    """미리 놓은 땅 유닛의 몸이 벽이나 바닥 이음매의 못 걷는 곳에 닿으면, 시작하자마자 "유닛을 놓을 수 없다" 는 글이 뜨고 안 나온다."""
    import check_map
    back, bad = design["backstage"], spec.Faults()
    where = {(x, y - 3): f"backstage.choices[{k}]" for k, (x, y) in enumerate(back.get("choices", []))}      # 발판 위에 세워 두는 동물
    where |= {(back["start"][0] - design["seats"] // 2 + i, back["start"][1] + 1): "backstage.start" for i in range(1, design["seats"] + 1)}
    for i, b in enumerate(design.get("bosses", [])):
        where |= {tuple(b["at"]): f"bosses[{i}].at"}
        where |= {tuple(s): f"bosses[{i}].guards.at[{k}]" for k, s in enumerate(b.get("guards", {}).get("at", []))}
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


def add_extras(cli, extras: dict, design: dict, stats: dict, slots=None) -> None:
    """사용자가 얹는 로케이션과 유닛. 자리는 타일 단위다."""
    for loc in extras.get("locations", []):
        x, y, w, h = loc["box"]
        cli.edit("location", "add", cli.path, *(str(v * 32) for v in (x, y, x + w, y + h)), "--name", loc["name"])
    import moves
    for u in extras.get("units", []):
        name = find_unit(stats, u["unit"])["name"]
        moves.check_extra(design, stats, name)
        if slots is not None:
            slots.avoid.add(trigger_name(name))
        cli.place(name, *u["at"], owner=u.get("owner", 12), check=False)


def extra_triggers(paths: list[str], design: dict, stats: dict) -> list[str]:
    """{people}, {wild}, {unit:id}, {name:id} 를 지금 설계에 맞게 바꿔 넣는다."""
    known, out = {form["id"]: form for _path, form in roles(design)}, []
    people = ",".join(f'"Player {i}"' for i in range(1, design["seats"] + 1))
    for path in paths:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        text = text.replace("{people}", people).replace("{wild}", f'"{WILD}"')
        text = re.sub(r"\{unit:(\w+)\}", lambda m: body(stats, known[m[1]]), text)
        text = re.sub(r"\{name:(\w+)\}", lambda m: names_of(design)[m[1]], text)
        out.append(text.strip())
    return out


def build(out: str, design: dict, where: str, stats: dict, more_triggers=(), more_objects=(), play: bool = True) -> tuple[Slots, list[str]]:
    """설계를 검사하고 맵을 만든다. 하나라도 어긋나면 맵을 내보내지 않는다. (쓴 칸, 알릴 말) 을 돌려준다."""
    import moves
    import quality
    import rules
    land, _lines, notes = quality.inspect(design, where, stats, play)
    if not out.lower().endswith(".scx"):
        raise ValueError("브루드워 맵이라 출력은 .scx 여야 합니다")
    tmp, slots, theme, seats = out + ".part.scx", Slots(), design["theme"], design["seats"]
    try:
        cli = scmap.new_map(tmp, *land.SIZE, land.TILESET, terrain=terrain.base(land), melee=False)
        terrain.paint(cli, land)
        zones = {z["id"] for z in design["zones"]}
        back = design["backstage"]             # 값 미네랄, 전시 동물, 주인, 시작 자리에는 장식을 안 놓는다. 몸이 걸리면 유닛이 안 나온다
        above = [spot for spot, _price in price_tags(design)] + back.get("choices", [])
        stand = [s for b in design.get("bosses", []) for s in (b["at"], *b.get("guards", {}).get("at", []))]
        terrain.decorate(cli, land, [b[1:] for b in boxes(design) if b[0] not in zones] + [(x, y - 3, 5, 5) for x, y in above]
                         + [(x, y, 6, 6) for x, y in stand] + [(*back["start"], 12, 6)], design["concept"])
        opt = moves.option(design)
        about = theme["description"] + ("\n" + opt["description"] if opt else "")
        cli.set_map_name(theme["title"], fill(about, **text_values(design)))
        scmap.setup_usemap_players(cli, seats, [8], "zerg", "zerg")
        for force, key in ((1, "people"), (2, "wild")):
            cli.edit("force", "set", tmp, str(force), "--name", theme["forces"][key])
        add_locations(cli, design)
        set_units(cli, design, stats)
        set_progress(cli, design, stats)
        place_units(cli, design, land, stats)
        for path in more_objects:
            add_extras(cli, load_json(path), design, stats, slots)
        text = rules.triggers(design, stats, slots)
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
    return slots, notes


def sketch(out: str, design: dict, where: str, stats: dict) -> tuple[str, list[str]]:
    """거절된 설계의 지형과 배치만 담은 맵. 눈으로 보고 고치라고 남긴다. 트리거가 없어 놀 수 없고, 이름에도 적는다."""
    out, lost = re.sub(r"(\.scx)?$", ".DO-NOT-USE.scx", out, count=1, flags=re.I), []
    tmp, land = out + ".part.scx", load_land(design, where)

    def attempt(what, step):
        try:
            step()
        except (ValueError, KeyError, IndexError, TypeError, CliError) as e:
            lost.append(f"{what}: {type(e).__name__} {e}")

    try:
        cli = scmap.new_map(tmp, *land.SIZE, land.TILESET, terrain=terrain.base(land), melee=False)
        terrain.paint(cli, land)
        attempt("풀과 돌", lambda: terrain.decorate(cli, land, [b[1:] for b in boxes(design) if " " in b[0]], design["concept"]))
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
    spots |= {b["id"]: b for key in ("prey", "beasts", "bosses") for b in design.get(key, [])}
    spots |= {b["guards"]["id"]: b["guards"] for b in design.get("bosses", []) if "guards" in b} | {"cell": design["cell"]}
    for pair in pairs:
        role, sep, name = pair.partition("=")
        if not sep or role not in spots:
            raise ValueError("--unit 은 역할=유닛 꼴입니다. 역할: " + ", ".join(spots))
        spots[role]["unit"] = name.strip()
    return design


ASK = """설계가 없어서 만들지 않았습니다. 이 레시피는 뼈대만 있고 맵은 매번 새로 설계합니다.
NOTES.md 의 '새 맵을 설계하는 순서' 대로 아래를 정해 설계 파일을 쓰고 --design 으로 주세요.
  1 컨셉 한 문장, 이기는 길(goal), 한편인지 서로 적인지(sides), 어려움과 길이
  2 지형 파일(둥근 땅인지 네모난 방인지)
  3 처음 모습과 늘리는 법(cell), 진화 갈래와 단계 수, 버튼인지 발판인지(grow)
  4 작은 먹이, 사람이 될 수 없는 동물, 구역마다 사는 동물과 나오는 방식
  5 주인을 둘지, 어디서 어떻게 싸울지, 값과 업그레이드, 되살아나는 법
  6 화면에 나오는 글 전부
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
            _land, lines, notes = quality.inspect(design, where, stats)
            print("\n".join(lines + notes))
            print("설계 검사를 통과했습니다")
            if moves.option(design):
                print(moves.notice(design, stats))
            return 0
        _slots, notes = build(args.out, design, where, stats, args.extra_triggers, args.extra_objects)
    except (ValueError, KeyError, OSError, CliError) as e:
        print(f"실패: {e if not isinstance(e, KeyError) else f'설계에 없는 칸 {e}'}", file=sys.stderr)
        if args.look:
            try:
                path, lost = sketch(args.look, design, where, stats)
                print(f"지형만 담은 맵을 남겼습니다 (놀 수 없음): {path}", *(f"  못 그린 것 - {t}" for t in lost), sep="\n", file=sys.stderr)
            except (ValueError, KeyError, OSError, CliError, NameError) as why:
                print(f"지형도 그리지 못했습니다: {why}", file=sys.stderr)
        return 1
    print("\n".join([f"만들었습니다: {args.out}", *notes]))
    if moves.option(design):
        print(moves.notice(design, stats))
    return 0


if __name__ == "__main__":
    sys.exit(main())
