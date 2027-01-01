#!/usr/bin/env python3
"""차례 모의: 만들 맵의 트리거 글을 그대로 읽어 돌리며 차례가 막히지 않는지, 얼마나 기다리는지 잰다.

    python3 turns.py 설계.json [--games 5] [--case 차례에 나감] [--people 5]

게임 엔진이 아니다. 싸움은 정해 준 확률과 초로 한쪽이 사라지는 것으로 대신한다. 판마다의 확률과 초는 fight.py 가 잰다.
트리거가 도는 간격(31프레임)과 차례(P1 부터, 위에서 아래로), 죽은 유닛이 그 바퀴에는 아직 세어지는 것은 게임과 같게 했다.
게임이 무시하는 일도 똑같이 무시한다. 빈자리, 나간 사람, 이미 진 사람, P9~P12 칸에는 죽음 수가 안 적히고 유닛이 안 나온다. 그 칸의 유닛은 지워지지도 않는다
(OpenBW 의 trigger_players_pred). 중립(P12) 유닛이 게임에서는 지워질 수도 있어, clears_neutral 로 두 경우를 다 돌려 본다.
"""
from __future__ import annotations

import argparse
import random
import re

import engine
import facts
import fight
import plan
from engine import CYCLE
from layout import ARENA, BEACON, FOE, GOAL, LOBBY, MINE, loc, scmap

SECOND = scmap.GAME_TIME_UNIT            # 시계 한 칸이 실제로 몇 초인가
HOST = 8
CALL = re.compile(r"^\t([A-Z][^(\n]*)\((.*)\);$", re.M)
ARGS = re.compile(r'"(?:[^"\\]|\\.)*"|[^,]+')
SKIP = {"Set Alliance Status", "Center View", "Set Mission Objectives", "Order", "Leaderboard Computer Players", "Leader Board Points",
        "Modify Unit Energy", "Modify Unit Hanger Count", "Set Invincibility", "Preserve Trigger", "Move Location", "Play WAV"}


def zone(at: str) -> tuple[str, str]:
    """자리 이름 → (갈래, 경기장 번호). 'foe 2 b' 는 ('foe', '2')."""
    kind, *rest = at.split()
    return kind, next((w for w in rest if w.isdigit()), "1")


def parse(text: str) -> list[dict]:
    rows = []
    for block in facts.say(text, back=True).replace("\r", "").split(scmap.TRIGGER_SEP.strip()):
        if "{" not in block:
            continue
        owners = [int(n) for n in re.findall(r'"Player (\d+)"', block[:block.index("{")])]
        head, body = block.split("Actions:")
        when, do = ([(n, [a.strip().strip('"') for a in ARGS.findall(args)]) for n, args in CALL.findall(part)] for part in (head, body))
        rows.append({"owners": owners, "when": when, "do": [d for d in do if d[0] not in SKIP],
                     "keep": any(n == "Preserve Trigger" for n, _ in do)})
    return rows


class Game:
    """odds: 판마다 깨는 확률. seconds: 판마다 걸리는 초. leave: {자리: 나가는 때(초)}. quit: 싸우다 나가는 자리들.

    late: 비콘에 안 올라가는 사람들. hide: 아무도 안 싸우고 버틴다. both: 양쪽이 같은 순간에 전멸한다.
    """

    def __init__(self, rows, design, seats, odds, seconds, seed=0, leave=None, quit=(), late=(), hide=False, both=False,
                 clears_neutral=False):
        self.clears_neutral, self.ignored = clears_neutral, set()
        self.vars = {k: engine.moved(design).get(u, u) for k, u in (engine.MINE_VARS | engine.HOST_VARS).items()}
        self.rows, self.rng, self.d = rows, random.Random(seed), plan.norm(design)
        self.seats, self.present = sorted(seats), set(seats)
        self.odds, self.seconds, self.leave, self.quit = odds, seconds, dict(leave or {}), set(quit)
        self.hide, self.both = hide, both
        self.deaths, self.score, self.result, self.done = {}, {}, {}, set()
        # 유닛 뭉치: [주인, 종류, 자리, 수, 이번 바퀴에 죽었나]
        self.units = [[p, design["marker"], LOBBY, 1, False] for p in self.seats]
        self.switch, self.win = {}, True
        self.walk = {p: self.rng.uniform(2, 12) for p in self.seats if p not in late}
        self.time = self.clock = 0.0
        self.said, self.problems, self.turns = [], [], []
        self.last_state, self.since, self.longest, self.end = None, 0.0, 0.0, 0.0
        self.mine = {p: [self.split(i, r, p) for i, r in enumerate(rows) if p in r["owners"]] for p in [*self.seats, HOST]}

    # --- 조건과 액션 ---

    def split(self, i, row, me):
        """죽음 수 조건은 (열쇠, 아래, 위) 로 미리 풀어 먼저 본다. 거의 모든 시간이 여기에 든다."""
        needs, rest = [], []
        for name, a in row["when"]:
            if name == "Deaths":
                n = int(a[3])
                needs.append(((self.who(a[0], me), a[1]), *{"At least": (n, 1 << 30), "At most": (0, n), "Exactly": (n, n)}[a[2]]))
            elif name != "Always":
                rest.append((name, a))
        return i, row, needs, rest

    @staticmethod
    def compare(v, how, n):
        n = int(n)
        return v >= n if how == "At least" else v <= n if how == "At most" else v == n

    def who(self, word, me):
        return me if word == engine.ME else int(word.split()[-1])

    def active(self, p):
        """트리거의 플레이어 칸이 먹히는 자리인가. 맵에 있는 컴퓨터와, 아직 놀고 있는 사람뿐이다."""
        return p == HOST or p in self.present and p not in self.result

    def count(self, p, kind, place=None):
        if not self.active(p):
            return 0
        return sum(u[3] for u in self.units if u[0] == p and self.like(u[1], kind) and self.within(u[2], place))

    def like(self, unit, kind):
        return kind == unit or kind in ("Men", "Buildings") and fight.is_building(unit) == (kind == "Buildings")

    @staticmethod
    def within(at, place):
        if place is None or at == place:
            return True
        (kind, a), (whole, b) = zone(at), zone(place)
        return whole == ARENA and a == b and kind in (MINE, FOE, GOAL) or place == LOBBY and at == BEACON

    def holds(self, me, name, a):
        if name == "Command":
            return self.compare(self.count(self.who(a[0], me), a[1]), a[2], a[3])
        if name == "Bring":
            return self.compare(self.count(self.who(a[0], me), a[1], a[2]), a[3], a[4])
        if name == "Score":
            return self.compare(self.score.get(self.who(a[0], me), 0), a[2], a[3])
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        if name == "Countdown Timer":
            return self.compare(int(self.clock), *a)
        raise AssertionError(f"모르는 조건 {name}")

    def cut(self, p, kind, place=None):
        if not (self.active(p) or p == 12 and self.clears_neutral):
            return
        for u in self.units:
            if u[0] == p and self.like(u[1], kind) and self.within(u[2], place):
                u[4] = True

    def act(self, me, name, a):
        if name in ("Set Deaths", "Create Unit") and not self.active(self.who(a[0], me)):
            self.ignored.add((name, a[0], a[1]))
        elif name == "Set Deaths":
            key, n = (self.who(a[0], me), a[1]), int(a[3])
            old = self.deaths.get(key, 0)
            self.deaths[key] = n if a[2] == "Set To" else old + n if a[2] == "Add" else max(0, old - n)
        elif name == "Display Text Message":
            self.said.append((self.time, me, a[1]))
        elif name == "Set Countdown Timer":
            self.clock = float(a[1])
        elif name == "Set Score":
            self.score[me] = int(a[2]) + (self.score.get(me, 0) if a[1] == "Add" else 0)
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5
        elif name == "Create Unit" and a[1] == "Map Revealer":
            pass
        elif name == "Create Unit":
            self.units.append([self.who(a[0], me), a[1], a[3], int(a[2]), False])
        elif name in ("Kill Unit At Location", "Remove Unit At Location"):
            self.cut(self.who(a[0], me), a[1], a[3])
        elif name == "Remove Unit":
            self.cut(self.who(a[0], me), a[1])
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        else:
            raise AssertionError(f"모르는 액션 {name}")

    def turn(self, me):
        deaths = self.deaths
        for i, row, needs, rest in self.mine[me]:
            for key, lo, hi in needs:
                if not lo <= deaths.get(key, 0) <= hi:
                    break
            else:
                if (me, i) in self.done or not all(self.holds(me, *c) for c in rest):
                    continue
                for call in row["do"]:
                    self.act(me, *call)
                if not row["keep"]:
                    self.done.add((me, i))

    # --- 세상 ---

    def var(self, name, who=HOST):
        return self.deaths.get((who, self.vars[name]), 0)

    def front(self):
        return [p for p in self.present if self.var("pos", p) == 1 and p not in self.result]

    def drop(self, p):
        """나간 사람. 유닛은 중립이 된다."""
        self.present.discard(p)
        for u in self.units:
            if u[0] == p:
                u[0] = 12

    def world(self):
        for p, at in list(self.walk.items()):
            if self.time >= at and p in self.present:
                for u in self.units:
                    if u[0] == p and u[2] == LOBBY:
                        u[2] = BEACON
        for p, at in self.leave.items():
            if self.time >= at and p in self.present:
                self.drop(p)
        st = self.var("st")
        if st != self.last_state:
            self.longest, self.since = max(self.longest, self.time - self.since), self.time
            if st == engine.PREP:
                self.begin()
            if st in (engine.WON, engine.LOST, engine.GONE) and self.turns:
                self.turns[-1] |= {"to": self.time, "how": engine.STATES[st]}
            self.last_state = st
        if st != engine.FIGHT or not self.turns or self.time < self.end:
            return
        stage, front = self.d["stages"][self.turns[-1]["stage"] - 1], self.turns[-1]["who"]
        if front in self.quit:
            return self.drop(front)
        if self.hide:
            return
        a, kind, lost = stage["arena"], stage["goal"]["kind"], None
        side = lambda u: zone(u[2])[0] if u[0] != 12 and zone(u[2])[1] == str(a) else None
        if not self.win and stage["keep"] and self.rng.random() < .5:
            lost = stage["keep"]                               # 지켜야 하는 것만 잃는다
        for u in self.units:
            if side(u) == FOE and (self.both or self.win and kind != "survive"):
                u[4] = True                                    # 뒤에 나오는 무리도 나오는 대로 잡는다
            if side(u) == MINE and (self.both or not self.win and lost in (None, u[1])):
                u[4] = True
            elif side(u) == MINE and self.win and kind == "reach":
                u[2] = loc(GOAL, a)

    def begin(self):
        """부대가 막 나왔다. 한 사람만, 그 판의 부대를 받았는지 본다."""
        i, front = self.var("stage"), self.front()
        s = self.d["stages"][i - 1]
        first = {}
        for w in s["waves"]:
            if w["after"]:
                break
            for u, n in plan.total(w).items():
                if facts.needs_power(u):                       # 다음 바퀴에 선다
                    continue
                first[u] = first.get(u, 0) + n
        for side, want in ((MINE, s["mine"]), (FOE, first)):
            here, owners = {}, set()
            for u in self.units:
                if zone(u[2])[0] == side and not u[4] and u[0] != 12:
                    here[u[1]] = here.get(u[1], 0) + u[3]
                    owners.add((u[0], zone(u[2])[1]))
            if (here != want or len(owners) != bool(want) or any(a != str(s["arena"]) for _, a in owners)) and self.present == set(self.seats):
                self.problems.append(f"{i}판의 {side} 자리에 {here} 가 있다({owners})")     # 부대가 나오는 바퀴에 나간 때는 다음 바퀴에 넘어간다
        if len(front) > 1:
            self.problems.append(f"맨 앞이 둘이다: {front}")
        self.turns.append({"who": front[0] if front else 0, "stage": i, "from": self.time})
        self.win = self.rng.random() < self.odds[i - 1]
        self.end = self.time + self.d["seconds"]["ready"] * SECOND + self.seconds[i - 1] * self.rng.uniform(.8, 1.2)

    def run(self, limit=7200.0):
        while self.time < limit and self.present - set(self.result):
            for p in sorted(self.present - set(self.result)):
                self.turn(p)
            self.turn(HOST)
            self.units = [u for u in self.units if not u[4]]
            spots = [self.var("pos", p) for p in self.present if self.var("pos", p) not in (0, engine.OUT)]
            if len(spots) != len(set(spots)) and self.var("st") >= engine.REST:
                self.problems.append(f"같은 차례에 둘이 섰다: {spots}")
            self.world()
            self.units = [u for u in self.units if not u[4]]
            self.time += CYCLE
            self.clock = max(0.0, self.clock - CYCLE / SECOND)
        return self

    @property
    def minutes(self):
        return self.time / 60

    def waits(self) -> list[float]:
        """한 사람의 차례가 끝나고 다음 자기 차례가 올 때까지의 초."""
        out, last = [], {}
        for t in self.turns:
            if t["who"] in last:
                out.append(t["from"] - last[t["who"]])
            last[t["who"]] = t.get("to", t["from"])
        return out


CASES = ("보통", "도중에 나감", "차례에 나감", "혼자 남음", "줄 안 섬", "다 실패", "시간만 끔", "동시 전멸")


def play(rows, design, case, people, g, odds, seconds) -> Game:
    rng = random.Random(people * 1000 + g)
    design = plan.norm(design)
    seats = rng.sample(range(1, design["people"] + 1), people)
    some = lambda n: rng.sample(seats, max(0, min(n, people - 1)))
    kw = {"보통": {}, "도중에 나감": {"leave": {p: rng.uniform(1, 400) for p in some(rng.randint(1, 3))}},
          "차례에 나감": {"quit": some(rng.randint(1, 3))}, "혼자 남음": {"leave": {p: rng.uniform(1, 200) for p in some(9)}},
          "줄 안 섬": {"late": rng.sample(seats, rng.randint(1, people))}, "다 실패": {}, "시간만 끔": {"hide": True},
          "동시 전멸": {"both": True}}[case]
    if case == "다 실패":
        odds = [0] * len(odds)
    return Game(rows, design, seats, odds, seconds, seed=g, **kw).run()


def main():
    import recipe
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--games", type=int, default=5, help="인원마다 돌릴 판 수")
    ap.add_argument("--case", action="append", choices=CASES)
    ap.add_argument("--people", type=int, action="append")
    args = ap.parse_args()
    raw, units = recipe.load(args.design)
    d = plan.norm(raw)
    rows, table = parse(engine.Script(d, units).text()), fight.measure(d, units, 6)
    odds, seconds = [fight.win_at(r, plan.levels(d)[2]) for r in table], [r["seconds"] for r in table]
    print("꼴  인원  끝난 판  문제  한 판(분)  차례 수  기다린 시간 평균/최장(초)  이긴 판")
    for case in args.case or CASES:
        for people in args.people or range(1, d["people"] + 1):
            games = [play(rows, d, case, people, g, odds, seconds) for g in range(args.games)]
            waits = [w for g in games for w in g.waits()] or [0]
            print(f"{case}  {people}  {sum(g.present <= set(g.result) for g in games)}/{len(games)}  {sum(bool(g.problems) for g in games)}"
                  f"  {sum(g.minutes for g in games) / len(games):5.1f}  {sum(len(g.turns) for g in games) / len(games):5.1f}"
                  f"  {sum(waits) / len(waits):4.0f}/{max(waits):.0f}  {sum('Victory' in g.result.values() for g in games)}", flush=True)


if __name__ == "__main__":
    main()
