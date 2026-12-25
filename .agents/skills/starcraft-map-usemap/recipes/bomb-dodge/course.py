"""폭탄 칸 그림이 실제로 장애물이 되는지 잰다.

폭탄은 칸 안의 유닛을 한순간에 죽인다. 그래서 줄 하나가 통째로 터져도 그
순간에만 피하면 되고, 달리기만 해도 뚫리는 일이 흔하다. 여기서는 스테이지
하나를 시간에 따라 굴려 세 가지를 잰다.

- 안전하게 건너는 길이 있는가, 그때 조작이 얼마나 어긋나도 되는가(여유)
- 폭탄이 없을 때보다 얼마나 오래 걸리는가
- 아무 때나 곧장 달리면 몇 %가 사는가

이것으로 목숨 안에 끝까지 깰 확률(clear)도 어림한다.

시간의 가정: 게임은 Fastest(1프레임 42ms)이고, 하이퍼 트리거가 있으면 트리거를
2프레임마다 본다. Wait 는 다음에 트리거를 보는 때까지 늘어난다. 한 번 더
늦게 풀리는 경우(slip=1)도 함께 재어 둘 다 통과해야 한다. 게임에서 잰 값이
아니라 가정이다.
"""
from __future__ import annotations

import math

TILE = 32
FRAME_MS = 42
TICK = 2           # 하이퍼 트리거가 도는 간격(프레임)
PAD = 3            # 앞뒤 안전지대에서 셈에 넣을 타일 수

# 조종 유닛의 빠르기(픽셀/프레임)와 몸집(픽셀). 업그레이드하지 않은 값이다.
# 속업이 처음부터 붙은 영웅(헌터 킬러, 페닉스 질럿)은 이 값과 달라 넣지 않았다.
# 몸집이 32인 Dragoon 은 한 칸짜리 틈에 들어가지 못해 박자를 늦춰도 막힌다.
RUNNERS = {
    "Zerg Zergling": (5.49, 16), "Terran Marine": (4.0, 20), "Terran Firebat": (4.0, 23),
    "Terran Ghost": (4.0, 22), "Terran Medic": (4.0, 20), "Protoss Zealot": (4.0, 23),
    "Zerg Hydralisk": (3.66, 23), "Protoss High Templar": (3.2, 24),
}


def cells(picture: list[str]) -> list[tuple[int, int]]:
    """그림의 '#' 자리를 (가로지르는 줄, 나아가는 칸)으로 돌려준다."""
    return [(r, c) for r, row in enumerate(picture) for c, mark in enumerate(row) if mark == "#"]


def bursts(steps: list[dict], slip: int) -> tuple[list[tuple[int, list]], int]:
    """(터지는 프레임, 칸들) 목록과 한 바퀴 길이."""
    at, out = 0, []
    for step in steps:
        out.append((at, cells(step["cells"])))
        at += (max(1, math.ceil(step["wait"] / (FRAME_MS * TICK))) + slip) * TICK
    return out, at


class Field:
    def __init__(self, steps: list[dict], runner: str, slip: int = 0, slow: float = 1.0):
        speed, self.body = RUNNERS[runner]
        self.speed = speed * slow
        self.width = len(steps[0]["cells"])
        self.length = len(steps[0]["cells"][0])
        self.bursts, self.period = bursts(steps, slip)
        self.lanes = int((self.width * TILE - self.body) / self.speed) + 1
        self.edge = (self.width * TILE - self.body - (self.lanes - 1) * self.speed) / 2 + self.body / 2
        self.reach = int((self.length + 2 * PAD) * TILE / self.speed) + 1

    def hit(self, row: int, col: int, margin: float) -> list[int]:
        """이 칸이 터질 때 죽는 자리. 한 줄이 비트 하나하나인 정수다."""
        half = self.body / 2 + margin
        left = (PAD + col) * TILE - half
        right = (PAD + col + 1) * TILE + half
        lo = max(0, math.floor(left / self.speed) + 1)
        hi = min(self.reach - 1, math.ceil(right / self.speed) - 1)
        bits = ((1 << (hi - lo + 1)) - 1) << lo
        top, bottom = row * TILE - half, (row + 1) * TILE + half
        return [bits if top < self.edge + i * self.speed < bottom else 0 for i in range(self.lanes)]

    def lethal(self, slack: int, margin: float) -> list[list[int]]:
        """틱마다 서 있으면 죽는 자리. slack 틱만큼 앞뒤로 넓힌다."""
        ticks = self.period // TICK
        table = [[0] * self.lanes for _ in range(ticks)]
        for frame, where in self.bursts:
            masks = [self.hit(r, c, margin) for r, c in where]
            total = [0] * self.lanes
            for mask in masks:
                total = [a | b for a, b in zip(total, mask)]
            for shift in range(-slack, slack + 1):
                row = table[(frame // TICK + shift) % ticks]
                for i, bits in enumerate(total):
                    row[i] |= bits
        return table

    def fastest(self, slack: int = 0, margin: float = 0.0, laps: int = 12,
                tracks: list | None = None) -> list[int] | None:
        """출발 순간마다 가장 빨리 건넌 틱 수. 한 번이라도 못 건너면 None.

        tracks 를 주면 그때그때 있을 수 있던 자리를 담는다. walk 가 길을 되짚는 데 쓴다.
        """
        table = self.lethal(slack, margin)
        ticks = len(table)
        full = (1 << self.reach) - 1
        gate = math.ceil((PAD * TILE - self.body / 2) / self.speed) - 1
        goal = full ^ ((1 << math.ceil(((PAD + self.length) * TILE + self.body / 2) / self.speed)) - 1)
        out = []
        for phase in range(ticks):
            here = [((1 << (gate + 1)) - 1)] * self.lanes
            track = [here]
            for t in range(1, ticks * laps):
                spread = [r | r << 1 | r << 2 | r >> 1 | r >> 2 for r in here]
                side = [r | r << 1 | r >> 1 for r in here]
                n = self.lanes
                new = []
                for i in range(n):
                    v = spread[i]
                    if i: v |= side[i - 1]
                    if i + 1 < n: v |= side[i + 1]
                    if i > 1: v |= here[i - 2]
                    if i + 2 < n: v |= here[i + 2]
                    new.append(v & full)
                bad = table[(phase + t) % ticks]
                here = [v & ~b for v, b in zip(new, bad)]
                if tracks is not None:
                    track.append(here)
                if any(v & goal for v in here):
                    out.append(t)
                    if tracks is not None:
                        tracks.append(self.walk(track, goal))
                    break
            else:
                return None
        return out

    def walk(self, track: list, goal: int) -> list[tuple[int, int]]:
        """도착한 자리에서 거꾸로 되짚은 길. 틱마다 (줄, 자리)."""
        lane = next(i for i, v in enumerate(track[-1]) if v & goal)
        spot = (track[-1][lane] & goal).bit_length() - 1
        path = [(lane, spot)]
        for before in reversed(track[:-1]):
            lane, spot = next((lane + d, spot + x) for d, x in
                              ((0, -2), (0, -1), (0, 0), (1, -1), (-1, -1), (1, 0), (-1, 0),
                               (2, 0), (-2, 0), (1, 1), (-1, 1), (0, 1), (0, 2))
                              if 0 <= lane + d < self.lanes and spot + x >= 0 and before[lane + d] >> spot + x & 1)
            path.append((lane, spot))
        return path[::-1]

    def dash(self) -> float:
        """아무 때나 아무 줄에서 곧장 달려 살아남는 비율."""
        alive = total = 0
        start = PAD * TILE - self.body / 2
        frames = math.ceil((self.length * TILE + self.body) / self.speed)
        half = self.body / 2
        for lane in range(self.lanes):
            y = self.edge + lane * self.speed
            for phase in range(self.period):
                total += 1
                ok = True
                for frame, where in self.bursts:
                    t = (frame - phase) % self.period
                    while ok and t <= frames:
                        x = start + t * self.speed
                        ok = not any((PAD + c) * TILE - half < x < (PAD + c + 1) * TILE + half
                                     and r * TILE - half < y < (r + 1) * TILE + half for r, c in where)
                        t += self.period
                    if not ok:
                        break
                alive += ok
        return alive / total


def measure(steps: list[dict], runner: str) -> dict:
    """스테이지 하나의 숫자. 못 건너면 slack 이 -1 이다."""
    worst = 99
    ratios, dashes = [], []
    for slip in (0, 1):
        field = Field(steps, runner, slip)
        slow = Field(steps, runner, slip, 0.9)
        slack = -1
        while slack < 6 and field.fastest(slack + 1, 2) and slow.fastest(slack + 1, 2):
            slack += 1
        worst = min(worst, slack)
        free = math.ceil((field.length * TILE + field.body) / field.speed / TICK)
        # 사람이 한 틱 어긋나도 사는 길로 잰다. 그런 길이 없으면 딱 맞춘 길로.
        times = field.fastest(min(1, max(0, worst)), 2) or [0]
        ratios.append(sum(times) / len(times) / free)
        dashes.append(field.dash())
    return {"slack_ms": worst * TICK * FRAME_MS, "slack": worst, "ratio": min(ratios),
            "dash": max(dashes), "period_ms": Field(steps, runner).period * FRAME_MS}


def survive(steps: list[dict], runner: str, slack: int, miss_ms: float) -> float:
    """안전한 길을 알고도 박자를 통째로 밀려서 갈 때 살 확률. 밀림은 정규분포(표준편차 miss_ms)."""
    field = Field(steps, runner)
    tracks: list = []
    field.fastest(slack, 2, tracks=tracks)
    table = field.lethal(0, 0)
    alive = weight = 0.0
    tick = TICK * FRAME_MS
    for late in range(-12, 13):
        w = math.exp(-((late * tick / miss_ms) ** 2) / 2)
        safe = sum(not any(table[(phase + t + late) % len(table)][lane] >> spot & 1
                           for t, (lane, spot) in enumerate(path) if t)
                   for phase, path in enumerate(tracks))
        alive += w * safe / len(tracks)
        weight += w
    return alive / weight


def clear(chances: list[float], beacons: list[bool], lives: int, bonus: int, people: int) -> float:
    """목숨이 떨어지기 전에 끝까지 갈 확률. 여럿이면 한 명씩 차례로 나간다고 본다."""
    left = {people * (lives + 1): 1.0}      # 나갈 수 있는 횟수 → 확률
    for chance, beacon in zip(chances, beacons):
        if beacon:
            left = {n + people * bonus: p for n, p in left.items()}
        after: dict[int, float] = {}
        for n, p in left.items():
            for used in range(n):
                after[n - used] = after.get(n - used, 0) + p * (1 - chance) ** used * chance
        left = after
    return sum(left.values())
