"""숨어들기를 셈으로 돌려 본다. 만든 땅의 벽과 높이를 그대로 쓰고, 순찰과 무기는 트리거와 같은 규칙으로 움직인다.

사람 셋을 흉내 낸다. 늘 같은 자리와 늘 같은 순찰 길은 몇 판 해 보고 아는 사람으로 친다. 외워서 지나가는 것이 이 놀이이기 때문이다.
    careful  보통. 눈앞의 순찰이 어디로 갈지 알고 틈을 기다려 지나간다. 이길 만한 싸움만 한다
    skilled  잘함. 안 보이는 순찰이 지금 어디쯤인지도 세고, 더 자주 보고 더 멀리 내다본다
    rush     막무가내. 아무것도 모르고 곧장 달린다
기준은 설계가 고른 난이도(form.LEVELS)다. 혼자, 절반, 가득 찬 인원(form.sizes)에서 모두 맞아야 한다.
갈림길에서는 안 가 본 쪽을 먼저 고른다. 기술(skills)과 미끼(lures)는 안 쓴다. 게임이 아니라 어림이므로 숫자는 견주는 데만 쓴다.
"""
from __future__ import annotations

import heapq
import math
import random

import form
from form import LEVELS, by
from rules import pick

DT, LIMIT = .25, 2400                      # 한 걸음의 초, 이보다 길면 못 끝낸 것으로 센다
REACH = .6                                 # 거리는 몸의 가장자리끼리 잰다. 가운데끼리는 이만큼 더 멀다
NEAR = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
EYES = {"careful": (1.0, 7, 14, .35), "skilled": (.5, 10, 25, .45)}      # 다시 보는 간격, 내다보는 타일, 참는 초, 먼저 싸움을 걸 만한 손해


class Field:
    """구역 하나의 땅. 거리표를 한 번만 만들어 모든 판이 함께 쓴다."""

    def __init__(self, land, P, i):
        a = P.areas[i]
        self.land, self.gate, room = land, set(), (*a["at"], *a["size"])
        leaf = {(x, y) for *_r, (bx, by_, bw, bh) in P.leaves for x in range(int(bx), int(bx + bw)) for y in range(int(by_), int(by_ + bh))}      # 문턱은 어느 구역의 땅도 아니다
        if "gate" in a:
            x, y = P.at(i, a["gate"][:2])
            self.gate = {(int(x) + p, int(y) + q) for p in range(int(a["gate"][2])) for q in range(int(a["gate"][3]))}
        self.pools = [land.pool(*tile(P.at(i, a["in"])), leaf, room), land.pool(*tile(P.at(i, a["in"])), leaf | self.gate, room)]
        self.pools.append(land.pool(*tile(P.at(i, a["launch"])), leaf, room) if "launch" in a else set())        # 미사일 길. 요원은 못 들어간다
        self.maps = {}

    def near(self, p, shut=False):
        """걸을 수 있는 가장 가까운 칸."""
        pool = self.pools[shut]
        t = tile(p)
        return t if t in pool else min(pool, key=lambda q: (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2)

    def dist(self, goal, shut=False):
        key = (goal, shut)
        if key not in self.maps:
            pool, out, now = self.pools[shut], {goal: 0}, [goal]
            while now:
                new = []
                for x, y in now:
                    for a, b in NEAR[:4]:
                        q = (x + a, y + b)
                        if q in pool and q not in out:
                            out[q] = out[x, y] + 1
                            new.append(q)
                now = new
            self.maps[key] = out
        return self.maps[key]

    def step(self, at, goal, shut=False):
        """goal 로 가는 다음 칸. 대각선은 모서리를 안 스칠 때만."""
        d, pool = self.dist(goal, shut), self.pools[shut]
        best, low = at, d.get(at, 1e9)
        for a, b in NEAR:
            q = (at[0] + a, at[1] + b)
            v = d.get(q, 1e9) + (.4 if a and b else 0)
            if v < low and (not (a and b) or (at[0] + a, at[1]) in pool and (at[0], at[1] + b) in pool):
                best, low = q, v
        return best


def tile(p):
    return int(p[0] + .5), int(p[1] + .5)


def far(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


class Body:
    def __init__(self, unit, at, hp=None):
        self.unit, self.at, self.hp = unit, (float(at[0]), float(at[1])), hp or unit.hp
        self.wait, self.aim, self.look, self.home, self.dest, self.way = 0.0, None, 0.0, None, None, (0, 0)

    def go(self, F, goal, shut=False):
        left = self.unit.speed * DT
        start = self.at
        if self.unit.flies:
            d = far(self.at, goal)
            k = min(1, left / d) if d else 1
            self.at = (self.at[0] + (goal[0] - self.at[0]) * k, self.at[1] + (goal[1] - self.at[1]) * k)
        else:
            goal = F.near(goal, shut)
            for _ in range(8):
                here = F.near(self.at, shut)
                to = goal if here == goal else F.step(here, goal, shut)
                d = far(self.at, to)
                if d <= left:
                    self.at, left = (float(to[0]), float(to[1])), left - d
                    if to == goal or left <= 0 or to == here:
                        break
                else:
                    self.at = (self.at[0] + (to[0] - self.at[0]) * left / d, self.at[1] + (to[1] - self.at[1]) * left / d)
                    break
        self.way = (self.at[0] - start[0], self.at[1] - start[1])

    def shoot(self, foe):
        """사거리 안이고 준비됐으면 쏜다."""
        u = self.unit
        d, reach = far(self.at, foe.at), u.up if foe.unit.flies else u.range
        if self.wait > 0 or not u.damage or not reach and foe.unit.flies or d > reach + REACH or u.inner and d < u.inner + REACH:
            return False
        self.wait += u.gap
        foe.hp -= u.bite(foe.unit)
        foe.hurt = self
        if u.dies:                                       # 때리면 제 몸도 터진다
            self.hp = 0
        return True


class Agent(Body):
    def __init__(self, unit, at, how, lives):
        super().__init__(unit, at)
        self.how, self.lives, self.area, self.no, self.down, self.out = how, lives, 0, 0, 0.0, False
        self.been, self.aboard, self.shots, self.healed = {0}, 0.0, set(), -9.0
        self.fresh()

    def fresh(self):
        self.checked, self.eaten, self.patience, self.plan, self.think, self.hide, self.known, self.watched, self.exit = set(), set(), 0.0, None, 0.0, None, {}, 0.0, None


class Room:
    """누가 들어선 구역 하나. 적과 할 일의 상태."""

    def __init__(self, G, i):
        P, a, rng = G.P, G.P.areas[i], G.rng
        self.G, self.i, self.a, self.F, self.kind = G, i, a, G.W[i], a["kind"]
        self.done, self.slain, self.shut, self.foes, self.pal, self.met, self.loose = P.free(i), False, "gate" in a, [], None, False, False
        self.alert, self.squad, self.noise = 0.0, [], None
        self.loot = rng.randrange(len(a["loot"]["spots"])) if "loot" in a else None
        self.eyes = [(P.at(i, e["box"][:2]) + tuple(e["box"][2:]), e) for e in a.get("eyes", [])]
        self.item = rng.randrange(len(a["pickup"]["spots"])) if "pickup" in a else None
        self.cell = rng.randrange(len(a["cells"])) if "cells" in a else None
        drawn = a.get("field", {}).get("draw")
        self.safe = [rng.randrange(a["field"]["columns"]) for _ in range(a["field"]["rows"])] if drawn else [c - 1 for c in a["field"]["safe"]] if "field" in a else []
        self.missile, self.fly, self.boss, self.fakes, self.t = None, 0.0, None, [], 0.0
        seed, self.rolls = rng.randrange(4), {}
        for p, (at, unit, nodes, count, pace, line) in enumerate(P.patrols):
            if at != i:
                continue
            boss, late = unit is P.boss.get(i), 0.0 if line else rng.uniform(0, pace)
            for _ in range(by(count, G.people)):
                k = 0 if line else seed % len(nodes) if boss else (seed + p) % len(nodes)
                b = Body(unit, nodes[k])
                b.nodes, b.node, b.pace, b.beat, b.line = nodes, k, pace, late, line
                b.group, b.turn = p, 0                    # 같은 순찰의 여럿은 명령도 주사위도 함께 받는다
                b.lane = tile(nodes[k]) in self.F.pools[2]
                self.foes.append(b)
                if boss:
                    self.boss = b
                    if i in P.fake:
                        for j in range(len(nodes)):
                            if j != k:
                                f = Body(P.fake[i], nodes[j])
                                f.nodes, f.node, f.pace, f.beat, f.line = [nodes[j]], 0, 99, 0, False
                                self.fakes.append(f)
                                self.foes.append(f)
        if i in P.boss:
            if not self.boss:
                spots = a["boss"]["spots"]
                self.boss = Body(P.boss[i], P.at(i, spots[seed % len(spots) if P.drawn(i) else 0]))
                self.boss.nodes, self.boss.node, self.boss.pace, self.boss.beat = [self.boss.at], 0, 99, 0
                self.foes.append(self.boss)
        self.guide = [P.banks(i)[0], 0, 0.0, 1] if drawn else None       # 자리, 다음 줄, 쉰 시간, 방향
        for _ in range(rng.randrange(160)):              # 적은 처음부터 돌고 있다. 들어선 때에 어디쯤인지는 그때마다 다르다
            for f in self.foes:
                self.stroll(f)
        self.memo, self.clock = {}, 0                    # 차례대로 도는 순찰이 앞으로 있을 자리

    def stroll(self, f):
        """쫓지 않을 때의 걸음. 자리에 닿아 있을 때 박자가 오면 다음 자리로 간다."""
        f.beat += DT
        f.way = (0, 0)
        if far(f.at, f.nodes[f.node]) > 1:
            f.go(self.F, f.nodes[f.node], self.way(f))
        elif f.beat >= f.pace and len(f.nodes) > 1:
            if getattr(f, "line", False):
                f.node = (f.node + 1) % len(f.nodes)
            else:
                f.turn = getattr(f, "turn", 0) + 1
                f.node = pick(f.node, self.rolls.setdefault((getattr(f, "group", f), f.turn), self.G.rng.randrange(4)), len(f.nodes))
        if f.beat >= f.pace:
            f.beat = 0

    def ahead(self, f):
        """이 순찰이 앞으로 10초 동안 1초마다 있을 자리. 외운 사람이 안다."""
        if f not in self.memo or self.memo[f][0] != self.clock:
            ghost = Body(f.unit, f.at)
            ghost.nodes, ghost.node, ghost.pace, ghost.beat, ghost.line, ghost.lane = f.nodes, f.node, f.pace, f.beat, True, getattr(f, "lane", False)
            out = [f.at]
            for k in range(round(10 / DT)):
                self.stroll(ghost)
                if (k + 1) % round(1 / DT) == 0:
                    out.append(ghost.at)
            self.memo[f] = (self.clock, out)
        return self.memo[f][1]

    def den(self):
        a = self.a
        return self.G.P.at(self.i, a["out"] if self.G.P.den(self.i).startswith("out") else a["in"])

    def way(self, b):
        """이 몸이 다니는 땅. 0 문이 열린 뒤, 1 잠긴 동안, 2 미사일 길."""
        return 2 if getattr(b, "lane", False) else int(self.shut)

    def finds(self, f, q):
        """적 f 에게 사람 쪽 q 가 보이는가. 늘 숨은 유닛은 사람의 시야를 함께 볼 때만 보인다."""
        return self.G.P.bare or not q.unit.cloaked and self.sees(f, q.at)

    def sees(self, b, p):
        return b.unit.flies or self.F.land.sees(tile(b.at), tile(p))

    def lit(self, soon=0.0):
        """지금(soon 초 안에) 켜져 있는 감시 드론의 상자."""
        out = []
        for box, e in self.eyes:
            turn = self.t % (e["on"] + e["off"])
            if turn < e["on"] or turn + soon > e["on"] + e["off"]:
                out.append((box, e))
        return out

    def ring(self, at):
        """경보. 이미 울리고 있으면 자리와 시간만 새로 잡는다."""
        G, al = self.G, self.G.P.d.get("alarm")
        if self.i not in G.P.loud:
            return
        self.noise = at
        if self.alert <= 0:
            G.rings += 1
            n = by(G.P.squad, G.people)
            for _ in range(n):
                f = Body(G.P.backup, self.den())
                f.squad, f.nodes, f.node, f.pace, f.beat = True, [f.at], 0, 99, 0
                self.foes.append(f)
        self.alert = al["last"]

    def alarms(self, team):
        """들킴을 게임과 같은 방법으로 잰다: 거리, 드론."""
        G, al = self.G, self.G.P.d.get("alarm", {})
        for a in team:
            if a.hp <= 0:
                continue
            for (x, y, w, h), e in self.lit():
                if x <= a.at[0] + .5 <= x + w and y <= a.at[1] + .5 <= y + h:
                    if e["does"] == "죽음":
                        a.hp = 0
                    else:
                        self.ring(a.at)
            if self.i in G.P.loud and al.get("near") and any(max(abs(f.at[0] - a.at[0]), abs(f.at[1] - a.at[1])) <= al["near"] + 1 for f in self.foes):
                self.ring(a.at)
        if self.alert > 0:
            self.alert = max(0, self.alert - DT)

    def run(self, team):
        """적 쪽 한 걸음."""
        self.t += DT
        self.clock += 1
        self.alarms(team)
        rage = self.a.get("boss", {}).get("rage")
        if rage and not self.slain and self.t >= rage["after"] and self.boss.pace != rage["pace"]:
            self.boss.pace = rage["pace"]
            self.release(self.den(), by(self.G.P.call[self.i], self.G.people))
        G, rng = self.G, self.G.rng
        prey = [b for b in team if b.hp > 0] + [b for b in (self.pal, self.missile) if b and b.hp > 0]
        shown = [q for q in prey if any(far(f.at, q.at) <= f.unit.sight and self.finds(f, q) for f in self.foes)]
        for f in self.foes:
            f.wait = max(0, f.wait - DT)
            f.look -= DT
            if f.aim and (f.aim not in shown or f.aim.hp <= 0):
                f.aim = None
            if not f.aim and getattr(f, "hurt", None) in shown:
                f.aim, f.hurt = f.hurt, None                # 맞은 순간에만 돌아본다
            if not f.aim and f.look <= 0:
                f.look = .63
                near = [q for q in shown if far(f.at, q.at) <= f.unit.notice + REACH and not (f.unit.inner and far(f.at, q.at) < f.unit.inner + REACH)]
                if near:
                    f.aim = min(near, key=lambda q: far(f.at, q.at))
                    if f.aim in team:
                        G.noticed[self.i] = G.noticed.get(self.i, 0) + 1
            if f.aim:
                if not f.shoot(f.aim) and f.unit.speed and far(f.at, f.aim.at) > f.unit.range + REACH * .8:
                    f.go(self.F, f.aim.at, self.way(f))
                continue
            if getattr(f, "dog", False):
                to = self.pal.at if self.pal else self.G.P.at(self.i, self.a["dogs"]["at"]) if "at" in self.a.get("dogs", {}) else None
                if to and far(f.at, to) > 1:
                    f.go(self.F, to, self.way(f))
                continue
            f.way = (0, 0)
            if getattr(f, "squad", False):                  # 증원. 소리 난 곳으로 가고, 꺼지면 승강기로 돌아가 사라진다
                home = f.nodes[0]
                if self.alert > 0 or far(f.at, home) > 1.2:
                    f.go(self.F, self.noise if self.alert > 0 else home, self.way(f))
                else:
                    f.hp = -1
                continue
            self.stroll(f)
        dead = [f for f in self.foes if f.hp <= 0]
        if self.G.P.d.get("alarm", {}).get("kill") and any(hasattr(f, "line") and f is not self.boss for f in dead):
            self.ring(next(f.at for f in dead if hasattr(f, "line")))
        self.foes = [f for f in self.foes if f.hp > 0]
        for f in dead:
            if f in self.fakes and self.boss.hp > 0:
                punish = self.a["boss"].get("punish")
                if punish == "개":
                    self.release(G.P.at(self.i, rng.choice(self.a["boss"]["spots"])), by(G.P.punish, G.people))
                elif punish == "경보":
                    self.ring(f.at)
        if self.boss and self.boss.hp <= 0 and not self.slain:
            self.done = self.slain = True
            self.foes = [f for f in self.foes if f not in self.fakes]
        if "at" in self.a.get("dogs", {}) and not self.loose and any(abs(a.at[0] - x) <= 3 and abs(a.at[1] - y) <= 2.5 for a in team if a.hp > 0 for x, y in [G.P.at(self.i, self.a["dogs"]["at"])]):
            self.loose = True
            for p in self.a["dogs"]["from"]:
                self.release(G.P.at(self.i, p), by(G.P.pack[self.i], G.people))
        if self.met and not self.loose:
            self.loose = True
            if "dogs" in self.a:
                self.release(G.P.at(self.i, rng.choice(self.a["dogs"]["from"])), by(G.P.pack[self.i], G.people))
            if self.a.get("wake"):
                self.ring(self.pal.at if self.pal else self.G.P.at(self.i, self.a["in"]))
        if self.pal and self.pal.hp <= 0:
            self.pal, self.done = None, True
            G.lost += 1
        if self.missile and self.missile.hp <= 0:
            self.missile = None
        self.fly = max(0, self.fly - DT)
        if self.guide:
            self.walk()

    def release(self, at, n):
        for _ in range(n):
            f = Body(self.G.P.dog, at)
            f.dog, f.nodes, f.node, f.pace, f.beat = True, [at], 0, 99, 0
            self.foes.append(f)

    def walk(self):
        """정비병이 안전한 칸을 밟고 오간다."""
        P, (at, k, rest, way) = self.G.P, self.guide
        stops, n = [P.banks(self.i)[0], P.lane(self.i, 0, self.safe[0])], len(self.safe)
        for r, c in enumerate(self.safe):
            stops += [P.step(self.i, r, c), P.lane(self.i, r + 1, c)] + ([P.lane(self.i, r + 1, self.safe[r + 1])] if r + 1 < n else [])
        stops.append(P.banks(self.i)[1])
        if k in (0, len(stops) - 1) and far(at, stops[k]) < .3 and rest < 4:
            self.guide[2] += DT
            return
        if far(at, stops[k]) < .3:
            if k in (0, len(stops) - 1):
                way, rest = (1 if k == 0 else -1), 0.0
            k += way
        d, go = far(at, stops[k]), P.guide.speed * DT
        q = min(1, go / d) if d else 1
        self.guide = [(at[0] + (stops[k][0] - at[0]) * q, at[1] + (stops[k][1] - at[1]) * q), k, rest, way]


class Game:
    def __init__(self, P, W, how, people, rng, only=None):
        """only 를 주면 그 구역에서 재투입 없이 시작해 승강기를 타는 데서 끝난다."""
        self.only = only
        self.P, self.W, self.rng, self.people, self.how = P, W, rng, people, how
        self.opened = set()
        self.rooms, self.t, self.saved, self.lost, self.end, self.rings, self.bomb = {}, 0.0, 0, 0, None, 0, None
        self.noticed, self.marks = {}, {0: 0.0}
        self.room = sum(a["kind"] == "hostage" for a in P.areas) - P.d.get("need", 0)
        start = P.at(0, P.areas[0]["in"])
        self.team = [Agent(P.forms[0], (start[0] + k % 3 - 1, start[1] + k // 3), how, P.d["lives"]) for k in range(people)]
        if only is not None:
            for a in self.team:
                fit = [f for f in P.enters[only] if any(max(f, P.gives.get(only, f)) >= x["form"] for x in P.exits(only))]          # 문을 열 수 있는 몸으로 잰다
                a.area, a.no, a.lives = only, min(fit or P.enters[only]), 0
                a.unit = P.forms[a.no]
                a.hp, a.at = a.unit.hp, tuple(map(float, P.at(only, P.areas[only]["in"])))
            self.marks, self.room, self.opened = {only: 0.0}, 0, {name for _i, j, name, _box in P.leaves if j == only}
        for k, a in enumerate(self.team):
            a.down = k * .7                              # 한 덩이로 움직이지 않게 조금씩 늦게 나선다

    def open(self):
        stay, away = self.P.d["lift"]
        return not away or self.t % (stay + away) < stay

    def play(self):
        while self.end is None:
            self.t += DT
            here = {}
            for a in self.team:
                if a.out:
                    continue
                if a.down > 0:
                    a.down -= DT
                    if a.down <= 0 and a.hp <= 0:
                        a.unit = self.P.forms[a.no]
                        a.hp, a.at, a.aim, a.wait = a.unit.hp, tuple(map(float, self.P.at(a.area, self.P.areas[a.area]["in"]))), None, 0
                        a.patience, a.hide, a.plan = 0.0, None, None
                    if a.down > 0:
                        continue
                here.setdefault(a.area, []).append(a)
            for i in here:
                if i not in self.rooms:
                    self.rooms[i] = Room(self, i)
                    if "escape" in self.P.d and self.P.no[self.P.d["escape"]["from"]] == i and self.only is None:
                        self.bomb = self.t + self.P.d["escape"]["clock"] * .67
            for i, R in self.rooms.items():
                if i in here or R.loose or R.alert > 0:
                    R.run(here.get(i, []))
            for i, crew in here.items():
                for a in crew:
                    if a.hp > 0:
                        act(self, self.rooms[i], a)
            for a in self.team:
                if a.hp <= 0 and a.down <= 0 and not a.out:
                    self.die(a)
            if self.end is None and self.P.d["win"] == "모두" and any(a.aboard > self.t for a in self.team) and all(a.out or a.aboard > self.t for a in self.team):
                self.end = "win"
            if self.end:
                break
            if self.lost > self.room:
                self.end = "인질"
            elif self.P.d.get("alarm", {}).get("limit") and self.rings >= self.P.d["alarm"]["limit"] and self.only is None:
                self.end = "경보"
            elif self.bomb is not None and self.t > self.bomb:
                self.end = "제한 시간"
            elif all(a.out for a in self.team):
                self.end = "전멸"
            elif any(all(self.spent(i) for i in w) for w in (self.P.wrecks if self.only is None else [{self.only}])):
                self.end = "미사일"
            elif self.t > (LIMIT if self.only is None else 240):
                self.end = "시간"
        return {"win": self.end == "win", "why": self.end, "time": self.t, "area": max(a.area for a in self.team), "noticed": self.noticed, "marks": self.marks,
                "deaths": self.fallen, "rings": self.rings, "lives": sum(a.lives for a in self.team)}

    fallen = ()

    def spent(self, i):
        """남은 사람이 모두 이 구역의 미사일을 쓰고도 문을 못 열었다."""
        R = self.rooms.get(i)
        return bool(R) and R.kind == "missile" and "again" not in self.P.d and not R.done and not R.missile and all(a.out or i in a.shots for a in self.team)

    def die(self, a):
        self.fallen = (*self.fallen, a.area)
        a.hurt = None
        if self.P.d.get("alarm", {}).get("fall"):
            self.rooms[a.area].ring(a.at)
        if a.lives:
            a.lives, a.down = a.lives - 1, float(self.P.d.get("respawn", 4))
        else:
            a.out = True

    def ready(self, i, a, x, sure=False):
        """이 승강기가 열리는가. sure 면 이 구역의 할 일은 마칠 것으로 친다."""
        if x["name"] in self.opened:
            return True
        if x.get("back"):
            return False
        done = lambda k: k in self.rooms and self.rooms[k].done or self.P.free(k) or sure and k == i and ("again" in self.P.d or k not in a.shots)
        if not all(done(k) for k in x["need"]) or a.no < x["form"] and not (sure and self.P.gives.get(i, 0) >= x["form"]):
            return False
        if x["to"] is None and self.only is None and self.saved + (sure and self.P.areas[i]["kind"] == "hostage" and not self.rooms[i].done) < self.P.d.get("need", 0):
            return False
        return sure or not (self.P.d.get("alarm", {}).get("lock") and self.rooms[i].alert > 0)

    def ways(self, i):
        """나가는 곳과, 남이 열어 둔 문으로 되돌아가는 길."""
        back = [{"name": name, "at": self.W[i].near((x + w / 2 - .5, y + h / 2 - .5)), "to": k, "need": [], "form": 0, "door": (x, y, w, h), "back": True} for k, j, name, (x, y, w, h) in self.P.leaves if j == i]
        return [*self.P.exits(i), *back]

    def choose(self, a):
        """나갈 승강기. 열리는 문들을 따라가 가장 가까운 안 가 본 구역이나 끝 쪽을 고른다. 비기면 아무거나."""
        i, best = a.area, []
        ways = [x for x in self.ways(i) if self.ready(i, a, x, True)]
        if self.only is not None or len(ways) < 2:
            return ways[0] if ways else self.ways(i)[0]
        for x in ways:
            seen, now, n = {i}, [x["to"]], 0
            while now:
                if any(j is None or j not in a.been for j in now):
                    best.append((n, self.rng.random(), x))
                    break
                seen |= set(now)
                now, n = [y["to"] for j in now for y in self.ways(j) if self.ready(j, a, y, j not in self.rooms or not self.rooms[j].done) and y["to"] not in seen], n + 1
        return min(best, key=lambda r: r[:2])[2] if best else self.rng.choice(ways)

    def gate(self, a):
        """이 사람이 가려는 승강기의 자리."""
        if a.exit is None:
            a.exit = self.choose(a)
        return a.exit["at"] if a.exit.get("back") else self.P.at(a.area, a.exit["at"])

    def ride(self, a, R):
        """승강기에 섰다."""
        x = a.exit
        if x is None or not x["door"] and not self.open() or not self.ready(R.i, a, x):
            return
        if self.only is not None or x["to"] is None:
            if self.only is None and self.P.d["win"] == "모두":
                a.aboard = self.t + 2
                return
            self.end = "win"
            return
        old, a.area = a.area, x["to"]
        if x["door"]:
            self.opened.add(x["name"])
        a.been.add(a.area)
        self.marks.setdefault(a.area, self.t)
        if x["door"]:
            bx, by_, bw, bh = x["door"]
            a.at = tuple(map(float, self.W[a.area].near((bx + bw / 2 - .5, by_ + bh / 2 - .5))))
        else:
            a.at = tuple(map(float, self.P.at(a.area, self.P.areas[a.area]["in"])))
            a.at = (a.at[0] + self.rng.randrange(-1, 2), a.at[1])
        a.fresh()
        a.aim = a.hurt = None
        if a.area in self.P.strip and a.no > self.P.strip[a.area]:
            a.no = self.P.strip[a.area]
            a.unit = self.P.forms[a.no]
            a.hp = a.unit.hp


# -- 사람 --

def act(G, R, a):
    P, F, i, spec = G.P, R.F, R.i, R.a
    a.wait = max(0, a.wait - DT)
    eyes = EYES.get(a.how)
    seen = [f for f in R.foes if far(a.at, f.at) <= max(7, a.unit.sight) and R.sees(a, f.at)]
    hunters = [f for f in R.foes if f.aim is a or f.aim is R.pal and R.pal]
    goal, exact = want(G, R, a)
    if goal == "missile":
        return
    # 치료약, 줍기, 만나기, 지뢰
    for k, p in enumerate(spec.get("food", [])):
        if k not in a.eaten and far(a.at, P.at(i, p)) < 1.3 and (a.hp < a.unit.hp * .6 or not eyes):
            if P.d.get("food_once"):
                a.eaten.add(k)
            a.hp = a.unit.hp
    # 싸움
    can = a.unit.damage and [f for f in seen if not f.unit.flies or a.unit.up]
    target = None
    if can:
        rate = lambda u, v: u.bite(v) / u.gap
        real = [f for f in can if not (f in R.fakes and (a.how != "rush"))]
        if real:
            target = min(real, key=lambda f: far(a.at, f.at) + (0 if f is not R.boss else 1.5))
            hp, loss = a.hp, 0.0
            pack = [f for f in seen if f.unit.damage and (f in hunters or far(f.at, target.at) < 4 or far(f.at, a.at) <= f.unit.notice + 1)]
            pals = 1 + sum(far(b.at, a.at) < 6 and b.hp > 0 for b in G.team if b is not a and b.area == a.area)
            clock = 0.0
            for f in sorted(pack, key=lambda f: f.hp):
                if f is R.boss:                             # 보스는 피할 수 없다. 곁에 있는 것들만 따진다
                    continue
                clock += f.hp / max(.1, rate(a.unit, f.unit)) / pals
                loss += clock * rate(f.unit, a.unit) / pals
            brave = eyes and loss < hp * (.95 if hunters else eyes[3])
            if not eyes:
                brave = bool(hunters) and a.how == "rush"
            if target is R.boss and (not eyes or loss < hp * .4 or target.aim is a):
                brave = True
            if not brave:
                target = None
    if eyes and a.hp < a.unit.hp * .45 and not (target and target.hp < a.unit.damage * 3):
        meal = [k for k in range(len(spec.get("food", []))) if k not in a.eaten]
        if meal:
            goal, target = P.at(i, spec["food"][min(meal, key=lambda k: far(a.at, P.at(i, spec["food"][k])))]), None
    if target:
        fight(G, R, a, target, goal, eyes)
    else:
        if a.unit.damage:                                  # 달리면서는 못 쏜다. 목적지에 서 있으면 저절로 쏜다
            pass
        if eyes:
            sneak(G, R, a, goal, seen, hunters, eyes)
        else:
            a.go(F, goal, R.shut)
    touch(G, R, a)


def want(G, R, a):
    """지금 갈 곳. 둘째 값은 정확히 서야 하는지."""
    P, i, spec = G.P, R.i, R.a
    if R.kind == "missile" and not R.done:
        panel = P.at(i, spec["panel"])
        if R.missile and R.missile.pilot is a:
            m = R.missile
            goal = P.at(i, spec["target"])
            if a.how in EYES and any(f.aim is a for f in R.foes) and a.hp < a.unit.hp * .6:
                return (panel, True)                       # 맞고 있으면 조종을 놓는다
            steer(G, R, m, goal, a.how)
            if far(m.at, goal) < 1.4:
                R.done, R.shut, R.missile = True, False, None
                a.plan = a.exit = None
            return ("missile", True)
        once = "again" not in P.d
        if once and i in a.shots and G.only is None and not any(i in w and w <= a.shots for w in P.wrecks):          # 제 몫을 썼다. 다른 길로 돌아간다
            if a.exit is None or not G.ready(i, a, a.exit, True):
                a.exit = a.plan = None
            return (G.gate(a), True)
        if once and i in a.shots:                          # 다른 길이 없으면 들어온 자리로 물러나 동료를 기다린다
            return (P.at(i, spec["in"]), True)
        if far(a.at, panel) < 1.2 and not R.missile and (once or R.fly <= 0):
            a.shots.add(i)
            R.missile = Body(P.missile, P.at(i, spec["launch"]))
            R.missile.pilot, R.missile.hold, R.missile.lane, R.fly = a, 0.0, True, 6.0
        return (panel, True)
    if R.kind == "mines":
        f, bank = spec["field"], P.banks(i)
        y = a.at[1]
        down = G.gate(a)[1] > P.at(i, spec["in"])[1]
        rows = list(range(f["rows"])) if down else list(range(f["rows"]))[::-1]
        ahead = [r for r in rows if (P.step(i, r, 0)[1] - y) * (1 if down else -1) > .4]
        for r in rows:                                     # 정비병이 줄을 밟는 것을 본다
            if R.guide and far(R.guide[0], P.step(i, r, R.safe[r])) < 1 and far(a.at, R.guide[0]) <= a.unit.sight and R.F.land.sees(tile(a.at), tile(R.guide[0])):
                a.known[r] = R.safe[r]
        if not R.guide and a.how in EYES:                  # 늘 같은 자리라 몇 번 죽어 본 사람은 안다
            a.known = dict(enumerate(R.safe))
        elif ahead:
            r = ahead[0]
            if a.how == "rush" and r not in a.known:
                a.known[r] = G.rng.randrange(f["columns"])
            strip = 2 if down else -2
            if r in a.known:
                x, sy = P.step(i, r, a.known[r])
                if abs(a.at[0] - x) > .8 and abs(a.at[1] - sy) > 1.2:
                    return ((x, sy - strip), True)          # 줄 앞에서 칸을 맞춘다
                return ((x, sy + strip * .75), True)
            return ((bank[0][0], P.step(i, r, 0)[1] - strip), True)        # 가운데 서야 양쪽 끝 칸이 다 보인다
    if i in P.gives and a.no < P.gives[i]:
        return hunt(G, R, a, [P.at(i, p) for p in spec["pickup"]["spots"]], R.item)
    if R.kind == "steal" and not R.done:
        return hunt(G, R, a, [P.at(i, p) for p in spec["loot"]["spots"]], R.loot)
    if R.kind == "hostage" and not R.done:
        if not R.met:
            return hunt(G, R, a, [P.at(i, p) for p in spec["cells"]], R.cell)
        return (G.gate(a), True)
    if R.kind == "boss" and not R.done:
        return (lair(G, R, a), False)
    return (G.gate(a), True)


def hunt(G, R, a, spots, real):
    for k, p in enumerate(spots):
        if far(a.at, p) <= 6 and R.F.land.sees(tile(a.at), tile(p)):
            a.checked.add(k)
    if real in a.checked:
        return (spots[real], True)
    left = [k for k in range(len(spots)) if k not in a.checked] or [real]
    d = R.F.dist(R.F.near(a.at, R.shut), R.shut)
    return (spots[min(left, key=lambda k: d.get(R.F.near(spots[k], R.shut), 999))], True)


def lair(G, R, a):
    """보스마다의 요령."""
    b, style = R.boss, R.a["boss"]["style"]
    if a.how not in EYES:
        return b.at
    if style == "fake" and getattr(b, "line", False) is False:
        a.watched += DT
        if a.watched < 7 and far(a.at, b.at) > 5:
            return min((P for P in b.nodes), key=lambda p: far(a.at, p)) if far(a.at, b.at) > 9 else a.at
    return b.at


def fight(G, R, a, foe, goal, eyes):
    reach = a.unit.up if foe.unit.flies else a.unit.range
    d = far(a.at, foe.at)
    style = R.a.get("boss", {}).get("style") if foe is R.boss else None
    if style == "tank" and eyes:                           # 바짝 붙는다
        if d > foe.unit.inner - .2:
            cover(R, a, foe)
        a.shoot(foe)
        return
    if style == "sniper" and eyes and a.shoot(foe):
        return
    if style == "sniper" and eyes and foe.aim is a and d > 4:   # 쏘고 나면 벽 뒤로 빠졌다가 다시 내다본다
        here = R.F.near(a.at, R.shut)
        near = R.F.dist(here, R.shut)
        spots = [q for q, n in near.items() if n < 9 and not R.F.land.sees(tile(foe.at), q)]
        if spots:
            a.go(R.F, min(spots, key=lambda q: near[q]), R.shut)
            return
    if eyes and foe.unit.range + REACH < reach and far(a.at, foe.at) < foe.unit.range + 1 and foe.aim is not a and a.wait > .2:
        back_off(R, a, foe)                                 # 더 긴 총이면 사거리 끝을 지킨다
        return
    if d > reach + REACH * .8:
        a.go(R.F, foe.at, R.shut)
    a.shoot(foe)


def cover(R, a, foe):
    """안 보이는 칸을 골라 다가간다."""
    F, goal = R.F, R.F.near(foe.at, R.shut)
    if not a.plan or a.think <= 0:
        a.plan, a.think = route(R, a, goal, lambda q: 4 if F.land.sees(tile(foe.at), q) and far(q, foe.at) > foe.unit.inner else 0), 1.0
    a.think -= DT
    follow(R, a, goal)


def back_off(R, a, foe):
    way = R.way(a)
    here = R.F.near(a.at, way)
    best = max([(here[0] + x, here[1] + y) for x, y in NEAR if (here[0] + x, here[1] + y) in R.F.pools[way]] or [here], key=lambda q: far(q, foe.at))
    a.go(R.F, best, way)


def follow(R, a, goal):
    if a.plan:
        here = R.F.near(a.at, R.shut)
        while a.plan and (a.plan[0] == here or far(a.plan[0], a.at) < .6):
            a.plan.pop(0)
    a.go(R.F, a.plan[0] if a.plan else goal, R.shut)


def route(R, a, goal, risk, way=None, timed=False):
    """위험한 칸을 비싸게 쳐서 고른 길. timed 면 몇 걸음째에 밟는지까지 따진다."""
    way = R.shut if way is None else way
    F, start = R.F, R.F.near(a.at, way)
    pool, left = F.pools[way], F.dist(goal, way)
    cost, prev, heap, steps = {start: 0}, {}, [(left.get(start, 0), start)], {start: 0}
    while heap:
        _, at = heapq.heappop(heap)
        if at == goal:
            break
        for x, y in NEAR[:4]:
            q = (at[0] + x, at[1] + y)
            if q in pool:
                c = cost[at] + 1 + (risk(q, steps[at] + 1) if timed else risk(q))
                if c < cost.get(q, 1e9):
                    cost[q], prev[q], steps[q] = c, at, steps[at] + 1
                    heapq.heappush(heap, (c + left.get(q, 99), q))
    out, at = [], goal
    while at in prev:
        out.append(at)
        at = prev[at]
    return out[::-1]


def banned(G, R, a):
    """지뢰가 있을지 모르는 칸. 본 줄은 안전한 칸만 빼고 막는다."""
    if R.kind != "mines":
        return set()
    out, f = set(), R.a["field"]
    for r in range(f["rows"]):
        for c in range(f["columns"]):
            if a.known.get(r) != c:
                x, y, w, h = G.P.cell(R.i, r, c)
                out |= {(p, q) for p in range(int(x), int(x + w)) for q in range(int(y), int(y + h))}
    return out


def sneak(G, R, a, goal, seen, hunters, eyes):
    """보이는 순찰의 눈을 피해 간다. 막혔으면 안 보이는 데서 기다린다."""
    F, land, ban = R.F, R.F.land, banned(G, R, a)
    goal = F.near(goal, R.shut)
    foes = [f for f in (R.foes if a.how == "skilled" else seen) if f.unit.damage and (f in seen or getattr(f, "line", False) and len(f.nodes) > 1 and not f.aim)]
    lit, near = R.lit(2.0), G.P.d.get("alarm", {}).get("near", 0) + 1.6 if R.i in G.P.loud and "near" in G.P.d["alarm"] else 0
    burn = lambda q: any(x - .8 <= q[0] + .5 <= x + w + .8 and y - .8 <= q[1] + .5 <= y + h + .8 for (x, y, w, h), _e in lit)
    if lit and not hunters and not foes and any(burn(q) for q in [F.near(a.at, R.shut), *route(R, a, goal, lambda q: 500 if q in ban else 6 if burn(q) else 0)[:5]]):
        here = F.near(a.at, R.shut)                         # 드론이 꺼지기를 기다린다. 밑에 서 있으면 비킨다
        if burn(here):
            d = F.dist(here, R.shut)
            a.go(F, min((q for q, n in d.items() if n < 14 and not burn(q) and q not in ban), key=lambda q: d[q], default=here), R.shut)
        return
    if not foes and not hunters:
        a.patience = max(0, a.patience - DT / 2)
        a.hide = False
        if ban:
            a.plan = route(R, a, goal, lambda q: 500 if q in ban else 0)
            follow(R, a, goal)
        else:
            a.plan = None
            a.go(F, goal, R.shut)
        return
    a.patience += DT                                        # 오래 막히면 무릅쓰고 간다
    if a.patience > eyes[2] + 8:
        a.patience = 0
    a.think -= DT
    if a.think <= 0 or a.plan is None:
        a.think = eyes[0]
        known = {f: R.ahead(f) for f in foes if getattr(f, "line", False) and len(f.nodes) > 1 and not f.aim}
        ahead = [((f.at[0] + f.way[0] * 4, f.at[1] + f.way[1] * 4), f) for f in foes]
        pace = a.unit.speed

        def risk(q, n=0):
            """n 걸음 뒤에 이 칸에 있을 때의 위험. 길을 아는 순찰은 그때 있을 자리로 잰다."""
            r = 500 if q in ban else 20 if burn(q) else 0
            for p, f in ahead:
                way = known.get(f)
                if way:
                    k = min(len(way) - 1, int(n / pace))
                    here = way[k:k + 2]
                    d = min(far(p, q) for p in here)
                else:
                    d = min(far(p, q), far(f.at, q))
                if d < near:
                    r += 14
                top = f.unit.notice + REACH
                if d < top + 2.4 and (f.unit.flies or G.P.bare or any(land.sees(tile(p), q) for p in (here if way else [f.at]))):
                    r += 14 if d < top + .6 else 3
            return r
        path = route(R, a, goal, risk, timed=True)
        danger = any(risk(q, n) >= 14 for n, q in enumerate(path[:eyes[1]], 1))
        if danger and not hunters and a.patience < eyes[2]:
            here = F.near(a.at, R.shut)
            if risk(here):                                  # 지금 자리도 위험하면 숨는다
                d = F.dist(here, R.shut)
                spots = [q for q, n in d.items() if n < 9 and not risk(q)]          # 지뢰 칸은 risk 가 거른다
                a.plan = route(R, a, min(spots, key=lambda q: d[q]), risk) if spots else path
            else:
                a.plan = []
            a.hide = True
        else:
            a.plan, a.hide = path, False
        if hunters:                                         # 들켰다. 가까우면 뛰고 아니면 벽 뒤로
            a.hide = False
            here = F.near(a.at, R.shut)
            d = F.dist(here, R.shut)
            if d.get(goal, 99) > 9 or d.get(goal, 99) < 2:
                spots = [q for q, n in d.items() if 1 < n < 14 and q not in ban and not G.P.bare and not any(land.sees(tile(f.at), q) for f in hunters)]
                spots = spots or [q for q, n in d.items() if n < 14 and q not in ban] or [here]
                a.plan = route(R, a, max(spots, key=lambda q: min(far(f.at, q) for f in hunters) * 1.2 - d[q]), risk)
    if a.plan or not a.hide:
        follow(R, a, goal)


def steer(G, R, m, goal, how):
    """미사일. 급하게 모는 사람은 곧장, 살피는 사람은 경비가 돌아설 때 빈 길로 지나간다."""
    F, foes = R.F, [f for f in R.foes if far(f.at, m.at) < 10 and R.sees(m, f.at)]
    goal = F.near(goal, 2)
    if how not in EYES or not foes:
        m.go(F, goal, 2)
        return

    def risk(q):
        r = 0
        for f in foes:
            d = min(far(f.at, q), far((f.at[0] + f.way[0] * 3, f.at[1] + f.way[1] * 3), q))
            if d < f.unit.notice + 2 and (G.P.bare or F.land.sees(tile(f.at), q)):
                r += 12 if d < f.unit.notice + REACH else 3
        return r
    path = route(R, m, goal, risk, 2)
    here = F.near(m.at, 2)
    if m.hold < 12 and any(risk(q) >= 12 for q in path[:9]):
        m.hold += DT
        if risk(here) >= 3:
            back_off(R, m, min(foes, key=lambda f: far(f.at, m.at)))
        return
    m.go(F, path[min(2, len(path) - 1)] if path else goal, 2)


def touch(G, R, a):
    P, i, spec = G.P, R.i, R.a
    if R.kind == "steal" and not R.done and far(a.at, P.at(i, spec["loot"]["spots"][R.loot])) < 1.3:
        R.done, a.plan, a.exit = True, None, None
    for k, p in enumerate(spec.get("extra", [])):
        if ("extra", k) not in a.eaten and far(a.at, P.at(i, p)) < 1.3:
            a.eaten.add(("extra", k))
            a.lives += 1
    if i in P.gives and a.no < P.gives[i] and far(a.at, P.at(i, spec["pickup"]["spots"][R.item])) < 1.3:
        a.no = P.gives[i]
        a.unit = P.forms[a.no]
        a.hp, a.plan = a.unit.hp, None
    if R.kind == "hostage" and not R.met and far(a.at, P.at(i, spec["cells"][R.cell])) < 1.8:
        R.met, R.pal = True, Body(P.hostage, P.at(i, spec["cells"][R.cell]))
        R.pal.boss = a
    if R.pal and R.pal.boss is a:
        out = G.gate(a)
        if far(R.pal.at, a.at) > 1.2 or far(a.at, out) < 2:
            R.pal.go(R.F, out if far(a.at, out) < 2 else a.at, R.shut)
        if far(R.pal.at, out) < 1.6 and G.open():
            R.pal, R.done = None, True
            G.saved += 1
    elif R.pal and (R.pal.boss.out or R.pal.boss.hp <= 0) and far(R.pal.at, a.at) < 2:
        R.pal.boss = a
    if R.kind == "mines":
        for r in range(spec["field"]["rows"]):
            for c in range(spec["field"]["columns"]):
                x, y, w, h = P.cell(i, r, c)
                if c != R.safe[r] and x - .25 <= a.at[0] + .5 <= x + w + .25 and y - .25 <= a.at[1] + .5 <= y + h + .25:
                    a.hp = 0
    if a.hp > 0 and a.exit and far(a.at, G.gate(a)) < 1.4:
        G.ride(a, R)


def measure(P, W, how, people, games, seed=1, only=None):
    return [Game(P, W, how, people, random.Random(f"{seed}:{how}:{people}:{n}:{only}"), only).play() for n in range(games)]


# -- 재기 --

GAMES = {"careful": 24, "skilled": 12, "rush": 12}                       # 인원마다 잴 판 수
EVEN = 20                                                    # 혼자가 여럿보다 이만큼 넘게 쉬우면 거절한다. 판 수가 적어 흔들리는 몫을 봐준다
TITLE = {"careful": "보통", "skilled": "잘함", "rush": "막무가내"}
EASY = 70                                                    # 막무가내가 구역 하나를 지나는 비율이 이보다 높으면 알린다(재투입 없이)


def goals(d) -> dict:
    """(사람, 솜씨) → (판 수, 가장 낮은 승률, 가장 높은 승률). 고른 난이도가 혼자, 절반, 가득 찬 인원에서 모두 맞아야 한다."""
    low, high, able, rush = LEVELS[d["difficulty"]]
    each = {"careful": (low, high), "skilled": (able, 100), "rush": (0, 100 if "rush" in d.get("bend", {}) else rush)}
    return {(n, how): (GAMES[how], *each[how]) for n in form.sizes(d) for how in GAMES}


def _job(args):
    P, W, how, people, games, seed = args
    return measure(P, W, how, people, games, seed)


def rate(rows) -> float:
    return 100 * sum(r["win"] for r in rows) / len(rows)


def judge(P, W, seed=1) -> tuple[str, list[str], list[str]]:
    """전체를 돌려 고른 난이도와 견준다. (표, 어긋난 것, 알아 둘 것). 기준 가까이에서 떨어지면 두 배를 더 돌려 다시 본다."""
    from concurrent.futures import ProcessPoolExecutor
    d, want = P.d, goals(P.d)
    keys, bad, tips, size = list(want), [], [], form.sizes(d)
    out = [f"난이도 {d['difficulty']}, 인원 보정 {d['scale']}", "사람  적   솜씨            승률   이긴 판의 시간   진 까닭"]
    with ProcessPoolExecutor(2) as pool:                     # 한 컴퓨터에서 여럿이 돌 수 있어 둘까지만 쓴다
        table = dict(zip(keys, pool.map(_job, [(P, W, how, n, want[n, how][0], seed) for n, how in keys])))
        again = [k for k in keys if not want[k][1] <= rate(table[k]) <= want[k][2] and want[k][1] - 15 <= rate(table[k]) <= want[k][2] + 15]
        for k, rows in zip(again, pool.map(_job, [(P, W, k[1], k[0], want[k][0] * 2, seed + 1) for k in again])):
            table[k] = table[k] + rows
    for (n, how), rows in table.items():
        won, why = sorted(r["time"] for r in rows if r["win"]), {}
        for r in rows:
            if not r["win"]:
                why[r["why"]] = why.get(r["why"], 0) + 1
        foes = sum(by(row[3], n) for row in P.patrols)
        out.append(f"{n}명   {foes:2d}   {TITLE[how]:12s} {rate(rows):4.0f}%   {f'{won[len(won) // 2] / 60:.1f}분' if won else '-':8s} {', '.join(f'{k} {v}' for k, v in sorted(why.items()))}")
        low, high = want[n, how][1:]
        if rate(rows) < low:
            fix = "순찰이나 피해를 줄이거나" if n == 1 else "grow 나 여섯 개로 적은 count 를 줄이거나"
            bad.append(f"{n}명 {TITLE[how]}: 승률 {rate(rows):.0f}%. '{d['difficulty']}' 은 {low}% 이상입니다. 아래 표에서 많이 죽는 구역을 보고 {fix}, difficulty 를 올려 적으세요")
        if rate(rows) > high:
            fix = "순찰을 보지 않아도 됩니다. 길목에 순찰을 두고 피해를 올리세요. 뜻한 것이면 bend 에 까닭을 적으세요" if how == "rush" else "순찰의 count, 피해, 보스의 hp 를 올리거나 difficulty 를 낮춰 적으세요" if n == 1 else "grow 를 올리거나 보스 구역에 여럿일 때만 나오는 부하를 두세요"
            bad.append(f"{n}명 {TITLE[how]}: 승률 {rate(rows):.0f}%. '{d['difficulty']}' 은 {high}% 이하입니다. {fix}")
    main, most = table[size[-1], "careful"], size[-1]
    for n in size[1:]:                                       # 혼자가 조금 더 어려운 것은 괜찮다. 더 쉬우면 안 된다
        if rate(table[1, "careful"]) > rate(table[n, "careful"]) + EVEN:
            bad.append(f"혼자가 {n}명보다 쉽습니다(보통 {rate(table[1, 'careful']):.0f}% 와 {rate(table[n, 'careful']):.0f}%). grow 를 줄이세요")
    won = sorted(r["time"] / 60 for n in size for how in ("careful", "skilled") for r in table[n, how] if r["win"])
    if won and not d["minutes"] * .6 <= won[len(won) // 2] <= d["minutes"] * 1.6:
        tips.append(f"minutes: {d['minutes']}분을 바랐는데 이긴 판이 {won[len(won) // 2]:.1f}분입니다. 구역 수나 길이로 맞추세요")
    if "alarm" in d:
        out.append(f"{most}명 보통일 때 한 판에 울린 경보 {sum(r['rings'] for r in main) / len(main):.1f}번")
    out += ["", f"{most}명 보통      도착  사망/도착  들킴/도착  걸린 초   안 보고 달릴 때 들킴   혼자 사망/도착"]
    for i, a in enumerate(P.areas):
        came = [r for r in main if i in r["marks"]]
        one = [r for r in table[1, "careful"] if i in r["marks"]]
        blind = [r for r in table[most, "rush"] if i in r["marks"]]
        n = max(1, len(came))
        died = sum(r["deaths"].count(i) for r in came) / n
        spent = sorted(min([t for t in r["marks"].values() if t > r["marks"][i]], default=r["time"]) - r["marks"][i] for r in came) or [0]
        caught = sum(r["noticed"].get(i, 0) > 0 for r in blind) / max(1, len(blind))
        out.append(f"  {a['id']:12s} {len(came):4d} {died:9.2f} {sum(r['noticed'].get(i, 0) for r in came) / n:9.1f} {spent[len(spent) // 2]:8.0f}   {f'{caught:.0%}' if blind else '-':20s} {f'{sum(r["deaths"].count(i) for r in one) / len(one):.2f}' if one else '-'}")
        if len(came) >= 6 and died > 1.5 * most:
            tips.append(f"areas[{a['id']}]: 여기서 {died:.1f}번 죽습니다. 판이 이 구역에서 갈립니다. 뜻한 고비가 아니면 순찰 수나 피해를 줄이세요")
        reckless = sum(r["deaths"].count(i) for r in blind) / max(1, len(blind))
        if len(came) >= 6 and len(blind) >= 6 and a["kind"] == "sneak" and died > reckless + .15 * most:
            tips.append(f"areas[{a['id']}]: 살피며 가면 {died:.1f}번, 그냥 달리면 {reckless:.1f}번 죽습니다. 기다릴 데가 없습니다. 벽 조각(cover)이나 돌아가는 길을 더해 보세요")
        if len(came) >= 6 and spent[len(spent) // 2] > 240:
            tips.append(f"areas[{a['id']}]: {spent[len(spent) // 2]:.0f}초 걸립니다. 한 구역에 4분이 넘으면 지칩니다")
    for i, a in enumerate(P.areas[1:], 1):                    # 뒤쪽 구역은 막무가내가 거의 못 와서 따로 재 본다. 첫 구역은 배우는 곳이라 뺀다
        easy = rate(measure(P, W, "rush", 1, 16, seed, i))
        if easy > EASY and "rush" not in d.get("bend", {}):
            tips.append(f"areas[{a['id']}]: 보지 않고 달려도 {easy:.0f}% 지나갑니다. 쉬어 가는 구역이 아니면 순찰을 길목으로 옮기거나 하나 더 두세요")
    stuck = [f"{r['why']}" for rows in table.values() for r in rows if r["why"] == "시간"]
    if len(stuck) * 4 > sum(map(len, table.values())):
        bad.append("모의가 네 판에 한 판 넘게 40분 안에 못 끝냈습니다. 갈 곳을 못 찾거나 기다리다 끝나는 구역이 있습니다")
    return "\n".join(out), bad, tips


def look(P, W, areas, people, games) -> str:
    """구역 하나씩. 재투입 없이 그 구역만 통과하는 비율, 가운데 시간, 들킨 수."""
    out = [f"{people}명, {games}판. 재투입 없이 그 구역만" + "".join(f"{TITLE[h]:>22s}" for h in TITLE)]
    for i in areas:
        cells = []
        for how in TITLE:
            rows = measure(P, W, how, people, games, only=i)
            cells.append(f"{rate(rows):4.0f}% {sorted(r['time'] for r in rows)[len(rows) // 2]:4.0f}초 들킴 {sum(r['noticed'].get(i, 0) for r in rows) / len(rows):3.1f}")
        out.append(f"{P.areas[i]['id']:12s} " + "   ".join(cells))
    return "\n".join(out)
