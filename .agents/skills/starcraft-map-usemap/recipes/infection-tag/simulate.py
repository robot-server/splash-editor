#!/usr/bin/env python3
"""설계의 난이도를 재는 모의. 게임이 아니라 근사다.

    python3 simulate.py 설계.json                 # 기준과 견준 결과
    python3 simulate.py 설계.json --games 400     # 더 많이 돌려 본다

지형을 실제로 만들어 걷는 칸을 얻고, 타일 한 칸을 단위로 대원과 술래를 움직인다. 규칙은 recipe.py 의
트리거와 같게 적었다: 문은 나오는 칸으로 옮기고, 막은 유닛은 문 앞 한 칸을 막고, 컴퓨터 술래는 같은 방에서
본 뒤 remember 초 동안 옆방까지 쫓는다. 사람은 '서투름·보통·잘함' 세 가지로 흉내 낸다. 총에 맞아 줄어든 체력은 차오르지 않는다.
걷는 길은 지나는 데 길이만큼 시간이 드는 문으로 친다. 폭이 2 이상이면 막을 수 없다고 본다. 목표(버티기, 빠져나가기, 고치기)와
사건(막을 유닛, 문 여닫기, 위치 드러남, 술래)은 그대로 넣었고, 시야 나누기와 빌린 유닛의 공격은 넣지 않았다.
난이도는 설계가 정한 인원(players)에서 맞추고, 나머지 인원은 숫자만 보여 준다. 컴퓨터 술래가 늘 나오는 맵은 사람이 늘수록 술래가 더 나오고(인원 보정),
혼자, 절반, 가득 찬 인원에서도 모두 맞아야 한다.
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
GAMES = 160
ENDLESS = 1200                                     # 시계가 없는 맵에서 이만큼(실제 초) 안에 안 끝나면 이긴 것으로 치지 않는다
LASTS = 40                                         # 서투른 사람도 이만큼은 버티다 잡혀야 한다(초)
FIRST, EARLY, EARLY_MAX, QUIET_MAX = (8, 150), 30, 0.7, 90       # 첫 감염이 나는 때, 처음에 몰리는 비율, 아무도 안 만나는 시간. 벗어나면 알려만 준다
SEED = 20
SEEKS = {"서투름": 0.6, "보통": 0.85, "잘함": 1.0}  # 고칠 곳을 찾아 나서는 비율
CREW_WINS = ("버팀", "처치", "탈출", "고침")
# 선택 항목 vaccine 의 기준. 근거는 NOTES.md '선택 항목'
SOONEST = 1 / 3                                    # 가장 빠른 탈출도 버티는 시간의 이만큼은 지나야 한다
HELPS, ESCAPES, CAMP = 0.05, 0.05, 0.10            # 써서 나아지는 폭, 출구를 지켜도 나르는 판의 비율, 지켜서 감염자가 얻는 폭의 한계


class World:
    def __init__(self, D, grid):
        self.D = D
        w, h = D.size
        ok = {(x, y) for y in range(h) for x in range(w)
              if sum(sum(grid[my][x * 4:x * 4 + 4]) for my in range(y * 4, y * 4 + 4)) >= 12}
        self.near, self.room = {}, {}
        lane = {(x, y) for a, b, p, q in D.necks.values() for x in range(a, a + p) for y in range(b, b + q)}
        for r in range(len(D.d["rooms"])):
            queue = [D.middle(D.room_of.index(r))]
            queue += [s["out"] for s in D.sides if D.room_of[s["cell"]] == r]
            own = ok - lane | {s[k] for s in D.sides if s["walk"] and D.room_of[s["cell"]] == r for k in ("in", "out")}      # 걷는 길은 제 쪽 두 칸만 이 방으로 친다
            while queue:
                t = queue.pop()
                if t in self.near or t not in own:
                    continue
                self.room[t] = r
                x, y = t
                self.near[t] = [(x + a, y + b) for a in (-1, 0, 1) for b in (-1, 0, 1) if (a or b)
                                and (x + a, y + b) in own and (x + a, y) in own and (x, y + b) in own]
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
        self.posts, self.fields = {}, {}
        self.long = [max(0, abs(s["in"][0] - o["in"][0]) + abs(s["in"][1] - o["in"][1]) + 1) if s["walk"] else 0
                     for i, s in enumerate(D.sides) for o in [D.sides[i ^ 1]]]                 # 걷는 길의 길이. 순간이동 문은 0
        self.crew = {i for i in range(len(D.sides)) if D.usable(i, "crew")}
        inside = lambda i: D.room_of[D.sides[i]["cell"]] != D.outside
        self.infected = {i for i in range(len(D.sides)) if D.usable(i, "infected") and inside(i ^ 1)}
        # vaccine: 출구가 있는 방에 감염자가 못 들어가면, 그리로 나가는 문의 안쪽에 서서 지킨다
        gates = [D.sides[i] for i in sorted(self.crew) if D.outside is not None and inside(i) and not inside(i ^ 1)]
        self.gateways, self.ways_out = [s["mouth"] for s in gates], [s["in"] for s in gates]

    def field(self, goal):
        """맵의 모든 칸에서 goal 까지 문을 지나 몇 타일인지. 문은 들어선 순간 건너편 나오는 칸이다."""
        if goal not in self.fields:
            into = {}
            for i, s in enumerate(self.D.sides):
                if i in self.crew:
                    into.setdefault(self.D.sides[i ^ 1]["out"], []).append((s["in"], self.long[i]))
            got, queue = {goal: 0.0}, [(0.0, goal)]
            while queue:
                d, t = heapq.heappop(queue)
                if d > got[t]:
                    continue
                for q, far in [*((q, d + gap(q, t)) for q in self.near.get(t, ()) if q not in self.door), *((q, d + far) for q, far in into.get(t, ()))]:
                    if far < got.get(q, 9999):
                        got[q] = far
                        heapq.heappush(queue, (far, q))
            self.fields[goal] = got
        return self.fields[goal]

    def soonest(self):
        """물건이 놓이는 순간 바로 그 자리에 있던 사람이 가장 가까운 출구로 곧장 뛰는 데 걸리는 초. 자리마다."""
        v, speed = self.D.vaccine, recipe.pace(self.D.runner["unit"]) * TILE_SPEED
        return [min(self.field(tuple(e)).get(tuple(at), 9999) for e in v["exit"]["at"]) / speed for at in v["spots"]]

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

    def nearest(self, at, goal, stage=0):
        """겹친 칸들 가운데 goal 에 가장 가까운 칸. 트리거에서 뒤에 적은 명령이 이기는 것과 같다."""
        order = {c: n for n, c in enumerate(self.D.hop[stage][goal])}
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
        self.lane, self.lag = None, 0.0            # 걷는 길을 지나는 중: 들어선 쪽 번호와, 저쪽에 닿을 때까지 남은 초

    def walking(self):
        """길을 걷는 동안에는 방 안의 누구와도 닿지 않는다."""
        self.lag -= STEP
        return self.lag > 0


class Runner(Body):
    def __init__(self, W, at, how, rng):
        super().__init__(at, recipe.pace(W.D.runner["unit"]))
        self.hp = W.D.runner["hp"]                 # 멀리서 쏘는 술래에게 맞을 때만 준다
        self.how, self.alive, self.notice, self.exit = how, True, 0.0, None
        self.came, self.wary = None, 0.0          # 방금 지나온 문과, 아직 뒤를 조심하는 시간
        self.job, self.pull = None, False          # 막으러 가는 중: (유닛, 문). pull 은 곁에 붙여 끌고 가는 중인지
        self.safe = 0.0                            # rules.gap: 이때까지는 안 옮는다
        self.react, self.err, self.block, self.shoot = SKILL.get(how, SKILL["보통"])
        if how in ONE_WAY:
            self.block = float(how == "막기만")
            self.shoot = float(how == "쏘기만")
        self.calm = rng.random() > 1.5 * self.err
        self.brave = rng.random() < self.shoot
        self.out = False                           # 빠져나갔는가
        self.seek, self.seen, self.shun = False, set(), {}      # vaccine: 찾으러 다니는지, 뒤져 본 자리, 감염자를 본 출구와 그때


class Zombie(Body):
    def __init__(self, W, at, form, human=False):
        self.form, self.human, self.catches = form, human, 0
        super().__init__(at, W.D.speed(form))
        self.hp = W.D.forms[form]["hp"]
        self.goal, self.mem, self.think, self.clue, self.stuck = W.cell[at], 0.0, 99.0, 0, None
        self.aim, self.look, self.lead = at, 0.0, True
        self.told = -1.0                           # 드러난 대원의 자리로 가는 동안
        self.been = {}                             # 사람 술래가 방마다 마지막으로 들른 때

    def grow(self, W):
        forms = W.D.forms
        while self.form + 1 < len(forms) and self.catches >= forms[self.form + 1]["catches"]:
            self.form += 1
            self.hp, self.speed = forms[self.form]["hp"], W.D.speed(self.form) * TILE_SPEED


class Game:
    """한 판. people 이 1이면 컴퓨터 술래가 때맞춰 나오고, 여럿이면 한 명이 뽑힌다."""

    def __init__(self, W, how, people, rng, seek=None, guard=False):
        """seek 는 vaccine 을 찾아다니는 사람의 비율. 0 이면 눈에 띌 때만 줍고, None 이면 아무도 안 쓴다.
        guard 는 물건이 나온 뒤 감염된 사람이 모두 출구만 지키는지."""
        self.W, self.rng, D = W, rng, W.D
        cells = list(W.near)
        # 흩어지는 시간 동안 아무 방에나 가 있다고 본다. 걸어서 갈 수 있는 거리만 고른다.
        reach = D.n["scatter"] * recipe.pace(D.runner["unit"]) * TILE_SPEED * 0.7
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
        self.stage, self.closed, self.gate, self.fixed = 0, D.shut[0], None, set()      # 문의 차례, 닫힌 문, 나가는 곳이 닫히는 때, 고친 곳
        self.fix = [0.0] * len(D.sites["at"]) if D.sites else []
        self.end, self.dead, self.down = D.n["survive"] if D.timed else ENDLESS, [], 0                          # 끝나는 때, 되살아날 사람들, 빠진 대원
        self.plot = sorted((D.reality(at), n, e) for n, e in enumerate(D.events) for at in D.moments(e))
        for _ in range(D.picked(people) if D.rules["first"] else 0):
            first = self.runners.pop(rng.randrange(len(self.runners)))
            out = W.room[first.at] == D.outside
            self.zombies.append(Zombie(W, tuple(D.vaccine["exit"]["back"]) if out else first.at, 0, True))
        for r in self.runners:
            r.safe = 2 * D.rules["gap"]
        self.people = people                       # 인원 보정: 나올 때마다 지금 있는 사람을 센다. 모의에서는 아무도 안 나간다
        if D.computer["when"] == "alone" and not self.solo:       # 혼자가 아니면 컴퓨터 술래는 없다
            self.waves = len(D.computer["waves"])
        for r in self.runners:
            r.work = r.how not in ONE_WAY and rng.random() < SEEKS.get(r.how, 0)
        self.guard, self.item, self.holder = guard, None, None
        self.on = seek is not None
        self.exits = [tuple(x) for x in D.gates["at"]] if D.gates else []
        if self.on:
            v = D.vaccine
            self.out = D.reality(D.appear) if D.appear else 0.0                # 물건이 놓이는 때(실제 초)
            self.places = [D.middle(D.room_of.index(r)) for r in range(len(D.d["rooms"])) if r != D.outside]      # 어디 있는지 모르니 방을 하나씩 뒤진다
            self.spots, self.exits = [tuple(x) for x in v["spots"]], [tuple(x) for x in v["exit"]["at"]]
            for r in self.runners:
                r.seek = rng.random() < seek

    def ways(self, room):
        """대원이 지금 그 방에서 나갈 수 있는 문들."""
        return [i for i in self.W.of_room[room] if i in self.W.crew and self.W.D.sides[i]["door"] not in self.closed]

    def hunts(self, room):
        """감염자가 지금 그 방에서 나갈 수 있는 문들."""
        return [i for i in self.W.of_room[room] if i in self.W.infected and self.W.D.sides[i]["door"] not in self.closed]

    def happen(self):
        """시계에 맞춰 일어나는 일."""
        W, D = self.W, self.W.D
        while self.plot and self.plot[0][0] <= self.t and self.gate is None:
            _t, _n, e = self.plot.pop(0)
            if e["do"] == "props":
                for p in e["props"]:
                    self.blocks.append([tuple(p["at"]), next(b for b in D.blockers if b["unit"] == p["unit"])])
                    self.hp.append(self.blocks[-1][1]["hp"])
            elif e["do"] in ("close", "open"):
                self.stage += 1
                self.closed = D.shut[self.stage]
            elif e["do"] == "hunter":
                if "instead" in e:                 # 컴퓨터 술래 하나가 그 자리에서 바뀐다
                    for z in self.zombies:
                        if not z.human and z.form == e["instead"]:
                            z.form, z.hp, z.speed = e["form"], D.forms[e["form"]]["hp"], W.D.speed(e["form"]) * TILE_SPEED
                            z.lead = False
                elif self.people >= D.from_[id(e)]:
                    self.zombies.append(Zombie(W, tuple(D.d["nest"]), e["form"]))
                    self.zombies[-1].lead = False
            elif e["do"] == "reveal":
                prey = [r for r in self.runners if r.alive and W.room[r.at] != D.outside]
                for z in self.zombies:
                    if prey and not any(W.room[r.at] == W.room[z.at] for r in prey):
                        z.goal, z.think = W.cell[min(prey, key=lambda r: gap(r.at, z.at)).at], 0.0
                        z.told = self.t + 12

    def play(self):
        W, D = self.W, self.W.D
        waves, kind = D.computer["waves"], D.goal["kind"]
        while True:
            self.happen()
            if self.waves < len(waves) and (self.t >= waves[self.waves]["at"] or self.waves and not self.zombies and not self.dead):
                if self.people >= D.from_[id(waves[self.waves])]:
                    self.zombies.append(Zombie(W, tuple(D.d["nest"]), waves[self.waves]["form"]))
                    self.zombies[-1].lead = not self.waves     # 뒤에 나온 술래는 꽁무니를 쫓지 않고 다른 길로 돈다
                self.waves += 1
            for when, z in [x for x in self.dead if x[0] <= self.t]:
                self.dead.remove((when, z))
                z.at, z.hp, z.stuck, z.mem = tuple(D.d["nest"]), D.forms[z.form]["hp"], None, 0.0
                self.zombies.append(z)
            for z in self.zombies:
                self.zombie(z)
            for r in self.runners:
                if r.alive:
                    self.runner(r)
            self.send()
            self.touch()
            if self.on and self.carried():
                return "탈출", self.t
            if self.work():
                return "고침", self.t
            if D.rules["respawn"]:
                self.dead += [(self.t + D.rules["respawn"], z) for z in self.zombies if z.hp <= 0 and z.human]
            self.zombies = [z for z in self.zombies if z.hp > 0]
            left, out = sum(r.alive for r in self.runners), sum(r.out for r in self.runners)
            if D.gates and (not left or self.gate is not None and self.t >= self.gate):
                return "탈출" if out >= D.goal["enough"] else "감염", self.t
            if not left:
                return "감염", self.t
            if not self.zombies and not self.dead and self.waves >= len(waves):
                return "처치", self.t
            near = any(W.room[z.at] == W.room[r.at] for z in self.zombies for r in self.runners if r.alive)
            self.quiet = 0.0 if near else self.quiet + STEP
            self.longest = max(self.longest, self.quiet)
            self.t += STEP
            if self.t >= self.end and self.gate is None:
                if kind == "survive":
                    return "버팀" if D.timed else "안 끝남", self.t
                if kind == "fix":
                    return "못 고침", self.t
                self.gate = self.t + D.last * recipe.TIMER_UNIT

    def work(self):
        """고칠 곳에 선 대원이 있으면 고쳐지고, 나가는 곳이 열렸으면 닿은 대원은 빠져나간다. 고치는 것만으로 이기면 참."""
        D, on = self.W.D, lambda r, at: abs(r.at[0] - at[0]) <= 1.5 and abs(r.at[1] - at[1]) <= 1
        if D.sites and self.gate is None:
            for k, at in enumerate(D.sites["at"]):
                if k not in self.fixed and any(r.alive and on(r, at) for r in self.runners):
                    self.fix[k] += STEP
                    if self.fix[k] >= D.goal["hold"]:
                        self.fixed.add(k)
            if len(self.fixed) >= D.goal["need"]:
                if not D.gates:
                    return True
                self.gate = self.t + D.last * recipe.TIMER_UNIT
        if self.gate is not None:
            for r in self.runners:
                if r.alive and any(on(r, at) for at in D.gates["at"]):
                    r.alive, r.out = False, True
        return False

    # -- 선택 항목 vaccine ----------------------------------------------
    def carried(self):
        """물건을 놓고, 줍고, 잃는다. 든 사람이 출구에 닿으면 참."""
        D = self.W.D
        if self.t < self.out:
            return False
        if self.holder and not self.holder.alive:
            if D.vaccine.get("lost", "here") == "here":                         # 그 자리에 떨어진다. 어디인지는 아무도 안 알려 준다
                self.item = self.holder.at
            self.holder = None
            for r in self.runners:
                r.seen.clear()
        if not self.holder and self.item is None:
            self.item = self.rng.choice(self.spots)
        for r in self.runners:
            if r.alive and self.item and self.W.room[r.at] == self.W.room[self.item] and gap(r.at, self.item) <= 1.2:
                self.holder, self.item = r, None
        r = self.holder
        return bool(r) and any(abs(r.at[0] - x) <= 1.5 and abs(r.at[1] - y) <= 1 for x, y in self.exits)

    def errand(self, r):
        """물건을 찾거나 나르러 갈 칸. 갈 데가 없으면 None."""
        W, D = self.W, self.W.D
        far = lambda t: W.field(t).get(r.at, 9999)
        if self.gate is None and r.how != "찾기만" and not self.on:
            left = [tuple(at) for k, at in enumerate(D.sites["at"]) if k not in self.fixed] if D.sites and r.work else []
            mates = [x for x in self.runners if x.alive and x is not r and x.work]                 # 가까운 사람이 있는 곳은 맡기고 다른 데로 간다
            free = [t for t in left if not any(W.field(t).get(x.at, 9999) < far(t) for x in mates)]
            return min(free or left, key=far, default=None)
        if self.holder is r or self.gate is not None:
            here = [z for z in self.zombies if W.room[z.at] == W.room[r.at]]
            # 출구가 감염자가 못 들어가는 방에 있으면 그리로 나가는 문까지만 가면 된다. 지키는 사람이 있으면 다른 문으로 돌아간다
            exits = self.exits if self.gate is not None or D.outside in (None, W.room[r.at]) else W.ways_out
            r.shun.update({e: self.t for e in exits if W.room[e] == W.room[r.at] and any(
                W.dist(e).get(z.at, 99) / z.speed < W.dist(e).get(r.at, 99) / r.speed + 0.3 for z in here)})
            open_ = [e for e in exits if self.t - r.shun.get(e, -99) > 15]
            return min(open_, key=far, default=None)
        if self.item and W.room[self.item] == W.room[r.at]:
            return self.item                       # 같은 방이면 보인다
        if self.holder or not r.seek or self.t < self.out and r.how != "찾기만":
            return None
        r.seen |= {t for t in self.places if W.room[t] == W.room[r.at]}
        if r.seen >= set(self.places):
            r.seen.clear()
        return min((t for t in self.places if t not in r.seen and W.room[t] != W.room[r.at]), key=far, default=None)

    def toward(self, r, goal):
        """goal 로 가는 다음 칸. 다른 방이면 가장 빠른 문이다. 막아 둔 문과 술래가 따라올 문은 그만큼 멀다고 친다."""
        W, sides, room = self.W, self.W.D.sides, self.W.room[r.at]
        if W.room[goal] == room:
            return goal
        table, risky = W.field(goal), self.risky(r) if r.wary > 0 and r.came in W.of_room[room] else ()
        cost = lambda i: (W.dist(sides[i]["in"]).get(r.at, 999) + table.get(sides[i]["in"], 9999) + 25 * (i in risky)
                          + 1.2 * r.speed * ((i in self.shut) + (i ^ 1 in self.shut)))
        ways = self.ways(room)
        return sides[min(ways, key=cost)]["in"] if ways else r.at

    def post_at(self, z):
        """감염된 사람이 지키러 갈 출구. 둘 이상이면 물건을 누가 들었을 때 한 명은 출구로 간다."""
        W = self.W
        if self.gate is not None and z.human:       # 나가는 곳이 열리면 가까운 데부터 나눠 지킨다
            return self.exits[[x for x in self.zombies if x.human].index(z) % len(self.exits)]
        if not self.on or self.t < self.out:
            return None
        humans = [x for x in self.zombies if x.human]
        n = humans.index(z)
        posts = W.gateways if W.D.outside is not None else self.exits
        if posts and (self.guard or self.holder and len(humans) > 1 and n == 0):
            return posts[n % len(posts)]
        return None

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
                who.lane, who.lag = W.door[nxt], W.long[W.door[nxt]] / who.speed
                return None
        return None

    def zombie(self, z):
        W, D, rng = self.W, self.W.D, self.rng
        if z.walking():
            return
        if z.stuck is not None:
            if z.stuck not in self.shut:
                z.stuck = None
            else:
                i = self.shut[z.stuck]
                form = D.forms[z.form]
                self.hp[i] -= max(1, form["damage"] - self.blocks[i][1]["armor"]) * STEP / (recipe.fact(form["unit"])[1] / recipe.FPS)
                if self.hp[i] <= 0:
                    del self.shut[z.stuck]
                return
        prey = [r for r in self.runners if r.alive and W.room[r.at] != D.outside]      # 감염자가 못 들어가는 방에 있으면 쫓지 못한다
        here = [r for r in prey if W.room[r.at] == W.room[z.at] and r.lag <= 0]
        ai = D.d["hunter"]
        if here:
            who = min(here, key=lambda r: gap(r.at, z.at))
            z.mem, z.goal, z.think = 5.0 if z.human else ai["remember"] if z.lead else 0.0, W.cell[who.at], 0.0 if z.lead else 99.0
            _pace, swing, range_, _small = recipe.fact(D.forms[z.form]["unit"])
            if z.human and swing and 32 < range_ and gap(who.at, z.at) * 32 <= range_:       # 사람 술래는 멀리서도 쏜다. 쏘는 동안은 반만 걷는다고 본다
                who.hp -= max(1, D.forms[z.form]["damage"] - D.runner.get("armor", 0)) * STEP / (swing / recipe.FPS)
                z.left -= z.speed * STEP / 2
            if z.human or self.t >= z.look:        # 컴퓨터 술래는 0.5초마다 대원이 있던 자리로 다시 간다
                z.aim, z.look = who.at, self.t + 0.5
            z.stuck = self.walk(z, z.aim if z.aim in W.dist(z.at) else who.at)
            return
        z.mem -= STEP
        post = self.post_at(z) if z.human else None
        if post:
            z.goal, z.mem = W.cell[post], 0.0
            if W.room[z.at] == W.room[post]:
                z.stuck = self.walk(z, post)
                return
        elif z.mem > 0 and prey and not z.human:     # 컴퓨터는 옆방에 있을 때만 이어서 쫓는다
            beside = [r for r in prey if W.cell[r.at] in D.links[self.stage].get(W.cell[z.at], ())]
            if beside:
                z.goal = W.cell[min(beside, key=lambda r: gap(r.at, z.at)).at]
        elif z.mem > 0 and prey:
            z.goal = W.cell[min(prey, key=lambda r: gap(r.at, z.at)).at]
        elif self.t < z.told:                      # 위치가 드러났다. 그리로 간다
            pass
        elif z.human:                              # 사람 술래는 쉬지 않고, 가장 오래 안 들른 옆 방으로 간다
            room = W.room[z.at]
            z.been[room] = self.t
            if W.room[D.middle(z.goal)] == room:
                near = sorted({W.D.room_of[D.sides[i ^ 1]["cell"]] for i in self.hunts(room)}) or [room]
                pick = min(near, key=lambda r: (z.been.get(r, -1), rng.random()))
                z.goal = D.room_of.index(pick)
        else:
            z.think += STEP * (4 if gap(z.at, D.middle(z.goal)) < 1.5 and not z.human else 1)
            if z.think >= ai["wander"]:
                z.think, z.clue = 0.0, z.clue + 1
                cells = D.inner()
                z.goal = cells[rng.randrange(1 << max(1, (len(cells) - 1).bit_length())) % len(cells)]
                if z.clue >= ai["clue"] and prey:
                    z.goal, z.clue = W.cell[rng.choice(prey).at], 0
                if gap(z.at, D.middle(z.goal)) < 1.5:  # 서 있는 방이 또 뽑혔으면 바로 다시 고른다
                    z.think = 99.0
        c = W.nearest(z.at, z.goal, self.stage)
        nxt = D.hop[self.stage][z.goal][c]
        side = D.links[self.stage][c].get(nxt) if c != z.goal else None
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
        if r.walking():
            return
        r.wary -= STEP
        foes = [z for z in self.zombies if W.room[z.at] == room and z.stuck not in self.shut and z.lag <= 0]
        jammed = [z for z in self.zombies if W.room[z.at] == room and z.stuck in self.shut]
        far = recipe.fact(D.runner["unit"])[2] // 32
        gun = lambda z: setattr(z, "hp", z.hp - max(1, D.runner["damage"] - D.forms[z.form].get("armor", 0))
                                * STEP / recipe.shot_seconds(D.runner["unit"]))
        if not D.armed():
            r.brave = False
        if r.how == "숨기만":
            return
        if r.how == "찾기만":
            goal = self.errand(r)
            return self.go(r, self.toward(r, goal)) if goal else None
        if r.how == "쏘기만":
            shot = [z for z in foes + jammed if gap(z.at, r.at) <= far + 0.5 and D.armed()]
            return gun(shot[0]) if shot else None
        if foes:
            r.notice += STEP
            if r.notice < r.react:
                return
            if r.job and min(gap(z.at, r.at) for z in foes) < 6:
                r.job, r.pull = None, False
            if r.job is None:
                return self.flee(r, room, foes)
        else:
            r.notice, r.exit = max(0.0, r.notice - STEP / 4), None
        if r.job:
            return self.carry(r)
        errand = self.errand(r)
        if errand and not (jammed and r.brave and self.holder is not r):
            return self.go(r, self.toward(r, errand))
        if jammed and r.how != "막기만":            # 막힌 술래를 쏘다가, 뚫리기 전에 먼저 나간다
            z = min(jammed, key=lambda z: gap(z.at, r.at))
            i = self.shut[z.stuck]
            holds = recipe.hold_seconds(D.forms[z.form], self.blocks[i][1]) * self.hp[i] / self.blocks[i][1]["hp"]
            ways = [i for i in self.ways(room) if i != z.stuck]
            out = max((W.dist(D.sides[i]["in"]).get(z.at, 99) / z.speed - W.dist(D.sides[i]["in"]).get(r.at, 99) / r.speed
                       - 1.2 * (i in self.shut) - 1.2 * (i ^ 1 in self.shut)) for i in ways) if ways else -99.0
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
            back = max(self.ways(room) or W.of_room[room], key=lambda i: (i not in risky, min(gap(D.sides[i]["mouth"], D.sides[j]["mouth"]) for j in risky)))
            self.go(r, D.sides[back]["mouth"])
            return
        # 조용할 때 미리 막아 두면 제 나갈 길도 막는다. '막기만' 하는 사람만 그렇게 한다
        openings = [i for i in W.of_room[room] if i not in self.shut and D.sides[i]["walk"] < 2]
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
        errand = self.errand(r) if self.on or self.gate is not None else None
        if errand and W.room[errand] == room:      # 물건이나 출구가 이 방에 있고 술래보다 먼저 닿으면 그리로 뛴다
            table = W.dist(errand)
            if table.get(r.at, 99) / r.speed + 0.3 < min(table.get(z.at, 99) / z.speed for z in foes):
                return self.go(r, errand)
        score = []
        for i in self.ways(room):
            table = W.dist(D.sides[i]["in"])
            mine = table.get(r.at, 999) / r.speed + (1.2 if i in self.shut else 0) + (1.2 if i ^ 1 in self.shut else 0)
            theirs = min(table.get(z.at, 999) / z.speed for z in foes)
            if r.wary > 0 and i in self.risky(r):  # 쫓아오던 술래가 저 문 너머에 있다
                theirs = -1.0
            score.append((theirs - mine + (0.3 if i == r.exit else 0), i))
        score.sort(reverse=True)
        if not score:                              # 나갈 문이 없다. 멀어지는 수밖에 없다
            return self.go(r, max((t for t in W.near[r.at]), key=lambda t: min(gap(t, z.at) for z in foes), default=r.at))
        if r.exit not in self.ways(room):          # 달아나기 시작할 때 한 번, 길을 잘못 고르는 사람이 있다
            r.exit = score[min(len(score) - 1, 1 if rng.random() < r.err else 0)][1]
        elif r.calm:
            r.exit = score[0][1]
        r.lead = min(W.dist(D.sides[r.exit]["in"]).get(z.at, 99) / z.speed for z in foes)
        self.go(r, D.sides[r.exit]["in"])
        if W.room[r.at] != room:                   # 문을 지났다. 바로 막을지 정한다
            came = min(W.of_room[W.room[r.at]], key=lambda i: gap(D.sides[i]["out"], r.at))
            r.exit, r.notice, r.came, r.wary = None, r.react, came, 3.0
            if rng.random() < r.block and D.sides[came]["walk"] < 2:             # 막을 틈이 있어 보이면 바로 막는다
                self.plan(r, W.room[r.at], came)
                if r.job:
                    at, mouth = self.blocks[r.job[0]][0], D.sides[came]["mouth"]
                    need = 0.4 + max(0, gap(r.at, at) - 1.5) / r.speed + gap(at, mouth) / (recipe.pace(self.blocks[r.job[0]][1]["unit"]) * TILE_SPEED)
                    # 끌고 가면 문 앞까지 같이 가야 하니, 세우기 전에 술래가 오면 바로 잡힌다. 그만큼 더 앞서 있을 때만 한다
                    if need + r.react / 4 + (1.0 + r.react if D.rules["borrow"] == "near" else 0) > r.lead:
                        r.job = None

    def plan(self, r, room, door):
        free = [i for i, (at, _b) in enumerate(self.blocks) if self.hp[i] > 0 and i not in self.shut.values() and i not in self.sent and self.W.room.get(at) == room]
        if free and door not in self.shut and all(row[0] != door for row in self.sent.values()):
            r.job, r.pull = (min(free, key=lambda i: gap(self.blocks[i][0], r.at)), door), False

    def carry(self, r):
        """막을 유닛에 다가가 내 것으로 만들고 문 앞에 세운다. 곁에 있는 동안만 말을 들으니 끌고 간다.
        rules.borrow 가 "room" 이면 보내 놓고 떨어져 있어도 된다."""
        i, door = r.job
        mouth = self.W.D.sides[door]["mouth"]
        if self.hp[i] <= 0 or door in self.shut or i in self.shut.values() or i in self.sent:
            r.job, r.pull = None, False
        elif r.pull:                               # 나란히 걷는다. 느린 쪽에 맞추고, 문 앞에 닿으면 세워 둔다
            self.go(r, mouth)
            r.left -= max(0.0, r.speed - recipe.pace(self.blocks[i][1]["unit"]) * TILE_SPEED) * STEP
            self.blocks[i][0] = r.at
            if gap(r.at, mouth) <= 1.5:
                self.blocks[i][0], self.shut[door], r.job, r.pull = mouth, i, None, False
        elif gap(self.blocks[i][0], r.at) > 1.5:
            self.go(r, self.blocks[i][0])
        else:
            if self.W.D.rules["borrow"] == "near":
                r.pull, r.left = True, -0.4 * r.speed
                return
            at, kind = self.blocks[i]
            self.sent[i] = [door, r, self.W.room[r.at], 0.4 + gap(at, mouth) / (recipe.pace(kind["unit"]) * TILE_SPEED)]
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
            if not r.alive or self.t < r.safe:
                continue
            if r.hp <= 0:                          # 쏘아 죽인 것은 잡은 수에 안 들어가고, 술래가 되면 시작한 곳에서 나온다
                r.alive = False
                self.caught.append(self.t)
                if not self.solo and self.W.D.rules["caught"] == "infected":
                    self.zombies.append(Zombie(self.W, tuple(self.W.D.d["starts"][0]), 0, True))
                continue
            for z in self.zombies:
                # 걷는 길에서는 마주 오던 사람끼리만 닿는다
                close = z.lane == r.lane ^ 1 if z.lag > 0 and r.lag > 0 else z.lag <= 0 and r.lag <= 0 and self.W.room[z.at] == self.W.room[r.at] and gap(z.at, r.at) <= 1.2
                if close and z.hp > 0 and z.stuck not in self.shut:
                    r.alive = False
                    self.caught.append(self.t)
                    for o in self.runners:
                        o.safe = max(o.safe, self.t + self.W.D.rules["gap"] if self.W.D.rules["gap"] else 0.0)
                    if z.human:
                        z.catches += 1
                        z.grow(self.W)
                    if not self.solo and self.W.D.rules["caught"] == "infected":
                        self.zombies.append(Zombie(self.W, r.at, 0, True))
                    break


def measure(W, how, people, games, seed=SEED, **vaccine):
    rng = random.Random(f"{seed}/{how}/{people}")
    out = []
    for _ in range(games):
        g = Game(W, how, people, rng, **vaccine)
        what, t = g.play()
        out.append({"끝": what, "초": t, "남음": sum(r.alive or r.out for r in g.runners), "조용": g.longest, "감염": g.caught})
    return out


def rate(rows):
    return sum(r["끝"] in CREW_WINS for r in rows) / len(rows)


def weigh(W, how, people, games, low, high, **vaccine):
    """한 번 재고, 기준을 살짝 벗어나면 세 배를 더 돌려 다시 본다. 판 수가 적어 흔들린 것으로 거절하지 않는다."""
    rows = measure(W, how, people, games, **vaccine)
    if not low <= rate(rows) <= high and min(abs(rate(rows) - low), abs(rate(rows) - high)) < 0.08:
        rows += measure(W, how, people, games * 3, SEED + 1, **vaccine)
    return rows


def judge(D, grid, games=GAMES):
    """재 본 숫자와, 문제나 알릴 것 (종류, 설계의 칸, 까닭과 고칠 방향). 거절하는 것은 정한 인원에서 정한 난이도를 벗어날 때,
    한 가지만 되풀이해도 그 난이도를 넘게 이길 때, 뽑아 놓은 목표에 닿을 수 없을 때뿐이다. 나머지는 "알림" 이다."""
    W, bad, aim, mix = World(D, grid), [], D.d["players"], ["보통", "잘함", "서투름"]
    low, high = recipe.DIFFICULTY[D.d["difficulty"]]
    hunt = {} if D.timed else {"seek": 1.0}        # 시계가 없으면 백신을 가지고 나가야만 이기니 모두 찾아다닌다
    say = lambda where, why, kind="난이도": bad.append((kind, where, why))
    for where, _u, _n, rows, _l in D.pads() if D.goal["kind"] != "survive" else ():
        lost = [at for at in rows if W.field(tuple(at)).get(tuple(D.d["starts"][0]), 9999) > 999]
        if lost:
            say(where, f"{lost[0]} 까지 갈 길이 없습니다.")
    if bad:
        return "", bad
    line, result = [f"[{aim}명, 난이도 {D.d['difficulty']}] 대원이 이긴 판 (기준 {low:.0%}~{high:.0%})"], {}
    full = len(D.humans)
    coop = D.computer["when"] == "always" and D.scaled
    sure = {aim, 1, (full + 1) // 2, full} if coop else {aim}             # 컴퓨터가 늘 쫓는 맵은 혼자, 절반, 가득 찬 인원에서 모두 맞아야 한다
    for people in range(1, full + 1):
        rows = weigh(W, mix, people, games, low, high, **hunt) if people in sure else measure(W, mix, people, games // 3, **hunt)
        result[people] = rows
        ends = "·".join(f"{k} {sum(r['끝'] == k for r in rows) / len(rows):.0%}" for k in dict.fromkeys(r["끝"] for r in rows))
        line.append(f"  {people}명 {rate(rows):.0%}{' <- 맞출 인원' if people == aim else ''}{f' [술래 사람 {D.picked(people) if D.rules["first"] else 0}, 컴퓨터 {D.foes(people)}]'} ({ends}, 걸린 시간 가운뎃값 {statistics.median(r['초'] for r in rows):.0f}초)")
    rows, got = result[aim], rate(result[aim])
    if got < low:
        say("difficulty", f"{aim}명일 때 대원이 {got:.0%} 만 이깁니다. 정한 난이도({D.d['difficulty']})보다 어렵습니다. 막는 유닛의 hp 나 수, 문을 늘리거나 "
            "hunter.clue·rules.respawn·goal.last 를 키우고, rules.first·goal.need·goal.hold 를 줄이세요. 일부러 어렵게 한 것이면 difficulty 를 바꾸세요.")
    if got > high:
        say("difficulty", f"{aim}명일 때 대원이 {got:.0%} 나 이깁니다. 정한 난이도({D.d['difficulty']})보다 쉽습니다. " + ("numbers.survive 를 늘리거나 " if D.timed else "물건 자리를 출구에서 멀리 두거나 ") + "문과 막는 유닛을 줄이고, "
            "forms[].hp 와 rules.first 를 올리고 rules.respawn 을 켜거나 줄이세요. 일부러 쉽게 한 것이면 difficulty 를 바꾸세요.")
    for people in sorted(sure - {aim}):
        if not low - (0.10 if people == 1 else 0) <= rate(result[people]) <= high:     # 혼자는 조금 더 어려워도 된다
            say("computer.waves[].people", f"{people}명일 때 대원이 {rate(result[people]):.0%} 이깁니다. 정한 난이도({low:.0%}~{high:.0%}) 밖입니다. 술래가 몇 명부터 나오는지(people)를 "
                + ("올려 그 인원에서 수를 줄이세요." if rate(result[people]) < low else "내려 그 인원에서 수를 늘리세요."))
    line.append(f"[{aim}명] 모두 한 가지만 되풀이할 때 (정한 난이도의 위쪽 {high:.0%} 를 넘으면 거절)")
    for how in ONE_WAY:
        if how == "쏘기만" and not D.armed() or how == "막기만" and not D.blockers:
            continue
        only = rate(weigh(W, [how], aim, games // 2, 0, high))
        line.append(f"  {how} {only:.0%}")
        if only > high:
            where = {"숨기만": "hunter, events", "막기만": "blockers[].hp", "쏘기만": "forms[].hp", "도망만": "doors, forms"}[how]
            say(where, f"'{how}' 되풀이해도 {only:.0%} 이깁니다. 다른 것을 할 까닭이 없습니다.")
        elif only > got:
            say("", f"'{how}' 되풀이하는 것({only:.0%})이 섞어 하는 것({got:.0%})보다 낫습니다.", "알림")
    times, end = [t for r in rows for t in r["감염"]], D.n["survive"] if D.timed else ENDLESS
    first = statistics.median([r["감염"][0] if r["감염"] else end for r in rows])
    early, calm = sum(t < EARLY for t in times) / max(1, len(times)), statistics.mean(r["조용"] for r in rows)
    line.append(f"[{aim}명] 첫 감염 {first:.0f}초, 처음 {EARLY}초에 몰린 감염 {early:.0%}, 아무도 안 만나는 가장 긴 시간 평균 {calm:.0f}초")
    if first < FIRST[0]:
        say("numbers.scatter", f"첫 감염이 {first:.0f}초 만에 납니다. 흩어지기 전에 잡힙니다.", "알림")
    if first > min(FIRST[1], end * .6):
        say("rooms", f"첫 감염이 {first:.0f}초에야 납니다. 감염자가 헤매는 시간이 깁니다.", "알림")
    if early > EARLY_MAX:
        say("numbers.scatter", f"감염의 {early:.0%} 가 처음 {EARLY}초에 몰립니다. 뒤가 빕니다.", "알림")
    if calm > QUIET_MAX:
        say("hunter, events", f"쫓기지 않는 시간이 평균 {calm:.0f}초나 이어집니다.", "알림")
    fell = statistics.median([r["초"] for r in result[1] if r["끝"] == "감염"] or [999]) if aim > 1 else 999
    if fell < LASTS:
        say("nest", f"혼자 하면 {fell:.0f}초 만에 잡힙니다. nest 가 starts 와 가깝습니다.", "알림")
    if D.vaccine:
        more, worse = (judge_vaccine if D.timed else judge_carry)(D, W, games, got)
        line += more
        bad += worse
    return "\n".join(line), bad


def judge_vaccine(D, W, games, never):
    """선택 항목 vaccine: 켜도 정한 난이도 안에 있고, 출구를 지켜도 막히지 않는지. never 는 아무도 안 쓸 때 이긴 비율이다."""
    bad, line, aim, mix = [], ["[선택 항목 vaccine]"], D.d["players"], ["보통", "잘함", "서투름"]
    low, high = recipe.DIFFICULTY[D.d["difficulty"]]
    say = lambda where, why, kind="난이도": bad.append((kind, f"options.vaccine.{where}", why))
    end, out = D.n["survive"], D.reality(D.appear) if D.appear else 0.0
    runs = W.soonest()
    if max(runs) > 999:
        say("spots", f"{D.vaccine['spots'][runs.index(max(runs))]} 에서 출구까지 갈 수 없습니다.")
        return line, bad
    fast = out + min(runs)
    line.append(f"  가장 빠른 탈출 {fast:.0f}초 (물건이 {out:.0f}초에 놓이고 출구까지 뛰는 데 {min(runs):.0f}~{max(runs):.0f}초)")
    if fast < end * SOONEST:
        say("appear", f"운이 좋으면 {fast:.0f}초 만에 끝납니다. appear 를 늦출지(시계의 숫자를 줄일지) 보세요.", "알림")
    gone = lambda rows: sum(r["끝"] == "탈출" for r in rows) / len(rows)
    rows = weigh(W, mix, aim, games, low, high, seek=0.5)
    camp = measure(W, mix, aim, games, seek=0.5, guard=True)
    line.append(f"  {aim}명: 안 쓰면 {never:.0%}, 절반이 찾아다니면 {rate(rows):.0%} (탈출 {gone(rows):.0%}), 감염자가 출구만 지키면 {rate(camp):.0%} (탈출 {gone(camp):.0%})")
    if rate(rows) > high:
        say("appear", f"{aim}명일 때 대원이 {rate(rows):.0%} 나 이깁니다. appear 를 늦추거나 spots 를 출구에서 멀리 두세요.")
    if rate(rows) < low:
        say("spots", f"{aim}명일 때 대원이 {rate(rows):.0%} 만 이깁니다. 찾으러 나가다 다 잡힙니다. spots 를 출구에 가깝게 하세요.")
    if gone(camp) < ESCAPES:
        say("exit.at", f"감염자가 출구만 지키면 탈출이 {gone(camp):.0%} 뿐입니다. 출구를 서로 멀리 떼거나 하나 더 두세요.")
    if rate(camp) < rate(rows) - CAMP:
        say("exit.at", f"감염자는 쫓는 것보다 출구를 지키는 것이 낫습니다(대원 승률 {rate(rows):.0%} → {rate(camp):.0%}).", "알림")
    if rate(rows) < never + HELPS - 0.10:
        say("appear", f"백신을 찾아다녀도 나아지지 않습니다({never:.0%} → {rate(rows):.0%}).", "알림")
    return line, bad


def judge_carry(D, W, games, got):
    """선택 항목 vaccine 을 원본처럼 켰을 때(시계 없음, 감염자는 출구 방에 못 들어감). 승률은 judge 가 이미 이 규칙으로 쟀다."""
    bad, line, aim = [], ["[선택 항목 vaccine]"], D.d["players"]
    runs = W.soonest()
    if max(runs) > 999:
        bad.append(("난이도", "options.vaccine.spots", f"{D.vaccine['spots'][runs.index(max(runs))]} 에서 출구까지 갈 수 없습니다."))
        return line, bad
    line.append(f"  처음부터 놓여 있고, 출구까지 뛰는 데 {min(runs):.0f}~{max(runs):.0f}초. 그보다 빨리는 안 끝납니다")
    camp = measure(W, ["보통", "잘함", "서투름"], aim, games, seek=1.0, guard=True)
    gone = sum(r["끝"] == "탈출" for r in camp) / len(camp)
    line.append(f"  {aim}명: 감염자가 모두 출구로 나가는 문만 지키면 {rate(camp):.0%} (탈출 {gone:.0%})")
    if gone < ESCAPES:
        bad.append(("난이도", "options.vaccine.exit.at", f"감염자가 문만 지키면 탈출이 {gone:.0%} 뿐입니다. 출구 방으로 가는 문을 서로 먼 방에 더 내세요."))
    elif rate(camp) < got - CAMP:
        bad.append(("알림", "options.vaccine.exit.at", f"감염자는 쫓는 것보다 문을 지키는 것이 낫습니다(대원 승률 {got:.0%} → {rate(camp):.0%})."))
    return line, bad


def main():
    import argparse
    import os
    import tempfile
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--options", help="설계의 options 대신 쓸 JSON 조각")
    ap.add_argument("--games", type=int, default=GAMES)
    args = ap.parse_args()
    data = recipe.read(args.design)
    if args.options:
        recipe.overlay(data, recipe.read(args.options), args.options)
    D = recipe.Design(data)
    with tempfile.TemporaryDirectory() as tmp:
        b = recipe.Builder(os.path.join(tmp, "w.scx"), D)
        b.terrain()
        report, bad = judge(D, b.walk(), args.games)
    print(report, recipe.grouped(bad), sep="\n")
    sys.exit(any(kind != "알림" for kind, _w, _m in bad))


if __name__ == "__main__":
    main()
