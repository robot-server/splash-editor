"""조종 실력에 따라 단계를 깰 수 있는지 셈한다.

게임을 돌리는 것이 아니라 근사다. 사람마다 편대 하나를 "다가가 쏘고, 잠깐 머물다,
물러나 다음 발을 기다린다" 는 규칙으로 움직인다. 실력은 머무는 시간, 뭉친 정도, 화력을
한 곳에 모으는 비율, 고르는 표적으로 나눈다. 땅 유닛은 실제 지형의 걷기 칸만 다닌다.
능력치는 설치본에서 읽고 data/map.json 의 값을 덮는다.

넣지 않은 것: 투사체 비행 시간, 가속과 회전, 시야, 언덕 명중률, 게임의 길찾기.
"""
from __future__ import annotations

import math
import random

from rules import scaled

# units.dat 에 속도가 없는(값 1) 유닛의 걸음. 단위는 픽셀/프레임, 널리 알려진 실측값이다.
WALK = {"Terran Marine": 4.0, "Terran Ghost": 4.0, "Terran Goliath": 4.57,
        "Zerg Hydralisk": 3.66, "Protoss Dragoon": 5.0}
# 튕기거나 퍼지는 무기. 설치본 표에는 폭발 반지름만 있고 종류가 없어 이름으로 적는다.
BOUNCE = {"Zerg Mutalisk", "Kukulza (Mutalisk)"}
SPLASH = {"Protoss Corsair": (5, 50, 100), "Terran Valkyrie": (5, 50, 100), "Protoss Archon": (3, 15, 30)}
# 설치본 표에 대공 재장전이 따로 나오지 않는다. 대지와 다른 유닛만 적는다.
AIR_CD = {"Terran Wraith": 22, "Protoss Scout": 22, "Protoss Corsair": 8, "Terran Valkyrie": 64,
          "Zerg Devourer": 100, "Zerg Scourge": 1}
RADIUS = {0: 20, 1: 13, 2: 18, 3: 26}
SHAPE = {0: (1, 1, 1), 1: (.5, .75, 1.), 2: (1., .5, .25), 3: (1., 1., 1.), 4: (1., 1., 1.)}
STEP = 2                                    # 한 번에 넘기는 프레임
CHASE = 144                                 # 적이 쫓을 곳을 새로 받는 간격(프레임)
LIMIT = 24 * 60 * 5

# 이름: (쏜 뒤 머무는 프레임, 편대 반지름, 퍼지는 무기 앞에서의 반지름, 화력을 모으는 비율,
#        외톨이부터 고르나, 다치면 쉬러 빠지나)
SKILLS = {
    "standing": (10 ** 6, 60, 60, .0, False, False),    # 어택땅만 찍고 지켜본다
    "clumsy": (22, 50, 50, .4, False, False),
    "average": (11, 28, 110, .75, False, False),
    "skilled": (4, 10, 110, .95, True, False),
}
# 한 가지 버릇만 되풀이하는 손. 보통 실력과 버릇 하나만 다르다.
HABITS = {
    "tight": (11, 6, 6, .75, False, False),             # 늘 한 점으로 뭉친다
    "loose": (11, 110, 110, .75, False, False),           # 늘 넓게 편다
    "camper": (11, 28, 110, .75, False, True),           # 다치면 멀리 빠져 다 나을 때까지 쉰다
}
REGEN = 4 / 256                             # 저그가 한 프레임에 낫는 체력


def _gun(stats: dict, row: dict, kind: str) -> dict | None:
    """kind 는 ground/air. 골리앗처럼 무기가 포탑에 있으면 포탑을 본다."""
    if row[kind + "_weapon"] == 130:
        row = stats.get(str(row["subunit1"])) or row
        if row[kind + "_weapon"] == 130:
            return None
    return {"dmg": row[kind + "_damage"], "type": row[kind + "_dmg_type"],
            "hits": max(row[kind + "_hits"], 1) * row[kind + "_dmg_factor"], "range": row[kind + "_range"],
            "cd": AIR_CD.get(row["name"], row["ground_cooldown"]) if kind == "air" else row["ground_cooldown"],
            "bounce": row["name"] in BOUNCE,
            "splash": SPLASH.get(row["name"])}


def fighter(stats: dict, unit_id: int, custom: dict | None = None) -> dict:
    row = stats[str(unit_id)]
    got = {k: (custom or {}).get(k, row[k]) for k in ("hp", "shields", "armor")}
    speed = row["speed"] / 256 if row["speed"] > 1 else WALK.get(row["name"])
    return {"name": row["name"], "hp": float(got["hp"]), "sh": float(got["shields"]),
            "armor": got["armor"], "size": row["size"], "r": RADIUS[row["size"]],
            "speed": speed, "flyer": bool(row["flyer"]), "sight": row["sight"] * 32,
            "ground": _gun(stats, row, "ground"), "air": _gun(stats, row, "air"),
            "suicide": row["name"] == "Zerg Scourge",
            "full": float(got["hp"]), "regen": REGEN if row["regenerates_hp"] else 0.}


def _hurt(t: dict, dmg: float, gun: dict) -> None:
    for _ in range(gun["hits"]):
        soak = min(t["sh"], dmg)            # 실드에는 배율도 방어력도 안 걸린다
        t["sh"] -= soak
        if dmg > soak:
            t["hp"] -= max(.5, (dmg - soak - t["armor"]) * SHAPE[gun["type"]][max(t["size"], 1) - 1])


def _shoot(gun: dict, t: dict, others: list[dict]) -> None:
    _hurt(t, gun["dmg"], gun)
    if gun["bounce"]:                       # 튕기며 1/3 씩 줄어든다
        last, hit = t, [t]
        for part in (3, 9):
            near = [o for o in others if o["hp"] > 0 and o not in hit
                    and math.hypot(o["x"] - last["x"], o["y"] - last["y"]) < 96]
            if not near:
                break
            last = min(near, key=lambda o: math.hypot(o["x"] - last["x"], o["y"] - last["y"]))
            hit.append(last)
            _hurt(last, gun["dmg"] / part, gun)
    elif gun["splash"]:
        for o in others:
            if o is not t and o["hp"] > 0 and o["flyer"] == t["flyer"]:
                d = math.hypot(o["x"] - t["x"], o["y"] - t["y"])
                part = next((p for lim, p in zip(gun["splash"], (1, .5, .25)) if d <= lim), 0)
                if part:
                    _hurt(o, gun["dmg"] * part, gun)


def _gap(a: dict, b: dict) -> float:
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"]) - a["r"] - b["r"]


def _walk(f: dict, tx: float, ty: float, dist: float, grid) -> None:
    """목표 쪽으로 간다. 땅 유닛은 물가에서 옆으로 미끄러진다."""
    dx, dy = tx - f["x"], ty - f["y"]
    d = math.hypot(dx, dy)
    if d < 1:
        return
    dist = min(dist, d)
    base = math.atan2(dy, dx)
    for turn in ((0,) if f["flyer"] else (0, .7, -.7, 1.4, -1.4)):
        x, y = f["x"] + math.cos(base + turn) * dist, f["y"] + math.sin(base + turn) * dist
        gx, gy = int(x) >> 3, int(y) >> 3
        if f["flyer"] or (0 <= gy < len(grid) and 0 <= gx < len(grid[0]) and grid[gy][gx]):
            f["x"], f["y"] = x, y
            return


class Squad:
    """한 사람의 편대. 가운데 점이 움직이고 저마다 제자리로 따라붙는다."""

    def __init__(self, unit: dict, count: int, at, skill: str, rng: random.Random):
        self.linger, self.close, self.wide, self.focus, self.pick, self.camp = {**SKILLS, **HABITS}[skill]
        self.spread = self.close
        self.resting = False
        self.x, self.y = at
        self.units = []
        for _ in range(count):
            a, r = rng.uniform(0, 2 * math.pi), math.sqrt(rng.random())
            self.units.append(dict(unit, dx=math.cos(a) * r, dy=math.sin(a) * r,
                                   x=at[0], y=at[1], wait=0))
        self.stay, self.target, self.rng = None, None, rng

    def choose(self, foes: list[dict], size) -> dict | None:
        me = self.units[0]
        can = [f for f in foes if me["air" if f["flyer"] else "ground"]]
        if not can:
            return None
        dist = lambda f: math.hypot(f["x"] - self.x, f["y"] - self.y)
        if not self.pick:
            return min(can, key=dist)
        # 뛰어드는 적이 먼저, 그다음은 그 적을 칠 때 나를 쏠 수 있는 적이 가장 적은 쪽
        dive = [f for f in can if f["suicide"] and dist(f) < 260]
        if dive:
            return min(dive, key=dist)

        def cost(f):
            guards = sum(1 for g in foes if g is not f and g["air"] and
                         math.hypot(g["x"] - f["x"], g["y"] - f["y"]) < g["air"]["range"] + 40)
            return guards * 90 + dist(f) * .5 + (f["hp"] + f["sh"]) * .4
        return min(can, key=cost)

    def act(self, foes: list[dict], size, grid) -> None:
        self.units = [u for u in self.units if u["hp"] > 0]
        if not self.units:
            return
        speed = self.units[0]["speed"] * STEP
        for u in self.units:
            u["wait"] -= STEP
            u["hp"] = min(u["full"], u["hp"] + u["regen"] * STEP)
        self.spread = self.wide if any(f["air"] and f["air"]["splash"] for f in foes) else self.close
        if self.camp:
            health = sum(u["hp"] for u in self.units) / len(self.units) / self.units[0]["full"]
            self.resting = health < (.95 if self.resting else .6)
        if self.target is None or self.target["hp"] <= 0:
            self.target = self.choose(foes, size)
        t = self.target
        if t is None:
            return
        gun = self.units[0]["air" if t["flyer"] else "ground"]
        d = math.hypot(t["x"] - self.x, t["y"] - self.y) or 1
        ready = max(u["wait"] for u in self.units)
        reach = gun["range"] + self.units[0]["r"] + t["r"]
        # 다음 발까지 남은 시간에 갔다 올 수 있는 만큼만 물러난다
        away = self.resting or self.stay is not None and self.stay <= 0 and ready > max(0, d - reach) / speed * STEP + 1
        if away:
            px = py = 0.
            for f in foes:
                g = f["air"]
                if g:
                    fd = math.hypot(self.x - f["x"], self.y - f["y"]) or 1
                    w = max(0., (900 if self.resting else 420) - fd) / fd
                    px += (self.x - f["x"]) * w
                    py += (self.y - f["y"]) * w
            n = math.hypot(px, py) or 1
            self.x += px / n * speed
            self.y += py / n * speed
        else:
            if self.stay is not None and self.stay <= 0:
                self.stay = None
            if d > reach - 10:
                self.x += (t["x"] - self.x) / d * min(speed, d)
                self.y += (t["y"] - self.y) / d * min(speed, d)
        if self.stay is not None:
            self.stay -= STEP
        self.x = min(max(self.x, 32), size[0] - 32)
        self.y = min(max(self.y, 32), size[1] - 32)
        for u in self.units:
            _walk(u, self.x + u["dx"] * self.spread, self.y + u["dy"] * self.spread, speed, grid)
            if u["wait"] > 0:
                continue
            aim = t
            if t["hp"] <= 0 or self.rng.random() > self.focus or _gap(u, t) > gun["range"]:
                near = [f for f in foes if f["hp"] > 0 and u["air" if f["flyer"] else "ground"]]
                aim = min(near, key=lambda f: _gap(u, f), default=None)
            if aim is None:
                continue
            g = u["air" if aim["flyer"] else "ground"]
            if _gap(u, aim) <= g["range"]:
                _shoot(g, aim, foes)
                u["wait"] = g["cd"]
                if self.stay is None:
                    self.stay = self.linger


def battle(wing: dict, count: int, foes, enter, skill: str, people: int, grid, seed: int, late=None):
    """이겼는가, 살아남은 비율, 걸린 초. foes 는 [(능력, (x, y))] 이고 한 사람 몫이다.

    late 는 (첫 증원 프레임, 다음 증원까지, [(능력, (x, y))]) 이다."""
    rng = random.Random(seed)
    size = (len(grid[0]) * 8, len(grid) * 8)
    squads = [Squad(wing, count, (enter[0] + rng.uniform(-60, 60), enter[1] + rng.uniform(-40, 40)),
                    skill, rng) for _ in range(people)]
    alive = [dict(f, x=x + rng.uniform(-60, 60), y=y + rng.uniform(-60, 60), wait=0, goal=enter)
             for _ in range(people) for f, (x, y) in foes]
    frame = 0
    while frame < LIMIT:
        for s in squads:
            s.act(alive, size, grid)
        alive = [f for f in alive if f["hp"] > 0]
        ours = [u for s in squads for u in s.units if u["hp"] > 0]
        if not alive or not ours:
            break
        if late and frame >= late[0] and (frame - late[0]) % late[1] < STEP:
            alive += [dict(f, x=x + rng.uniform(-60, 60), y=y + rng.uniform(-60, 60), wait=0, goal=enter)
                      for _ in range(people) for f, (x, y) in late[2]]
        if frame % CHASE == 0:
            lead = rng.choice([s for s in squads if any(u["hp"] > 0 for u in s.units)])
            for f in alive:
                f["goal"] = (lead.x, lead.y)
        for f in alive:
            f["wait"] -= STEP
            g = f["air"]
            if g is None:
                continue
            t = min(ours, key=lambda u: (u["x"] - f["x"]) ** 2 + (u["y"] - f["y"]) ** 2)
            gap = _gap(f, t)
            if gap <= g["range"] + (6 if f["suicide"] else 0):
                if f["wait"] <= 0 and t["hp"] > 0:
                    _shoot(g, t, ours)
                    f["wait"] = g["cd"]
                    if f["suicide"]:
                        f["hp"] = 0
            elif f["wait"] <= max(0, g["cd"] - 8):
                goal = (t["x"], t["y"]) if gap < f["sight"] else f["goal"]
                _walk(f, *goal, f["speed"] * STEP, grid)
        for i, f in enumerate(alive):       # 서로 겹치지 않게 민다
            for o in alive[i + 1:]:
                if f["flyer"] == o["flyer"]:
                    dx, dy = f["x"] - o["x"], f["y"] - o["y"]
                    if abs(dx) + abs(dy) < f["r"] + o["r"]:
                        k = .5 if abs(dx) + abs(dy) > .1 else 0
                        _walk(f, f["x"] + (dx or 1) * k, f["y"] + dy * k, 4, grid)
        alive = [f for f in alive if f["hp"] > 0]
        frame += STEP
    left = sum(1 for s in squads for u in s.units if u["hp"] > 0)
    return not alive, left / (count * people), frame / 23.8


# --- 표와 한 판 ---

def _foes(plan: dict, stage: dict, tier: dict) -> list:
    spots = plan["fields"][stage["field"]]["spots"]
    return [(plan["units"][role], spots[at]) for role, n, at in stage["foes"]
            for _ in range(scaled(n, tier["scale"]))]


def _late(plan: dict, stage: dict):
    late = plan.get("late")
    if not late:
        return None
    role, count = late["foe"]
    at = plan["fields"][stage["field"]]["spots"]["near"]
    return int(late["after"] * 23.8), int(late["every"] * 23.8), [(plan["units"][role], at)] * count


def fight(plan: dict, stage: dict, tier: dict, skill: str, people: int, squad: int, seed: int):
    field = plan["fields"][stage["field"]]
    return battle(plan["units"]["wing"], squad, _foes(plan, stage, tier), field["enter"], skill,
                  people, plan["grid"], seed, _late(plan, stage))


# 바늘이 멈춘 뒤 다시 뽑을까? (등급 차례 0~, 등급 수, 편대가 다 찼나) -> bool
CHOICES = {
    "take": lambda t, n, full: False,                       # 나온 대로 붙는다
    "dodge": lambda t, n, full: t == n - 1,                 # 센 것이 나오면 늘 피한다
    "chase": lambda t, n, full: t < n - 1,                  # 늘 센 것만 노린다
    "weigh": lambda t, n, full: t == n - 1 if full else t == 0,     # 편대를 키울 때는 노리고, 다 차면 피한다
}


def full_run(plan: dict, skill: str, people: int, seed: int, choice="take"):
    """처음부터 끝까지 한 판. (깼는가, 닿은 단계, 쓴 기회, 싸움 수, 싸운 초, 마지막 편대)"""
    rng = random.Random(seed * 7919 + people)
    tiers, weights = plan["tiers"], [t["weight"] for t in plan["tiers"]]
    have = {k: plan[k] for k in ("squad", "chances", "spins")}
    at, fights, secs, used = 0, 0, 0., 0
    while at < len(plan["stages"]):
        t = rng.choices(range(len(tiers)), weights)[0]
        while have["spins"] and CHOICES[choice](t, len(tiers), have["squad"] >= plan["squad_max"]):
            t = rng.choices(range(len(tiers)), weights)[0]
            have["spins"] -= 1
        won, _left, took = fight(plan, plan["stages"][at], tiers[t], skill, people, have["squad"],
                                 rng.randrange(1 << 30))
        fights, secs = fights + 1, secs + took
        if won:
            for k in have:
                have[k] = min(have[k] + tiers[t][k], plan[k + "_max"])
            at += 1
        else:
            have["chances"], used = have["chances"] - 1, used + 1
            if have["chances"] <= 0:
                return False, at + 1, used, fights, secs, have["squad"]
    return True, at, used, fights, secs, have["squad"]


def report(plan: dict, people: int, seeds: int, by_stage=False) -> str:
    """실력·버릇·고르는 방식마다 끝까지 깬 판. 한 프로세스로 돈다."""
    rows = [f"{people}명, {seeds}판씩. 게임이 아니라 근사다.", "",
            "손 | 다시 뽑기 | 깬 판 | 잃은 목숨 | 싸운 분 | 마지막 편대 | 끝난 단계"]
    pairs = [(s, "weigh") for s in SKILLS] + [("average", c) for c in CHOICES if c != "weigh"]
    pairs += [(h, c) for h in HABITS for c in ("take", "weigh")]
    for skill, choice in pairs:
        got = [full_run(plan, skill, people, i, choice) for i in range(seeds)]
        mean = lambda k: sum(g[k] for g in got) / seeds
        lost: dict[int, int] = {}
        for g in got:
            if not g[0]:
                lost[g[1]] = lost.get(g[1], 0) + 1
        rows.append(f"{skill} | {choice} | {sum(g[0] for g in got)}/{seeds} | {mean(2):.1f} | {mean(4) / 60:.1f} | "
                    f"{mean(5):.1f} | " + ", ".join(f"{k}단계 {n}" for k, n in sorted(lost.items())))
    if by_stage:
        gain = sum(t["weight"] * t["squad"] for t in plan["tiers"]) / sum(t["weight"] for t in plan["tiers"])
        rows += ["", "단계 | 편대 | " + " | ".join(f"{s} ({'·'.join(t['id'] for t in plan['tiers'])})"
                                                for s in ("clumsy", "average", "skilled"))]
        for i, stage in enumerate(plan["stages"]):
            squad = min(plan["squad_max"], round(plan["squad"] + gain * i))
            cells = ["·".join(str(round(100 * sum(fight(plan, stage, t, s, people, squad, k)[0]
                                                  for k in range(seeds)) / seeds)) for t in plan["tiers"])
                     for s in ("clumsy", "average", "skilled")]
            rows.append(f"{i + 1} {stage['id']} | {squad} | " + " | ".join(cells))
    return "\n".join(rows)
