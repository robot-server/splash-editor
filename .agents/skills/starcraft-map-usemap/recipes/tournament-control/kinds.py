"""유닛마다의 사실을 모은다. units.json 에 적힌 것은 그대로 쓰고, 없는 유닛은 공용 표(scripts/unit_facts.py)에서 만든다.

그래서 어떤 유닛이든 cards 에 이름만 적으면 된다. 설계의 units.fighters 는 그 위에 덮는다.
"""
from __future__ import annotations

import functools
import json
import os

import layout  # noqa: F401  (scripts 폴더를 찾을 수 있게 한다)
import unit_facts

HERE = os.path.dirname(os.path.realpath(__file__))
# units.json 에 없는 유닛이 쓰는 기술과 업그레이드. 번호는 원본처럼 처음부터 끝내 둘 것이다
TOOLS = {
    "Zerg Queen": {"tech": [13, 17, 18], "upgrade": [31], "energy": 80},
    "Protoss Arbiter": {"tech": [21, 22], "upgrade": [44], "energy": 60, "stealth": True},      # 곁의 유닛을 숨긴다
    "Protoss Reaver": {"upgrade": [35, 36]}, "Protoss Carrier": {"upgrade": [43]},
    "Infested Kerrigan (Infested Terran)": {"tech": [10, 16, 17, 19], "energy": 80, "stealth": True},
    "Infested Duran": {"tech": [1, 10, 16], "energy": 60, "stealth": True}}
# 괄호 안의 이름이 바탕 유닛과 다른 영웅
BASES = {"Templar": "Protoss High Templar", "Tank Mode": "Terran Siege Tank (Tank Mode)", "Siege Mode": "Terran Siege Tank (Siege Mode)", "Hero": "Protoss Dark Templar"}
BECOMES = {"Edmund Duke (Tank Mode)": ["Edmund Duke (Siege Mode)"], "Edmund Duke (Siege Mode)": ["Edmund Duke (Tank Mode)"],
           "Terran Siege Tank (Siege Mode)": ["Terran Siege Tank (Tank Mode)"]}
SHELLS = {"Protoss Carrier": 8, "Gantrithor (Carrier)": 8, "Protoss Reaver": 10, "Warbringer (Reaver)": 10}     # 가득 채운 탄
WORKERS = ("Terran SCV", "Zerg Drone", "Protoss Probe")
BURROWS = ("Zerg Zergling", "Zerg Hydralisk", "Zerg Lurker", "Zerg Defiler", "Zerg Drone", "Infested Terran",
           "Devouring One (Zergling)", "Hunter Killer (Hydralisk)", "Unclean One (Defiler)")


@functools.lru_cache(maxsize=1)
def own_table() -> dict:
    with open(os.path.join(HERE, "units.json"), encoding="utf-8") as f:
        return json.load(f)["fighters"]


def trouble(name: str) -> str | None:
    """조합에 못 넣는 까닭. 게임이 막거나 이 놀이(방에서 경기장으로 옮겨 싸우기)가 안 되는 것만이다."""
    if name not in unit_facts.table():
        return "그런 유닛이 없습니다. scripts/unit_facts.py 로 이름을 보세요"
    row = unit_facts.table()[name]
    if why := unit_facts.limits(name):
        return ". ".join(why)
    if unit_facts.building(name):
        return "건물은 방에서 경기장으로 옮길 수 없습니다"
    return None if row["staredit_group"] & 8 else "싸우는 유닛이 아니라 전멸을 셀 수 없습니다"


def base_of(name: str) -> str:
    """영웅이면 같은 일을 하는 보통 유닛."""
    label = name[name.rfind("(") + 1:-1] if name.endswith(")") else ""
    if name in own_table() or name in TOOLS or not label:
        return name
    return BASES.get(label) or next((u for u in (*own_table(), *TOOLS, *unit_facts.table()) if u.endswith(" " + label)), name)


def derive(name: str) -> dict:
    """units.json 에 없는 유닛의 사실. 속도와 무기는 공용 표에서, 기술은 같은 일을 하는 보통 유닛에서 온다."""
    row, base = unit_facts.table()[name], base_of(name)
    kin = own_table().get(base, {}) | TOOLS.get(base, {})
    armed = bool(unit_facts.gun(name) or unit_facts.gun(name, "air"))
    out = {"tech": list(kin.get("tech", [])), "upgrade": list(kin.get("upgrade", [])), "speed": unit_facts.pace(name, True) or 0, "reach": 0,
           "body": round(sum(row["body"]) / 4 + .5)}
    for key in ("energy", "stealth"):
        if key in kin:
            out[key] = kin[key]
    magic = row["spellcaster"] and not armed and not kin.get("support") and base != "Terran Medic"
    out |= {k: True for k, yes in (("flyer", row["flyer"]), ("detector", row["detector"]), ("stealth", row["permanent_cloak"]), ("spell", magic),
                                   ("support", not armed and not magic)) if yes}
    out |= {"cpu": False} if not armed else {}
    out |= {"becomes": list(BECOMES.get(name) or kin["becomes"])} if name in BECOMES or "becomes" in kin and name == base else {}
    out |= {"hangar": SHELLS[name]} if name in SHELLS else {}
    return out


def gather(design: dict) -> dict:
    """이 설계가 쓸 유닛 자료: fighters, stats, levels."""
    mine = design.get("units", {}) if isinstance(design.get("units", {}), dict) else {}
    fighters = {k: dict(v) for k, v in own_table().items()}
    wanted = [u for c in design.get("cards", []) if isinstance(c, dict)
              for side in (c.get("left"), c.get("right"), *(c["cpu"].values() if isinstance(c.get("cpu"), dict) else ())) if isinstance(side, dict) for u in side]
    for name in dict.fromkeys([*wanted, *mine.get("fighters", {})]):
        if name not in fighters and not trouble(name):
            fighters[name] = derive(name)
    for name, facts in mine.get("fighters", {}).items():
        if name in fighters and isinstance(facts, dict):
            fighters[name] = fighters[name] | facts
    return {"fighters": fighters, **({k: {**mine.get(k, {})} for k in ("stats", "levels")})}


def remarks(name: str) -> list[str]:
    """쓸 수 있지만 알고 있어야 하는 것. units.json 에 적힌 유닛은 이미 살핀 것이라 뺀다."""
    if name in own_table():
        return []
    out = [x for x in unit_facts.needs(name) if "탄을 채워" not in x and "탐지 수단" not in x]           # 탄은 채워 주고, 탐지는 조합 검사가 본다
    out += ["건설 버튼이 뜨지만 아무것도 못 짓습니다"] if name in WORKERS else []
    return out


def opened(design: dict, units: dict) -> set[int]:
    """이 맵에서 쓸 수 있는 기술 번호."""
    return {t for c in design["cards"] for side in (c["left"], c["right"], *c.get("cpu", {}).values()) for u in side for t in units["fighters"].get(u, {}).get("tech", [])}


def mark_trouble(name: str, near: float, pad: tuple, techs: set[int]) -> tuple[str | None, str | None]:
    """대진표 표시로 세울 수 없는 까닭과, 세우되 알아 둘 것. near 는 표시 칸에서 가장 가까운 경기장까지의 거리(타일)."""
    table = unit_facts.table()
    if name not in table:
        return "그런 유닛이 없습니다", None
    row, flags = table[name], table[name]["flags"]
    guns = [unit_facts.gun(name, k) for k in ("ground", "air")]
    reach = 12 if "Siege" in name else max((g["range"] / 32 for g in guns if g), default=0)
    if why := unit_facts.limits(name):
        return ". ".join(why), None
    if "Critter" in name:
        return "크리터는 가만히 두면 저 혼자 돌아다녀 대진표가 흐트러집니다", None
    if name == "Map Revealer" or row["permanent_cloak"]:
        return "안 보입니다", None
    if name.startswith(("Mineral Field", "Vespene Geyser")) or flags & 2 and unit_facts.building(name):
        return "만들면 주인이 중립으로 바뀌어 표시를 못 지웁니다", None
    if row["flyer"] or flags & 0x20:
        return "날아다닐 수 있어 표시 칸을 벗어납니다", None
    if name in unit_facts.DIES or name == "Zerg Broodling":
        return "터지거나 저절로 죽습니다", None
    if row["spellcaster"] and name != "Terran Medic":
        return "마법으로 경기에 끼어듭니다", None
    if reach > 1 and near <= reach + 1:
        return f"쏘는 거리가 {reach:.0f}칸인데 경기장이 {near:.0f}칸 앞이라 경기에 끼어듭니다. 표시 칸을 경기장에서 더 띄우면 됩니다", None
    if name in BURROWS and 11 in techs:
        return "버로우가 열린 맵이라 땅에 숨으면 표시가 안 보입니다. 저그 유닛의 tech 에서 11을 빼면 됩니다", None
    if 3 in techs and base_of(name) == "Terran Vulture":
        return "마인이 열린 맵이라 표시 칸에 마인을 묻습니다", None
    if unit_facts.building(name):
        if name in ("Terran Refinery", "Zerg Extractor", "Protoss Assimilator"):
            return "가스 위라야 섭니다", None
        if flags & 0x20000:
            return "크립 위라야 서는데 대진표 칸에는 크립이 없습니다", None
        if row["place_w"] > pad[0] or row["place_h"] > pad[1]:
            return f"{row['place_w']}x{row['place_h']}칸이 있어야 섭니다. terrain.pad_size 를 키우세요", None
        return None, "건물이라 표시 칸에 서는지 게임에서 확인하세요" + (". 파일런이 없어 꺼진 모습으로 섭니다" if flags & 0x80000 else "")
    return None, "건설 버튼이 뜨지만 아무것도 못 짓습니다" if name in WORKERS else None
