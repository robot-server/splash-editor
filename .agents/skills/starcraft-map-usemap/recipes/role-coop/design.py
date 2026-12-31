"""설계 파일을 읽고, 맵을 만들지 않아도 알 수 있는 잘못을 모두 모아 알린다.

무엇을 어떤 차례로 정하는지는 NOTES.md 의 "새 맵을 설계하는 순서" 에 있다. 지형과 자리는 recipe.py,
난이도는 play.py 가 잰다.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
for folder in (os.path.join(HERE, "..", "..", "scripts"),):
    if os.path.realpath(folder) not in sys.path:
        sys.path.insert(0, os.path.realpath(folder))
import scmap  # noqa: E402
from scmap import CliError  # noqa: E402

START_LEVEL = 3               # 영웅의 공격·방어는 3단계에서 시작한다. 그래야 요구 건물 없이 계속 올라간다
BEACON = "Terran Beacon"
# 업그레이드 번호 -> 올리는 건물
LABS = {7: "Terran Engineering Bay", 0: "Terran Engineering Bay", 8: "Terran Armory", 1: "Terran Armory",
        13: "Protoss Forge", 5: "Protoss Forge", 10: "Zerg Evolution Chamber", 11: "Zerg Evolution Chamber", 3: "Zerg Evolution Chamber"}
ARMORS = {0, 1, 3, 5}
# 연구 없이 쓰는 기술. 막으면 유닛이 망가지니 나오는 유닛 것만 열어 둔다 (scripts/check_buttons.py 의 표와 같다)
FREE_TECH = {"Jim Raynor (Marine)": [0], "Gui Montag (Firebat)": [0], "Sarah Kerrigan (Ghost)": [1, 10],
             "Samir Duran (Ghost)": [1, 10], "Alexei Stukov (Ghost)": [1, 10], "Jim Raynor (Vulture)": [3],
             "Terran Siege Tank (Tank Mode)": [5], "Terran Medic": [34],
             "Infested Kerrigan (Infested Terran)": [16, 17, 19], "Hunter Killer (Hydralisk)": [11], "Devouring One (Zergling)": [11]}
# 사거리·속도 업그레이드. 버튼을 만들지 않고 처음부터 붙여 둔다: 유닛 -> 업그레이드 번호
WITH = {"Terran Marine": [16], "Terran Vulture": [17], "Jim Raynor (Vulture)": [17], "Protoss Zealot": [34],
        "Protoss Dragoon": [33], "Protoss Reaver": [36], "Zerg Zergling": [27, 28], "Zerg Hydralisk": [29, 30],
        "Zerg Ultralisk": [52, 53], "Terran Medic": [51]}

# 마을과 야만족이 쓰는 건물 묶음. trains: 유닛 -> (뽑는 건물, 있어야 하는 다른 건물)
TOWNS = {
    "terran": {"hall": "Terran Command Center", "worker": "Terran SCV", "house": "Terran Supply Depot", "gas": "Terran Refinery",
               "guard": "Terran Bunker",
               "trains": {"Terran Marine": ("Terran Barracks", []), "Terran Firebat": ("Terran Barracks", ["Terran Academy"]),
                          "Terran Medic": ("Terran Barracks", ["Terran Academy"]),
                          "Terran Vulture": ("Terran Factory", ["Terran Barracks"]),
                          "Terran Siege Tank (Tank Mode)": ("Terran Factory", ["Terran Barracks", "Terran Machine Shop"])}},
    "protoss": {"hall": "Protoss Nexus", "worker": "Protoss Probe", "house": "Protoss Pylon", "gas": "Protoss Assimilator",
                "guard": None,
                "trains": {"Protoss Zealot": ("Protoss Gateway", []), "Protoss Dragoon": ("Protoss Gateway", ["Protoss Cybernetics Core"]),
                           "Protoss Reaver": ("Protoss Robotics Facility", ["Protoss Cybernetics Core", "Protoss Gateway", "Protoss Robotics Support Bay"])}}}
CAMPS = {
    "terran": {"house": "Terran Supply Depot",
               "trains": {"Terran Marine": ("Terran Barracks", []), "Terran Firebat": ("Terran Barracks", ["Terran Academy"])}},
    "protoss": {"house": "Protoss Pylon",
                "trains": {"Protoss Zealot": ("Protoss Gateway", []), "Protoss Dragoon": ("Protoss Gateway", ["Protoss Cybernetics Core"])}},
    "zerg": {"house": "Zerg Overlord",
             "trains": {"Zerg Zergling": ("Zerg Hatchery", ["Zerg Spawning Pool"]),
                        "Zerg Hydralisk": ("Zerg Hatchery", ["Zerg Spawning Pool", "Zerg Hydralisk Den"])}}}

GUIDE = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

정해진 맵은 없습니다. 아래를 차례로 정해 설계 파일을 새로 쓰세요. 칸마다 뜻과 폭은 NOTES.md 에 있습니다.
examples/ 는 보고 배우는 것이지 고쳐 쓰는 밑그림이 아닙니다.

  1. concept, worries      어떤 상황인지 한 문장, 역할마다 계속 하는 고민
  2. size, terrain         구도(자리 배치)와 타일셋
  3. town, camp            마을(자원·병사)과 야만족(전사·족장)의 자리, 건물 묶음, 뽑는 유닛
  4. zones                 차례로 여는 구역 2~4개. 마지막 구역의 우두머리가 마법사다
  5. foes, works           적과 적 건물의 능력치
  6. heroes                고르는 영웅, 강화, 부활, 잡은 수에 따라 오는 동료
  7. raids                 마을과 야영지로 오는 습격
  8. stand_in              빈자리를 맡는 컴퓨터의 병력
  9. text                  제목과 안내문 전부

재기만 하려면 --check 를 붙입니다."""


class Rejected(ValueError):
    """기준에 못 미치는 설계. 까닭을 종류별로 모두 모아 알린다."""

    def __init__(self, reasons):
        groups = reasons if isinstance(reasons, dict) else {"": list(reasons)}
        self.reasons = [r for rows in groups.values() for r in rows]
        lines = ["이 설계로는 맵을 만들지 않습니다."]
        for name, rows in groups.items():
            lines += [f"[{name}]"] * bool(name and rows) + [f"  - {r}" for r in dict.fromkeys(rows)]
        super().__init__("\n".join(lines))


def load(path: str) -> dict:
    def once(pairs):
        names = [k for k, _ in pairs]
        twice = sorted({k for k in names if names.count(k) > 1})
        if twice:
            raise ValueError(f"{os.path.basename(path)}: 같은 칸을 두 번 적었습니다: {', '.join(twice)}")
        return dict(pairs)
    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=once)


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return {row["name"]: {**row, "id": int(n)} for n, row in json.loads(proc.stdout).items()}


def slug(unit: str) -> str:
    """글에서 유닛을 부르는 이름: Terran Siege Tank (Tank Mode) -> terran_siege_tank_tank_mode."""
    return re.sub(r"[^a-z0-9]+", "_", unit.lower()).strip("_")


def guns(stats, name):
    """무기가 달린 줄. 탱크와 골리앗은 포탑 쪽에 달려 있다."""
    row = stats[name]
    if row["ground_weapon"] >= 130 and row["subunit1"] != 228:
        return next(r for r in stats.values() if r["id"] == row["subunit1"])
    return row


def weapons(stats, name) -> set:
    gun = guns(stats, name)
    out = {w for w in (gun["ground_weapon"], gun["air_weapon"]) if w < 130}
    if name == "Terran Siege Tank (Tank Mode)":
        out.add(27)                              # 시즈 모드의 무기도 이 유닛의 것이다
    if name == "Protoss Reaver":
        out.add(82)
    return out


def upgrades_of(stats, spec) -> tuple:
    return guns(stats, spec["unit"])["ground_dmg_upgrade"], stats[spec["unit"]]["armor_upgrade"]


def labs_of(stats, cls) -> list:
    """강화소 건물. 포지는 파일런도 함께 넘겨야 전기가 들어온다."""
    out = sorted({LABS[u] for u in upgrades_of(stats, cls) if u in LABS})
    return out


def lab_gifts(stats, cls) -> list:
    """강화소에 서면 넘겨받는 종류."""
    labs = labs_of(stats, cls)
    return labs + ["Protoss Pylon"] * any(u.startswith("Protoss") for u in labs)


def crowd(design, n, heads) -> int:
    return max(1, round(n * design["crowd"][heads - 1]))


def needs(kit: dict, unit: str) -> list:
    make, more = kit["trains"][unit]
    return [make, *more]


def first_works(design, side: str) -> str:
    """그 편이 처음부터 갖고 있는, 유닛을 뽑는 건물."""
    kit = TOWNS[design["town"]["kit"]] if side == "town" else CAMPS[design["camp"]["kit"]]
    return needs(kit, next(iter(design["town"]["troops"] if side == "town" else design["camp"]["warriors"])))[0]


def town_buildings(design) -> list:
    """마을에서 볼 수 있는 건물 종류."""
    kit = TOWNS[design["town"]["kit"]]
    out = [kit["hall"], kit["house"], kit["gas"]]
    for unit in design["town"]["troops"]:
        out += needs(kit, unit)
    if design["town"].get("bunker"):
        out.append(kit["guard"])
    return list(dict.fromkeys(out))


def camp_buildings(design) -> list:
    kit = CAMPS[design["camp"]["kit"]]
    out = [kit["house"]]
    for unit in design["camp"]["warriors"]:
        out += needs(kit, unit)
    return list(dict.fromkeys(out))


def town_types(design) -> list:
    """마을을 맡은 사람에게 통째로 넘기는 종류."""
    kit = TOWNS[design["town"]["kit"]]
    more = ["Terran Siege Tank (Siege Mode)"] if "Terran Siege Tank (Tank Mode)" in design["town"]["troops"] else []
    return [kit["worker"], *design["town"]["troops"], *more, *town_buildings(design)]


def camp_types(design) -> list:
    return [*design["camp"]["warriors"], *camp_buildings(design)]


def fighters(design) -> list:
    """능력치를 새로 정하는 것: (설계의 어디, 유닛, 설정)."""
    t, c, h = design["town"], design["camp"], design["heroes"]
    out = [("town.leader", t["leader"]["unit"], t["leader"]), ("camp.chief", c["chief"]["unit"], c["chief"]), ("camp.heir", c["heir"]["unit"], c["heir"])]
    out += [(f"town.troops {u}", u, s) for u, s in t["troops"].items()]
    out += [(f"camp.warriors {u}", u, s) for u, s in c["warriors"].items()]
    out += [(f"heroes.classes {k['id']}", k["unit"], k) for k in h["classes"]]
    out += [(f"foes {k}", s["unit"], s) for k, s in design["foes"].items()]
    out += [(f"works {u}", u, s) for u, s in design["works"].items()]
    out += [(f"zones {z['id']}.boss", z["boss"]["unit"], z["boss"]) for z in design["zones"]]
    out += [(f"stand_in.hero.ranks {n}", r["unit"], r) for n, r in enumerate(design["stand_in"]["hero"]["ranks"], 1)]
    return out


def structures(design) -> list:
    """우리 편 건물의 능력치: (어디, 유닛, 설정)."""
    out = [(f"town.buildings {u}", u, design["town"]["buildings"][u]) for u in town_buildings(design)]
    return out + [(f"camp.buildings {u}", u, design["camp"]["buildings"][u]) for u in camp_buildings(design)]


def in_play(design) -> set:
    """맵에 나올 수 있는 모든 종류. 이들의 죽음 수는 변수로 쓰지 않는다."""
    out = {u for _, u, _ in fighters(design)} | set(town_types(design)) | set(camp_types(design))
    out |= {z["gate"]["unit"] for z in design["zones"][:-1]} | {design["choose"]["unit"], BEACON, "Start Location", "Map Revealer", design["raids"]["rift"]}
    out |= {design["inns"][k]["unit"] for k in ("town", "camp")} | set(LABS.values()) | {"Zerg Larva", "Zerg Egg"}
    return out


def names(design) -> dict:
    """글에서 쓰는 이름. 유닛 이름을 바꾸면 글도 따라 바뀐다."""
    t, c = design["town"], design["camp"]
    out = {"town": t["name"], "camp": c["name"], "hall": t["buildings"][TOWNS[t["kit"]]["hall"]]["name"],
           "leader": t["leader"]["name"], "chief": c["chief"]["name"], "heir": c["heir"]["name"], "wizard": design["zones"][-1]["boss"]["name"],
           "inn_town": design["inns"]["town"]["name"], "inn_camp": design["inns"]["camp"]["name"], "hireling": design["stand_in"]["hero"]["name"],
           "town_ore": t["bounty"]["ore"], "camp_ore": c["bounty"]["ore"], "plunder": c["plunder"]["ore"], "men": c["plunder"]["men"], "every": c["plunder"]["every"]}
    for u, s in [*t["troops"].items(), *c["warriors"].items()]:
        out[slug(u)] = s["name"]
    for key, f in design["foes"].items():
        out["foe_" + key] = f["name"]
    for z in design["zones"]:
        out["boss_" + z["id"]], out["zone_" + z["id"]] = z["boss"]["name"], z["name"]
    return out


# ------------------------------------------------------------------ 검사

TOP = {"concept", "worries", "players", "size", "terrain", "choose", "town", "camp", "inns", "zones", "foes", "works", "heroes",
       "raids", "crowd", "boss_share", "reward", "stand_in", "text"}
INNER = {
    "terrain": ({"tileset", "base", "ground"}, {"seed", "rough", "road", "inset", "roads", "bend", "bars", "paint", "doodads"}),
    "choose": ({"at", "radius", "seconds", "unit"}, set()),
    "town": ({"name", "at", "radius", "kit", "mine", "patches", "ore_each", "gas_income", "workers", "worker", "ore", "gas", "bounty", "exile", "leader", "start",
              "guards", "troops", "buildings"}, {"bunker"}),
    "camp": ({"name", "at", "radius", "kit", "ore", "bounty", "plunder", "relief", "chief", "heir", "start", "guards", "warriors", "buildings"}, set()),
    "inns": ({"every", "town", "camp"}, set()),
    "heroes": ({"seats", "classes", "score", "gas", "cost", "levels", "revive", "friends"}, set()),
    "raids": ({"from", "rift", "first", "every", "waves"}, set()),
    "reward": ({"ore", "gas"}, set()), "stand_in": ({"cap", "wait", "town", "camp", "hero"}, set())}
ROW = {"zones": ({"id", "name", "at", "radius", "packs", "spawns", "cap", "every", "guards", "buildings", "boss"}, {"gate"}),
       "classes": ({"id", "name", "unit", "hp", "armor", "damage", "bonus"}, {"shields", "lab"})}
SPEC = ({"unit", "name", "hp", "armor"}, {"damage", "shields", "at"})
TROOP = ({"name", "hp", "armor", "ore", "seconds"}, {"damage", "shields", "gas"})
TEXT = {"title", "description", "forces", "board", "briefing", "goal", "intro", "picked", "full", "begin", "exile", "returned", "heir", "deposed",
        "fallen", "back", "poor", "owed", "friend", "inn", "opened", "enter", "raid", "won", "lost", "chooser", "gate", "beacon", "lab", "rift", "inn_sign"}
HEROES = {"Jim Raynor (Marine)", "Gui Montag (Firebat)", "Fenix (Zealot)", "Fenix (Dragoon)", "Devouring One (Zergling)",
          "Hunter Killer (Hydralisk)", "Jim Raynor (Vulture)", "Alan Schezar (Goliath)"}
CLOAKED = {"Protoss Dark Templar", "Protoss Dark Templar (Hero)", "Dark Templar (Hero)", "Zeratul (Dark Templar)", "Protoss Observer", "Protoss Arbiter", "Danimoth (Arbiter)"}
SHORT = {"Zerg Broodling", "Infested Terran", "Spider Mine", "Zerg Scourge"}
GATE = {"Zerg Nydus Canal"}
RIFTS = {"Warp Gate", "Xel'Naga Temple", "Zerg Overmind (With Shell)", "Infested Command Center", "Psi Disrupter", "Protoss Temple", "Zerg Overmind"}


def keys(where, have, rule, bad):
    must, may = rule
    if not isinstance(have, dict):
        bad.append(f"{where}: 이름과 값의 묶음이어야 합니다")
        return False
    bad += [f"{where}.{k} 가 없습니다" for k in sorted(must - set(have))]
    bad += [f"{where}.{k} 는 모르는 칸입니다" for k in sorted(set(have) - must - may)]
    return not must - set(have)


def check(design, stats) -> None:
    """맵을 만들지 않고 알 수 있는 잘못을 모두 모은다."""
    bad = []
    keys("설계", design, (TOP, set()), bad)
    if bad:
        raise Rejected({"빠지거나 모르는 칸": bad})
    for name, rule in INNER.items():
        keys(name, design[name], rule, bad)
    for n, z in enumerate(design["zones"], 1):
        keys(f"zones {z.get('id', n)}", z, ROW["zones"], bad)
        if n < len(design["zones"]) and "gate" not in z:
            bad.append(f"zones {z.get('id', n)}.gate 가 없습니다. 마지막이 아닌 구역은 우두머리를 잡으면 열리는 문이 있어야 합니다")
    for n, c in enumerate(design["heroes"].get("classes", []), 1):
        keys(f"heroes.classes {c.get('id', n)}", c, ROW["classes"], bad)
    bad += [f"text.{k} 가 없습니다" for k in sorted(TEXT - set(design["text"]))] + [f"text.{k} 는 모르는 칸입니다" for k in sorted(set(design["text"]) - TEXT)]
    if bad:
        raise Rejected({"빠지거나 모르는 칸": bad})
    town, camp, h = design["town"], design["camp"], design["heroes"]
    if town["kit"] not in TOWNS or camp["kit"] not in CAMPS:
        raise Rejected([f"town.kit 는 {', '.join(TOWNS)}, camp.kit 는 {', '.join(CAMPS)} 가운데 하나입니다"])
    if town["kit"] == camp["kit"]:
        bad.append("town.kit 와 camp.kit 이 같습니다. 같은 건물에서 두 역할의 유닛이 섞여 뽑히니 종족을 달리하세요")
    for where, kit, have in (("town.troops", TOWNS[town["kit"]], town["troops"]), ("camp.warriors", CAMPS[camp["kit"]], camp["warriors"])):
        bad += [f"{where}: {u} 는 이 묶음에서 못 뽑습니다. 쓸 수 있는 것: {', '.join(kit['trains'])}" for u in have if u not in kit["trains"]]
        if not have:
            bad.append(f"{where}: 뽑는 유닛을 하나 이상 적으세요")
        for u, s in have.items():
            keys(f"{where} {u}", s, TROOP, bad)
    if bad:
        raise Rejected({"칸의 값": bad})
    for where, have, want in (("town.buildings", town["buildings"], town_buildings(design)), ("camp.buildings", camp["buildings"], camp_buildings(design))):
        bad += [f"{where}: {u} 의 값이 없습니다" for u in want if u not in have] + [f"{where}: {u} 는 이 설계에서 안 씁니다" for u in have if u not in want]
        for u in want:
            if u in have:
                keys(f"{where} {u}", have[u], ({"name", "hp", "armor"} | ({"ore", "seconds"} if where == "town.buildings" or u == "Zerg Overlord" else set()), {"shields", "gas"}), bad)
    try:                                         # 뒤에서 읽을 칸이 다 있으면 나머지까지 재어 한 번에 알린다
        for _, _, spec in fighters(design) + structures(design):
            spec["hp"], spec["armor"], spec["name"]
    except (KeyError, TypeError):
        raise Rejected({"칸의 값": bad or ["유닛의 name, hp, armor 가운데 빠진 것이 있습니다"]})
    # 역할
    if not 2 <= design["players"] <= 6:
        bad.append("players: 2~6 입니다. P7 은 빈자리를 맡고 P8 은 적입니다")
    if h["seats"] != max(1, min(4, h["seats"])) or h["seats"] + 2 < design["players"]:
        bad.append(f"heroes.seats: 1~4 이고, 마을과 야만족을 더해 players 이상이어야 합니다(지금 {h['seats']} + 2 < {design['players']})")
    if len(h["classes"]) < h["seats"]:
        bad.append(f"heroes.classes: 영웅 자리({h['seats']})보다 직업이 적습니다. 한 직업은 한 명만 고릅니다")
    if h["cost"]["first"] < START_LEVEL * h["cost"]["step"]:
        bad.append(f"heroes.cost: first 는 step 의 {START_LEVEL}배 이상이어야 합니다")
    if len(h["classes"]) > 6:
        bad.append("heroes.classes: 여섯까지입니다. 고르는 방과 강화소 자리가 모자랍니다")
    for c in h["classes"]:
        if c["unit"] not in HEROES:
            bad.append(f"heroes.classes {c['id']}: {c['unit']} 는 못 씁니다. 숨거나 마법을 쓰는 영웅은 검사와 다르게 움직입니다. 쓸 수 있는 것: {', '.join(sorted(HEROES))}")
        elif c["bonus"] * START_LEVEL >= c["damage"]:
            bad.append(f"heroes.classes {c['id']}: damage 는 bonus 의 {START_LEVEL}배보다 커야 합니다(3단계에서 시작)")
    # 종류마다 능력치 하나
    seen = {}
    for where, unit, spec in fighters(design) + structures(design):
        if unit not in stats:
            bad.append(f"{where}: 없는 유닛입니다: {unit}")
            continue
        if unit in seen and seen[unit] != where:
            bad.append(f"{where} 와 {seen[unit]} 가 같은 유닛({unit})입니다. 능력치는 종류마다 하나뿐이니 다른 유닛을 쓰세요")
        seen[unit] = where
        if unit in CLOAKED | SHORT:
            bad.append(f"{where}: {unit} 는 못 씁니다. 숨거나 저절로 사라지는 유닛입니다")
        if stats[unit]["flyer"] and unit != "Zerg Overlord":
            bad.append(f"{where}: {unit} 는 나는 유닛입니다. 못 치는 역할이 있어 쓰지 않습니다")
        if spec.get("shields") and not stats[unit]["shields"]:
            bad.append(f"{where}: {unit} 에는 실드가 없습니다. shields 를 빼고 hp 를 올리세요")
        if not 1 <= spec["hp"] <= 60000 or not 0 <= spec["armor"] <= 200:
            bad.append(f"{where}: hp 는 1~60000, armor 는 0~200 입니다")
    if any(unit not in stats for _, unit, _ in fighters(design) + structures(design)):
        raise Rejected({"칸의 값": bad})         # 유닛을 모르면 나머지를 잴 수 없다
    shot = {}
    for where, unit, spec in fighters(design):
        if "damage" in spec:
            if not weapons(stats, unit):
                bad.append(f"{where}: {unit} 는 때리지 못합니다. damage 를 빼세요")
            for w in weapons(stats, unit) - {27, 82}:
                value = (spec["damage"], spec.get("bonus", 0))
                if w in shot and shot[w][0] != value:
                    bad.append(f"{where} 와 {shot[w][1]} 는 같은 무기를 씁니다. damage 를 같게 하거나 다른 유닛을 쓰세요")
                shot[w] = (value, where)
        elif weapons(stats, unit) and unit not in ("Terran Bunker",):
            bad.append(f"{where}: {unit} 의 damage 를 적으세요. 안 적으면 원래 피해가 남아 재는 것과 달라집니다")
    others = set(seen) | {design["choose"]["unit"], design["raids"]["rift"], design["inns"]["town"]["unit"], design["inns"]["camp"]["unit"]}
    for lab in {u for c in h["classes"] if c["unit"] in stats for u in labs_of(stats, c)}:
        if lab in others:
            bad.append(f"{lab} 은 영웅의 강화소라 다른 데 못 씁니다")
    shown = [design["inns"]["town"]["unit"], design["inns"]["camp"]["unit"], design["raids"]["rift"], design["choose"]["unit"]]
    bad += [f"{u}: 여관·틈·고르는 유닛에 쓴 것을 다른 데서도 씁니다" for u in shown if u in seen or shown.count(u) > 1]
    if design["raids"]["rift"] not in RIFTS:
        bad.append(f"raids.rift: {', '.join(sorted(RIFTS))} 가운데 하나입니다")
    for z in design["zones"][:-1]:
        if z["gate"]["unit"] not in GATE:
            bad.append(f"zones {z['id']}.gate.unit: {', '.join(GATE)} 만 씁니다. 다른 건물은 사이에 틈이 있어 작은 유닛이 샙니다")
    # 구역
    n = len(design["zones"])
    if not 2 <= n <= 4:
        bad.append("zones: 2~4개입니다")
    if len({z["id"] for z in design["zones"]}) < n:
        bad.append("zones: id 가 겹칩니다")
    for z in design["zones"]:
        used = {f for p in z["packs"] for f in p} | set(z["guards"])
        keys(f"zones {z['id']}.boss", z["boss"], SPEC, bad)
        bad += [f"zones {z['id']}: foes 에 없는 적입니다: {f}" for f in used if f not in design["foes"]]
        bad += [f"zones {z['id']}.buildings: works 에 없는 건물입니다: {b[0]}" for b in z["buildings"] if b[0] not in design["works"]]
        if not z["packs"] or not (z["spawns"] if isinstance(z["spawns"], list) else 2 <= z["spawns"] <= 6):
            bad.append(f"zones {z['id']}: packs 가 비었거나 spawns 가 2~6 이 아닙니다")
        if not 6 <= z["cap"] <= 40 or not 8 <= z["every"] <= 60:
            bad.append(f"zones {z['id']}: cap 은 6~40, every 는 8~60초입니다")
    same = [tuple(sorted((f, c) for f, c in p.items())) for z in design["zones"] for p in z["packs"]]
    if len(set(same)) < max(3, len(same) * 2 // 3):
        bad.append("zones: 구역마다 나오는 무리(packs)가 거의 같습니다. 셋에 둘은 다르게 하세요")
    if set(camp["plunder"]) != {"every", "men", "ore"} or not 5 <= camp["plunder"]["every"] <= 60 or not 2 <= camp["plunder"]["men"] <= 10:
        bad.append("camp.plunder: every(5~60초), men(2~10명), ore 를 적으세요")
    r = design["raids"]
    if not 60 <= r["first"] <= 600 or not 45 <= r["every"] <= 400:
        bad.append("raids: first 는 60~600초, every 는 45~400초입니다")
    if len(r["waves"]) < 4:
        bad.append("raids.waves: 네 번 이상 적으세요. 마지막 습격은 끝까지 되풀이됩니다")
    for i, w in enumerate(r["waves"], 1):
        if w.get("to") not in ("town", "camp") or any(f not in design["foes"] for f in w.get("foes", {"?": 1})):
            bad.append(f"raids.waves {i}: to 는 town 이나 camp, foes 는 design.foes 의 이름입니다")
    if len(design["crowd"]) != design["players"] or design["crowd"][0] != 1:
        bad.append("crowd: 사람 수마다 하나씩, 첫 값은 1입니다")
    share = design["boss_share"]
    if len(share) != design["players"] or share != sorted(share) or not 20 <= share[0] <= share[-1] == 100:
        bad.append("boss_share: 사람 수마다 하나씩, 20~100 사이에서 커지고 마지막은 100입니다")
    p = design["stand_in"]
    base = town["workers"] + sum(camp["guards"].values()) + max(sum(g.values()) for g in p["town"]["guards"]) + h["seats"]
    base += sum(n for u, n in camp["start"] if u == "Zerg Overlord")
    if p["cap"] < base + 15:
        bad.append(f"stand_in.cap: 지키는 병력과 일꾼만 {base}기라, {base + 15} 이상이어야 지원군이 계속 나옵니다")
    if not 8 <= p["wait"] <= 30:
        bad.append("stand_in.wait: 구역 어귀에 이만큼 모이면 더 안 보냅니다. 8~30 입니다")
    for side, have in (("town", town["troops"]), ("camp", camp["warriors"])):
        bad += [f"stand_in.{side}: {u} 는 그 역할이 뽑는 유닛이 아닙니다" for s in p[side]["squads"] + p[side].get("guards", []) for u in s if u not in have]
    bad += [f"town.guards: {u} 는 town.troops 에 없습니다" for u in town["guards"] if u not in town["troops"]]
    bad += [f"camp.guards: {u} 는 camp.warriors 에 없습니다" for u in camp["guards"] if u not in camp["warriors"]]
    bad += [f"heroes.friends: {f['unit']} 는 town.troops 나 camp.warriors 에 없습니다" for f in h["friends"] if f["unit"] not in {**town["troops"], **camp["warriors"]}]
    if [f["kills"] for f in h["friends"]] != sorted({f["kills"] for f in h["friends"]}):
        bad.append("heroes.friends: kills 는 커지는 차례로 적으세요")
    for key in ("goal",):
        bad += [f"text.goal.{k} 가 없습니다" for k in ("choose", "town", "camp", "hero") if k not in design["text"][key]]
    # 목표는 게임 내내 다시 보는 글이다. 제목, 이기는 조건, 지는 조건이 색으로 갈려야 한다
    for k, colors in (("choose", ("노랑",)), ("town", ("노랑", "초록", "빨강")), ("camp", ("노랑", "초록", "빨강")), ("hero", ("노랑", "초록", "빨강"))):
        lack = [c for c in colors if "{%s}" % c not in design["text"]["goal"].get(k, "")]
        if lack and k in design["text"]["goal"]:
            bad.append(f"text.goal.{k}: {{{'}, {'.join(lack)}}} 색이 없습니다. 제목은 노랑, 이기는 조건은 초록, 지는 조건은 빨강으로 적으세요")
    if "{price}" not in design["text"]["inn_sign"] or "{inn_town}" not in design["text"]["inn_sign"]:
        bad.append("text.inn_sign: 마을 여관의 이름입니다. {inn_town} 과 영웅 부활 값 {price} 을 넣으세요. 돈이 드는 자리에서 값이 보여야 합니다")
    want = {"picked": ["town", "camp", *[c["id"] for c in h["classes"]]], "inn": ["town", "camp"], "opened": [z["id"] for z in design["zones"][:-1]],
            "enter": [z["id"] for z in design["zones"]], "forces": ["people", "foes"]}
    for key, ids in want.items():
        bad += [f"text.{key}.{i} 가 없습니다" for i in ids if i not in design["text"][key]]
    if len(design["worries"]) < 3 or not design["concept"]:
        bad.append("concept, worries: 상황 한 문장과, 역할 셋이 저마다 계속 하는 고민을 적으세요")
    if bad:
        raise Rejected({"칸의 값": bad})
