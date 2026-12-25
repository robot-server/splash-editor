"""단계가 깰 수 있는 구성인지 숫자로 따진다.

게임을 돌리는 것이 아니라 근사다. 한 대가 벽만 있는 네모 안에서 쏘고 빠지는 단순한
규칙으로 움직인다고 놓고, 적은 똑바로 쫓아온다고 본다. 기둥·시야·투사체 비행·저그
체력 회복은 넣지 않았다. 능력치는 설치본(units.dat·weapons.dat)에서 읽는다.
"""
from __future__ import annotations

import math
import multiprocessing
import os
import random

# 걷기 동작이 iscript 로 정해지는 유닛은 units.dat 에 속도가 없다(값 1). 그런 유닛은
# "오버로드의 몇 배" 라는 비공식 측정표(staredit.net/209894, 가속 포함 열)를 설치본의
# 오버로드 속도에 곱한다. 설치본에 값이 있는 벌처·드론과 맞춰 보면 차이가 1% 안쪽이다.
# 열쇠는 flingy 번호라 같은 몸을 쓰는 영웅도 함께 잡힌다.
SPEED_X = {78: 4.84, 73: 4.84, 74: 4.84, 77: 4.84, 75: 5.50, 15: 6.37, 8: 4.32,
           14: 6.37, 1: 7.12, 2: 7.12, 49: 4.65, 40: 6.05}
OVERLORD = "42"
MULT = {1: (.5, .75, 1.), 2: (1., .5, .25), 3: (1., 1., 1.), 4: (1., 1., 1.)}
RADIUS = {0: 14, 1: 9, 2: 14, 3: 18}   # 덩치별 대략의 반지름(픽셀)
VULTURE_FLINGY, THRUSTER = 88, 1.5


def name_is_cloaked(name: str) -> bool:
    """units.dat 의 깃발에 기대지 않고 이름으로도 거른다 (다크 템플러 계열)."""
    return "Dark Templar" in name and "Archon" not in name


def weapon(stats: dict, unit_id: int) -> dict | None:
    """지상 무기가 든 항목. 골리앗처럼 무기가 포탑에 있으면 포탑을 준다."""
    row = stats[str(unit_id)]
    if row["ground_weapon"] != 130:
        return row
    sub = stats.get(str(row["subunit1"]))
    return sub if sub and sub["ground_weapon"] != 130 else None


def fighter(stats: dict, unit_id: int, custom: dict | None = None,
            weapon_up: int = 0, armor_up: int = 0, thrusters: bool = False) -> dict:
    row, gun = stats[str(unit_id)], weapon(stats, unit_id)
    custom = custom or {}
    if row["speed"] > 1:
        speed = row["speed"] / 256
    elif row["flingy"] in SPEED_X:
        speed = SPEED_X[row["flingy"]] * stats[OVERLORD]["speed"] / 256
    else:
        speed = None
    if speed and thrusters and row["flingy"] == VULTURE_FLINGY:
        speed *= THRUSTER
    return {"name": row["name"], "speed": speed, "r": RADIUS[row["size"]],
            "size": max(row["size"], 1), "hp": custom.get("hp", row["hp"]),
            "sh": custom.get("shields", row["shields"]),
            "armor": custom.get("armor", row["armor"]) + armor_up,
            "dmg": gun["ground_damage"] + gun["ground_bonus"] * weapon_up,
            "type": gun["ground_dmg_type"], "hits": max(gun["ground_hits"], 1),
            "range": gun["ground_range"], "cd": gun["ground_cooldown"],
            "suicide": row["name"] == "Infested Terran"}


def damage(attacker: dict, target: dict) -> float:
    """체력에 드는 한 발. (피해 − 방어) × 형태 배율, 바닥은 0.5."""
    one = (attacker["dmg"] - target["armor"]) * MULT[attacker["type"]][target["size"] - 1]
    return max(.5, one)


def hit(attacker: dict, target: dict) -> None:
    for _ in range(attacker["hits"]):
        raw = attacker["dmg"]
        soak = min(target["sh"], raw)          # 실드에는 배율도 방어력도 안 걸린다
        target["sh"] -= soak
        if raw > soak:
            target["hp"] -= max(.5, damage(attacker, target) * (raw - soak) / raw)


def shots_to_kill(attacker: dict, target: dict) -> int:
    t, n = dict(target), 0
    while t["hp"] > 0:
        hit(attacker, t)
        n += 1
    return n


def duel(me: dict, foes: list[tuple[dict, tuple[float, float]]], box, start,
         pause: int, seed: int, limit: int = 24 * 60 * 8) -> tuple[bool, float, int]:
    """이겼는가, 남은 체력, 걸린 프레임. pause 는 한 번 쏠 때 멈춰 있는 프레임."""
    rng = random.Random(seed)
    x0, y0, x1, y1 = box
    me = dict(me, x=start[0], y=start[1])
    foes = [dict(f, x=x + rng.uniform(-90, 90), y=y + rng.uniform(-70, 70), wait=0)
            for f, (x, y) in foes]
    ready = still = 0
    for frame in range(limit):
        gap = lambda f, x=None, y=None: math.hypot(
            f["x"] - (me["x"] if x is None else x),
            f["y"] - (me["y"] if y is None else y)) - f["r"] - me["r"]
        near = min(foes, key=gap)
        if still > 0:
            still -= 1
        elif frame >= ready and gap(near) <= me["range"]:
            hit(me, near)
            foes = [f for f in foes if f["hp"] > 0]
            if not foes:
                return True, me["hp"], frame
            ready, still = frame + me["cd"], pause
        else:
            # 적이 멀면 다가가고, 아니면 앞으로 12프레임 뒤가 가장 안전한 쪽으로 뺀다.
            keep = max((f["range"] for f in foes), default=0)
            if gap(near) > me["range"] - 4 and frame + 6 >= ready:
                a = math.atan2(near["y"] - me["y"], near["x"] - me["x"])
            else:
                best, a = None, 0.
                for k in range(24):
                    t = k * math.pi / 12
                    score = 0.
                    for look in (12, 40):
                        px = me["x"] + math.cos(t) * me["speed"] * look
                        py = me["y"] + math.sin(t) * me["speed"] * look
                        out = max(x0 - px, px - x1, y0 - py, py - y1, 0)
                        px, py = min(max(px, x0), x1), min(max(py, y0), y1)
                        close = min(gap(f, px, py) - f["speed"] * look * .6 for f in foes)
                        # 사거리 밖으로 너무 달아나면 다시 돌아오느라 못 쏜다.
                        score += min(close, me["range"] + 60) - out * 1.5
                    if best is None or score > best:
                        best, a = score, t
            me["x"] = min(max(me["x"] + math.cos(a) * me["speed"], x0), x1)
            me["y"] = min(max(me["y"] + math.sin(a) * me["speed"], y0), y1)
        for f in foes:
            if f["wait"] > 0:
                f["wait"] -= 1
            d = gap(f)
            if d <= f["range"]:
                if f["wait"] <= 0:
                    hit(f, me)
                    f["wait"] = f["cd"]
                    if f["suicide"]:
                        f["hp"] = 0
            elif f["wait"] <= max(0, f["cd"] - 8):   # 쏘고 나서 잠깐 멈췄다 쫓는다
                dist = math.hypot(me["x"] - f["x"], me["y"] - f["y"]) or 1
                f["x"] += (me["x"] - f["x"]) / dist * f["speed"]
                f["y"] += (me["y"] - f["y"]) / dist * f["speed"]
        for i, f in enumerate(foes):               # 서로 겹치지 않게 민다
            for g in foes[i + 1:]:
                dx, dy = f["x"] - g["x"], f["y"] - g["y"]
                d = math.hypot(dx, dy) or 1
                over = f["r"] + g["r"] - d
                if over > 0:
                    f["x"] += dx / d * over / 2; f["y"] += dy / d * over / 2
                    g["x"] -= dx / d * over / 2; g["y"] -= dy / d * over / 2
        foes = [f for f in foes if f["hp"] > 0]
        if me["hp"] <= 0:
            return False, 0., frame
        if not foes:
            return True, me["hp"], frame
    return False, me["hp"], limit


def _stage_row(job) -> dict:
    stats, course, ids, box, start, spots, n, seeds, pauses = job
    roles, stage = course["roles"], course["stages"][n]
    row = {"stage": n + 1, "id": stage["id"]}
    # 단계마다 강화 하나 값을 받는다. 속도 강화가 있으면 그것부터 산다고 본다.
    fast = n > 0 and stats[str(ids["player"])]["flingy"] == VULTURE_FLINGY
    for label, up, quick in (("none", 0, False),
                             ("weapon", min(n - fast, course["upgrade_max"]), fast)):
        me = fighter(stats, ids["player"], roles["player"]["stats"], up, 0, quick)
        foes = []
        for foe in stage["foes"]:
            f = fighter(stats, ids[foe["role"]], roles[foe["role"]]["stats"])
            foes += [(f, spots[foe["at"]])] * foe["count"]
        unknown = {f["name"] for f in [me] + [f for f, _ in foes] if f["speed"] is None}
        if unknown:
            row["unknown"] = sorted(unknown)
            break
        row["shots_" + label] = sum(shots_to_kill(me, f) for f, _ in foes)
        for pause in pauses:
            runs = [duel(me, foes, box, start, pause, s) for s in range(seeds)]
            wins = [r for r in runs if r[0]]
            row[f"{label}_{pause}"] = (
                len(wins), seeds,
                round(sum(r[1] for r in wins) / len(wins)) if wins else 0,
                round(sum(r[2] for r in wins) / len(wins) / 23.8) if wins else 0)
    return row


def report(stats: dict, course: dict, ids: dict, box, start, spots,
           seeds: int = 20, pauses=(4, 8, 12)) -> list[dict]:
    """단계마다 한 사람 몫을 놓고 겨룬다. 강화는 "안 함" 과 "속도 먼저, 나머지는 공격" 을 본다.

    단계끼리 이어지는 것이 없어 프로세스 몇 개로 나눠 돌린다.
    """
    jobs = [(stats, course, ids, box, start, spots, n, seeds, pauses)
            for n in range(len(course["stages"]))]
    with multiprocessing.get_context("spawn").Pool(min(4, os.cpu_count() or 1)) as pool:
        return pool.map(_stage_row, jobs, chunksize=1)


def table(rows: list[dict]) -> str:
    lines = ["단계 | 맞혀야 할 수(강화 없음→속도·공격) | 승 (멈춤 4·8·12프레임) 강화 없음 | 속도·공격 | "
             "남은 체력 | 걸린 초"]
    for r in rows:
        if "unknown" in r:
            lines.append(f"{r['stage']} {r['id']} | 속도를 모르는 유닛이 있어 셈하지 못함: "
                         + ", ".join(r["unknown"]))
            continue
        cells = lambda label: "·".join(f"{r[k][0]}/{r[k][1]}" for k in r
                                       if k.startswith(label + "_"))
        mid = r["weapon_8"]
        lines.append(f"{r['stage']} {r['id']} | {r['shots_none']}→{r['shots_weapon']} | "
                     f"{cells('none')} | {cells('weapon')} | {mid[2]} | {mid[3]}")
    return "\n".join(lines)


def too_hard(rows: list[dict]) -> list[str]:
    """속도와 공격을 올리고 보통 솜씨(멈춤 8프레임)로 절반도 못 이기는 단계."""
    return [f"{r['stage']} {r['id']}" for r in rows
            if "unknown" not in r and r["weapon_8"][0] * 2 < r["weapon_8"][1]]
