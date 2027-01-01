#!/usr/bin/env python3
"""폭탄 길 하나를 그려 보며 잰다. 맵에 넣기 전에 여기서 모양과 박자를 다듬는다.

    python3 lane.py "1111  / 2 1  /   122" "1 2"                          # 그림(줄은 / 로 나눈다)과 걸음
    python3 lane.py "1122" "1 2 1*2" --unit "Terran Marine"    # 1*2 는 두 배로 기다린다
    python3 lane.py "  213  /  3 @  /3213213/  3    " "1 2 3"      # @ 는 보스가 설 칸(선택 항목 boss)

그림은 왼쪽에서 오른쪽으로 가는 길이다. 걸음마다 기다리는 시간을 84ms 씩 늘려 가며 재고, 이미 흔한 모양이면
알려 준다. 위나 아래로 갈 때도 숫자는 거의 같다.
"""
from __future__ import annotations

import argparse
import re
import sys

import course
import kinds

# 너무 자주 나오는 모양. 처음 만든 맵들이 모두 이 모양을 골라 써서 서로 비슷해졌다. 고르라고 둔 것이 아니라 피하라고 둔 것이다.
COMMON = {
    "주머니 건너뛰기": "2 2 2/11111",
    "엇갈린 주머니": "2  3 /11111/  2 3",
    "차례로 터지는 주머니": "2 3 4/11111",
    "막다른 주머니": "  2  /  2  /11111",
    "양쪽 주머니": " 2 2 /13131/ 2 2 ",
    "크게 한 번": "2  2/1111",
    "번갈아 닫는 문": "1 2 1/33333",
    "파도 따라가기": "1234123",
    "거꾸로 오는 파도": "4321432",
    "두 칸씩": "1122112",
    "가운데서 쉬기": "111.222",
    "계단": "12   / 121 /   2 /   12",
    "물결": "1 121/212 2",
    "두 갈래": "11222/1   2/22111",
    "한 바퀴 도는 불": "1112/4  2/4333",
    "갈고리": "112/  2/332/3  ",
    "깃발": "122/1 2/133/1  ",
    "사다리": "1 1/232/1 1",
    "NOTES 의 풀이 예": "1111  / 2 1  /   122",
}
NEAR = 1        # 이만큼 다른 칸까지는 같은 모양으로 친다
WAYS = (lambda x, y: (x, y), lambda x, y: (-x, y), lambda x, y: (x, -y), lambda x, y: (-x, -y),
        lambda x, y: (y, x), lambda x, y: (-y, x), lambda x, y: (y, -x), lambda x, y: (-y, -x))


def drawn(rows) -> set:
    """그림에서 길이 있는 칸."""
    return {(x, y) for y, row in enumerate(rows.split("/") if isinstance(rows, str) else rows)
            for x, c in enumerate(row) if c not in " @"}


def differ(a: set, b: set) -> int:
    """옮기고 돌리고 뒤집어 가장 잘 겹쳤을 때 서로 다른 칸 수. 곧은 길끼리는 길이가 달라도 0 이다."""
    if all(len({p[0] for p in s}) == 1 or len({p[1] for p in s}) == 1 for s in (a, b)):
        return 0
    most = 0
    for way in WAYS:
        shifts: dict[tuple[int, int], int] = {}
        for x, y in (way(*p) for p in a):
            for u, v in b:
                shifts[u - x, v - y] = shifts.get((u - x, v - y), 0) + 1
        most = max(most, *shifts.values())
    return len(a) + len(b) - 2 * most


def alike(shape: set, pool: dict[str, set]) -> str | None:
    """pool 에서 이 모양과 같다고 볼 것의 이름."""
    return next((name for name, other in pool.items() if differ(shape, other) <= NEAR), None)


def main() -> int:
    import boss
    from design import MISSES, lane_notes
    from play import DASH
    from sketch import Sketch
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rows", help="그림. 줄은 / 로 나눈다")
    p.add_argument("steps", help="걸음마다 터지는 무리. 뒤에 *배수 를 붙일 수 있다")
    p.add_argument("--unit", default="Zerg Zergling", help="조종 유닛")
    a = p.parse_args()
    if faults := kinds.runner(a.unit)[0]:
        p.error(f"{a.unit} 는 쓸 수 없습니다: {'. '.join(faults)}")
    kinds.learn(a.unit)
    rows = a.rows.split("/")
    if any(len(r) != len(rows[0]) for r in rows) or not all(re.fullmatch(r"[1-9]+(\*[\d.]+)?", s) for s in a.steps.split()):
        p.error("그림의 줄 길이가 모두 같아야 하고, 걸음은 '1 23 1*2' 처럼 적습니다")
    s = Sketch(64, 64, "badlands", {})
    s.start(20, 28, (6, 4))
    s.go("right", "", rows, [], (6, 4))
    shape = drawn(rows)
    start, goal = ({q for q, c in s.at.items() if c == letter} for letter in "AB")
    at = {q: c for q, c in s.at.items() if c not in "AB"}
    print("\n".join("  " + r.replace(" ", "·") for r in rows))
    if s.bosses and a.unit not in boss.ARMS and (faults := kinds.striker(a.unit, next(iter(boss.BODIES)))[0]):
        p.error(f"{a.unit} 로는 보스를 잴 수 없습니다: {'. '.join(faults)}")
    for text in lane_notes(set(at), sum(c != "." for c in at.values())):
        print("알림: " + text)
    same = alike(shape, {k: drawn(v) for k, v in COMMON.items()})
    print(f"흔한 모양입니다: {same}. 두 칸 넘게 바꾸세요" if same else "흔한 모양이 아닙니다")
    if s.bosses:
        far = boss.apart((20, 28, 6, 4), s.bosses[0]["at"], a.unit, next(iter(boss.BODIES)))
        print(f"안전지대에서 보스까지 {far:.1f}타일 ({boss.arms(a.unit, next(iter(boss.BODIES)))[3]}타일보다 멀어야 저절로 달려들지 않는다). 괄호는 (들어가 있는 시간, 200ms 틀릴 때 살 확률)")
    print("기다리는 ms   여유(ms)   안 보고 달려 살 확률   200ms 틀릴 때 살 확률")
    slow = max(1, course.RUNNERS["Zerg Zergling"][0] / course.RUNNERS[a.unit][0])
    for wait in range(252, round(1100 * slow), 84):
        steps = [([q for q, c in at.items() if c in groups], round(wait * float(times or 1)))
                 for groups, _, times in (step.partition("*") for step in a.steps.split())]
        m = course.measure(set(s.at), start, goal, steps, a.unit)
        if m["slack"] < 1:
            print(f"{wait:>8}      {'못 건넌다' if m['slack'] < 0 else '어긋나면 죽는다'}")
            continue
        lived = course.survive(set(s.at), start, goal, steps, a.unit, m["slack"], (200,))[200]
        print(f"{wait:>8}   {m['slack_ms']:>7}   {m['dash']:>12.0%}   {lived:>16.0%}"
              + ("     그냥 달려도 뚫린다" if m["dash"] > DASH else ""))
        if s.bosses:
            fight = boss.measure((set(s.at), start, goal, steps), a.unit, s.bosses[0]["at"], next(iter(boss.BODIES)), MISSES)
            print(f"           보스: 서서 {fight['stand']}대 때리고 죽는다. 치고 빠지면 " + ("쉬지 않고 때리는 자리가 있다" if fight["endless"] else
                  ", ".join(f"{v['hits']}대({v['ms'] / 1000:.1f}초, {v['lived'][200]:.0%})" for v in fight["visits"]) or "한 대도 못 때린다"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
