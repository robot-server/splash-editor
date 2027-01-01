"""마법 유닛: 무슨 마법을 쓰나, 마나가 얼마나 드나, 못 때리는 단계에 경험치가 얼마나 오르나.

원본(scmscx id BtfxfRpT)은 직업 여럿이 마법 유닛을 거친다. 마나값을 확 낮춰 마법을 퍼붓고, 배에 오면 마나가 차며,
못 때리는 단계에는 배의 건물이 남아 있는 동안 점수가 저절로 오른다.
마나값(TECx)은 기술마다 하나라 사람과 적이 함께 쓴다. 그래서 여는 마법은 적에게 막는다(원본도 적의 브루들링·플레이그·
패러사이트를 막았다).
"""
from __future__ import annotations

# 기술 번호 -> (부르는 이름, 적지 않았을 때의 마나값). 마나값은 원본과 같은 크기다
MAGIC = {1: ("락다운", 1), 2: ("EMP", 1), 6: ("디펜시브", 2), 7: ("이레디에이트", 5), 8: ("야마토", 10), 13: ("브루들링", 10),
         14: ("다크스웜", 20), 15: ("플레이그", 5), 17: ("인스네어", 30), 18: ("패러사이트", 20), 19: ("스톰", 3), 20: ("할루시네이션", 4),
         21: ("리콜", 1), 22: ("스테이시스", 200), 24: ("리스토레이션", 1), 25: ("웹", 30), 27: ("마인드컨트롤", 10), 29: ("피드백", 10),
         30: ("옵티컬", 1), 31: ("마엘스트롬", 1)}
NUMBER = {name: n for n, (name, _) in MAGIC.items()}
# 마법 유닛 -> (쓰는 기술, 마나를 늘리는 업그레이드). 제 편을 먹거나 합체하는 기술은 원본처럼 못 쓰게 둔다
CASTERS = {
    "Terran Science Vessel": ((2, 6, 7), 19), "Magellan (Science Vessel)": ((2, 6, 7), None),
    "Zerg Queen": ((13, 17, 18), 31), "Matriarch (Queen)": ((13, 17, 18), None),
    "Zerg Defiler": ((14, 15), 32), "Unclean One (Defiler)": ((14, 15), None),
    "Protoss High Templar": ((19, 20), 40), "Tassadar (Templar)": ((19, 20), None), "Protoss Dark Archon": ((27, 29, 31), 49),
    "Protoss Arbiter": ((21, 22), 44), "Danimoth (Arbiter)": ((21, 22), None),
    "Protoss Corsair": ((25,), 47), "Raszagal (Corsair)": ((25,), None)}
# 더 얹을 수 있는 유닛: stages[].spells 에 적으면 연다
MORE = {"Terran Medic": (24, 30), "Terran Ghost": (1,), "Terran Battlecruiser": (8,)}
# 제 무기가 없고 낳은 것이 때리는 유닛 -> (그것, 사거리, 쏘는 간격, 한 번에 몇, 담는 수를 늘리는 업그레이드)
AMMO = {"Protoss Reaver": ("Protoss Scarab", 256, 60, 1, 36), "Warbringer (Reaver)": ("Protoss Scarab", 256, 60, 1, None),
        "Protoss Carrier": ("Protoss Interceptor", 256, 37, 6, 43), "Gantrithor (Carrier)": ("Protoss Interceptor", 256, 37, 6, None)}
HIDDEN = {"Protoss Dark Templar", "Protoss Dark Templar (Hero)", "Zeratul (Dark Templar)", "Protoss Observer"}       # 늘 숨어 있다
BURIED = {"Zerg Lurker"}       # 땅에 묻혀 쏜다


def casts(spec: dict) -> tuple[int, ...]:
    """그 단계에서 쓰는 마법. spells 를 적으면 그것만 연다."""
    if "spells" in spec:
        return tuple(NUMBER[n] for n in spec["spells"])
    return CASTERS.get(spec["unit"], ((), None))[0]


def gifts(spec: dict) -> list[int]:
    """처음부터 붙여 두는 업그레이드: 마나 통, 스캐럽과 인터셉터를 담는 수."""
    found = CASTERS.get(spec["unit"], (0, None))[1], AMMO.get(spec["unit"], (0,) * 4 + (None,))[4]
    return [up for up in found if up is not None]


def vague(cls_bodies: list[dict]) -> bool:
    """모의가 못 재는 직업인가. 마법, 낳은 것이 때리는 유닛, 늘 숨거나 묻히는 유닛을 거치면 그렇다."""
    return any(casts(s) or s["unit"] in AMMO or s["unit"] in HIDDEN | BURIED for s in cls_bodies)


def drip(cls: dict, node: dict) -> float:
    """그 단계에 1초마다 저절로 오르는 경험치."""
    old = cls.get("support", {})
    return node["spec"].get("xp", old.get("xp", 0) if node["level"] + 1 in old.get("stages", []) else 0)


def mana(design: dict, opened) -> dict[int, int]:
    """여는 마법의 마나값. 설계의 mana 에 적은 것이 먼저다."""
    return {t: design.get("mana", {}).get(MAGIC[t][0], MAGIC[t][1]) for t in sorted(opened) if t in MAGIC}


def shape(design: dict) -> list[str]:
    bad, table = [], design.get("mana", {})
    if not isinstance(table, dict) or set(table) - set(NUMBER) or not all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 250 for v in table.values()):
        bad.append(f"mana: {{마법 이름: 마나값 0~250}} 으로 적으세요. 이름은 {', '.join(NUMBER)} 입니다")
    for c in design["classes"]:
        for spec in [s for row in c["stages"] for s in (row if isinstance(row, list) else [row])]:
            can = CASTERS.get(spec.get("unit"), ((),))[0] + MORE.get(spec.get("unit"), ())
            more = set(spec.get("spells", [])) - {MAGIC[t][0] for t in can}
            if more:
                bad.append(f"직업 {c['id']}: {spec.get('unit')} 는 {', '.join(sorted(more))} 을 못 씁니다. 쓸 수 있는 것: {', '.join(MAGIC[t][0] for t in can) or '없음'}")
            ride = spec.get("ride")
            if ride is not None and (not isinstance(ride, dict) or not {"unit", "hp", "armor"} <= set(ride)):
                bad.append(f"직업 {c['id']}: ride(함께 받는 수송선)는 unit, hp, armor 를 적습니다")
            if not isinstance(spec.get("xp", 0), (int, float)) or spec.get("xp", 0) < 0:
                bad.append(f"직업 {c['id']}: xp 는 1초에 저절로 오르는 경험치입니다")
    return bad


def rides(design: dict, bodies) -> list[tuple[str, dict]]:
    return [(f"rides {c['id']}", s["ride"]) for c in design["classes"] for s in bodies(c) if "ride" in s]
