"""단계가 깰 수 있는 구성인지, 고르는 것이 결과를 바꾸는지 숫자로 따진다.

게임을 돌리는 것이 아니라 근사다. 설계의 지형 위에서 사람은 몇 프레임마다 한 번씩 판단해
쏘거나 빠지고, 적은 두 자리 사이를 오가다 가까운 사람을 문다고 본다. 시야·투사체 비행·저그 체력 회복은 넣지
않았다. 능력치는 설치본(units.dat·weapons.dat)에서 읽는다.
"""
from __future__ import annotations

import math
import random
import re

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
ALWAYS_FAST = {"Hunter Killer (Hydralisk)", "Fenix (Zealot)"}   # 속업이 처음부터 붙은 영웅 (같은 곳)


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
    if speed and (row["name"] in ALWAYS_FAST or thrusters and row["name"] in SPEED_UNITS):
        speed *= THRUSTER
    return {"name": row["name"], "speed": speed, "r": RADIUS[row["size"]],
            "size": max(row["size"], 1), "hp": custom.get("hp", row["hp"]),
            "sh": custom.get("shields", row["shields"]),
            "armor": custom.get("armor", row["armor"]) + armor_up,
            "dmg": gun["ground_damage"] + gun["ground_bonus"] * weapon_up,
            "type": gun["ground_dmg_type"], "hits": max(gun["ground_hits"], 1),
            "range": gun["ground_range"], "cd": gun["ground_cooldown"],
            }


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
TURNS = [(math.cos(k * math.pi / 8), math.sin(k * math.pi / 8)) for k in range(16)]
FAR = 640                 # 달아날 때 내다보는 거리의 끝(픽셀)
LIMIT = int(FPS * 300)


class World:
    """걷는 칸 격자와 길찾기. 같은 물음이 되풀이되므로 답을 모아 둔다."""

    def __init__(self, walk: list[list[bool]]):
        self.walk, self.h, self.w = walk, len(walk), len(walk[0])
        self._free: dict = {}
        self._clear: dict = {}
        self._field: dict = {}
        self.near = {(x, y): list(self.around(x, y)) for y in range(self.h) for x in range(self.w)
                     if walk[y][x]}

    def open(self, x: float, y: float) -> bool:
        tx, ty = int(x // 32), int(y // 32)
        return 0 <= tx < self.w and 0 <= ty < self.h and self.walk[ty][tx]

    def free(self, x: float, y: float, turn: int) -> float:
        """그 방향으로 벽에 닿기까지의 거리."""
        key = (int(x // 16), int(y // 16), turn)
        if key not in self._free:
            dx, dy = TURNS[turn]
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
    best, turn, reach = None, 0, me["range"] + 60
    near = [(f["x"], f["y"], f["r"] + me["r"], f["speed"] * .6) for f in foes]
    for k, (cx, cy) in enumerate(TURNS):
        score = 0.
        for look in (12, 40):
            want = me["speed"] * look
            px, py, lost = world.slide(me["x"], me["y"], k, want)
            close = min(math.hypot(x - px, y - py) - r - s * look for x, y, r, s in near)
            # 사거리 밖으로 너무 달아나면 다시 돌아오느라 못 쏜다.
            score += min(close, reach) - lost * 1.5
        if best is None or score > best:
            best, turn = score, k
    return turn


def fight(world: World, team: list[dict], foes: list[dict], start, nest, skill, stand: bool,
          seed: int) -> tuple[bool, float, int]:
    """(이겼는가, 남은 체력의 평균 비율, 걸린 프레임). 끝이 안 나면 프레임이 LIMIT 이다.

    적은 nest 에서 한꺼번에 나와 start 까지 순찰한다. stand 면 빠지지 않고 제자리에서 쏘기만 한다.
    """
    rng = random.Random(seed)
    pause, react = skill

    def near_open(x, y, spread):
        for _ in range(20):
            px, py = x + rng.uniform(-spread, spread), y + rng.uniform(-spread, spread)
            if world.open(px, py):
                return px, py
        return x, y

    crew = []
    for i, m in enumerate(team):
        x, y = (start if i == 0 else near_open(*start, 60))
        crew.append(dict(m, x=x, y=y, full=m["hp"], ready=0, still=0, go=None,
                         think=rng.randrange(react) + 1))
    team, born = crew, foes
    ends = [dict(x=start[0], y=start[1]), dict(x=nest[0], y=nest[1])]
    spread = 16 * math.sqrt(len(born)) + 16
    foes = []
    for f in born:
        px, py = near_open(*nest, spread)
        foes.append(dict(f, x=px, y=py, wait=0, hot=False, leg=0))
    for frame in range(LIMIT):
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
                near = min(foes, key=lambda f: math.hypot(f["x"] - x, f["y"] - y) - f["r"])
                gap = math.hypot(near["x"] - x, near["y"] - y) - near["r"] - me["r"]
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
                        world.chase(me, near, me["speed"])
                    continue
                me["go"] = heading(world, me, [f for f in foes if abs(f["x"] - x) < 420
                                               and abs(f["y"] - y) < 420] or [near])
            if isinstance(me["go"], int):
                cx, cy = TURNS[me["go"]]
                world.go(me, cx * me["speed"], cy * me["speed"])
        alive = [m for m in team if m["hp"] > 0]
        for f in foes:
            f["wait"] = max(0, f["wait"] - 1)
            if not alive:
                break
            me = alive[0] if len(alive) == 1 else min(
                alive, key=lambda m: math.hypot(m["x"] - f["x"], m["y"] - f["y"]))
            dist = math.hypot(me["x"] - f["x"], me["y"] - f["y"])
            f["hot"] = dist < (NOTICE * 1.5 if f["hot"] else NOTICE)
            if not f["hot"]:
                goal = ends[f["leg"]]
                if math.hypot(goal["x"] - f["x"], goal["y"] - f["y"]) < 64:
                    f["leg"] ^= 1
                world.chase(f, goal, f["speed"])
            elif dist - f["r"] - me["r"] <= f["range"]:
                if f["wait"] <= 0:
                    hit(f, me)
                    f["wait"] = f["cd"]
                    if me["hp"] <= 0:
                        alive = [m for m in alive if m["hp"] > 0]
            elif f["wait"] <= max(0, f["cd"] - 8):   # 쏘고 나서 잠깐 멈췄다 쫓는다
                world.chase(f, me, f["speed"])
        if frame % 3 == 0:
            spread_out(world, foes)
        if not foes:
            return True, sum(max(m["hp"], 0) / m["full"] for m in team) / len(team), frame
        if not alive:
            return False, 0., frame
    return False, 0., LIMIT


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
                    world.go(f, px, py)
                    world.go(g, -px, -py)


# --- 강화를 어떻게 고르느냐에 따라 견주기 ---

KINDS = ("speed", "attack", "armor")
MONO = {"공업만": ("speed", "attack", "armor"), "방업만": ("speed", "armor", "attack")}


def spend(shop: dict, have: tuple, picks: int) -> set:
    """미네랄을 다 썼을 때 될 수 있는 강화. 값이 모두 같고 오르지 않아 모을 까닭이 없다."""
    now = {have}
    for _ in range(picks):
        now = {tuple(v + (i == k) for i, v in enumerate(u)) for u in now for k, kind in enumerate(KINDS)
               if u[k] < shop.get(kind, 0)} or now
    return now


def greedy(shop: dict, picks: int, stages: int, order) -> list[tuple]:
    """앞에 적은 것부터 끝까지 올리는 길."""
    have, out = (0, 0, 0), []
    for _ in range(stages):
        out.append(have)
        for _ in range(picks):
            k = next((KINDS.index(k) for k in order if have[KINDS.index(k)] < shop.get(k, 0)), None)
            if k is not None:
                have = tuple(v + (i == k) for i, v in enumerate(have))
    return out


class Arena:
    """한 설계의 싸움을 겨루고 결과를 모아 둔다."""

    def __init__(self, stats: dict, design: dict, ids: dict, walk, spots: dict):
        self.stats, self.d, self.ids = stats, design, ids
        self.shop, self.picks, self.stages = design["shop"], design["reward"], len(design["stages"])
        self.world, self.spots = World(walk), spots
        self.skill = SKILLS[design.get("skill", "보통")]
        self.runs: dict = {}

    def one(self, n: int, have: tuple, people: int, stand: bool, seed: int):
        key = (n, have, people, stand, seed)
        if key not in self.runs:
            roles = self.d["roles"]
            me = fighter(self.stats, self.ids["player"], roles["player"].get("stats"),
                         have[1], have[2], bool(have[0]))
            foes = [fighter(self.stats, self.ids[f["role"]], roles[f["role"]].get("stats"))
                    for f in self.d["stages"][n]["foes"] for _ in range(f["count"])]
            self.runs[key] = fight(self.world, [me] * people, foes, self.spots["start"],
                                   self.spots["foe"], self.skill, stand, seed)
        return self.runs[key]

    def chain(self, way, people=1, stand=False, seeds=16) -> list[tuple]:
        """단계마다의 결과. 뻔한 싸움은 적게 보고, 벌써 질 것이 뻔하면 거기서 멈춘다."""
        out, reach = [], 1.
        for n, have in enumerate(way):
            few = min(6, seeds)
            got = self.play(n, have, people, stand, range(few))
            if 0 < got[0] < 1 and few < seeds:
                got = self.play(n, have, people, stand, range(seeds))
            out.append(got)
            reach *= got[0]
            if reach < .02:
                break
        return out

    def play(self, n, have, people=1, stand=False, seeds=range(6)) -> tuple:
        """(이긴 비율, 이긴 판의 남은 체력, 이긴 판의 초, 끝이 안 난 비율)"""
        runs = [self.one(n, have, people, stand, s) for s in seeds]
        wins = [r for r in runs if r[0]]
        k = len(wins) or 1
        return (len(wins) / len(runs), sum(r[1] for r in wins) / k,
                sum(r[2] for r in wins) / k / FPS, sum(r[2] >= LIMIT for r in runs) / len(runs))


def rate(chain: list[tuple], stages: int) -> float:
    """재도전이 없으니 단계마다의 승률을 곱하면 끝까지 깰 확률이다."""
    return math.prod(r[0] for r in chain) if len(chain) == stages else 0.


def best_ways(arena: Arena, shop: dict, width: int = 8) -> list:
    """끝까지 깰 확률이 큰 강화 길을 큰 차례로."""
    def scout(n, have):
        # 잴 때와 다른 판을 써야 운 좋은 길을 부풀리지 않는다. 뻔한 싸움은 세 판만 본다.
        seeds = range(900, 903)
        if 0 < arena.play(n, have, seeds=seeds)[0] < 1:
            seeds = range(900, 908)
        return (arena.play(n, have, seeds=seeds)[0] * len(seeds) + .3) / (len(seeds) + .6)

    layer = {(0, 0, 0): (1., [])}
    for n in range(arena.stages):
        after: dict = {}
        for have, (p, way) in layer.items():
            p *= scout(n, have)
            for state in spend(shop, have, arena.picks):
                if state not in after or after[state][0] < p:
                    after[state] = (p, way + [have])
        # 두 강화를 고르게 올린 쪽을 조금 더 쳐준다. 확률이 같을 때 막다른 길만 남지 않는다.
        layer = dict(sorted(after.items(), key=lambda x: (-x[1][0], abs(x[0][1] - x[0][2])))[:width])
    return [list(w) for w in dict.fromkeys(
        tuple(way) for _, way in sorted(layer.values(), key=lambda x: -x[0]))]


def probe(arena: Arena, n: int, seeds: int = 8) -> str:
    """단계 하나만 본다. 그때까지 받은 미네랄을 다 쓴 강화 조합마다 사람 수별 승률."""
    lines = []
    for have in sorted(spend(arena.shop, (0, 0, 0), arena.picks * n)):
        cells = []
        for k in sorted({1, min(2, arena.d["players"])}):
            won = arena.play(n, have, people=k, seeds=range(seeds))
            cells.append(f"{k}명 {won[0]:.0%}" + (f"({won[2]:.0f}초)" if won[0] else ""))
        lines.append(f"{label(have)}: " + "  ".join(cells))
    return "\n".join(lines)


def label(have: tuple) -> str:
    return ("속" if have[0] else "") + f"공{have[1]}방{have[2]}"


def survey(arena: Arena, seeds: int = 16) -> dict:
    """고르는 방법끼리 견준다. 결과는 방법 이름 -> 강화 길, 단계별 결과, 끝까지 깰 확률."""
    d, stats, shop, total = arena.d, arena.stats, arena.shop, arena.stages
    used = {"player"} | {f["role"] for s in d["stages"] for f in s["foes"]}
    unknown = sorted(stats[str(arena.ids[r])]["name"] for r in used
                     if fighter(stats, arena.ids[r])["speed"] is None)
    if unknown:
        return {"unknown": unknown}
    ways = {name: greedy(shop, arena.picks, total, order) for name, order in MONO.items()}
    # 훑어볼 때는 판이 적어 흔들린다. 앞선 둘을 제대로 겨뤄 고른다.
    ways["잘 고름"] = max(best_ways(arena, shop)[:2], key=lambda w: rate(arena.chain(w, seeds=seeds), total))
    if "speed" in shop:
        ways["속업 없이"] = best_ways(arena, {k: v for k, v in shop.items() if k != "speed"}, 5)[0]
    runs = {name: arena.chain(way, seeds=seeds) for name, way in ways.items()}
    for name in MONO:
        ways[f"{name}, 서서 쏘기"] = ways[name]
        runs[f"{name}, 서서 쏘기"] = arena.chain(ways[name], stand=True, seeds=6)
    for k in sorted({2, d["players"]} - {1}):
        if k <= d["players"]:
            for name, stand in ((f"{k}명", False), (f"{k}명, 서서 쏘기", True)):
                ways[name] = ways["잘 고름"]
                runs[name] = arena.chain(ways[name], people=k, stand=stand, seeds=6)
    return {"clear": {k: rate(v, total) for k, v in runs.items()}, "ways": ways, "stages": runs}


# 받아들이는 폭. 근거는 NOTES 의 "난이도 기준"에 있다.
HARD, EASY, LAZY, GAP, LONG = .4, .9, .1, .15, 150
STUCK, SHORT, UNEVEN = .6, 8, 4      # 한 단계의 승률, 가장 짧은 싸움(초), 가운데값의 몇 배까지


def problems(found: dict, design: dict) -> list[str]:
    """고쳐야 할 것을 까닭과 고칠 방향까지 적는다."""
    if "unknown" in found:
        return ["속도를 모르는 유닛이 있어 난이도를 잴 수 없습니다: " + ", ".join(found["unknown"])
                + ". 다른 유닛으로 바꾸세요"]
    c, out, best = found["clear"], [], found["stages"]["잘 고름"]
    name = lambda n: f"{n + 1}단계({re.sub('[' + chr(1) + '-' + chr(31) + ']', '', design['stages'][n]['title'])})"
    worst = min(range(len(best)), key=lambda n: best[n][0])
    if c["잘 고름"] < HARD:
        out.append(f"너무 어렵습니다: 강화를 잘 골라도 {c['잘 고름']:.0%} 만 깹니다. {name(worst)} 승률이 "
                   f"{best[worst][0]:.0%} 로 가장 낮으니 적 수나 체력을 줄이세요")
    if c["잘 고름"] > EASY:
        out.append(f"너무 쉽습니다: 잘 고르면 {c['잘 고름']:.0%} 깹니다. 뒤쪽 단계의 적을 늘리거나 "
                   "조종 유닛 체력을 낮추세요")
    for key, p in c.items():
        if key.endswith("서서 쏘기") and p > LAZY:
            out.append(f"{key}만 해도 {p:.0%} 깹니다. 쏘고 빠질 까닭이 없으니 조종 유닛 체력을 낮추거나 "
                       "뒤쪽 단계의 적을 늘리세요")
        if key.endswith("명") and p < c["잘 고름"] - GAP:
            out.append(f"{key}이 하면 {p:.0%} 로 혼자({c['잘 고름']:.0%})보다 어렵습니다. 경기장을 넓히세요")
    if max(c["공업만"], c["방업만"]) > c["잘 고름"] - GAP:
        top = max(("공업만", "방업만"), key=c.get)
        less = "방업" if top == "공업만" else "공업"
        need = ("약하게 여러 번 때리는 원거리 적이 많은 단계" if less == "방업"
                else "방어력이나 체력이 높은 적이 여럿 오는 단계")
        out.append(f"고르는 재미가 없습니다: {top} 해도 {c[top]:.0%} 라 잘 고른 {c['잘 고름']:.0%} 와 "
                   f"비슷합니다. {less}이 꼭 필요한 {need}를 넣거나 세게 하세요")
    if "속업 없이" in c and c["속업 없이"] > c["잘 고름"] - GAP:
        out.append(f"속업이 쓸모없습니다: 안 해도 {c['속업 없이']:.0%} 깹니다. 벌처만큼 빠른 적이 떼로 오는 "
                   "단계를 넣으세요")
    mid = sorted(r[2] for r in best)[len(best) // 2]
    if c["잘 고름"] >= HARD and best[worst][0] < STUCK:
        out.append(f"{name(worst)} 에서만 막힙니다: 잘 골라도 {best[worst][0]:.0%} 입니다. 이 단계의 count 를 하나둘 "
                   "줄이고, 쉬워진 만큼 다른 단계를 올리세요")
    for n, (p, _, sec, stuck) in enumerate(best):
        if p and sec < SHORT:
            out.append(f"{name(n)} 싸움이 평균 {sec:.0f}초 만에 끝납니다. 적 count 나 stats.hp 를 올리세요")
        if p and LONG >= sec > UNEVEN * mid:
            out.append(f"{name(n)} 싸움이 {sec:.0f}초로 다른 단계({mid:.0f}초 안팎)보다 훨씬 깁니다. 적 stats.hp 나 "
                       "stats.armor 를 낮추고, 짧은 단계는 적을 늘리세요")
        if p and sec > LONG:
            out.append(f"{name(n)} 싸움이 평균 {sec:.0f}초로 너무 깁니다. 적 체력이나 방어력을 낮추세요")
        if stuck > .1:
            out.append(f"{name(n)} 싸움의 {stuck:.0%} 가 5분이 지나도 안 끝납니다. 피해가 들어가는지 보세요")
    return out


def table(found: dict, design: dict) -> str:
    if "unknown" in found:
        return ""
    lines = []
    for name, way in found["ways"].items():
        cells = [f"{n + 1}:{label(u)} {r[0]:.0%}" + (f" {r[2]:.0f}초" if r[0] else "")
                 for n, (u, r) in enumerate(zip(way, found["stages"][name]))]
        lines.append(f"[{name}] " + "  ".join(cells))
    lines.append("끝까지 깰 확률: " + ", ".join(f"{k} {v:.0%}" for k, v in found["clear"].items()))
    return "\n".join(lines)
