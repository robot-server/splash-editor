#!/usr/bin/env python3
"""설계의 난이도를 재는 모의. 게임이 아니라 근사다.

    python3 simulate.py 설계.json                 # 기준과 견준 결과
    python3 simulate.py 설계.json --games 120     # 더 많이 돌려 본다

지형을 실제로 만들어 걷는 칸을 얻고, 타일 한 칸을 단위로 대원과 술래를 움직인다. 규칙은 recipe.py 의
트리거와 같게 적었다: 문은 나오는 칸으로 옮기고, 막은 유닛은 문 앞 한 칸을 막고, 컴퓨터 술래는 같은 방에서
본 뒤 remember 초 동안 쫓는다. 사람은 '서투름·보통·잘함' 세 가지로 흉내 낸다. 총에 맞아 줄어든 체력은 차오르지 않는다.
"""
from __future__ import annotations

import heapq
import random
import statistics
import sys

import recipe

STEP = 0.2
TILE_SPEED = recipe.FPS / 32                       # 픽셀/프레임 -> 타일/초
SKILL = {                                          # 알아채는 데 걸리는 초, 길을 잘못 고르는 비율, 막기와 쏘기를 쓰는 비율
    "서투름": (1.3, 0.40, 0.25, 0.25), "보통": (0.7, 0.18, 0.60, 0.55), "잘함": (0.35, 0.04, 0.90, 0.85)}
ONE_WAY = ["숨기만", "막기만", "쏘기만", "도망만"]
# 기준. 근거는 NOTES.md '최소 품질'
BAND = {"서투름": (0.04, 0.45), "보통": (0.22, 0.72), "잘함": (0.55, 0.97)}
ONE_WAY_MAX, CREW_BAND, QUIET_MAX = 0.25, (0.15, 0.85), 80
SEED = 20


class World:
    def __init__(self, D, grid):
        self.D = D
        w, h = D.size
        ok = {(x, y) for y in range(h) for x in range(w)
              if sum(sum(grid[my][x * 4:x * 4 + 4]) for my in range(y * 4, y * 4 + 4)) >= 12}
        self.near, self.room = {}, {}
        for r in range(len(D.d["rooms"])):
            queue = [D.middle(D.room_of.index(r))]
            queue += [s["out"] for s in D.sides if D.room_of[s["cell"]] == r]
            while queue:
                t = queue.pop()
                if t in self.near or t not in ok:
                    continue
                self.room[t] = r
                x, y = t
                self.near[t] = [(x + a, y + b) for a in (-1, 0, 1) for b in (-1, 0, 1) if (a or b)
                                and (x + a, y + b) in ok and (x + a, y) in ok and (x, y + b) in ok]
                queue += self.near[t]
        self.door = {s["in"]: i for i, s in enumerate(D.sides)}
        self.mouth = {s["mouth"]: i for i, s in enumerate(D.sides)}
        self.of_room = [[i for i, s in enumerate(D.sides) if D.room_of[s["cell"]] == r] for r in range(len(D.d["rooms"]))]
        self.cell = {t: D.cell_at(t) for t in self.near}
        for t, c in self.cell.items():             # 방 네모 밖으로 번진 칸은 같은 방의 가까운 네모로 친다
            if c is None:
                self.cell[t] = min((c for c in range(len(D.cells)) if D.room_of[c] == self.room[t]),
                                   key=lambda c: gap(t, D.middle(c)))
        self.memo = {}
        self.nook = [{s["in"], s["out"]} for s in D.sides]
        for s in D.sides:                          # 문 안쪽 홈은 그 문이 붙은 네모로 친다
            self.cell[s["in"]] = self.cell[s["out"]] = s["cell"]
        self.posts = {}

    def leads(self, at, room, shut):
        """at 에 서 있을 때, 어느 문으로 술래가 들어와도 다른 문까지 몇 초 앞서는지의 최솟값."""
        doors, sides, worst = self.of_room[room], self.D.sides, 99.0
        for i in doors:
            if gap(at, sides[i]["mouth"]) < 3:     # 문 바로 앞이면 들어오자마자 닿는다. 막아 두었으면 괜찮다
                worst = min(worst, 1.0 if i in shut else -5.0)
            ways = [(self.dist(sides[j]["in"]).get(sides[i]["mouth"], 99) - self.dist(sides[j]["in"]).get(at, 99)) / (4 * TILE_SPEED)
                    - 1.2 * (j in shut) - 1.2 * (j ^ 1 in shut) for j in doors if j != i]
            worst = min(worst, max(ways, default=-5.0) + (3 if i in shut else 0))
        return worst

    def post(self, room, shut):
        """그 방에서 기다리기 가장 좋은 칸."""
        key = room, frozenset(i for i in shut if self.room[self.D.sides[i]["mouth"]] == room or i ^ 1 in self.of_room[room])
        if key not in self.posts:
            self.posts[key] = max((t for t in self.near if self.room[t] == room and (t[0] + t[1]) % 2 == 0
                                   and self.D.cell_at(t) is not None and t not in self.mouth),
                                  key=lambda t: self.leads(t, room, key[1]))
        return self.posts[key]

    def dist(self, goal):
        """같은 방 안에서 goal 까지 몇 타일인지. 한 번 셈한 것은 남겨 둔다."""
        D, got = self.D, self.memo.get(goal)
        if got is None:
            got, queue = {goal: 0}, [(0, goal)]
            while queue:
                d, t = heapq.heappop(queue)
                if d > got[t]:
                    continue
                inner = {D.sides[self.mouth[t]]["out"]} if t in self.mouth and t != goal else ()
                for q in self.near.get(t, ()):
                    if inner and goal not in self.nook[self.mouth[t]] and q not in inner:
                        continue                   # 문 앞 칸은 그 문을 쓸 때만 밟는다. 막아 둔 유닛을 비켜 간다
                    far = d + (1.41 if q[0] != t[0] and q[1] != t[1] else 1)
                    if far < got.get(q, 9999):
                        got[q] = far
                        heapq.heappush(queue, (far, q))
            self.memo[goal] = got
        return got

    def step(self, at, goal):
        """goal 쪽으로 한 칸. 이미 닿았거나 길이 없으면 제자리."""
        table = self.dist(goal)
        here = table.get(at)
        if not here:
            return at
        ways = [q for q in self.near[at] if q not in self.mouth or q == goal or {goal, at} & self.nook[self.mouth[q]]]
        return min(ways, key=lambda q: table.get(q, 9999) + gap(q, at), default=at)


def gap(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


class Body:
    def __init__(self, at, speed):
        self.at, self.speed, self.left = at, speed * TILE_SPEED, 0.0


class Runner(Body):
    def __init__(self, W, at, how, rng):
        super().__init__(at, recipe.RUNNERS[W.D.runner["unit"]])
        self.how, self.alive, self.notice, self.exit = how, True, 0.0, None
        self.came, self.wary = None, 0.0          # 방금 지나온 문과, 아직 뒤를 조심하는 시간
        self.job = None                            # 막으러 가는 중: (유닛, 문)
        self.react, self.err, self.block, self.shoot = SKILL.get(how, SKILL["보통"])
        if how in ONE_WAY:
            self.block = float(how == "막기만")
            self.shoot = float(how == "쏘기만")
        self.calm = rng.random() > 1.5 * self.err
        self.brave = rng.random() < self.shoot


class Zombie(Body):
    def __init__(self, W, at, form, human=False):
        self.form, self.human, self.catches = form, human, 0
        super().__init__(at, recipe.ZOMBIES[W.D.forms[form]["unit"]])
        self.hp = W.D.forms[form]["hp"]
        self.goal, self.mem, self.think, self.clue, self.stuck = W.cell[at], 0.0, 99.0, 0, None
        self.aim, self.look, self.lead = at, 0.0, True

    def grow(self, W):
        forms = W.D.forms
        while self.form + 1 < len(forms) and self.catches >= forms[self.form + 1]["catches"]:
            self.form += 1
            self.hp, self.speed = forms[self.form]["hp"], recipe.ZOMBIES[forms[self.form]["unit"]] * TILE_SPEED


class Game:
    """한 판. people 이 1이면 컴퓨터 술래가 때맞춰 나오고, 여럿이면 한 명이 뽑힌다."""

    def __init__(self, W, how, people, rng):
        self.W, self.rng, D = W, rng, W.D
        cells = list(W.near)
        # 흩어지는 시간 동안 아무 방에나 가 있다고 본다. 걸어서 갈 수 있는 거리만 고른다.
        reach = D.n["scatter"] * recipe.RUNNERS[D.runner["unit"]] * TILE_SPEED * 0.7
        self.runners = []
        for p in range(people):
            home = tuple(D.d["starts"][p])
            far = [t for t in cells if gap(t, home) < reach]
            self.runners.append(Runner(W, rng.choice(far), how[p % len(how)], rng))
        self.zombies, self.t, self.quiet, self.longest = [], 0.0, 0.0, 0.0
        self.blocks = [[tuple(p["at"]), next(b for b in D.blockers if b["unit"] == p["unit"])] for p in D.d["props"]]
        self.hp = [b["hp"] for _at, b in self.blocks]
        self.shut = {}                             # 막힌 문 -> 막은 유닛 번호
        self.waves = 0
        self.solo = people == 1
        self.helped = people <= D.d["alone_upto"]     # 사람이 적으면 뒤쪽 컴퓨터 술래가 거든다
        if not self.solo:
            first = self.runners.pop(rng.randrange(people))
            self.zombies.append(Zombie(W, first.at, 0, True))
            self.waves = 1

    def play(self):
        W, D, end = self.W, self.W.D, self.W.D.n["survive"]
        waves = D.d["alone"]
        while self.t < end:
            if self.helped and self.waves < len(waves) and self.t >= waves[self.waves]["at"]:
                self.zombies.append(Zombie(W, tuple(D.d["nest"]), waves[self.waves]["form"]))
                self.zombies[-1].lead = not self.waves     # 뒤에 나온 술래는 꽁무니를 쫓지 않고 다른 길로 돈다
                self.waves += 1
            for z in self.zombies:
                self.zombie(z)
            for r in self.runners:
                if r.alive:
                    self.runner(r)
            self.touch()
            self.zombies = [z for z in self.zombies if z.hp > 0]
            if not any(r.alive for r in self.runners):
                return "감염", self.t
            if not self.zombies and (not self.solo or self.waves == len(waves)):
                return "처치", self.t
            near = any(W.room[z.at] == W.room[r.at] for z in self.zombies for r in self.runners if r.alive)
            self.quiet = 0.0 if near else self.quiet + STEP
            self.longest = max(self.longest, self.quiet)
            self.t += STEP
        return "버팀", self.t

    # -- 움직임 -------------------------------------------------------
    def walk(self, who, goal):
        """goal 로 걷는다. 막힌 문 앞이면 그 문 번호를 돌려준다. 문을 지나면 멈춘다."""
        W = self.W
        who.left += who.speed * STEP
        while who.left >= 1:
            nxt = W.step(who.at, goal)
            if nxt == who.at:
                who.left = 0.0
                return None
            if W.mouth.get(nxt) in self.shut:
                who.left = 0.0
                return W.mouth[nxt]
            who.left -= 1.41 if nxt[0] != who.at[0] and nxt[1] != who.at[1] else 1
            who.at = nxt
            if nxt in W.door:
                who.at = W.D.sides[W.door[nxt] ^ 1]["out"]
                who.left = 0.0
                return None
        return None

    def zombie(self, z):
        W, D, rng = self.W, self.W.D, self.rng
        if z.stuck is not None:
            if z.stuck not in self.shut:
                z.stuck = None
            else:
                i = self.shut[z.stuck]
                form = D.forms[z.form]
                self.hp[i] -= max(1, form["damage"] - self.blocks[i][1]["armor"]) * STEP / (recipe.SWING[form["unit"]] / recipe.FPS)
                if self.hp[i] <= 0:
                    del self.shut[z.stuck]
                return
        prey = [r for r in self.runners if r.alive]
        here = [r for r in prey if W.room[r.at] == W.room[z.at]]
        ai = D.d["hunter"]
        if here:
            who = min(here, key=lambda r: gap(r.at, z.at))
            z.mem, z.goal, z.think = 5.0 if z.human else ai["remember"] if z.lead else 0.0, W.cell[who.at], 0.0 if z.lead else 99.0
            if z.human or self.t >= z.look:        # 컴퓨터 술래는 0.5초마다 대원이 있던 자리로 다시 간다
                z.aim, z.look = who.at, self.t + 0.5
            z.stuck = self.walk(z, z.aim if z.aim in W.dist(z.at) else who.at)
            return
        z.mem -= STEP
        if z.mem > 0 and prey:
            z.goal = W.cell[min(prey, key=lambda r: gap(r.at, z.at)).at]
        else:
            z.think += STEP * (4 if gap(z.at, D.middle(z.goal)) < 1.5 and not z.human else 1)
            if z.think >= ai["wander"]:
                z.think, z.clue = 0.0, z.clue + 1
                z.goal = rng.randrange(16) % len(D.cells)
                if z.clue >= ai["clue"] and prey:
                    z.goal, z.clue = W.cell[rng.choice(prey).at], 0
        c = W.cell[z.at]
        nxt = D.hop[z.goal][c]
        side = D.links[c].get(nxt) if c != z.goal else None
        z.stuck = self.walk(z, D.middle(nxt) if side is None else D.sides[side]["in"])

    def go(self, r, goal):
        """대원이 걷는다. 막아 둔 문 앞이면 그 유닛을 빌려 옆으로 치운다."""
        jam = self.walk(r, goal)
        if jam is not None:
            self.blocks[self.shut.pop(jam)][0] = r.at
            r.left = -r.speed * 0.6

    def runner(self, r):
        W, D, rng = self.W, self.W.D, self.rng
        room = W.room[r.at]
        r.wary -= STEP
        foes = [z for z in self.zombies if W.room[z.at] == room and z.stuck not in self.shut]
        jammed = [z for z in self.zombies if W.room[z.at] == room and z.stuck in self.shut]
        gun = lambda z: setattr(z, "hp", z.hp - D.runner["damage"] * STEP / recipe.shot_seconds())
        if r.how == "숨기만":
            return
        if r.how == "쏘기만":
            shot = [z for z in foes + jammed if gap(z.at, r.at) <= 4.5]
            return gun(shot[0]) if shot else None
        if foes:
            r.notice += STEP
            if r.notice < r.react:
                return
            if r.job and min(gap(z.at, r.at) for z in foes) < 6:
                r.job = None
            if r.job is None:
                return self.flee(r, room, foes)
        else:
            r.notice, r.exit = max(0.0, r.notice - STEP / 4), None
        if r.job:
            return self.carry(r)
        if jammed and r.how != "막기만":            # 막힌 술래를 쏘다가, 뚫리기 전에 먼저 나간다
            z = min(jammed, key=lambda z: gap(z.at, r.at))
            i = self.shut[z.stuck]
            holds = recipe.hold_seconds(D.forms[z.form], self.blocks[i][1]) * self.hp[i] / self.blocks[i][1]["hp"]
            ways = [i for i in W.of_room[room] if i != z.stuck]
            out = max((W.dist(D.sides[i]["in"]).get(z.at, 99) / z.speed - W.dist(D.sides[i]["in"]).get(r.at, 99) / r.speed
                       - 1.2 * (i in self.shut) - 1.2 * (i ^ 1 in self.shut)) for i in ways)
            if holds + out < 2.5:
                return self.flee(r, room, jammed)
            if not r.brave:
                return self.go(r, W.post(room, self.shut))
            if gap(z.at, r.at) > 4:
                self.go(r, D.sides[z.stuck]["mouth"])
            else:
                gun(z)
            return
        if r.wary > 0 and r.came in W.of_room[room]:   # 뒤쫓아 올 문에서 먼 문 앞까지 물러나 기다린다
            risky = self.risky(r)
            back = max(W.of_room[room], key=lambda i: (i not in risky, min(gap(D.sides[i]["mouth"], D.sides[j]["mouth"]) for j in risky)))
            self.go(r, D.sides[back]["mouth"])
            return
        # 조용할 때 미리 막아 두면 제 나갈 길도 막는다. '막기만' 하는 사람만 그렇게 한다
        openings = [i for i in W.of_room[room] if i not in self.shut]
        if r.how == "막기만" and openings and rng.random() < STEP:
            self.plan(r, room, rng.choice(openings))
        elif r.calm:
            self.go(r, W.post(room, self.shut))

    def risky(self, r):
        """지금 방에서, 쫓아오던 술래가 있던 방으로 난 문들."""
        W, sides = self.W, self.W.D.sides
        from_room = W.D.room_of[sides[r.came ^ 1]["cell"]]
        return [i for i in W.of_room[W.room[r.at]] if W.D.room_of[sides[i ^ 1]["cell"]] == from_room] or [r.came]

    def flee(self, r, room, foes):
        """술래보다 먼저 닿는 문으로 달아난다. 막아 둔 문은 치우는 시간을 더 친다."""
        W, D, rng = self.W, self.W.D, self.rng
        score = []
        for i in W.of_room[room]:
            table = W.dist(D.sides[i]["in"])
            mine = table.get(r.at, 999) / r.speed + (1.2 if i in self.shut else 0) + (1.2 if i ^ 1 in self.shut else 0)
            theirs = min(table.get(z.at, 999) / z.speed for z in foes)
            if r.wary > 0 and i in self.risky(r):  # 쫓아오던 술래가 저 문 너머에 있다
                theirs = -1.0
            score.append((theirs - mine + (0.3 if i == r.exit else 0), i))
        score.sort(reverse=True)
        if r.exit not in W.of_room[room]:          # 달아나기 시작할 때 한 번, 길을 잘못 고르는 사람이 있다
            r.exit = score[min(len(score) - 1, 1 if rng.random() < r.err else 0)][1]
        elif r.calm:
            r.exit = score[0][1]
        r.lead = min(W.dist(D.sides[r.exit]["in"]).get(z.at, 99) / z.speed for z in foes)
        self.go(r, D.sides[r.exit]["in"])
        if W.room[r.at] != room:                   # 문을 지났다. 바로 막을지 정한다
            came = min(W.of_room[W.room[r.at]], key=lambda i: gap(D.sides[i]["out"], r.at))
            r.exit, r.notice, r.came, r.wary = None, r.react, came, 3.0
            if rng.random() < r.block:             # 막을 틈이 있어 보이면 바로 막는다
                self.plan(r, W.room[r.at], came)
                if r.job:
                    at, mouth = self.blocks[r.job[0]][0], D.sides[came]["mouth"]
                    need = 0.4 + (2 if gap(r.at, at) <= 1.5 else gap(r.at, at) + gap(at, mouth)) / r.speed
                    if need + r.react / 4 > r.lead:
                        r.job = None

    def plan(self, r, room, door):
        free = [i for i, (at, _b) in enumerate(self.blocks) if self.hp[i] > 0 and i not in self.shut.values() and self.W.room.get(at) == room]
        if free and door not in self.shut:
            r.job = (min(free, key=lambda i: gap(self.blocks[i][0], r.at)), door)

    def carry(self, r):
        """빌린 유닛 곁으로 가서 문 앞까지 함께 간다."""
        i, door = r.job
        mouth = self.W.D.sides[door]["mouth"]
        if self.hp[i] <= 0 or door in self.shut or i in self.shut.values():
            r.job = None
        elif r.at in (mouth, self.W.D.sides[door]["out"], self.W.D.sides[door]["in"]):   # 문 앞을 먼저 비켜 준다
            clear = [q for q in self.W.near[mouth] if self.W.D.cell_at(q) is not None and q not in self.W.mouth]
            self.go(r, min(clear, key=lambda q: gap(q, self.blocks[i][0])))
        elif gap(self.blocks[i][0], r.at) > 1.5 and gap(self.blocks[i][0], mouth) > 1.5:
            self.go(r, self.blocks[i][0])
        elif gap(r.at, mouth) > 1.5:
            self.go(r, mouth)
            self.blocks[i][0] = r.at
        else:
            self.blocks[i][0], self.shut[door], r.job = mouth, i, None

    def touch(self):
        for r in self.runners:
            if not r.alive:
                continue
            for z in self.zombies:
                if self.W.room[z.at] == self.W.room[r.at] and gap(z.at, r.at) <= 1.2 and z.hp > 0 and z.stuck not in self.shut:
                    r.alive = False
                    if not self.solo:
                        z.catches += 1
                        z.grow(self.W)
                        self.zombies.append(Zombie(self.W, r.at, 0, True))
                    break


def measure(W, how, people, games, seed=SEED):
    rng = random.Random(f"{seed}/{how}/{people}")
    out = []
    for _ in range(games):
        g = Game(W, how, people, rng)
        what, t = g.play()
        out.append((what, t, sum(r.alive for r in g.runners), g.longest))
    return out


def rate(rows):
    return sum(w != "감염" for w, *_ in rows) / len(rows)


def judge(D, grid, games=100):
    """기준과 견준 글과, 기준에 못 미친 까닭."""
    W, bad, line = World(D, grid), [], ["[1인] 버틴 비율"]
    everyone = []
    for how, (low, high) in BAND.items():
        rows = measure(W, [how], 1, games)
        everyone += rows
        got = rate(rows)
        kills = sum(w == "처치" for w, *_ in rows) / len(rows)
        line.append(f"  {how} {got:.0%} (기준 {low:.0%}~{high:.0%}, 술래를 모두 잡은 판 {kills:.0%}, "
                    f"잡힌 때 가운뎃값 {statistics.median([t for w, t, *_ in rows if w == '감염'] or [0]):.0f}초)")
        if got < low:
            bad.append(f"혼자 할 때 '{how}' 이 {got:.0%} 만 버팁니다. 너무 어렵습니다. 막는 유닛을 늘리거나 체력을 올리고, "
                       "빠른 컴퓨터 술래(alone)를 늦추거나 hunter.clue 를 키우세요.")
        if got > high:
            bad.append(f"혼자 할 때 '{how}' 이 {got:.0%} 나 버팁니다. 너무 쉽습니다. 빠른 컴퓨터 술래(alone)를 앞당기거나 "
                       "hunter.clue 를 줄이고, 막는 유닛의 체력이나 수를 줄이세요.")
    line.append("[1인] 한 가지만 되풀이할 때")
    for how in ONE_WAY:
        got = rate(measure(W, [how], 1, games))
        line.append(f"  {how} {got:.0%} (기준 {ONE_WAY_MAX:.0%} 이하)")
        if got > ONE_WAY_MAX:
            fix = {"숨기만": "hunter.clue 를 줄여 숨은 곳을 더 자주 뒤지게 하세요", "막기만": "막는 유닛의 체력이나 한 방에 있는 수를 줄이세요",
                   "쏘기만": "술래 체력을 올리거나 대원 피해를 줄이세요", "도망만": "빠른 컴퓨터 술래(alone)를 앞당기세요"}[how]
            bad.append(f"'{how}' 되풀이해도 {got:.0%} 이깁니다. {fix}.")
    line.append("[여럿] 대원이 이긴 판")
    for people in (2, 4, 6):
        rows = measure(W, ["보통", "잘함", "서투름"], people, games)
        everyone += rows
        got = rate(rows)
        line.append(f"  {people}명 {got:.0%} (기준 {CREW_BAND[0]:.0%}~{CREW_BAND[1]:.0%}), 남은 대원 평균 {statistics.mean(n for _w, _t, n, _q in rows):.1f}명")
        if got < CREW_BAND[0]:
            bad.append(f"{people}명일 때 대원이 {got:.0%} 만 이깁니다. 진화에 드는 수를 늘리거나 막는 유닛을 더하세요.")
        if got > CREW_BAND[1]:
            bad.append(f"{people}명일 때 대원이 {got:.0%} 나 이깁니다. 버티는 시간을 늘리거나 술래 체력을 올리세요.")
    quiet = statistics.mean(q for *_, q in everyone)
    line.append(f"가장 오래 아무도 안 만난 시간 평균 {quiet:.0f}초 (기준 {QUIET_MAX}초 이하)")
    if quiet > QUIET_MAX:
        bad.append(f"쫓기지 않는 시간이 평균 {quiet:.0f}초나 이어집니다. 방 수를 줄이거나 hunter.clue 를 줄이세요.")
    return "\n".join(line), bad


def main():
    import argparse
    import os
    import tempfile
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--games", type=int, default=100)
    args = ap.parse_args()
    D = recipe.Design(recipe.read(args.design))
    with tempfile.TemporaryDirectory() as tmp:
        b = recipe.Builder(os.path.join(tmp, "w.scx"), D)
        b.terrain()
        report, bad = judge(D, b.walk(), args.games)
    print(report, *bad, sep="\n")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
