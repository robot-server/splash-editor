"""단계가 깰 수 있는 구성인지, 고르는 것이 결과를 바꾸는지 숫자로 따진다.

게임을 돌리는 것이 아니라 근사다. 기둥이 없는 네모 안에서, 사람은 몇 프레임마다 한 번씩
판단해 쏘거나 빠지고, 적은 똑바로 쫓아온다고 본다. 시야·투사체 비행·저그 체력 회복·게임의
길찾기는 넣지 않았다. 능력치는 설치본(units.dat·weapons.dat)에서 읽는다.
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
THRUSTER = 1.5
# 속업이 듣는 유닛. OpenBW 의 update_unit_speed_upgrades 가 둘을 함께 다룬다.
SPEED_UNITS = {"Terran Vulture", "Jim Raynor (Vulture)"}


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
    if speed and thrusters and row["name"] in SPEED_UNITS:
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


# 솜씨: (한 번 쏠 때 멈춰 있는 프레임, 다시 판단하기까지 걸리는 프레임)
SKILLS = {"잘함": (4, 4), "보통": (8, 8), "서툶": (12, 14)}
CYCLE = 31                # 트리거가 한 바퀴 도는 프레임
NOTICE = 256              # 적이 가까운 사람을 스스로 무는 거리(픽셀)
FPS = 23.8


def heading(me: dict, foes: list[dict], box) -> float:
    """적과 벽에서 가장 멀어지는 쪽. 24방향 가운데 고른다."""
    x0, y0, x1, y1 = box
    best, angle = None, 0.
    for k in range(24):
        t = k * math.pi / 12
        cx, cy, score = math.cos(t) * me["speed"], math.sin(t) * me["speed"], 0.
        for look in (12, 40):
            px, py = me["x"] + cx * look, me["y"] + cy * look
            out = max(x0 - px, px - x1, y0 - py, py - y1, 0)
            px, py = min(max(px, x0), x1), min(max(py, y0), y1)
            close = min(math.hypot(f["x"] - px, f["y"] - py) - f["r"] - me["r"]
                        - f["speed"] * look * .6 for f in foes)
            # 사거리 밖으로 너무 달아나면 다시 돌아오느라 못 쏜다.
            score += min(close, me["range"] + 60) - out * 1.5
        if best is None or score > best:
            best, angle = score, t
    return angle


def fight(team: list[dict], foes: list, late, box, start, skill, stand: bool, seed: int,
          limit: int = int(FPS * 300)) -> tuple[bool, float, int]:
    """(이겼는가, 남은 체력의 평균 비율, 걸린 프레임).

    foes 는 (능력치, 나오는 자리) 목록, late 는 (주기 프레임, foes 꼴 목록) 이거나 None.
    stand 면 빠지지 않고 제자리에서 쏘기만 한다.
    """
    rng = random.Random(seed)
    pause, react = skill
    x0, y0, x1, y1 = box

    def spawn(group):
        return [dict(f, x=x + rng.uniform(-90, 90), y=y + rng.uniform(-70, 70), wait=0,
                     prey=rng.randrange(len(team))) for f, (x, y) in group]

    team = [dict(m, x=start[0] + 40 * i, y=start[1], full=m["hp"], ready=0, still=0, go=None,
                 think=rng.randrange(react) + 1) for i, m in enumerate(team)]
    foes = spawn(foes)
    for frame in range(limit):
        alive = [m for m in team if m["hp"] > 0]
        if late and frame and frame % late[0] == 0:
            foes += spawn(late[1])
        if frame % CYCLE == 0:
            for f in foes:
                f["prey"] = rng.randrange(len(team))
        for me in alive:
            if not foes:
                break
            if me["still"] > 0:
                me["still"] -= 1
                continue
            # 사람은 기계처럼 일정하지 않다. 흔들지 않으면 증원과 박자가 맞는 우연이 생긴다.
            think = frame >= me["think"]
            if think:
                me["think"] = frame + rng.randint(react // 2, react + react // 2)
            if think or me["go"] in ("shot", "attack"):
                near = min(foes, key=lambda f: math.hypot(f["x"] - me["x"], f["y"] - me["y"])
                           - f["r"])
                gap = math.hypot(near["x"] - me["x"], near["y"] - me["y"]) - near["r"] - me["r"]
                # 공격 명령을 내려 두면 사거리에 닿는 대로 저절로 쏜다. 늦는 것은 다시
                # 공격을 누르는 때와 달아나는 방향을 고치는 때다.
                if stand or me["go"] == "attack" or (think and me["go"] != "shot"
                                                     and frame + 4 >= me["ready"]):
                    if frame >= me["ready"] and gap <= me["range"]:
                        hit(me, near)
                        foes = [f for f in foes if f["hp"] > 0]
                        me["ready"], me["go"] = frame + me["cd"], "shot"
                        me["still"] = rng.randint(pause // 2, pause + pause // 2)
                    elif gap > me["range"] and not stand:
                        me["go"] = "attack"
                        dist = gap + near["r"] + me["r"]
                        me["x"] += (near["x"] - me["x"]) / dist * me["speed"]
                        me["y"] += (near["y"] - me["y"]) / dist * me["speed"]
                    continue
                me["go"] = heading(me, foes, box)
            if isinstance(me["go"], float):
                me["x"] = min(max(me["x"] + math.cos(me["go"]) * me["speed"], x0), x1)
                me["y"] = min(max(me["y"] + math.sin(me["go"]) * me["speed"], y0), y1)
        for f in foes:
            f["wait"] = max(0, f["wait"] - 1)
            alive = [m for m in alive if m["hp"] > 0]
            if not alive:
                break
            me = min(alive, key=lambda m: math.hypot(m["x"] - f["x"], m["y"] - f["y"]))
            dist = math.hypot(me["x"] - f["x"], me["y"] - f["y"])
            if dist > NOTICE and team[f["prey"]]["hp"] > 0:
                me = team[f["prey"]]
                dist = math.hypot(me["x"] - f["x"], me["y"] - f["y"])
            if dist - f["r"] - me["r"] <= f["range"]:
                if f["wait"] <= 0:
                    hit(f, me)
                    f["wait"] = f["cd"]
                    if f["suicide"]:
                        f["hp"] = 0
            elif f["wait"] <= max(0, f["cd"] - 8):   # 쏘고 나서 잠깐 멈췄다 쫓는다
                f["x"] += (me["x"] - f["x"]) / dist * f["speed"]
                f["y"] += (me["y"] - f["y"]) / dist * f["speed"]
        for i, f in enumerate(foes):               # 서로 겹치지 않게 민다
            for g in foes[i + 1:]:
                dx, dy = f["x"] - g["x"], f["y"] - g["y"]
                over = f["r"] + g["r"]
                if abs(dx) < over and abs(dy) < over:
                    d = math.hypot(dx, dy) or 1
                    if d < over:
                        px, py = dx / d * (over - d) / 2, dy / d * (over - d) / 2
                        f["x"] += px; f["y"] += py
                        g["x"] -= px; g["y"] -= py
        foes = [f for f in foes if f["hp"] > 0]
        left = [max(m["hp"], 0) / m["full"] for m in team]
        if not foes:
            return True, sum(left) / len(left), frame
        if not any(left):
            return False, 0., frame
    return False, 0., limit


# --- 강화를 어떻게 고르느냐에 따라 견주기 ---

def _run(job) -> tuple[float, float, float]:
    """(이긴 비율, 이긴 판의 남은 체력 비율, 이긴 판의 초)"""
    stats, course, ids, geo, n, (quick, atk, arm), skill, stand, people, seeds = job
    box, start, spots = geo
    roles, stage = course["roles"], course["stages"][n]
    me = fighter(stats, ids["player"], roles["player"]["stats"], atk, arm, bool(quick))

    def group(foes):
        return [(fighter(stats, ids[f["role"]], roles[f["role"]]["stats"]), spots[f["at"]])
                for f in foes for _ in range(f["count"] * (1 if f.get("shared") else people))]

    late = stage.get("late")
    late = (late["every"] * CYCLE, group(late["foes"])) if late else None
    runs = [fight([me] * people, group(stage["foes"]), late, box, start, SKILLS[skill], stand, s)
            for s in range(seeds)]
    wins = [r for r in runs if r[0]]
    k = len(wins) or 1
    return len(wins) / seeds, sum(r[1] for r in wins) / k, sum(r[2] for r in wins) / k / FPS


def clear_rate(wins: list[float], retries: int) -> float:
    """단계마다 이길 확률로, 재도전까지 써서 끝까지 갈 확률."""
    state = {retries: 1.}
    for p in wins:
        after: dict[int, float] = {}
        for left, chance in state.items():
            for k in range(left, -1, -1):
                after[k] = after.get(k, 0.) + chance * p
                chance *= 1 - p
        state = after
    return sum(state.values())


def survey(stats: dict, course: dict, ids: dict, geo, skill: str = "보통",
           seeds: int = 20) -> dict:
    """단계마다 가능한 강화 조합을 모두 겨루고, 고르는 방법끼리 견준다.

    단계를 깰 때마다 강화 하나를 산다고 본다.
    """
    used = {"player"} | {f["role"] for s in course["stages"]
                         for f in s["foes"] + (s.get("late") or {"foes": []})["foes"]}
    unknown = sorted(stats[str(ids[r])]["name"] for r in used
                     if fighter(stats, ids[r])["speed"] is None)
    if unknown:
        return {"unknown": unknown}
    count, top = len(course["stages"]), course["upgrade_max"]
    fast = stats[str(ids["player"])]["name"] in SPEED_UNITS

    def moves(u):
        out = [(1, u[1], u[2])] if fast and not u[0] else []
        out += [(u[0], u[1] + 1, u[2])] if u[1] < top else []
        out += [(u[0], u[1], u[2] + 1)] if u[2] < top else []
        return out or [u]

    def path(order):
        u, out = (0, 0, 0), []
        for _ in range(count):
            out.append(u)
            u = next((m for want in order for m in moves(u) if m[want] > u[want]), u)
        return out

    layers = [{(0, 0, 0)}]
    while len(layers) < count:
        layers.append({m for u in layers[-1] for m in moves(u)})
    plans = {"공업 몰기": path((0, 1, 2)), "방업 몰기": path((0, 2, 1))}
    # 가만히 서서 쏘기는 강화를 어떻게 해도 이기면 안 된다. 가장 센 두 길로 본다.
    keys = [(n, u, False, 1) for n, layer in enumerate(layers) for u in sorted(layer)]
    keys += [(n, u, True, 1) for p in plans.values() for n, u in enumerate(p)]
    keys = list(dict.fromkeys(keys))
    with multiprocessing.get_context("spawn").Pool(min(6, os.cpu_count() or 1)) as pool:
        def play(keys):
            jobs = [(stats, course, ids, geo, n, u, skill, stand, people, seeds)
                    for n, u, stand, people in keys]
            return dict(zip(keys, pool.map(_run, jobs, chunksize=1)))
        done = play(keys)
        # 단계마다 이길 확률의 곱이 가장 큰 길
        best = {(0, 0, 0): (1., [(0, 0, 0)])}
        for n in range(count - 1):
            step: dict = {}
            for u, (p, way) in best.items():
                q = p * max(done[n, u, False, 1][0], 1e-3)
                for m in moves(u):
                    if m not in step or step[m][0] < q:
                        step[m] = (q, way + [m])
            best = step
        plans["잘 고름"] = max(((p * done[count - 1, u, False, 1][0], w)
                              for u, (p, w) in best.items()), key=lambda x: x[0])[1]
        team = [k for k in (2, 4) if k <= course["players"]]
        done.update(play([(n, u, False, k) for k in team for n, u in enumerate(plans["잘 고름"])]))
    rate = lambda p, stand=False, k=1: clear_rate(
        [done[n, u, stand, k][0] for n, u in enumerate(p)], course["retries"])
    result = {name: rate(p) for name, p in plans.items()}
    result["서서 쏘기"] = max(rate(plans[k], True) for k in ("공업 몰기", "방업 몰기"))
    for k in team:
        result[f"{k}명"] = rate(plans["잘 고름"], False, k)
    return {"grid": [{u: done[n, u, False, 1] for u in sorted(layer)}
                     for n, layer in enumerate(layers)], "way": plans["잘 고름"], "clear": result}


def problems(found: dict) -> list[str]:
    """고쳐야 할 구성을 말로 적는다."""
    if "unknown" in found:
        return ["속도를 모르는 유닛이 있어 셈하지 못함: " + ", ".join(found["unknown"])]
    c, out = found["clear"], []
    if c["잘 고름"] < .5:
        out.append("너무 어려움: 강화를 잘 골라도 절반을 못 깬다")
    if c["서서 쏘기"] > .1:
        out.append("너무 쉬움: 가만히 서서 쏘기만 해도 깬다")
    if max(c["공업 몰기"], c["방업 몰기"]) > c["잘 고름"] - .15:
        out.append("고를 것이 없음: 한쪽에만 몰아도 잘 고른 것과 비슷하다")
    return out


def table(found: dict, course: dict) -> str:
    if "unknown" in found:
        return ""
    name = lambda u: ("속" if u[0] else "") + f"공{u[1]}방{u[2]}"
    lines = ["단계마다 강화 조합별 승률 (남은 체력, 초)"]
    for n, (stage, row) in enumerate(zip(course["stages"], found["grid"])):
        lines.append(f"{n + 1} {stage['id']}: " + "  ".join(
            f"{name(u)}={v[0]:.0%}" + (f"({v[1]:.0%},{v[2]:.0f}초)" if v[0] else "")
            for u, v in row.items()))
    lines.append("잘 고른 길: " + " → ".join(name(u) for u in found["way"]))
    lines.append("끝까지 깰 확률: " + ", ".join(f"{k} {v:.0%}" for k, v in found["clear"].items()))
    return "\n".join(lines)
