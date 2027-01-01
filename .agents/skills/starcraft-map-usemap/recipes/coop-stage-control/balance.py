"""단계가 깰 수 있는 구성인지, 고르는 것이 결과를 바꾸는지 숫자로 따진다.

게임을 돌리는 것이 아니라 근사다. 설계의 지형 위에서 사람은 몇 프레임마다 한 번씩 판단해
쏘거나 빠지고, 적은 적힌 대로(순찰, 추격, 제자리, 묻힘) 움직인다고 본다. 시야·투사체 비행·범위 피해·저그 체력
회복·높이 차이는 넣지 않았다. 능력치는 설치본(units.dat·weapons.dat)에서 읽는다.
"""
from __future__ import annotations

import math
import random
import re

import unit_facts

EXTRA = ("speed", "range")

# 걷기 동작이 iscript 로 정해지는 유닛은 units.dat 에 속도가 없다(값 1). 그런 유닛은
# "오버로드의 몇 배" 라는 비공식 측정표(staredit.net/209894, 가속 포함 열)를 설치본의
# 오버로드 속도에 곱한다. 설치본에 값이 있는 벌처·드론과 맞춰 보면 차이가 1% 안쪽이다.
# 열쇠는 flingy 번호라 같은 몸을 쓰는 영웅도 함께 잡힌다.
SPEED_X = {78: 4.84, 73: 4.84, 74: 4.84, 77: 4.84, 75: 5.50, 15: 6.37, 8: 4.32,
           14: 6.37, 1: 7.12, 2: 7.12, 49: 4.65, 40: 6.05}
OVERLORD = "42"
MULT = {1: (.5, .75, 1.), 2: (1., .5, .25), 3: (1., 1., 1.), 4: (1., 1., 1.)}
RADIUS = {0: 14, 1: 9, 2: 14, 3: 18}   # 덩치별 대략의 반지름(픽셀)
ALWAYS_FAST = {"Hunter Killer (Hydralisk)", "Fenix (Zealot)"}   # 속업이 처음부터 붙은 영웅 (같은 곳)
HANGAR = {"Protoss Carrier": 4, "Gantrithor (Carrier)": 8}      # 한꺼번에 쏘는 인터셉터 수. 나머지 사실은 모두 unit_facts 에서 읽는다


def weapon(stats: dict, unit_id: int) -> dict | None:
    """지상 무기가 든 항목. 골리앗처럼 무기가 포탑에 있으면 포탑을 준다."""
    row = stats[str(unit_id)]
    if row["ground_weapon"] != 130:
        return row
    sub = stats.get(str(row["subunit1"]))
    return sub if sub and sub["ground_weapon"] != 130 else None


def gun_of(stats: dict, unit_id: int) -> dict | None:
    """강화와 능력치를 적을 무기 하나. 땅 무기가 먼저고, 없으면 하늘 무기다. {number, damage, bonus, upgrade}."""
    name = stats[str(unit_id)]["name"]
    for kind in ("ground", "air"):
        gun = unit_facts.gun(name, kind)
        if gun:
            return {"number": gun["weapon"], "damage": gun["damage"], "bonus": gun["bonus"],
                    "upgrade": unit_facts.table()[gun["owner"]][f"{kind}_dmg_upgrade"]}
    return None


def armed(name: str, kind: str, custom: dict, up: int, longer: int = 0) -> dict | None:
    """unit_facts 에서 읽은 무기를 싸움에 쓰는 꼴로 바꾼다."""
    gun = unit_facts.gun(name, kind)
    return gun and {"dmg": custom.get("damage", gun["damage"]) + custom.get("bonus", gun["bonus"]) * up, "type": gun["type"],
                    "hits": gun["hits"] * HANGAR.get(name, 1), "range": gun["range"] + longer, "cd": gun["cooldown"]}


def fighter(stats: dict, unit_id: int, custom: dict | None = None,
            weapon_up: int = 0, armor_up: int = 0, faster: float = 1, longer: int = 0) -> dict:
    row, gun = stats[str(unit_id)], weapon(stats, unit_id)
    custom = custom or {}
    if row["speed"] > 1 and not row["flyer"]:
        speed = row["speed"] / 256
    elif row["flingy"] in SPEED_X:
        speed = SPEED_X[row["flingy"]] * stats[OVERLORD]["speed"] / 256
    else:
        speed = unit_facts.pace(row["name"], faster > 1)
    if speed and (row["speed"] > 1 and not row["flyer"] or row["flingy"] in SPEED_X):
        speed *= 1.5 if row["name"] in ALWAYS_FAST else faster
    # 땅 무기는 펼쳐 적고 하늘 무기는 up 에 둔다. 못 때리는 쪽은 사거리가 없다
    down = {"dmg": custom.get("damage", gun["ground_damage"]) + custom.get("bonus", gun["ground_bonus"]) * weapon_up,
            "type": gun["ground_dmg_type"], "hits": max(gun["ground_hits"], 1),
            "range": gun["ground_range"] + longer, "cd": gun["ground_cooldown"]} if gun else armed(row["name"], "ground", custom, weapon_up, longer)
    return {"name": row["name"], "speed": speed, "r": RADIUS[row["size"]],
            "size": max(row["size"], 1), "hp": custom.get("hp", row["hp"]),
            "sh": custom.get("shields", row["shields"]),
            "armor": custom.get("armor", row["armor"]) + armor_up, "fly": row["flyer"], "once": row["name"] in unit_facts.DIES,
            "up": armed(row["name"], "air", custom, weapon_up), **(down or {"range": None})}


def reach(attacker: dict, target: dict) -> dict | None:
    """target 을 때리는 무기. 못 때리면 None."""
    if target["fly"]:
        return attacker["up"]
    return attacker if attacker["range"] is not None else None


def damage(attacker: dict, target: dict) -> float:
    """attacker 는 무기의 값이다. 체력에 드는 한 발. (피해 − 방어) × 형태 배율, 바닥은 0.5."""
    one = (attacker["dmg"] - target["armor"]) * MULT[attacker["type"]][target["size"] - 1]
    return max(.5, one)


def hit(attacker: dict, target: dict) -> None:
    attacker = reach(attacker, target)
    for _ in range(attacker["hits"]):
        raw = attacker["dmg"]
        soak = min(target["sh"], raw)          # 실드에는 배율도 방어력도 안 걸린다
        target["sh"] -= soak
        if raw > soak:
            target["hp"] -= max(.5, damage(attacker, target) * (raw - soak) / raw)


# 솜씨: (한 번 쏠 때 멈춰 있는 프레임, 다시 판단하기까지 걸리는 프레임)
WINS = {"아주 쉬움": (.85, 1.), "쉬움": (.6, 1.), "보통": (.35, .8), "어려움": (.12, .45), "아주 어려움": (.03, .2), "극악": (0., .06)}
SKILLS = {"잘함": (4, 4), "보통": (8, 8), "서툶": (12, 14)}
CYCLE = 31                # 트리거가 한 바퀴 도는 프레임
NOTICE = 256              # 적이 가까운 사람을 스스로 무는 거리(픽셀)
FPS = 23.8
TURNS = [(math.cos(k * math.pi / 8), math.sin(k * math.pi / 8)) for k in range(16)]
FAR = 640                 # 달아날 때 내다보는 거리의 끝(픽셀)
LIMIT = int(FPS * 300)


class World:
    """걷는 칸 격자와 길찾기. 같은 물음이 되풀이되므로 답을 모아 둔다."""

    def __init__(self, walk: list[list[bool]]):
        self.walk, self.h, self.w = walk, len(walk), len(walk[0])
        self._sky = None
        self._shore: dict = {}
        self._free: dict = {}
        self._clear: dict = {}
        self._field: dict = {}
        self.near = {(x, y): list(self.around(x, y)) for y in range(self.h) for x in range(self.w)
                     if walk[y][x]}

    @property
    def sky(self) -> World:
        """벽이 없는 같은 크기의 땅. 나는 유닛은 여기서 움직인다."""
        if self._sky is None:
            self._sky = World([[True] * self.w for _ in range(self.h)])
        return self._sky

    def open(self, x: float, y: float) -> bool:
        tx, ty = int(x // 32), int(y // 32)
        return 0 <= tx < self.w and 0 <= ty < self.h and self.walk[ty][tx]

    def free(self, x: float, y: float, turn: int) -> float:
        """그 방향으로 벽에 닿기까지의 거리."""
        key = (int(x // 16), int(y // 16), turn)
        if key not in self._free:
            # 반 칸의 가운데에서 잰다. 먼저 물은 유닛의 자리에서 재면 잰 차례에 따라 결과가 달라진다.
            x, y, (dx, dy) = key[0] * 16 + 8, key[1] * 16 + 8, TURNS[turn]
            d = 16
            while d < FAR and self.open(x + dx * d, y + dy * d):
                d += 16
            self._free[key] = max(0, d - 24)
        return self._free[key]

    def slide(self, x: float, y: float, turn: int, want: float) -> tuple[float, float, float]:
        """그 방향으로 want 만큼 갈 때 닿는 곳과 못 간 거리. 벽에 닿으면 벽을 따라간다."""
        cx, cy = TURNS[turn]
        go = min(want, self.free(x, y, turn))
        x, y, rest = x + cx * go, y + cy * go, want - go
        if rest <= 0:
            return x, y, 0.
        ax, ay = abs(cx) * rest, abs(cy) * rest
        sx = min(ax, self.free(x, y, 0 if cx > 0 else 8)) if ax > 1 else 0.
        sy = min(ay, self.free(x, y, 4 if cy > 0 else 12)) if ay > 1 else 0.
        if sx >= sy:
            return x + math.copysign(sx, cx), y, max(ay, ax - sx)
        return x, y + math.copysign(sy, cy), max(ax, ay - sy)

    def clear(self, a: tuple, b: tuple) -> bool:
        """두 칸 사이에 벽이 없는가."""
        key = (a, b) if a < b else (b, a)
        if key not in self._clear:
            n = 2 * max(abs(a[0] - b[0]), abs(a[1] - b[1])) or 1
            self._clear[key] = all(
                self.walk[int(a[1] + .5 + (b[1] - a[1]) * k / n)][int(a[0] + .5 + (b[0] - a[0]) * k / n)]
                for k in range(n + 1))
        return self._clear[key]

    def field(self, goal: tuple) -> dict:
        """goal 까지 남은 칸 수. 모서리를 가로지르지 않는다."""
        if goal not in self._field:
            far, edge, step = {goal: 0}, [goal], 0
            while edge:
                step += 1
                after = []
                for c in edge:
                    for n in self.near[c]:
                        if n not in far:
                            far[n] = step
                            after.append(n)
                edge = after
            self._field[goal] = far
        return self._field[goal]

    def shore(self, c: tuple) -> tuple:
        """c 에서 가장 가까운 걷는 칸."""
        if c not in self._shore:
            self._shore[c] = min(self.near, key=lambda n: ((n[0] - c[0]) ** 2 + (n[1] - c[1]) ** 2, n))
        return self._shore[c]

    def around(self, x: int, y: int):
        ok = lambda a, b: 0 <= a < self.w and 0 <= b < self.h and self.walk[b][a]
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            if ok(x + dx, y + dy) and ok(x + dx, y) and ok(x, y + dy):
                yield x + dx, y + dy

    def chase(self, me: dict, to: dict, step: float) -> None:
        """벽을 돌아 to 쪽으로 step 만큼 간다."""
        a = (int(me["x"] // 32), int(me["y"] // 32))
        b = (int(to["x"] // 32), int(to["y"] // 32))
        gx, gy = to["x"], to["y"]
        if b not in self.near:                  # 물 위에 뜬 유닛을 쫓을 때는 가장 가까운 물가로 간다
            b = self.shore(b)
            gx, gy = b[0] * 32 + 16, b[1] * 32 + 16
        if not self.clear(a, b):
            far = self.field(b)
            near = min(self.near[a], default=None, key=lambda c: (
                far.get(c, 9999), (c[0] - b[0]) ** 2 + (c[1] - b[1]) ** 2))
            if near:
                gx, gy = near[0] * 32 + 16, near[1] * 32 + 16
        dist = math.hypot(gx - me["x"], gy - me["y"]) or 1
        self.go(me, (gx - me["x"]) / dist * step, (gy - me["y"]) / dist * step)

    def go(self, me: dict, dx: float, dy: float) -> None:
        """막히면 벽을 따라 미끄러진다."""
        x, y = me["x"], me["y"]
        for nx, ny in ((x + dx, y + dy), (x + dx, y), (x, y + dy)):
            if self.open(nx, ny):
                me["x"], me["y"] = nx, ny
                return


def heading(world: World, me: dict, foes: list[dict]) -> int:
    """적과 벽에서 가장 멀어지는 방향의 번호."""
    best, turn, far = None, 0, (me["range"] if me["range"] is not None else me["up"]["range"]) + 60
    near = [(f["x"], f["y"], f["r"] + me["r"], f["speed"] * .6) for f in foes]
    for k, (cx, cy) in enumerate(TURNS):
        score = 0.
        for look in (12, 40):
            want = me["speed"] * look
            px, py, lost = world.slide(me["x"], me["y"], k, want)
            close = min(math.hypot(x - px, y - py) - r - s * look for x, y, r, s in near)
            # 사거리 밖으로 너무 달아나면 다시 돌아오느라 못 쏜다.
            score += min(close, far) - lost * 1.5
        if best is None or score > best:
            best, turn = score, k
    return turn


def fight(world: World, team: list[dict], groups: list[tuple], spots: dict, start: str, goal: dict, skill, stand: bool,
          seed: int) -> tuple[bool, float, int, int]:
    """(깼는가, 산 사람의 남은 체력 비율, 걸린 프레임, 산 사람 수). 끝이 안 나면 프레임이 LIMIT 이다.

    groups 는 [(언제, [(역할, 능력치, 나오는 자리, 움직임)])] 이다. stand 면 빠지지 않고 제자리에서 쏘기만 한다.
    """
    rng = random.Random(seed)
    pause, react = skill
    here, foes, sent, prey = spots[start], [], 0, 0
    over = world.sky if any(f["fly"] for f in [*team, *(row[1] for _, rows in groups for row in rows)]) else world
    place = lambda f: over if f["fly"] else world               # 나는 유닛에는 벽이 없다
    until = round(goal["seconds"] * FPS) if goal["kind"] == "survive" else LIMIT
    aim = goal.get("role")

    def near_open(x, y, spread, world=world):
        for _ in range(20):
            px, py = x + rng.uniform(-spread, spread), y + rng.uniform(-spread, spread)
            if world.open(px, py):
                return px, py
        return x, y

    crew = []
    for i, m in enumerate(team):
        x, y = here if i == 0 else near_open(*here, 60, place(m))
        crew.append(dict(m, x=x, y=y, ready=0, still=0, go=None, think=rng.randrange(react) + 1))
    team = crew
    for frame in range(LIMIT):
        # 다음 떼는 앞의 떼가 나온 뒤에만 온다. 트리거도 차례대로 보낸다.
        while sent < len(groups):
            when, rows = groups[sent]
            if when and (frame < when.get("seconds", 0) * FPS or len(foes) > when.get("left", 999)):
                break
            for role, f, spot, how in rows:
                spread = 16 * math.sqrt(len(rows)) + 16
                x, y = near_open(*spots[spot], spread, place(f))
                foes.append(dict(f, x=x, y=y, role=role, how=how, wait=0, hot=False, leg=0, speed=0 if how == "burrow" else f["speed"],
                                 ends=(here, spots[spot]), range=192 if how == "burrow" else f["range"]))
            mixed = over is not world or any(f["range"] is None for f in foes)
            sent += 1
        for me in team:
            if me["hp"] <= 0 or not foes:
                continue
            if me["still"] > 0:
                me["still"] -= 1
                continue
            # 사람은 기계처럼 일정하지 않다. 흔들지 않으면 박자가 맞는 우연이 생긴다.
            think = frame >= me["think"]
            if think:
                me["think"] = frame + rng.randint(react // 2, react + react // 2)
            if stand or think or me["go"] in ("shot", "attack"):
                x, y = me["x"], me["y"]
                far = lambda f: math.hypot(f["x"] - x, f["y"] - y) - f["r"]
                mine = [f for f in foes if reach(me, f)] if mixed else foes
                if not mine:                                    # 때릴 수 있는 적이 없으면 달아나기만 한다
                    me["go"] = heading(place(me), me, foes) if not stand else None
                    continue
                near = min(mine, key=far)
                if aim and near["role"] != aim:                 # 잡아야 할 적이 사거리에 들면 그것부터 쏜다
                    near = min((f for f in mine if f["role"] == aim and far(f) - me["r"] <= reach(me, f)["range"]), key=far, default=near)
                gap, arm = far(near) - me["r"], reach(me, near)
                # 공격 명령을 내려 두면 사거리에 닿는 대로 저절로 쏜다. 늦는 것은 다시
                # 공격을 누르는 때와 달아나는 방향을 고치는 때다.
                if stand or me["go"] == "attack" or (think and me["go"] != "shot"
                                                     and frame + 4 >= me["ready"]):
                    if frame >= me["ready"] and gap <= arm["range"]:
                        hit(me, near)
                        foes = [f for f in foes if f["hp"] > 0]
                        me["ready"], me["go"] = frame + arm["cd"], "shot"
                        me["still"] = rng.randint(pause // 2, pause + pause // 2)
                    elif gap > arm["range"] and not stand and goal["kind"] != "survive":
                        me["go"] = "attack"
                        place(me).chase(me, near, me["speed"])
                    elif goal["kind"] == "survive":
                        me["go"] = None
                    continue
                close = [f for f in foes if abs(f["x"] - x) < 420 and abs(f["y"] - y) < 420] or [near]
                # 떼가 크면 가까운 것만 본다. 뒤에 선 것은 달아날 길을 바꾸지 않는다.
                me["go"] = heading(place(me), me, sorted(close, key=far)[:12] if len(close) > 12 else close)
            if isinstance(me["go"], int):
                cx, cy = TURNS[me["go"]]
                place(me).go(me, cx * me["speed"], cy * me["speed"])
        alive = [m for m in team if m["hp"] > 0]
        if frame % (CYCLE * 3) == 0 and alive:                  # 쫓는 적은 몇 초마다 다음 사람을 노린다
            prey = (prey + 1) % len(alive)
        for f in foes:
            f["wait"] = max(0, f["wait"] - 1)
            if not alive:
                break
            able = [m for m in alive if reach(f, m)] if mixed else alive
            if not able:                                        # 아무도 못 때리는 적은 길만 오간다
                if f["how"] == "patrol" and f["speed"]:
                    goal_x, goal_y = f["ends"][f["leg"]]
                    if math.hypot(goal_x - f["x"], goal_y - f["y"]) < 64:
                        f["leg"] ^= 1
                    place(f).chase(f, dict(x=goal_x, y=goal_y), f["speed"])
                continue
            me = able[0] if len(able) == 1 else min(
                able, key=lambda m: math.hypot(m["x"] - f["x"], m["y"] - f["y"]))
            dist = math.hypot(me["x"] - f["x"], me["y"] - f["y"])
            f["hot"] = dist < (NOTICE * 1.5 if f["hot"] else NOTICE)
            still = f["how"] == "burrow"
            arm = reach(f, me)
            if dist - f["r"] - me["r"] <= arm["range"]:
                if f["wait"] <= 0:
                    hit(f, me)
                    f["wait"] = arm["cd"]
                    if f["once"]:
                        f["hp"] = 0
                    if me["hp"] <= 0:
                        alive = [m for m in alive if m["hp"] > 0]
            elif still or f["how"] == "hold" and not f["hot"]:
                continue
            elif not f["hot"] and f["how"] == "patrol":
                goal_x, goal_y = f["ends"][f["leg"]]
                if math.hypot(goal_x - f["x"], goal_y - f["y"]) < 64:
                    f["leg"] ^= 1
                place(f).chase(f, dict(x=goal_x, y=goal_y), f["speed"])
            elif f["wait"] <= max(0, arm["cd"] - 8):   # 쏘고 나서 잠깐 멈췄다 쫓는다
                place(f).chase(f, me if f["hot"] else able[prey % len(able)], f["speed"])
        if any(f["once"] for f in foes):
            foes = [f for f in foes if f["hp"] > 0]
        if frame % 3 == 0:
            spread_out(world, [f for f in foes if not f["fly"]] if mixed else foes)     # 나는 유닛은 겹친다
        done = frame >= until if goal["kind"] == "survive" else sent == len(groups) and not foes or bool(
            aim and not any(f["role"] == aim for f in foes) and all(aim not in [r[0] for r in rows] for _, rows in groups[sent:]))
        if done and alive or not alive and not foes and sent == len(groups):
            return True, sum(m["hp"] / m["full"] for m in alive) / max(1, len(alive)), frame, len(alive)
        if not alive:
            return False, 0., frame, 0
    return False, 0., LIMIT, 0


def spread_out(world: World, foes: list[dict]) -> None:
    """서로 겹치지 않게 민다. 가로로 줄 세워 가까운 짝만 본다."""
    row = sorted(foes, key=lambda f: f["x"])
    for i, f in enumerate(row):
        for g in row[i + 1:]:
            if g["x"] - f["x"] > 36:
                break
            dx, dy, over = f["x"] - g["x"], f["y"] - g["y"], f["r"] + g["r"]
            if abs(dy) < over:
                d = math.hypot(dx, dy) or 1
                if d < over:
                    px, py = dx / d * (over - d) / 2, dy / d * (over - d) / 2
                    f["how"] == "burrow" or world.go(f, px, py)
                    g["how"] == "burrow" or world.go(g, -px, -py)


# --- 강화를 어떻게 고르느냐에 따라 견주기 ---

def price(line: dict, level: int) -> int:
    """지금 level 단계일 때 한 단계 더 올리는 값."""
    return line["price"] + line["step"] * level


def spend(lines: list, have: tuple, ore: int) -> set:
    """돈을 쓸 수 있는 데까지 쓴 (강화 단계들, 남은 돈)과, 하나도 안 쓰고 모은 것."""
    done, edge = {(have, ore)}, {(have, ore)}
    while edge:
        after = set()
        for levels, left in edge:
            more = [(levels[:k] + (v + 1,) + levels[k + 1:], left - price(lines[k], v)) for k, v in enumerate(levels)
                    if v < lines[k]["max"] and price(lines[k], v) <= left]
            after |= set(more)
            if not more:
                done.add((levels, left))
        edge = after
    return done


def greedy(lines: list, pay: list, order: list) -> list[tuple]:
    """앞에 적은 것부터 끝까지 올리는 길. pay 는 단계가 열리기 전에 받는 돈이다."""
    have, ore, out = [r["start"] for r in lines], 0, []
    for coin in pay:
        ore += coin
        for k in order:
            while have[k] < lines[k]["max"] and price(lines[k], have[k]) <= ore:
                ore -= price(lines[k], have[k])
                have[k] += 1
            if have[k] < lines[k]["max"]:
                break                           # 다음 것을 사느라 이것이 늦어지지 않게 모은다
        out.append(tuple(have))
    return out


class Arena:
    """한 설계의 싸움을 겨루고 결과를 모아 둔다."""

    def __init__(self, stats: dict, design: dict, ids: dict, walk, extra):
        """extra(유닛 이름, 강화 갈래) 는 (속도 배, 늘어나는 사거리) 를 준다."""
        import design as plan
        self.stats, self.d, self.ids, self.extra = stats, design, ids, extra
        self.lines, self.stages = design["shop"]["lines"], len(design["stages"])
        self.pay = [design["rules"]["start_ore"], *plan.rewards(design)[:-1]]
        self.world, self.spots = World(walk), {k: ((x + w / 2) * 32, (y + h / 2) * 32) for k, (x, y, w, h) in design["places"].items()}
        self.skill, self.people = SKILLS[design["goal"]["skill"]], plan.sizes(design)[0]
        # 사람 수마다, 단계마다 나오는 적. 나오는 수는 트리거와 같은 셈을 쓴다
        self.groups = {n: [[(when, [(f["role"], self.foe(f["role"]), at, f["how"]) for f in rows for at in f["at"] for _ in range(plan.amount(design, f, n))])
                            for when, rows in plan.waves(s)] for s in design["stages"]] for n in range(1, design["players"] + 1)}
        self.runs: dict = {}

    def foe(self, role):
        return fighter(self.stats, self.ids[role], self.d["roles"][role].get("stats"))

    def crew(self, have: tuple, people: int, fit: float) -> list[dict]:
        up, out = {r["kind"]: v for r, v in zip(self.lines, have)}, []
        for seat in self.d["crew"][:people]:
            spec = self.d["roles"][seat["role"]]
            fast = self.extra(spec["unit"], "speed") if up.get("speed") else 1
            long = self.extra(spec["unit"], "range") if up.get("range") else 0
            me = fighter(self.stats, self.ids[seat["role"]], spec.get("stats"), up.get("attack", 0), up.get("armor", 0), fast or 1, long or 0)
            me["full"] = me["hp"]
            me["hp"] *= fit
            out += [me] * seat["count"]
        return out

    def play(self, n, have, people=None, stand=False, seeds=range(6), fit=1.) -> tuple:
        """(이긴 비율, 이긴 판의 남은 체력, 이긴 판의 초, 끝이 안 난 비율)"""
        people, out = people or self.people, []
        for seed in seeds:
            key = (n, have, people, stand, seed, fit)
            if key not in self.runs:
                s = self.d["stages"][n]
                groups = [(when, [(r, dict(f), at, how) for r, f, at, how in rows]) for when, rows in self.groups[people][n]]
                self.runs[key] = fight(self.world, self.crew(have, people, fit), groups, self.spots, s["start"], s["goal"], self.skill, stand, seed)
            out.append(self.runs[key])
        wins = [r for r in out if r[0]]
        k = len(wins) or 1
        return (len(wins) / len(out), sum(r[1] for r in wins) / k, sum(r[2] for r in wins) / k / FPS,
                sum(r[2] >= LIMIT for r in out) / len(out))

    def fit(self, left: float) -> float:
        """다음 단계를 시작할 체력. 단계마다 채우지 않는 맵은 남은 만큼으로 이어진다."""
        return 1. if self.d["rules"]["heal"] else max(.1, round(left, 1))

    def chain(self, way, people=None, stand=False, seeds=16) -> list[tuple]:
        """단계마다의 결과. 뻔한 싸움은 적게 보고, 벌써 질 것이 뻔하면 거기서 멈춘다."""
        out, fit = [], 1.
        for n, have in enumerate(way):
            few = min(8, seeds)
            got = self.play(n, have, people, stand, range(few), fit)
            if 0 < got[0] < 1 and few < seeds:
                got = self.play(n, have, people, stand, range(seeds), fit)
            out.append(got)
            if not got[0]:
                break
            fit = self.fit(got[1])
        return out


def rate(chain: list[tuple], stages: int, lives: int) -> float:
    """목숨이 lives 개 남아 있을 때 끝까지 깰 확률. 지면 그 단계를 다시 한다."""
    if len(chain) < stages:
        return 0.
    now = {lives: 1.}
    for r in chain:
        after: dict = {}
        for left, p in now.items():
            for lost in range(left + 1):
                after[left - lost] = after.get(left - lost, 0) + p * r[0] * (1 - r[0]) ** lost
        now = after
    return sum(now.values())


def best_ways(arena: Arena, lines: list, width: int = 8) -> list:
    """끝까지 깰 확률이 큰 강화 길을 큰 차례로."""
    def scout(n, have, fit):
        # 잴 때와 다른 판을 써야 운 좋은 길을 부풀리지 않는다. 뻔한 싸움은 세 판만 본다.
        seeds = range(900, 903)
        if 0 < arena.play(n, have, seeds=seeds, fit=fit)[0] < 1:
            seeds = range(900, 908)
        got = arena.play(n, have, seeds=seeds, fit=fit)
        return (got[0] * len(seeds) + .3) / (len(seeds) + .6), arena.fit(got[1])

    main = [k for k, r in enumerate(lines) if r["kind"] not in EXTRA]
    even = lambda have: max((have[k] for k in main), default=0) - min((have[k] for k in main), default=0)
    none = tuple(r["start"] for r in lines)
    layer = {(have, ore): (1., [have], 1.) for have, ore in spend(lines, none, arena.pay[0])}
    for n in range(arena.stages):
        after: dict = {}
        for (have, ore), (p, way, fit) in layer.items():
            q, left = scout(n, have, fit)
            for state in spend(lines, have, ore + arena.pay[n + 1]) if n + 1 < arena.stages else [(have, ore)]:
                if state not in after or after[state][0] < p * q:
                    after[state] = (p * q, way + [state[0]] * (n + 1 < arena.stages), left)
        # 고르게 올린 쪽을 조금 더 쳐준다. 확률이 같을 때 막다른 길만 남지 않는다.
        layer = dict(sorted(after.items(), key=lambda x: (-x[1][0], x[0][1], even(x[0][0])))[:width])
    return [list(w) for w in dict.fromkeys(tuple(way) for _, way, _ in sorted(layer.values(), key=lambda x: -x[0]))]


def label(lines: list, have: tuple) -> str:
    return "".join({"attack": "공", "armor": "방", "speed": "속", "range": "사"}[r["kind"]] + str(v) for r, v in zip(lines, have)) or "맨손"


def probe(arena: Arena, n: int, seeds: int = 8) -> str:
    """단계 하나만 본다. 그때까지 받은 돈을 쓴 강화 조합마다 승률."""
    lines, states = [], {(tuple(r["start"] for r in arena.lines), 0)}
    for coin in arena.pay[:n + 1]:
        states = {s for have, ore in states for s in spend(arena.lines, have, ore + coin)}
    for have in sorted({have for have, _ in states}):
        won = arena.play(n, have, seeds=range(seeds))
        lines.append(f"{label(arena.lines, have)}: {won[0]:.0%}" + (f" ({won[2]:.0f}초, 체력 {won[1]:.0%} 남음)" if won[0] else ""))
    return "\n".join(lines)


def survey(arena: Arena, seeds: int = 16) -> dict:
    """인원마다 고르는 방법끼리 견준다. {"sizes": {사람 수: {clear, ways, stages}}}. ways 는 방법 이름 -> 강화 길이다."""
    import design as plan
    d = arena.d
    used = {c["role"] for c in d["crew"]} | {f["role"] for s in d["stages"] for f in s["foes"]}
    unknown = sorted(d["roles"][r]["unit"] for r in used if arena.foe(r)["speed"] is None and d["roles"][r]["unit"] != "Zerg Lurker")
    if unknown:
        return {"unknown": unknown}
    out, known = {}, []
    for n in plan.sizes(d):
        # 사람이 많을수록 재는 데 오래 걸린다. 가득 찬 인원은 적은 인원에서 좋았던 길만 겨룬다.
        known = compare(arena, n, known, seeds if n <= 4 else seeds // 2, search=n <= 4 or not out)
        out[n] = known.pop()
    return {"sizes": out}


def compare(arena: Arena, people: int, known: list, seeds: int, search: bool) -> list:
    """[앞으로 겨뤄 볼 길들, ..., 이 인원의 결과]."""
    d, lines, total = arena.d, arena.lines, arena.stages
    arena.people = people
    score = lambda chain: rate(chain, total, d["rules"]["lives"])
    kinds, ways = [r["kind"] for r in lines], {"잘 고름": []}
    first = [k for k, v in enumerate(kinds) if v in EXTRA]
    for one, name in (("attack", "공업만"), ("armor", "방업만")):
        if one in kinds and len(lines) > 1:
            ways[name] = greedy(lines, arena.pay, first + [kinds.index(one)])
    if "speed" in kinds and search:
        ways["속업 없이"] = best_ways(arena, [dict(r, max=r["start"]) if r["kind"] == "speed" else r for r in lines], 5)[0]
    # 훑어볼 때는 판이 적어 흔들린다. 앞선 것과 한 가지만 올린 길을 제대로 겨뤄 고른다.
    mine = best_ways(arena, lines)[:2] if search else []
    ways["잘 고름"] = max([*mine, *known, *[w for w in ways.values() if w]], key=lambda w: score(arena.chain(w, seeds=seeds)))
    runs = {name: arena.chain(way, seeds=seeds) for name, way in ways.items()}
    for name in [n for n in ways if n != "속업 없이"]:
        ways[f"{name}, 서서 쏘기"] = ways[name]
        runs[f"{name}, 서서 쏘기"] = arena.chain(ways[name], stand=True, seeds=6)
    return [*known, *mine, {"clear": {k: score(v) for k, v in runs.items()}, "ways": ways, "stages": runs}]


GAP, LONG, SHORT, UNEVEN = .15, 150, 8, 4


def minutes(one: dict, design: dict) -> float:
    """잘 고른 판이 끝까지 가는 데 걸리는 분. 단계가 넘어가는 6초를 더한다."""
    return sum(r[2] + 6 + design["rules"]["rest"] for r in one["stages"]["잘 고름"]) / 60


def problems(found: dict, design: dict) -> tuple[list[str], list[str]]:
    """(거절할 것, 알려 줄 것). 설계가 고른 난이도에 인원마다 맞는지와 놀이가 되는지만 거절한다."""
    if "unknown" in found:
        return ["속도를 모르는 유닛이 있어 난이도를 잴 수 없습니다: " + ", ".join(found["unknown"]) + ". 다른 유닛으로 바꾸세요"], []
    out, tell, by = [], [], found["sizes"]
    for n, one in by.items():
        no, hint = judge(one, design, n, alone=n == 1 and len(by) > 1)
        out += no
        tell += hint
    p = {n: one["clear"]["잘 고름"] for n, one in by.items()}
    if len(p) > 1 and p.get(1, 0) > min(p.values()) + GAP:
        out.append(f"혼자가 더 쉽습니다: 혼자 {p[1]:.0%}, " + ", ".join(f"{n}명 {v:.0%}" for n, v in p.items() if n > 1) + ". rules.headcount 나 foes 의 grow 를 낮추고 count 를 올리세요")
    return out, list(dict.fromkeys(tell))


def judge(one: dict, design: dict, people: int, alone: bool) -> tuple[list[str], list[str]]:
    """한 인원의 결과. 여럿이서도 하는 맵이면 혼자는 정한 확률보다 조금 낮아도 된다."""
    c, out, tell, best, goal = one["clear"], [], [], one["stages"]["잘 고름"], design["goal"]
    name = lambda n: f"{n + 1}단계({re.sub('[' + chr(1) + '-' + chr(31) + ']', '', design['stages'][n]['title'])})"
    low, high = WINS[goal["win"]] if isinstance(goal["win"], str) else goal["win"]
    p, worst, who = c["잘 고름"], min(range(len(best)), key=lambda n: best[n][0]), f"{people}명이 {goal['skill']} 솜씨로"
    fix = "count 를" if people == 1 else "grow 나 count 를"
    if len(best) < len(design["stages"]):
        out.append(f"{who} 하면 {name(len(best) - 1)} 를 깰 길이 없습니다. 이 단계의 {fix} 낮추거나 적 stats 를 낮추세요")
    elif p < low * (.6 if alone else 1):
        out.append(f"goal.win 보다 어렵습니다: {who} 하면 {p:.0%} 깹니다({low:.0%}~{high:.0%} 로 정했습니다). "
                   f"{name(worst)} 승률이 {best[worst][0]:.0%} 로 가장 낮습니다. {fix} 줄이거나 rules.lives 를 늘리거나 goal.win 을 바꾸세요")
    elif p > high:
        out.append(f"goal.win 보다 쉽습니다: {who} 하면 {p:.0%} 깹니다({low:.0%}~{high:.0%} 로 정했습니다). "
                   f"{fix} 늘리거나 모는 유닛의 체력을 낮추거나 goal.win 을 바꾸세요")
    for key, v in c.items():
        if key.endswith("서서 쏘기") and v > max(.1, p * .5):
            (tell if "stand" in design["bend"] else out).append(
                f"{people}명이 {key}만 해도 {v:.0%} 깹니다. 쏘고 빠질 까닭이 없어 컨트롤 맵이 아닙니다. 모는 유닛의 체력을 낮추거나 적을 늘리세요. "
                "사용자가 바라면 bend.stand 에 까닭을 적으세요")
            break
    for n, r in enumerate(best):
        if r[3] > .1:
            out.append(f"{people}명일 때 {name(n)} 싸움의 {r[3]:.0%} 가 5분이 지나도 안 끝납니다. 피해가 들어가는지 보세요")
    if out:
        return out, tell
    long = minutes(one, design)
    if "minutes" in goal and not goal["minutes"][0] <= long <= goal["minutes"][1]:
        out.append(f"goal.minutes 와 다릅니다: {people}명이 끝까지 가는 데 {long:.0f}분쯤 걸립니다. 단계 수나 적 체력, rules.rest 를 고치세요")
    for key in ("공업만", "방업만"):
        if key in c and c[key] > p - GAP * min(1, p * 2):
            tell.append(f"{people}명이면 {key} 해도 {c[key]:.0%} 라 잘 고른 {p:.0%} 와 비슷합니다. 고르는 재미가 필요하면 다른 강화가 듣는 단계를 넣으세요")
    if c.get("속업 없이", 0) > p - GAP * min(1, p * 2):
        tell.append(f"{people}명이면 속업을 안 해도 {c['속업 없이']:.0%} 깹니다. 빠른 적이 있어야 속업이 쓸모 있습니다")
    mid = sorted(r[2] for r in best)[len(best) // 2]
    for n, r in enumerate(best):
        if r[2] < SHORT:
            tell.append(f"{people}명일 때 {name(n)} 싸움이 {r[2]:.0f}초 만에 끝납니다")
        elif r[2] > max(LONG, 0) or r[2] > UNEVEN * mid:
            tell.append(f"{people}명일 때 {name(n)} 싸움이 {r[2]:.0f}초로 다른 단계({mid:.0f}초 안팎)보다 깁니다")
    return out, tell


def table(found: dict, design: dict) -> str:
    if "unknown" in found:
        return ""
    lines = []
    for people, one in found["sizes"].items():
        lines.append(f"== {people}명, {design['goal']['skill']} 솜씨, 목숨 {design['rules']['lives']}개로 쟀습니다. 끝까지 {minutes(one, design):.0f}분쯤.")
        for name, way in one["ways"].items():
            lines.append(f"[{name}] " + "  ".join(f"{n + 1}:{label(design['shop']['lines'], u)} {r[0]:.0%}" + (f" {r[2]:.0f}초" if r[0] else "")
                                                   for n, (u, r) in enumerate(zip(way, one["stages"][name]))))
        lines.append("끝까지 깰 확률: " + ", ".join(f"{k} {v:.0%}" for k, v in one["clear"].items()))
    return "\n".join(lines)
