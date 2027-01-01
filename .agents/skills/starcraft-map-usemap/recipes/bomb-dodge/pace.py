"""선택 항목 eud_speed: 스테이지마다 조종 유닛의 빠르기가 다르다. EUD 를 쓴다. 쓰는 법과 근거는 NOTES.md "선택 항목" 에 있다.

빠르기는 유닛이 생길 때 flingy.dat 에서 베껴 가고 그 뒤로는 안 바뀐다. 그래서 스테이지가 넘어갈 때 표를 먼저 고치고,
살아 있는 유닛을 지운 다음 새로 준다. 표는 flingy 번호마다 하나라, 번호가 같은 다른 유닛도 함께 빨라진다.
"""
from __future__ import annotations

import course
import kinds
import unit_facts

# 조종 유닛의 flingy.dat 번호, 회전 값(turnSpeed), 번호가 같아 함께 바뀌는 유닛. 설치본의 units.dat, flingy.dat 값이다.
# 여기 없는 유닛은 walk 가 공용 표에서 읽는다.
WALK = {
    "Zerg Zergling": (15, 27, ("Devouring One (Zergling)",)), "Terran Marine": (78, 40, ("Jim Raynor (Marine)",)),
    "Terran Firebat": (73, 40, ("Gui Montag (Firebat)",)),
    "Terran Ghost": (74, 40, ("Samir Duran (Ghost)", "Alexei Stukov (Ghost)", "Infested Duran")),
    "Terran Medic": (189, 40, ()), "Protoss Zealot": (49, 40, ("Fenix (Zealot)",)),
    "Zerg Hydralisk": (8, 27, ("Hunter Killer (Hydralisk)",)),
    "Protoss High Templar": (45, 40, ("Tassadar (Templar)", "Aldaris (Templar)")),
}
CRAWL, TURN = (1, 4, 8, 15), (27, 40)       # 걷는 저그의 flingy 번호, 그 회전 값과 나머지의 회전 값(flingy.dat)
# flingy.dat 의 자리와 한 칸의 바이트 수 (splash-cli eud offsets flingy)
DAT = {"movementControl": (0x006C9858, 1), "haltDistance": (0x006C9930, 4), "acceleration": (0x006C9C78, 2),
       "turnSpeed": (0x006C9E20, 1), "topSpeed": (0x006C9EF8, 4)}
DEATHS = 0x0058A364             # EPD 를 세는 시작 자리
TEXT = {"description": (40, "", ""), "briefing": (60, "", ""), "faster": (60, "", ""), "slower": (60, "", "")}
# 기준. 근거는 NOTES.md 에 있다. speed: 원래 빠르기를 100 으로 본 폭. step: 바뀔 때 이만큼은 달라야 알아챈다. changes: 바뀌는 횟수의 최소.
# habit: 원래 빠르기로 익힌 박자대로 가는 사람이 빠르기가 다른 스테이지에서 살 확률의 평균.
LIMITS = {"speed": (70, 150), "step": 15, "changes": 2, "habit": .5}


def walk(runner: str) -> tuple[int, int, tuple]:
    """WALK 의 값. 회전 값이 0 이면 처음부터 표의 속도를 따르는 유닛(movementControl 0)이라 회전과 이동 방식은 고치지 않는다."""
    if runner in WALK:
        return WALK[runner]
    row = kinds.row(runner)
    number = row["flingy"]
    return number, TURN[number not in CRAWL] if row["move_control"] else 0, tuple(
        name for name, other in unit_facts.table().items() if other["flingy"] == number and name != runner)


def writes(runner: str, percent: int, first: bool) -> list[str]:
    """빠르기를 바꾸는 액션. 한 주소에 여러 유닛의 값이 있으면 마스크로 이 유닛 것만 고른다.

    걷는 유닛은 걷는 그림(iscript)이 움직여서(movementControl 2) topSpeed 를 적어도 그대로다. 0 으로 바꿔야 표를 따른다.
    0 이면 게임이 회전을 절반으로 줄이므로 두 배로 적는다. 가속을 최고 속도만큼 주면 원래처럼 바로 제 속도로 걷는다.
    이 둘은 처음에 한 번만 적는다."""
    number, turn, _ = walk(runner)
    top = round(course.RUNNERS[runner][0] * percent / 100 * 256 / (1.5 if runner in unit_facts.BORN_FAST else 1))     # 속업을 타고난 영웅은 게임이 1.5배 한다
    rows = [("topSpeed", top), ("acceleration", top), ("haltDistance", top // 2)]
    if first and turn:
        rows += [("turnSpeed", turn * 2), ("movementControl", 0)]
    out = []
    for key, value in rows:
        base, size = DAT[key]
        at = base + size * number
        shift = at % 4 * 8
        out.append(f"Set Memory Masked({(at - at % 4 - DEATHS) // 4}, Set To, {value << shift}, 0x{(1 << 8 * size) - 1 << shift:X})")
    return out


def habit(way: tuple, runner: str, pace: float) -> float:
    """원래 빠르기로 익힌 대로 같은 때에 같은 곳을 누르는 사람이, 실제로는 pace 배로 걸을 때 살 확률.

    빨라지면 앞 칸이 아직 터지는데 먼저 닿고, 느려지면 다음 칸이 터질 때까지 못 빠져나온다."""
    field, tracks = course.Field(*way, runner), []
    if field.fastest(1, 2, tracks) is None and field.fastest(0, 2, tracks := []) is None:
        return 0.0
    reach, boom = course.TILE / 2 + field.body / 2, {}
    for tick, tiles in field.bursts:
        boom.setdefault(tick, []).extend(((x + .5) * course.TILE, (y + .5) * course.TILE) for x, y in tiles)
    stride, alive = field.speed * pace * course.TICK, 0
    for phase, track in enumerate(tracks):
        spots = [field.where(*reversed(divmod(p, field.row))) for p in track]
        far = [0.0]                         # 길을 따라 잰 거리
        for (a, b), (x, y) in zip(spots, spots[1:]):
            far.append(far[-1] + abs(a - x) + abs(b - y))
        stops, last = far[:], far[-1]       # 틱마다, 그때 누른 곳(다음에 멈추는 자리)까지의 거리
        for t in range(len(far) - 2, -1, -1):
            stops[t] = far[t] if far[t + 1] == far[t] else stops[t + 1]
        at, t, k, lived = 0.0, 0, 0, True
        while lived and at < last:
            order = stops[t] if t < len(stops) else last
            at, t = min(at + stride, max(order, at)), t + 1
            while k + 1 < len(far) - 1 and far[k + 1] < at:
                k += 1
            part = (at - far[k]) / (far[k + 1] - far[k]) if far[k + 1] > far[k] else 0
            x, y = (a + (b - a) * min(1, max(0, part)) for a, b in zip(spots[k], spots[k + 1]))
            lived = not any(abs(x - a) < reach and abs(y - b) < reach for a, b in boom.get((phase + t) % field.ticks, ()))
        alive += lived
    return alive / len(tracks)
