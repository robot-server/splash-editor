"""설계 파일을 읽고, 맵을 만들지 않아도 알 수 있는 잘못을 모두 모아 알린다.

설계는 거점(bases), 영웅(heroes), 구역(zones), 이기는 길(win), 지는 길(lose)의 조각을 골라 짠다. 무엇을 보고 정하는지는
NOTES.md 에 있다. 여기서 거절하는 것은 놀 수 없는 것뿐이고, 취향은 Notes 에 적어 알리기만 한다.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.realpath(os.path.join(HERE, "..", "..", "scripts")))
import scmap  # noqa: E402
import unit_facts as F  # noqa: E402
import check_buttons as B  # noqa: E402  무엇을 어디서 뽑고 무엇이 있어야 하는지의 표
from scmap import CliError  # noqa: E402

BEACON, CHOOSER = "Terran Beacon", "Terran Civilian"
# 공격·방어 업그레이드 번호 -> 올리는 건물, 2단계부터 있어야 하는 건물
LABS = {**{u: ("Terran Engineering Bay", "Terran Science Facility") for u in (7, 0)}, **{u: ("Terran Armory", "Terran Science Facility") for u in (8, 1)},
        **{u: ("Protoss Forge", "Protoss Templar Archives") for u in (13, 5)}, **{u: ("Zerg Evolution Chamber", "Zerg Hive") for u in (10, 11, 3)}}
OPEN_TECH = {0, 3, 5, 11, 34}  # 열어 두는 기술: 스팀팩, 마인, 시즈, 버로우, 메딕 치료. 숨거나 마법을 쓰는 것은 모의가 못 재서 막는다
# 사거리·속도 업그레이드. 버튼을 만들지 않고 처음부터 붙여 둔다
WITH = {"Terran Marine": [16], "Terran Vulture": [17], "Jim Raynor (Vulture)": [17], "Terran Goliath": [54], "Protoss Zealot": [34],
        "Protoss Dragoon": [33], "Protoss Reaver": [36], "Zerg Zergling": [27, 28], "Zerg Hydralisk": [29, 30], "Zerg Ultralisk": [52, 53], "Terran Medic": [51]}
TANK, SIEGE = "Terran Siege Tank (Tank Mode)", "Terran Siege Tank (Siege Mode)"
# 종족마다 회관, 일꾼, 인구를 주는 것, 가스 건물, 병사가 들어가는 건물
RACES = {"terran": ("Terran Command Center", "Terran SCV", "Terran Supply Depot", "Terran Refinery", "Terran Bunker", 2),
         "protoss": ("Protoss Nexus", "Protoss Probe", "Protoss Pylon", "Protoss Assimilator", None, 4),
         "zerg": ("Zerg Hatchery", "Zerg Drone", "Zerg Overlord", "Zerg Extractor", None, 1)}
ADDONS = {"Terran Machine Shop", "Terran Covert Ops", "Terran Control Tower", "Terran Physics Lab", "Terran Comsat Station", "Terran Nuclear Silo"}
FADES = {"Zerg Broodling"}      # 얼마 뒤 저절로 사라진다
LETTER = {"terran": "T", "protoss": "P", "zerg": "Z"}
AI = {"easy": "LOf", "medium": "MED", "difficult": "HIf", "insane": "SUP"}      # 게임에 든 캠페인 AI. 종족 글자를 앞에 붙인다(설치본의 aiscript.bin 에서 읽었다)
LEVELS = {"쉬움": (.75, 1), "보통": (.45, .9), "어려움": (.15, .6), "아주 어려움": (.03, .3)}      # 서툰 사람들로 재서 이기는 폭
BEND = {"similar", "roles", "terrain", "eud", "smith", "players", "levels"}
SEATS = 6                      # 사람 자리의 최대. P7 은 빈 역할을 맡는 편, P8 은 적이라 둘은 컴퓨터가 꼭 쓴다
SHELLS = {"Protoss Scarab": 5, "Protoss Interceptor": 4}      # 채워 주는 탄의 수. 업그레이드 없이 들 수 있는 만큼
TOP_LEVEL = 255                # 공·방업의 기본 끝 단계. heroes.levels 로 바꾼다
ALONE = .5                     # 인원 보정의 기본값: 혼자일 때 나오는 적의 수. 가득 차면 1 이다

GUIDE = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

정해진 맵은 없습니다. 아래를 이번 컨셉에 맞춰 고르세요. 칸의 뜻은 NOTES.md 에 있습니다. examples/ 는 꼴을 보는 것이고, 닮으면 거절됩니다.

  1. concept, worries      상황 한 문장, 역할마다 계속 하는 고민
  2. difficulty            사람 자리(players)는 안 적으면 여섯. 몇 명이 어떤 역할로 할 때에 맞출지(crew), 난이도, 바라는 길이
  3. bases, heroes         나눌 역할. 거점 0~3곳(캐는 곳, 약탈하는 곳)과 영웅
  4. zones                 구역의 차례와 갈림(after), 무엇을 하면 끝나는지(goal), 적이 나오는 방식(flow)
  5. lairs                 적의 본진: 언제 깨어나 쳐들어오는지
  6. win, lose             이기는 길. 모두가 지는 길은 바랄 때만
  7. foes, works           적, 적 건물
  8. size, terrain         구도, isom 이나 rect
  9. inns                  낫는 곳: 어느 거점이 어떤 건물로 짓는지, 누구에게
  10. text                 글 전부

재기만 하려면 --check 를 붙입니다."""


class Rejected(ValueError):
    """놀 수 없는 설계. 까닭을 종류별로 모두 모아 알린다."""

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
        design = json.load(f, object_pairs_hook=once)
    design.setdefault("players", SEATS)          # 안 적으면 자리를 남기지 않는다
    return design


def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return {row["name"]: {**row, "id": int(n)} for n, row in json.loads(proc.stdout).items()}


NAME = {n: v["name"] for n, v in B.STAT.items()}
NUMBER = {v: n for n, v in NAME.items()}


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
    have = {w for w in (gun["ground_weapon"], gun["air_weapon"]) if w < 130} | ({27} if name == TANK else set())
    return have or {g["weapon"] for g in (F.gun(name), F.gun(name, "air")) if g}      # 스캐럽과 인터셉터에 든 무기


def upgrades_of(stats, unit) -> tuple:
    """(공격, 방어) 업그레이드 번호. 올릴 건물이 없으면 None."""
    a, b = guns(stats, unit)["ground_dmg_upgrade"], stats[unit]["armor_upgrade"]
    return (a if a in LABS else None), (b if b in LABS else None)


def labs_of(stats, unit) -> list:
    """강화소에 놓을 건물: 올리는 건물과 2단계부터 있어야 하는 건물."""
    return list(dict.fromkeys(b for u in upgrades_of(stats, unit) if u is not None for b in LABS[u]))


def lab_gifts(stats, unit) -> list:
    labs = labs_of(stats, unit)
    return labs + ["Protoss Pylon"] * any(u.startswith("Protoss") for u in labs)


# ------------------------------------------------------------------ 거점

def bases(design) -> list:
    return design.get("bases", [])


def heroes(design) -> dict:
    return design.get("heroes") or {"seats": 0, "classes": [], "friends": []}


def raids(design) -> dict:
    return design.get("raids") or {"rifts": [], "waves": []}


def lairs(design) -> list:
    """적의 본진. 깨어나면 게임의 AI 가 캐고 짓고 쳐들어온다."""
    return design.get("lairs", [])


def fields(design) -> list:
    return design.get("fields", [])


def inn_name(design, inn) -> str:
    """짓는 여관은 건물 이름이 곧 여관 이름이다."""
    return inn["name"] if "name" in inn else next(b for b in bases(design) if b["id"] == inn["base"])["buildings"][inn["unit"]]["name"]


def ident(row) -> str:
    return row["id"]


def hall(base) -> str:
    return RACES[base["race"]][0]


def has_hall(base) -> bool:
    return hall(base) in base["buildings"]


def maker(unit: str) -> str | None:
    """그 유닛을 뽑는 건물."""
    n = NUMBER.get(unit)
    return next((NAME[b] for b, made in B.MK.items() if n in made and b not in (7, 41, 64)), None)


def wants(unit: str) -> list:
    """뽑거나 지으려면 있어야 하는 건물."""
    return [NAME[alt[0]] for alt in B.MREQ.get(NUMBER[unit], [])]


def needs(unit: str) -> list:
    return [maker(unit), *wants(unit)]


def built(base) -> list:
    """일꾼이 지을 수 있는 것: 값(ore)을 적은 건물."""
    return [u for u, s in base["buildings"].items() if "ore" in s] if "mine" in base else []


def missing(base) -> dict:
    """뽑고 지으려면 있어야 하는데 처음부터 있지도 지을 수도 없는 것 -> 그것이 있어야 하는 것."""
    have = {row[0] for row in base["start"]} | set(built(base)) | ({hall(base)} if has_hall(base) else set())
    out = {}
    for unit in [*base["troops"], *built(base)]:
        for b in (needs(unit) if unit in base["troops"] else wants(unit)):
            if b not in have:
                out.setdefault(b, unit)
    return out


def kinds(base) -> list:
    """맡은 사람에게 통째로 넘기는 종류."""
    _, worker, house, *_ = RACES[base["race"]]
    more = ([worker] if "mine" in base else []) + ([SIEGE] if TANK in base["troops"] else []) + ([house] if house == "Zerg Overlord" else [])
    return list(dict.fromkeys([*more, *base["troops"], *base["buildings"]]))


def works_of(base) -> str:
    """처음부터 갖고 있는, 첫 유닛을 뽑는 건물. 무너지면 대행 부대도 더 안 나온다."""
    return maker(next(iter(base["troops"])))


def heir(base) -> dict | None:
    return base.get("leader", {}).get("then", {}).get("heir")


def spawns(z) -> int:
    return z["spawns"] if isinstance(z["spawns"], int) else len(z["spawns"])


def bosses(design) -> list:
    return [(k, z) for k, z in enumerate(design["zones"], 1) if "boss" in z]


def tricks(design) -> list:
    """[(구역 번호, 구역, 재주)]"""
    return [(k, z, t) for k, z in bosses(design) for t in z["boss"].get("tricks", [])]


def ranks(design) -> list:
    return heroes(design).get("stand_in", {}).get("ranks", [])


def troops(design) -> dict:
    return {u: s for b in bases(design) for u, s in b["troops"].items()}


def ways(design) -> list:
    """길: (한쪽 id, 다른 쪽 id, 지나갈 자리들)."""
    return [(*w["link"], [tuple(p) for p in w.get("by", [])]) for w in design["terrain"]["ways"]]


def gates(design) -> list:
    """문이 서는 길: 나중에 열리는 구역에 닿는 길마다 하나. locks 의 구역이 모두 열리면 부서진다."""
    late = {z["id"] for z in design["zones"] if z["after"]}
    out = [{"link": (a, b), "locks": [x for x in (a, b) if x in late]} for a, b, _ in ways(design)]
    return [{**g, "n": n} for n, g in enumerate((g for g in out if g["locks"]), 1)]


def natives(stats, race) -> set:
    """AI 가 짓고 뽑을 수 있는 그 종족의 모든 것."""
    return {u for u, r in stats.items() if r["id"] < 228 and u.startswith(race.capitalize() + " ")}


def dues(design, stats, unit) -> dict:
    """적 본진의 AI 도 값을 내고 뽑는다. 설계가 값을 안 적은 그 종족의 유닛은 게임의 원래 값을 쓴다."""
    if not any(unit in natives(stats, x["race"]) for x in lairs(design)):
        return {}
    row = stats[unit]
    return {"ore": row["minerals"], "gas": row["gas"], "seconds": row["build_time"] / 23.81}


def scale(design) -> list:
    """인원 보정: 사람 수마다 나오는 적의 수(가득 찼을 때를 1 로 본 배수). 안 적으면 켜져 있고, "off" 면 몇 명이 하든 가득 찬 수가 나온다."""
    have, n = design.get("scale", {}), design["players"]
    if not isinstance(have, dict) or n == 1:
        return [1] * n
    return have.get("foes") or [round(ALONE + (1 - ALONE) * i / (n - 1), 2) for i in range(n)]


def crowd(design, n, heads) -> int:
    return max(1, round(n * scale(design)[heads - 1]))


def levels(design) -> dict:
    """영웅의 공·방업: {attack: (끝 단계, 시작 단계), armor: ...}."""
    h = heroes(design)
    return {k: (h.get("levels", {}).get(k, TOP_LEVEL), h.get("start", {}).get(k, 0)) for k in ("attack", "armor")}


def fighters(design) -> list:
    """능력치를 새로 정하는 것: (설계의 어디, 유닛, 설정)."""
    out = []
    for b in bases(design):
        if "leader" in b:
            out.append((f"bases {b['id']}.leader", b["leader"]["unit"], b["leader"]))
        if heir(b):
            out.append((f"bases {b['id']}.leader.then.heir", heir(b)["unit"], heir(b)))
        out += [(f"bases {b['id']}.troops {u}", u, s) for u, s in b["troops"].items()]
    out += [(f"heroes.classes {c['id']}", c["unit"], c) for c in heroes(design)["classes"]]
    out += [(f"heroes.stand_in.ranks {n}", r["unit"], r) for n, r in enumerate(ranks(design), 1)]
    out += [(f"foes {k}", s["unit"], s) for k, s in design["foes"].items()] + [(f"works {u}", u, s) for u, s in design["works"].items()]
    return out + [(f"zones {z['id']}.boss", z["boss"]["unit"], z["boss"]) for _, z in bosses(design)]


def structures(design) -> list:
    return [(f"bases {b['id']}.buildings {u}", u, s) for b in bases(design) for u, s in b["buildings"].items()]


def props(design) -> list:
    """이름만 붙이는 것: (어디, 유닛)."""
    out = [(f"inns {i['id']}", i["unit"]) for i in design["inns"] if "base" not in i] + [(f"raids.rifts {r['id']}", r["unit"]) for r in raids(design)["rifts"]]
    return out + ([("gate.unit", design["gate"]["unit"])] if "gate" in design else []) + [("choose.unit", design["choose"]["unit"])]


def made(design) -> list:
    """트리거가 만드는 유닛: (설계의 어디, 유닛). 게임이 못 만드는 것은 조용히 안 나오고, 우두머리가 안 나오면 거점을 바로 잃는다."""
    out = [(w, u) for w, u, _ in fighters(design) if not w.startswith(("zones", "works"))] + [("choose.unit", design["choose"]["unit"])]
    return out + [("적 재주 strike 의 표시", flash(design))] * any(t["kind"] == "strike" for _, _, t in tricks(design))


def flash(design) -> str:
    """strike 가 떨어질 자리를 알리는 번쩍임. 만들자마자 터뜨린다. 나는 유닛이라 병사가 몰린 자리에도 만들어진다."""
    used = {u for _, u, _ in fighters(design) + structures(design)} | {u for _, u in props(design)}
    return next(u for u in ("Protoss Corsair", "Protoss Scout", "Protoss Shuttle", "Terran Wraith") if u not in used)


def hidden(design, stats, side) -> bool:
    """늘 숨어 있는 유닛이 그쪽에 있나. 있으면 상대에게 시야를 나눠 보이게 한다. 안 그러면 아무도 못 친다."""
    foe = lambda w: w.startswith(("foes", "zones", "works"))
    return any(stats[u]["permanent_cloak"] for w, u, _ in fighters(design) if foe(w) == (side == "foes"))


def casters(design, stats) -> set:
    """무기 없이 마법으로 싸우는 병사와 영웅. 마법을 열어 준다."""
    return {u for u in troops(design) if stats[u]["spellcaster"] and not weapons(stats, u) and u != "Terran Medic"}


def ammo(design, side) -> list:
    """탄을 채워 줘야 쏘는 유닛. side 는 foes(적) 나 ours(사람과 빈 역할을 맡는 컴퓨터)."""
    foe = lambda w: w.startswith(("foes", "zones", "works"))
    return sorted({u for w, u, _ in fighters(design) if u in F.AMMO and foe(w) == (side == "foes")})


def in_play(design) -> set:
    """맵에 나올 수 있는 모든 종류. 이들의 죽음 수는 변수로 쓰지 않는다."""
    out = {u for _, u, _ in fighters(design) + structures(design)} | {u for _, u in props(design)} | {u for b in bases(design) for u in kinds(b)}
    out |= {F.AMMO[u] for _, u, _ in fighters(design) if u in F.AMMO} | ({flash(design)} if any(t["kind"] == "strike" for _, _, t in tricks(design)) else set())
    return out | {b for pair in LABS.values() for b in pair} | {BEACON, "Start Location", "Map Revealer", "Zerg Larva", "Zerg Egg", "Protoss Pylon"}


def names(design) -> dict:
    """글에서 쓰는 이름. 설계에서 이름을 바꾸면 글도 따라 바뀐다."""
    out = {}
    for b in bases(design):
        i = b["id"]
        out[f"base_{i}"] = b["name"]
        if has_hall(b):
            out[f"hall_{i}"] = b["buildings"][hall(b)]["name"]
        if "leader" in b:
            out[f"leader_{i}"] = b["leader"]["name"]
            out[f"exile_{i}"] = b["leader"].get("then", {}).get("exile", 0)
            out[f"refund_{i}"] = b["leader"].get("then", {}).get("lost", {}).get("ore", 0)
        if heir(b):
            out[f"heir_{i}"] = heir(b)["name"]
        if "plunder" in b:
            out.update({f"plunder_{i}": b["plunder"]["ore"], f"men_{i}": b["plunder"]["men"], f"every_{i}": b["plunder"]["every"]})
        for u, s in b["troops"].items():
            out[slug(u)] = s["name"]
    out.update({"foe_" + k: f["name"] for k, f in design["foes"].items()})
    for z in design["zones"]:
        out["zone_" + z["id"]] = z["name"]
        if "boss" in z:
            out["boss_" + z["id"]] = z["boss"]["name"]
    for i in design["inns"]:
        out["inn_" + i["id"]], out["inn_price_" + i["id"]] = inn_name(design, i), i.get("price", 0)
        if "base" in i:
            out["inn_ore_" + i["id"]] = next(b for b in bases(design) if b["id"] == i["base"])["buildings"][i["unit"]].get("ore", 0)
    out.update({"lair_" + x["id"]: x["name"] for x in lairs(design)})
    rev = heroes(design).get("revive") or {}
    out.update(seconds=design["choose"]["seconds"], revive=rev.get("seconds", 0), price=rev.get("ore", 0), gas=heroes(design).get("gas", 0),
               minutes=next((x["minutes"] for x in design["lose"] if "minutes" in x), 0), survive=design["win"].get("survive", 0))
    return out


# ------------------------------------------------------------------ 글 가운데 이 설계가 쓰는 것

def texts(design) -> dict:
    """이 설계가 쓰는 글: 칸 -> None(글 하나) 이나 있어야 하는 이름들."""
    h, z = heroes(design), design["zones"]
    out = dict.fromkeys(["title", "description", "board", "briefing", "intro", "full", "begin", "won", "chooser", "beacon"])
    if design["lose"]:
        out["lost"] = None
    if lairs(design):
        out["wake"] = [x["id"] for x in lairs(design)]
    out["forces"] = ["people", "foes"]
    out["goal"] = ["choose", *map(ident, bases(design)), *(["hero"] if h["classes"] else [])]
    out["picked"] = [*map(ident, bases(design)), *map(ident, h["classes"])]
    out["enter"], out["cleared"] = [x["id"] for x in z], [x["id"] for x in z if x["id"] not in design["win"].get("clear", []) or len(design["win"]["clear"]) > 1]
    if h["classes"]:
        out.update(lab=None, **(dict.fromkeys(["fallen", "back"]) if h["revive"] else {}))
        if h["friends"]:
            out["friend"] = None
        if not h["revive"] or "lives" in h["revive"]:
            out["hero_out"] = None
        if h["revive"].get("ore"):
            out["revive_sign"] = None
    if design["inns"]:
        out["healed"] = None
    if any(i.get("price") for i in design["inns"]):
        out["inn_sign"] = None
    if "gate" in design:
        out["gate"] = None
    if raids(design)["waves"]:
        out["raid"] = None
    then = [b["leader"].get("then", {}) for b in bases(design) if "leader" in b]
    if any("exile" in t for t in then):
        out.update(exile=None, returned=None)
    if any("lost" in t for t in then):
        out["seized"] = None
    if any("heir" in t for t in then):
        out.update(heir=None, out=None)
    strikes = [x["id"] for _, x, t in tricks(design) if t["kind"] == "strike"]
    if strikes:
        out["strike"] = strikes
    if any("minutes" in x for x in design["lose"]) or "survive" in design["win"]:
        out["left"] = None
    return out


# ------------------------------------------------------------------ 검사

TOP = ({"concept", "worries", "players", "difficulty", "size", "terrain", "choose", "bases", "inns", "zones", "foes", "works", "win", "lose", "reward", "allies", "text"},
       {"heroes", "raids", "gate", "scale", "sounds", "bend", "lairs", "fields"})
SPEC = ({"unit", "name", "hp", "armor"}, {"damage", "shields"})
ROOM = {"radius", "shape", "parts"}
RULES = {
    "difficulty": ({"level", "crew", "minutes"}, set()),
    "terrain": ({"tileset", "how", "base", "ground", "ways"}, {"seed", "rough", "road", "bend", "inset", "bars", "paint", "doodads", "wall"}),
    "choose": ({"at", "seconds", "unit"}, ROOM | {"pads"}),
    "bases": ({"id", "name", "at", "race", "ore", "gas", "start", "guards", "troops", "buildings"},
              ROOM | {"mine", "bounty", "plunder", "relief", "leader", "stand_in"}),
    "mine": ({"side", "patches", "each", "gas", "workers", "worker"}, set()),
    "worker": ({"name", "ore", "seconds"}, {"hp"}),
    "troops": ({"name", "hp", "armor", "ore", "seconds"}, {"damage", "shields", "gas"}),
    "buildings": ({"name", "hp", "armor"}, {"shields", "ore", "gas", "seconds"}),
    "base stand_in": ({"guards", "guard_every", "squads", "every"}, set()),
    "heroes": ({"seats", "classes", "home", "score", "gas", "cost", "revive", "friends"}, {"stand_in", "smith", "levels", "start"}),
    "smith": ({"at"}, ROOM),
    "classes": ({"id", "name", "unit", "hp", "armor", "damage", "bonus"}, {"shields", "lab"}),
    "inns": ({"id", "unit", "every", "for"}, ROOM | {"base", "name", "at", "price"}),
    "lairs": ({"id", "name", "at", "race", "start", "mine", "wakes"}, ROOM),
    "lair mine": ({"side", "patches", "each", "workers"}, {"gas"}), "fields": ({"at", "side", "patches", "each"}, {"gas"}),
    "zones": ({"id", "name", "at", "after", "goal", "flow", "spawns", "packs", "guards", "buildings"}, ROOM | {"boss"}),
    "flow": ({"kind", "every", "cap"}, set()),
    "raids": ({"rifts", "first", "every", "waves"}, set()),
    "rifts": ({"id", "at", "unit", "name"}, set()), "waves": ({"to", "from", "foes"}, set()),
    "reward": ({"ore", "gas"}, set()), "allies": ({"cap", "wait"}, set()), "gate": ({"unit"}, set())}
TRICKS = {"call": {"every", "foes"}, "strike": {"every", "warn", "size", "kills"}, "blink": {"every"}, "roam": {"every"}, "march": {"after", "to"}}


def keys(where, have, rule, bad) -> bool:
    must, may = rule
    if not isinstance(have, dict):
        bad.append(f"{where}: 이름과 값의 묶음이어야 합니다")
        return False
    bad += [f"{where}.{k} 가 없습니다" for k in sorted(must - set(have))] + [f"{where}.{k} 는 모르는 칸입니다. 쓸 수 있는 것: {', '.join(sorted(must | may))}" for k in sorted(set(have) - must - may)]
    return must <= set(have)


def shape(design) -> list:
    """빠지거나 모르는 칸."""
    bad = []
    keys("설계", design, TOP, bad)
    if bad:
        return bad
    for name in ("difficulty", "terrain", "choose", "reward", "allies"):
        keys(name, design[name], RULES[name], bad)
    for name in ("raids", "heroes", "gate"):
        if name in design:
            keys(name, design[name], RULES[name], bad)
    if "smith" in design.get("heroes", {}) and keys("heroes.smith", design["heroes"]["smith"], RULES["smith"], bad) and not set(design["heroes"]["smith"]) & {"radius", "parts"}:
        bad.append("heroes.smith: radius 나 parts 로 크기를 적으세요")
    rows = [("bases", b) for b in bases(design)] + [("inns", i) for i in design["inns"]] + [("zones", z) for z in design["zones"]]
    rows += [("classes", c) for c in design.get("heroes", {}).get("classes", [])] + [("rifts", r) for r in design.get("raids", {}).get("rifts", [])]
    rows += [("waves", w) for w in design.get("raids", {}).get("waves", [])] + [("lairs", x) for x in lairs(design)] + [("fields", x) for x in fields(design)]
    for name, row in rows:
        keys(f"{name} {row.get('id', '')}".strip(), row, RULES[name], bad)
        if name in ("bases", "zones", "lairs") and not (set(row) & {"radius", "parts"}):
            bad.append(f"{name} {row.get('id')}: radius 나 parts 로 크기를 적으세요")
    for b in bases(design):
        i = f"bases {b.get('id')}"
        if "mine" in b and keys(f"{i}.mine", b["mine"], RULES["mine"], bad):
            keys(f"{i}.mine.worker", b["mine"]["worker"], RULES["worker"], bad)
        if "stand_in" in b:
            keys(f"{i}.stand_in", b["stand_in"], RULES["base stand_in"], bad)
        for kind in ("troops", "buildings"):
            for u, s in b.get(kind, {}).items():
                keys(f"{i}.{kind} {u}", s, RULES[kind], bad)
        for who, s in (("leader", b.get("leader")), ("leader.then.heir", b.get("leader", {}).get("then", {}).get("heir"))):
            if s:
                keys(f"{i}.{who}", {k: v for k, v in s.items() if k != "then"}, SPEC, bad)
    for i in design["inns"]:
        if set(i) & {"name", "at", "price"} and "base" in i or not set(i) & {"base"} and not {"name", "at"} <= set(i):
            bad.append(f"inns {i.get('id')}: 거점이 짓는 여관이면 base 와 unit(그 거점의 buildings 에 있는 건물)만, 처음부터 서 있는 여관이면 name 과 at 을 적으세요")
    for x in lairs(design):
        if "mine" in x:
            keys(f"lairs {x.get('id')}.mine", x["mine"], RULES["lair mine"], bad)
    for z in design["zones"]:
        if "flow" in z:
            keys(f"zones {z.get('id')}.flow", z["flow"], RULES["flow"], bad)
        if "boss" in z and keys(f"zones {z.get('id')}.boss", z["boss"], (SPEC[0] | {"damage"}, SPEC[1] | {"at", "tricks"}), bad):
            for t in z["boss"].get("tricks", []):
                if t.get("kind") not in TRICKS or set(t) != {"kind"} | TRICKS[t["kind"]]:
                    bad.append(f"zones {z.get('id')}.boss.tricks: {t}. 쓸 수 있는 것: " + ", ".join(f"{k}({', '.join(sorted(v))})" for k, v in TRICKS.items()))
    for k, f in design["foes"].items():
        keys(f"foes {k}", f, SPEC, bad)
    for u, s in design["works"].items():
        keys(f"works {u}", s, ({"name", "hp", "armor"}, {"damage", "shields"}), bad)
    return bad


def values(design, stats, notes) -> list:
    """칸은 다 있지만 놀 수 없는 것. 취향은 notes 에 적는다."""
    bad, h, z_ids = [], heroes(design), [z["id"] for z in design["zones"]]
    say, bend = bad.append, design.get("bend", {})
    ids = [*map(ident, bases(design)), *map(ident, h["classes"]), *z_ids, *map(ident, design["inns"]), *map(ident, raids(design)["rifts"]), *map(ident, lairs(design)), *(["smith"] if "smith" in h else [])]
    bad += [f"id 가 겹칩니다: {i}" for i in sorted({i for i in ids if ids.count(i) > 1})] + [f"id 는 영어 소문자로 짓습니다: {i}" for i in ids if not re.fullmatch(r"[a-z]+", i)]
    if set(bend) - BEND:
        say(f"bend: 쓸 수 있는 이름은 {', '.join(sorted(BEND))} 입니다. 사용자가 한 말을 까닭으로 적습니다")
    # 유닛
    for where, unit, spec in fighters(design) + structures(design) + [(w, u, {"hp": 1, "armor": 0}) for w, u in props(design)]:
        if unit not in stats:
            say(f"{where}: 없는 유닛입니다: {unit}")
            continue
        if spec.get("shields") and not stats[unit]["shields"]:
            say(f"{where}: {unit} 에는 실드가 없습니다. shields 를 빼고 hp 를 올리세요")
        if not 1 <= spec["hp"] <= 60000 or not 0 <= spec["armor"] <= 200:
            say(f"{where}: hp 는 1~60000, armor 는 0~200 입니다")
    if bad:
        return bad
    # 거점과 역할
    if len(bases(design)) > 3 or len({b["race"] for b in bases(design)}) < len(bases(design)) or any(b["race"] not in RACES for b in bases(design)):
        return bad + ["bases: 많아야 셋이고 race 가 저마다 달라야 합니다(terran, protoss, zerg). 같은 종족이면 두 거점의 건물과 병사가 섞여 넘어갑니다"]
    seats = len(bases(design)) + h["seats"]
    if 1 <= design["players"] < SEATS and "players" not in bend:
        say(f"players: 사람 자리를 {SEATS - design['players']}개 비워 두었습니다. {SEATS} 로 하고 영웅 자리(heroes.seats)나 거점을 더하세요. 사용자가 적게 해 달라고 했거나 컨셉에 꼭 필요하면 그 까닭을 bend.players 에 적으세요")
    if not 1 <= design["players"] <= SEATS or seats < design["players"]:
        say(f"players: 1~6 이고 역할 자리가 그만큼 있어야 합니다(지금 거점 {len(bases(design))} + 영웅 {h['seats']})")
    if not 0 <= h["seats"] <= min(6, len(h["classes"])) or len(h["classes"]) > 8 or bool(h["seats"]) != bool(h["classes"]):
        say("heroes: seats 는 1~6 이고 직업 수를 넘지 않게, 직업은 여덟까지입니다. 영웅이 없는 맵이면 heroes 를 통째로 빼세요")
    if seats == 0:
        say("bases 와 heroes 가 모두 비었습니다")
    if len(bases(design)) + bool(h["seats"]) < 2 and "roles" not in bend:
        say("bend.roles: 역할이 한 가지뿐입니다. 사람마다 하는 일이 다른 것이 이 레시피의 뼈대입니다. 사용자가 그렇게 해 달라고 했으면 그 말을 bend.roles 에 적으세요")
    for b in bases(design):
        i, race = f"bases {b['id']}", b["race"]
        group = RACES[race][5]
        if not b["troops"]:
            say(f"{i}.troops: 뽑는 유닛을 하나 이상 적으세요")
            continue
        for u in b["troops"]:
            if u not in stats or not maker(u) or not stats[u]["staredit_group"] & group or not stats[u]["staredit_group"] & 8:
                say(f"{i}.troops: {u} 는 {race} 건물에서 못 뽑습니다. 쓸 수 있는 것: " + ", ".join(sorted(trainable(stats, race))))
            elif u not in trainable(stats, race):
                say(f"{i}.troops: {u} 는 병사로 못 씁니다. 일꾼은 mine.worker 에, 대군주는 buildings 에 적습니다")
            elif stats[u]["flyer"] and "gate" in design:
                say(f"{i}.troops: {u} 는 날아서 닫힌 문을 넘어갑니다. 구역의 차례가 깨지니 zones 의 after 를 모두 비우고 gate 를 빼거나, 걷는 유닛을 쓰세요")
        if not any(u in stats and weapons(stats, u) for u in b["troops"]):
            say(f"{i}.troops: 때리는 유닛이 하나는 있어야 합니다")
        for u in b["buildings"]:
            if u not in stats or not stats[u]["staredit_group"] & group or not (stats[u]["staredit_group"] & 16 or u == "Zerg Overlord"):
                say(f"{i}.buildings: {u} 는 {race} 건물이 아닙니다")
        if bad:
            continue
        for u, why in missing(b).items():
            say(f"{i}: {why} 에는 {u} 가 있어야 합니다. start 에 놓거나 buildings 에 ore 와 seconds 를 적어 짓게 하세요")
        bad += [f"{i}.start: {row[0]} 는 붙어 있어야 쓰는 건물이라 미리 못 놓습니다. ore 와 seconds 를 적어 짓게 하세요" for row in b["start"] if row[0] in ADDONS]
        bad += [f"{i}.start: {row[0]} 의 능력치가 buildings 에 없습니다" for row in b["start"] if row[0] not in b["buildings"]]
        bad += [f"{i}.buildings {u}: ore 와 seconds 는 함께 적습니다" for u, s in b["buildings"].items() if ("ore" in s) != ("seconds" in s)]
        lab = {x for c in h["classes"] if c["unit"] in stats for x in labs_of(stats, c["unit"])}
        bad += [f"{i}.buildings: {u} 는 영웅의 강화소라 거점에서 못 씁니다" for u in b["buildings"] if u in lab]
        bad += [f"{i}.guards: {u} 는 troops 에 없습니다" for u in b["guards"] if u not in b["troops"]]
        if "mine" in b:
            if not has_hall(b):
                say(f"{i}.buildings: 캐려면 회관({hall(b)})이 있어야 합니다")
            if b["mine"]["side"] not in ("left", "right", "up", "down") or not 1 <= b["mine"]["patches"] <= 14:
                say(f"{i}.mine: side 는 left·right·up·down, patches 는 1~14 입니다")
            if any(s.get("gas") for s in [*b["troops"].values(), *b["buildings"].values()]) and not b["mine"]["gas"]:
                say(f"{i}: 가스가 드는 것이 있는데 mine.gas 가 false 입니다")
            if b["mine"]["gas"] and RACES[race][3] not in b["buildings"]:
                say(f"{i}.buildings: 가스를 캘 {RACES[race][3]} 를 적으세요")
        elif not (set(b) & {"bounty", "plunder"}):
            say(f"{i}: 돈이 들어올 길이 없습니다. mine, plunder, bounty 가운데 하나는 적으세요")
        elif any(s.get("gas") for s in b["troops"].values()):
            say(f"{i}.troops: 캐지 않는 거점은 가스가 안 들어옵니다. gas 를 빼세요")
        if "plunder" in b and (set(b["plunder"]) != {"every", "men", "ore"} or b["plunder"]["every"] < 1):
            say(f"{i}.plunder: every(초), men(명), ore 를 적으세요")
        if "bounty" in b and set(b["bounty"]) != {"score", "ore"}:
            say(f"{i}.bounty: score 와 ore 를 적으세요")
        then = b.get("leader", {}).get("then", {})
        if "leader" in b and (len(then) != 1 or not set(then) <= {"lost", "exile", "heir", "nothing"} or set(then.get("lost", {"ore": 0, "gas": 0, "workers": 1})) != {"ore", "gas", "workers"}):
            say(f"{i}.leader.then: 우두머리가 죽으면 어떻게 되는지 하나만 적으세요. lost({ore, gas, workers} 를 받고 거점을 영영 잃는다), exile(컴퓨터가 맡는 초), heir(뒤를 잇는 유닛, 그마저 죽으면 그 사람만 짐), nothing(true, 아무 일 없음)")
        if "stand_in" in b and works_of(b) not in {row[0] for row in b["start"]} | ({hall(b)} if has_hall(b) else set()):
            say(f"{i}.start: {works_of(b)} 가 처음부터 있어야 빈자리를 맡은 컴퓨터가 병사를 냅니다")
        if "stand_in" in b:
            bad += [f"{i}.stand_in: {u} 는 troops 에 없습니다" for row in b["stand_in"]["squads"] + b["stand_in"]["guards"] for u in row if u not in b["troops"]]
    if bad:
        return bad
    # 영웅
    for c in h["classes"]:
        u, row = c["unit"], stats[c["unit"]]
        if row["flyer"] or row["staredit_group"] & 16 or not weapons(stats, u) or u in F.DIES | FADES:
            say(f"heroes.classes {c['id']}: {u} 는 영웅으로 못 씁니다. 걸어 다니며 때리고, 때려도 죽지 않는 유닛이어야 합니다")
        elif upgrades_of(stats, u)[0] is None:
            say(f"heroes.classes {c['id']}: {u} 는 공격 업그레이드가 듣지 않아 키울 수 없습니다")
    if h["classes"]:
        if "smith" not in h and "smith" not in bend:
            say("heroes.smith: 강화소는 거점과 구역에서 떨어진 제 방에 모읍니다. {at, radius} 를 적고 terrain.ways 로 home 과 이으세요. 사용자가 거점 안에 두라고 했으면 그 말을 bend.smith 에 적으세요")
        elif "smith" in h and any("smith" in (a, b) and {a, b} & set(z_ids) for a, b, _ in ways(design)):
            say("terrain.ways: 강화소 방(smith)이 구역과 바로 이어져 있습니다. 거점과 이으세요")
        if h["home"] not in [*[b["id"] for b in bases(design)], *[i["id"] for i in design["inns"] if "base" not in i]]:
            say("heroes.home: 영웅이 나오는 거점의 id 입니다. 처음부터 서 있는 여관의 id 도 됩니다")
        if set(h["cost"]) != {"first", "step"} or not {"attack", "armor"} >= {*h.get("levels", {}), *h.get("start", {})} or not {"seconds", "ore", "lives"} >= set(h["revive"]):
            say("heroes: cost 는 first·step, levels 와 start 는 attack·armor, revive 는 seconds·ore·lives(빼면 끝없이) 입니다. 한 번 죽으면 끝이면 revive 를 {} 로 적으세요")
        elif h["revive"].get("ore") and not any("mine" in b or "bounty" in b or "plunder" in b for b in bases(design)):
            say("heroes.revive.ore: 돈을 낼 거점이 없습니다")
        elif h["revive"].get("ore") and any(b["id"] == h["home"] and not has_hall(b) for b in bases(design)):
            say("heroes.revive.ore: 부활 값을 회관 이름에 적어 보입니다. home 을 회관이 있는 거점이나 처음부터 서 있는 여관으로 하세요")
        if any(not 0 <= now <= top <= TOP_LEVEL for top, now in levels(design).values()):
            say(f"heroes.levels, heroes.start: 0~{TOP_LEVEL} 이고 시작이 끝보다 클 수 없습니다")
        elif any(top < TOP_LEVEL or now for top, now in levels(design).values()) and "levels" not in bend:
            say(f"heroes.levels: 공·방업은 0단계에서 {TOP_LEVEL}단계까지입니다. 영웅이 세지면 뒤 구역의 적을 키우세요. 사용자가 그렇게 막거나 시작하자고 했으면 그 말을 bend.levels 에 적으세요")
        if h["cost"].get("first", 0) + h["cost"].get("step", 0) * TOP_LEVEL > 65535:
            say("heroes.cost: 마지막 단계의 값이 65535 를 넘습니다")
        bad += [f"heroes.friends: {f['unit']} 는 어느 거점의 troops 에도 없습니다" for f in h["friends"] if f["unit"] not in troops(design)]
        if [f["kills"] for f in h["friends"]] != sorted({f["kills"] for f in h["friends"]}):
            say("heroes.friends: kills 는 커지는 차례로 적으세요")
    bad += [f"{w}: {u} 는 못 씁니다. {why}. 비슷한 다른 유닛을 고르세요" for w, u in made(design) for why in F.limits(u)]
    bad += [f"{w}: {u} 는 못 씁니다. {why}" for w, u, _ in fighters(design) + structures(design) if (w, u) not in made(design) for why in F.limits(u, "placed")]
    # 능력치와 무기는 종류마다 하나뿐이다
    seen, shot = {}, {}
    for where, unit, spec in fighters(design) + structures(design):
        if seen.setdefault(unit, where) != where:
            say(f"{where} 와 {seen[unit]} 가 같은 유닛({unit})입니다. 능력치는 종류마다 하나뿐이니 다른 유닛을 쓰세요")
    for where, unit, spec in fighters(design):
        if unit == "Zerg Lurker" and where.startswith(("foes", "zones")):
            say(f"{where}: {unit} 는 땅에 묻혀야 때리는데 여기의 적은 걸어 다녀 한 번도 못 때립니다. 사거리가 긴 다른 유닛을 쓰세요. 영웅으로는 됩니다")
        elif unit in F.DIES | FADES and (where.endswith(".boss") or ".leader" in where):
            say(f"{where}: {unit} 는 때리면 죽거나 곧 사라져 우두머리로 못 씁니다")
        if "damage" in spec and not weapons(stats, unit):
            say(f"{where}: {unit} 는 때리지 못합니다. damage 를 빼세요")
        elif "damage" not in spec and weapons(stats, unit):
            say(f"{where}: {unit} 의 damage 를 적으세요. 안 적으면 원래 피해가 남아 재는 것과 달라집니다")
        for w in weapons(stats, unit) - {27, 82}:
            value = (spec.get("damage"), spec.get("bonus", 0))
            if shot.setdefault(w, (value, where))[0] != value:
                say(f"{where} 와 {shot[w][1]} 는 같은 무기를 씁니다. damage 를 같게 하거나 다른 유닛을 쓰세요")
    used, lab = [u for _, u in props(design)], {x for c in h["classes"] for x in lab_gifts(stats, c["unit"])}
    bad += [f"{w}: {u} 는 다른 데서도 쓰는 유닛입니다. 이름과 능력치가 하나뿐이니 다른 것을 쓰세요" for w, u in props(design) if u in seen or u in lab or used.count(u) > 1]
    bad += [f"{u}: 영웅의 강화소라 다른 데 못 씁니다" for u in seen if u in lab - {"Protoss Pylon"}]
    # 구역
    if not 1 <= len(z_ids) <= 6:
        say("zones: 1~6곳입니다")
    for z in design["zones"]:
        i, goal = f"zones {z['id']}", z["goal"]
        if any(a not in z_ids or a == z["id"] for a in z["after"]):
            say(f"{i}.after: 먼저 끝내야 하는 구역의 id 목록입니다")
        if len(goal) != 1 or not set(goal) <= {"boss", "raze", "hold"}:
            say(f"{i}.goal: 하나만 적으세요. boss(true), raze(부술 건물 유닛), hold(들어가 버틸 초)")
        elif "boss" in goal and "boss" not in z:
            say(f"{i}.boss 가 없습니다. 우두머리 없이 하려면 goal 을 raze 나 hold 로 하세요")
        elif "raze" in goal and goal["raze"] not in [row[0] for row in z["buildings"]]:
            say(f"{i}.goal.raze: {goal['raze']} 가 그 구역의 buildings 에 없습니다")
        foes = {f for p in z["packs"] for f in p["foes"]} | set(z["guards"]) | {f for t in z.get("boss", {}).get("tricks", []) for f in t.get("foes", {})}
        bad += [f"{i}: foes 에 없는 적입니다: {f}" for f in sorted(foes) if f not in design["foes"]]
        bad += [f"{i}.buildings: works 에 없는 건물입니다: {row[0]}" for row in z["buildings"] if row[0] not in design["works"]]
        if any(p.get("do") not in ("patrol", "hold", "march") for p in z["packs"]):
            say(f"{i}.packs: [{{\"foes\": {{적: 수}}, \"do\": patrol(돈다) · hold(기다린다) · march(거점으로 간다)}}]")
        if z["flow"]["kind"] not in ("each", "turn", "burst") or not 1 <= z["flow"]["every"] or not 0 <= z["flow"]["cap"] <= 60 or not 1 <= spawns(z) <= 8:
            say(f"{i}.flow: kind 는 each(자리마다 제 무리), turn(한 자리씩 돌아가며), burst(모든 자리에서 모든 무리), cap 은 0~60. spawns 는 1~8")
        for t in z.get("boss", {}).get("tricks", []):
            if t["kind"] == "march" and t["to"] not in [b["id"] for b in bases(design)]:
                say(f"{i}.boss.tricks: march 의 to 는 거점의 id 입니다")
    spots = {*z_ids, *map(ident, bases(design)), *map(ident, raids(design)["rifts"]), *[i["id"] for i in design["inns"] if set(i) & {"radius", "parts"}], *map(ident, lairs(design)), *(["smith"] if "smith" in h else [])}
    for w in design["terrain"]["ways"]:
        if set(w) - {"link", "by"} or len(w.get("link", [])) != 2 or not set(w["link"]) <= spots:
            say(f"terrain.ways: {w}. {{\"link\": [이을 곳, 이을 곳], \"by\": [[지나갈 x, y]]}} 이고 거점, 구역, 틈, 적 본진, 방이 있는 여관의 id, 강화소 방(smith)을 씁니다")
    if not bad:
        seen_, line = {z_ids[0]}, [z_ids[0]]
        while line:
            here = line.pop()
            for a, b, _ in ways(design):
                for x, y in ((a, b), (b, a)):
                    if x == here and y not in seen_:
                        seen_.add(y)
                        line.append(y)
        if spots - seen_:
            say(f"terrain.ways: 이어지지 않은 곳이 있습니다: {', '.join(sorted(spots - seen_))}")
        left = {z["id"]: set(z["after"]) for z in design["zones"]}
        while any(not v for v in left.values()):
            done = [k for k, v in left.items() if not v]
            left = {k: v - set(done) for k, v in left.items() if k not in done}
        if left:
            say(f"zones: after 가 서로 물려 열리지 않는 구역이 있습니다: {', '.join(left)}")
        if any(z["after"] for z in design["zones"]) and "gate" not in design:
            say("gate: 나중에 열리는 구역이 있으니 길을 막을 건물을 적으세요")
        if not any(z["after"] for z in design["zones"]) and "gate" in design:
            say("gate: 나중에 열리는 구역이 없습니다. gate 를 빼세요")
    # 이기고 지는 길
    win = design["win"]
    if len(win) != 1 or not ("clear" in win and win["clear"] and set(win["clear"]) <= set(z_ids) or isinstance(win.get("survive"), (int, float))):
        say("win: clear([끝내야 하는 구역]) 나 survive(버틸 분) 하나를 적으세요")
    for x in design["lose"]:
        if "hall" in x and any(b["id"] == x["hall"] and has_hall(b) for b in bases(design)) or x == {"heroes": True} and h["seats"] or isinstance(x.get("minutes"), (int, float)) and "survive" not in win:
            continue
        say(f"lose: {x}. 쓸 수 있는 것: hall(회관이 있는 거점의 id), heroes(true, 영웅이 모두 쓰러지면), minutes(제한 시간. survive 와는 못 씀)")
    # 적의 본진
    for x in lairs(design):
        i = f"lairs {x['id']}"
        if x["race"] not in RACES:
            say(f"{i}.race: terran, protoss, zerg 가운데 하나입니다")
            continue
        main, _, _, gas, *_ = RACES[x["race"]]
        if main not in [row[0] for row in x["start"]] or not x["mine"]["workers"]:
            say(f"{i}: AI 가 캐고 지으려면 start 에 {main}, mine 에 workers 가 있어야 합니다")
        bad += [f"{i}.start: {row[0]} 는 {x['race']} 건물이 아닙니다" for row in x["start"] if row[0] not in stats or not stats[row[0]]["staredit_group"] & RACES[x["race"]][5]]
        if x["mine"]["side"] not in ("left", "right", "up", "down"):
            say(f"{i}.mine.side: left·right·up·down 입니다")
        if not x["wakes"] or not any("ai" in w for w in x["wakes"]):
            say(f"{i}.wakes: 언제 깨어나는지 적으세요. [{{\"after\": 구역, \"ai\": {'·'.join(AI)}}}, {{\"kills\": 수, \"ore\": 돈}}]")
        for w in x["wakes"]:
            if set(w) - {"after", "kills", "ai", "ore", "gas"} or ("after" in w) == ("kills" in w) or w.get("after", z_ids[0]) not in z_ids or w.get("ai", "easy") not in AI or not set(w) & {"ai", "ore", "gas"}:
                say(f"{i}.wakes: {w}. after(그 구역을 끝내면)나 kills(모두 합쳐 이만큼 잡으면) 하나와, ai({', '.join(AI)})나 ore·gas(적이 받는 돈)를 적습니다")
        if x["race"] in [b["race"] for b in bases(design)]:
            notes.append(f"{i}: 거점과 같은 종족입니다. 유닛 값과 체력을 함께 쓰니 적 본진도 우리 병사와 똑같은 것을 뽑습니다")
        notes.append(f"{i}: AI 가 얼마나 세게 쳐들어오는지는 재지 못했습니다. 아래 난이도는 이것이 없을 때의 값이라 실제로는 더 어렵습니다")
    if not any("hall" in x or "minutes" in x for x in design["lose"]) and "survive" not in win:
        notes.append("lose: 모두가 지는 길이 없습니다(원본과 같음). 못 이기게 되면 판이 안 끝나고 스스로 나가야 합니다")
    if design["lose"] and "survive" in win and design["lose"] == [{"heroes": True}]:
        notes.append("lose: 영웅을 고른 사람이 없으면 질 수 없습니다")
    if "survive" in win and not design["lose"]:
        say("lose: 버티는 맵인데 지는 길이 없으면 가만히 있어도 이깁니다. hall 이나 heroes 를 적으세요")
    # 습격
    r = raids(design)
    for n, w in enumerate(r["waves"], 1):
        if w["to"] not in [b["id"] for b in bases(design)] or w["from"] not in [x["id"] for x in r["rifts"]] or any(f not in design["foes"] for f in w["foes"]):
            say(f"raids.waves {n}: to 는 거점, from 은 raids.rifts 의 id, foes 는 design.foes 의 이름입니다")
    flying = [f for f, s in design["foes"].items() if stats[s["unit"]]["flyer"]]
    up = lambda u: bool(F.gun(u, "air"))
    if flying:
        bad += [f"bases {b['id']}.troops: 나는 적({', '.join(flying)})을 칠 유닛이 없습니다" for b in bases(design) if not any(up(u) for u in b["troops"])]
        if h["classes"] and not any(up(c["unit"]) for c in h["classes"]):
            say(f"heroes.classes: 나는 적({', '.join(flying)})을 칠 직업이 하나는 있어야 합니다")
    bad += [f"zones {z['id']}.boss: 나는 우두머리는 못 치는 역할이 있어 쓰지 않습니다" for _, z in bosses(design) if stats[z["boss"]["unit"]]["flyer"]]
    # 여관
    whom = {"heroes", *[b["id"] for b in bases(design)]}
    for i in design["inns"]:
        if "base" in i:
            b = next((b for b in bases(design) if b["id"] == i["base"]), None)
            if not b or i["unit"] not in b["buildings"]:
                say(f"inns {i['id']}: base 는 여관을 짓는 거점, unit 은 그 거점의 buildings 에 있는 건물입니다")
                continue
            if i["unit"] not in built(b):
                notes.append(f"inns {i['id']}: 부서지면 다시 지을 수 없습니다. {i['base']} 에 mine 을 주고 buildings 에 ore 와 seconds 를 적으세요")
            if i["base"] in i["for"]:
                notes.append(f"inns {i['id']}: 짓는 거점의 병사도 낫습니다. 원본은 남의 여관에서만 낫습니다")
        if not i["for"] or not set(i["for"]) <= whom:
            say(f"inns {i['id']}.for: 누구를 고쳐 주는지 적으세요: {', '.join(sorted(whom))}")
    # 난이도와 인원
    d = design["difficulty"]
    roles = {*[b["id"] for b in bases(design)], *[c["id"] for c in h["classes"]]}
    if d["level"] not in LEVELS or not d["crew"] or len(set(d["crew"])) < len(d["crew"]) or not set(d["crew"]) <= roles or len(d["crew"]) > design["players"]:
        say(f"difficulty: level 은 {', '.join(LEVELS)}, crew 는 난이도를 맞출 사람들의 역할입니다({', '.join(sorted(roles))}). 겹치지 않게 players 이하로")
    if len(d["minutes"]) != 2 or not 1 <= d["minutes"][0] < d["minutes"][1] <= 180:
        say("difficulty.minutes: [가장 짧은 분, 가장 긴 분] 입니다")
    how = design.get("scale", {})
    if how != "off" and (not isinstance(how, dict) or set(how) - {"foes"} or len(scale(design)) != design["players"] or sorted(scale(design)) != scale(design) or not 0 < scale(design)[0] or scale(design)[-1] != 1):
        say('scale: 인원 보정은 적의 수만 바꿉니다. {"foes": [사람 수마다 배수]} 로 적습니다. 줄지 않고 마지막(가득 찼을 때)은 1 입니다. 끄려면 "off"')
    need = sum(sum(b["guards"].values()) + b.get("mine", {}).get("workers", 0) + sum(row[1] for row in b["start"] if row[0] == "Zerg Overlord") for b in bases(design)) + h["seats"]
    if ("stand_in" in h or any("stand_in" in b for b in bases(design))) and design["allies"]["cap"] < need + 10:
        say(f"allies.cap: 컴퓨터가 처음 갖는 유닛만 {need}기라 {need + 10} 이상이어야 지원군이 나옵니다")
    # 글
    t, want = design["text"], texts(design)
    for k, sub in want.items():
        if k not in t:
            say(f"text.{k} 가 없습니다" + (f" ({', '.join(sub)} 마다 하나)" if sub else ""))
        elif sub is not None:
            bad += [f"text.{k}.{s} 가 없습니다" for s in sub if s not in t[k]] + [f"text.{k}.{s} 는 쓰는 데가 없습니다" for s in t[k] if s not in sub]
    bad += [f"text.{k} 는 이 설계에서 안 씁니다" for k in t if k not in want]
    if not bad:
        for k in t["goal"]:
            lack = [c for c in (("노랑",) if k == "choose" else ("노랑", "초록", "빨강")) if "{%s}" % c not in t["goal"][k]]
            if lack:
                say(f"text.goal.{k}: {{{'}, {'.join(lack)}}} 색이 없습니다. 제목은 노랑, 이기는 조건은 초록, 지는 조건은 빨강으로 적으세요")
        for k, what in (("inn_sign", "price"), ("revive_sign", "price")):
            if k in want and ("{price}" not in t[k] or "{name}" not in t[k]):
                say(f"text.{k}: 여관의 유닛 이름입니다. {{name}} 과 {{{what}}} 을 넣으세요. 돈이 드는 자리에서 값이 보여야 합니다")
    # 취향: 알리기만 한다
    for where, unit, _ in fighters(design):
        why = [*([] if unit in F.AMMO or F.building(unit) else F.needs(unit)), *([F.rough(unit)] if F.rough(unit) and not F.needs(unit) else []), *(["저절로 사라집니다"] if unit in FADES else [])]
        if stats[unit]["permanent_cloak"]:       # 시야를 나눠 맵이 챙긴다
            why = ["늘 숨어 있어 상대와 시야를 나눠 보이게 했습니다"]
        if why:
            notes.append(f"{where}: {unit} 는 {', '.join(why)}. 모의는 힘을 잘 못 재니 게임에서 확인하세요")
    if len(design["worries"]) < len(bases(design)) + bool(h["seats"]):
        notes.append("worries: 역할마다 계속 하는 고민이 하나씩은 있는 편이 좋습니다")
    same = [tuple(sorted(p["foes"].items())) for z in design["zones"] for p in z["packs"]]
    if len(same) > 3 and len(set(same)) * 2 < len(same):
        notes.append("zones: 구역마다 나오는 무리가 거의 같습니다")
    notes.append("인원 보정: " + ("꺼짐. 몇 명이 하든 가득 찬 수의 적이 나옵니다" if how == "off" else "켜짐. 나오는 적의 수 " + ", ".join(f"{n}명 {x:.0%}" for n, x in enumerate(scale(design), 1))))
    for k, v in {"seed": 1, "rough": 1.6, "road": 3.2, "bend": 2.5, "doodads": 400}.items():
        if k not in design["terrain"] and (k not in ("rough", "bend") or design["terrain"]["how"] != "rect"):
            notes.append(f"terrain.{k} 를 안 적어 {v} 로 만들었습니다")
    return bad


def trainable(stats, race) -> set:
    """그 종족의 건물에서 뽑는 유닛. 일꾼과 대군주는 다른 칸에 적는다."""
    group = RACES[race][5]
    out = {NAME[n] for b, made in B.MK.items() if b not in (7, 41, 64) for n in made}
    return {u for u in out if stats[u]["staredit_group"] & group and stats[u]["staredit_group"] & 8 and not F.limits(u)
            and u not in [*[r[1] for r in RACES.values()], "Zerg Overlord"]}


def check(design, stats, notes=None) -> None:
    notes = [] if notes is None else notes
    bad = shape(design)
    if bad:
        raise Rejected({"빠지거나 모르는 칸": bad})
    bad = values(design, stats, notes)
    if bad:
        raise Rejected({"칸의 값": bad})
