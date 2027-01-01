"""폭탄 구간이 실제로 장애물이 되는지 잰다.

폭탄은 칸 안의 유닛을 한순간에 죽인다. 그래서 줄 하나가 통째로 터져도 그
순간에만 피하면 되고, 달리기만 해도 뚫리는 일이 흔하다. 여기서는 스테이지
하나를 시간에 따라 굴려 잰다. 구간은 어떤 모양이어도 된다.

- 안전하게 건너는 길이 있는가, 그때 조작이 얼마나 어긋나도 되는가(여유)
- 폭탄이 없을 때보다 얼마나 오래 걸리는가
- 박자를 안 보고 가장 짧은 길로 달리면 몇 %가 사는가

이것으로 목숨 안에 끝까지 깰 확률도 어림한다. 한 명만 닿으면 되는 규칙은 clear 가 셈으로, 나머지 규칙과 경주는
play 가 여러 판을 굴려서 낸다.

시간의 가정: 게임은 Fastest(1프레임 42ms)이고, 하이퍼 트리거가 있으면 트리거를
2프레임마다 본다. Wait 는 다음에 트리거를 보는 때까지 늘어난다. 한 번 더
늦게 풀리는 경우(slip=1)도 함께 재어 둘 다 통과해야 한다. 게임에서 잰 값이
아니라 가정이다.
"""
from __future__ import annotations

import math
import random

TILE = 32
FRAME_MS = 42
TICK = 2           # 하이퍼 트리거가 도는 간격(프레임)
TICK_MS = TICK * FRAME_MS

# 조종 유닛의 빠르기(픽셀/프레임)와 몸집(픽셀). 업그레이드하지 않은 값이다.
# 여기 없는 유닛은 kinds.learn 이 공용 표에서 읽어 더한다. 몸집이 32인 Dragoon 은 한 칸짜리 틈에 들어가지 못한다.
RUNNERS = {
    "Zerg Zergling": (5.49, 16), "Terran Marine": (4.0, 20), "Terran Firebat": (4.0, 23),
    "Terran Ghost": (4.0, 22), "Terran Medic": (4.0, 20), "Protoss Zealot": (4.0, 23),
    "Zerg Hydralisk": (3.66, 23), "Protoss High Templar": (3.2, 24),
    # 아래는 위의 유닛과 flingy.dat 번호와 그림이 같아 빠르기도 같은 영웅
    "Devouring One (Zergling)": (5.49, 16), "Jim Raynor (Marine)": (4.0, 20), "Gui Montag (Firebat)": (4.0, 27),
    "Samir Duran (Ghost)": (4.0, 22), "Alexei Stukov (Ghost)": (4.0, 22), "Tassadar (Templar)": (3.2, 24),
}
COARSEST = 5.49     # 격자 한 칸이 이보다 크지 않게 한다(픽셀). 저글링이 한 프레임에 가는 거리


class Beat(list):
    """걸음 (터지는 타일들, 기다리는 ms) 목록에, 박자를 세는 방식으로 돌릴 때 드는 것을 더한 것.

    clocked: P7 이 판정마다 수를 세어 돌린다. Wait 를 안 쓰니 밀리지 않는다. loop: 한 바퀴의 틱 수.
    late: 첫 폭발이 나오는 틱. spots: 틱마다 돌아다니는 장애물들의 가운데(픽셀)."""
    clocked, loop, late = False, 0, 0
    spots: list = []

    def bursts(self) -> list[tuple[int, list]]:
        """(틱, 터지는 타일들). 한 바퀴 안에서 걸음을 되풀이한다."""
        out, period = [], self.period()
        for turn in range(self.loop // period if period else 0):
            at = self.late + turn * period
            for tiles, wait in self:
                out.append((at % self.loop, tiles))
                at += ticks(wait)
        return out

    def period(self) -> int:
        return sum(ticks(wait) for _, wait in self)


def ticks(wait: int) -> int:
    return max(1, math.ceil(wait / TICK_MS))


def patrol(points: list, speed: float) -> tuple[list, list]:
    """points(타일)를 차례로 돌고 처음 자리로 오는 장애물. (틱마다의 자리(픽셀), [(명령하는 틱, 가는 곳의 번호)]).

    끝 점이 첫 점과 다르면 온 길을 되돌아온다. 꺾을 때마다 두 틱을 더 준다. 게임의 유닛은 돌아서느라 조금 늦는다."""
    order = [*range(len(points))] + ([*range(len(points) - 2, -1, -1)] if points[0] != points[-1] else [])
    where, orders, step = [], [], speed * TICK
    for a, b in zip(order, order[1:]):
        (x, y), (u, v) = (((i + .5) * TILE, (j + .5) * TILE) for i, j in (points[a], points[b]))
        far = abs(x - u) + abs(y - v)
        orders.append((len(where), b))
        for t in range(math.ceil(far / step) + 2):
            part = min(1, t * step / far)
            where.append((x + (u - x) * part, y + (v - y) * part))
    return where, orders


class Field:
    """스테이지 하나. 유닛 중심이 있을 수 있는 자리를 비트 하나로 적는다.

    격자 한 칸은 한 프레임에 가는 거리이고, 한 틱(두 프레임)에 두 칸을 간다. 저글링보다 빠르면 칸이 성겨져 숨을 자리를 놓치므로
    한 프레임을 여러 칸으로 나눈다.
    """

    def __init__(self, floor: set, start: set, goal: set, steps: list, runner: str, slip: int = 0, slow: float = 1.0,
                 pace: float = 1.0):
        """floor 는 걸을 수 있는 타일, steps 는 (터지는 타일들, 기다리는 ms) 목록. pace 는 원래의 몇 배로 걷는가."""
        speed, self.body = RUNNERS[runner]
        self.speed = speed * slow * pace
        # 큰 유닛은 한 칸 안에서 비킬 틈(양쪽 2픽셀씩 뺀 것)이 좁다. 격자가 그보다 성기면 설 자리를 놓친다
        room = TILE - self.body - 4
        parts = max(1, math.ceil(self.speed / (room if 0 < room < 4 else COARSEST) - 1e-9))
        self.cell, self.reach = self.speed / parts, TICK * parts       # 한 칸의 크기와 한 틱에 가는 칸 수
        xs, ys = [x for x, _ in floor], [y for _, y in floor]
        self.x0, self.y0 = min(xs) * TILE + TILE / 2, min(ys) * TILE + TILE / 2
        self.nx = int((max(xs) - min(xs)) * TILE / self.cell) + 1
        self.ny = int((max(ys) - min(ys)) * TILE / self.cell) + 1
        self.row = self.nx + 1              # 한 칸을 비워 줄이 바뀌며 새지 않게 한다
        h = self.body / 2
        stand, at = 0, {}
        for j in range(self.ny):
            for i in range(self.nx):
                x, y = self.where(i, j)
                around = {(int((x + a) // TILE), int((y + b) // TILE)) for a in (-h, h - .01) for b in (-h, h - .01)}
                if around <= floor:
                    bit = 1 << j * self.row + i
                    stand |= bit
                    tile = (int(x // TILE), int(y // TILE))
                    at[tile] = at.get(tile, 0) | bit
        self.stand = stand
        self.start = sum(at.get(t, 0) for t in start)
        self.goal = sum(at.get(t, 0) for t in goal)
        self.spots = []
        if getattr(steps, "clocked", False):
            self.ticks, self.bursts, self.spots = steps.loop, steps.bursts(), steps.spots
            return
        self.bursts, self.ticks = [], 0
        for tiles, wait in steps:
            self.bursts.append((self.ticks, tiles))
            self.ticks += ticks(wait) + slip

    def where(self, i: int, j: int) -> tuple[float, float]:
        return self.x0 + i * self.cell, self.y0 + j * self.cell

    def hit(self, tiles, margin: float) -> int:
        """이 칸들이 터질 때 죽는 자리."""
        h, out = self.body / 2 + margin, 0
        for tx, ty in tiles:
            out |= self.zone(tx * TILE - h, ty * TILE - h, (tx + 1) * TILE + h, (ty + 1) * TILE + h)
        return out

    def zone(self, left: float, top: float, right: float, bottom: float) -> int:
        """유닛 가운데가 이 네모(픽셀) 안에 있는 자리."""
        out, left, right, top, bottom = 0, left - self.x0, right - self.x0, top - self.y0, bottom - self.y0
        i0, i1 = max(0, math.floor(left / self.cell) + 1), min(self.nx - 1, math.ceil(right / self.cell) - 1)
        j0, j1 = max(0, math.floor(top / self.cell) + 1), min(self.ny - 1, math.ceil(bottom / self.cell) - 1)
        if i0 <= i1:
            line = (1 << i1 + 1) - (1 << i0)
            for j in range(j0, j1 + 1):
                out |= line << j * self.row
        return out

    def safe(self, slack: int, margin: float) -> list[int]:
        """틱마다 살아 있을 수 있는 자리. 폭발을 앞뒤로 slack 틱 넓혀 본다."""
        table = [self.stand] * self.ticks
        for tick, tiles in self.bursts:
            keep = ~self.hit(tiles, margin)
            for shift in range(-slack, slack + 1):
                table[(tick + shift) % self.ticks] &= keep
        # 돌아다니는 장애물은 따라다니는 한 칸짜리 로케이션에 닿으면 죽인다. 늦고 빠른 것까지 4픽셀 넉넉히 잡는다
        h = TILE / 2 + self.body / 2 + margin + 4
        for tick, spots in enumerate(self.spots):
            for x, y in spots:
                keep = ~self.zone(x - h, y - h, x + h, y + h)
                for shift in range(-slack, slack + 1):
                    table[(tick + shift) % self.ticks] &= keep
        return table

    def move(self, here: int) -> int:
        """한 틱 뒤에 있을 수 있는 자리(폭탄은 빼고)."""
        for _ in range(self.reach):
            here = (here | here << 1 | here >> 1 | here << self.row | here >> self.row) & self.stand
        return here

    def fastest(self, slack: int = 0, margin: float = 0.0, tracks: list | None = None) -> list[int] | None:
        """출발 순간마다 가장 빨리 건넌 틱 수. 한 번이라도 못 건너면 None.

        tracks 를 주면 그때의 길을 틱마다 자리 번호로 담는다.
        """
        table, out = self.safe(slack, margin), []
        for phase in range(self.ticks):
            here, trail = self.start, [self.start]
            for t in range(1, max(400, self.ticks * 12)):
                here = self.move(here) & table[(phase + t) % self.ticks]
                if tracks is not None:
                    trail.append(here)
                if here & self.goal:
                    out.append(t)
                    if tracks is not None:
                        tracks.append(self.back(trail, (here & self.goal).bit_length() - 1))
                    break
                if not here:
                    return None
            else:
                return None
        return out

    def near(self, spot: int) -> list[int]:
        """한 틱에 닿는 자리. 곧장 가는 것부터 적는다."""
        w, here = self.row, self.move(1 << spot)
        around = [spot + d for d in (2, -2, 2 * w, -2 * w, 1 + w, 1 - w, w - 1, -1 - w, 1, -1, w, -w, 0)]
        if self.reach > 2:
            steps = [(a, b) for a in range(-self.reach, self.reach + 1) for b in range(abs(a) - self.reach, self.reach - abs(a) + 1)]
            around = [spot + a + b * w for a, b in sorted(steps, key=lambda v: (-abs(v[0]) - abs(v[1]), abs(v[0] * v[1])))]
        return [p for p in around if p >= 0 and here >> p & 1]

    def back(self, trail: list[int], spot: int) -> list[int]:
        """도착한 자리에서 거꾸로 되짚은 길."""
        path = [spot]
        for before in reversed(trail[:-1]):
            spot = next(p for p in self.near(spot) if before >> p & 1)
            path.append(spot)
        return path[::-1]

    def free(self) -> int:
        """폭탄이 없을 때 가장 빨리 건너는 틱 수."""
        here = self.start
        for t in range(1, 1000):
            here = self.move(here)
            if here & self.goal:
                return t
        return 1000

    def shortest(self, count: int = 24) -> list[list[int]]:
        """폭탄이 없을 때의 가장 짧은 길. 출발 자리를 고르게 나눠 여러 개 준다."""
        layers, here = [self.goal], self.goal
        while not here & self.start == self.start:
            wider = self.move(here)
            if wider == here:
                return []
            layers.append(wider)
            here = wider
        spots = [p for p in range(self.start.bit_length()) if self.start >> p & 1]
        out = []
        for spot in spots[::max(1, len(spots) // count)]:
            left = next(k for k, layer in enumerate(layers) if layer >> spot & 1)
            path = [spot]
            for k in range(left - 1, -1, -1):
                spot = next(p for p in self.near(spot) if layers[k] >> p & 1)
                path.append(spot)
            out.append(path)
        return out

    def dash(self) -> float:
        """박자를 안 보고 아무 때나 가장 짧은 길로 달려 살아남는 비율."""
        table = self.safe(0, 0)
        paths = self.shortest()
        alive = sum(all(table[(phase + t) % self.ticks] >> spot & 1 for t, spot in enumerate(path) if t)
                    for path in paths for phase in range(self.ticks))
        return alive / max(1, len(paths) * self.ticks)


def measure(floor: set, start: set, goal: set, steps: list, runner: str, pace: float = 1.0) -> dict:
    """스테이지 하나의 숫자. 못 건너면 slack 이 -1 이다."""
    worst, ratios, dashes, longest = 99, [], [], 0
    for slip in (0,) if getattr(steps, "clocked", False) else (0, 1):
        field = Field(floor, start, goal, steps, runner, slip, pace=pace)
        slow = Field(floor, start, goal, steps, runner, slip, 0.9, pace)
        slack = -1
        while slack < min(6, worst) and field.fastest(slack + 1, 2) and slow.fastest(slack + 1, 2):
            slack += 1
        worst = min(worst, slack)
        # 사람이 한 틱 어긋나도 사는 길로 잰다. 그런 길이 없으면 딱 맞춘 길로.
        times = field.fastest(min(1, max(0, worst)), 2) or [0]
        free = field.free()
        ratios.append(sum(times) / len(times) / free)
        dashes.append(field.dash())
        longest = max(longest, *times)
    return {"slack": worst, "slack_ms": worst * TICK_MS, "ratio": min(ratios), "dash": max(dashes),
            "period_ms": field.ticks * TICK_MS, "cross_ms": longest * TICK_MS}


def survive(floor: set, start: set, goal: set, steps: list, runner: str, slack: int, misses: tuple,
            pace: float = 1.0) -> dict:
    """안전한 길을 알고도 박자를 통째로 밀려서 갈 때 살 확률. 밀림은 정규분포(표준편차 misses ms)."""
    field = Field(floor, start, goal, steps, runner, pace=pace)
    tracks: list = []
    field.fastest(slack, 2, tracks)
    table = field.safe(0, 0)
    lived = {late: sum(all(table[(phase + t + late) % field.ticks] >> spot & 1
                           for t, spot in enumerate(path) if t) for phase, path in enumerate(tracks)) / len(tracks)
             for late in range(-12, 13)}
    out = {}
    for miss in misses:
        weight = {late: math.exp(-((late * TICK_MS / miss) ** 2) / 2) for late in lived}
        out[miss] = sum(weight[k] * lived[k] for k in lived) / sum(weight.values())
    return out


def clear(chances: list[float], beacons: list[int], lives: int, people: int, together: bool,
          fought: dict | None = None) -> float:
    """모두 죽기 전에 끝까지 갈 확률. beacons 는 스테이지 입구에서 한 사람이 받는 마리 수(비콘이 없으면 0).

    together 면 남은 사람이 한꺼번에 뛰어들고, 못 닿은 사람은 모두 죽은 것으로 친다(박한 쪽).
    아니면 한 명씩 나가고 나머지는 기다린다(후한 쪽). 실제 판은 그 사이다.
    fought 는 {스테이지: {보스를 잡고 남은 몸 수: 확률}}. 보스를 잡으면 폭탄이 멈추므로 남은 몸이 모두 넘어간다.
    """
    left = {people * (lives + 1): 1.0}              # 남은 몸 수 → 확률
    for stage, (chance, beacon) in enumerate(zip(chances, beacons), 1):
        if beacon:
            left = {people * (lives + beacon): sum(left.values())}
        after: dict[int, float] = {}
        if fought and stage in fought:
            left = {n: p * sum(left.values()) for n, p in fought[stage].items()}
            continue
        for n in range(max(left, default=0), 0, -1):
            p = left.pop(n, 0.0)
            go = min(people, n) if together else 1
            if n > go:
                left[n - go] = left.get(n - go, 0) + p * (1 - chance) ** go
            for arrive in range(1, go + 1):
                q = math.comb(go, arrive) * chance ** arrive * (1 - chance) ** (go - arrive)
                after[n - go + arrive] = after.get(n - go + arrive, 0) + p * q
        left = after
    return sum(left.values())


def play(chances: list, times: list, beacons: list[int], lives: int, people: int, rule: dict, runs: int = 3000) -> dict:
    """한 명만 닿으면 되는 규칙 말고 나머지. 여러 판을 굴려 (깬 몫, 걸린 분의 가운데 값, 한 사람이 죽은 수의 평균)을 낸다.

    chances 는 스테이지마다 한 번에 건널 확률, times 는 (구경하는 ms, 건너는 ms). lives 가 -1 이면 끝없이 다시 나온다.
    rule: need(사람 수) 는 와야 하는 사람 수(None 이면 살아 있는 사람 모두), short 는 모자랄 때 'go' 나 'lose',
    race 면 저마다 따로 달린다, back 은 경주에서 죽었을 때 'beacon' 이나 'pad', limit 은 제한 시간(분, 없으면 0).
    저마다 따로 시도하고, 몸이 여럿이면 하나씩 보낸다고 친다. 함께 갈 때 걸리는 시간은 가장 늦은 사람의 것이다."""
    rng, won, minutes, deaths = random.Random(20270101), 0, [], 0
    last = len(chances)
    limit = rule.get("limit") or math.inf

    def attempt(n: int, tries: float) -> tuple[bool, int, float]:
        """(닿았나, 잃은 몸, 걸린 ms)"""
        lost, spent = 0, times[n][0]
        while tries > lost:
            if rng.random() < chances[n]:
                return True, lost, spent + times[n][1]
            lost, spent = lost + 1, spent + times[n][1] * rng.random()
        return False, lost, spent

    for _ in range(runs):
        if rule.get("race"):
            best = math.inf
            for _ in range(people):
                n = home = lost = 0
                spent, seen = 0.0, -1
                while n < last:
                    if n > seen:                    # 처음 보는 길만 구경한다
                        spent, seen = spent + times[n][0], n
                    if beacons[n] or rule["back"] == "pad":
                        home = n
                    if rng.random() < chances[n]:
                        spent, n = spent + times[n][1], n + 1
                        continue
                    spent, n, lost = spent + times[n][1] * rng.random(), home, lost + 1
                    if 0 <= lives < lost or lost > 2000:
                        spent = math.inf
                        break
                deaths += lost
                best = min(best, spent)
            won += best / 60000 <= limit
            minutes.append(best / 60000)
            continue
        body = [math.inf if lives < 0 else 1 + lives] * people
        spent, ok = 0.0, True
        for n in range(last):
            if beacons[n]:
                body = [math.inf if lives < 0 else beacons[n] + lives] * people
            here, slow = 0, 0.0
            for i, b in enumerate(body):
                if b:
                    done, lost, took = attempt(n, b)
                    body[i], here, slow = b - lost, here + done, max(slow, took)
                    deaths += lost
            spent += slow
            need = rule["need"](people) if rule.get("need") else 1
            if not here or here < need and rule.get("short") == "lose" or spent / 60000 > limit:
                ok = False
                break
        won += ok
        minutes.append(spent / 60000)
    minutes.sort()
    return {"win": won / runs, "minutes": minutes[len(minutes) // 2], "deaths": deaths / runs / people}
