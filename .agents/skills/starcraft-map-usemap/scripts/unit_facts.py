#!/usr/bin/env python3
"""유닛의 사실을 한 곳에서 준다. 레시피마다 속도 표와 쓸 수 있는 유닛 목록을 따로 들지 않게 한다.

능력치는 설치본(units.dat, weapons.dat)에서 읽는다. 거기 없는 것은 걷는 속도뿐이라 WALK 에 적었다.
게임이 막는 것(limits)과 미리 챙길 것(needs)을 나눈다. limits 에 없는 유닛은 써도 된다.
모의가 힘을 잘 못 재는 유닛(rough)은 거절할 까닭이 아니다. 알려 주고 게임에서 본다.

  python3 unit_facts.py                     모든 유닛을 한 줄씩
  python3 unit_facts.py 'Zerg Lurker' ...   그 유닛만 자세히
"""
from __future__ import annotations

import functools
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scmap

NONE, NO_GUN = 228, 130

# 걷는 그림이 속도를 정하는 몸(flingy 번호)의 속도, 픽셀/프레임. units.dat 에는 값이 없다.
# 널리 알려진 실측값이고 레시피들이 따로 적어 둔 값과도 맞다. 동물(크리터)과 라바는 어림값이다.
WALK = {78: 4.0, 73: 4.0, 74: 4.0, 77: 4.0, 189: 4.0, 71: 4.0, 75: 4.57, 82: 4.0, 9: 4.0, 4: 4.0, 49: 4.0, 15: 5.49, 8: 3.66,
        14: 5.12, 1: 6.0, 2: 5.82, 186: 5.82, 40: 5.0, 47: 1.78, 188: 4.92, 46: 4.92, 10: 0.5,
        115: 2.0, 116: 2.0, 198: 2.0, 114: 2.0, 200: 2.0, 199: 2.0}
# 속업이 있는 유닛과 업그레이드 번호 (OpenBW update_unit_speed_upgrades)
FASTER = {"Terran Vulture": 17, "Jim Raynor (Vulture)": 17, "Zerg Overlord": 26, "Zerg Zergling": 27, "Zerg Hydralisk": 29,
          "Protoss Zealot": 34, "Protoss Scout": 42, "Protoss Shuttle": 37, "Protoss Observer": 39, "Zerg Ultralisk": 53}
# 속업을 타고난 영웅. 러커도 타고나지만 WALK 의 값에 이미 들어 있다
BORN_FAST = {"Hunter Killer (Hydralisk)", "Yggdrasill (Overlord)", "Fenix (Zealot)", "Mojo (Scout)", "Artanis (Scout)"}
SCOUTS = {"Protoss Scout", "Mojo (Scout)", "Artanis (Scout)"}
# 탄을 채워야 때리는 유닛: 탄이 되는 유닛
AMMO = {"Protoss Carrier": "Protoss Interceptor", "Gantrithor (Carrier)": "Protoss Interceptor",
        "Protoss Reaver": "Protoss Scarab", "Warbringer (Reaver)": "Protoss Scarab"}
# 하늘만 쏘거나 땅과 간격이 다른 무기의 공격 사이(프레임). unit-stats 는 땅 무기의 간격만 낸다
AIR_COOLDOWN = {"Terran Valkyrie": 64, "Protoss Corsair": 8, "Raszagal (Corsair)": 8, "Zerg Devourer": 100, "Zerg Spore Colony": 15,
                "Terran Missile Turret": 15}
DIES = {"Infested Terran", "Zerg Scourge", "Spider Mine"}
STRAY = ("Critter",)                       # 시키지 않아도 돌아다니는 유닛


@functools.lru_cache(maxsize=1)
def table() -> dict[str, dict]:
    """이름 -> 설치본의 줄. 번호는 id."""
    run = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"],
                         capture_output=True, check=True, stdin=subprocess.DEVNULL)
    return {row["name"]: dict(row, id=int(n)) for n, row in json.loads(run.stdout).items()}


@functools.lru_cache(maxsize=1)
def _ids() -> dict[int, str]:
    return {row["id"]: name for name, row in table().items()}


def building(name: str) -> bool:
    return bool(table()[name]["flags"] & 1)


def pace(name: str, upgraded: bool = False) -> float | None:
    """속도(픽셀/프레임). Fastest 는 1초에 23.81프레임이다. 안 움직이면 0, 모르면 None."""
    row = table()[name]
    if building(name) or "Turret" in name or name.endswith("(Siege Mode)"):
        return 0.0
    speed = WALK.get(row["flingy"]) if row["move_control"] == 2 else row["speed"] / 256
    if speed is None:
        return None
    if name in BORN_FAST or upgraded and name in FASTER:
        speed = 6.67 if name in SCOUTS else max(speed * 1.5, 3.33)
    return round(speed, 2)


def gun(name: str, kind: str = "ground") -> dict | None:
    """땅(ground)이나 하늘(air)에 쏘는 무기. 포탑, 인터셉터, 스캐럽에 든 무기도 찾아 준다.

    owner 는 무기가 적힌 유닛이다. 맵에서 피해를 바꿀 때는 그 유닛의 값을 바꾼다.
    """
    row, rows = table()[name], [name]
    if row["subunit1"] != NONE:
        rows.append(_ids()[row["subunit1"]])
    if name in AMMO:
        rows.append(AMMO[name])
    for owner in rows:
        r = table()[owner]
        if r[f"{kind}_weapon"] < NO_GUN and r[f"{kind}_damage"]:
            far = row["target_range"] * 32 if name in AMMO else r[f"{kind}_range"]
            every = {"Protoss Interceptor": 40, "Protoss Scarab": 60}.get(owner) or kind == "air" and AIR_COOLDOWN.get(owner) or r["ground_cooldown"] or 22
            return {"owner": owner, "weapon": r[f"{kind}_weapon"], "damage": r[f"{kind}_damage"], "bonus": r[f"{kind}_bonus"],
                    "hits": max(1, r[f"{kind}_hits"] or 1), "range": far, "cooldown": every,
                    "type": r[f"{kind}_dmg_type"], "splash": r["splash_outer"]}
    return None


def limits(name: str, by: str = "create") -> list[str]:
    """게임이 막는 까닭. 비어 있으면 써도 된다. by: create(트리거로 만듦) 또는 placed(미리 놓음)."""
    row = table().get(name)
    if row is None:
        return ["모르는 유닛입니다. python3 unit_facts.py 로 이름을 보세요"]
    out = []
    if name in scmap.CRASHING_UNITS or "Turret" in name and name != "Terran Missile Turret":
        out.append("놓으면 게임이 튕기거나 포탑만 있는 더미입니다")
    if by == "create" and not row["staredit_avail"] & 2:
        out.append("트리거로 만들 수 없습니다. 맵에 미리 놓은 것만 됩니다")
    return out


def needs(name: str) -> list[str]:
    """쓸 때 맵이 챙겨야 하는 것. 챙기면 쓸 수 있으니 거절할 까닭이 아니다."""
    row, out = table()[name], []
    if name in AMMO:
        out.append("탄을 채워야 때립니다: Modify Unit Hanger Count")
    if name == "Zerg Lurker":
        out.append("땅에 묻혀야 때립니다. 컴퓨터 것은 스스로 묻는지 보고, 상대에게 탐지 수단을 주세요")
    if row["permanent_cloak"]:
        out.append("늘 숨어 있습니다. 상대에게 탐지 수단을 주세요")
    if name in DIES:
        out.append("때리면 죽습니다")
    if name == "Zerg Broodling":
        out.append("나온 지 75초쯤(1800프레임) 지나면 저절로 죽습니다")
    if any(w in name for w in STRAY):
        out.append("저 혼자 돌아다닙니다. 비콘에 올려 고르는 유닛으로는 못 씁니다")
    if building(name) and row["flags"] & 0x80000:
        out.append("같은 주인의 파일런이 가까이 있어야 켜집니다")
    if building(name) and row["flags"] & 0x20000:
        out.append("크립 위라야 섭니다")
    if building(name) and not row["staredit_avail"] & 2:
        out.append("미리 놓으세요")
    return out


def rough(name: str) -> str | None:
    """모의가 힘을 잘 못 재는 까닭. 거절하지 말고 알려 준다."""
    row = table()[name]
    if name in AMMO:
        return "탄을 쏩니다"
    if name in DIES:
        return "때리면 죽습니다"
    if name == "Zerg Lurker":
        return "땅에 묻혀 쏩니다"
    if row["spellcaster"] and not (gun(name) or gun(name, "air")):
        return "마법으로 싸웁니다"
    return None


def facts(name: str) -> dict:
    """한 유닛의 모든 것. table() 의 줄에 pace, fast, ground, air, limits, needs, rough 를 더한다."""
    return {**table()[name], "building": building(name), "pace": pace(name), "fast": pace(name, True), "ground": gun(name), "air": gun(name, "air"),
            "limits": limits(name), "needs": needs(name), "rough": rough(name)}


def main() -> None:
    names = sys.argv[1:]
    for name in names:
        if name not in table():
            sys.exit(f"모르는 유닛입니다: {name}")
        f = facts(name)
        print(name, json.dumps({k: f[k] for k in ("id", "hp", "shields", "armor", "size", "body", "flyer", "pace", "fast", "ground", "air", "limits", "needs", "rough")},
                               ensure_ascii=False, indent=1))
    for name, row in table().items() if not names else ():
        arms = "/".join(f"{k} {g['damage']}x{g['hits']} 사거리 {g['range'] // 32}" for k, g in (("땅", gun(name)), ("하늘", gun(name, "air"))) if g)
        print(f"{row['id']:3d} {name:38s} 체력 {row['hp']}+{row['shields']} 속도 {pace(name)} {arms} {'; '.join(limits(name) + needs(name))}")


if __name__ == "__main__":
    main()
