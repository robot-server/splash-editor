"""설계 파일을 읽고, 맵을 만들지 않아도 알 수 있는 잘못을 모두 모아 알린다.

정할 것과 차례는 NOTES.md 의 "새 맵을 설계하는 순서" 에 있다. 난이도는 balance.py, 땅과 자리는 recipe.py 가 잰다.
놀 수 없는 것만 거절한다(check). 취향은 알려 주기만 하고(remarks), 사용자가 한 말을 bend 에 적으면 그 알림이 멎는다.
"""
from __future__ import annotations

import functools
import json
import math
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, os.pardir, os.pardir, "scripts"))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import scmap     # noqa: E402
import unit_facts as U   # noqa: E402
from scmap import CliError  # noqa: E402,F401

KEEP, FOE = 7, 8              # 마을 쪽(건물·전시·맡긴 표식), 적
MOST = 6                      # 사람 자리. P7, P8 은 컴퓨터가 쓴다
CLOCK = .672                  # 화면 시계의 1초가 실제로 걸리는 초
# 업그레이드 번호 -> 연구 건물
LABS = {7: "Terran Engineering Bay", 0: "Terran Engineering Bay", 8: "Terran Armory", 1: "Terran Armory",
        13: "Protoss Forge", 5: "Protoss Forge", 10: "Zerg Evolution Chamber", 11: "Zerg Evolution Chamber",
        3: "Zerg Evolution Chamber", 9: "Terran Armory", 2: "Terran Armory", 12: "Zerg Spire", 4: "Zerg Spire",
        14: "Protoss Cybernetics Core", 6: "Protoss Cybernetics Core", 35: "Protoss Robotics Support Bay"}
# 2단계부터 있어야 하는 건물. 이것이 없으면 1단계에서 버튼이 멈춘다
NEEDS = {"Terran Engineering Bay": ("Terran Science Facility",), "Terran Armory": ("Terran Science Facility",),
         "Protoss Forge": ("Protoss Pylon", "Protoss Templar Archives"), "Zerg Evolution Chamber": ("Zerg Hive",),
         "Zerg Spire": ("Zerg Hive",), "Protoss Cybernetics Core": ("Protoss Pylon", "Protoss Fleet Beacon"), "Protoss Robotics Support Bay": ("Protoss Pylon",)}
HORDE = 24                    # 한 무리의 상한
CROWD = 40                    # 보스전에 한꺼번에 나오는 부하의 상한. 좁은 싸움터는 다섯 칸에 하나까지. 더 많으면 꽉 차 영웅이 못 움직인다
TOPS = 255                    # 공·방업의 최대 단계. 안 적으면 이 값이다
BEACONS = {"Terran Beacon", "Protoss Beacon", "Zerg Beacon", "Terran Flag Beacon", "Protoss Flag Beacon", "Zerg Flag Beacon"}
SIGNS = {"pad": "Terran Beacon", "inn": "Protoss Flag Beacon", "promote": "Protoss Beacon", "portal": "Zerg Beacon"}
# 이름: (기술 번호, 쓰는 유닛)
SKILLS = {"stim": (0, {"Terran Marine", "Jim Raynor (Marine)", "Terran Firebat", "Gui Montag (Firebat)"}),
          "lockdown": (1, {"Terran Ghost", "Samir Duran (Ghost)", "Sarah Kerrigan (Ghost)", "Alexei Stukov (Ghost)"}),
          "mines": (3, {"Terran Vulture", "Jim Raynor (Vulture)"}),
          "siege": (5, {"Terran Siege Tank (Tank Mode)", "Edmund Duke (Tank Mode)"})}
# 시즈 모드로 바꾸면 다른 유닛이 된다. 능력치를 함께 적고 죽은 것도 함께 센다
SIEGE = {"Terran Siege Tank (Tank Mode)": "Terran Siege Tank (Siege Mode)", "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Mode)"}
AMMO = U.AMMO                 # 리버와 캐리어는 스캐럽과 인터셉터로 때린다. 트리거가 채워 준다
FULL = {"Protoss Interceptor": 8, "Protoss Scarab": 10}      # 채우는 수. 격납고를 늘리는 업그레이드도 함께 붙인다
HOLDS = {"Protoss Interceptor": 43, "Protoss Scarab": 36}
LURKER, EYE, BROOD = "Zerg Lurker", "Protoss Observer", "Zerg Broodling"
# 무기가 없는 영웅에게 여는 기술. 보스를 뺏거나(마인드 컨트롤) 한 번에 없애는(브루들링) 것, 표식까지 옮기는 리콜은 싸움이 안 끝나게 되어 뺐다
CASTS = {"Terran Medic": (34, 24, 30), "Protoss High Templar": (19, 20), "Protoss Dark Archon": (29, 31), "Terran Science Vessel": (6, 7, 2),
         "Magellan (Science Vessel)": (6, 7, 2), "Zerg Queen": (17, 18), "Matriarch (Queen)": (17, 18), "Zerg Defiler": (14, 15),
         "Unclean One (Defiler)": (14, 15), "Protoss Corsair": (25,), LURKER: (11,)}
GOLD = {"kill": 20, "most": 130}      # 원본: 잡을 때마다 20, 한 사람이 130마리까지
ORDERS = ("first", "second", "third")
SIDES = ("left", "right", "top", "bottom", "center")
TRICKS = {"rise": {"hp"}, "summon": {"every", "times", "group"}, "leap": {"every"}, "guard": set()}
GIVES = {"points": {"n"}, "salve": set(), "watch": set(), "mate": {"id"}}
HARD = {"쉬움": (.85, 1.0), "보통": (.6, .97), "어려움": (.35, .85), "아주 어려움": (.1, .6)}      # 안내한 레벨로 간 보스전의 승률
FEEL = {"쉬움": .78, "보통": .6, "위험": .38}      # 그 지역 레벨로 한 번 싸우고 남는 체력
CALLS = ("모두", "가까운 사람", "닿은 사람")
MOVES = ("돌기", "버티기", "쫓기")
BEND = {"players", "crowd", "rough", "air", "folk", "gold", "similar", "no_lose", "terrain", "hard", "length", "upgrade", "gate", "same", "early", "hero", "chief", "trap"}

TOP = {"concept", "worries", "aim", "players", "size", "terrain", "roads", "token", "hall", "rooms", "party", "arenas",
       "home", "villages", "zones", "foes", "classes", "growth", "promote", "fall", "text"}
OPEN = {"folk_unit", "headcount", "gold", "final", "lose", "gate_unit", "mates", "options", "signs", "sounds", "skills", "bend"}      # 빼도 되는 큰 칸
INNER = {"aim": {"hard", "minutes"}, "party": {"size"},
         "hall": {"at", "size"}, "home": {"at", "radius", "heal", "houses"},
         "final": {"at", "size", "ours", "foes", "portal", "level", "gather", "bosses", "escort", "crowd", "retry"},
         "villages": {"id", "at", "radius", "heal", "lair", "level", "arena", "houses", "boss", "escort", "crowd", "exp", "gold", "gate", "gives"},
         "zones": {"id", "at", "radius", "level", "arena", "feel", "packs"}, "classes": {"id", "pad", "stages"},
         "growth": {"levels", "attack", "armor", "start", "why"}, "promote": {"village", "at", "exp", "gold"}, "fall": {"exp", "hp"},
         "lose": {"clock", "falls"}, "gold": {"kill", "most"}}
MAY = {"crowd", "why", "gather", "gate", "escort", "gives", "retry", "clock", "falls"}
SHOPS = {"charm": {"at", "village", "price", "max", "name", "sign", "text"}, "forge": {"at", "village", "price", "points", "name", "sign", "text"}}
SHOP_TEXT = {"charm": ("shop", "cost", "bought", "full", "used"), "forge": ("shop", "cost", "bought")}
TEXT = ("title", "description", "forces", "names", "classes", "places", "foes", "briefing", "board", "goal_choose", "intro", "picked",
        "first", "goal", "zone", "battle", "win", "lose", "fallen", "heal", "level", "lair", "boss", "rescued", "wiped", "won", "lost")

GUIDE = """설계 파일이 필요합니다: python3 recipe.py --design 설계.json out.scx

정해진 맵은 없습니다. 아래를 차례로 정해 설계 파일을 새로 쓰세요. 고를 수 있는 것과 까닭은 NOTES.md 의
"새 맵을 설계하는 순서" 에 있습니다. examples/ 는 보고 배우는 것이지 고쳐 쓰는 밑그림이 아닙니다.

  1. concept, worries      상황 한 문장, 계속 하는 고민 두세 가지
  2. aim, players, size    몇 명이 얼마나 어렵게 몇 분, 사람 자리 1~6, 맵 크기
  3. final, lose           끝맺음: 마지막 싸움을 둘지, 무엇으로 지는지(시계, 쓰러진 횟수)
  4. home, villages, zones 시작 마을, 구할 마을과 보스의 요령(tricks), 마을이 주는 것(gives), 싸움 지역
  5. roads, terrain        무엇과 무엇이 이어지나, 붓(isom)인지 네모(rect)인지, 칠할 차례
  6. arenas, hall, rooms   싸움터 하나 이상과 적이 나오는 쪽, 고르는 방, 대기실
  7. party, classes, foes  한 사람이 데리고 다닐 영웅 수(1~3), 고를 영웅과 승급한 모습, 적
  8. growth, promote       레벨이 오르는 경험치, 승급(없어도 되고 세 번까지)
  9. text                  제목과 안내문 전부

적과 보스의 수치는 python3 tune.py 설계.json --write 새설계.json 이 aim 에 맞춰 찾아 줍니다.
검사만 하려면 --check 를 붙입니다."""


class Rejected(ValueError):
    """기준에 못 미치는 설계. 까닭을 종류별로 모두 모아 알린다. reasons 는 목록이나 {종류: 목록}."""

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
        if twice:       # JSON 은 같은 이름을 두 번 적으면 말없이 뒤의 것만 남긴다
            raise ValueError(f"{os.path.basename(path)}: 같은 칸을 두 번 적었습니다: {', '.join(twice)}")
        return dict(pairs)
    with open(path, encoding="utf-8") as f:
        data = json.load(f, object_pairs_hook=once)
    if isinstance(data, dict) and "growth" in data:         # 안 적은 설계는 사람 자리를 다 쓰고, 강화는 0에서 255까지다
        data.setdefault("players", MOST)
        for key, value in (("start", 0), ("attack", TOPS), ("armor", TOPS)):
            data["growth"].setdefault(key, value)
    return data


_known: dict = {}


def known_units() -> dict:
    """유닛마다 [한국어 이름, 빠르기, 처음부터 붙일 업그레이드, 늘어나는 사거리]. 표에 없는 유닛은 공용 표(unit_facts)에서 가져온다."""
    if not _known:
        _known.update({k: v for k, v in load(os.path.join(HERE, "data", "units.json")).items() if k != "_"})
        measured.update(_known)
        for name in U.table():
            if name not in _known and not useless(name):
                _known[name] = [name, U.pace(name), [HOLDS[AMMO[name]]] if name in AMMO else [], 0]
    return _known


measured: set = set()         # data/units.json 에 적힌 유닛. 나머지의 무기는 공용 표의 값으로 잰다


def useless(name: str) -> str:
    """싸우는 유닛으로 못 쓰는 까닭. 게임이 막는 것과 이 놀이에서 움직일 수 없는 것만 적는다. 비어 있으면 써도 된다."""
    if name not in U.table():
        return "없는 유닛입니다. python3 scripts/unit_facts.py 로 이름을 보세요"
    if U.limits(name):
        return " ".join(U.limits(name))
    if U.building(name):
        return "건물이라 싸움터로 옮길 수 없습니다"
    if name.endswith("(Siege Mode)"):
        return "시즈 모드의 몸입니다. Tank Mode 를 적으면 영웅은 시즈 모드도 됩니다"
    if not U.table()[name]["staredit_group"] & 8 or not U.pace(name) or name in AMMO.values():
        return "혼자 나와 움직이는 유닛이 아닙니다"
    return ""


def hides(name: str) -> bool:
    """늘 숨어 있어 탐지가 없으면 안 보인다."""
    return bool(U.table()[name]["permanent_cloak"])


@functools.lru_cache(maxsize=None)
def unit_stats() -> dict:
    proc = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                          capture_output=True, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise CliError(proc.stderr.decode("utf-8", "replace").strip())
    return {row["name"]: {**row, "id": int(n)} for n, row in json.loads(proc.stdout).items()}


def guns(stats: dict, name: str) -> dict:
    """무기가 달린 줄. 골리앗과 탱크는 포탑에, 리버는 스캐럽에, 캐리어는 인터셉터에 달려 있다."""
    row = stats[AMMO.get(name, name)]
    if row["ground_weapon"] >= 130 and row["subunit1"] != 228:
        return next(r for r in stats.values() if r["id"] == row["subunit1"])
    return row


def weapons(stats: dict, name: str) -> set[int]:
    gun = guns(stats, name)
    return {w for w in (gun["ground_weapon"], gun["air_weapon"]) if w < 130}


def flies(stats: dict, name: str) -> bool:
    return bool(stats[name]["flyer"])


def fixed(stats: dict, name: str) -> bool:
    return bool(stats[name]["staredit_group"] & 16)


# --- 설계에서 읽는 값 ---

def orders(design: dict) -> tuple[str, ...]:
    return ORDERS[:design["party"]["size"]]


def folk_unit(design: dict) -> str:
    """마을 주민의 유닛."""
    return design.get("folk_unit") or design["text"]["names"].get("folk_unit", "Terran SCV")


def signs(design: dict) -> dict[str, str]:
    return {**SIGNS, **design.get("signs", {})}


def skills(design: dict) -> list[str]:
    """여는 기술. 안 적으면 쓰는 영웅이 있을 때 스팀팩만 연다."""
    names = {s["unit"] for c in design["classes"] for s in c["stages"]}
    return [k for k in design.get("skills", ["stim", "siege"]) if SKILLS[k][1] & names]


def techs(design: dict) -> list[int]:
    """사람에게 여는 기술 번호. 땅을 때릴 무기가 없는 영웅은 제 기술로 싸우니 저절로 연다."""
    ours = {s["unit"] for where, s in fighters(design) if where.startswith(("classes", "mates"))}
    return list(dict.fromkeys([SKILLS[k][0] for k in skills(design)] + [t for u in sorted(ours) for t in CASTS.get(u, ())]))


def helpers(design: dict, stats: dict) -> list[str]:
    """땅의 적을 때릴 무기가 없는 영웅의 id. 혼자서는 못 이긴다."""
    return [c["id"] for c in design["classes"] if guns(stats, c["stages"][0]["unit"])["ground_weapon"] >= 130]


def gives(village: dict, do: str) -> list[dict]:
    return [g for g in village.get("gives", []) if g["do"] == do]


def trick(boss: dict, do: str) -> dict | None:
    return next((t for t in boss.get("tricks", []) if t["do"] == do), None)


def seconds(clock: str) -> int:
    """화면 시계 "40:00" 의 초."""
    m, s = clock.split(":")
    return int(m) * 60 + int(s)


def places(design: dict) -> dict[str, list]:
    """길로 이을 수 있는 자리: 이름 -> 타일."""
    out = {"home": design["home"]["at"]}
    if design.get("final"):
        out["portal"] = design["final"]["portal"]
    out.update({v["id"]: v["at"] for v in design["villages"]})
    out.update({z["id"]: z["at"] for z in design["zones"]})
    return out


def halls(design: dict) -> list[tuple[str, list, list]]:
    """걸어서는 못 가는 방: (이름, 가운데, [너비, 높이])."""
    out = [(f"arena {k}", a["at"], a["size"]) for k, a in design["arenas"].items()]
    out += [("final", design["final"]["at"], design["final"]["size"])] if design.get("final") else []
    out.append(("hall", design["hall"]["at"], design["hall"]["size"]))
    return out + [(f"room {n}", at, design["rooms"]["size"]) for n, at in enumerate(design["rooms"]["at"], 1)]


def fields(design: dict) -> dict[str, dict]:
    """싸움이 벌어지는 방: 로케이션 이름 -> 칸(at, size, ours, foes)."""
    out = {f"arena {k}": a for k, a in design["arenas"].items()}
    return {**out, **({"final": design["final"]} if design.get("final") else {})}


def cast(design: dict) -> dict[str, set[str]]:
    """싸움터마다 나오는 적의 유닛: 로케이션 이름 -> 유닛들."""
    foes, out = design["foes"], {k: set() for k in fields(design)}
    fights = [(f"arena {v['arena']}", [v["boss"]], v.get("escort", [])) for v in design["villages"]]
    fights += [("final", design["final"]["bosses"], design["final"].get("escort", []))] if design.get("final") else []
    for where, bosses, escort in fights:
        out[where] |= {b["unit"] for b in bosses}
        out[where] |= {foes[k]["unit"] for g in [escort, *(t.get("group", []) for b in bosses for t in b.get("tricks", []))] for k, _ in g}
    for z in design["zones"]:
        out[f"arena {z['arena']}"] |= {foes[k]["unit"] for p in z["packs"] for k, _ in p["group"]}
    return out


def skies(design: dict, stats: dict) -> set[str]:
    """나는 적이 나오는 싸움터. 벽 너머로 조금 나갈 수 있어 적을 셀 때 더 넓은 네모로 본다."""
    return {where for where, units in cast(design).items() if any(flies(stats, u) for u in units)}


def dim(design: dict) -> list[str]:
    """숨는 적이 나와 사람 쪽에 탐지가 있어야 하는 싸움터."""
    return sorted(where for where, units in cast(design).items() if any(hides(u) or u == LURKER for u in units))


def shooters(design: dict, stats: dict) -> list[str]:
    """하늘을 쏘는 영웅의 id."""
    return [c["id"] for c in design["classes"] if guns(stats, c["stages"][0]["unit"])["air_weapon"] < 130]


def rough(stats: dict, units) -> list[str]:
    """점 모의로 난이도를 제대로 못 재는 유닛. 막지 않고 알려 주기만 한다."""
    return sorted(u for u in units if flies(stats, u) or hides(u) or U.rough(u))


def hunted(stats: dict, v: dict) -> list[str]:
    """그 보스전의 보스 가운데 제대로 못 재는 것."""
    return rough(stats, {b["unit"] for b in v.get("bosses", [v.get("boss")])})


def purse(design: dict) -> dict | None:
    """잡을 때마다 받는 골드. 아무것도 안 적으면 원본처럼 준다. 무리마다 gold 를 적으면 그것으로 바뀐다."""
    return design.get("gold") or (None if any("gold" in p for z in design["zones"] for p in z["packs"]) else GOLD)


def chiefs(design: dict) -> list[tuple[str, dict]]:
    out = [(f"villages {v['id']}.boss", v["boss"]) for v in design["villages"]]
    return out + [(f"final.bosses {n}", b) for n, b in enumerate((design.get("final") or {}).get("bosses", []), 1)]


def fighters(design: dict) -> list[tuple[str, dict]]:
    """능력치를 새로 정하는 유닛: (어디에 적힌 것인지, 설정)."""
    out = [(f"classes {c['id']} {k}단계", s) for c in design["classes"] for k, s in enumerate(c["stages"], 1)]
    out += [(f"mates {key}", s) for key, s in design.get("mates", {}).items()]
    return out + [(f"foes {key}", s) for key, s in design["foes"].items()] + chiefs(design)


def bodies(design: dict) -> list[tuple[str, dict]]:
    """능력치를 적는 유닛 모두. 탱크 영웅은 시즈 모드의 몸이 하나 더 있다."""
    out = []
    for where, s in fighters(design):
        out.append((where, s))
        if where.startswith(("classes", "mates")) and s["unit"] in SIEGE:
            out.append((where, {**s, "unit": SIEGE[s["unit"]], "damage": s.get("siege", 2 * s["damage"]), "bonus": 2 * s.get("bonus", 0)}))
    return out


def upgrades_of(stats: dict, cls: dict) -> tuple[int, int]:
    """그 영웅이 쓰는 (공격, 방어) 업그레이드 번호. 이것이 곧 계열이다."""
    attack = {guns(stats, s["unit"])["ground_dmg_upgrade"] for s in cls["stages"]}
    armor = {stats[s["unit"]]["armor_upgrade"] for s in cls["stages"]}
    if len(attack) != 1 or len(armor) != 1:
        raise ValueError(f"영웅 {cls['id']}: 승급하면 공격이나 방어 업그레이드가 달라져 올려 둔 강화가 사라집니다. 한 계열로 맞추세요")
    return attack.pop(), armor.pop()


def tools_of(design: dict, stats: dict, cls: dict) -> list[str]:
    """그 영웅을 고르면 받는 건물. 0단계에서 시작하면 2단계부터 요구하는 건물도 함께 준다."""
    out = []
    for lab in dict.fromkeys(LABS[u] for u in upgrades_of(stats, cls) if u in LABS):      # 공격과 방어를 다른 건물에서 올리는 유닛도 있다
        out += [n for n in NEEDS[lab] if design["growth"]["start"] < 3 or n == "Protoss Pylon"] + [lab]
    return list(dict.fromkeys(out))


def yard_of(design: dict, stats: dict) -> list[str]:
    """대기실에 놓는 건물."""
    return sorted({u for c in design["classes"] for u in tools_of(design, stats, c)})


def kinds(design: dict, stats: dict) -> list[tuple[int, int]]:
    return sorted({upgrades_of(stats, c) for c in design["classes"]})


def counted(design: dict) -> bool:
    """인원 보정이 켜졌나. 끄면 몇 명이 하든 가득 찼을 때의 수가 나온다."""
    return design.get("headcount", "켬") == "켬"


def limit(design: dict, v: dict) -> int:
    """그 싸움터에 한꺼번에 낼 수 있는 부하의 수."""
    hall = design["arenas"][v["arena"]] if "arena" in v else design["final"]
    return min(CROWD, hall["size"][0] * hall["size"][1] // 5, 30 * len(hall["foes"]))


def crowd(design: dict, v: dict) -> list:
    """사람이 늘면 보스전에 더 나오는 적: [적, 3명일 때, 6명일 때]. 안 적으면 그 레벨의 무리를 사람마다 절반쯤 보탠다."""
    if "crowd" in v:
        return v["crowd"]
    zone = max(design["zones"], key=lambda z: (z["level"] <= v["level"], z["level"] if z["level"] <= v["level"] else -z["level"]))
    group, space = zone["packs"][0]["group"], limit(design, v) - sum(n for _, n in v.get("escort", []))
    full = min(2.5, space / sum(n for _, n in group))
    return [[k, int(n * full * .4), int(n * full)] for k, n in group]


def crew(design: dict, v: dict, heads: int) -> list[tuple[str, int]]:
    """heads 명일 때 보스와 함께 나오는 적. 혼자일 때의 escort 에 crowd 를 보탠다. 1, 3, 6명 사이는 고르게 잇는다. 체력과 공격력은 그대로다."""
    h = heads if counted(design) else design["players"]
    out = {k: n for k, n in v.get("escort", [])}
    for k, half, full in crowd(design, v):
        out[k] = out.get(k, 0) + round((half * (h - 1) / 2 if h <= 3 else half + (full - half) * (h - 3) / 3) + 1e-6)
    return [(k, n) for k, n in out.items() if n]


def copies(design: dict) -> int:
    """한 영웅을 고를 수 있는 사람 수. 원본은 한 명이고, 자리 수보다 영웅이 모자랄 때만 는다."""
    return max(1, math.ceil(design["party"]["size"] * design["players"] / len(design["classes"])))


def shown(design: dict, key: str) -> str:
    """foes 의 이름표가 화면에서 불리는 이름."""
    return design["text"]["foes"][key]


# --- 검사 ---

def wanted_texts(design: dict) -> list[str]:
    """이 설계에서 화면에 나오는 글."""
    out, party = list(TEXT), design["party"]["size"]
    out += ["more", "same", "mixed"] if party > 1 else []
    out += ["promoted"] if design["promote"] else []
    final = design.get("final")
    out += ["open", "last", "out"] + ["gather"] * bool(final.get("gather")) if final else []
    out += ["again"] if final and final.get("retry") else []
    out += ["few"] if design.get("lose", {}).get("falls") else []
    out += ["rise"] if any(trick(b, "rise") for _, b in chiefs(design)) else []
    return out


def wanted_names(design: dict) -> list[str]:
    out = ["home", "token", "lab", "folk", "pad", "beacon"]
    return out + ["promote", "cost"] * bool(design["promote"]) + ["portal"] * bool(design.get("final")) + ["gate"] * any("gate" in v for v in design["villages"])


def shape(design: dict) -> list[str]:
    """빠진 칸과 모르는 칸."""
    bad = [f"{key} 가 없습니다" for key in sorted(TOP - set(design))]
    more = sorted(set(design) - TOP - OPEN)
    for name, allow in INNER.items():
        rows = design.get(name)
        for row in rows if isinstance(rows, list) else [rows] if rows else []:
            bad += [f"{name} {row.get('id', '')}: {k} 가 없습니다" for k in sorted(allow - MAY - set(row))]
            more += [f"{name}.{k}" for k in sorted(set(row) - allow)]
    for key, a in design.get("arenas", {}).items():
        bad += [f"arenas.{key}: {k} 가 없습니다" for k in sorted({"at", "size", "ours", "foes"} - set(a))]
    ground = design.get("terrain", {})
    bad += [f"terrain.{k} 가 없습니다" for k in ("tileset", "style", "base", "layers") if k not in ground]
    if ground.get("style", "isom") not in ("isom", "rect"):
        bad.append("terrain.style 은 isom(지형 붓)이나 rect(타일을 네모로 까는 것)입니다. 섞으려면 네모로 깔 층에 rect: true 를 적으세요")
    if more:
        bad.append(f"모르는 칸입니다: {', '.join(more)}. 새 규칙은 설계에 넣지 않고 --extra-triggers 로 얹습니다")
    more = sorted(set(design.get("options", {})) - set(SHOPS))
    if more:
        bad.append(f"options 에 모르는 항목이 있습니다: {', '.join(more)}. 있는 것: charm, forge. 인원 보정은 맨 위의 headcount 입니다")
    more = sorted(set(design.get("bend", {})) - BEND)
    if more:
        bad.append(f"bend 에 모르는 이름이 있습니다: {', '.join(more)}. 있는 것: {', '.join(sorted(BEND))}")
    bad += [f"bend.{k} 에는 사용자가 한 말을 적으세요" for k, v in design.get("bend", {}).items() if not isinstance(v, str) or len(v.strip()) < 2]
    if bad:
        return bad
    if design["party"]["size"] not in (1, 2, 3):
        return ["party.size 는 한 사람이 데리고 다닐 영웅 수 1~3 입니다"]
    text = design["text"]
    bad += [f"text.{k} 가 비었습니다" for k in wanted_texts(design) if not text.get(k)]
    bad += [f"text.names.{k} 가 비었습니다" for k in wanted_names(design) if not text.get("names", {}).get(k)]
    for row in design["classes"]:
        mine = text.get("classes", {}).get(row["id"], {})
        if len(mine.get("names", [])) != len(row["stages"]) or not mine.get("hint"):
            bad.append(f"text.classes.{row['id']} 에 stages 수만큼의 names 와 hint 를 적으세요")
    for key, need in (("villages", ("name", "boss", "hint", "next")), ("zones", ("name", "hint"))):
        for row in design[key]:
            bad += [f"text.places.{row['id']}.{k} 가 비었습니다" for k in need if not text.get("places", {}).get(row["id"], {}).get(k)]
    bad += [f"text.foes.{k} 가 비었습니다" for k in design["foes"] if not text.get("foes", {}).get(k)]
    bad += [f"text.mates.{k} 가 비었습니다" for k in design.get("mates", {}) if not text.get("mates", {}).get(k)]
    bad += words(design, text)
    return bad


def words(design: dict, text: dict) -> list[str]:
    bad, final = [], design.get("final")
    if "{gold}" in text.get("win", "") and not all("gold" in p for z in design["zones"] for p in z["packs"]):
        bad.append("text.win 에 {gold} 가 있는데 packs 에 gold 가 없습니다. 골드는 잡을 때마다 받으니 그 말을 빼세요")
    talk = text.get("folk", {})
    if not isinstance(talk, dict) or set(talk) - {"home", *(v["id"] for v in design["villages"])} or any(not isinstance(x, list) or not 1 <= len(x) <= 4 or not all(x) for x in talk.values()):
        bad.append("text.folk 는 마을(home 이나 villages 의 id)마다 주민이 해 주는 말 1~4개의 목록입니다. 말마다 주민이 한 명 섭니다")
    need = [("\x07", "초록(이기는 조건)"), ("\x03", "노랑(제목이나 할 일)")] + [("\x06", "빨강(지는 조건)")] * bool(final or design.get("lose"))
    need = [f"\\u{ord(c):04d} {what}" for c, what in need if text.get("goal") and c not in text["goal"]]
    if need:
        bad.append(f"text.goal 에 색이 없습니다: {', '.join(need)}. 그 낱말만 물들이고 \\u0002 로 되돌리세요")
    if design["promote"] and any(f"{{{k}}}" not in text.get("names", {}).get("cost", "{need_gold}{need_exp}") for k in ("need_gold", "need_exp")):
        bad.append("text.names.cost 는 승급 비콘 옆 값 표시의 이름입니다. {need_gold} 와 {need_exp} 를 모두 넣으세요")
    if text.get("goal_choose") and not set(text["goal_choose"]) & set("\x03\x04\x06\x07"):
        bad.append("text.goal_choose 에 색이 없습니다. 밟을 비콘을 \\u0003 노랑으로 띄우고 \\u0002 로 되돌리세요")
    if final and len(text.get("foes", {}).get("last", [])) != len(final["bosses"]):
        bad.append("text.foes.last 에 마지막 보스들의 이름을 final.bosses 와 같은 수만큼 적으세요")
    clock = design.get("lose", {}).get("clock")
    if clock and "{clock}" not in text.get("goal", ""):
        bad.append("text.goal 에 {clock} 이 없습니다. 시계가 다 되면 진다는 것을 알려야 합니다")
    if design.get("lose", {}).get("falls") and "{falls}" not in text.get("goal", ""):
        bad.append("text.goal 에 {falls} 가 없습니다. 몇 번 쓰러지면 지는지 알려야 합니다")
    whole = json.dumps(text, ensure_ascii=False)
    if re.search(r"을\(를\)|이\(가\)|은\(는\)|과\(와\)|\(으\)로", whole):
        bad.append("글에 을(를) 같은 조사가 있습니다. {이름|을} 로 적으면 받침을 보고 고릅니다")
    slip = re.search(r"\{\w+\}[\x00-\x1f]*(은|는|이|가|을|를|과|와|으로)(?![가-힣])", whole.replace("\\u0002", "").replace("\\u0004", ""))
    if slip:
        bad.append(f"글의 '{slip[0]}' 은 값에 따라 조사가 틀립니다(4은, 3는). {{이름|은}} 처럼 적으면 받침을 보고 고릅니다")
    return bad


def order(design: dict) -> list[str]:
    """마을을 구할 수 있는 차례. 문이 영영 안 열리는 마을은 빠진다."""
    done, left = [], sorted(design["villages"], key=lambda v: v["level"])
    while True:
        now = [v for v in left if set(v.get("gate", {}).get("after", [])) <= set(done)]
        if not now:
            return done
        done.append(now[0]["id"])
        left.remove(now[0])


def core(design: dict) -> list[str]:
    """이것이 어긋나면 시작이 안 되거나 끝이 안 난다."""
    bad, n, party, final, lose = [], design["players"], design["party"]["size"], design.get("final"), design.get("lose", {})
    if not 1 <= n <= MOST:
        bad.append(f"players 는 1~{MOST} 입니다")
        return bad
    aim = design["aim"]
    if n < MOST and "players" not in design.get("bend", {}):
        bad.append(f"사람 자리가 {n}개뿐입니다. 안 적으면 {MOST}명입니다. 사용자가 적게 하라고 했으면 그 말을 bend.players 에 적으세요")
    if design.get("headcount", "켬") not in ("켬", "끔"):
        bad.append("headcount(인원 보정)는 켬이나 끔입니다. 끄면 몇 명이 하든 가득 찼을 때의 적이 나옵니다")
    if aim["hard"] not in HARD or not 3 <= aim["minutes"] <= 180:
        bad.append(f"aim 은 hard({', '.join(HARD)}), minutes(3~180) 입니다")
    if not party <= len(design["classes"]) <= 18 or copies(design) > 3:
        bad.append(f"영웅이 {len(design['classes'])}명입니다. {n}명이 {party}명씩 고르니 {math.ceil(party * n / 3)}명 이상, 18명 이하여야 합니다")
    if len(design["rooms"]["at"]) != n:
        bad.append(f"대기실(rooms.at)이 {len(design['rooms']['at'])}개입니다. 사람 수({n})와 같게 하세요")
    if not 1 <= len(design["villages"]) <= 8:
        bad.append(f"구할 마을이 {len(design['villages'])}곳입니다. 1~8곳으로 하세요")
    if not design["zones"]:
        bad.append("싸움 지역(zones)이 없습니다. 레벨을 올릴 곳이 하나는 있어야 합니다")
    ids = [v["id"] for v in design["villages"]] + [z["id"] for z in design["zones"]]
    if len(set(ids)) != len(ids) or not all(re.fullmatch(r"[a-z][a-z0-9_]*", i) for i in [*ids, *design["arenas"]]) or {"home", "portal"} & set(ids):
        bad.append("마을·지역·싸움터의 id 는 영어 소문자로, 서로 다르게 적으세요(home, portal 은 이미 씁니다)")
        return bad
    names = {v["id"] for v in design["villages"]}
    for v in design["villages"]:
        for a in v.get("gate", {}).get("after", ["?"] if "gate" in v else []):
            if a not in names - {v["id"]}:
                bad.append(f"villages {v['id']}.gate.after 의 {a} 는 다른 마을의 id 가 아닙니다")
    stuck = names - set(order(design))
    if stuck:
        bad.append(f"villages: {', '.join(sorted(stuck))} 로 가는 문이 영영 안 열립니다. gate.after 가 서로 물렸는지 보세요")
    where = places(design)
    for road in design["roads"]:
        if len(road) not in (2, 3) or any(p not in where for p in road[:2]):
            bad.append(f"roads {road}: [자리, 자리] 나 [자리, 자리, 휘는 칸] 으로 적으세요. 쓸 수 있는 자리: {', '.join(where)}")
    # 끝맺음
    if not final and not lose and "no_lose" not in design.get("bend", {}):
        bad.append("지는 길이 없습니다. final(마지막 싸움)이나 lose.clock, lose.falls 를 적으세요. 사용자가 지는 것이 없는 맵을 바라면 그 말을 bend.no_lose 에 적으세요")
    if final and final.get("retry") and not lose and "no_lose" not in design.get("bend", {}):
        bad.append("마지막 싸움을 다시 할 수 있으면(final.retry) 지는 길이 없습니다. lose.clock 이나 lose.falls 를 함께 적으세요")
    if lose.get("clock") and not re.fullmatch(r"\d{1,3}:\d\d", lose["clock"]):
        bad.append('lose.clock 은 화면 시계의 시간 "40:00" 입니다')
    if "falls" in lose and not 2 <= lose["falls"] <= 400:
        bad.append("lose.falls 는 모두 합쳐 몇 번 쓰러지면 지는지 2~400 입니다")
    if final and not 1 <= len(final["bosses"]) <= 3:
        bad.append("final.bosses 는 1~3마리입니다")
    if final and "gather" in final and not 5 <= final["gather"] <= 60:
        bad.append("final.gather 는 마지막 싸움까지 기다리는 5~60초입니다. 안 적으면 원본처럼 닿자마자 다친 몸 그대로 갑니다")
    money = design.get("gold")
    if money and (not 1 <= money["kill"] <= 1000 or not 1 <= money["most"] <= 400):
        bad.append("gold 는 잡을 때마다 받는 골드 kill(1~1000)과 한 사람이 받는 마릿수 most(1~400)입니다")
    # 싸움터
    for key, a in fields(design).items():
        if a["ours"] not in SIDES or not a["foes"] or set(a["foes"]) - set(SIDES) or a["ours"] in a["foes"]:
            bad.append(f"{key}: ours 는 {', '.join(SIDES)} 가운데 하나, foes 는 그 나머지에서 하나 이상입니다")
    for row in [*design["villages"], *design["zones"]]:
        if row["arena"] not in design["arenas"]:
            bad.append(f"{row['id']}.arena 의 {row['arena']} 는 arenas 에 없습니다")
    # 자라기
    grow = design["growth"]
    levels = grow["levels"]
    if not 3 <= len(levels) <= 40 or levels != sorted(set(levels)) or levels[0] <= 0:
        bad.append("growth.levels 는 커지는 경험치 3~40개입니다")
    advice = [v["level"] for v in design["villages"]] + ([final["level"]] if final else [])
    if max(advice) > len(levels) or min(advice) < 1:
        bad.append(f"level 은 1~{len(levels)}(growth.levels 의 수)입니다")
    if not 0 <= grow["start"] <= min(grow["attack"], grow["armor"]) or max(grow["attack"], grow["armor"]) > TOPS:
        bad.append(f"growth.start 는 강화가 시작하는 단계, attack·armor 는 최대 단계(0~{TOPS})입니다")
    if (grow["start"] or min(grow["attack"], grow["armor"]) < TOPS) and len(str(grow.get("why", "")).strip()) < 2:
        bad.append(f"강화는 0단계에서 {TOPS}단계까지가 기본입니다. 다르게 하려면 사용자의 말이나 그래야 놀이가 되는 까닭을 growth.why 에 적으세요. 세질까 봐 막지 말고 적을 세게 하세요")
    if not any(z["level"] <= 1 for z in design["zones"]):
        bad.append("level 1 인 싸움 지역이 하나는 있어야 처음에 갈 곳이 있습니다")
    if not 1 <= design["fall"]["hp"] <= 100 or design["fall"]["exp"] < 0:
        bad.append("fall.hp 는 쓰러진 영웅이 돌아올 때의 체력 1~100%, fall.exp 는 잃는 경험치입니다")
    ups = design["promote"]
    if not isinstance(ups, list) or len(ups) > 3:
        bad.append("promote 는 승급마다 한 줄인 목록이고 세 번까지입니다. 승급이 없으면 [] 로 적으세요")
        return bad
    for k, up in enumerate(ups, 1):
        if up["village"] not in names:
            bad.append(f"promote {k}번째의 village 는 구할 마을의 id 여야 합니다")
        if len(up["at"]) != party:
            bad.append(f"promote {k}번째의 at 은 데리고 다니는 영웅 수({party})만큼의 비콘 자리입니다")
    if len(ups) + len(set(SHOPS) & set(design.get("options", {}))) > 3:
        bad.append("값 표시(미네랄)는 종류가 셋뿐이라 승급과 가게를 합쳐 셋까지 됩니다. 하나를 빼거나 --extra-objects 로 놓으세요")
    # 마을이 주는 것, 승급 자리
    for v in design["villages"]:
        for g in v.get("gives", []):
            if g.get("do") not in GIVES or set(g) != {"do", *GIVES[g["do"]]}:
                bad.append(f"villages {v['id']}.gives {g}: " + ", ".join(f"{k}({', '.join(sorted(x)) or '더 적을 것 없음'})" for k, x in GIVES.items()) + " 가운데서 고르세요")
            elif g["do"] == "mate" and g["id"] not in design.get("mates", {}):
                bad.append(f"villages {v['id']}.gives: {g['id']} 는 mates 에 없습니다")
    lost = set(design.get("mates", {})) - {g["id"] for v in design["villages"] for g in gives(v, "mate")}
    if lost:
        bad.append(f"mates 의 {', '.join(sorted(lost))} 를 주는 마을이 없습니다")
    return bad


def parts(design: dict, stats: dict) -> list[str]:
    """유닛과 수치가 서로 부딪치지 않는지."""
    bad, known, seen, armed, foes = [], known_units(), {}, {}, design["foes"]
    start = design["growth"]["start"]
    for where, s in fighters(design):
        name = s.get("unit")
        if name not in known:
            bad.append(f"{where}: {name} 은 쓸 수 없습니다. {useless(str(name))}")
            continue
        boss, role = ".boss" in where, where.split()[0]
        if name == BROOD and role != "foes":
            bad.append(f"{where}: {name} 은 75초쯤 지나면 저절로 사라집니다. 무리(group)에 섞어서만 쓰세요")
        if name in U.DIES and boss:
            bad.append(f"{where}: {name} 은 한 번 때리면 죽습니다. 보스로 두면 가만히 있어도 잡힙니다. 부하로 쓰세요")
        if name in seen:
            bad.append(f"{where} 과 {seen[name]} 이 같은 유닛({name})입니다. 능력치와 이름은 종류마다 하나뿐이라 한쪽을 바꿔야 합니다")
        seen[name] = where
        if any(not isinstance(s.get(k), int) for k in ("hp", "armor", "damage")):
            bad.append(f"{where}: hp, armor, damage 를 정수로 적으세요")
            continue
        if not 1 <= s["hp"] <= 9999 or not 0 <= s["armor"] <= 50 or not 1 <= s["damage"] <= 2000:
            bad.append(f"{where}: hp 는 1~9999, armor 는 0~50, damage 는 1~2000 입니다")
        if s.get("shields") and not stats[name]["shields"]:
            bad.append(f"{where}: {name} 은 실드가 없는 유닛입니다. shields 를 빼고 hp 에 더하세요")
        for w in weapons(stats, name):
            if w in armed and armed[w][1:] != (s["damage"], s.get("bonus", 0)):
                bad.append(f"{where}: {name} 과 {armed[w][0]} 이 같은 무기를 써서 피해를 따로 정할 수 없습니다. 피해를 같게 적거나 한쪽을 바꾸세요")
            armed[w] = (name, s["damage"], s.get("bonus", 0))
    for c in design["classes"]:
        if not 1 <= len(c["stages"]) <= 1 + len(design["promote"]):
            bad.append(f"영웅 {c['id']}: stages 는 처음 모습과 승급한 모습을 합쳐 1~{1 + len(design['promote'])}개입니다")
            continue
        try:
            upgrades_of(stats, c)
        except (ValueError, KeyError) as e:
            bad.append(str(e))
        for s in c["stages"]:
            if s.get("bonus", 0) < 1 or s.get("damage", 0) <= start * s.get("bonus", 0):
                bad.append(f"영웅 {c['id']}: {s['unit']} 의 bonus(공격 강화 한 번의 몫)는 1 이상이고, damage 는 시작 단계 몫({start}번)보다 커야 합니다")
        for a, b in zip(c["stages"], c["stages"][1:]):
            if b.get("hp", 0) + b.get("shields", 0) <= a.get("hp", 0) + a.get("shields", 0) or b.get("damage", 0) <= a.get("damage", 0):
                bad.append(f"영웅 {c['id']}: 승급해도 체력이나 피해가 늘지 않습니다")
    marks, used = set(), set()
    for z in design["zones"]:
        if z["feel"] not in FEEL or not 1 <= len(z["packs"]) <= 4:
            bad.append(f"zones {z['id']}: feel 은 {', '.join(FEEL)} 가운데 하나, packs 는 1~4줄입니다")
        for p in z["packs"]:
            gone = {k for k in ("mark", "roam", "group") if k not in p}
            if gone or set(p) - {"mark", "roam", "group", "gold", "move", "trap"} or p.get("move", "돌기") not in MOVES:
                bad.append(f"zones {z['id']}.packs: mark, roam, group 을 적고, gold(이길 때마다 받는 골드)와 move({', '.join(MOVES)})와 trap 은 빼도 됩니다")
                continue
            if any(k not in foes for k in [p["mark"], *dict(p["group"])]):
                bad.append(f"zones {z['id']}.packs {p['mark']}: mark 와 group 은 foes 의 이름입니다")
            elif foes[p["mark"]]["unit"] == BROOD:
                bad.append(f"zones {z['id']}.packs {p['mark']}: {BROOD} 은 75초쯤 지나면 저절로 사라져 지도에서 돌아다닐 수 없습니다. mark 는 다른 적으로 하고 trap: true 를 적으세요")
            elif p["mark"] not in dict(p["group"]) and not p.get("trap"):
                bad.append(f"zones {z['id']}.packs {p['mark']}: 밖에서 보이는 mark 가 group 에 없습니다. 보고 피할지 정하는 놀이라 다르면 속은 느낌이 듭니다. "
                           "일부러 놓은 함정이면 trap: true 를 적고 그 지역의 hint 에 함정이 있다고 알리세요")
            if (z["id"], p["mark"]) in marks:
                bad.append(f"zones {z['id']}: mark 가 같은 줄이 둘입니다({p['mark']}). 닿은 적의 종류로 무엇이 나올지 정하므로 한 지역 안에서는 서로 달라야 합니다")
            marks.add((z["id"], p["mark"]))
            used |= {p["mark"], *dict(p["group"])}
            if not 1 <= p["roam"] <= 6 or not 1 <= sum(n for _, n in p["group"]) <= HORDE:
                bad.append(f"zones {z['id']}.packs {p['mark']}: roam(돌아다니는 수)은 1~6, group 의 합은 1~{HORDE} 입니다")
    final = design.get("final")
    for v in [*design["villages"], *([{"id": "final", **final}] if final else [])]:
        bosses = v["bosses"] if "bosses" in v else [v["boss"]]
        called = [x for b in bosses for x in b.get("tricks", [])]
        for b in bosses:
            if b.get("call", "모두") not in CALLS or not 5 <= b.get("seconds", 30) <= 300:
                bad.append(f"{v['id']} 보스: call 은 {', '.join(CALLS)} 가운데 하나, seconds 는 바라는 싸움 길이 5~300초입니다")
            for x in b.get("tricks", []):
                need = TRICKS.get(x.get("do"))
                if need is None or not need <= set(x) or set(x) - need - {"do", "group"}:
                    bad.append(f"{v['id']} 보스의 tricks {x}: " + ", ".join(f"{k}({', '.join(sorted(n)) or '더 적을 것 없음'})" for k, n in TRICKS.items()) + " 가운데서 고르세요. rise 에는 group 도 됩니다")
        if len({x.get("do") for x in called}) != len(called):
            bad.append(f"{v['id']}: 같은 요령은 한 싸움에 하나만 둡니다")
        groups = [v.get("escort", []), *[x.get("group", []) for x in called]]
        if any(k not in foes for g in groups for k, _ in g):
            bad.append(f"{v['id']}: escort 나 tricks 의 group 에 모르는 적이 있습니다")
            continue
        used |= {k for g in groups for k, _ in g}
        if any(x.get("do") == "guard" for x in called) and any(AMMO.get(u) == "Protoss Interceptor" for u in [b["unit"] for b in bosses] + [foes[k]["unit"] for g in groups for k, _ in g]):
            bad.append(f"{v['id']}: guard 는 부하가 없어야 보스가 맞는 것인데, 캐리어의 인터셉터가 부하로 세어져 끝까지 안 맞습니다. guard 를 빼거나 캐리어를 바꾸세요")
        if any(len(row) != 3 or row[0] not in foes or not 0 <= row[1] <= row[2] <= CROWD for row in v.get("crowd", [])):
            bad.append(f"{v['id']}.crowd 는 사람이 늘면 더 나오는 [적, 3명일 때, 6명일 때]의 목록입니다. 여럿일수록 줄지 않아야 합니다")
            continue
        used |= {row[0] for row in v.get("crowd", [])}
        most, most_here = sum(n for _, n in crew(design, v, design["players"])), limit(design, v)
        if most > most_here:
            bad.append(f"{v['id']}: {design['players']}명이면 부하가 한꺼번에 {most}마리 나옵니다. 이 싸움터에는 {most_here}마리까지입니다. escort 나 crowd 를 줄이거나 더 센 적으로 바꾸세요")
        for x in called:
            if x.get("do") == "summon" and (not 5 <= x.get("every", 0) <= 120 or not 1 <= x.get("times", 0) <= 8 or not 1 <= sum(n for _, n in x.get("group", [])) <= 12):
                bad.append(f"{v['id']}: summon 은 every 5~120초, times 1~8번, group 의 합 1~12마리입니다")
            if x.get("do") == "leap" and not 4 <= x.get("every", 0) <= 60:
                bad.append(f"{v['id']}: leap 의 every 는 4~60초입니다")
            if x.get("do") == "rise" and not 5 <= x.get("hp", 0) <= 100:
                bad.append(f"{v['id']}: rise 의 hp 는 다시 일어날 때의 체력 5~100% 입니다")
            if x.get("do") == "guard" and not (v.get("escort") or any(y.get("group") for y in called)):
                bad.append(f"{v['id']}: guard 는 부하가 살아 있는 동안 보스가 안 맞는 것입니다. escort 나 summon 이 있어야 합니다")
    for k, up in enumerate(design["promote"], 1):
        if not any(len(c["stages"]) > k for c in design["classes"]):
            bad.append(f"promote {k}번째에서 승급할 영웅이 없습니다. stages 를 늘리거나 그 줄을 지우세요")
    if set(foes) - used:
        bad.append(f"foes 의 {', '.join(sorted(set(foes) - used))} 가 아무 데도 안 나옵니다")
    return bad or duel(design, stats) + props(design, stats, seen)


def duel(design: dict, stats: dict) -> list[str]:
    """서로 때릴 수 있나. 한쪽이 못 때리면 깰 수 없거나, 가만히 있어도 이긴다."""
    bad, foes, size = [], design["foes"], design["party"]["size"]
    weak = helpers(design, stats)
    if len(weak) >= size:
        bad.append(f"classes {', '.join(weak)}: 땅의 적을 때릴 무기가 없습니다. {size}명씩 고르니 이런 영웅은 {size - 1}명까지입니다. 그래야 누구나 때리는 영웅을 하나는 데려갑니다")
    wings = sorted({s["unit"] for where, s in fighters(design) if where.startswith(("classes", "mates")) and flies(stats, s["unit"]) and guns(stats, s["unit"])["ground_weapon"] < 130})
    fights = [(f"zones {z['id']}.packs {p['mark']}", [foes[k]["unit"] for k in dict(p["group"])]) for z in design["zones"] for p in z["packs"]]
    final = design.get("final")
    for v in [*design["villages"], *([{"id": "final", **final}] if final else [])]:
        bosses = v["bosses"] if "bosses" in v else [v["boss"]]
        fights.append((v["id"], [b["unit"] for b in bosses] + [foes[k]["unit"] for g in [v.get("escort", []), *(x.get("group", []) for b in bosses for x in b.get("tricks", []))] for k, _ in g]))
    for where, units in fights:
        if not any(guns(stats, u)["ground_weapon"] < 130 for u in units):
            bad.append(f"{where}: 땅을 때리는 적이 하나도 없어 질 수가 없습니다. 때리는 적을 섞으세요")
        elif wings and not any(guns(stats, u)["air_weapon"] < 130 for u in units):
            bad.append(f"{where}: 하늘을 쏘는 적이 없어 나는 영웅({', '.join(wings)})은 맞지 않고 이깁니다. 하늘을 쏘는 적을 섞거나 영웅을 바꾸세요")
    return bad


def props(design: dict, stats: dict, seen: dict) -> list[str]:
    """싸우지 않는 것들: 표식, 주민, 건물, 비콘, 기술. 원래 값을 쓰는 것들과 겹치면 이름과 능력치가 섞인다."""
    bad, labs, gate = [], set(yard_of(design, stats)), design.get("gate_unit")
    if any("gate" in v for v in design["villages"]):
        solid = gate in stats and fixed(stats, gate) and U.building(gate) and min(stats[gate]["body"]) > 0
        if not solid or U.limits(gate, "placed") or "Beacon" in gate or gate in labs:
            bad.append(f"gate_unit {gate}: 길을 막을 건물이어야 합니다. 비콘, 강화 건물로 쓰는 것, 놓으면 튕기는 것은 안 됩니다")
    if dim(design) and EYE in seen:
        bad.append(f"{seen[EYE]}: {EYE} 는 숨는 적을 밝히는 데 씁니다. 다른 유닛으로 바꾸세요")
    for h in [design["home"], *design["villages"]]:
        for row in h["houses"]:
            if row[0] not in stats or not fixed(stats, row[0]):
                bad.append(f"houses: {row[0]} 은 건물이 아닙니다")
            elif row[0] in labs | {design.get("gate_unit")}:
                bad.append(f"houses: {row[0]} 은 강화 건물이나 문으로 쓰입니다. 다른 건물로 바꾸세요")
            if len(row) not in (2, 3):
                bad.append(f"houses {row}: [건물, 수] 나 [건물, 수, [x, y]] 입니다")
    for name, where in {design["token"]: "token", folk_unit(design): "folk_unit"}.items():
        if useless(name):
            bad.append(f"{where}: {name} 은 쓸 수 없습니다. {useless(name)}")
        elif name in seen:
            bad.append(f"{where} 과 {seen[name]} 이 같은 유닛({name})입니다")
        elif weapons(stats, name) and where == "token":
            bad.append(f"token: {name} 은 때릴 수 있습니다. 지도에서 다니는 표식은 못 때리는 유닛(Terran Civilian)이어야 합니다")
    if "Critter" in design["token"]:
        bad.append("token: 크리터는 저 혼자 돌아다녀 비콘을 밟습니다. Terran Civilian 을 쓰세요")
    row, options = signs(design), design.get("options", {})
    uses = {"pad": True, "inn": True, "promote": bool(design["promote"]), "portal": bool(design.get("final"))}
    taken = [row[k] for k, on in uses.items() if on]
    for key, need in SHOPS.items():
        shop = options.get(key)
        if shop is None:
            continue
        if need - set(shop):
            bad.append(f"options.{key}: {', '.join(sorted(need - set(shop)))} 가 없습니다")
            continue
        taken.append(shop["sign"])
        if shop["village"] not in {v["id"] for v in design["villages"]}:
            bad.append(f"options.{key}.village 는 구할 마을의 id 여야 합니다")
        if shop["price"] < 10 or not 1 <= shop.get("max", 1) <= 5 or not 1 <= shop.get("points", 1) <= 10:
            bad.append(f"options.{key}: price 는 10 이상, max 는 1~5, points 는 1~10 입니다")
        bad += [f"options.{key}.text.{k} 가 비었습니다" for k in SHOP_TEXT[key] if not shop["text"].get(k)]
        if "{price}" not in shop["text"].get("cost", "{price}"):
            bad.append(f"options.{key}.text.cost 는 비콘 옆 값 표시의 이름입니다. {{price}} 를 넣으세요")
    if set(row) - set(SIGNS) or set(taken) - BEACONS or len(set(taken)) != len(taken):
        bad.append(f"비콘은 쓰임마다 달라야 이름을 따로 붙일 수 있습니다(signs 와 가게의 sign). 쓸 수 있는 것: {', '.join(sorted(BEACONS))}")
    if set(design.get("skills", [])) - set(SKILLS):
        bad.append(f"skills 는 {', '.join(SKILLS)} 가운데서 고릅니다. 클로킹은 적이 못 보게 되어 뺐습니다")
    if any(not str(p).lower().endswith(".wav") for p in design.get("sounds", {}).values()) or set(design.get("sounds", {})) - set(design["text"]):
        bad.append("sounds 는 글 이름(level, boss, won 따위)마다 스타에 원래 있는 .wav 경로입니다. 그 글이 나올 때 함께 납니다")
    return bad


def room(design: dict) -> list[str]:
    """맵 밖으로 나가거나 서로 겹치는 자리."""
    bad, (wide, high) = [], design["size"]
    if wide not in (64, 96, 128, 192, 256) or high not in (64, 96, 128, 192, 256):
        return ["size 는 64, 96, 128, 192, 256 가운데서 고릅니다"]
    for name, at, (w, h) in halls(design):
        if at[0] - w / 2 < 2 or at[1] - h / 2 < 2 or at[0] + w / 2 > wide - 2 or at[1] + h / 2 > high - 3:
            bad.append(f"{name} 방이 맵 밖으로 나갑니다")
    least = {"arena": (13, 10), "final": (16, 12), "hall": (12, 10)}
    for name, at, (w, h) in halls(design):
        a, b = least.get(name.split()[0], (11, 9))
        if w < a or h < b:
            bad.append(f"{name} 방이 {w}x{h} 입니다. {a}x{b} 이상이어야 합니다")
    for c in design["classes"]:
        if abs(c["pad"][1] - design["hall"]["at"][1]) < 3:
            bad.append(f"classes {c['id']}.pad 가 고르는 방 한가운데와 너무 가깝습니다. 표식이 나오자마자 밟지 않게 위나 아래로 3칸 넘게 띄우세요")
    spots = [("home", design["home"]["at"], design["home"]["radius"])]
    spots += [(v["id"], v["at"], v["radius"]) for v in design["villages"]] + [(z["id"], z["at"], z["radius"]) for z in design["zones"]]
    for n, (name, at, r) in enumerate(spots):
        if not (r + 2 <= at[0] <= wide - r - 2 and r + 2 <= at[1] <= high - r - 3):
            bad.append(f"{name} 이 맵 밖으로 나갑니다")
        for other, to, far in spots[n + 1:]:
            if math.dist(at, to) < r + far:
                bad.append(f"{name} 과 {other} 이 겹칩니다. {r + far:.0f}칸 넘게 띄우세요")
        for hall, to, (w, h) in halls(design):
            dx, dy = max(0, abs(at[0] - to[0]) - w / 2), max(0, abs(at[1] - to[1]) - h / 2)
            if math.hypot(dx, dy) < r + 2:
                bad.append(f"{name} 이 {hall} 방과 붙었습니다. 걸어서 넘어가지 않게 더 띄우세요")
    zones = design["zones"]
    for n, z in enumerate(zones):       # 표식이 선 지역으로 무엇이 나올지 정하므로 네모끼리도 겹치면 안 된다
        for o in zones[n + 1:]:
            if all(abs(a - b) < z["radius"] + o["radius"] for a, b in zip(z["at"], o["at"])):
                bad.append(f"지역 {z['id']} 과 {o['id']} 의 네모가 겹칩니다. 가로나 세로로 {z['radius'] + o['radius']}칸 넘게 띄우세요")
    return bad


def remarks(design: dict, stats: dict) -> list[str]:
    """거절하지 않고 알려 주는 것: 채워 넣은 값, 취향일 수도 있는 것. bend 에 까닭이 있으면 그 알림은 뺀다."""
    out, bend, final = [], design.get("bend", {}), design.get("final")
    note = lambda key, line: key in bend or out.append(line)
    filled = [f"folk_unit={folk_unit(design)}"] * ("folk_unit" not in design and "folk_unit" not in design["text"]["names"])
    filled += [f"terrain.doodads={design['terrain'].get('doodads', 400)}"] * ("doodads" not in design["terrain"])
    filled += [f"signs.{k}={v}" for k, v in SIGNS.items() if k not in design.get("signs", {}) and (k not in ("promote", "portal") or design["promote"] and k == "promote" or final and k == "portal")]
    filled += [f"skills={','.join(skills(design)) or '없음'}"] * ("skills" not in design)
    filled += [f"{v['id']} 보스 call=모두" for v in design["villages"] if "call" not in v["boss"]]
    filled += ["sounds 없음"] * (not design.get("sounds"))
    out.append("안 적어서 채운 값: " + ", ".join(filled)) if filled else None
    n = design["players"]
    out.append("인원 보정: " + (f"켬. 보스전에 나오는 적의 수만 는다(1명 바탕, {n}명까지). 작은 싸움은 부딪친 사람마다 무리가 나와 이미 사람 수만큼이다" if counted(design) else f"끔. 몇 명이 하든 보스전에 {n}명 몫이 나온다"))
    if copies(design) > 1:
        out.append(f"영웅 {len(design['classes'])}명으로 {n}명이 {design['party']['size']}명씩 고르려면 한 영웅을 {copies(design)}명까지 골라야 합니다. 그만큼 견본이 섭니다")
    text, air = design["text"], sorted({u for units in cast(design).values() for u in units if flies(stats, u)})
    odd = rough(stats, {u for units in cast(design).values() for u in units})
    if odd:
        note("rough", f"{', '.join(odd)}: 난이도를 제대로 못 쟀습니다. 모의는 점이라 나는 유닛의 움직임, 스캐럽을 피하는 것, 숨는 것을 모릅니다. 이 적이 나오는 싸움의 수치는 게임에서 보고 고치세요")
    ours = {s["unit"] for where, s in fighters(design) if where.startswith(("classes", "mates"))}
    strange = sorted(u for u in ours if flies(stats, u) or hides(u) or U.rough(u) or U.gun(u) is None or stats[u]["ground_weapon"] in (13, 43) or u.endswith("Probe"))
    if strange:
        note("rough", f"영웅 {', '.join(strange)}: 난이도를 제대로 못 쟀습니다. 게임에서 확인하세요")
    for where in dim(design):
        note("rough", f"{where} 에 숨는 적이 나와 마을 쪽 감시 유닛({EYE})을 띄웁니다. 그 방에서는 숨은 적이 보입니다")
    if air:
        can = shooters(design, stats)
        if len(can) * copies(design) < design["players"]:
            note("air", f"나는 적이 있는데 하늘을 쏘는 영웅을 {len(can) * copies(design)}명만 고를 수 있습니다. 사람 수({design['players']})만큼은 두세요")
        if "{air}" not in text["intro"] + text["goal_choose"]:
            note("air", "나는 적이 있는데 고르기 전의 글(text.intro, goal_choose)에 {air}(하늘을 쏘는 영웅들의 이름)가 없습니다. 하늘을 못 쏘는 영웅만 고르면 그 보스를 못 잡습니다")
        for v in design["villages"]:
            if flies(stats, v["boss"]["unit"]) and not re.search("하늘|공중|날아|나는", text["places"][v["id"]]["hint"]):
                note("air", f"text.places.{v['id']}.hint 에 보스가 난다는 말이 없습니다")
    if not text.get("folk"):
        note("folk", "주민이 말을 하지 않습니다. 원본은 마을마다 주민 여럿이 길과 요령을 말해 줍니다. text.folk 에 적으세요")
    gold = purse(design)
    if gold:
        have, need = gold["kill"] * gold["most"] + sum(v["gold"] for v in design["villages"]), sum(up["gold"] for up in design["promote"]) * design["party"]["size"]
        if have < need:
            note("gold", f"한 사람이 받을 수 있는 골드가 {have}인데 모두 승급하는 데 {need}이 듭니다. 끝까지 못 올리는 영웅이 생깁니다")
        if "{kill}" not in text["goal"]:
            note("gold", "text.goal 에 {kill}(잡을 때마다 받는 골드)이 없습니다. {most} 는 한 사람이 받는 마릿수입니다")
    if not any("gate" in v for v in design["villages"]):
        note("gate", "문(gate)이 하나도 없습니다. 처음부터 어디든 갈 수 있으니 센 마을이 어디인지 글로 알려 주세요")
    if len(design["villages"]) > 1 and len({json.dumps(v.get("gives", []), sort_keys=True) + str(any(s["village"] == v["id"] for s in [*design["promote"], *[x for k, x in design.get("options", {}).items() if k in SHOPS]]))
                                           for v in design["villages"]}) == 1:
        note("same", "되찾은 마을이 주는 것이 모두 같습니다. gives, promote, options 로 마을마다 다르게 하면 어디부터 갈지 고민이 생깁니다")
    if len(design["villages"]) > 1 and not any(b.get("tricks") for _, b in chiefs(design)) and not rough(stats, {v["boss"]["unit"] for v in design["villages"]}):
        note("same", "보스마다 싸우는 법이 같습니다. 나는 보스나 리버를 섞거나 boss.tricks(rise, summon, leap, guard)를 골라 보세요")
    if final and final["level"] <= max(v["level"] for v in design["villages"]):
        note("hard", "final.level 이 어느 마을의 level 보다 높지 않습니다. 끝이 시시할 수 있습니다")
    for z in design["zones"]:
        if any(p.get("trap") for p in z["packs"]) and "함정" not in design["text"]["places"][z["id"]]["hint"]:
            note("trap", f"zones {z['id']} 에 함정 무리가 있는데 text.places.{z['id']}.hint 에 함정 이야기가 없습니다")
    blow = lambda x: x["damage"] * max(1, guns(stats, x["unit"])["ground_hits"])
    for v in [*design["villages"], *([{"id": "final", **final}] if final else [])]:
        chief = max(blow(b) for b in v.get("bosses", [v.get("boss")]))
        if any(chief < 1.2 * design["foes"][k]["damage"] for k, _ in v.get("escort", [])):
            note("chief", f"{v['id']}: 보스의 한 방이 부하의 한 방보다 약하거나 비슷합니다")
    return out


def check(design: dict, stats: dict) -> None:
    bad = shape(design)
    if not bad:
        bad = core(design)
    if not bad:
        bad = parts(design, stats) + room(design)
    if bad:
        raise Rejected({"설계": bad})


def swap(design: dict, pairs: list[str], stats: dict) -> None:
    """--unit 자리=유닛. 자리는 영웅.1, 영웅.2, 적 이름, 마을.boss 이다."""
    names = {v[0]: k for k, v in known_units().items()}
    slots = {f"{c['id']}.{k}": s for c in design["classes"] for k, s in enumerate(c["stages"], 1)}
    slots.update(design["foes"])
    slots.update(design.get("mates", {}))
    slots.update({f"{v['id']}.boss": v["boss"] for v in design["villages"]})
    for pair in pairs:
        where, _, unit = pair.partition("=")
        if where not in slots:
            raise ValueError(f"--unit 의 자리 {where} 를 모릅니다. 있는 자리: {', '.join(slots)}")
        spec = slots[where]
        spec["unit"] = names.get(unit, unit)
        if spec.get("shields") and not stats.get(spec["unit"], {"shields": 1})["shields"]:
            spec["hp"] += spec.pop("shields")       # 실드가 없는 유닛이면 그만큼을 체력에 얹는다
