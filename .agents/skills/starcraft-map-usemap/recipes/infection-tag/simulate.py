#!/usr/bin/env python3
"""설계의 난이도를 재는 모의. 게임이 아니라 근사다.

    python3 simulate.py 설계.json                 # 기준과 견준 결과
    python3 simulate.py 설계.json --games 400     # 더 많이 돌려 본다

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
BAND = {"서투름": (0.0, 0.45), "보통": (0.22, 0.72), "잘함": (0.55, 0.97)}
ONE_WAY_MAX, CREW_BAND, QUIET_MAX = 0.25, (0.15, 0.85), 90
GAMES = 160
LASTS = 40                                         # 서투른 사람도 이만큼은 버티다 잡혀야 한다(초)
FIRST, EARLY, EARLY_MAX = (8, 150), 30, 0.7        # 여럿일 때 첫 감염이 나는 때, 처음에 몰리는 비율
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

    def nearest(self, at, goal):
        """겹친 칸들 가운데 goal 에 가장 가까운 칸. 트리거에서 뒤에 적은 명령이 이기는 것과 같다."""
        order = {c: n for n, c in enumerate(self.D.hop[goal])}
        x, y = at
        here = [c for c, (a, b, w, h) in enumerate(self.D.cells) if a - 1 <= x <= a + w and b - 1 <= y <= b + h
                and self.D.room_of[c] == self.room[at]]
        return min([self.cell[at], *here], key=order.get)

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
        super().__init__(at, recipe.RUNNERS[W.D.runner["unit"]][0])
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
        self.been = {}                             # 사람 술래가 방마다 마지막으로 들른 때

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
        reach = D.n["scatter"] * recipe.RUNNERS[D.runner["unit"]][0] * TILE_SPEED * 0.7
        self.runners = []
        for p in range(people):
            home = tuple(D.d["starts"][p])
            far = [t for t in cells if gap(t, home) < reach]
            self.runners.append(Runner(W, rng.choice(far), how[p % len(how)], rng))
        self.zombies, self.t, self.quiet, self.longest = [], 0.0, 0.0, 0.0
        self.caught = []                           # 감염이 일어난 때
        self.blocks = [[tuple(p["at"]), next(b for b in D.blockers if b["unit"] == p["unit"])] for p in D.d["props"]]
        self.hp = [b["hp"] for _at, b in self.blocks]
        self.shut = {}                             # 막힌 문 -> 막은 유닛 번호
        self.sent = {}                             # 문 앞으로 가는 중인 유닛 -> [문, 보낸 사람, 방, 남은 초]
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
            if self.helped and self.waves < len(waves) and (self.t >= waves[self.waves]["at"] or self.solo and not self.zombies):
                self.zombies.append(Zombie(W, tuple(D.d["nest"]), waves[self.waves]["form"]))
                self.zombies[-1].lead = not self.waves     # 뒤에 나온 술래는 꽁무니를 쫓지 않고 다른 길로 돈다
                self.waves += 1
            for z in self.zombies:
                self.zombie(z)
            for r in self.runners:
                if r.alive:
                    self.runner(r)
            self.send()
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
        elif z.human:                              # 사람 술래는 쉬지 않고, 가장 오래 안 들른 옆 방으로 간다
            room = W.room[z.at]
            z.been[room] = self.t
            if W.room[D.middle(z.goal)] == room:
                near = {W.D.room_of[D.sides[i ^ 1]["cell"]] for i in W.of_room[room]}
                pick = min(near, key=lambda r: (z.been.get(r, -1), rng.random()))
                z.goal = D.room_of.index(pick)
        else:
            z.think += STEP * (4 if gap(z.at, D.middle(z.goal)) < 1.5 and not z.human else 1)
            if z.think >= ai["wander"]:
                z.think, z.clue = 0.0, z.clue + 1
                z.goal = rng.randrange(16) % len(D.cells)
                if z.clue >= ai["clue"] and prey:
                    z.goal, z.clue = W.cell[rng.choice(prey).at], 0
                if gap(z.at, D.middle(z.goal)) < 1.5:  # 서 있는 방이 또 뽑혔으면 바로 다시 고른다
                    z.think = 99.0
        c = W.nearest(z.at, z.goal)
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
        far = recipe.RUNNERS[D.runner["unit"]][2]
        gun = lambda z: setattr(z, "hp", z.hp - max(1, D.runner["damage"] - D.forms[z.form].get("armor", 0))
                                * STEP / recipe.shot_seconds(D.runner["unit"]))
        if r.how == "숨기만":
            return
        if r.how == "쏘기만":
            shot = [z for z in foes + jammed if gap(z.at, r.at) <= far + 0.5]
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
            if gap(z.at, r.at) > far:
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
                    need = 0.4 + max(0, gap(r.at, at) - 1.5) / r.speed + gap(at, mouth) / (recipe.BLOCKERS[self.blocks[r.job[0]][1]["unit"]] * TILE_SPEED)
                    if need + r.react / 4 > r.lead:
                        r.job = None

    def plan(self, r, room, door):
        free = [i for i, (at, _b) in enumerate(self.blocks) if self.hp[i] > 0 and i not in self.shut.values() and i not in self.sent and self.W.room.get(at) == room]
        if free and door not in self.shut and all(row[0] != door for row in self.sent.values()):
            r.job = (min(free, key=lambda i: gap(self.blocks[i][0], r.at)), door)

    def carry(self, r):
        """막을 유닛에 다가가 내 것으로 만들고 문 앞으로 보낸다. 같은 방에 있는 동안은 떨어져 있어도 말을 듣는다."""
        i, door = r.job
        mouth = self.W.D.sides[door]["mouth"]
        if self.hp[i] <= 0 or door in self.shut or i in self.shut.values() or i in self.sent:
            r.job = None
        elif gap(self.blocks[i][0], r.at) > 1.5:
            self.go(r, self.blocks[i][0])
        else:
            at, kind = self.blocks[i]
            self.sent[i] = [door, r, self.W.room[r.at], 0.4 + gap(at, mouth) / (recipe.BLOCKERS[kind["unit"]] * TILE_SPEED)]
            r.job = None

    def send(self):
        """보낸 유닛이 문 앞에 닿으면 문이 막힌다. 보낸 사람이 방을 나가거나 잡히면 그 자리에 선다."""
        for i, row in list(self.sent.items()):
            door, r, room, _left = row
            row[3] -= STEP
            if not r.alive or self.W.room[r.at] != room or door in self.shut:
                del self.sent[i]
            elif row[3] <= 0:
                del self.sent[i]
                self.blocks[i][0], self.shut[door] = self.W.D.sides[door]["mouth"], i

    def touch(self):
        for r in self.runners:
            if not r.alive:
                continue
            for z in self.zombies:
                if self.W.room[z.at] == self.W.room[r.at] and gap(z.at, r.at) <= 1.2 and z.hp > 0 and z.stuck not in self.shut:
                    r.alive = False
                    self.caught.append(self.t)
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
        out.append({"끝": what, "초": t, "남음": sum(r.alive for r in g.runners), "조용": g.longest, "감염": g.caught})
    return out


def rate(rows):
    return sum(r["끝"] != "감염" for r in rows) / len(rows)


def weigh(W, how, people, games, low, high):
    """한 번 재고, 기준을 살짝 벗어나면 세 배를 더 돌려 다시 본다. 판 수가 적어 흔들린 것으로 거절하지 않는다."""
    rows = measure(W, how, people, games)
    if not low <= rate(rows) <= high and min(abs(rate(rows) - low), abs(rate(rows) - high)) < 0.08:
        rows += measure(W, how, people, games * 3, SEED + 1)
    return rows


def judge(D, grid, games=GAMES):
    """기준과 견준 글과, 기준에 못 미친 문제 (종류, 설계의 칸, 까닭과 고칠 방향)."""
    W, bad, line = World(D, grid), [], ["[1인] 버틴 비율"]
    say = lambda where, why: bad.append(("난이도", where, why))
    last = len(D.d["alone"]) - 1
    calm = {}
    for how, (low, high) in BAND.items():
        rows = weigh(W, [how], 1, games, low, high)
        calm[f"혼자 '{how}'"] = statistics.mean(r["조용"] for r in rows)
        got = rate(rows)
        kills = sum(r["끝"] == "처치" for r in rows) / len(rows)
        line.append(f"  {how} {got:.0%} (기준 {low:.0%}~{high:.0%}, 술래를 모두 잡은 판 {kills:.0%}, "
                    f"잡힌 때 가운뎃값 {statistics.median([r['초'] for r in rows if r['끝'] == '감염'] or [0]):.0f}초)")
        fell = statistics.median([r["초"] for r in rows if r["끝"] == "감염"] or [999])
        if how == "서투름" and fell < LASTS:
            say("nest", f"혼자 할 때 '서투름' 이 {fell:.0f}초 만에 잡힙니다(기준 {LASTS}초 이상). 놀아 보기도 전에 끝나니 nest 를 starts 에서 멀리 두고 문을 늘리세요.")
        if got < low:
            say("blockers[].hp, props", f"혼자 할 때 '{how}' 이 {got:.0%} 만 버팁니다. 너무 어렵습니다. 막는 유닛의 hp 를 올리거나 props 를 늘리고, "
                f"alone[{last}].at 을 늦추거나 hunter.clue 를 키우세요. 방마다 문이 셋은 되는지도 보세요.")
        if got > high:
            say(f"alone[{last}].at", f"혼자 할 때 '{how}' 이 {got:.0%} 나 버팁니다. 너무 쉽습니다. alone[{last}].at 을 앞당기거나 "
                "hunter.clue 를 줄이고, blockers[].hp 나 props 수를 줄이세요.")
    line.append("[1인] 한 가지만 되풀이할 때")
    for how in ONE_WAY:
        got = rate(weigh(W, [how], 1, games, 0, ONE_WAY_MAX))
        line.append(f"  {how} {got:.0%} (기준 {ONE_WAY_MAX:.0%} 이하)")
        if got > ONE_WAY_MAX:
            where, fix = {"숨기만": ("hunter.clue", "줄여 숨은 곳을 더 자주 뒤지게 하세요"), "막기만": ("blockers[].hp", "줄이거나 한 방의 props 수를 줄이세요"),
                          "쏘기만": ("forms[].hp", "올리거나 runner.damage 를 줄이세요"),
                          "도망만": (f"alone[{last}].at", "앞당기거나 hunter.remember 를 키우세요")}[how]
            say(where, f"'{how}' 되풀이해도 {got:.0%} 이깁니다. {where} 을 {fix}.")
    line.append("[여럿] 대원이 이긴 판")
    for people in range(2, len(D.d["starts"]) + 1):
        rows = weigh(W, ["보통", "잘함", "서투름"], people, games // 2, *CREW_BAND)
        calm[f"{people}명"] = statistics.mean(r["조용"] for r in rows)
        got, times = rate(rows), [t for r in rows for t in r["감염"]]
        first = statistics.median([r["감염"][0] if r["감염"] else D.n["survive"] for r in rows])
        early = sum(t < EARLY for t in times) / max(1, len(times))
        line.append(f"  {people}명 {got:.0%} (기준 {CREW_BAND[0]:.0%}~{CREW_BAND[1]:.0%}), 남은 대원 평균 {statistics.mean(r['남음'] for r in rows):.1f}명, "
                    f"첫 감염 {first:.0f}초" + (f" (기준 {FIRST[0]}~{FIRST[1]}초)" if people > 3 else ""))
        if got < CREW_BAND[0]:
            say("forms[].catches", f"{people}명일 때 대원이 {got:.0%} 만 이깁니다. forms[].catches 를 늘리거나 props 를 더하세요.")
        if got > CREW_BAND[1]:
            say("numbers.survive", f"{people}명일 때 대원이 {got:.0%} 나 이깁니다. numbers.survive 를 늘리거나 forms[].hp 를 올리고 forms[].catches 를 줄이세요.")
        if first < FIRST[0]:
            say("numbers.scatter", f"{people}명일 때 첫 감염이 {first:.0f}초 만에 납니다. 흩어지기 전에 잡힙니다. numbers.scatter 를 늘리거나 starts 근처 문을 늘리세요.")
        if people > 3 and first > FIRST[1]:          # 셋까지는 첫 감염이 거의 끝이다
            say("rooms", f"{people}명일 때 첫 감염이 {first:.0f}초에야 납니다. 술래가 할 일이 없습니다. 방 수나 맵 크기를 줄이세요.")
        if people >= 4 and early > EARLY_MAX:
            say("numbers.scatter", f"{people}명일 때 감염의 {early:.0%} 가 처음 {EARLY}초에 몰립니다. 뒤가 비니 numbers.scatter 를 늘리거나 방을 떨어뜨리세요.")
    who = max(calm, key=calm.get)
    line.append(f"아무도 안 만나고 지나가는 가장 긴 시간: {who} 평균 {calm[who]:.0f}초 (기준 {QUIET_MAX}초 이하)")
    if calm[who] > QUIET_MAX:
        say("hunter.clue", f"{who}일 때 쫓기지 않는 시간이 평균 {calm[who]:.0f}초나 이어집니다. hunter.clue 를 줄이거나 방 수를 줄이세요.")
    return "\n".join(line), bad


def main():
    import argparse
    import os
    import tempfile
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--games", type=int, default=GAMES)
    args = ap.parse_args()
    D = recipe.Design(recipe.read(args.design))
    with tempfile.TemporaryDirectory() as tmp:
        b = recipe.Builder(os.path.join(tmp, "w.scx"), D)
        b.terrain()
        report, bad = judge(D, b.walk(), args.games)
    print(report, recipe.grouped(bad), sep="\n")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
