"""표(units.json)에 없는 유닛의 사실을 공용 표에서 채운다. 이름 목록으로 막지 않기 위해서다.

units["fighters"] 는 트리거로 만들 수 있는 유닛 모두, units["blocked"] 는 게임이 막는 것과 그 까닭이다. 표에 있는 유닛의 값은 안 바꾼다.
"""
from __future__ import annotations

import functools

import layout  # noqa: F401  (scripts 를 찾을 수 있게 한다)
import check_buttons
import unit_facts

CLOSED = {3, 9, 10, 12}                 # 배운 맵에 없는 마인과 클로킹, 쓸 데가 없는 커맨드 센터 감염. 설계가 tech 로 열 수 있다
CREEP, PSI, ADDON = 0x20000, 0x80000, 2
# 저장된 트리거 글은 이 유닛들을 다른 이름으로 부른다. 번호는 같다: 능력치 표의 이름 → 트리거 글의 이름
SAID = {"Spider Mine": "Vulture Spider Mine", "Edmund Duke (Tank Mode)": "Edmund Duke (Siege Tank)", "Protoss Dark Templar (Hero)": "Dark Templar (Hero)",
        "Rhynadon (Badlands Critter)": "Rhynadon (Badlands)", "Bengalaas (Jungle Critter)": "Bengalaas (Jungle)", "Scantid (Desert Critter)": "Scantid (Desert)",
        "Kakaru (Twilight Critter)": "Kakaru (Twilight)", "Ragnasaur (Ashworld Critter)": "Ragnasaur (Ash World)", "Ursadon (Ice World Critter)": "Ursadon (Ice World)",
        "Norad II (Crashed)": "Norad II (Crashed Battlecruiser)"}
GAS = {"Terran Refinery", "Zerg Extractor", "Protoss Assimilator"}


def say(text: str, back: bool = False) -> str:
    """트리거 글의 유닛 이름을 저장본이 쓰는 이름으로 바꾼다. back 이면 표의 이름으로 되돌린다."""
    for ours, theirs in SAID.items():
        text = text.replace(f'"{theirs}"', f'"{ours}"') if back else text.replace(f'"{ours}"', f'"{theirs}"')
    return text


def flag(name: str, bit: int) -> bool:
    row = unit_facts.table().get(name)
    return bool(row and row["flags"] & 1 and row["flags"] & bit)


def needs_power(name: str) -> bool:
    """파일런 힘이 닿아야 서는 건물. 힘은 파일런이 나온 다음 바퀴부터 있다(OpenBW order_InitializePsiProvider)."""
    return flag(name, PSI)


def needs_dark(name: str) -> bool:
    """컴퓨터가 보고 있는 자리에는 안 서는 건물. 크립이나 가스가 있어야 하는데, 못 보는 자리면 살피지 않는다(OpenBW can_place_building)."""
    return flag(name, CREEP) or name in GAS


@functools.lru_cache(maxsize=None)
def derive(name: str) -> dict:
    """공용 표로 만든 한 유닛의 사실. 뜻은 units.json 맨 위와 같다."""
    row, n = unit_facts.table()[name], unit_facts.table()[name]["id"]
    guns = [g for g in (unit_facts.gun(name), unit_facts.gun(name, "air")) if g]
    other = {"(Tank Mode)": "(Siege Mode)", "(Siege Mode)": "(Tank Mode)"}
    out = {"tech": sorted({t for table in (check_buttons.TUSE, check_buttons.TFREE) for t, who in table.items() if n in who} - CLOSED),
           "upgrade": sorted(i for i, who in check_buttons.UUSE.items() if n in who),
           "speed": unit_facts.pace(name, True) or 0, "foe_speed": unit_facts.pace(name) or 0, "reach": 0, "body": max(row["body"]),
           "splash": min(40, max((g["splash"] for g in guns), default=0)),
           "becomes": [name.replace(a, b) for a, b in other.items() if name.endswith(a) and name.replace(a, b) in unit_facts.table()]}
    casts = row["spellcaster"] and not guns
    for key, yes in (("flyer", row["flyer"]), ("detector", row["detector"]), ("stealth", row["permanent_cloak"]), ("once", name in unit_facts.DIES),
                     ("support", not guns and not casts)):
        if yes:
            out[key] = True
    if row["spellcaster"]:
        out["energy"] = 100
    if casts or out.get("support"):
        out["cpu"] = False
    if name in unit_facts.AMMO:
        out["hangar"] = 8
    if why := unit_facts.rough(name):
        out["unmeasured"] = why
    return out


def refuse(name: str) -> str | None:
    """게임이 막는 까닭. 없으면 None. 건물은 적으로 세울 수 있는지를 본다."""
    row = unit_facts.table()[name]
    if why := unit_facts.limits(name):
        return why[0]
    if not row["flags"] & 1:
        return None if row["staredit_group"] & 8 else "싸우는 유닛이 아닙니다"
    if row["flags"] & ADDON:
        return "트리거로 세우면 임자 없는 건물이 되어, 그 판이 나오자마자 깨집니다"
    return None if row["staredit_group"] & 16 else "건물이 아니라 자원이나 표시입니다"


def fill(units: dict) -> dict:
    """units.json 에 나머지 유닛을 더한다."""
    known = units["fighters"]
    units["blocked"] = {}
    for name, row in unit_facts.table().items():
        if why := refuse(name):
            units["blocked"][name] = why
        elif not row["flags"] & 1 and name not in known:
            known[name] = derive(name)
    return units
