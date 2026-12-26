"""저장한 맵의 트리거 글을 그대로 돌려 승패만 따라가 본다. test_recipe.py 가 쓴다.

싸움은 없다. 벙커가 언제 부서지고 누가 몇 킬인지만 정해 주면 죽음 수, 벙커 수, 킬, 지난 시간, 스위치 조건으로 도는
트리거를 게임과 같은 차례(플레이어 1번부터, 위에서 아래로)로 돌린다. 로케이션을 보는 조건은 늘 거짓이거나 0기로 본다.
"""
from __future__ import annotations

import random
import re

CYCLE = 2 / 23.8                # 하이퍼 트리거로 한 바퀴 도는 초


def parse(text: str) -> list[tuple[list[int], list, list]]:
    out = []
    for block in re.split(r"(?m)^(?=Trigger\()", text)[1:]:
        head, rest = block.split("{", 1)
        conditions, actions = rest.split("Actions:", 1)
        rows = []
        for part in (conditions, actions):
            lines = re.findall(r"^\t(\w[\w ]*)\((.*)\);\s*$", part, re.M)
            rows.append([(name, [a.strip('"') for a in re.findall(r'"(?:[^"\\]|\\.)*"|[^,\s][^,]*', args)])
                         for name, args in lines])
        out.append(([int(n) for n in re.findall(r"Player (\d+)", head)], *rows))
    return out


def run(text: str, core: str, seats: int, humans: list[int], first_computer: int, falls: dict[int, float],
        kills: dict[int, int] | None = None, minutes: float = 5, stops: bool = False) -> dict[int, tuple[str, float]]:
    """{자리: (Victory 나 Defeat, 때)}. falls 는 {자리: 벙커가 부서지는 초}, kills 는 {자리: 1분 뒤의 킬}.

    stops 면 벙커가 부서진 컴퓨터의 트리거가 거기서 멈춘다고 치고 돌린다.
    """
    rows, rng = parse(text), random.Random(1)
    players = [*humans, *range(first_computer, seats + 1)]
    deaths: dict[tuple, int] = {}
    switches: dict[str, bool] = {}
    bunkers = {p: 1 for p in players}
    done: dict[int, tuple[str, float]] = {}
    spent, now = set(), 0.0
    who = lambda name, me: me if name == "Current Player" else int(name.split()[1]) if re.match(r"Player \d+$", name) else 0
    fits = lambda how, a, b: {"At least": a >= b, "At most": a <= b, "Exactly": a == b}[how]

    def true(name, a, me):
        if name in ("Always",):
            return True
        if name == "Elapsed Time":
            return fits(a[0], now / .672, int(a[1]))
        if name == "Deaths":
            return fits(a[2], deaths.get((who(a[0], me), a[1]), 0), int(a[3]))
        if name == "Command":
            return fits(a[2], bunkers.get(who(a[0], me), 0) if a[1] == core else 0, int(a[3]))
        if name == "Kill":
            return fits(a[2], (kills or {}).get(who(a[0], me), 0) if now > 60 else 0, int(a[3]))
        if name == "Switch":
            return switches.get(a[0], False) == (a[1].lower() == "set")
        if name == "Bring":
            return fits(a[3], 0, int(a[4]))
        return False

    while now < minutes * 60 and any(h not in done for h in humans):
        now += CYCLE
        for p, at in falls.items():
            if now >= at:
                bunkers[p] = 0
        for me in players:
            if me in done or (stops and me >= first_computer and not bunkers[me]):
                continue
            for i, (owners, conditions, actions) in enumerate(rows):
                if me not in owners or (i, me) in spent or not all(true(n, a, me) for n, a in conditions):
                    continue
                if not any(n == "Preserve Trigger" for n, _ in actions):
                    spent.add((i, me))
                for name, a in actions:
                    if name == "Set Deaths":
                        key, n = (who(a[0], me), a[1]), int(a[3])
                        old = deaths.get(key, 0)
                        deaths[key] = max(0, {"Set To": n, "Add": old + n, "Subtract": old - n}[a[2]])
                    elif name == "Set Switch":
                        switches[a[0]] = rng.random() < .5 if a[1].startswith("random") else a[1] == "set"
                    elif name in ("Victory", "Defeat"):
                        done[me] = (name, round(now, 1))
    return done
