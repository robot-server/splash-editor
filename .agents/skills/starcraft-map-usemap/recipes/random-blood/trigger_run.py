"""저장한 맵의 트리거 글을 그대로 돌려 승패만 따라가 본다. test_recipe.py 가 쓴다.

싸움은 없다. 벙커가 언제 부서지고 누가 몇 킬인지만 정해 주면 죽음 수, 벙커 수, 킬, 지난 시간, 스위치 조건으로 도는
트리거를 게임과 같은 차례(플레이어 1번부터, 위에서 아래로)로 돌린다. 로케이션을 보는 조건은 늘 거짓이거나 0기로 본다.
팀전은 방마다 벙커의 주인이 다를 수 있어 run_teams 로 따로 돌린다.

죽음 수는 뛰는 중인 1~8번 자리에만 적힌다. P9~P12, 아무도 없는 자리, 나갔거나 진 자리에 적으면 무시되고 읽으면 0 이다.
P9~P12 는 게임에서 겪었고, 나머지는 OpenBW 의 player_slot_active 를 보고 나쁜 쪽으로 잡은 것이다.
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
    live = lambda p: p in players and done.get(p, ("",))[0] not in ("Defeat", "Left")
    who = lambda name, me: me if name == "Current Player" else int(name.split()[1]) if re.match(r"Player \d+$", name) else 0
    fits = lambda how, a, b: {"At least": a >= b, "At most": a <= b, "Exactly": a == b}[how]

    def true(name, a, me):
        if name in ("Always",):
            return True
        if name == "Elapsed Time":
            return fits(a[0], now / .672, int(a[1]))
        if name == "Deaths":
            return fits(a[2], deaths.get((who(a[0], me), a[1]), 0) if live(who(a[0], me)) else 0, int(a[3]))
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
                    if name == "Set Deaths" and live(who(a[0], me)):
                        key, n = (who(a[0], me), a[1]), int(a[3])
                        old = deaths.get(key, 0)
                        deaths[key] = max(0, {"Set To": n, "Add": old + n, "Subtract": old - n}[a[2]])
                    elif name == "Set Switch":
                        switches[a[0]] = rng.random() < .5 if a[1].startswith("random") else a[1] == "set"
                    elif name in ("Victory", "Defeat"):
                        done[me] = (name, round(now, 1))
    return done


def run_teams(text: str, core: str, seats: int, humans: list[int], first_computer: int, falls: dict[int, float] | None = None,
              kills: dict | None = None, leave: dict[int, float] | None = None, stand: dict[int, int] | None = None,
              raid: tuple[int, ...] = (), minutes: float = 5) -> tuple[dict[int, tuple[str, float]], dict]:
    """({자리: (Victory, Defeat, Left 와 때)}, 본 것). 본 것은 made(만든 유닛), orders(명령), deaths(죽음 수), rooms(벙커의 주인).

    falls 는 {방: 벙커가 부서지는 초}, kills 는 {자리: 1분 뒤의 킬} 이나 {자리: (초, 킬)}, leave 는 {사람: 나가는 초}, stand 는 {사람: 시민이 선 비콘},
    raid 는 적이 들어와 있는 방이다. 안 들어온 사람의 방은 비어 있다. 누군가 이긴 바퀴가 끝나면 아직 못 이긴 사람은 모두 진다.
    """
    rows, rng = parse(text), random.Random(1)
    players = [*humans, *range(first_computer, seats + 1)]
    rooms = {p: p for p in players}
    deaths: dict[tuple, int] = {}
    switches: dict[str, bool] = {}
    done: dict[int, tuple[str, float]] = {}
    seen = {"made": [], "orders": [], "deaths": deaths, "rooms": rooms, "says": []}
    spent, now = set(), 0.0
    falls, leave, stand = falls or {}, leave or {}, stand or {}
    kills = {p: v if isinstance(v, tuple) else (60, v) for p, v in (kills or {}).items()}
    ids = {f"Player {n}": n for n in range(1, 13)}
    live = lambda p: p in players and done.get(p, ("",))[0] not in ("Defeat", "Left")
    who = lambda name, me: me if name == "Current Player" else ids.get(name, 0)
    fits = lambda how, a, b: {"At least": a >= b, "At most": a <= b, "Exactly": a == b}[how]

    def bring(a, me):
        place, n = a[2].rsplit(" ", 1) if a[2][-1].isdigit() else (a[2], "0")
        if a[0] == "Foes":
            return 99 if place == "room" and int(n) in raid else 0
        if a[1] == core:
            return int(place == "base" and rooms.get(int(n)) == who(a[0], me))
        return int(place == "aim" and stand.get(who(a[0], me)) == int(n) and who(a[0], me) not in done)

    def true(name, a, me):
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return fits(a[0], now / .672, int(a[1]))
        if name == "Command":
            return fits(a[2], sum(p == who(a[0], me) for p in rooms.values()) if a[1] == core else 0, int(a[3]))
        if name == "Kill":
            at, n = kills.get(who(a[0], me), (0, 0))
            return fits(a[2], n if now > at else 0, int(a[3]))
        if name == "Switch":
            return switches.get(a[0], False) == (a[1].lower() == "set")
        return name == "Bring" and fits(a[3], bring(a, me), int(a[4]))

    def ready(name, a, me):                 # 죽음 수 조건이 대부분이라 미리 풀어 둔다
        if name != "Deaths":
            return lambda: true(name, a, me)
        key, n = (who(a[0], me), a[1]), int(a[3])
        got = (lambda: deaths.get(key, 0)) if key[0] == me else lambda: deaths.get(key, 0) if live(key[0]) else 0
        return {"At least": lambda: got() >= n, "At most": lambda: got() <= n, "Exactly": lambda: got() == n}[a[2]]

    mine = {p: [(i, [ready(n, a, p) for n, a in row[1]], row[2], any(n == "Preserve Trigger" for n, _ in row[2]))
                for i, row in enumerate(rows) if p in row[0]] for p in players}
    while now < minutes * 60 and any(h not in done for h in humans):
        now += CYCLE
        for p, at in leave.items():
            if now >= at and p not in done:
                done[p] = ("Left", round(now, 1))
                rooms.update({r: 0 for r, own in rooms.items() if own == p})
        rooms.update({r: 0 for r, at in falls.items() if now >= at})
        for me in players:
            if me in done:
                continue
            for i, conditions, actions, again in mine[me]:
                if (i, me) in spent or not all(test() for test in conditions):
                    continue
                if not again:
                    spent.add((i, me))
                for name, a in actions:
                    if name == "Set Deaths" and live(who(a[0], me)):
                        key, n = (who(a[0], me), a[1]), int(a[3])
                        old = deaths.get(key, 0)
                        deaths[key] = max(0, {"Set To": n, "Add": old + n, "Subtract": old - n}[a[2]])
                    elif name == "Set Switch":
                        switches[a[0]] = rng.random() < .5 if a[1].startswith("random") else a[1] == "set"
                    elif name == "Create Unit":
                        seen["made"].append((me, a[1], a[3], round(now, 1)))
                        if a[1] == core:
                            rooms[int(a[3].split()[1])] = me
                    elif name == "Order":
                        seen["orders"].append((me, a[1], a[2], a[3], round(now, 1)))
                    elif name == "Display Text Message":
                        seen["says"].append((me, a[-1], round(now, 1)))
                    elif name in ("Victory", "Defeat"):
                        done.setdefault(me, (name, round(now, 1)))
        if any(end == "Victory" for end, _ in done.values()):
            for p in humans:
                done.setdefault(p, ("Defeat", round(now, 1)))
    return done, seen
