"""조종 실력에 따라 번호와 보스를 깰 수 있는지 셈한다.

게임을 돌리는 것이 아니라 근사다. 편대 하나를 "다가가 쏘고, 잠깐 머물다, 물러나 다음 발을
기다린다" 는 규칙으로 움직인다. 실력은 머무는 시간, 뭉친 정도, 화력을
한 곳에 모으는 비율, 고르는 표적으로 나눈다. 땅 유닛은 실제 지형의 걷기 칸만 다닌다.
능력치는 설치본에서 읽고 설계의 stats 를 덮는다.
편대에 땅 유닛이 있으면 걸을 수 있는 칸으로만 다니고, 벽을 돌아 쫓고, 막다른 데로는 잘 못 빠진다(Road).

넣지 않은 것: 마법(하이템플러, 디파일러 등), 투사체 비행 시간, 가속과 회전, 시야, 언덕 명중률, 게임의 길찾기.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import tempfile

import rules
import unit_facts

# units.dat 에 속도가 없는(값 1) 유닛의 걸음. 단위는 픽셀/프레임, 널리 알려진 실측값이다. 여기 없으면 공용 표(unit_facts)에서 읽는다.
WALK = {"Terran Marine": 4.0, "Terran Ghost": 4.0, "Terran Goliath": 4.57, "Alan Schezar (Goliath)": 4.57,
        "Jim Raynor (Marine)": 4.0, "Samir Duran (Ghost)": 4.0, "Sarah Kerrigan (Ghost)": 4.0, "Alexei Stukov (Ghost)": 4.0,
        "Hunter Killer (Hydralisk)": 3.66, "Edmund Duke (Tank Mode)": 4.0, "Terran Siege Tank (Tank Mode)": 4.0, "Fenix (Dragoon)": 5.0,
        "Terran Medic": 4.0, "Terran Firebat": 4.0, "Zerg Zergling": 5.49, "Protoss Zealot": 4.0, "Zerg Ultralisk": 5.12, "Zerg Defiler": 4.0, "Unclean One (Defiler)": 4.0,
        "Zerg Hydralisk": 3.66, "Protoss Dragoon": 5.0}
# 튕기거나 퍼지는 무기. 설치본 표에는 폭발 반지름만 있고 종류가 없어 이름으로 적는다.
BOUNCE = {"Zerg Mutalisk", "Kukulza (Mutalisk)"}
# 속도 업그레이드가 처음부터 붙어 있는 영웅과, 연구를 끝내 주는 유닛의 속도(1/256 픽셀/프레임)
FAST = {"Mojo (Scout)": 1707, "Artanis (Scout)": 1707, "Protoss Scout": 1707}
SPLASH = {"Protoss Corsair": (5, 50, 100), "Terran Valkyrie": (5, 50, 100), "Protoss Archon": (3, 15, 30), "Tassadar/Zeratul (Archon)": (3, 15, 30),
          "Raszagal (Corsair)": (5, 50, 100)}
# 설치본 표에 대공 재장전이 따로 나오지 않는다. 대지와 다른 유닛만 적는다.
AIR_CD = {"Terran Wraith": 22, "Protoss Scout": 22, "Protoss Corsair": 8, "Terran Valkyrie": 64,
          "Zerg Devourer": 100, "Zerg Scourge": 1,
          "Terran Missile Turret": 15, "Zerg Spore Colony": 15, "Tom Kazansky (Wraith)": 22, "Raszagal (Corsair)": 8,
          "Mojo (Scout)": 22, "Artanis (Scout)": 22}
RADIUS = {0: 20, 1: 13, 2: 18, 3: 26}
SHAPE = {0: (1, 1, 1), 1: (.5, .75, 1.), 2: (1., .5, .25), 3: (1., 1., 1.), 4: (1., 1., 1.)}
# 처음부터 끝내 두는 사거리 업그레이드: 유닛 → {무기: 더해지는 픽셀}
LONGER = {"Terran Marine": {"ground": 32, "air": 32}, "Zerg Hydralisk": {"ground": 32, "air": 32}, "Protoss Dragoon": {"ground": 64, "air": 64}, "Terran Goliath": {"air": 96}}
SHOTS = {"Protoss Interceptor": (4, 40), "Protoss Scarab": (1, 60)}      # 탄: (한꺼번에 때리는 수, 공격 사이 프레임)
STEP = 2                                    # 한 번에 넘기는 프레임
TURN = 2                                    # 트리거 한 바퀴의 프레임
LIMIT = 24 * 60 * 3                         # 이만큼(3분) 못 끝내면 진 것으로 친다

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
    "shell": (11, 28, 110, .75, False, False),          # 방업만 한다
    "parked": (10 ** 6, 60, 60, .0, False, False),      # 방업만 하고 어택땅만 찍는다
}
ONLY_ARMOR = ("shell", "parked")
REGEN = 4 / 256                             # 저그가 한 프레임에 낫는 체력
HEAL, HEAL_NEAR, HEAL_SEE = 200 / 256, 30, 160      # 메딕: 한 프레임에 채우는 체력, 닿는 거리, 다친 아군을 찾는 거리 (OpenBW 로 확인)
MANA, MANA_BACK = 50., 8 / 256              # 막 나온 유닛의 마나와 프레임마다 차는 양. 체력 2 를 채우는 데 1 이 든다


def _gun(stats: dict, row: dict, kind: str) -> dict | None:
    """kind 는 ground/air. 골리앗처럼 무기가 포탑에 있으면 포탑을 본다."""
    if row[kind + "_weapon"] == 130:
        row = stats.get(str(row["subunit1"])) or row
        if row[kind + "_weapon"] == 130 and row["name"] in unit_facts.AMMO:        # 탄이 때린다
            shot = next(r for r in stats.values() if r["name"] == unit_facts.AMMO[row["name"]])
            if shot[kind + "_weapon"] == 130:
                return None
            hits, cd = SHOTS[shot["name"]]
            return {"dmg": shot[kind + "_damage"], "type": shot[kind + "_dmg_type"], "hits": hits, "range": row["target_range"] * 32, "cd": cd,
                    "bounce": False, "splash": (shot["splash_inner"], shot["splash_medium"], shot["splash_outer"]) if shot["splash_outer"] else None}
        if row[kind + "_weapon"] == 130:
            return None
    near = (row["splash_inner"], row["splash_medium"], row["splash_outer"]) if kind == "ground" and row["splash_outer"] and not row["flyer"] else None
    return {"dmg": row[kind + "_damage"], "type": row[kind + "_dmg_type"],
            "hits": max(row[kind + "_hits"], 1) * row[kind + "_dmg_factor"], "range": row[kind + "_range"],
            "cd": AIR_CD.get(row["name"], row["ground_cooldown"]) if kind == "air" else row["ground_cooldown"],
            "bounce": row["name"] in BOUNCE,
            "splash": SPLASH.get(row["name"]) or near}


def gun_line(stats: dict, row: dict) -> tuple[int, int, int]:
    """(공격 업그레이드 번호, 단계마다 땅 무기에 더해지는 값, 하늘 무기에 더해지는 값)."""
    if row["ground_weapon"] == 130 and row["air_weapon"] == 130:
        name = row["name"]
        row = stats.get(str(row["subunit1"])) or row
        if name in unit_facts.AMMO:
            row = next(r for r in stats.values() if r["name"] == unit_facts.AMMO[name])
    return row["ground_dmg_upgrade"] if row["ground_weapon"] != 130 else row["air_dmg_upgrade"], row["ground_bonus"], row["air_bonus"]


def fighter(stats: dict, unit_id: int, custom: dict | None = None, done=()) -> dict:
    """done 은 처음부터 끝내 둔 업그레이드 번호. 속업과 사업이 들어 있으면 그만큼 빠르고 멀리 쏜다."""
    row = stats[str(unit_id)]
    guns = {k: _gun(stats, row, k) for k in ("ground", "air")}
    for gun in guns.values():
        if gun and "damage" in (custom or {}):
            gun["dmg"] = custom["damage"]
    if done and row["name"] in LONGER:
        for kind, more in LONGER[row["name"]].items():
            guns[kind]["range"] += more
    got = {k: (custom or {}).get(k, row[k]) for k in ("hp", "shields", "armor")}
    fast = not row["flyer"] and unit_facts.FASTER.get(row["name"]) in done
    speed = FAST.get(row["name"], row["speed"]) / 256 if row["speed"] > 1 and not fast else 0. if not row["speed"] else WALK.get(row["name"]) if not fast else None
    if speed is None:
        speed = 12. if row["name"] == "Spider Mine" else unit_facts.pace(row["name"], bool(fast))
    fixed = speed == 0                      # 건물과 시즈 모드
    line, *bonus = gun_line(stats, row)
    return {"name": row["name"], "hp": float(got["hp"]), "sh": float(got["shields"]),
            "armor": got["armor"], "size": row["size"], "r": RADIUS[row["size"]],
            "speed": speed, "flyer": bool(row["flyer"]), "fixed": fixed, "sight": row["sight"] * 32,
            **guns,
            "suicide": row["name"] in unit_facts.DIES, "heals": row["name"] == "Terran Medic", "organic": bool(row["flags"] & 0x10000),
            "full": float(got["hp"]), "regen": REGEN if row["regenerates_hp"] else 0.,
            "bonus": {"ground": bonus[0], "air": bonus[1]},
            "line": line, "armor_line": row["armor_upgrade"]}


def _hurt(t: dict, dmg: float, gun: dict) -> None:
    if t.get("safe"):                       # 잠깐 안 맞는 보스
        return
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
                d = math.hypot(o["x"] - t["x"], o["y"] - t["y"]) - (0 if o["flyer"] else o["r"])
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


TURNS = [(math.cos(k * math.pi / 8), math.sin(k * math.pi / 8)) for k in range(16)]


class Road:
    """땅 편대의 싸움에서 쓰는 길찾기. 타일로 본다. 같은 물음이 되풀이되므로 답을 모아 둔다."""

    def __init__(self, grid):
        self.grid, self.h, self.w = grid, len(grid) // 4, len(grid[0]) // 4
        self.walk = [[sum(sum(grid[y * 4 + j][x * 4:x * 4 + 4]) for j in range(4)) >= 13 for x in range(self.w)] for y in range(self.h)]
        self.near = {(x, y): list(self._around(x, y)) for y in range(self.h) for x in range(self.w) if self.walk[y][x]}
        self.fields, self.rays = {}, {}

    def _around(self, x, y):
        ok = lambda a, b: 0 <= a < self.w and 0 <= b < self.h and self.walk[b][a]
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            if ok(x + dx, y + dy) and ok(x + dx, y) and ok(x, y + dy):
                yield x + dx, y + dy

    def open(self, x: float, y: float) -> bool:
        a, b = int(x) >> 5, int(y) >> 5
        return 0 <= a < self.w and 0 <= b < self.h and self.walk[b][a]

    def clear(self, x, y, tx, ty) -> bool:
        """두 점 사이에 막힌 칸이 없는가."""
        n = int(max(abs(tx - x), abs(ty - y)) // 16) + 1
        return all(self.open(x + (tx - x) * k / n, y + (ty - y) * k / n) for k in range(1, n + 1))

    def field(self, goal: tuple) -> dict:
        """goal 타일까지 남은 칸 수. goal 이 막힌 칸이면 가장 가까운 걸을 수 있는 칸에서 센다."""
        if goal not in self.fields:
            start = goal if goal in self.near else min(self.near, key=lambda c: (c[0] - goal[0]) ** 2 + (c[1] - goal[1]) ** 2)
            far, edge = {start: 0}, [start]
            while edge:
                after = []
                for c in edge:
                    for n in self.near[c]:
                        if n not in far:
                            far[n] = far[c] + 1
                            after.append(n)
                edge = after
            self.fields[goal] = far
        return self.fields[goal]

    def chase(self, me: dict, tx: float, ty: float, dist: float) -> None:
        """벽을 돌아 그 점 쪽으로 dist 만큼 간다."""
        x, y = me["x"], me["y"]
        if not self.clear(x, y, tx, ty):
            here, goal = (int(x) >> 5, int(y) >> 5), (int(tx) >> 5, int(ty) >> 5)
            far = self.field(goal)
            step = min(self.near.get(here) or [], key=lambda c: (far.get(c, 9999), (c[0] - goal[0]) ** 2 + (c[1] - goal[1]) ** 2), default=None)
            if step and far.get(step, 9999) < far.get(here, 9999):
                tx, ty = step[0] * 32 + 16, step[1] * 32 + 16
        self.go(me, tx - x, ty - y, dist)

    def go(self, me: dict, dx: float, dy: float, dist: float) -> None:
        """그 방향으로 dist 만큼. 막히면 벽을 따라 미끄러진다."""
        d = math.hypot(dx, dy)
        if d < .5:
            return
        k = min(1., dist / d)
        x, y = me["x"], me["y"]
        out = not self.open(x, y)               # 나오다 물가에 걸친 것은 빠져나오게 둔다
        for nx, ny in ((x + dx * k, y + dy * k), (x + math.copysign(min(dist, abs(dx)), dx), y), (x, y + math.copysign(min(dist, abs(dy)), dy))):
            if out or self.open(nx, ny):
                me["x"], me["y"] = nx, ny
                return

    def free(self, x: float, y: float, turn: int) -> float:
        """그 방향으로 막힌 칸에 닿기까지의 거리."""
        key = (int(x) >> 4, int(y) >> 4, turn)
        if key not in self.rays:
            (dx, dy), d = TURNS[turn], 16
            x, y = key[0] * 16 + 8, key[1] * 16 + 8
            while d < 640 and self.open(x + dx * d, y + dy * d):
                d += 16
            self.rays[key] = max(0, d - 20)
        return self.rays[key]

    def slide(self, x, y, turn, want) -> tuple[float, float, float]:
        """그 방향으로 want 만큼 갈 때 닿는 곳과 못 간 거리. 막히면 벽을 따라간다."""
        cx, cy = TURNS[turn]
        go = min(want, self.free(x, y, turn))
        x, y, rest = x + cx * go, y + cy * go, want - go
        if rest <= 0:
            return x, y, 0.
        ax, ay = abs(cx) * rest, abs(cy) * rest
        sx = min(ax, self.free(x, y, 0 if cx > 0 else 8)) if ax > 1 else 0.
        sy = min(ay, self.free(x, y, 4 if cy > 0 else 12)) if ay > 1 else 0.
        return (x + math.copysign(sx, cx), y, max(ay, ax - sx)) if sx >= sy else (x, y + math.copysign(sy, cy), max(ax, ay - sy))

    def away(self, me, speed: float, reach: float, foes: list) -> int:
        """적과 막다른 곳에서 가장 멀어지는 방향. foes 는 (x, y, 닿는 거리, 프레임마다 좁혀 오는 거리), reach 보다 멀리는 안 간다."""
        best, turn = None, 0
        for k in range(16):
            score = 0.
            for look in (12, 40):
                px, py, lost = self.slide(me.x, me.y, k, speed * look)
                score += min(reach, min(math.hypot(x - px, y - py) - r - s * look for x, y, r, s in foes)) - lost * 1.5
            if best is None or score > best:
                best, turn = score, k
        return turn


def _mend(alive: list[dict], full: bool, grid) -> None:
    """메딕이 가까운 다친 아군에게 가서 채운다. 한 유닛은 한 번에 메딕 하나만 고친다."""
    taken = set()
    for m in alive:
        if not m["heals"]:
            continue
        m["busy"], m["mana"] = False, MANA if full else min(200., m.get("mana", MANA) + MANA_BACK * STEP)
        hurt = [f for f in alive if f is not m and f["organic"] and not f["flyer"] and f["hp"] < f["full"] and id(f) not in taken
                and max(abs(f["x"] - m["x"]), abs(f["y"] - m["y"])) <= HEAL_SEE]
        if hurt:
            t = min(hurt, key=lambda f: _gap(m, f))
            m["busy"] = True
            if _gap(m, t) > HEAL_NEAR:
                _walk(m, t["x"], t["y"], m["speed"] * STEP, grid)
                continue
            got = min(HEAL * STEP, t["full"] - t["hp"], m["mana"] * 2)
            t["hp"] += got
            m["mana"] -= got / 2
            taken.add(id(t))


class Squad:
    """한 사람의 편대. 가운데 점이 움직이고 저마다 제자리로 따라붙는다."""

    def __init__(self, members: list[dict], at, skill: str, rng: random.Random, road: Road | None = None):
        self.road, self.kinds = road, sorted({"air" if u["flyer"] else "ground" for u in members})
        self.turn, self.think = 0, 0        # 땅 편대가 빠지는 방향과, 방향을 다시 정할 때까지 남은 프레임
        self.linger, self.close, self.wide, self.focus, self.pick, self.camp = {**SKILLS, **HABITS}[skill]
        self.dodge, self.flee = skill in ("average", "skilled", "shell"), None
        self.fear = None                    # 닿으면 죽는 보스의 (x, y, 떨어질 거리)
        self.spread = self.close
        self.resting = False
        self.x, self.y = at
        self.units = []
        for unit in members:
            a, r = rng.uniform(0, 2 * math.pi), math.sqrt(rng.random())
            self.units.append(dict(unit, dx=math.cos(a) * r, dy=math.sin(a) * r,
                                   x=at[0], y=at[1], wait=0))
        self.stay, self.target, self.rng = None, None, rng

    def gun(self, f: dict) -> dict | None:
        """이 적이 편대를 쏘는 무기. 둘 다 맞으면 멀리 쏘는 쪽."""
        if len(self.kinds) == 1:
            return f[self.kinds[0]]
        return max((f[k] for k in self.kinds if f[k]), key=lambda g: g["range"], default=None)

    def choose(self, foes: list[dict], size) -> dict | None:
        can = [f for f in foes if not f.get("safe") and any(u["air" if f["flyer"] else "ground"] for u in self.units)]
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
            guards = sum(1 for g in foes if g is not f and self.gun(g) and
                         math.hypot(g["x"] - f["x"], g["y"] - f["y"]) < self.gun(g)["range"] + 40)
            return guards * 90 + dist(f) * .5 + (f["hp"] + f["sh"]) * .4
        return min(can, key=cost)

    def act(self, foes: list[dict], size, grid) -> None:
        self.units = [u for u in self.units if u["hp"] > 0]
        if not self.units:
            return
        speed = min(u["speed"] for u in self.units) * STEP
        for u in self.units:
            u["wait"] -= STEP
            u["hp"] = min(u["full"], u["hp"] + u["regen"] * STEP)
        self.spread = self.wide if any(self.gun(f) and self.gun(f)["splash"] for f in foes) else self.close
        if self.camp:
            health = sum(u["hp"] for u in self.units) / len(self.units) / self.units[0]["full"]
            self.resting = health < (.95 if self.resting else .6)
        if self.target is None or self.target["hp"] <= 0 or self.target.get("safe"):
            self.target = self.choose(foes, size)
        t = self.target
        if t is None:
            return
        kind = "air" if t["flyer"] else "ground"
        lead = next((u for u in self.units if u[kind]), None)
        if lead is None:                    # 칠 수 있는 것이 방금 다 죽었다
            self.target = None
            return
        gun = lead[kind]
        d = math.hypot(t["x"] - self.x, t["y"] - self.y) or 1
        ready = max(u["wait"] for u in self.units)
        reach = gun["range"] + lead["r"] + t["r"]
        # 다음 발까지 남은 시간에 갔다 올 수 있는 만큼만 물러난다
        away = self.resting or self.stay is not None and self.stay <= 0 and ready > max(0, d - reach) / speed * STEP + 1
        close = self.fear and self.dodge and math.hypot(self.x - self.fear[0], self.y - self.fear[1]) < self.fear[2]
        if self.road:
            self._step(t, d, reach, foes, speed, away, close)
        elif self.flee and self.flee[1] > 0:  # 폭격 자리에서 벗어난다
            (mx, my), left = self.flee
            self.flee = ((mx, my), left - STEP)
            self.x += mx * speed
            self.y += my * speed
        elif away or close:
            px = py = 0.
            if close:                       # 바로 떨어진다. 다른 적은 그다음이다
                px, py = (self.x - self.fear[0]) * 50, (self.y - self.fear[1]) * 50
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
            if self.road and not u["flyer"]:
                x, y = self.x + u["dx"] * self.spread, self.y + u["dy"] * self.spread
                if not away and not close and u[kind] and d <= reach and _gap(u, t) > u[kind]["range"]:
                    x, y = t["x"], t["y"]       # 공격 명령이면 뒤에 선 유닛도 사거리까지 스스로 다가간다
                elif not self.road.open(x, y):
                    x, y = self.x, self.y
                self.road.chase(u, x, y, speed)
            else:
                _walk(u, self.x + u["dx"] * self.spread, self.y + u["dy"] * self.spread, speed, grid)
            if u["wait"] > 0:
                continue
            aim = t
            if t["hp"] <= 0 or not u[kind] or self.rng.random() > self.focus or _gap(u, t) > gun["range"]:
                near = [f for f in foes if f["hp"] > 0 and u["air" if f["flyer"] else "ground"]]
                aim = min(near, key=lambda f: _gap(u, f), default=None)
            if aim is None:
                continue
            g = u["air" if aim["flyer"] else "ground"]
            if _gap(u, aim) <= g["range"]:
                _shoot(g, aim, foes)
                u["wait"] = g["cd"]
                if u["suicide"]:
                    u["hp"] = 0
                if self.stay is None:       # 넓게 편 편대는 모두 쏠 때까지 조금 더 머문다
                    self.stay = max(self.linger, 9) if self.spread > 60 else self.linger


    def _step(self, t, d, reach, foes, speed, away, close) -> None:
        """땅 편대의 가운데 점을 옮긴다. 걸을 수 있는 곳으로만 다가가고 물러난다."""
        me = {"x": self.x, "y": self.y}
        if self.flee and self.flee[1] > 0:
            (mx, my), left = self.flee
            self.flee = ((mx, my), left - STEP)
            self.road.go(me, mx * 99, my * 99, speed)
        elif away or close:
            self.think -= STEP
            if self.think <= 0:             # 사람은 몇 프레임마다 한 번씩만 방향을 고친다
                self.think = 4 if self.pick else 8
                far = 900 if self.resting else 420
                near = sorted(((math.hypot(f["x"] - self.x, f["y"] - self.y), i) for i, f in enumerate(foes) if self.gun(f)))[:12]
                seen = [(foes[i]["x"], foes[i]["y"], self.gun(foes[i])["range"] + foes[i]["r"] + self.spread, foes[i]["speed"] * .6) for dist, i in near if dist < far]
                if close:
                    seen = [(self.fear[0], self.fear[1], self.fear[2] + 30, 0.)]
                self.turn = self.road.away(self, speed / STEP, 160 if self.resting else 60, seen or [(t["x"], t["y"], reach, 0.)])
            self.road.go(me, TURNS[self.turn][0] * 99, TURNS[self.turn][1] * 99, speed)
        else:
            if self.stay is not None and self.stay <= 0:
                self.stay = None
            if d > reach - 10:
                self.road.chase(me, t["x"], t["y"], min(speed, d))
        self.x, self.y = me["x"], me["y"]


def upgraded(unit: dict, attack: int, armor: int, lines) -> dict:
    """업그레이드를 마친 유닛. 단계마다 무기는 표의 더하기 값, 방어력은 1 오른다. 파는 계열(lines)이 다르면 그대로다."""
    out = dict(unit, armor=unit["armor"] + armor * (unit["armor_line"] == lines[1]))
    for kind in ("ground", "air"):
        if out[kind] and unit["line"] == lines[0]:
            out[kind] = dict(out[kind], dmg=out[kind]["dmg"] + attack * unit["bonus"][kind])
    return out


def battle(plan: dict, fight: dict, skill: str, counts: dict, attack: int, armor: int, seed: int):
    """이겼는가, 역할마다 살아남은 수, 걸린 초. fight 는 rules.fights 의 한 줄이다."""
    rng = random.Random(seed)
    grid, units, spots, roles = plan["grid"], plan["units"], plan["spots"], plan["roles"]
    names, size = list(spots), (len(grid[0]) * 8, len(grid) * 8)
    lines = [units[plan["squad"][0][0]][k] for k in ("line", "armor_line")]
    fights = [r for r in counts if units[r]["ground"] or units[r]["air"]]      # 거들기만 하는 유닛(탐지, 치료)은 세지 않는다
    road = None
    if not all(units[r]["flyer"] for r in fights):
        road = ROADS.get(id(grid))
        if not road or road.grid is not grid:
            road = ROADS[id(grid)] = Road(grid)
    squad = Squad([dict(upgraded(units[r], attack, armor, lines), role=r) for r in fights for _ in range(counts[r])], plan["start"], skill, rng, road)

    def advance(f, x, y):
        if road and not f["flyer"]:
            road.chase(f, x, y, f["speed"] * STEP)
        else:
            _walk(f, x, y, f["speed"] * STEP, grid)
    middle = spots.get(rules.CENTER) or spots[names[0]]
    order = {r: i for i, r in enumerate(r for r, s in roles.items() if s.get("move") == "roam" and not s.get("fixed"))}

    def born(role, x, y):
        return dict(units[role], x=x + rng.uniform(-60, 60), y=y + rng.uniform(-60, 60), wait=0, role=role,
                    goal={"chase": plan["start"], "guard": middle}.get(roles[role]["move"], (x, y)))
    alive = [born(role, *spots[at]) for role, n, at in rules.spread(fight["first"], spots) for _ in range(n)]
    boss, waves, win = fight["boss"], list(fight["waves"]), fight["win"]
    lord = next((f for f in alive if boss and f["role"] == boss["role"]), None)
    tricks = [dict(k, clock=0, turns=rules.turns(k.get("every", 0)), half=k.get("size", 0) * 16) for k in (boss["gimmicks"] if boss else ())]
    until = win.get("seconds") or fight["limit"]
    frame, won = 0, False
    while frame < max(LIMIT, (until or 0) * 24 + 48):
        squad.act(alive, size, grid)
        alive = [f for f in alive if f["hp"] > 0]
        ours = [u for u in squad.units if u["hp"] > 0]
        turn, squad.fear = frame // TURN, None
        if waves and ("seconds" in waves[0][0] and turn >= rules.turns(waves[0][0]["seconds"]) or len(alive) <= waves[0][0].get("left", -1)):
            alive += [born(role, *spots[at]) for role, n, at in rules.spread(waves.pop(0)[1], spots) for _ in range(n)]
        if win["kind"] == "survive":
            won = turn >= rules.turns(win["seconds"])
        else:
            won = not waves and not any(win["kind"] == "kill" or f["role"] == win["role"] for f in alive)
        if won or not ours or fight["limit"] and turn >= rules.turns(fight["limit"]):
            break
        if turn % rules.PATROL == 0:        # 트리거처럼 종류마다 다른 자리로 보낸다
            roll = rng.randrange(8)
            for f in alive:
                if f["role"] in order:
                    path = roles[f["role"]].get("path") or names
                    f["goal"] = spots[path[(roll + order[f["role"]]) % len(path)]]
        if turn % rules.CHASE == 0:
            for f in alive:
                if roles[f["role"]]["move"] == "chase":
                    f["goal"] = (squad.x, squad.y)
        for k in tricks if lord and lord["hp"] > 0 else ():
            kind, every, half = k["kind"], k["turns"], k["half"]
            k["clock"] += 1
            if kind == "touch":
                squad.fear = (lord["x"], lord["y"], half + 45)
                for u in ours:
                    if abs(u["x"] - lord["x"]) < half and abs(u["y"] - lord["y"]) < half:
                        u["hp"] = 0
            elif kind == "pulse":
                if k["clock"] % every == 1:
                    lord["hp"] = lord["full"] * k["percents"][k["clock"] // every % len(k["percents"])] / 100
            elif kind == "shield":
                lord["safe"] = k["clock"] >= every - rules.turns(k["seconds"])
            elif kind == "strike" and k["clock"] == every - rules.WARN:
                k["mark"] = (squad.x, squad.y)
                if squad.dodge and alive:   # 자리가 찍히면 가까운 적의 반대쪽으로 비켜난다
                    near = min(alive, key=lambda f: (f["x"] - squad.x) ** 2 + (f["y"] - squad.y) ** 2)
                    far = math.hypot(squad.x - near["x"], squad.y - near["y"]) or 1
                    squad.flee = (((squad.x - near["x"]) / far, (squad.y - near["y"]) / far), rules.WARN * TURN + 4)
            if kind in ("summon", "strike", "blink", "shield") and k["clock"] >= every:
                k["clock"] = 0
                if kind == "summon" and sum(f["role"] == k["foe"][0] for f in alive) < k["max"]:
                    alive += [born(k["foe"][0], lord["x"], lord["y"]) for _ in range(k["foe"][1])]
                elif kind == "strike" and "mark" in k:
                    hit = [u for u in ours if abs(u["x"] - k["mark"][0]) < half and abs(u["y"] - k["mark"][1]) < half]
                    for u in hit[:k["most"]]:
                        u["hp"] = 0
                elif kind == "blink":
                    lord["x"], lord["y"] = spots[names[rng.randrange(8) % len(names)]]
                elif kind == "shield":
                    lord["safe"] = False
        _mend(alive, plan["rules"]["energy"] == "full", grid)
        for f in alive:
            f["wait"] -= STEP
            can = ours if len(squad.kinds) == 1 and f[squad.kinds[0]] else [u for u in ours if f["air" if u["flyer"] else "ground"]]
            if not can:
                if not f.get("busy") and math.hypot(f["x"] - f["goal"][0], f["y"] - f["goal"][1]) > 60:
                    advance(f, *f["goal"])
                continue
            t = min(can, key=lambda u: (u["x"] - f["x"]) ** 2 + (u["y"] - f["y"]) ** 2)
            gap, g = _gap(f, t), f["air" if t["flyer"] else "ground"]
            if gap <= g["range"] + (6 if f["suicide"] else 0):
                if f["wait"] <= 0 and t["hp"] > 0:
                    _shoot(g, t, ours)
                    f["wait"] = g["cd"]
                    if f["suicide"]:
                        f["hp"] = 0
            elif f["speed"] and f["wait"] <= max(0, g["cd"] - 8):
                goal = (t["x"], t["y"]) if gap < f["sight"] and roles[f["role"]]["move"] != "hold" else f["goal"]
                advance(f, *goal)
        if frame % (STEP * 3) == 0:
            for i, f in enumerate(alive):   # 서로 겹치지 않게 민다
                if f["fixed"]:
                    continue
                for o in alive[i + 1:]:
                    if f["flyer"] == o["flyer"]:
                        dx, dy = f["x"] - o["x"], f["y"] - o["y"]
                        if abs(dx) + abs(dy) < f["r"] + o["r"]:
                            k = .5 if abs(dx) + abs(dy) > .1 else 0
                            _walk(f, f["x"] + (dx or 1) * k, f["y"] + dy * k, 8, grid)
        alive = [f for f in alive if f["hp"] > 0]
        frame += STEP
    left = {r: sum(1 for u in squad.units if u["hp"] > 0 and u["role"] == r) if r in fights else counts[r] for r in counts}
    return won, left, frame / 23.8


# --- 한 판 ---

ROADS: dict[int, Road] = {}
RUNS = 60                                   # 손마다 이만큼 한 판을 처음부터 끝까지 한다


class Pool:
    """같은 싸움은 몇 번만 실제로 모의하고, 그 뒤로는 그 결과들 가운데서 뽑는다."""

    def __init__(self, plan: dict, seeds: int):
        self.plan, self.seeds, self.seen = plan, seeds, {}

    def fight(self, k: int, hand: str, counts: dict, attack: int, armor: int, rng) -> tuple:
        attack, armor = attack // 2 * 2, armor // 2 * 2       # 두 단계씩 묶어 센다
        got = self.seen.setdefault((k, hand, tuple(counts.items()), attack, armor), [])
        if len(got) < self.seeds:
            got.append(battle(self.plan, self.plan["fights"][k], hand, counts, attack, armor, len(got) * 101 + k * 7 + 1))
            return got[-1]
        return rng.choice(got)

    def rate(self, k: int, hand: str) -> tuple[float, float] | None:
        """이 손이 이 싸움을 이긴 비율과 걸린 초. 한 번도 안 만났으면 None."""
        runs = [x for (i, h, *_), v in self.seen.items() if (i, h) == (k, hand) for x in v]
        return (sum(x[0] for x in runs) / len(runs), sum(x[2] for x in runs) / len(runs)) if runs else None


def campaign(plan: dict, pool: Pool, hand: str, seed: int) -> dict:
    """처음부터 끝까지 한 판. 설계의 순서, 보상, 업그레이드 값, 편대를 다시 받는 법을 그대로 따른다."""
    rng, rule, fights, shop = random.Random(seed * 7919 + 1), plan["rules"], plan["fights"], plan["upgrades"]
    levels, bosses = plan["levels"], plan["bosses"]
    index = {f["id"]: k for k, f in enumerate(fights)}
    pack, first = dict(plan["squad"]), plan["squad"][0][0]
    have = {"life": plan["lives"], "ore": 0, "squad": 0}
    stage, stars, last, count, up, secs, owned = 1, 0, None, 0, [shop["start"]] * 2 if shop else [0, 0], float(rule["intro"]), None
    used = set()                            # 이미 나온 번호와, 첫 보상을 준 보스
    lots = [] if isinstance(rule["order"], list) else rules.lots(plan)

    def gain(kind, n):
        have[kind] += n
        if kind == "squad" and owned:
            owned[first] += n
    while stage <= plan["goal"] and have["life"] > 0 and count < 300:
        if isinstance(rule["order"], list):
            k = index[rule["order"][(stage - 1) % len(rule["order"])]]
        else:
            forced = bosses and (rule["boss_from"] and stage >= rule["boss_from"] or rule["lives_cap"] and have["life"] >= rule["lives_cap"])
            n = len(levels) + 1 if forced else rng.choices([n for n, _w in lots], [w for _n, w in lots])[0]
            if n == 0:
                got = rng.choices(plan["gift"]["rewards"], [g["weight"] for g in plan["gift"]["rewards"]])[0]
                gain(got["give"], got["count"])
                secs += 3
                continue
            if rule["order"] == "no_repeat" and n == last and n <= len(levels):
                continue
            if rule["order"] == "once" and n <= len(levels):
                if n in used:
                    continue
                used.add(n)
            last, stars = n, stars + n
            if plan["stars"] and stars >= plan["stars"]:
                stars = 0
                gain("ore", 1)
            k = len(levels) + rng.choices(range(len(bosses)), [b["weight"] for b in bosses])[0] if n > len(levels) else n - 1
        while shop:                         # 공격과 방어를 번갈아, 살 수 있는 만큼 산다
            open_ = [i for i, line in enumerate(("attack", "armor")) if up[i] < shop[line] and (i or hand not in ONLY_ARMOR or not shop["armor"])]
            i = min(open_, key=lambda i: up[i], default=None)
            price = shop["cost"] + shop["step"] * up[i] if i is not None else None
            if price is None or have["ore"] < price:
                break
            have["ore"] -= price
            up[i] += 1
        if not owned:
            owned = dict(pack, **{first: pack[first] + min(have["squad"], rules.MAX_EXTRA)})
        won, left, took = pool.fight(k, hand, owned, *up, rng)
        count, secs = count + 1, secs + took + rules.overhead(plan)
        if won:
            stage += 1
            owned = {r: n for r, n in left.items()} if rule["refill"] != "new" and any(left.values()) else None
            for kind, n in () if fights[k]["once"] and fights[k]["id"] in used else fights[k]["reward"].items():
                gain(kind, n)
            used |= {fights[k]["id"]}
        else:
            have["life"] -= 1
            owned = None
    return {"clear": stage > plan["goal"], "stage": stage, "fights": count, "minutes": secs / 60, "upgrades": sum(up) - 2 * (shop or rules.SHOP)["start"]}


def study(plan: dict, seeds: int = 3, hands=None) -> dict:
    """손마다 {"clear", "stage", "fights", "minutes", "upgrades", "longest", "rates"}. 같은 설계는 다시 셈하지 않는다."""
    hands = list(hands or [*SKILLS, *ONLY_ARMOR])
    with open(os.path.realpath(__file__), "rb") as f, open(os.path.realpath(rules.__file__), "rb") as g:
        key = hashlib.sha256(f.read() + g.read())
    key.update(json.dumps([plan, seeds], sort_keys=True, default=lambda b: b.hex()).encode())
    cache = os.path.join(tempfile.gettempdir(), f"random-level-control-{key.hexdigest()[:20]}.json")
    got = {}
    if os.path.exists(cache):
        with open(cache, encoding="utf-8") as f:
            got = json.load(f)
    pool, todo = Pool(plan, seeds), [h for h in hands if h not in got]
    runs = RUNS if plan["rules"]["refill"] == "new" else RUNS // 3         # 이어 가면 편대 수가 매번 달라 되쓸 싸움이 적다
    for hand in todo:
        games = [campaign(plan, pool, hand, s) for s in range(runs)]
        mean = {k: sum(g[k] for g in games) / runs for k in games[0]}
        for k in range(len(plan["fights"]) if hand == "skilled" else 0):      # 한 번도 안 만난 싸움도 깰 수 있는지 본다
            if not pool.rate(k, hand):
                for s in range(seeds):
                    pool.fight(k, hand, dict(plan["squad"]), 2, 2, random.Random(s))
        got[hand] = {**mean, "longest": sorted(g["minutes"] for g in games)[int(runs * .9)],
                     "rates": [pool.rate(k, hand) for k in range(len(plan["fights"]))]}
    if todo:
        with open(cache + str(os.getpid()), "w", encoding="utf-8") as f:
            json.dump(got, f)
        os.replace(f.name, cache)
    return {h: got[h] for h in hands}


def report(plan: dict, got: dict) -> str:
    """손마다 번호별 이긴 비율과 끝까지 깬 비율."""
    rows = ["게임이 아니라 근사다. 칸은 한 판을 이어서 하며 만났을 때 이긴 % 와 걸린 초. - 는 거기까지 못 갔다는 뜻이다.", "",
            "번호 | " + " | ".join(got)]
    for k, f in enumerate(plan["fights"]):
        cell = lambda x: f"{100 * x[0]:.0f}% {x[1]:.0f}초" if x else "-"
        rows.append(f"{f['n'] if f['kind'] == 'levels' else '보스'} {f['id']} | " + " | ".join(cell(got[h]["rates"][k]) for h in got))
    rows += ["", "손 | 끝까지 깬 % | 닿은 단계 | 싸움 수 | 분 | 업그레이드"]
    rows += [f"{h} | {100 * s['clear']:.0f} | {s['stage']:.1f} | {s['fights']:.0f} | {s['minutes']:.0f} | {s['upgrades']:.1f}" for h, s in got.items()]
    return "\n".join(rows)
