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
from itertools import compress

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


class Rows:
    """트리거마다 막고 있는 조건을 기억한다. 죽음 수나 스위치에 막힌 트리거는 그 값이 바뀔 때까지 다시 보지 않는다.

    트리거가 수천 개라 바퀴마다 다 보면 한 판에 몇십 초가 걸린다. 도는 차례는 그대로다."""

    def __init__(self, rows, players, ready):
        self.rows = {p: [([ready(n, a, p) for n, a in row[1]], row[2], any(n == "Preserve Trigger" for n, _ in row[2]))
                         for row in rows if p in row[0]] for p in players}
        self.awake = {p: bytearray(b"\1" * len(r)) for p, r in self.rows.items()}
        self.spent, self.waiting = set(), {}

    def due(self, me):
        """지금 조건이 맞는 트리거의 동작들. 앞 트리거의 동작이 끝난 뒤에 다음 것을 본다."""
        awake = self.awake[me]
        for i in compress(range(len(awake)), awake):
            conditions, actions, again = self.rows[me][i]
            for key, test in conditions:
                if not test():
                    if key is not None:
                        awake[i] = 0
                        self.waiting.setdefault(key, []).append((me, i))
                    break
            else:
                if not again:
                    awake[i] = 0
                    self.spent.add((me, i))
                yield actions

    def changed(self, key) -> None:
        for me, i in self.waiting.pop(key, ()):
            self.awake[me][i] = 1

    def all_again(self) -> None:
        """누가 나가거나 지면 그 자리의 값이 0 으로 읽힌다. 모두 다시 본다."""
        for me, awake in self.awake.items():
            for i in range(len(awake)):
                awake[i] = (me, i) not in self.spent


def run(text: str, core: str, seats: int, humans: list[int], first_computer: int, falls: dict[int, float],
        kills: dict | None = None, minutes: float = 5, stops: bool = False, chooser: str = "", stand: dict | None = None,
        ore: dict[int, int] | None = None, own: dict | None = None, leave: dict[int, float] | None = None, seen: dict | None = None, vessel: str = "") -> dict[int, tuple[str, float]]:
    """{자리: (Victory 나 Defeat, 때)}. falls 는 {자리: 벙커가 부서지는 초}, kills 는 {자리: 1분 뒤의 킬} 이나 {자리: [(초, 킬), ...]}.

    컴퓨터가 없는 판이면 first_computer 를 seats + 1 로 준다.
    stand 는 {(자리, 로케이션): 올려 둔 시민의 수} 로 30초 뒤에 올라가고, ore 는 {자리: 가진 미네랄}, own 은 {(자리, 유닛): 가진 수}, leave 는 {사람: 나가는 초} 다.
    seen 을 주면 made(만든 유닛), says(글), ore, stand, orders(누가 무엇을 어느 로케이션으로, 그때 그 로케이션이 어디 있나, 때)를 담아 준다.
    vessel 은 부대를 모는 유닛의 이름이다. 로케이션이 이 유닛을 따라가면 "베슬 n" 에, 그 유닛이 없으면 게임처럼 맵 한가운데로 간다. stops 면 벙커가 부서진 컴퓨터의 트리거가 거기서 멈춘다고 치고 돌린다.
    """
    rows, rng = parse(text), random.Random(1)
    players = [*humans, *range(first_computer, seats + 1)]
    deaths: dict[tuple, int] = {}
    switches: dict[str, bool] = {}
    bunkers = {p: 1 for p in players}
    kills = {p: v if isinstance(v, list) else [(60, v)] for p, v in (kills or {}).items()}
    score = lambda p: max([n for at, n in kills.get(p, ()) if now > at], default=0)
    put, stand, ore, own, clock = {}, dict(stand or {}), dict(ore or {}), dict(own or {}), [0.0]
    seen = {} if seen is None else seen
    seen.update(made=[], says=[], ore=ore, stand=put, orders=[])
    lead, place = set(players if vessel else ()), {}
    done: dict[int, tuple[str, float]] = {}
    now = 0.0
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
            return fits(a[2], bunkers.get(who(a[0], me), 0) if a[1] == core else own.get((who(a[0], me), a[1]), 0), int(a[3]))
        if name == "Kill":
            return fits(a[2], score(who(a[0], me)), int(a[3]))
        if name == "Most Kills":
            return score(me) >= max(score(p) for p in players)
        if name == "Countdown Timer":
            return fits(a[0], clock[0], int(a[1]))
        if name == "Accumulate":
            return fits(a[1], ore.get(who(a[0], me), 0), int(a[2]))
        if name == "Opponents":
            return fits(a[1], sum(p != me and live(p) for p in players), int(a[2]))
        if name == "Switch":
            return switches.get(a[0], False) == (a[1].lower() == "set")
        if name == "Bring":
            return fits(a[3], put.get((who(a[0], me), a[2]), 0) if a[1] == chooser else 0, int(a[4]))
        return False

    def ready(name, a, me):                 # 조건의 대부분인 죽음 수와 스위치는 미리 풀어 둔다. 안 그러면 한 판에 몇십 초가 걸린다
        if name == "Switch":
            want = a[1].lower() == "set"
            return a[0], lambda: switches.get(a[0], False) == want
        if name != "Deaths":
            return None, lambda: true(name, a, me)
        key, n = (who(a[0], me), a[1]), int(a[3])
        got = (lambda: deaths.get(key, 0)) if key[0] == me else lambda: deaths.get(key, 0) if live(key[0]) else 0
        return key, {"At least": lambda: got() >= n, "At most": lambda: got() <= n, "Exactly": lambda: got() == n}[a[2]]

    table = Rows(rows, players, ready)
    while now < minutes * 60 and any(h not in done for h in humans):
        now += CYCLE
        clock[0] = max(0.0, clock[0] - CYCLE / .672)
        if now >= 30 and stand:
            put.update(stand)
            stand.clear()
        for p, at in (leave or {}).items():
            if now >= at and p not in done:
                done[p], bunkers[p] = ("Left", round(now, 1)), 0
                table.all_again()
        for p, at in falls.items():
            if now >= at:
                bunkers[p] = 0
        for me in players:
            if me in done or (stops and me >= first_computer and not bunkers[me]):
                continue
            for actions in table.due(me):
                for name, a in actions:
                    if name == "Set Deaths" and live(who(a[0], me)):
                        key, n = (who(a[0], me), a[1]), int(a[3])
                        old = deaths.get(key, 0)
                        deaths[key] = max(0, {"Set To": n, "Add": old + n, "Subtract": old - n}[a[2]])
                        if deaths[key] != old:
                            table.changed(key)
                    elif name == "Set Switch":
                        switches[a[0]] = rng.random() < .5 if a[1].startswith("random") else a[1] == "set"
                        table.changed(a[0])
                    elif name == "Create Unit":
                        seen["made"].append((me, a[1], int(a[2]), a[3], round(now, 1)))
                        own[me, a[1]] = own.get((me, a[1]), 0) + int(a[2])
                    elif name == "Display Text Message":
                        seen["says"].append((me, a[-1], round(now, 1)))
                    elif name == "Move Location":
                        place[a[3]] = f"베슬 {who(a[0], me)}" if a[1] == vessel and who(a[0], me) in lead else "맵 한가운데"
                    elif name == "Order":
                        seen["orders"].append((me, a[1], a[2], a[3], place.get(a[3], a[3]), round(now, 2)))
                    elif name == "Kill Unit" and a[1] in ("Men", "Any unit", vessel):
                        lead.discard(who(a[0], me))
                    elif name == "Set Countdown Timer":
                        clock[0] = float(a[1])
                    elif name == "Set Resources":
                        ore[me] = max(0, ore.get(me, 0) + int(a[2]) * {"Add": 1, "Subtract": -1}[a[1]])
                    elif name == "Remove Unit At Location" and a[1] == chooser:
                        put[me, a[3]] = max(0, put.get((me, a[3]), 0) - int(a[2]))
                    elif name == "Remove Unit At Location" and a[2] != "All":
                        own[me, a[1]] = max(0, own.get((me, a[1]), 0) - int(a[2]))
                    elif name == "Move Unit" and a[1] == chooser:
                        put.pop((me, a[3]), None)
                    elif name in ("Victory", "Defeat"):
                        done[me] = (name, round(now, 1))
                        table.all_again()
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
    now = 0.0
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
        if name == "Switch":
            want = a[1].lower() == "set"
            return a[0], lambda: switches.get(a[0], False) == want
        if name != "Deaths":
            return None, lambda: true(name, a, me)
        key, n = (who(a[0], me), a[1]), int(a[3])
        got = (lambda: deaths.get(key, 0)) if key[0] == me else lambda: deaths.get(key, 0) if live(key[0]) else 0
        return key, {"At least": lambda: got() >= n, "At most": lambda: got() <= n, "Exactly": lambda: got() == n}[a[2]]

    table = Rows(rows, players, ready)
    while now < minutes * 60 and any(h not in done for h in humans):
        now += CYCLE
        for p, at in leave.items():
            if now >= at and p not in done:
                done[p] = ("Left", round(now, 1))
                table.all_again()
                rooms.update({r: 0 for r, own in rooms.items() if own == p})
        rooms.update({r: 0 for r, at in falls.items() if now >= at})
        for me in players:
            if me in done:
                continue
            for actions in table.due(me):
                for name, a in actions:
                    if name == "Set Deaths" and live(who(a[0], me)):
                        key, n = (who(a[0], me), a[1]), int(a[3])
                        old = deaths.get(key, 0)
                        deaths[key] = max(0, {"Set To": n, "Add": old + n, "Subtract": old - n}[a[2]])
                        if deaths[key] != old:
                            table.changed(key)
                    elif name == "Set Switch":
                        switches[a[0]] = rng.random() < .5 if a[1].startswith("random") else a[1] == "set"
                        table.changed(a[0])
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
                        table.all_again()
        if any(end == "Victory" for end, _ in done.values()):
            for p in humans:
                done.setdefault(p, ("Defeat", round(now, 1)))
    return done, seen
