"""설계가 고른 난이도(difficulty)에 혼자, 절반, 가득 찬 인원이 모두 맞는지 셈한다. 게임을 돌리는 것이 아니라 어림이다.

유닛을 점으로 보고 위치·사거리·공격 주기·피해 종류로 싸움을 돌린다. 한 걸음은 트리거 한 바퀴
(약 0.084초, 게임 2프레임)다. 물은 돌아가지만 몸끼리 부딪치는 것은 없다. 솜씨는 손이 따라오는 데 걸리는
바퀴(react)와 실수(slip), 피하기(dodge)로 나눈다. 외길은 서서 쏘거나 따라가기만 하는 사람이다.
"""
from __future__ import annotations

import collections
import math
import random

import missions
import recipe
import rules
import terrain
import tune
from missions import placed

SKILLS = {
    "보통": {"react": 4, "slip": .10, "dodge": .78, "aim": .8},
    "능숙": {"react": 3, "slip": .04, "dodge": .90, "aim": .92},
    "외길": {"react": 4, "slip": .10, "dodge": .10, "aim": .6},
    "버릇": {"react": 4, "slip": .10, "dodge": .78, "aim": .8},     # 보통 솜씨인데 선택 항목으로 바뀐 적을 원래 값인 줄 알고 움직인다
}
# 난이도마다: 보통 솜씨로 섬 하나를 깰 확률의 바닥, 한 판을 끝까지 갈 확률의 폭, 서서 쏘기만 해도 끝까지 갈 확률의 천장.
# 혼자, 절반, 가득 찬 인원을 모두 이 기준으로 본다. 다시 하기와 되살리기를 넣어 셈한다. 까닭은 NOTES 의 "난이도 기준"
LEVELS = {"easy": (.75, (.55, 1), 1), "normal": (.5, (.2, .92), .15), "hard": (.3, (.04, .5), .03), "brutal": (.1, (.002, .15), .005)}
BLIND = {"rate": 1, "sec": 0, "slow": 0, "wait": 0, "blind": True}      # 못 재는 섬(missions.UNMEASURED). 한 판의 확률에서는 늘 깬다고 본다
SECONDS = (4, 240)                           # 보통 솜씨로 한 섬에 걸리는 시간이 이 밖이면 알려 준다
FACTOR = {1: (.5, .75, 1), 2: (1, .5, .25)}  # 폭발형, 진동형이 소·중·대형에 주는 피해
BODY = .9                                    # 사거리는 몸 끝에서 재므로 두 몸의 반지름을 더한다
UNITS = recipe.UNITS


class Body:
    __slots__ = ("name", "x", "y", "hp", "sh", "full", "fsh", "v", "fly", "size", "armor", "gun", "cd", "busy", "think", "go",
                 "moving", "safe", "who", "award", "n", "energy", "awake", "tag", "aim", "run", "guess", "bag")

    def __init__(self, row, over, x, y, who=0):
        self.name, self.x, self.y, self.who = row["name"], x, y, who
        self.hp = self.full = over.get("hp", row["hp"])
        self.sh = self.fsh = over.get("shields", row["shields"])
        self.armor, self.size, self.fly = over.get("armor", row["armor"]), row["size"] or 1, row["flyer"]
        self.v = (recipe.pace(self.name, row) or 4) / 16
        self.gun = {k: (row[k + "_damage"], max(1, row[k + "_hits"]), row[k + "_range"] / 32, self.pause(row, k), row[k + "_dmg_type"])
                    if row[k + "_damage"] else None for k in ("ground", "air")}
        self.cd = self.busy = self.think = 0
        self.go, self.moving, self.safe, self.award = None, False, False, row["destroy_score"]
        self.n, self.energy, self.awake, self.tag, self.aim, self.run = 1, 200, False, 0, None, False
        self.bag = 0                         # 과제마다 다르게 쓰는 것: 남은 치료, 남은 마인, 부화 중인 알
        self.guess = 0                       # 사람이 이 적의 사거리를 얼마나 더 길게 알고 있는가

    @staticmethod
    def pause(row, k):
        frames = UNITS["air_cooldown"].get(row["name"], row["ground_cooldown"]) if k == "air" else row["ground_cooldown"]
        return max(1, frames / 2)

    def reach(self, other):
        gun = self.gun["air" if other.fly else "ground"]
        return gun[2] + BODY if gun else -1


def gap(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


class World:
    def __init__(self, d, stats, m, party, skill, tokens, rng, lives=0):
        self.d, self.stats, self.m, self.party, self.rng, self.k = d, stats, m, party, rng, SKILLS[skill]
        self.naive = skill == "외길"
        self.u, (self.w, self.h) = m["units"], m["size"]
        self.tuned = tune.target(d, m, stats)    # 선택 항목으로 바꾼 적의 무기
        self.known = self.tuned and {k: self.tuned[k][skill != "버릇"] for k in ("range", "seek")}     # 사람이 알고 있는 값
        flat = terrain.floor(m) if terrain.square(d, m) else None
        self.land = [[(x // 2, y // 2) in flat if flat is not None else terrain.inside(m["land"], x / 2, y / 2) > .5 for x in range(self.w * 2 + 2)] for y in range(self.h * 2 + 2)]
        grid = [(x + .5, y + .5) for x in range(2, self.w - 2, 3) for y in range(2, self.h - 2, 3)]
        self.havens, self.skies = [p for p in grid if self.dry(*p)], grid
        self.fields, self.ways = {}, {}
        self.t, self.tokens, self.score, self.foes, self.done, self.won = 0, list(tokens), [0] * party, [], False, False
        x, y = m["start"]
        squad = m.get("squad", 1)
        men, self.rests, self.fresh = missions.heroes(m), [], lambda h: None
        self.lives, revive = lives, d.get("revive")
        self.waits = revive and not revive["lives"]
        if squad > 1:                        # 여럿을 한 손으로 부리면 그만큼 굼뜨다
            self.k = {**self.k, "react": self.k["react"] + squad - 1}
        def born(who):                       # 물 위에는 안 나온다
            for _ in range(20):
                b = self.body(men[who % len(men)], x + rng.uniform(-1.5, 1.5), y + rng.uniform(-1, 1), who)
                if b.fly or self.dry(b.x, b.y):
                    break
            return b
        self.born, self.squad = born, squad
        everyone = [born(p) for p in range(party) for _ in range(squad)]
        self.aides = [h for h in everyone if h.name in m.get("support", [])]      # 메딕처럼 돕기만 하는 유닛
        self.heroes = [h for h in everyone if h not in self.aides]
        self.limit = (m.get("limit") or 900) * rules.CLOCK
        self.idle = self.wait = 0

    # --- 재료 ---
    def n(self, key):
        """사람 수에 맞춘 값"""
        return missions.heads(self.d, self.m, key)[self.party - 1]

    def body(self, role, x, y, who=-1):
        name = self.u.get(role, role)
        b = Body(self.stats[name], self.d["stats"].get(name, {}), x, y, who)
        if self.tuned and name == self.tuned["unit"]:
            for k in self.tuned["sides"]:
                b.guess = (self.known["range"] - self.tuned["range"][1]) / 32
                b.gun[k] = (*b.gun[k][:2], self.tuned["range"][1] / 32, self.tuned["cooldown"][1] / 2, b.gun[k][4])
        return b

    def foe(self, role, p, pct=100, spread=1.2):
        b = self.body(role, p[0] + self.rng.uniform(-spread, spread), p[1] + self.rng.uniform(-spread, spread))
        b.hp *= pct / 100
        b.full = b.hp
        self.foes.append(b)
        return b

    def dry(self, x, y):
        return 0 <= x < self.w and 0 <= y < self.h and self.land[int(y * 2)][int(x * 2)]

    # --- 움직임 ---
    def way(self, b, x, y):
        """땅으로 갈 때 다음에 밟을 곳. 곧장 못 가면 물을 돌아가는 길의 한 칸 앞이다."""
        cell, goal = (int(b.x), int(b.y)), (int(x), int(y))
        if (cell, goal) not in self.ways:
            n = max(1, int(math.hypot(x - b.x, y - b.y) * 2))
            clear = all(self.dry(b.x + (x - b.x) * i / n, b.y + (y - b.y) * i / n) for i in range(1, n + 1))
            self.ways[cell, goal] = None if clear else self.around(cell, goal)
        return self.ways[cell, goal] or (x, y)

    def around(self, cell, goal):
        def open_(c):
            return self.dry(c[0] + .5, c[1] + .5)
        near = [(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]
        if goal not in self.fields:
            far, queue = {goal: 0}, collections.deque([goal])
            while queue:
                c = queue.popleft()
                for dx, dy in near:
                    n = c[0] + dx, c[1] + dy
                    if n not in far and open_(n) and (not dx or not dy or open_((c[0] + dx, c[1])) and open_((c[0], c[1] + dy))):
                        far[n] = far[c] + 1
                        queue.append(n)
            self.fields[goal] = far
        far = self.fields[goal]
        best = min(((far[n], n) for n in ((cell[0] + dx, cell[1] + dy) for dx, dy in near) if n in far), default=None)
        return best and (best[1][0] + .5, best[1][1] + .5)

    def step(self, b, x, y, stop=.1):
        """(x, y) 쪽으로 한 걸음. 물을 만나면 옆으로 돈다."""
        if not b.fly:
            x, y = self.way(b, x, y)
        d = math.hypot(x - b.x, y - b.y)
        b.moving = d > stop
        if d <= stop:
            return
        a, v = math.atan2(y - b.y, x - b.x), min(b.v, d)
        for turn in (0, .5, -.5, 1.0, -1.0, 1.5, -1.5, 2.1, -2.1):
            nx, ny = b.x + math.cos(a + turn) * v, b.y + math.sin(a + turn) * v
            if (0 < nx < self.w and 0 < ny < self.h) if b.fly else self.dry(nx, ny):
                b.x, b.y = nx, ny
                return
        b.moving = False

    def flee(self, b, bad, room=3.0):
        """위협을 피해 갈 자리. 가는 길과 끝이 모두 멀고 넓은 쪽을 고른다. 구석은 스스로 피한다."""
        near = sorted(bad, key=lambda f: gap(f, b))[:6]
        best, spot = -99, (b.x, b.y)
        for x, y in self.havens if not b.fly else self.skies:
            d = math.hypot(x - b.x, y - b.y)
            if not 1.5 < d < 14:
                continue
            ux, uy, s = (x - b.x) / d, (y - b.y) / d, 99
            for f in near:
                away = math.hypot(b.x + ux * 1.5 - f.x, b.y + uy * 1.5 - f.y)
                half = math.hypot((b.x + x) / 2 - f.x, (b.y + y) / 2 - f.y)
                s = min(s, away * 2, half + 1, math.hypot(x - f.x, y - f.y) + 1.5)
            if s > best:
                best, spot = s, (x, y)
        return spot

    # --- 싸움 ---
    def hurt(self, b, amount, kind=3, by=None):
        if b.safe or b.hp <= 0:
            return
        if b.sh > 0:
            took = min(b.sh, amount)
            b.sh -= took
            amount -= took
        if amount > 0:
            b.hp -= max(.5, amount * FACTOR.get(kind, (1, 1, 1))[b.size - 1] - b.armor)
        if b.hp <= 0 and by is not None and by.who >= 0 and "kill" in self.m.get("score", {}):
            self.score[by.who] += b.award / self.m["score"]["kill"][0] * self.m["score"]["kill"][1]

    def shoot(self, a, b, stop=2):
        """맞은편이 사거리 안이고 장전됐으면 쏜다."""
        gun = a.gun["air" if b.fly else "ground"]
        if not gun or a.cd > 0 or gap(a, b) > gun[2] + BODY:
            return False
        if a.who >= 0 and gun[2] < 1 and b.moving and self.rng.random() > .3:
            a.cd = 3                         # 달리는 상대는 멈춰서 때리는 사이에 빠져나간다
            return False
        for _ in range(gun[1]):
            self.hurt(b, gun[0], gun[4], a)
        b.awake = True
        a.cd, a.busy, a.moving = gun[3], 0 if a.fly else stop, False
        return True

    def tick_body(self, b):
        b.cd, b.busy = max(0, b.cd - 1), max(0, b.busy - 1)

    def rush(self, foes=None):
        """적이 가장 가까운 사람에게 달려가 싸운다. 한 사람을 한꺼번에 때리는 근접 적은 여섯까지."""
        crowd = {}
        for f in self.foes if foes is None else foes:
            self.tick_body(f)
            if f.busy or not self.heroes:
                continue
            if f.think <= 0 or f.aim is None or f.aim.hp <= 0:
                can = [h for h in self.heroes if f.gun["air" if h.fly else "ground"]]
                if not can:
                    continue
                f.aim, f.think = min(can, key=lambda h: gap(f, h)), 8
            f.think -= 1
            h = f.aim
            if gap(f, h) <= f.reach(h):
                if f.reach(h) > 2 or crowd.get(id(h), 0) < 6:
                    crowd[id(h)] = crowd.get(id(h), 0) + 1
                    if f.cd <= 0 and h.moving and self.rng.random() < self.k["dodge"] * .35 and f.reach(h) < 2:
                        f.cd = 4             # 움직이는 상대는 근접 공격이 자주 빗나간다
                    self.shoot(f, h)
            else:
                self.step(f, h.x, h.y)

    def micro(self, h, targets, threats=None, margin=2.4, home=None, lure=False):
        """쏘고, 장전되는 동안 물러난다. home 이 있으면 쏠 것이 없을 때 그리로 간다. lure 면 적이 더 멀리 쏴도 맞쏘지 않고 끌고 온다."""
        self.tick_body(h)
        if h.busy:
            h.moving = False
            return
        live = [f for f in targets if f.hp > 0 and h.gun["air" if f.fly else "ground"]]
        if self.naive:
            if live:
                f = min(live, key=lambda f: gap(f, h))
                if not self.shoot(h, f) and gap(f, h) > h.reach(f):
                    self.step(h, f.x, f.y)
                else:
                    h.moving = False
            return
        h.think -= 1
        if not h.run:                        # 물러나는 중이 아니면 사거리에 든 적을 알아서 쏜다
            near = min((f for f in live if gap(f, h) <= h.reach(f)), key=lambda f: gap(f, h), default=None)
            if near and self.shoot(h, near):
                return
        if h.think <= 0:
            h.think, h.run = self.k["react"], False
            if self.rng.random() < self.k["slip"]:
                return
            bad = [f for f in (threats if threats is not None else self.foes) if f.hp > 0 and gap(f, h) < f.reach(h) + f.guess + margin and f.reach(h) > 0]
            weak = self.party > 1 and h.hp < h.full * .35 and any(o.hp > o.full * .6 for o in self.heroes)
            f = min(live, key=lambda f: gap(f, h), default=None)
            if f and h.cd <= 0 and gap(f, h) <= h.reach(f) and not (weak and bad):
                h.go = None
                self.shoot(h, f)
                return
            if bad and (weak or lure or not f or min(b.reach(h) + b.guess for b in bad) < h.reach(f) - .5):
                h.go, h.run = self.flee(h, bad), True
            elif f and gap(f, h) > h.reach(f) - .3:
                h.go = (f.x, f.y)
            else:
                h.go = home
        if h.go:
            self.step(h, *h.go)
        else:
            h.moving = False

    # --- 한 섬 ---
    def play(self):
        kind = getattr(self, "do_" + self.m["kind"])()
        next(kind)
        while self.t < self.limit:
            self.t += 1
            kind.send(None)
            for h in [h for h in self.heroes if h.hp <= 0]:
                self.heroes.remove(h)
                if not any(o.who == h.who for o in self.heroes):
                    self.rests.append((self.t, h.who))
            self.foes[:] = [f for f in self.foes if f.hp > 0]
            self.mend()
            self.skill()
            if self.done:
                self.won = True
                break
            if not self.heroes and (self.waits or not self.lives or not self.rests):
                break
        return self.won, self.t

    def back(self, who):
        """죽은 사람이 시작 자리에서 다시 나온다."""
        for _ in range(self.squad):
            h = self.born(who)
            self.fresh(h)
            self.heroes.append(h)

    def mend(self):
        """되살리기와 돕는 유닛."""
        for row in [r for r in self.rests if self.lives and self.t - r[0] >= self.d["revive"]["ticks"]] if self.d.get("revive") else []:
            self.rests.remove(row)
            self.lives -= self.lives < 99
            self.back(row[1])
        for a in self.aides if self.heroes else []:
            h = min(self.heroes, key=lambda h: h.hp / h.full)
            if gap(a, h) > 2:
                self.step(a, h.x, h.y)
            elif h.hp < h.full and a.energy > 0:
                h.hp, a.energy = min(h.full, h.hp + .8), a.energy - .4

    def skill(self):
        """활약 점수가 차면 기술병. 크게 다치면 회복, 누가 죽었으면 되살리기, 적이 많으면 폭격. 나머지 둘은 셈에 안 넣는다."""
        skills = self.d.get("skills")
        if not skills:
            return
        for p in range(self.party):
            while self.score[p] >= skills["points"]:
                self.score[p] -= skills["points"]
                self.tokens[p] += 1
        if self.naive or not self.heroes or self.t % 6:
            return
        p = max(range(self.party), key=lambda p: self.tokens[p])
        for pad in skills["pads"]:
            if self.tokens[p] < pad["cost"]:
                continue
            some = [h for h in self.heroes if pad.get("who") != "me" or h.who == p]
            prey = [f for f in self.foes if f.name in missions.prey(self.m)]
            hurt = some and (min((h.hp + h.sh) / (h.full + h.fsh) for h in some) < .45 or sum(h.hp for h in some) < .6 * sum(h.full for h in some))
            if pad["effect"] == "heal" and hurt:
                for h in some:
                    h.hp, h.sh = h.full, h.fsh
            elif pad["effect"] == "revive" and self.rests:
                for _t, who in self.rests:
                    self.back(who)
                self.rests.clear()
            elif pad["effect"] == "strike" and len(prey) >= pad["kills"]:
                for f in prey[:pad["kills"]]:
                    f.hp = 0
            else:
                continue
            self.tokens[p] -= pad["cost"]
            return

    def risk(self, box):
        if self.m.get("score", {}).get("risk"):
            for h in self.heroes:
                if box[0] <= h.x < box[0] + box[2] and box[1] <= h.y < box[1] + box[3]:
                    self.score[h.who] += self.m["score"]["risk"]

    # --- 종류: yield 마다 한 바퀴 ---
    def do_barrage(self):
        m, den, shots, since = self.m, self.m["den"], [], 0
        goals = [self.foe("target", den, self.n("target_hp") if "target_hp" in m else 100, 0) for _ in range(self.n("bosses"))]
        yield
        while True:
            goals = [g for g in goals if g.hp > 0] or goals[:1]
            goal = goals[0]                  # 한자리에 겹쳐 떠 있다
            if since % m["period"] == 0:
                order = sorted((h for h in self.heroes if gap(h, goal) <= 8.9), key=lambda h: gap(h, goal))
                shots += [(self.t + max(3, int(gap(h, goal) / .8)), h) for h in order[:1] * self.n("guns")]
            for at, h in [s for s in shots if s[0] <= self.t]:
                dodge = self.k["dodge"] if h.moving else .05
                if h.hp > 0 and self.rng.random() > dodge:
                    for o in self.heroes:
                        if gap(o, h) < 1.6:
                            self.hurt(o, 100 if o is h else 50)
            shots = [s for s in shots if s[0] > self.t]
            for h in self.heroes:
                back = (9.4 - h.reach(goal)) / h.v + self.k["react"] + 1
                if self.naive or since % m["period"] < m["period"] - back:
                    self.micro(h, [goal])
                else:                        # 다음 발이 나오기 전에 사거리 밖으로
                    self.tick_body(h)
                    if gap(h, goal) < 9.3:
                        self.step(h, *self.flee(h, [goal]))
            self.risk(m.get("danger", (0, 0, 0, 0)))
            since += 1
            self.done = not any(g.hp > 0 for g in goals)
            yield

    def do_bait(self):
        m, (nx, ny) = self.m, self.m["nest"]
        eggs = [p for p, least in missions.stands(self.d, m["eggs"]) if least <= self.party]
        egg_hp = self.body("target", 0, 0).hp
        cycle, dmg = 0, self.n("spikes") * 20
        yield
        while True:
            cycle += 1
            live = len(eggs)
            for i, h in enumerate(self.heroes):
                if eggs:                     # 알을 사이에 두고 선다
                    ex, ey = eggs[i % live]
                    r = math.hypot(ex - nx, ey - ny)
                    self.step(h, nx + (ex - nx) * (r + 1.3) / r, ny + (ey - ny) * (r + 1.3) / r, .4)
            up = cycle - m["quiet"]
            if up >= 1 and (up - 1) % 18 == 0 and up <= m["up"]:
                near = [h for h in self.heroes if math.hypot(h.x - nx, h.y - ny) < 6.9]
                if near:
                    h = min(near, key=lambda h: math.hypot(h.x - nx, h.y - ny))
                    L = math.hypot(h.x - nx, h.y - ny) or 1
                    ux, uy = (h.x - nx) / L, (h.y - ny) / L
                    for e in list(eggs):
                        along, off = (e[0] - nx) * ux + (e[1] - ny) * uy, abs((e[0] - nx) * uy - (e[1] - ny) * ux)
                        if 0 < along < 6.9 and off < .9 and dmg >= egg_hp and self.rng.random() < self.k["aim"]:
                            eggs.remove(e)
                    if self.rng.random() > self.k["dodge"]:
                        self.hurt(h, dmg)
            if up >= m["up"]:
                cycle = 0
            self.risk(m.get("danger", (0, 0, 0, 0)))
            self.done = not eggs
            yield

    def do_chase(self):
        m, cool, goal, runs = self.m, 0, None, self.m["runs"]
        goal = self.foe("target", m["den"], self.n("target_hp") if "target_hp" in m else 100)
        half = m["near"] / 2
        yield
        while True:
            self.tick_body(goal)
            cool -= 1
            close = [h for h in self.heroes if abs(h.x - goal.x) < half and abs(h.y - goal.y) < half]
            if cool <= 0 and close:
                goal.go, cool = self.rng.choice([p for p in runs if math.hypot(goal.x - p[0], goal.y - p[1]) > 2]), self.n("flee")
            if goal.go:
                self.step(goal, *goal.go)
                if math.hypot(goal.x - goal.go[0], goal.y - goal.go[1]) < .5:
                    goal.go, goal.moving = None, False
            elif self.heroes:
                self.shoot(goal, min(self.heroes, key=lambda h: gap(h, goal)))
            for h in self.heroes:            # 솜씨와 상관없이 다 같이 붙는 것이 답이다
                self.tick_body(h)
                if not h.busy and not self.shoot(h, goal) and gap(h, goal) > .6:
                    self.step(h, goal.x, goal.y)
            self.risk((goal.x - half, goal.y - half, m["near"], m["near"]))
            self.done = goal.hp <= 0
            yield

    def do_unseen(self):
        m, eggs = self.m, [p for p, _ in placed(self.m["eggs"])]
        for _ in range(self.n("count")):
            self.foe("foe", m["den"], self.n("foe_hp")).sh = 0
        self.fresh = lambda h: setattr(h, "bag", 100 * ("helper" in self.u))      # 메딕에게 남은 치료
        [self.fresh(h) for h in self.heroes]
        yield
        while True:
            self.rush()
            for h in self.heroes:
                if h.hp < h.full and h.bag > 0:
                    h.hp, h.bag = min(h.full, h.hp + .5), h.bag - .25
                self.tick_body(h)
                if h.busy:
                    continue
                ex, ey = min(eggs, key=lambda e: math.hypot(e[0] - h.x, e[1] - h.y))
                d = math.hypot(ex - h.x, ey - h.y)
                near = [f for f in self.foes if math.hypot(f.x - ex, f.y - ey) < 1.9 or gap(f, h) < 1.5 and d < 2.4]
                if d <= max(2, h.reach(h)) and h.cd <= 0 and (near or self.naive):
                    dmg, hits, _r, wait, kind = h.gun["ground"]
                    for f in near:
                        if self.rng.random() < self.k["aim"] * .5:      # 안 보이니 절반은 헛친다
                            for _ in range(hits):
                                self.hurt(f, dmg, kind, h)
                    h.cd, h.busy, h.moving = wait, 2, False
                elif self.naive or d > 1.8 or not self.foes:
                    self.step(h, ex, ey, 1.6)
                else:                        # 알을 끼고 돈다
                    a = math.atan2(h.y - ey, h.x - ex) + .5
                    self.step(h, ex + math.cos(a) * 1.6, ey + math.sin(a) * 1.6)
            self.risk(m.get("danger", (0, 0, 0, 0)))
            self.done = not self.foes
            yield

    def do_bomber(self):
        m, drop, prey = self.m, 0, None
        bosses = [self.foe("boss", m["den"], self.n("boss_hp"), .3) for _ in range(self.n("bosses"))]
        half, burst = m["near"] / 2, self.u["bomb"] == missions.SUICIDER
        yield
        while True:
            bosses = [b for b in bosses if b.hp > 0] or bosses[:1]
            boss = bosses[0]                 # 떨구는 것은 이 하나다. 나머지는 함께 쫓아온다
            if self.t % 15 == 1 and self.heroes:
                prey = self.heroes[0]        # 명령을 내린 순간의 자리로 간다. 그 뒤로 옮기면 빗나간다
                for b in bosses:
                    b.go = (prey.x, prey.y)
            for b in bosses:
                if b.go:
                    self.step(b, *b.go)
            drop -= 1
            if drop <= 0 and any(abs(h.x - boss.x) < half and abs(h.y - boss.y) < half for h in self.heroes):
                for _ in range(self.n("bombs")):
                    b = self.foe("bomb", (boss.x, boss.y), spread=.5)
                    b.hp, drop = 1 if burst else b.hp, m["drop"]
            bombs = [f for f in self.foes if f not in bosses]
            if not burst:
                self.rush(bombs)
            for b in bombs if burst else []:
                h = min(self.heroes, key=lambda h: gap(h, b), default=None)
                if h and gap(h, b) < 1.1:
                    b.hp = 0
                    for o in self.heroes:
                        if gap(o, b) < 1.9:
                            self.hurt(o, 500 if o is h else 250)
                elif h:
                    self.step(b, h.x, h.y)
            for h in self.heroes:
                near = [b for b in bombs if b.hp > 0 and gap(b, h) < h.reach(b) + 1]
                if not self.naive and not near and gap(h, boss) < half + (3 if h is prey else 1.2):
                    self.tick_body(h)        # 떨구는 자리 밖으로 계속 돈다
                    if h.cd > 0 or gap(h, boss) < half + .6 or not self.shoot(h, boss, 1):
                        h.think -= 1
                        if h.think <= 0:
                            h.go, h.think = self.flee(h, [boss]), self.k["react"]
                        self.step(h, *(h.go or (h.x, h.y)))
                else:
                    self.micro(h, near or [boss], bombs, 2.2)
            self.risk((boss.x - half, boss.y - half, m["near"], m["near"]))
            self.done = not any(b.hp > 0 for b in bosses)
            yield

    def do_kite(self):
        m, gone, gates, mix = self.m, 0, self.m["gates"], self.n("mix_count") if "mix" in self.u else 0
        drip = m.get("flow") == "drip"
        total = self.n("count") * m["waves"] if drip else m["waves"]
        yield
        while True:
            if drip and gone < total and self.t % m["gap"] == 0:
                self.foe("foe", gates[gone % len(gates)])
                gone += 1
                for k in range(1, mix + 1):
                    if gone == max(1, total * k // mix):
                        self.foe("mix", gates[k % len(gates)])
            elif not drip and gone < total and len(self.foes) <= 1:
                for role, n in (("foe", self.n("count")), ("mix", mix)):
                    for i in range(n):
                        self.foe(role, gates[(gone if m.get("flow") == "turns" else i) % len(gates)])
                gone += 1
            self.rush()
            for h in self.heroes:            # 더 빠르면 장전되는 동안 거리를 벌리고, 아니면 서서 앞의 것부터 쏜다
                quick = not self.foes or h.v > 1.15 * max(f.v for f in self.foes)
                self.micro(h, self.foes, None if quick else [], min(5.0, h.gun["ground"][2]))
            self.risk(m.get("danger", (0, 0, 0, 0)))
            self.done = gone >= total and not [f for f in self.foes if f.hp > 0]
            yield

    def do_raid(self):
        m = self.m
        guns = [self.foe("gun", (p[0] + 1, p[1] + 1), self.n("target_hp") if "target_hp" in m else 100, 0) for p, least in missions.stands(self.d, m["guns"]) if least <= self.party]
        relief = sorted(m.get("relief", []), key=lambda r: -r["left"])
        overlap = self.known["range"] / 32 + 1 if self.tuned else 8     # 이만큼 붙은 건물끼리는 함께 쏜다
        if m.get("morph") and not self.naive:
            for h in self.heroes[2::3]:      # 셋 중 하나는 사거리가 긴 모습으로 바꾼다
                g = self.body("Zerg Guardian" if "Zerg Guardian" in m["morph"] else m["morph"][0], h.x, h.y, h.who)
                self.heroes[self.heroes.index(h)] = g
        yield
        while True:
            guns = [g for g in guns if g.hp > 0]
            while relief and len(guns) <= relief[0]["left"] and self.t > 12:
                r = relief.pop(0)
                for _ in range(missions.heads(self.d, m, "relief", r["count"])[self.party - 1]):
                    self.foe(r["unit"], m["gate"])
            wild = [f for f in self.foes if f not in guns]
            for f in wild:
                if f.name == "Zerg Scourge":
                    self.ram(f)
            self.rush([f for f in wild if f.name != "Zerg Scourge"])
            for g in guns:
                self.tick_body(g)
                near = min(self.heroes, key=lambda h: gap(h, g), default=None)
                if near:
                    self.shoot(g, near)
            for h in self.heroes:
                can = [f for f in wild if f.hp > 0 and h.gun["air"] and gap(f, h) < 8]
                aim = [min(guns, key=lambda g: sum(gap(g, o) < overlap for o in guns) * 4 + gap(g, h))] if guns else []
                if self.naive:
                    self.micro(h, guns)
                else:
                    self.micro(h, can or aim, [f for f in wild if h.gun["air"] or gap(f, h) < 5], 1.5)
            self.risk(m.get("danger", (0, 0, 0, 0)))
            self.done = not [g for g in guns if g.hp > 0]
            yield

    def ram(self, f):
        """스커지. 닿으면 터진다."""
        h = min(self.heroes, key=lambda h: gap(h, f), default=None)
        if not h or not h.fly:
            return
        if gap(h, f) < 1:
            f.hp = 0
            if not h.moving or self.rng.random() > self.k["dodge"] * .4:
                self.hurt(h, 110)
        else:
            self.step(f, h.x, h.y)

    def do_storm(self):
        m = self.m
        for _ in range(self.n("count")):
            self.foe("foe", m["den"], spread=2.5)
        hits, cost = [], 75
        yield
        while True:
            for f in self.foes:
                if not f.go or math.hypot(f.x - f.go[0], f.y - f.go[1]) < 1:
                    f.go = (self.rng.uniform(1, self.w - 1), self.rng.uniform(1, self.h - 1))
                self.step(f, *f.go)
            for s in list(hits):
                for f in self.foes:
                    if abs(f.x - s[0]) < 1.7 and abs(f.y - s[1]) < 1.7:
                        self.hurt(f, 112 / 28, 4, s[3])
                s[2] -= 1
                if not s[2]:
                    hits.remove(s)
            waiting = True
            for h in self.heroes:
                self.tick_body(h)
                h.energy = min(200, h.energy + .066)
                h.think -= 1
                if h.think <= 0:
                    h.think = self.k["react"] * 2
                    free = [f for f in self.foes if not any(abs(f.x - s[0]) < 2 and abs(f.y - s[1]) < 2 for s in hits)]
                    best = max(free, key=lambda f: (sum(abs(f.x - o.x) < 1.4 and abs(f.y - o.y) < 1.4 for o in free) if not self.naive else 0, -gap(f, h)), default=None)
                    many = sum(abs(best.x - o.x) < 1.4 and abs(best.y - o.y) < 1.4 for o in free) if best else 0
                    shots = sum(int(o.energy // cost) for o in self.heroes)
                    if best and h.energy >= cost:
                        want = 1 if self.naive else min(4, math.ceil(len(free) / max(1, shots)))
                        if many >= want and gap(best, h) < 9.9:
                            off = 1.4 * (1 - self.k["aim"])
                            hits.append([best.x + self.rng.uniform(-off, off), best.y + self.rng.uniform(-off, off), 28, h])
                            h.energy -= cost
                            h.go = None
                        else:
                            h.go = (best.x, best.y) if gap(best, h) > 8 else None
                    elif best and (self.naive or len(self.heroes) > 1 or h.energy < 30):
                        h.go = tuple(m["well"])
                    else:
                        h.go = None
                if h.go:
                    self.step(h, *h.go)
                    if h.go == tuple(m["well"]) and math.hypot(h.x - h.go[0], h.y - h.go[1]) < 1:
                        if self.rng.random() < .5 ** m["odds"]:
                            h.energy, h.go = 200, None
                            h.x, h.y = m["start"]
                        else:
                            h.hp = 0
                waiting &= h.energy < cost
            self.wait += waiting and not hits
            self.risk(m.get("danger", (0, 0, 0, 0)))
            self.done = not self.foes
            yield

    def do_minelay(self):
        m, den = self.m, self.m["den"]
        for _ in range(self.n("count")):
            self.foe("foe", den, spread=1.6)
        sx, sy = m["start"]
        r = math.hypot(sx - den[0], sy - den[1])
        wake = self.tuned["seek"][1] + 1.5 if self.tuned else 5.5     # 이만큼 다가가면 적이 알아챈다
        out = min((self.known["seek"] + 1.5 if self.tuned else 5.5) + 1, r - 1)      # 들키지 않을 만큼 떨어져 마인을 깐다
        lane = (den[0] + (sx - den[0]) * out / r, den[1] + (sy - den[1]) * out / r)
        mines = []
        self.fresh = lambda h: setattr(h, "bag", 0 if self.naive else 3)       # 남은 마인
        [self.fresh(h) for h in self.heroes]
        yield
        while True:
            hot = [f for f in self.foes if f.awake]
            if hot:                          # 하나를 건드리면 곁에 있는 것도 따라온다
                for f in self.foes:
                    f.awake = f.awake or any(gap(f, o) < 3 for o in hot)
            self.rush([f for f in self.foes if f.awake or any(gap(f, h) < wake for h in self.heroes)])
            for x in list(mines):
                near = [f for f in self.foes if math.hypot(f.x - x[0], f.y - x[1]) < 3]
                x[2] -= 1
                if near and x[2] <= 0:
                    f = min(near, key=lambda f: math.hypot(f.x - x[0], f.y - x[1]))
                    mines.remove(x)
                    for o in self.foes:
                        if gap(o, f) < 1.6:
                            self.hurt(o, 125 if o is f else 62, 1, x[3])
            for h in self.heroes:
                if h.bag:
                    self.tick_body(h)
                    a = h.bag * 2.1 + h.who
                    spot = lane[0] + math.cos(a) * 1.6, lane[1] + math.sin(a) * 1.6
                    self.step(h, *spot, .4)
                    if not h.moving and self.t % (self.k["react"] + 6) == 0:
                        mines.append([*spot, 14, h])
                        h.bag -= 1
                elif self.naive or not any(o.bag for o in self.heroes):
                    self.micro(h, self.foes, None, 1.2, lure=bool(self.tuned and mines))
            self.risk(m.get("danger", (0, 0, 0, 0)))
            self.done = not self.foes
            yield

    def do_towers(self):
        m, (a, b) = self.m, self.m["route"]
        towers, cycle, guards, bosses = [], 0, [], [self.foe("boss", a, self.n("boss_hp"), 0) for _ in range(self.n("bosses"))]
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        off = max(0, self.known["range"] - self.tuned["range"][0]) / 32 if self.tuned else 0     # 호위기가 멀리 쏘면 더 떨어진 데까지 짓는다
        slow = self.k["react"] * 2 + self.body(missions.TURRET, 0, 0).busy + 10
        yield
        while True:
            bosses = [x for x in bosses if x.hp > 0] or bosses[:1]
            boss = bosses[0]
            for x in bosses:
                self.step(x, *b)
            cycle += 1
            if cycle == m["period"]:
                guards = [self.body("guard", boss.x + self.rng.uniform(-1, 1), boss.y + self.rng.uniform(-1, 1)) for _ in range(self.n("guards"))]
            if cycle >= m["period"] + m["strike"]:
                cycle, guards = 0, []
            for g in guards:
                self.tick_body(g)
                near = min(self.heroes + towers, key=lambda h: gap(h, g), default=None)
                if near:
                    self.shoot(g, near)
            towers = [t for t in towers if t.hp > 0]
            for t in towers:
                self.tick_body(t)
                self.shoot(t, boss)
            for h in self.heroes:
                h.busy -= 1
                if h.busy > 0:
                    continue
                if h.go is None:
                    side, ahead = self.rng.choice((-1, 1)) * self.rng.uniform(3, min(7.3, 5.5 + off)), self.rng.uniform(0, 5)
                    if self.naive:
                        side = ahead = 0
                    togo = math.hypot(b[0] - boss.x, b[1] - boss.y)
                    ahead = min(ahead, togo)
                    spot = boss.x + ux * ahead - uy * side, boss.y + uy * ahead + ux * side
                    h.go = spot if self.dry(*spot) else (h.x, h.y)
                self.step(h, *h.go, .6)
                if not h.moving:
                    if self.dry(h.x, h.y) and all(gap(t, h) > 1.6 for t in towers):
                        t = self.body(missions.TURRET, h.x, h.y, h.who)
                        towers.append(t)
                        h.busy = slow
                    h.go = None
            self.risk((boss.x - 2.5, boss.y - 2.5, 5, 5))
            self.done = not any(x.hp > 0 for x in bosses)
            yield

    def do_brood(self):
        m, bosses = self.m, [self.foe("boss", self.m["den"], self.n("boss_hp"), 0) for _ in range(self.n("bosses"))]
        cap, each = m["cap"], self.body("hero", 0, 0).hp
        hatch = max(8, self.d["stats"].get(missions.LURKER, {}).get("build_time", self.stats[missions.LURKER]["build_time"]) / 2)
        def fresh(h):                        # bag: 남은 바퀴, 알 수
            h.full, h.bag = each * cap, [0, 0]
        self.fresh = fresh
        [fresh(h) for h in self.heroes]
        yield
        while True:
            bosses = [b for b in bosses if b.hp > 0] or bosses[:1]
            boss = bosses[0]
            for b in bosses:
                b.sh = b.fsh * self.n("shield") / 100
            if self.t % m["wave"] == 0:
                for _ in range(self.n("count")):
                    f = self.foe("foe", m["den"], spread=2)
                    f.hp, f.sh = 1, 0
            wild = [f for f in self.foes if f not in bosses]
            self.rush(wild)
            shot = 0
            for h in self.heroes:
                n = max(1, math.ceil(h.hp / each))
                e = h.bag
                quiet = self.t % m["wave"] < m["wave"] - hatch * .6 and not wild
                if not self.naive and not e[0] and n < cap and quiet and self.rng.random() > self.k["slip"]:
                    e[1] = max(1, n - 1) if n > 1 else 1
                    e[0] = hatch + self.k["react"] * 2
                elif e[0]:
                    e[0] -= 1
                    if e[0] <= 0:
                        h.hp, e[0], e[1] = min(each * cap, h.hp + each * e[1]), 0, 0
                guns = n - (e[1] if e[0] else 0)
                if gap(h, boss) > 4.7:
                    self.step(h, boss.x, boss.y)
                dmg, _hits, _r, wait, _kind = h.gun["air"]
                fire = guns / wait + self.rng.random()
                for f in wild:
                    if fire >= 1 and f.hp > 0 and gap(f, h) < 5.5:
                        self.hurt(f, 99, 3, h)
                        fire -= 1
                if fire >= 1 and gap(h, boss) < 5.2:
                    shot += int(fire) * dmg
            self.hurt(boss, shot)
            self.risk(m.get("danger", (0, 0, 0, 0)))
            self.done = not any(b.hp > 0 for b in bosses)
            yield

    def do_recall(self):
        m, cycle, room = self.m, 0, 0
        nests = [self.foe("target", (p[0] + 1, p[1] + 1), spread=0) for p, least in missions.stands(self.d, m["nests"]) if least <= self.party]
        for x in nests:
            x.hp *= (self.n("target_hp") if "target_hp" in m else 100) / 100
            x.gun = {"ground": None, "air": None}
        spots = [(p[0] + 1, p[1] + 4) if self.dry(p[0] + 1, p[1] + 4) else (p[0] + 1, p[1] - 2) for p, least in missions.stands(self.d, m["nests"]) if least <= self.party]
        carry = self.body("helper", 0, 0).v
        def fresh(h):                        # tag: 있는 방(-1 은 시작), energy: 아비터가 가 있는 방, think: 그리로 가는 바퀴
            h.tag, h.energy, h.think = -1, h.who % len(nests), 45
        self.fresh = fresh
        [fresh(h) for h in self.heroes]
        yield
        while True:
            cycle += 1
            if cycle == m["gap"]:            # 새 방을 고를 때 앞서 나온 적은 치운다
                self.foes[:] = nests
                room = self.rng.randrange(4) % len(nests)
            if cycle > m["gap"] + m["warn"]:
                cycle = 0
                for _ in range(self.n("count")):
                    self.foe("foe", m["mouths"][room]).tag = room
            wild = [f for f in self.foes if f not in nests]
            for f in wild:                   # 물을 못 건너니 같은 방의 탱크만 문다
                mates = [h for h in self.heroes if h.tag == f.tag]
                self.tick_body(f)
                h = min(mates, key=lambda h: gap(h, f), default=None)
                if h and not self.shoot(f, h) and gap(f, h) > f.reach(h):
                    self.step(f, h.x, h.y)
            for h in self.heroes:
                self.tick_body(h)
                h.think -= 1
                alive = [i for i, x in enumerate(nests) if x.hp > 0]
                warned = cycle > m["gap"] + self.k["react"] and room == h.tag or any(f.tag == h.tag for f in wild)
                if h.think <= 0 and alive and h.energy != h.tag:
                    if h.tag not in alive or warned and not self.naive:
                        h.tag, (h.x, h.y), h.cd = h.energy, spots[h.energy], max(h.cd, 14)
                        self.wait = 0
                if h.energy == h.tag or h.energy not in alive and alive:     # 아비터를 다음 방으로 먼저 보낸다
                    rest = [i for i in alive if i != h.tag and (not wild or not any(f.tag == i for f in wild))] or [i for i in alive if i != h.tag]
                    if rest:
                        to = self.rng.choice(rest)
                        h.think = math.hypot(spots[to][0] - h.x, spots[to][1] - h.y) / carry + self.k["react"]
                        h.energy = to
                aims = sorted((f for f in wild + nests if f.hp > 0 and 2.5 < gap(f, h) <= 12.5 and h.tag >= 0), key=lambda f: (f in nests, gap(f, h)))
                if aims and h.cd <= 0:
                    f, (dmg, _n, _r, wait, kind) = aims[0], h.gun["ground"]
                    for o in wild + nests:
                        if gap(o, f) < 1.2:
                            self.hurt(o, dmg * (1 if o is f else .5), kind, h)
                    h.cd = wait
            self.risk(m.get("danger", (0, 0, 0, 0)))
            self.done = not [x for x in nests if x.hp > 0]
            yield

    def do_ace(self):
        m, sent, cool = self.m, 0, 0
        total, alive, ram = self.n("total"), self.n("alive"), self.u["foe"] == "Zerg Scourge"
        yield
        while True:
            cool -= 1
            if sent < total and len(self.foes) < alive and cool <= 0:
                self.foe("foe", self.rng.choice(m["gates"]))
                sent, cool = sent + 1, 3
            for f in self.foes if ram else []:
                self.ram(f)
            if not ram:
                self.rush()
            for h in self.heroes:
                bad = [f for f in self.foes if f.hp > 0]
                self.tick_body(h)
                f = min(bad, key=lambda f: gap(f, h), default=None)
                if f and h.cd <= 0 and gap(f, h) <= h.reach(f) and self.rng.random() > self.k["slip"]:
                    self.shoot(h, f)
                elif f and not self.naive and gap(f, h) < 7:
                    h.think -= 1
                    if h.think <= 0:
                        h.go, h.think = self.flee(h, bad), self.k["react"]
                    self.step(h, *(h.go or (h.x, h.y)))
                else:
                    h.moving = False
            self.risk(m.get("danger", (0, 0, 0, 0)))
            self.done = sent >= total and not [f for f in self.foes if f.hp > 0]
            yield


    def do_shelling(self):
        """표시가 뜬 칸에서 나온다. 늦으면 죽는다. 외길은 아무 데나 서 있는 사람이다."""
        m, cells = self.m, [p for p, _ in placed(self.m["cells"])]
        end, turn, now, seen = m["rest"] + m["warn"], 0, [], 0
        a, b = m["wide"] / 2, m["tall"] / 2

        def hit(x, y, more=0.0):
            return any(abs(x - cells[c - 1][0] - .5) < a + more and abs(y - cells[c - 1][1] - .5) < b + more for c in now)
        yield
        while True:
            beat = self.t % (end + 2)
            if beat == m["rest"]:
                now = m["drops"][turn % len(m["drops"])] if m["order"] == "turn" else self.rng.choice(m["drops"])
                turn, seen = turn + 1, self.t
                for h in self.heroes:        # 알아채는 데 걸리는 바퀴. 실수하면 한참 늦는다
                    h.think, h.go = self.k["react"] + (m["warn"] if self.naive or self.rng.random() < self.k["slip"] * .5 else self.rng.randrange(4)), None
            for h in self.heroes:
                if now and self.t - seen >= h.think and hit(h.x, h.y, .5):
                    if h.go is None or hit(*h.go, .5):
                        safe = [p for p in self.havens if not hit(*p, .5)]
                        h.go = min(safe, key=lambda p: math.hypot(p[0] - h.x, p[1] - h.y), default=(h.x, h.y))
                    self.step(h, *h.go)
                if beat == end and hit(h.x, h.y):
                    h.hp = 0
            if beat == end:
                now = []
            self.risk(m.get("danger", (0, 0, 0, 0)))
            self.done = self.t >= m.get("limit") * rules.CLOCK - 1 and any(h.hp > 0 for h in self.heroes)
            yield

    def do_run(self):
        """앞을 지나는 것이 멀어질 때까지 기다렸다가 간다."""
        m, ends = self.m, [p for p, _ in placed(self.m["lanes"])]
        lanes = [(ends[i], ends[i + 1]) for i in range(0, len(ends), 2)]
        cars = [self.foe("foe", p, spread=0) for p, _q in lanes]
        for c in cars:
            c.tag = 1
        reach = m["touch"] / 2 + .5
        yield
        while True:
            for c, lane in zip(cars, lanes):
                self.step(c, *lane[c.tag])
                if math.hypot(c.x - lane[c.tag][0], c.y - lane[c.tag][1]) < .3:
                    c.tag = 1 - c.tag
            for h in self.heroes:
                h.think -= 1
                if h.think <= 0:             # 몇 걸음 앞에서 부딪칠지 본다
                    h.think, look = self.k["react"], self.k["react"] + 10
                    gx, gy = self.way(h, *m["exit"])
                    L = math.hypot(gx - h.x, gy - h.y) or 1
                    risky = not self.naive and self.rng.random() > self.k["slip"] and any(
                        math.hypot(h.x + (gx - h.x) / L * h.v * k - c.x - (lane[c.tag][0] - c.x) / (math.hypot(lane[c.tag][0] - c.x, lane[c.tag][1] - c.y) or 1) * c.v * k,
                                   h.y + (gy - h.y) / L * h.v * k - c.y - (lane[c.tag][1] - c.y) / (math.hypot(lane[c.tag][0] - c.x, lane[c.tag][1] - c.y) or 1) * c.v * k) < reach + .4
                        for c, lane in zip(cars, lanes) for k in range(0, look, 2))
                    close = [c for c in cars if gap(c, h) < reach + 1.6]
                    h.go = self.flee(h, close) if risky and close else None if risky else tuple(m["exit"])
                if h.go:
                    self.step(h, *h.go)
                if any(gap(c, h) < reach for c in cars):
                    h.hp = 0
            self.risk(m.get("danger", (0, 0, 0, 0)))
            self.done = any(h.hp > 0 and abs(h.x - m["exit"][0]) < 2 and abs(h.y - m["exit"][1]) < 1.6 for h in self.heroes)
            yield


def crowd(d: dict) -> list[tuple[str, int]]:
    """잴 것: 혼자, 절반, 가득 찬 인원의 보통 솜씨와 외길."""
    sizes = sorted({1, -(-d["players"] // 2), d["players"]})
    return [(skill, n) for skill in ("보통", "외길") for n in sizes]


def stock(d: dict, left: float | None = None) -> float:
    """섬에 들어갈 때 남은 목숨. 뽑는 맵은 재는 섬이 실제보다 많으니 그만큼 늘려 잡는다."""
    revive = d.get("revive")
    if not revive:
        return 0
    if not revive["lives"]:
        return 99
    full = revive["lives"] * len(d["missions"]) / rules.length(d)
    return revive["lives"] if revive.get("refill") else round(full) if left is None else left


def measure(d: dict, stats: dict, games: int, who=None) -> dict:
    """섬을 적은 차례로 games 번씩 돈다. 진 섬도 다음 섬은 이어서 재서 섬마다 확률을 낸다."""
    out = {}
    for skill, party in who or crowd(d):
        rows = [{"won": 0, "time": [], "slow": 0, "wait": []} for _ in d["missions"]]
        for g in range(games):
            tokens, rng, lives = [0] * party, random.Random(g * 7919 + party), stock(d)
            for row, m in zip(rows, d["missions"]):
                if m["kind"] in missions.UNMEASURED:
                    continue
                w = World(d, stats, m, party, skill, tokens, rng, stock(d, lives))
                won, t = w.play()
                row["won"] += won
                row["time"].append(t * rules.TICK)
                row["slow"] += not won and bool(w.heroes)
                row["wait"].append(w.wait * rules.TICK)
                tokens, lives = (w.tokens, w.lives) if won else ([0] * party, stock(d) // 2)      # 지면 절반쯤 남은 데서 이어 잰다
        out[skill, party] = [{"rate": r["won"] / games, "sec": sorted(r["time"])[len(r["time"]) // 2], "slow": r["slow"] / games,
                              "wait": sorted(r["wait"])[int((len(r["wait"]) - 1) * .9)]} if r["time"] else dict(BLIND) for r in rows]
    return out


def chance(d: dict, rows) -> float:
    """한 판을 끝까지 갈 확률. 뽑는 섬은 가운데 확률로 보고, 다시 할 횟수를 함께 센다."""
    first, pool, draw, last = rules.order(d)
    rate = [r["rate"] for r in rows]
    mean = sum(rate[n - 1] for n in pool) / len(pool) if pool else 0
    steps = [rate[n - 1] for n in first] + [mean] * draw + [rate[n - 1] for n in last]
    left = d.get("retry", {}).get("times", 0)
    now = {left: 1.0}                        # 남은 횟수 → 확률
    for p in steps:
        out = {}
        for k, v in now.items():
            for fails in range(k + 1):
                out[k - fails] = out.get(k - fails, 0) + v * (1 - p) ** fails * p
        now = out
    return sum(now.values())


def judge(d: dict, table: dict) -> tuple[list[str], list[str]]:
    """(거절할 것, 알려 줄 것). 고른 난이도와 어긋나거나 아예 못 깨는 것만 거절한다.
    인원 보정을 껐으면 가득 찬 인원만 기준에 맞춘다. 그보다 적을 때 어려운 것은 바란 대로다."""
    floor_, (low, high), lazy = LEVELS[d["difficulty"]]
    bad, tips, level, whole = [], [], d["difficulty"], {}
    endless, on = d.get("retry", {}).get("times", 0) >= 20, d.get("scaling", True)
    for (skill, party), rows in table.items():
        strict = bad if on or party == d["players"] else tips
        for m, r in zip(d["missions"], rows):
            if r.get("blind"):
                continue
            who = f"missions[{m['id']}]({m['kind']})"
            hard, slow = missions.KNOBS[m["kind"]]
            if skill == "보통":
                if r["rate"] < floor_:
                    strict.append(f"{who}: {party}명이 보통 솜씨로 {r['rate']:.0%} 깹니다. {level} 은 {floor_:.0%} 이상입니다. 고칠 칸: {hard}")
                if r["slow"] > .25 and not m.get("limit"):
                    tips.append(f"{who}: {party}명이 해도 {r['slow']:.0%} 의 판이 10분 넘게 걸립니다. 바꿀 칸: {slow}")
                elif r["slow"] > .25:
                    strict.append(f"{who}: {party}명일 때 제한 시간이 {r['slow']:.0%} 의 판에서 다 됩니다. limit 을 늘리거나 {slow} 를 낮추세요")
                if not SECONDS[0] <= r["sec"] <= SECONDS[1]:
                    tips.append(f"{who}: {party}명이 한 번 깨는 데 {r['sec']:.0f}초쯤 걸립니다. {'무엇을 하는 섬인지 알 틈이 없을 수 있습니다' if r['sec'] < SECONDS[0] else '한 곳에 오래 머뭅니다'}. 바꿀 칸: {slow}")
                if r["wait"] > 45:
                    tips.append(f"{who}: 할 일 없이 {r['wait']:.0f}초 넘게 기다리는 판이 열에 하나 있습니다. count 나 odds 를 낮추세요")
            elif r["rate"] > .8 and level != "easy":
                tips.append(f"{who}: {party}명이 서서 쏘거나 따라가기만 해도 {r['rate']:.0%} 깹니다. 요령은 '{missions.SPEC[m['kind']]['trick']}' 입니다. 요령이 필요하게 하려면 {hard}")
        p = chance(d, rows)
        if skill == "보통":
            whole[party] = p
        if skill == "보통" and not low <= p and not endless:
            worst = min(zip(rows, d["missions"]), key=lambda x: x[0]["rate"])[1]["id"]
            strict.append(f"한 판: {party}명이 보통 솜씨로 끝까지 갈 확률이 {p:.1%} 입니다. {level} 은 {low:.1%}~{high:.0%} 입니다. 가장 낮은 missions[{worst}] 부터 쉽게 하거나 retry 를 늘리거나, 바라는 난이도에 맞게 difficulty 를 바꾸세요")
        elif skill == "보통" and p > high and not endless:
            strict.append(f"한 판: {party}명이 보통 솜씨로 끝까지 갈 확률이 {p:.0%} 입니다. {level} 은 {low:.1%}~{high:.0%} 입니다. 섬을 어렵게 하거나 retry 를 줄이거나, 바라는 난이도에 맞게 difficulty 를 바꾸세요")
        elif skill == "외길" and p > lazy and not endless:
            strict.append(f"한 판: {party}명이 컨트롤 없이 서서 쏘기만 해도 {p:.1%} 는 끝까지 갑니다. {level} 은 {lazy:.1%} 까지입니다. 알림에 적힌 섬에 피하거나 준비해야 하는 것을 더하세요")
    more = min((p for n, p in whole.items() if n > 1), default=1)
    if on and whole.get(1, 0) > more + .15 and not endless:
        bad.append(f"한 판: 혼자가 여럿보다 쉽습니다({whole[1]:.0%}, 여럿일 때 낮은 쪽 {more:.0%}). 여럿일 때의 적의 수를 줄이거나, 혼자일 때의 수를 늘리세요")
    rows = table.get(("보통", -(-d["players"] // 2)))
    if rows and len(rows) >= 6 and not d.get("route"):
        front, back = [math.prod(r["rate"] for r in x) ** (1 / max(1, sum(not r.get("blind") for r in x))) for x in (rows[:len(rows) // 2], rows[len(rows) // 2:])]
        if front < back - .12:
            tips.append(f"missions 의 차례: 앞 절반(섬마다 평균 {front:.0%})이 뒤 절반({back:.0%})보다 어렵습니다. 일부러 그런 것이 아니면 차례를 바꾸세요")
    return bad, tips


def report(d: dict, table: dict) -> str:
    keys, half = list(table), -(-d["players"] // 2)
    lines = [f"섬마다 깨는 비율과 걸리는 시간 ({d['difficulty']}, 인원 보정 {'켜짐' if d.get('scaling', True) else '꺼짐'})", "  " + f"{'섬':<22}" + "  ".join(f"{b}명 {a:<6}" for a, b in keys)]
    for i, m in enumerate(d["missions"]):
        lines.append(f"  {i + 1:>2} {m['id']:<10}{m['kind']:<9} " + "  ".join("못 잼       " if table[k][i].get("blind") else f"{table[k][i]['rate']:>4.0%} {table[k][i]['sec']:>4.0f}초" for k in keys))
    lines.append("  한 판(다시 하기 포함)  " + "  ".join(f"{chance(d, table[k]):>6.1%}    " for k in keys))
    rows = table.get(("보통", half), [])
    total = sum(r["sec"] for r in rows) / max(1, len(rows)) * rules.length(d)
    return "\n".join(lines + [f"  {half}명이 한 번도 안 지면 {total / 60 + rules.length(d) * d['hold_ticks'] * rules.TICK / 60:.0f}분쯤"])
