"""싸움 모의: python3 balance.py [표 이름 ...] [--games N] [--seed N]

표 이름: skill(인원과 솜씨), lazy(한 가지만 되풀이), hole(자리 하나가 빌 때), combos(라운드마다 부대 조합 견주기),
solo(혼자일 때 부대 견주기), cast(유닛을 바꿨을 때).
StarCraft 를 돌리는 것이 아니라 units.dat 의 사거리·주기·피해 형식으로 흉내 낸 어림값이다.
한 판(라운드)의 결과를 캐시해, 같은 싸움은 다시 돌리지 않는다. 표 하나는 1분 안팎이다.
"""
import argparse
import functools
import json
import math
import random
import subprocess
import sys
import os

import plan as P
import terrain

STEP = 6                        # 한 걸음의 프레임 수
SIZES = {1: 9, 2: 13, 3: 16}    # 크기마다 몸 반지름(픽셀)
MULT = {1: {1: .5, 2: .75, 3: 1}, 2: {1: 1, 2: .5, 3: .25}, 3: {1: 1, 2: 1, 3: 1}, 4: {1: 1, 2: 1, 3: 1}, 0: {1: 1, 2: 1, 3: 1}}
SKILL = {"서툶": {"smart": .35, "spend": .6, "micro": .3},
         "보통": {"smart": .8, "spend": .85, "micro": .65},
         "능숙": {"smart": 1, "spend": 1, "micro": 1}}


class Unit:
    __slots__ = ("role", "x", "y", "hp", "sh", "armor", "size", "r", "speed", "fly", "reach", "low", "cool", "dmg", "kind",
                 "air", "ground", "splash", "ready", "home", "path", "goal", "target", "energy", "organic", "lane", "side", "hits", "flip", "beat")


@functools.lru_cache(None)
def stat_table():
    out = subprocess.run([os.environ["SPLASH_CLI"], "unit-stats", os.environ["SC_INSTALL"], "--json"],
                         capture_output=True, stdin=subprocess.DEVNULL, check=True)
    return json.loads(out.stdout)


@functools.lru_cache(None)
def spec(cast, role):
    rules, base = RULES[0], role.replace("_set", "")
    s, b, d = cast.stats[str(cast.id(role))], cast.body(role), rules["stats"][base]
    return dict(role=base, hp=d["hp"], sh=d.get("shields", 0), armor=d["armor"], size=s["size"], r=SIZES[s["size"]],
                speed=cast.rows[base]["speed"], fly=s["flyer"], organic=s["organic"], reach=b["ground_range"], cool=b["ground_cooldown"] or 30,
                dmg=(cast.damage(role, rules) or b["ground_damage"]), kind=b["ground_dmg_type"], ground=b["ground_weapon"] != P.NONE,
                air=b["air_weapon"] != P.NONE, airdmg=b["air_damage"] * b["air_hits"], airreach=b["air_range"], airkind=b["air_dmg_type"], aircool=b["air_cooldown"] if "air_cooldown" in b else 22,
                hits=max(1, b["ground_hits"] * b["ground_dmg_factor"]),
                splash=(b["splash_inner"], b["splash_medium"], b["splash_outer"]), low=64 if role in ("gun", "gun_set") else 0)


RULES = [P.load("rules.json")]


class Fight:
    """라운드 하나. seats 는 자리마다 (역할별 수, 조작 솜씨)."""

    def __init__(self, cast, foes, seats, seed):
        self.cast, self.rng, self.left = cast, random.Random(seed), {"main": [], "side": []}
        self.time, self.leaks, self.rules = 0, {}, RULES[0]
        self.foes, self.ours, self.mines = [], [], []
        for lane, group in foes.items():
            rows = [r for r in ("swarm", "flyer", "brute", "boss") for _ in range(group.get(r, 0))]
            batch = self.rules["batch"]
            swarm = [r for r in rows if r == "swarm"]
            rest = [r for r in rows if r != "swarm"]
            waves = [swarm[i:i + batch] for i in range(0, len(swarm), batch)] or [[]]
            for i, r in enumerate(rest):
                waves[min(i * len(waves) // max(1, len(rest)), len(waves) - 1)].append(r)
            self.left[lane] = waves
        for k, (group, micro) in enumerate(seats):
            for role, n in group.items():
                for _ in range(n):
                    self.add(role, k, micro)

    def make(self, role, x, y):
        u, s = Unit(), spec(self.cast, role)
        u.role, u.x, u.y, u.hp, u.sh, u.armor, u.size, u.r = s["role"], x, y, s["hp"], s["sh"], s["armor"], s["size"], s["r"]
        u.speed, u.fly, u.organic, u.reach, u.low = s["speed"], s["fly"], s["organic"], s["reach"], s["low"]
        u.cool, u.dmg, u.kind, u.ground, u.air, u.splash, u.hits = s["cool"], s["dmg"], s["kind"], s["ground"], s["air"], s["splash"], s["hits"]
        u.ready, u.target, u.energy, u.path, u.goal, u.home, u.lane, u.side = self.rng.randrange(20), None, 0, None, 1, None, 0, 0
        u.flip, u.beat = self.rng.choice((1, -1)), self.rng.randrange(8)
        return u

    def add(self, role, k, micro):
        px, py = terrain.POSTS[k]
        for _ in range(60):
            a, d = self.rng.uniform(0, 6.28), self.rng.uniform(0, 1) ** .5 * 130
            u = self.make(role, px * 32 + math.cos(a) * d, py * 32 + math.sin(a) * d)
            if u.fly or not any(math.hypot(u.x - v.x, u.y - v.y) < u.r + v.r for v in self.ours):
                break
        u.home, u.lane, u.side = (px * 32, py * 32), k, micro
        if role == "gun":                    # 시즈 모드: 조작이 서툴면 늦게 편다
            s = spec(self.cast, "gun_set")
            u.reach, u.cool, u.dmg, u.kind, u.splash, u.low = s["reach"], s["cool"], s["dmg"], s["kind"], s["splash"], 64
            u.ready += round((1 - micro) * 240)
        if role in ("medic", "ship"):
            u.energy = 200 if role == "medic" else 100 + 100 * micro    # 서툴면 마나를 다 못 쓴다
        if role == "bike":
            for i in range(round(3 * micro)):
                self.mines.append([px * 32 + self.rng.uniform(90, 260), py * 32 + self.rng.uniform(-110, 110)])
        if role == "rifle" and micro > .5:   # 스팀팩
            u.cool, u.hp, u.speed = round(u.cool * (1 - .42 * micro)), u.hp - 10, u.speed * 1.4
        self.ours.append(u)

    def spawn(self):
        for lane, waves in self.left.items():
            nest = terrain.NESTS[lane]
            if not waves or sum(1 for f in self.foes if f.goal == 1 and f.path is terrain.ROADS[lane]
                                and math.hypot(f.x - nest[0] * 32, f.y - nest[1] * 32) < 130) > 2:
                continue
            for role in waves.pop(0):
                u = self.make(role, nest[0] * 32 + self.rng.uniform(-90, 90), nest[1] * 32 + self.rng.uniform(-90, 90))
                u.path, u.side = terrain.ROADS[lane], self.rng.uniform(-110, 110)
                self.foes.append(u)

    def grid(self):
        cells = {}
        for u in self.foes + self.ours:
            if not u.fly:
                cells.setdefault((int(u.x) >> 5, int(u.y) >> 5), []).append(u)
        return cells

    def move(self, u, tx, ty):
        d = math.hypot(tx - u.x, ty - u.y)
        if d < 2:
            return
        go = min(d, u.speed * STEP)
        a = math.atan2(ty - u.y, tx - u.x)
        if u.fly:
            u.x, u.y = u.x + math.cos(a) * go, u.y + math.sin(a) * go
            return
        flip, r = u.flip, u.r - 3
        for turn in (0, .7 * flip, -.7 * flip, 1.4 * flip, -1.4 * flip):
            nx, ny = u.x + math.cos(a + turn) * go, u.y + math.sin(a + turn) * go
            cx, cy, ok = int(nx) >> 5, int(ny) >> 5, True
            for gx in (cx - 1, cx, cx + 1):
                for gy in (cy - 1, cy, cy + 1):
                    for v in self.cells.get((gx, gy), ()):
                        gap, vx, vy = r + v.r, v.x - nx, v.y - ny
                        if -gap < vx < gap and -gap < vy < gap and v is not u and v.hp > 0 \
                                and vx * vx + vy * vy < (v.x - u.x) ** 2 + (v.y - u.y) ** 2:
                            ok = False
                            break
                    if not ok:
                        break
                if not ok:
                    break
            if ok and WALK(cx, cy):
                old = (int(u.x) >> 5, int(u.y) >> 5)
                u.x, u.y = nx, ny
                if old != (cx, cy):
                    self.cells[old].remove(u)
                    self.cells.setdefault((cx, cy), []).append(u)
                return

    def hurt(self, v, dmg, kind, hits=1):
        for _ in range(hits):
            if v.sh > 0:
                cut = min(v.sh, dmg)
                v.sh -= cut
                if cut >= dmg:
                    continue
            v.hp -= max(.5, (dmg - v.armor) * MULT[kind][v.size])

    def strike(self, u, v, mates):
        if v.fly and u.role != "flyer":
            s = spec(self.cast, u.role)
            u.ready = s["aircool"]
            return self.hurt(v, s["airdmg"], s["airkind"])
        u.ready = u.cool
        self.hurt(v, u.dmg, u.kind, u.hits)
        inner, mid, outer = u.splash
        if outer:
            for w in mates:
                if w is not v and not w.fly and abs(w.x - v.x) < outer + 9 and abs(w.y - v.y) < outer + 9:
                    d = math.hypot(w.x - v.x, w.y - v.y) - w.r
                    if d < outer:
                        self.hurt(w, u.dmg * (1 if d < inner else .5 if d < mid else .25), u.kind, u.hits)

    def pick(self, u, others, see):
        best, x, y, air, ground, low = None, u.x, u.y, u.air, u.ground, u.low
        far = see + u.r + 16
        near = far * far
        for v in others:
            dx = v.x - x
            if dx > far or dx < -far:
                continue
            dy = v.y - y
            d = dx * dx + dy * dy
            if d < near and v.hp > 0 and (air if v.fly else ground) and (not low or d >= (low + v.r + u.r) ** 2):
                best, near = v, d
        return best

    def run(self):
        beat, rush, limit = 0, self.rules["rush_after"] * P.FRAMES, (self.rules["rush_after"] + 40) * P.FRAMES
        while self.time < limit:
            if beat % 4 == 0:
                self.spawn()
            self.cells = self.grid()
            for f in self.foes:
                f.ready -= STEP
                if f.target is None or f.target.hp <= 0 or beat % 8 == f.beat:
                    f.target = self.pick(f, self.ours, max(170, f.reach))
                v = f.target if self.time < rush else None
                if v and math.hypot(v.x - f.x, v.y - f.y) - v.r - f.r <= f.reach + 6:
                    if f.ready <= 0:
                        self.strike(f, v, self.ours)
                    continue
                if v:
                    self.move(f, v.x, v.y)
                    continue
                gx, gy = terrain.CORE if f.fly else f.path[f.goal]
                off = 0 if f.goal == len(f.path) - 1 else f.side
                if math.hypot(gx * 32 - f.x, gy * 32 + off - f.y) < 60:
                    f.goal = min(f.goal + 1, len(f.path) - 1)
                self.move(f, gx * 32, gy * 32 + off)
                if math.hypot(terrain.CORE[0] * 32 - f.x, terrain.CORE[1] * 32 - f.y) < 100:
                    f.hp = 0
                    self.leaks[f.role] = self.leaks.get(f.role, 0) + 1
            for u in self.ours:
                u.ready -= STEP
                if u.role in ("medic", "ship"):
                    self.help(u)
                    continue
                if u.target is None or u.target.hp <= 0 or beat % 8 == u.beat:
                    u.target = self.pick(u, self.foes, u.reach if u.low else max(u.reach + 40, 190 + 200 * u.side))
                v = u.target
                if not v:
                    if not u.low and u.home and math.hypot(u.x - u.home[0], u.y - u.home[1]) > 140:
                        self.move(u, *u.home)
                    continue
                if math.hypot(v.x - u.x, v.y - u.y) - v.r - u.r <= u.reach + 6:
                    if u.ready <= 0:
                        self.strike(u, v, self.foes)
                elif not u.low and math.hypot(v.x - u.home[0], v.y - u.home[1]) < 230 + 330 * u.side:
                    self.move(u, v.x, v.y)
            for m in self.mines[:]:
                if any(not f.fly and abs(f.x - m[0]) < 80 and abs(f.y - m[1]) < 80 for f in self.foes):
                    self.mines.remove(m)
                    for f in self.foes:
                        d = math.hypot(f.x - m[0], f.y - m[1])
                        if d < 100 and not f.fly:
                            self.hurt(f, 125 * (1 if d < 50 else .5 if d < 75 else .25), 1)
            self.foes = [f for f in self.foes if f.hp > 0]
            self.ours = [u for u in self.ours if u.hp > 0]
            self.time += STEP
            beat += 1
            if not self.foes and not any(self.left.values()):
                break
        for f in self.foes:                     # 시간이 다 되도록 남은 적은 샌 것으로 친다
            self.leaks[f.role] = self.leaks.get(f.role, 0) + 1
        return self

    def help(self, u):
        if u.role == "medic":
            if u.energy < 1:
                return
            hurt = [v for v in self.ours if v.organic and v is not u and v.hp < spec(self.cast, v.role)["hp"] - 4
                    and abs(v.x - u.x) < 300 and abs(v.y - u.y) < 300]
            if not hurt:
                return
            v = min(hurt, key=lambda v: math.hypot(v.x - u.x, v.y - u.y))
            if math.hypot(v.x - u.x, v.y - u.y) < 60:
                v.hp = min(spec(self.cast, v.role)["hp"], v.hp + .78 * STEP)
                u.energy -= .39 * STEP
            else:
                self.move(u, v.x, v.y)
        elif u.energy >= 75 and u.ready <= 0 and self.foes:
            big = [f for f in self.foes if f.role in ("brute", "boss") and f.hp > 200 and abs(f.x - u.x) < 420]
            pack = big or [f for f in self.foes if not f.fly and abs(f.x - u.x) < 380 and abs(f.y - u.y) < 300]
            tank = [v for v in self.ours if v.lane == 0 and not v.fly and v.sh < 50]
            if u.energy >= 100 and tank and not big:
                v = min(tank, key=lambda v: v.hp)
                v.sh, u.energy, u.ready = v.sh + 250, u.energy - 100, 60
            elif pack and (big or len(pack) > 7):
                u.energy, u.ready = u.energy - 75, 60
                v = max(pack, key=lambda f: f.hp)
                v.hp -= 230             # 이레디에이트 250 가운데 일부는 헛쓴다
                for w in self.foes:
                    if w is not v and w.organic and math.hypot(w.x - v.x, w.y - v.y) < 45:
                        w.hp -= 60


@functools.lru_cache(None)
def WALK(x, y):
    return terrain.field(x + .5, y + .5) > -.3


def foes_of(row, heads, rules):
    return {lane: {r: P.scaled(r, n, heads, rules) for r, n in row.get(lane, {}).items()} for lane in ("main", "side")}


def merge(a, b, times=1):
    out = dict(a)
    for k, n in b.items():
        out[k] = out.get(k, 0) + n * times
    return out


class Game:
    """사람이 고르고 사는 것까지 넣은 한 판 전체."""

    def __init__(self, cast, heads, skill, seed, policy="smart", rounds=None, hole=None):
        self.cast, self.heads, self.skill, self.rng = cast, heads, SKILL[skill], random.Random(seed)
        self.luck = random.Random(seed + 7777)      # 자리와 싸움은 방법이 달라도 같은 씨앗으로 견준다
        self.policy, self.rules, self.seats = policy, RULES[0], P.load("seats.json")["seats"]
        self.rounds, self.hole, self.name = cast.fit(rounds or P.load("rounds.json")["rounds"]), hole, skill
        self.life, self.level, self.log, self.end = self.rules["life"], [0] * 4, [], None

    def units(self, group, level):
        return {r: P.amount(p, level) for r, p in group.items() if P.amount(p, level)}

    def choose(self, k, row):
        """이번 적에 맞는 부대. 서툰 사람은 가끔 아무거나 고른다."""
        if self.policy.startswith("kit"):
            return int(self.policy[3])
        if self.policy == "worst":
            return 1 - self.best(k, row)
        if self.policy == "right":
            return self.best(k, row)
        if self.rng.random() > self.skill["smart"]:
            return self.rng.randrange(2)
        return self.best(k, row)

    @staticmethod
    def best(k, row):
        air, big = row["main"].get("flyer", 0) + row["side"].get("flyer", 0), row["main"].get("brute", 0) + 4 * row["main"].get("boss", 0)
        return {0: int(big >= 3), 1: int(air >= 3), 2: int(not (big >= 3 and air < 3)), 3: int(air >= 3)}[k]

    def play(self):
        r, money, last = self.rules, [self.rules["start_minerals"]] * self.heads, [None] * self.heads
        for i, row in enumerate(self.rounds, 1):
            while True:
                draw = self.luck.sample(range(4), 4)
                if all(draw[p] != last[p] for p in range(self.heads)):
                    break
            last = draw[:self.heads]
            seats, grow = [None] * 4, []
            for k in range(4):
                if k not in last:
                    seats[k] = (self.units(self.seats[k]["merc"], self.level[k]), 0)
                    if i in r["merc_growth"]:
                        grow.append(k)
            hard = i >= len(self.rounds) - 1 or row["main"].get("swarm", 0) >= 150 or row["main"].get("brute", 0) >= 5
            for p, k in enumerate(last):
                kit = self.seats[k]["kits"][self.choose(k, row)]
                group, budget = self.units(kit["units"], self.level[k]), money[p] * self.skill["spend"]
                price = (r["level_prices"] + [1e9])[self.level[k]]
                want = {"help": "help", "save": "none", "level": "level"}.get(self.policy, "both")
                if want in ("both", "level") and budget >= price and not (hard and want == "both" and i > len(self.rounds) - 2):
                    money[p], budget = money[p] - price, budget - price
                    grow.append(k)
                n = 0 if want in ("level", "none") else min(r["help_limit"], int(budget // r["help_price"]))
                if want == "both" and not hard:
                    n = 0
                money[p] -= n * r["help_price"]
                seats[k] = (merge(group, self.seats[k]["help"], n), self.skill["micro"])
            if self.hole is not None:
                seats[self.hole] = ({}, 0)
            f = Fight(self.cast, foes_of(row, self.heads, r), seats, self.luck.randrange(1 << 30)).run()
            lost = sum(r["leak"][k] * n for k, n in f.leaks.items())
            self.life -= lost
            self.log.append((lost, round(f.time / P.FRAMES), sum(self.level)))
            if self.life <= 0 and self.end is None:     # 진 뒤에도 끝까지 돌려 얼마나 잃는지 잰다
                self.end = i
            for k in grow:
                self.level[k] = min(P.LEVELS - 1, self.level[k] + 1)
            for p in range(self.heads):
                money[p] += r["income"] + r["income_step"] * i + (r["clean_bonus"] if not lost else 0)
        return self


def report(title, games):
    n, count = len(games[0].log), len(games)
    lost = [round(sum(g.log[i][0] for g in games) / count) for i in range(n)]
    whole = [sum(row[0] for row in g.log) for g in games]
    mean = sum(whole) / count
    error = (sum((v - mean) ** 2 for v in whole) / max(1, count - 1) / count) ** .5
    print(f"{title:<22} 이긴 판 {sum(g.end is None for g in games)}/{count}  열 라운드에 잃는 라이프 {mean:3.0f}±{error:.0f}"
          f"  끝난 라운드 {sum(g.end or n for g in games) / count:4.1f}  라운드별 {lost}"
          f"  싸움 {sum(t for g in games for _l, t, _v in g.log) / n / count:.0f}초", flush=True)


def combos(cast, rounds, heads, seeds):
    """라운드마다 부대 조합 열여섯 가지를 견준다. 강화는 그 라운드쯤의 평균으로 둔다."""
    rows, seats, rules = cast.fit(P.load("rounds.json")["rounds"]), P.load("seats.json")["seats"], RULES[0]
    for i in rounds:
        level, lost = min(4, round((i - 1) * .33)), {}
        for bits in range(16):
            group = [({r: P.amount(p, level) for r, p in s["kits"][bits >> k & 1]["units"].items() if P.amount(p, level)}, .65)
                     for k, s in enumerate(seats)]
            runs = [Fight(cast, foes_of(rows[i - 1], heads, rules), group, 100 * i + n).run() for n in range(seeds)]
            lost[bits] = sum(rules["leak"][r] * n for f in runs for r, n in f.leaks.items()) / seeds
        side = [[sum(v for b, v in lost.items() if b >> k & 1 == j) / 8 for j in (0, 1)] for k in range(4)]
        top = min(lost, key=lost.get)
        print(f"{i}라운드 강화{level}  자리마다 부대1/부대2 일 때 새는 수: " + "  ".join(f"{s['id']} {a:.0f}/{b:.0f}" for s, (a, b) in zip(seats, side))
              + f"  가장 좋은 조합 {[(top >> k & 1) + 1 for k in range(4)]} {lost[top]:.0f}, 가장 나쁜 조합 {max(lost.values()):.0f}", flush=True)


def solo(cast, rounds, seeds):
    """혼자일 때 그 자리에서 부대를 바꾸면 새는 수가 얼마나 달라지는가. 나머지는 용병이다."""
    rows, seats, rules = cast.fit(P.load("rounds.json")["rounds"]), P.load("seats.json")["seats"], RULES[0]
    pick = lambda group, level: {r: P.amount(p, level) for r, p in group.items() if P.amount(p, level)}
    for i in rounds:
        level, cells = min(4, round((i - 1) * .33)), []
        for k, s in enumerate(seats):
            lost = []
            for kit in s["kits"]:
                group = [(pick(kit["units"], level), .65) if q == k else (pick(t["merc"], level), 0) for q, t in enumerate(seats)]
                runs = [Fight(cast, foes_of(rows[i - 1], 1, rules), group, 100 * i + n).run() for n in range(seeds)]
                lost.append(sum(rules["leak"][r] * n for f in runs for r, n in f.leaks.items()) / seeds)
            cells.append(f"{s['id']} " + "/".join(f"{v:.0f}" for v in lost))
        print(f"{i}라운드 강화{level}  혼자 그 자리에서 부대1/부대2 일 때 새는 수: " + "  ".join(cells), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("tables", nargs="*", default=["skill"])
    p.add_argument("--games", type=int, default=4)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--heads", type=int, nargs="*", default=[1, 2, 4])
    p.add_argument("--skill", nargs="*", default=list(SKILL))
    p.add_argument("--rounds", type=int, nargs="*", default=list(range(1, 11)), help="combos 표에서 볼 라운드")
    p.add_argument("--only", nargs="*", help="lazy 표는 kit0 kit1 level help save worst smart right, cast 표는 swarm=38 꼴, hole 표는 front battery aid side 가운데 볼 것만")
    a = p.parse_args()
    cast, seeds = P.Cast(stat_table()), range(a.seed, a.seed + a.games)
    for table in a.tables:
        if table == "skill":
            for heads in a.heads:
                for skill in a.skill:
                    report(f"{heads}인 {skill}", [Game(cast, heads, skill, s).play() for s in seeds])
        elif table == "lazy":
            for policy, text in (("kit0", "늘 첫 부대"), ("kit1", "늘 둘째 부대"), ("level", "강화만"), ("help", "지원군만"), ("save", "돈을 안 씀"), ("worst", "거꾸로 고름"), ("smart", "보통 사람"), ("right", "늘 맞춰 고름")):
                for heads in a.heads if not a.only or policy in a.only else ():
                    report(f"{heads}인 {text}", [Game(cast, heads, "보통", s, policy).play() for s in seeds])
        elif table == "solo":
            solo(cast, a.rounds, a.games)
        elif table == "combos":
            for heads in a.heads:
                combos(cast, a.rounds, heads, a.games)
        elif table == "hole":
            for k, text in enumerate(("앞줄", "포대", "치료", "샛길")):
                for heads in a.heads if not a.only or ("front", "battery", "aid", "side")[k] in a.only else ():
                    report(f"{heads}인 {text} 없음", [Game(cast, heads, "보통", s, hole=k).play() for s in seeds])
        elif table == "cast":
            for role, row in P.load("units.json")["roles"].items():
                for choice in row["choices"][1:]:
                    if role in ("commander", "core") or a.only and f"{role}={choice[0]}" not in a.only:
                        continue
                    try:
                        other = P.Cast(stat_table(), {role: choice[0]})
                    except P.RecipeError as e:
                        print(role, choice, e)
                        continue
                    report(f"{role}={choice[1]}({choice[0]})", [Game(other, 2, "보통", s).play() for s in seeds])


if __name__ == "__main__":
    sys.exit(main())
