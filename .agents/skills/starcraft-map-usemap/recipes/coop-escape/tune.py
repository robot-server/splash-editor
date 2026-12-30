"""선택 항목 eud_islands: 섬마다 적의 사거리와 공격 간격을 바꾼다. EUD 를 쓰므로 사용자가 원할 때만 켠다.

무기 표(weapons.dat)는 무기마다 하나라, 바꾸면 같은 무기를 쓰는 유닛이 모두 함께 바뀐다. 이 놀이는 모두가 늘
같은 섬에 있으므로 섬에 들어갈 때 그 섬의 값을 적고, 다음 섬에 들어갈 때 원래 값을 되돌린다.
같은 섬에 그 무기를 쓰는 다른 유닛이 있으면 거절한다.
"""
from __future__ import annotations

import json
import os
import re

import missions

NAME, EPD = "eud_islands", 0x0058A364
COOLDOWN = 0x00656FB8         # weapons.dat 공격 간격(프레임). 무기마다 한 바이트
RANGE = 0x00657470            # weapons.dat 최대 사거리(픽셀). 무기마다 네 바이트
SEEK = 0x00662DB8             # units.dat 스스로 적을 찾는 거리(타일). 유닛마다 한 바이트
NO_GUN, NO_SUBUNIT = 130, 228
# 바꿀 수 있는 적: 과제 → (역할, 사람을 맞히는 무기). 나머지 과제에서 안 되는 까닭은 WHY_NOT
ROLE = {"raid": ("gun", "air"), "minelay": ("foe", "ground"), "towers": ("guard", "ground"), "brood": ("foe", "ground")}
MELEE = "근접 무기는 쏘는 유닛 자리에서 맞는 것을 가려서, 사거리를 늘려도 안 맞거나 안 닿았는데 맞는 것처럼 보입니다"
WHY_NOT = {"barrage": "포는 스캐럽이 때려서 포의 무기가 없습니다", "bait": "가시의 길이와 박자에 맞춰 알을 놓아서, 바꾸면 알이 안 깨집니다",
           "bomber": "부딪쳐 터지는 적이라 사거리와 간격이 없습니다", "ace": "부딪쳐 터지는 적이라 사거리와 간격이 없습니다",
           "storm": "공격하지 않는 적입니다", "chase": "다 같이 붙기만 하면 깨지는 섬이라 무엇을 바꿔도 요령이 그대로입니다", "kite": MELEE, "unseen": MELEE, "recall": MELEE}
HIDDEN = ("Fenix (Dragoon)",)                # 표에 없는 사거리를 게임이 따로 더한다(OpenBW 의 weapon_max_range)
SHORT, STRETCH = 64, 96                      # 사거리의 바닥과, 원래 값에서 바꿀 수 있는 폭(픽셀)
SLOW, FAST = (1.3, 2.5), (.6, .8)            # 늘린 적은 이만큼 느리게, 줄인 적은 이만큼 빠르게
STYLES = {"far": "멀리서 천천히", "near": "가까이서 빨리"}

with open(os.path.join(os.path.dirname(os.path.realpath(__file__)), "data", "units.json"), encoding="utf-8") as _f:
    AIR_PAUSE = json.load(_f)["air_cooldown"]


def option(d: dict) -> dict | None:
    return (d.get("options") or {}).get(NAME)


def arms(name: str, stats: dict) -> dict[str, int]:
    """그 유닛이 쏘는 무기의 번호. 골리앗과 탱크는 포탑의 무기다."""
    row, out = stats[name], {}
    turret = next((r for r in stats.values() if r["id"] == row["subunit1"] != NO_SUBUNIT), {})
    for k in ("ground", "air"):
        gun = next((r[k + "_weapon"] for r in (row, turret) if r.get(k + "_weapon", NO_GUN) != NO_GUN), None)
        if gun is not None:
            out[k] = gun
    return out


def seek(row: dict, ranges) -> int:
    """스스로 적을 찾는 거리. 게임도 시작할 때 사거리를 보고 이렇게 한 번 정한다(OpenBW 의 set_acquisition_ranges)."""
    return max([row["target_range"], *(r // 32 for r in ranges)])


def target(d: dict, m: dict, stats: dict) -> dict | None:
    """섬 하나에서 바꿀 무기. range(픽셀), cooldown(프레임), seek(타일) 은 (원래 값, 새 값) 이다. 안 바꾸는 섬이면 None."""
    want = (option(d) or {"islands": {}})["islands"].get(m["id"])
    if not want or m["kind"] not in ROLE:
        return None
    role, side = ROLE[m["kind"]]
    unit = m["units"][role]
    row, guns = stats[unit], arms(unit, stats)
    if side not in guns:
        return None
    pause = AIR_PAUSE.get(unit, row["ground_cooldown"]) if side == "air" else row["ground_cooldown"]
    new, sides = int(want["range"] * 32), [k for k, w in guns.items() if w == guns[side]]
    return {"unit": unit, "id": row["id"], "weapon": guns[side], "sides": sides, "range": (row[side + "_range"], new), "cooldown": (pause, want["cooldown"]),
            "seek": (seek(row, [row[k + "_range"] for k in guns]), seek(row, [new if k in sides else row[k + "_range"] for k in guns]))}


def style(t: dict) -> str:
    """far 는 사거리가 늘고 느려진 적, near 는 사거리가 줄고 빨라진 적. 어느 쪽도 아니면 빈 글."""
    (r0, r1), (c0, c1) = t["range"], t["cooldown"]
    if r1 - r0 >= 32 and SLOW[0] * c0 <= c1 <= SLOW[1] * c0:
        return "far"
    return "near" if r0 - r1 >= 32 and FAST[0] * c0 <= c1 <= FAST[1] * c0 else ""


# --- 트리거 ---

def cell(address: int, value: int, size: int) -> tuple[int, int, int]:
    """(EPD, 값, 마스크). 한 주소에 네 유닛의 값이 들어 있으면 그 하나만 고른다."""
    shift = address % 4 * 8
    return (address - address % 4 - EPD) // 4, value << shift, ((1 << size * 8) - 1) << shift


def cells(t: dict, new: int) -> list[tuple[int, int, int]]:
    """new 가 0 이면 원래 값, 1 이면 이 섬의 값"""
    return [cell(COOLDOWN + t["weapon"], t["cooldown"][new], 1), cell(RANGE + 4 * t["weapon"], t["range"][new], 4), cell(SEEK + t["id"], t["seek"][new], 1)]


def memory(d: dict, stats: dict) -> list[list[tuple[int, int, int]]]:
    """섬마다 들어갈 때 적을 칸. 첫 섬에서는 바꿀 칸을 모두 적고, 그 뒤로는 값이 달라지는 칸만 적는다."""
    tuned = [target(d, m, stats) for m in d["missions"]] if option(d) else []
    base = {(epd, mask): v for t in tuned if t for epd, v, mask in cells(t, 0)}
    now, out = {}, []
    for t in tuned:
        want = {**base, **{(epd, mask): v for epd, v, mask in (cells(t, 1) if t else [])}}
        out.append([(epd, v, mask) for (epd, mask), v in want.items() if now.get((epd, mask)) != v])
        now = want
    return out or [[] for _ in d["missions"]]


def write(rows) -> list[str]:
    return [f"Set Memory Masked({epd}, Set To, {value}, {mask})" for epd, value, mask in rows]


def read(text: str) -> list[tuple[int, int, int]]:
    """저장한 맵의 트리거 글에서 적는 칸을 찾는다. 다른 꼴의 메모리 조건이나 동작이 있으면 그것도 센다."""
    rows = [tuple(int(v, 0) for v in row) for row in re.findall(r"Set Memory Masked\((\w+), Set To, (\w+), (\w+)\)", text)]
    return rows + [(0, 0, 0)] * (len(re.findall(r"\bMemory\b", text)) - len(rows))


# --- 글 ---

def words(d: dict, m: dict) -> dict:
    """켠 섬의 글. 요령이 달라지므로 섬의 tip, lost 대신 나온다."""
    return {k: v for k, v in (option(d) or {"islands": {}})["islands"].get(m["id"], {}).items() if k in ("tip", "lost")}


def notice(d: dict, stats: dict) -> str:
    """만들 때 EUD 를 쓴다고 알리는 글"""
    out = [f"이 맵은 EUD 를 씁니다({NAME}). 섬에 들어갈 때 무기의 사거리와 공격 간격, 적이 표적을 찾는 거리를 바꿉니다. 게임 판본을 탑니다."]
    for m in d["missions"]:
        t = target(d, m, stats)
        if t:
            (r0, r1), (c0, c1) = t["range"], t["cooldown"]
            out.append(f"  {m['id']:<10} {t['unit']}: 사거리 {r0 / 32:g} → {r1 / 32:g}타일, 공격 간격 {c0} → {c1}프레임 ({STYLES[style(t)]})")
    return "\n".join(out)


# --- 검사 ---

def judge(d: dict, stats: dict, extra: str = "", objects: dict | None = None) -> list[str]:
    """켤 수 없는 값과 겹치는 무기. extra 와 objects 는 얹은 트리거와 유닛이다. 언제 나올지 몰라 모든 섬에 있는 것으로 본다."""
    more = option(d)
    if not more:
        return []
    bad, where, styles = [], f"options.{NAME}", set()
    if "EUD" not in more["description"]:
        bad.append(f"{where}.description: 맵 설명에 EUD 를 쓴다고 적으세요. 받는 사람이 알아야 합니다")
    if not more["objectives"].strip():
        bad.append(f"{where}.objectives: 비었습니다. 섬마다 적이 다르게 쏜다고 알려 주세요")
    known = {m["id"]: m for m in d["missions"]}
    guests = set(re.findall(r'Create Unit(?: with Properties)?\("[^"]+", "([^"]+)"', extra)) | {u["unit"] for u in (objects or {}).get("units", [])}
    for name, want in more["islands"].items():
        spot, m = f"{where}.islands.{name}", known.get(name)
        if not m:
            bad.append(f"{spot}: 없는 섬입니다. 섬의 id: {', '.join(known)}")
            continue
        for k, most in (("tip", 90), ("lost", 60)):
            if k in want and not 0 < len(want[k].strip()) <= most:
                bad.append(f"{spot}.{k}: 비었거나 {most}자를 넘습니다({len(want[k])}자). 싸우면서 읽을 글이라 짧아야 합니다")
        if m["kind"] not in ROLE:
            can = [i for i, x in known.items() if x["kind"] in ROLE]
            bad.append(f"{spot}: {m['kind']} 섬은 바꿀 수 없습니다. {WHY_NOT[m['kind']]}. 바꿀 수 있는 섬: {', '.join(can) or '없습니다'}")
            continue
        unit = m["units"].get(ROLE[m["kind"]][0])
        if unit not in stats:
            continue                         # 없는 유닛은 구성 검사가 알린다
        t = target(d, m, stats)
        if unit in HIDDEN or stats[unit]["subunit1"] != NO_SUBUNIT or not t:
            why = "표에 없는 사거리를 게임이 따로 더해서" if unit in HIDDEN else "여기서 사람을 쏘는 무기가 없어서" if not t else "포탑이 따로 쏴서"
            bad.append(f"{spot}: {unit} 은 {why} 바꿀 수 없습니다. missions[{name}].units 를 바꾸거나 이 섬을 빼세요")
            continue
        bad += values(spot, t, stats[unit]) + shared(spot, d, m, t, stats, guests)
        styles.add(style(t))
    if len(more["islands"]) < 2:
        bad.append(f"{where}.islands: 두 곳 이상 적으세요. 한 곳만 다르면 그 섬이 고장 난 것으로 보입니다")
    elif not bad and len(styles) < 2:
        bad.append(f"{where}.islands: 모두 '{STYLES[styles.pop()]}' 쏘는 적입니다. 섬마다 다른 요령이 필요하게 사거리를 늘린 섬과 줄인 섬을 함께 두세요")
    return bad


def values(spot: str, t: dict, row: dict) -> list[str]:
    (r0, r1), (c0, c1), bad = t["range"], t["cooldown"], []
    low, high = max(SHORT, r0 - STRETCH), min(r0 + STRETCH, row["sight"] * 32)
    if not low <= r1 <= high:
        bad.append(f"{spot}.range: {r1 / 32:g}. {t['unit']} 은 {low / 32:g}~{high / 32:g} 타일입니다. 시야보다 멀리는 못 쏘고, 너무 짧으면 붙어 다니는 적이 됩니다")
    if not style(t):
        bad.append(f"{spot}: {t['unit']} 의 원래 값은 {r0 / 32:g}타일, {c0}프레임입니다. 둘 다 세지거나 하나만 바꾸면 요령은 그대로이고 난이도만 달라집니다. "
                   f"사거리를 1타일 넘게 늘리고 간격을 {SLOW[0] * c0:.0f}~{SLOW[1] * c0:.0f} 으로 늘리거나, 사거리를 1타일 넘게 줄이고 간격을 {FAST[0] * c0:.0f}~{FAST[1] * c0:.0f} 으로 줄이세요")
    return bad


def shared(spot: str, d: dict, m: dict, t: dict, stats: dict, guests: set) -> list[str]:
    """표는 무기마다 하나다. 그 섬에서 같은 무기를 쓰는 다른 유닛이 있으면 함께 바뀐다."""
    ours = {*missions.ours(m), *missions.makes(m), *d["room"]["units"].values()}
    here, bad = ours | set(m["units"].values()) | {r["unit"] for r in m.get("relief", [])} | guests, []
    for unit in sorted(here - {t["unit"]}):
        if unit in stats and t["weapon"] in arms(unit, stats).values():
            side = "사람이 쓰는" if unit in ours else "얹은" if unit in guests else "같이 나오는"
            bad.append(f"{spot}: {side} {unit} 이 {t['unit']} 과 같은 무기를 써서 함께 바뀝니다. missions[{m['id']}] 에서 하나를 다른 유닛으로 바꾸거나 이 섬을 빼세요")
    if t["unit"] in ours:
        bad.append(f"{spot}: 사람도 {t['unit']} 을 써서 함께 바뀝니다. 적을 다른 유닛으로 바꾸거나 이 섬을 빼세요")
    for o in d["missions"]:                  # 방공 건물은 처음부터 서 있어 다른 섬에 있을 때도 살아 있다
        if o is not m and o["kind"] == m["kind"] == "raid" and o["units"].get("gun") == t["unit"]:
            bad.append(f"{spot}: {o['id']} 섬에 미리 서 있는 {t['unit']} 도 함께 바뀌어 이 섬까지 쏠 수 있습니다. 한쪽 gun 을 다른 건물로 바꾸세요")
    return bad
