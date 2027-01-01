#!/usr/bin/env python3
"""대진 모의: 만들 맵의 트리거 글을 그대로 읽어 돌리며 진행이 멈추지 않는지 센다.

    python3 bracket.py 설계.json [--games 4] [--case 이탈] [--people 5]

게임 엔진이 아니다. 싸움은 정해진 솜씨에 따라 양쪽 유닛이 줄어드는 것으로 대신한다.
부대끼리의 균형은 fight.py 가 본다.
"""
from __future__ import annotations

import argparse
import random
import re
import statistics

import engine
from layout import Bracket, scmap

SECOND = scmap.GAME_TIME_UNIT            # 게임 시간 1 이 실제로 몇 초인가 (가장 빠름)
CALL = re.compile(r"^\t([A-Z][^(\n]*)\((.*)\);$", re.M)
ARGS = re.compile(r'"(?:[^"\\]|\\.)*"|[^,]+')
SKIP = {"Set Alliance Status", "Center View", "Set Mission Objectives", "Order", "Leaderboard Computer Players",
        "Leader Board Points", "Modify Unit Energy", "Modify Unit Hanger Count", "Set Invincibility", "Preserve Trigger", "Play WAV", "Give Units to Player"}


def parse(text: str) -> list[dict]:
    rows = []
    for block in text.replace("\r", "").split(scmap.TRIGGER_SEP.strip()):
        if "{" not in block:
            continue
        owners = [int(n) for n in re.findall(r'"Player (\d+)"', block[:block.index("{")])]
        head, body = block.split("Actions:")
        when, do = ([(n, [a.strip().strip('"') for a in ARGS.findall(args)]) for n, args in CALL.findall(part)]
                    for part in (head, body))
        if do and do[0][0] == "Wait":
            continue                                    # 하이퍼 트리거
        rows.append({"owners": owners, "when": when, "do": [d for d in do if d[0] not in SKIP],
                     "keep": any(n == "Preserve Trigger" for n, _ in do)})
    return rows


class Rules:
    """트리거를 플레이어마다 추려 둔다. 상태(단계와 경기 상태)별로 다시 추린 목록은 돌면서 쌓인다."""

    def __init__(self, design: dict, units: dict, extra: str = ""):
        self.design = design
        self.b, script = Bracket(design), engine.Script(design, units)
        self.vars, self.size, self.tables = script.vars, script.size, script.tables
        self.rows = parse(script.text(extra))
        self.keys = [self.vars[v][1] for v in ["main", *(f"st{n}" for n in self.tables)]]
        self.mine = {p: [self.split(i, p) for i, r in enumerate(self.rows) if p in r["owners"]]
                     for p in [*range(1, self.b.people + 1)] + [8] * self.b.computer}
        self.cache = {}

    def board(self, me):
        """함께 보는 값을 어느 칸에서 읽는지. 컴퓨터가 있으면 P8, 없으면 저마다 자기 칸이다."""
        return 8 if self.b.computer else me

    def split(self, i, me):
        """죽음 수 조건은 (열쇠, 아래, 위) 로 미리 풀어 둔다. 거의 모든 시간이 여기에 든다."""
        state, deaths, rest = [], [], []
        for name, a in self.rows[i]["when"]:
            if name == "Deaths":
                n, who = int(a[3]), me if a[0] == engine.ME else int(a[0].split()[-1])
                lo, hi = {"At least": (n, 1 << 30), "At most": (0, n), "Exactly": (n, n)}[a[2]]
                (state if a[1] in self.keys and who == self.board(me) else deaths).append(((who, a[1]), lo, hi))
            elif name != "Always":
                rest.append((name, a))
        return i, state, deaths, rest

    def todo(self, me, now):
        key = me, now
        if key not in self.cache:
            at = {(self.board(me), u): v for u, v in zip(self.keys, now)}
            self.cache[key] = [r for r in self.mine[me] if all(lo <= at[k] <= hi for k, lo, hi in r[1])]
        return self.cache[key]


class Game:
    """skill: 자리마다의 솜씨. leave: {자리: 나가는 때(게임 시간)}. fight: 싸우는 꼴. step: 한 바퀴의 게임 시간."""

    def __init__(self, rules: Rules, seats, seed=0, skill=None, leave=None, cpu=None, fight="normal", step=.25):
        self.r, self.b, self.rng, self.step = rules, rules.b, random.Random(seed), step
        self.seats, self.present = set(seats), set(seats)
        self.skill = dict.fromkeys(seats, 1.0) | (skill or {})
        self.cpu = cpu if cpu is not None else [.4 + 1.4 * k / max(1, self.b.rounds - 1) for k in range(self.b.rounds)]
        self.switches, self.mids = set(), {}                                 # 가운데 자리에 서 있는 사람들
        self.leave, self.fight = leave or {}, fight
        # 끝없이 비기기만 해도 끝나는 설계가 아니면 몇 번 비긴 뒤에는 승부를 낸다
        self.ties = float("inf") if rules.design["draw_limit"] and rules.design["max_cups"] else 5
        self.deaths, self.score, self.army, self.marks = {}, {}, {}, {}
        self.time, self.result, self.done, self.said = 0.0, {}, set(), []
        self.matches, self.draws, self.problems = 0, 0, []
        self.busy, self.since, self.longest = {p: 0.0 for p in seats}, 0.0, 0.0
        self.idle, self.longest_idle = dict.fromkeys(seats, 0.0), 0.0        # 마지막으로 싸운 뒤 흐른 시간

    def who(self, word, me):
        return me if word == engine.ME else int(word.split()[-1])

    @staticmethod
    def compare(v, how, n):
        n = int(n)
        return v >= n if how == "At least" else v <= n if how == "At most" else v == n

    def holds(self, me, name, a):
        if name == "Command":
            p = self.who(a[0], me)
            return self.compare(sum(n for (q, u, _), n in self.army.items() if q == p and u == a[1]), a[2], a[3])
        if name == "Score":
            return self.compare(self.score.get(self.who(a[0], me), 0), a[2], a[3])
        if name == "Elapsed Time":
            return self.compare(int(self.time), *a)
        if name == "Switch":
            return (a[0] in self.switches) == (a[1] == "set")
        if name == "Bring":
            p, n = self.who(a[0], me), int(a[2].split()[1])
            if a[2].endswith("mid"):
                return self.compare(int(p in self.mids.get(n, ())), a[3], a[4])
            return self.compare(sum(k for (q, u, at), k in self.army.items() if q == p and u == a[1] and at == n), a[3], a[4])
        raise AssertionError(f"모르는 조건 {name}")

    def cut(self, p, unit, place, most):
        for key in [k for k in self.army if k[0] == p and (place is None or k[2] == place) and unit in ("Men", "Any unit", k[1])]:
            gone = min(most, self.army[key])
            most -= gone
            self.army[key] -= gone
            if not self.army[key]:
                del self.army[key]

    def act(self, me, name, a):
        if name == "Set Deaths":
            # 게임은 P9~P12, 비었거나 나간 자리의 죽음 수를 안 바꾼다. "All players" 는 지금 있는 모두다 (OpenBW 의 trigger_players_pred)
            active, n = self.present | ({8} if self.b.computer else set()), int(a[3])
            for p in active if a[0] == "All players" else {self.who(a[0], me)} & active:
                old = self.deaths.get((p, a[1]), 0)
                self.deaths[p, a[1]] = n if a[2] == "Set To" else old + n if a[2] == "Add" else max(0, old - n)
            return
        if name == "Display Text Message":
            self.said.append((self.time, me, a[1]))
            return
        if name == "Set Switch":
            (self.switches.add if self.rng.random() < .5 else self.switches.discard)(a[0])
            return
        p = self.who(a[0], me) if a else me
        place = next((x for x in a if x.startswith("arena")), None)
        n = int(place.split()[1]) if place else None
        if name == "Set Score":
            self.score[p] = int(a[2]) + (self.score.get(p, 0) if a[1] == "Add" else 0)
        elif name == "Create Unit":
            if a[3].startswith("mark"):
                self.marks[p, a[3]] = a[1]
            elif p != 12:
                where = n if place else a[3]
                self.army[p, a[1], where] = self.army.get((p, a[1], where), 0) + int(a[2])
        elif name == "Move Unit":
            for key in [k for k in self.army if k[0] == p and k[2] == a[3]]:
                self.army[p, key[1], n] = self.army.pop(key)
        elif name in ("Kill Unit At Location", "Remove Unit At Location"):
            if a[3].startswith(("out", "mark", "zone")):         # 어디에 서 있는지는 모른다. 바깥 띠에서 죽는 것은 안 센다
                return
            self.cut(p, a[1], n if place else a[3], 10 ** 6 if a[2] == "All" else int(a[2]))
        elif name == "Kill Unit":
            self.cut(p, a[1], None, 10 ** 6)
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        else:
            raise AssertionError(f"모르는 액션 {name}")

    def host(self, name):
        return self.deaths.get((self.r.board(min(self.present)), self.r.vars[name][1]), 0)

    def state(self):
        at = self.r.board(min(self.present))
        return tuple(self.deaths.get((at, u), 0) for u in self.r.keys)

    def turn(self, me):
        deaths, now = self.deaths, self.state()
        todo, at = self.r.todo(me, now), 0
        while at < len(todo):
            i, _, needs, rest = todo[at]
            at += 1
            for key, lo, hi in needs:
                if not lo <= deaths.get(key, 0) <= hi:
                    break
            else:
                if (me, i) in self.done or not all(self.holds(me, *c) for c in rest):
                    continue
                row = self.r.rows[i]
                for call in row["do"]:
                    self.act(me, *call)
                if not row["keep"]:
                    self.done.add((me, i))
                if (me == 8 or not self.b.computer) and self.state() != now:     # 상태를 바꾸는 것은 진행자뿐이다
                    now = self.state()
                    todo = self.r.todo(me, now)
                    at = next((j for j, r in enumerate(todo) if r[0] > i), len(todo))

    def battle(self):
        for p in self.present - set(self.result):
            self.idle[p] += self.step
            self.longest_idle = max(self.longest_idle, self.idle[p])
        for game in self.r.tables:
            n = self.b.arena(game)
            if self.host(f"st{game}") != engine.FIGHT:
                continue
            sides = sorted({k[0] for k in self.army if k[2] == n})
            if self.fight == "normal" and self.rng.random() < self.step / 6:         # 여섯 박자쯤마다 가운데의 주인이 바뀐다
                self.mids[n] = set(self.rng.sample(sides, self.rng.randint(0, len(sides))))
            self.mids[n] = self.mids.get(n, set()) & set(sides)
            for p in sides:
                if p in self.busy:
                    self.busy[p] += self.step
                    self.idle[p] = 0.0
            both = self.fight == "both" and self.draws < self.ties
            if both:                                    # 양쪽이 같은 순간에 전멸한다
                for k in [k for k in self.army if k[2] == n]:
                    del self.army[k]
            if len(sides) != 2 or both or self.fight == "hide":
                continue
            power = {p: (self.cpu[self.b.round_of(self.host(f"cur{game}") if f"cur{game}" in self.r.vars else game) - 1] if p not in self.seats else self.skill[p])
                     * sum(v for k, v in self.army.items() if k[0] == p and k[2] == n) ** .5 for p in sides}
            for p, q in (sides, sides[::-1]):
                for k in [k for k in self.army if k[0] == p and k[2] == n]:
                    if self.rng.random() < .06 * self.step * power[q]:
                        self.army[k] -= 1
                        if not self.army[k]:
                            del self.army[k]

    def watch(self, before):
        now = self.state()
        if now == before:
            self.longest = max(self.longest, self.time - self.since)
            return
        self.since = self.time
        for i, n in enumerate(self.r.tables, 1):
            if now[i] == engine.FIGHT and before[i] == engine.ENTER:
                self.matches += 1
                owners = {k[0] for k in self.army if k[2] == self.b.arena(n)}
                if len(owners) != 2 and self.present == self.seats:
                    self.problems.append(f"경기 {n} 에 {sorted(owners)} 만 있다")
            self.draws += now[i] == engine.DRAW and before[i] != engine.DRAW

    def run(self, limit=40000.0):
        while self.time < limit and self.present - set(self.result):
            for p, when in self.leave.items():
                if self.time >= when:
                    self.present.discard(p)
            before = self.state()
            for p in sorted(self.present - set(self.result)):
                self.turn(p)
            if self.b.computer:
                self.turn(8)
            self.watch(before)
            self.battle()
            self.time += self.step
        return self

    @property
    def minutes(self):
        return self.time * SECOND / 60


def away(rng, seats, stay):
    """stay 명만 남기고 나머지가 아무 때나 나간다."""
    return {p: rng.uniform(1, 500) for p in rng.sample(seats, max(0, len(seats) - stay))}


def settles(design: dict) -> bool:
    """안 싸우고 숨기만 하는 둘도 끝이 나는 설계인지. 시간 제한, 비기는 횟수, 대회 수를 모두 정해야 그렇다. 원본은 셋 다 없다."""
    return design["rules"]["overtime"] != "none" and bool(design["draw_limit"] and design["max_cups"])


CASES = {
    "보통": lambda rng, seats: {},
    "이탈": lambda rng, seats: {"leave": away(rng, seats, rng.randint(1, max(1, len(seats) - 1)))},
    "혼자 남음": lambda rng, seats: {"leave": away(rng, seats, 1)},
    "모두 숨기": lambda rng, seats: {"fight": "hide"},
    "동시 전멸": lambda rng, seats: {"fight": "both"},
    "컴퓨터 압승": lambda rng, seats: {"cpu": [40] * 9},
}


def play(rules, case, people, g, **kw) -> Game:
    rng = random.Random(people * 1000 + g)
    seats = sorted(rng.sample(range(1, rules.b.people + 1), people))
    skill = {p: rng.uniform(.85, 1.2) for p in seats}
    return Game(rules, seats, seed=g, **{"skill": skill} | CASES[case](rng, seats) | kw).run()


def main():
    import recipe
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--games", type=int, default=3, help="인원마다 돌릴 판 수")
    ap.add_argument("--case", action="append", choices=CASES)
    ap.add_argument("--people", type=int, action="append")
    args = ap.parse_args()
    design, units = recipe.load(args.design)
    rules = Rules(design, units)
    print("꼴  인원  끝난 판  멈춤  한 판(분)  대회  경기  재경기  상태가 안 바뀐 최장(초)  직접 싸운 시간  승자 수")
    for case in args.case or [c for c in CASES if c != "모두 숨기" or settles(design)]:
        for people in args.people or range(1, rules.b.people + 1):
            rows = [play(rules, case, people, g) for g in range(args.games)]
            ok = [g for g in rows if g.present <= set(g.result) and not g.problems]
            mean = lambda f: statistics.mean(f(g) for g in rows)
            print(f"{case}  {people}   {len(ok):4}   {len(rows) - len(ok):4}   {mean(lambda g: g.minutes):7.1f}"
                  f"   {mean(lambda g: g.host('cup')):5.1f}  {mean(lambda g: g.matches):5.1f}  {mean(lambda g: g.draws):4.1f}"
                  f"   {max(g.longest for g in rows) * SECOND:8.0f}"
                  f"   {mean(lambda g: statistics.mean(g.busy.values()) / g.time) * 100:7.0f}%"
                  f"   {mean(lambda g: list(g.result.values()).count('Victory')):6.2f}", flush=True)


if __name__ == "__main__":
    main()
