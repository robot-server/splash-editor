#!/usr/bin/env python3
"""한 판을 흉내 내어 설계가 고른 난이도와 길이에 맞는지, 한 가지 방법만으로 이기지는 않는지 잰다.

    python3 balance.py 설계.json [--heads 3] [--plan 섞어] [--skill 조심] [--tries 4] [--log]

일행은 함께 다닌다고 본다. 유닛은 점이고 달라붙는 자리만 센다. 배에서 나가 싸우고, 다치면 배로
돌아와 낫고, 강화하고 다시 나간다. 실제 조작과 다르므로 숫자는 견주는 데만 쓴다.
"""
from __future__ import annotations

import argparse
import copy
import math
import random
import statistics
import sys

import design as D
import options as O
import pieces as P
import spells as M
import town as T

STEP = 6                      # 한 걸음의 프레임 수
FPS = 23.81                   # Fastest
SPEED = {"Zerg Zergling": 5.5, "Zerg Hydralisk": 3.7, "Zerg Ultralisk": 5.1, "Protoss Zealot": 4.0,
         "Protoss Dragoon": 5.2, "Terran Marine": 4.0, "Terran Firebat": 4.0}      # 적은 업그레이드가 없다
FACTOR = {0: (1, 1, 1), 1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1), 4: (1, 1, 1)}      # 폭발·진동·일반
LIMIT = 150 * 60              # 이만큼 지나도 안 끝나면 못 깬 것으로 친다
# 기준. 근거는 NOTES.md 의 "최소 품질" 에 있다. 이기는 몫과 걸리는 시간은 설계의 aim 이 정한다
PASS = {"rush": .25, "slower": 1.15, "bought": 1.4, "helps": .1}
ALONE, SAME = .2, .35         # 혼자는 이만큼 덜 이겨도 된다. 여럿보다 이만큼 넘게 더 이기면 거절한다
# 세 사람: (물러나는 체력, 상대하고 이만큼은 남아야 덤빈다, 놓치지 않고 쏘는 몫)
SKILL = {"덤벙": (.12, .15, .7), "보통": (.25, .3, .8), "조심": (.38, .45, .9)}


class Fighter:
    __slots__ = ("name", "role", "hp", "top", "sh", "stop", "armor", "dmg", "hits", "cd", "rng", "speed", "size",
                 "type", "air", "hits_air", "hits_ground", "x", "y", "wait", "splash", "aim", "who", "mark", "still", "score", "mate", "juice", "organic", "dies")

    def __init__(self, stats, spec, role, bonus=0, armor=0, speed=None, reach=0):
        s, gun = stats[spec["unit"]], D.guns(stats, spec["unit"])
        self.name, self.role = spec["unit"], role
        self.top = self.hp = spec["hp"]
        self.stop = self.sh = spec.get("shields", 0)
        self.armor = spec["armor"] + armor
        self.dmg, self.hits = spec.get("damage", 0) + bonus, max(1, gun["ground_hits"])
        self.hits_ground, self.hits_air = gun["ground_weapon"] < 130, gun["air_weapon"] < 130
        self.cd = max(8, gun["ground_cooldown"] or 30)
        self.rng = max(20, (gun["ground_range"] or gun.get("air_range") or 0) + reach)
        self.still = D.fixed(stats, spec["unit"])
        own = spec["unit"] in D.own_units()
        self.speed = 0 if self.still else speed or SPEED.get(spec["unit"]) or (4.5 if own or D.U.pace(spec["unit"]) is None else D.U.pace(spec["unit"]))
        self.dies = spec["unit"] in D.U.DIES            # 한 번 때리고 죽는다
        if not own and not self.still and not self.hits_ground and self.hits_air:       # 하늘만 쏘는 무기의 간격과 사거리
            shot = D.U.gun(spec["unit"], "air")
            self.cd, self.rng, self.hits = max(8, shot["cooldown"]), max(20, shot["range"] + reach), shot["hits"]
        self.size, self.type = max(1, s["size"]), gun["ground_dmg_type"] or 3
        self.air, self.splash, self.score = s["flyer"], gun["splash_outer"], s["destroy_score"]
        self.x = self.y = self.wait = 0
        self.aim = self.who = self.mark = None
        self.mate, self.juice, self.organic = False, 0, s["organic"]

    def hit(self, dmg, hits, kind):
        for _ in range(hits):
            left = dmg
            if self.sh > 0:
                took = min(self.sh, left)
                self.sh -= took
                left -= took
            if left > 0:
                self.hp -= max(.5, (left - self.armor) * FACTOR[kind][self.size - 1])

    def rate(self):
        return self.dmg * self.hits / self.cd * FPS


HEAL = 200 / 256              # 메딕이 한 프레임에 채우는 체력. 마나는 그 반이 든다(OpenBW medic_try_heal)
BOTH = "둘 다"
REACH = 1.5                   # 소모품을 보내서 듣기까지의 초


class Aid:
    """싸우는 동안의 소모품과 메딕. 선택 항목을 쓰는 판에만 있다."""

    def __init__(self, run, low):
        self.run, self.low, self.due = run, low, {}
        self.rest = O.on(run.g).get("supplies", {}).get("rest", 0)

    def step(self, t, heroes, foes):
        run, now = self.run, self.run.t + t / FPS
        for h in [h for h in heroes if not h.mate]:
            i = h.role
            if i in self.due and now >= self.due[i][0]:
                item = self.due.pop(i)[1]
                if item["effect"] == "heal":
                    for q in [q for q in heroes if q.role == i]:
                        q.hp, q.sh = q.top, q.stop
                else:
                    for _ in range(item["call"]["count"]):
                        q = run.follower(item["call"], i)
                        q.x, q.y = h.x, h.y
                        heroes.append(q)
                        run.called.append((now + item["call"]["seconds"], q))
            if i not in self.due and now >= run.quiet[i]:
                # 회복은 물러날 때가 다 돼서, 병력은 포탑에 붙어 맞기 시작하거나 떼에 밀리면 바로 쓴다
                part, siege = (h.hp + h.sh) / (h.top + h.stop), any(f.still for f in foes)
                item = next((g for g in O.items(run.g) if run.stock[i].get(g["id"])
                             and (part < self.low if g["effect"] == "heal" else part < (.95 if siege else self.low + .25))), None)
                if item:
                    run.stock[i][item["id"]] -= 1
                    run.used += 1
                    run.quiet[i], self.due[i] = now + self.rest, (now + REACH, item)
            for m in heroes:
                # 한 사람은 한 번에 메딕 하나만 고친다. 나는 유닛과 기계는 못 고친다
                if m.mate and m.role == i and m.juice > 0 and h.organic and not h.air and h.hp < h.top:
                    gain = min(HEAL * STEP, h.top - h.hp, m.juice * 2)
                    h.hp, m.juice = h.hp + gain, m.juice - gain / 2
                    break
        for end, q in run.called:
            if now >= end and q in heroes:
                heroes.remove(q)


def reaches(h, f):
    return h.hits_air if f.air else h.hits_ground


def fight(heroes, foes, rng, low=.38, limit=200.0, aid=None, hand=.9, mend=0):
    """(걸린 초, 물러난 사람들, 잡은 것). 다친 사람만 빠지고, low 가 0 이면 끝까지 싸운다. mend 초마다 온몸이 낫는다."""
    fled, kills = [], []
    for i, h in enumerate(heroes):
        h.x, h.y, h.wait, h.aim = -260.0, 40.0 * i, 0, None
    for i, f in enumerate(foes):
        a, r = rng.uniform(0, 6.28), 24 * math.sqrt(i)
        f.x, f.y, f.wait, f.who = r * math.cos(a), r * math.sin(a), rng.randrange(8), None
        f.mark = heroes[i % len(heroes)]
    t = 0
    while foes and heroes:
        t += STEP
        if t > limit * FPS or not any(reaches(h, f) for h in heroes if h.dmg for f in foes):
            break
        if mend and t % max(STEP, round(mend * FPS / STEP) * STEP) == 0:
            for h in heroes:
                h.hp, h.sh = h.top, h.stop
        slots = {}
        for f in foes:
            if f.mark not in heroes:
                f.mark = heroes[0] if len(heroes) == 1 else min(heroes, key=lambda q: (q.x - f.x) ** 2 + (q.y - f.y) ** 2)
            h = f.mark
            f.wait -= STEP
            if not (f.hits_air if h.air else f.hits_ground):
                continue
            dx, dy = h.x - f.x, h.y - f.y
            d = math.hypot(dx, dy)
            if d > f.rng + 22:
                if f.speed:
                    k = min(1, f.speed * STEP / d)
                    f.x += dx * k
                    f.y += dy * k
                continue
            if f.rng <= 60 and not h.air:
                used = slots.get(id(h), 0) + (.17 if f.size == 1 else .34)
                if used > 1.05:
                    continue
                slots[id(h)] = used
            if f.wait <= 0:
                h.hit(f.dmg, f.hits, f.type)
                f.wait = f.cd
                if f.dies:
                    f.hp, f.who = 0, None
        for h in heroes:
            h.wait -= STEP
            if not h.dmg:
                continue
            if h.aim not in foes:
                h.aim = min((q for q in foes if reaches(h, q)), key=lambda q: (q.x - h.x) ** 2 + (q.y - h.y) ** 2, default=None)
                if not h.aim:
                    continue
            f = h.aim
            dx, dy = f.x - h.x, f.y - h.y
            d = math.hypot(dx, dy)
            if d > h.rng + 22:
                k = min(1, h.speed * STEP / d)
                h.x += dx * k
                h.y += dy * k
            elif h.wait <= 0:
                f.hit(h.dmg, h.hits, h.type)
                f.who, h.wait = h, h.cd / hand         # 조작하느라 놓치는 몫
                if h.dies:
                    h.hp = h.sh = 0
                if h.splash:
                    for o in foes:
                        if o is not f and math.hypot(o.x - f.x, o.y - f.y) <= 30:
                            o.hit(h.dmg * .4, 1, h.type)
        dead = [f for f in foes if f.hp <= 0]
        if dead:
            foes[:] = [f for f in foes if f.hp > 0]
            kills += [(f, f.who or heroes[0]) for f in dead]
        heroes[:] = [h for h in heroes if h.hp > 0]
        if aid:
            aid.step(t, heroes, foes)
        for h in [h for h in heroes if foes and h.hp + h.sh < (h.top + h.stop) * low]:
            if h.mate or aid and h.role in aid.due:
                continue                                # 동료는 영웅을 따른다. 물약을 보냈으면 조금 더 버틴다
            # 물러나는 동안 등 뒤에서 맞는다
            chase = [f for f in foes if f.mark is h and (f.hits_air if h.air else f.hits_ground)
                     and (f.speed > h.speed or f.rng > 60)][:6]
            for f in chase:
                for _ in range(max(1, int(FPS * 1.2 / f.cd))):
                    h.hit(f.dmg, f.hits, f.type)
            heroes.remove(h)
            if h.hp > 0:
                fled.append(h)
        if aid:                                         # 영웅이 빠지거나 죽으면 동료도 없다
            still = {h.role for h in heroes if not h.mate}
            heroes[:] = [h for h in heroes if h.role in still]
    return t / FPS, fled, kills


class Base:
    def __init__(self, design, stats, row, heads, home):
        self.row, self.id, places = row, row["id"], design["buildings"]
        self.far = math.dist(row["at"], home) * 1.2 * 32
        built = [name for name, n, *more in row["buildings"] if len(more) < 2 or more[1] <= heads for _ in range(n)]
        make = lambda name: Fighter(stats, {"unit": name, **places[name]}, name)
        self.guns = [f for f in map(make, built) if f.dmg]
        self.rest = [f for f in map(make, built) if not f.dmg]
        self.nest = make(row["nest"])
        self.cap = {s["foe"]: D.crowd(design, s["cap"], heads) for s in row["spawn"]}
        self.every = {s["foe"]: s["every"] / D.swell(design, heads) for s in row["spawn"]}
        self.have = {k: float(v) for k, v in self.cap.items()}
        self.disk = any(d["base"] == row["id"] for d in design["disks"])
        self.seen, self.wild = 0.0, T.on(design)

    def grow(self, now):
        if self.nest.hp > 0 and not self.wild:
            for k in self.have:
                self.have[k] = min(self.cap[k], self.have[k] + (now - self.seen) / self.every[k])
        self.seen = now

    @property
    def clear(self):
        return not self.guns and self.nest.hp <= 0 and not self.rest


def wares(design, buy):
    """buy 로 사는 것: (물건, 소모품인가)."""
    return [(g, g["safe"]) for g in O.goods(design) if buy in (BOTH, "supplies" if g["safe"] else "mates")]


class Run:
    """한 판. plan: 섞어, 공격만, 방어만, 강화없이, 돌격(처음 몸 그대로 안 물러나고 디스크부터), 배만(습격만 기다림).

    buy 는 선택 항목을 어떻게 사는지다: 없음, "supplies"·"mates"·"둘 다"(섞어 키우며 채워 둔다),
    뒤에 "만" 이 붙으면 강화는 안 하고 사기만 한다. skill 은 얼마나 조심하는 사람인지다."""

    def __init__(self, design, stats, team, plan, seed, buy=None, skill="조심"):
        self.low, self.safe, self.hand = SKILL[skill]
        self.g, self.stats, self.plan, self.rng = design, stats, plan, random.Random(seed)
        self.n, self.cls = len(team), team
        self.known = D.known_units()
        self.t, self.log = float(design["ship"]["choose_seconds"]) / 2, []
        self.xp, self.spent = [0.0] * self.n, [0] * self.n
        self.level = [{"attack": 0, "armor": 0} for _ in team]
        self.alive, self.hp = [True] * self.n, [1.0] * self.n
        self.bases = [Base(design, stats, b, self.n, design["ship"]["at"]) for b in design["bases"]]
        self.helped, self.taken, self.next_raid = self.t, 0, float(design.get("raid", {}).get("first", LIMIT * 2))
        self.when, self.away = {}, set()          # away: 다쳐서 먼저 돌아간 사람
        self.buy, self.only = (buy or "").removesuffix("만"), (buy or "").endswith("만")
        self.stock, self.mates, self.quiet = [{} for _ in team], [[] for _ in team], [0.0] * self.n
        self.used, self.called = 0, []      # called: 불러낸 병력 (사라질 때, 유닛)
        life = P.lives(design)
        self.left, self.life, self.down, self.fell = [life.get("count", 1) - 1] * self.n, life, set(), 0      # down: 동료를 기다리는 사람
        self.many = lambda n: D.crowd(design, n, self.n)
        self.bag, self.herd = 0, [float(self.many(r["cap"])) for r in P.roams(design)]
        self.room = T.spare(design, stats, self.n) if T.on(design) else {}
        self.loose, self.let = {}, self.t         # loose: 둥지에서 나와 맵을 돌아다니는 적

    def stage(self, i):
        return 0 if self.plan == "돌격" else sum(self.xp[i] >= x for x in self.g["growth"]["evolve"])

    def hero(self, i, hp=None):
        spec, lv = self.cls[i]["stages"][self.stage(i)], self.level[i]
        _, speed, _, reach, plate = self.known[spec["unit"]]
        h = Fighter(self.stats, spec, i, spec.get("bonus", 0) * lv["attack"], D.start_level(self.g) + lv["armor"] + plate, speed, reach)
        part = self.hp[i] if hp is None else hp
        h.hp, h.sh = h.top * part, h.stop * part
        return h

    def team(self, hp=None):
        crew = [self.hero(i, hp) for i in range(self.n) if self.alive[i] and i not in self.away and i not in self.down]
        # 아직 못 때리는 돕는 직업은 배에 남아 경험치를 받는다
        return [h for h in crew if h.dmg] or crew

    def spend(self):
        grow = self.g["growth"]
        for i in range(self.n):
            lv = self.level[i]
            points = min(grow["points"], int(self.xp[i] // grow["point_every"]))
            if self.buy:
                points = self.shop(i, points)
            while self.spent[i] < points:
                want = {"공격만": ["attack"], "방어만": ["armor"], "강화없이": [], "돌격": []}.get(self.plan, sorted(lv, key=lambda k: lv[k]))
                if not self.cls[i]["stages"][-1].get("damage"):
                    want = [k for k in want if k == "armor"]
                want = [k for k in want if lv[k] < grow[k]]
                if not want:
                    break
                lv[want[0]] += 1
                self.spent[i] += 1

    def shop(self, i, points):
        """선택 항목을 사고, 강화에 써도 되는 점수를 준다. 섞는 사람은 몇 번 강화한 뒤부터 하나씩 채워 둔다."""
        if not self.alive[i] or not (self.only or self.spent[i] >= .25 * D.usual(self.g)):
            return 0 if self.only else points
        for g, thing in wares(self.g, self.buy):
            have = lambda: self.stock[i].get(g["id"], 0) if thing else sum(k["id"] == g["id"] for k, _ in self.mates[i])
            while have() < (1 if thing and not self.only else g["max"]):
                if points - self.spent[i] < g["price"]:
                    return self.spent[i]                # 살 만큼 모을 때까지 아낀다
                self.spent[i] += g["price"]
                self.t += 3
                self.take(i, g, thing)
        return self.spent[i] if self.only else points

    def take(self, i, g, thing):
        if thing:
            self.stock[i][g["id"]] = self.stock[i].get(g["id"], 0) + 1
        else:
            self.mates[i].append((g, 1.0))

    def follower(self, spec, i, part=1.0):
        """곁에서 싸우는 것 하나. 방어는 사람 자리에 열려 있는 업그레이드의 시작 단계를 함께 받는다."""
        _, speed, _, reach, plate = self.known[spec["unit"]]
        opened = {u for c in self.g["classes"] for u in D.upgrades_of(self.stats, c)[1]}
        q = Fighter(self.stats, spec, i, 0, plate + D.start_level(self.g) * (self.stats[spec["unit"]]["armor_upgrade"] in opened), speed, reach)
        q.mate, q.hp, q.sh = True, q.top * part, q.stop * part
        q.juice = 200 if spec["unit"] == "Terran Medic" else 0
        return q

    def with_mates(self, crew, fresh=False):
        return crew + [self.follower(k, h.role, 1.0 if fresh else part) for h in crew for k, part in self.mates[h.role]]

    def home(self, base=None):
        self.away = set()
        if self.team() and base:
            self.walk(base)
        if self.down and len(self.down) < sum(self.alive):      # 남은 동료가 살리는 자리에 선다
            self.t += self.life["rescue"]["seconds"]
            self.down = set()
        for _ in range(self.bag):
            self.taken, self.bag = self.taken + 1, self.bag - 1
            self.when[f"디스크 {self.taken}"] = self.t
        self.hp = [1.0] * self.n
        self.mates = [[(k, 1.0) for k, _ in row] if ok else [] for row, ok in zip(self.mates, self.alive)]
        self.spend()
        self.t += 4
        self.help()

    def help(self):
        for i, c in enumerate(self.cls):
            if self.alive[i]:
                level = self.stage(i)
                self.xp[i] += M.drip(c, {"level": level, "spec": c["stages"][level]}) * (self.t - self.helped)
        self.helped = self.t

    def walk(self, base):
        self.t += base.far / min(h.speed for h in self.team()) / FPS

    def meet(self, base):
        """가는 길에 떠돌이 무리를 만난다. 물러나야 하면 True."""
        band = self.stray()
        if band:
            self.rng.shuffle(band)
            _, hurt = self.battle(band, self.low)
            for f in band:
                self.loose[f.role] += f.hp > 0
            if hurt:
                return True
        for k, row in enumerate(P.roams(self.g)):
            alive = "until" not in row or next(b for b in self.bases if b.id == row["until"]).nest.hp > 0
            self.herd[k] = min(self.many(row["cap"]), self.herd[k] + (self.t - getattr(self, "last", 0)) / row["every"] * D.swell(self.g, self.n)) if alive else self.herd[k]
            n = int(self.herd[k])
            if n and self.rng.random() < min(.8, base.far / 4 / FPS / row["leg"]):
                kills, hurt = self.battle([Fighter(self.stats, self.g["foes"][row["foe"]], row["foe"]) for _ in range(n)], self.low)
                self.herd[k] -= len(kills)
                if hurt:
                    self.last = self.t
                    return True
        self.last = self.t
        return False

    def stray(self):
        """둥지마다 하나씩 나와 돌아다니는 적 가운데 이번 길에 마주친 것. 반쯤 만나고 한 번에 여덟까지로 본다."""
        for b in self.bases if T.on(self.g) else ():
            if b.nest.hp > 0:
                for k, every in b.every.items():
                    self.loose[k] = min(self.room[k], self.loose.get(k, 0) + (self.t - self.let) / every)
        self.let, out = self.t, []
        for k in self.loose:
            n = min(8 - len(out), int(self.loose[k] * .5 + self.rng.random()), int(self.loose[k]))
            self.loose[k] -= n
            out += [Fighter(self.stats, self.g["foes"][k], k) for _ in range(n)]
        return out

    def battle(self, foes, low, limit=200.0, mend=0):
        heroes = self.team()
        crew = list(heroes)
        if self.buy:
            band = heroes = self.with_mates(crew)
            followers = [*zip(band[len(crew):], [k for h in crew for k, _ in self.mates[h.role]])]
            heroes += [q for end, q in self.called if end > self.t and q.hp > 0 and q.role in {h.role for h in crew}]
            took, fled, kills = fight(heroes, foes, self.rng, low, limit, Aid(self, max(low, .3) + .07), self.hand, mend)
            for h in crew:
                self.mates[h.role] = [(k, max(.01, (q.hp + q.sh) / (q.top + q.stop))) for q, k in followers if q.role == h.role and q.hp > 0 and h.hp > 0]
        else:
            took, fled, kills = fight(heroes, foes, self.rng, low, limit, None, self.hand, mend)
        self.t += took
        for f, who in kills:
            self.xp[who.role] += f.score
        for h in crew:
            self.hp[h.role] = max(0.0, (h.hp + h.sh) / (h.top + h.stop))
            if h.hp <= 0:
                self.fell += 1
                if self.left[h.role]:
                    self.left[h.role] -= 1
                    self.away.add(h.role)
                    self.t += self.life["seconds"] / self.n
                elif "rescue" in self.life:
                    self.down.add(h.role)
                else:
                    self.alive[h.role] = False
        if len(self.down) == sum(self.alive):
            self.alive = [False] * self.n               # 살려 줄 사람이 없다
        for i in range(self.n):                    # 진화하면 배에서 새 몸으로 나온다
            if self.alive[i] and self.hp[i] < 1 and self.stage(i) != self.was[i]:
                self.hp[i], self.was[i] = 1.0, self.stage(i)
                self.away.add(i)
        self.away |= {h.role for h in fled}
        # 힘의 반이 빠지면 모두 돌아간다. 그전에는 남은 사람끼리 이어 간다
        left = sum(h.hp + h.sh for h in self.team() if h.role not in self.away and h.dmg)
        return kills, bool(foes) or left < .4 * sum(h.top + h.stop for h in crew)

    def pull(self, base, n):
        out, size = [], n
        for foe in sorted(base.have, key=lambda k: self.g["foes"][k]["hp"]):
            while size and base.have[foe] >= 1 and len(out) < n:
                base.have[foe] -= 1
                out.append(Fighter(self.stats, self.g["foes"][foe], foe))
        return out

    def back(self, base, foes):
        for f in foes:
            if f.role in base.have:
                base.have[f.role] += 1

    def raze(self, base, low):
        """포탑 두셋을 한꺼번에 상대하고, 다 부순 뒤 나머지 건물을 부순다."""
        while base.guns:
            near = base.guns[:3]
            kills, hurt = self.battle(near, low)
            base.guns = [f for f in base.guns if f.hp > 0]
            if hurt:
                return True
        for what in [base.nest] + base.rest:
            if what.hp <= 0:
                continue
            armed = [h for h in self.with_mates(self.team()) if h.dmg]
            if not any(not h.mate for h in armed):
                return True
            rate = sum(max(.5, h.dmg - what.armor) * h.hits / h.cd * FPS for h in armed)
            self.t += what.hp / rate + 2
            what.hp = 0
            self.xp[self.rng.choice(armed).role] += what.score
        base.rest = []
        return False

    def visit(self, base, low, raze=True):
        self.walk(base)
        if self.meet(base):
            return
        base.grow(self.t)
        quota = 1.5 * sum(base.cap.values())       # 다시 나오는 것까지 다 잡으려 들면 끝이 없다
        while any(v >= 1 for v in base.have.values()) and quota > 0:
            foes = self.pull(base, 4 * len(self.team()))
            quota -= len(foes)
            _, hurt = self.battle(foes, low)
            self.back(base, foes)
            if hurt or not any(self.alive):
                return
            base.grow(self.t)
        if raze and self.raze(base, low):
            return
        if base.disk and not base.guns and self.can_take():
            base.disk = False
            if self.g["disk"].get("carry"):
                self.bag += 1
                return
            self.taken += 1
            self.when[f"디스크 {self.taken}"] = self.t

    def can_take(self):
        walk = [i for i in range(self.n) if self.alive[i] and i not in self.away | self.down and not D.flies(self.stats, self.cls[i])]
        return bool(walk) or any(self.alive)

    def trial(self, foes):
        """붙어 보고 얻는 감: 온전한 몸으로 상대해 보고 남는 체력."""
        crew = self.team(1.0)
        fight(self.with_mates(crew, True), foes, self.rng, 0, 90, None, self.hand)
        # 덜 큰 사람은 뒤로 빠지므로 일행 전체에 남은 체력으로 본다
        return sum(max(0, h.hp + h.sh) for h in crew) / sum(h.top + h.stop for h in crew)

    def risky(self, base):
        """(나온 적을 상대하고 남는 체력, 포탑 셋을 상대하고 남는 체력)."""
        foes = []
        for foe, cap in base.cap.items():
            foes += [Fighter(self.stats, self.g["foes"][foe], foe) for _ in range(cap)]
        flying = all(h.air for h in self.team())
        guns = [g for g in base.guns if g.hits_air or not flying][:3]
        return self.trial(foes[:4 * sum(self.alive)]), self.trial([copy.copy(g) for g in guns]) if guns else 1.0

    def pick(self):
        """버틸 만한 곳 가운데 한 번에 많이 버는 곳. 포탑이 버거우면 밖으로 나온 적만 잡는다."""
        best, grow = [], self.g["growth"]
        # 다 키웠으면 더 잡고 있을 까닭이 없다. 부수다 물러나도 부순 만큼은 남는다
        full = statistics.median_high(x for x, ok in zip(self.xp, self.alive) if ok) >= (max(grow["evolve"]) * 1.1 if grow["evolve"] else D.usual(self.g) * grow["point_every"])
        for b in self.bases:
            b.grow(self.t)
            if b.clear and not b.disk:
                continue
            safe, siege = self.risky(b)
            raze = safe > self.safe and (siege > self.safe * .67 or full)
            worth = sum(self.stats[self.g["foes"][k]["unit"]]["destroy_score"] * v for k, v in b.have.items())
            if raze:
                worth += sum(f.score for f in b.guns + b.rest) * .5 + b.nest.score * (b.nest.hp > 0) + 3000 * b.disk
                worth *= 1 + full
            best.append((safe > self.safe, worth / (60 + b.far / 60) if safe > self.safe else safe, b.id, b, raze))
        return max(best)[3:] if best else None

    def raid(self):
        """습격은 배에 있을 때 만나면 회복하며 잡는다. 집을 비웠으면 수비대가 상대한다."""
        if self.plan == "배만":
            for g in P.gates(self.g):
                armed = [h for h in self.team() if h.dmg]
                for foe, n in ((k, self.many(v)) for k, v in g["foes"].items()) if armed and self.t >= g.get("from", 0) else ():
                    self.t += n * self.g["foes"][foe]["hp"] / sum(h.rate() for h in armed)
                    for _ in range(n):
                        self.xp[self.rng.choice(armed).role] += self.stats[self.g["foes"][foe]["unit"]]["destroy_score"]
        for b in self.bases:
            if b.row.get("raid") is not None and b.nest.hp > 0 and self.t >= b.row["raid"]:
                b.grow(self.t)
                for foe in b.have:
                    n, b.have[foe] = int(b.have[foe]), 0.0
                    score = self.stats[self.g["foes"][foe]["unit"]]["destroy_score"]
                    hp = self.g["foes"][foe]["hp"]
                    armed = [h for h in self.team() if h.dmg]
                    if armed and self.plan == "배만":
                        self.t += n * hp / sum(h.rate() for h in armed)
                        for _ in range(n):
                            self.xp[self.rng.choice(armed).role] += score

    def last_stand(self):
        """다 모은 뒤의 끝맺음. 이기면 True."""
        f, ship = self.g["finale"], self.g["ship"]["at"]
        make = lambda herd: [Fighter(self.stats, self.g["foes"][k], k) for k, n in herd.items() for _ in range(self.many(n))]
        self.home()
        if f["kind"] == "instant":
            return True
        if f["kind"] == "boss":
            far = type("Spot", (), {"far": math.dist(f["at"], ship) * 1.2 * 32})
            speed = self.known[f["unit"]][1]
            boss, band = Fighter(self.stats, f, "boss", speed=speed), make(f.get("with", {}))
            while self.t < LIMIT and any(self.alive):
                self.walk(far)
                foes = [boss, *band]
                self.battle(foes, self.low)
                band = [q for q in band if q.hp > 0]
                if boss.hp <= 0:
                    self.when["끝판"] = self.t
                    return any(self.alive)
                self.home(far)
            return False
        if f["kind"] == "hold":
            foes = []
            for _ in range(math.ceil(f["seconds"] / f["every"])):
                foes += [q for _ in f["gates"] for q in make(f["waves"])]
                begin = self.t
                self.battle(foes, 0, f["every"], self.g["ship"]["heal"]["every"])
                foes = [q for q in foes if q.hp > 0]
                self.t, self.away = max(self.t, begin + f["every"]), set()
                if not any(self.alive):
                    return False
        self.when["끝판"] = self.t
        return True

    def play(self):
        self.was = [0] * self.n
        while self.t < LIMIT:
            if self.t >= self.next_raid:
                self.raid()
                self.next_raid = self.t - self.t % self.g["raid"]["every"] + self.g["raid"]["every"]
            if not any(self.alive):
                return "전멸"
            if self.taken == len(self.g["disks"]):
                return "이김" if self.last_stand() else "전멸" if not any(self.alive) else "못 끝냄"
            self.was = [self.stage(i) for i in range(self.n)]
            if self.plan == "배만":
                self.t = max(self.t + 1, self.next_raid)
                self.home()
                continue
            if self.plan == "돌격":
                base = next(b for b in self.bases if b.disk)
                self.visit(base, 0)
            elif not any(h.dmg for h in self.team()):
                self.t += 20                       # 돕는 직업은 배를 지키며 자란다
                self.home()
                continue
            else:
                base, raze = self.pick()
                self.visit(base, self.low, raze)
            for k in range(1, 1 + max(self.stage(i) for i in range(self.n))):
                self.when.setdefault(f"진화 {k}", self.t)
            if any(self.alive):
                self.home(base)
            self.log.append((round(self.t / 60, 1), base.id, [round(x) for x in self.xp],
                             [self.stage(i) + 1 for i in range(self.n)], [dict(v) for v in self.level], self.taken))
        return "못 끝냄"


def known(design):
    """모의로 잴 수 있는 직업."""
    return [c for c in design["classes"] if not M.vague(D.bodies(c))]


def teams(design, heads, k):
    """k 번째 판의 직업 조합. 돌아가며 모든 직업과 진화 갈래가 나온다. 모의가 못 재는 직업은 뺀다."""
    pool = [c for s in range(5) for c in known(design) if D.seats(c) > s]
    out = []
    for i in range(heads):
        ways = D.paths(pool[(k + i) % len(pool)])
        out.append(ways[(k // len(pool) + k + i) % len(ways)])
    return out


def kinds_of(design):
    """직업과 갈래를 한 번씩은 보는 판 수."""
    return min(14, max(10, len(known(design)) * max(len(D.paths(c)) for c in known(design))))


def series(design, stats, heads, plan, tries, first=0, buy=None, skill="조심"):
    out = []
    for k in range(tries):
        run = Run(design, stats, teams(design, heads, first + k), plan, 100 * heads + k, buy, skill)
        out.append((run.play(), run.t / 60, run))
    return out


def rate(rows):
    return sum(r[0] == "이김" for r in rows) / len(rows)


def pace(rows):
    won = [r[1] for r in rows if r[0] == "이김"]
    return statistics.median(won) if won else LIMIT / 60


def cost(rows):
    """한 번 이기기까지 드는 시간(분). 진 판에 쓴 시간도 든 것으로 친다."""
    return sum(r[1] for r in rows) / max(.5, sum(r[0] == "이김" for r in rows))


def steps(design, rows, heads):
    """진화와 디스크 사이의 시간. 한 곳에서 오래 막히거나 휙 지나가면 알린다. (문제, 숫자 줄)

    얼마나 길어도 되는지는 설계가 고른 판 길이를 따른다."""
    bad, table = [], {}
    most = design["aim"]["minutes"][1]
    high, stuck = max(10, most * .45), max(15, most * .7)
    names = [f"진화 {k}" for k in range(1, len(design["growth"]["evolve"]) + 1)]
    names += [f"디스크 {k}" for k in range(1, len(design["disks"]) + 1)] + ["끝판"]
    slow = {}
    for how, _, run in rows:
        if how != "이김":
            continue
        marks = sorted((t, names.index(k), k) for k, t in run.when.items())
        before = 0.0
        for t, _, name in marks:
            gap = (t - before) / 60
            table.setdefault(name, []).append(gap)
            if gap > stuck:
                slow.setdefault(name, []).append(f"{run.cls[0]['id']} {gap:.0f}분")
            before = t
    middle = {k: statistics.median(table[k]) for k in names if k in table}
    for name, gap in middle.items():
        fix = ("growth.evolve 의 그 점수를" if name.startswith("진화")
               else "디스크 기지의 spawn.cap 과 buildings 의 hp·damage 를")
        if gap > high:
            bad.append(f"{heads}인: '{name}' 까지 보통 {gap:.0f}분 막힙니다(기준 {high:.0f}분). {fix} 낮추세요")
    # 어려운 맵에서는 몇이 쓰러진 뒤 오래 헤매는 판이 섞인다
    spare = {"어려움": .3, "아주 어려움": .5}.get(design["aim"]["level"], 0) * len(rows)
    for name, who in slow.items():
        if len(who) > spare:
            bad.append(f"{heads}인: '{name}' 앞에서 {', '.join(who)} 막힙니다({stuck:.0f}분을 넘는 판이 {len(who)}판, {spare:.0f}판까지 됩니다). 그 직업의 그 무렵 "
                   "단계(classes[].stages)의 damage·bonus 를 올리세요. 진동형 무기는 건물에 4분의 1만 들어갑니다")
    return bad, f"{heads}인 단계 사이(분): " + ", ".join(f"{k} {v:.0f}" for k, v in middle.items())


def once(design, stats, team, base, xp, buy, seed, first=False):
    """온전한 몸의 일행이 기지 하나를 한 번 다녀온다. 적이 나오는 건물까지 부수고 디스크를 집으면 True.

    buy 가 있으면 그 항목을 하나씩 사고 남은 점수로만 강화한다. first 는 첫 몸, 강화 없이, 살 수 있는 수를
    모두 거저 들고, 죽을 때까지 싸우는 것이다."""
    run = Run(design, stats, team, "강화없이" if first else "섞어", seed, buy)
    run.xp, run.was, spot = [float(xp)] * run.n, [0] * run.n, next(b for b in run.bases if b.id == base)
    if first:
        run.stage = lambda i: 0
        for g, thing in wares(design, buy):
            for i in range(run.n * g["max"]):
                run.take(i % run.n, g, thing)
    else:
        run.was = [run.stage(i) for i in range(run.n)]
        for g, thing in wares(design, buy):
            for i in range(run.n):
                if g["price"] <= min(design["growth"]["points"], xp // design["growth"]["point_every"]) - run.spent[i]:
                    run.spent[i] += g["price"]
                    run.take(i, g, thing)
        run.buy = None
        run.spend()
        run.buy = buy
    run.visit(spot, 0 if first else .38)
    return spot.nest.hp <= 0 and not spot.disk and any(run.alive)


def judge_option(design, stats, buy, mine, idle=9):
    """선택 항목 하나: 첫 몸으로 센 기지를 못 뚫고, 그것만 사서는 못 이기고, 사서 나아지는 때가 있는지.

    idle 은 강화를 아예 안 할 때 걸리는 배수다. 강화가 덜 중요한 설계에서는 사기만 하는 것도 그만큼 덜 느리다."""
    bad, lines, heads, kinds = [], [], design["aim"]["heads"], kinds_of(design)
    name = "options" if buy == BOTH else f"options.{buy}"
    word = {"supplies": "소모품", "mates": "동료"}.get(buy, buy)
    disks = [d["base"] for d in design["disks"]]
    broke = [(c["id"], b) for c in known(design) if D.bodies(c)[0].get("damage") for b in disks
             if sum(once(design, stats, [D.paths(c)[0]], b, 0, buy, s, True) for s in range(4)) > 1]
    lines.append(f"{word} 가득 들고 첫 몸으로 디스크 기지 뚫기: {len(broke)}곳")
    if broke:
        bad.append(f"{name}: 첫 몸으로 {', '.join(f'{c}({b})' for c, b in broke)} 을 뚫습니다. max 를 줄이고 rest 나 디스크 기지의 포탑을 올리세요")
    rush = series(design, stats, heads, "돌격", 6, buy=buy)
    lines.append(f"{word} 사며 처음 몸으로 디스크부터: 이김 {sum(r[0] == '이김' for r in rush)}/{len(rush)}")
    if rate(rush) > PASS["rush"]:
        bad.append(f"{name}: 사기만 하면 처음 몸으로 디스크부터 쳐도 이깁니다. price 를 올리거나 max 를 줄이세요")
    same, floor = cost(mine), min(PASS["bought"], 1 + (idle - 1) / 2)
    for how, tail in ((f"{word} 섞어", ""), (f"{word}만", "만")):
        rows = series(design, stats, heads, "섞어", kinds, buy=buy + tail)
        lines.append(f"{how}: 이김 {sum(r[0] == '이김' for r in rows)}/{len(rows)}, 보통 {pace(rows):.0f}분, 한 번 이기는 데 안 살 때의 {cost(rows) / same:.2f}배")
        if tail and cost(rows) / same < floor:
            bad.append(f"{name}: 강화 없이 {word}만 사도 이기기 쉽습니다({cost(rows) / same:.2f}배, {floor:.2f}배는 넘어야 합니다). price 를 올리거나 hp 를 낮추세요")
        if not tail and pace(rows) < design["aim"]["minutes"][0] * .8:
            bad.append(f"{name}: 사면 {pace(rows):.0f}분 만에 끝납니다. price 를 올리세요")
    # 같은 경험치에서 하나씩 사고 갔을 때와 모두 강화하고 갔을 때를 견준다
    steps = [0, *design["growth"]["evolve"]]
    spots = [(a + b) // 2 for a, b in zip(steps, steps[1:])] + [int(steps[-1] * f) for f in (1, 1.2)]
    better = worse = tried = 0
    for k in range(len(known(design))):
        for b in design["bases"]:
            for xp in spots:
                plain, bought = (sum(once(design, stats, teams(design, heads, k), b["id"], xp, w, s) for s in range(2)) for w in (None, buy))
                tried += plain < 2 or bought < 2
                better, worse = better + (bought > plain), worse + (plain > bought)
    lines.append(f"같은 경험치로 한 번에 못 끝내는 자리 {tried}곳 가운데 {word} 사서 나아진 곳 {better}, 강화가 나은 곳 {worse}")
    # 조심하는 사람은 어차피 물러나니, 덤벙대는 사람에게 살길이 되는지도 본다
    rash = [cost(series(design, stats, heads, "섞어", kinds, buy=w, skill="덤벙")) for w in (None, buy)]
    lines.append(f"덤벙대는 사람이 {word} 사면: 한 번 이기는 데 안 살 때의 {rash[1] / rash[0]:.2f}배")
    if better < PASS["helps"] * tried and rash[1] > rash[0] * .85:
        bad.append(f"{name}: 사서 나아지는 때가 {better}/{tried} 뿐이고 덤벙대는 사람에게도 도움이 안 됩니다. price 를 낮추거나 세게 하세요")
    return bad, lines


def judge(design, stats) -> tuple[list[str], list[str]]:
    """(문제, 숫자 줄). 고른 난이도에 혼자, aim.heads 명, 가득 찬 인원이 모두 맞는지 본다. 길이와 나머지는 aim.heads 명으로 잰다."""
    if not known(design):
        return [], ["모든 직업이 마법을 거쳐 난이도를 못 쟀습니다. 게임에서 해 보고 수치를 맞추세요"]
    bad, lines, kinds = [], [], kinds_of(design)
    heads, level, (low, high) = design["aim"]["heads"], design["aim"]["level"], design["aim"]["minutes"]
    mine, wins = None, lambda rows: f"{sum(r[0] == '이김' for r in rows)}/{len(rows)}"
    easier = "foes·buildings 의 damage 나 hp, bases[].spawn[].cap 을 줄이거나 classes[].stages 를 세게 하세요"
    harder = "foes·buildings 의 damage 나 hp, bases[].spawn[].cap 을 올리거나 classes[].stages 를 약하게 하세요"
    crews, won = sorted({1, heads, design["players"]}), {}
    for h, (skill, (least, most)) in [(h, row) for h in crews for row in zip(SKILL, D.LEVELS[level])]:
        rows = series(design, stats, h, "섞어", kinds, skill=skill)
        won[h] = won.get(h, 0) + rate(rows)
        least -= ALONE * (h == 1 < heads)
        lines.append(f"{h}인, {skill}{'하는' if skill == '조심' else '대는' if skill == '덤벙' else ''} 사람: 이김 {wins(rows)}, 보통 {pace(rows):.0f}분, 한 판에 죽은 횟수 {statistics.mean(r[2].fell for r in rows):.1f}")
        if not least - .01 <= rate(rows) <= most + .01:
            lost = sorted({c["id"] for r in rows if r[0] != "이김" for c in r[2].cls})
            bad.append(f"고른 난이도 '{level}' 에 안 맞습니다. {skill} 쪽 {h}인이 {wins(rows)} 이깁니다(기준 {least:.0%}~{most:.0%}). "
                       + (easier + (f". 진 판의 직업: {', '.join(lost)}" if h == 1 else "") if rate(rows) < least else harder))
        mine = rows if h == heads else mine
    if 1 < heads and won[1] > won[heads] + SAME:
        bad.append(f"혼자가 {heads}명보다 쉽습니다(세 사람이 이긴 몫의 합 {won[1]:.1f}, {won[heads]:.1f}). crowd 의 배수를 낮추거나 bases[].spawn[].cap(혼자일 때의 수)을 올리세요")
    if any(r[0] == "이김" for r in mine):
        if pace(mine) < low:
            bad.append(f"{heads}인이 {pace(mine):.0f}분 만에 끝납니다(바란 길이 {low}~{high}분). foes·buildings 의 hp 나 growth.evolve 를 올리세요")
        elif pace(mine) > high:
            bad.append(f"{heads}인이 {pace(mine):.0f}분 걸립니다(바란 길이 {low}~{high}분). growth.evolve 나 buildings 의 hp 를 낮추세요")
        more, line = steps(design, mine, heads)
        bad += more
        lines.append(line)
    rows = series(design, stats, heads, "돌격", 6)
    lines.append(f"크지 않고 처음 몸으로 디스크부터: 이김 {wins(rows)}")
    if rate(rows) > PASS["rush"]:
        bad.append("처음 몸 그대로 디스크부터 쳐도 이깁니다. 디스크 기지의 spawn.cap 이나 buildings 의 damage 를 올리세요")
    plans = [("공격만", "foes 의 damage 를 올리거나 stages 의 bonus 를 줄이세요"), ("방어만", "foes·buildings 의 hp 나 stages 의 bonus 를 올리세요"),
             ("강화없이", "stages 의 bonus 나 growth.evolve 를 올리세요"), ("배만", "raid.every 를 늘리거나 bases[].raid 를 줄이세요")]
    skip = {"공격만", "방어만"} if "upgrade" in design.get("bend", {}) else set()
    if not design["growth"]["points"]:
        skip |= {"공격만", "방어만", "강화없이"}
    idle = 9
    for plan, advice in plans:
        if plan in skip or not any(r[0] == "이김" for r in mine):
            continue
        rows = series(design, stats, heads, plan, kinds)
        slow = cost(rows) / cost(mine)
        idle = slow if plan == "강화없이" else idle
        lines.append(f"{plan}: 이김 {wins(rows)}, 한 번 이기는 데 섞을 때의 {slow:.2f}배")
        if slow < PASS["slower"]:
            # 가만히 있어도 이기는 것만 막는다. 한쪽 강화만으로 되는 것은 취향이라 알려 주기만 한다
            (bad if plan == "배만" else lines).append(f"{'' if plan == '배만' else '알림: '}'{plan}' 해도 섞어 할 때와 다르지 않습니다({slow:.2f}배). {advice}")
    for buy in [*O.on(design)] + [BOTH] * (len(O.on(design)) > 1):
        more, extra = judge_option(design, stats, buy, mine, idle)
        bad += more
        lines += extra
    return bad, lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--heads", type=int)
    ap.add_argument("--plan", default="섞어")
    ap.add_argument("--tries", type=int, default=4)
    ap.add_argument("--skill", default="조심", choices=list(SKILL))
    ap.add_argument("--log", action="store_true")
    args = ap.parse_args()
    design, stats = D.load(args.design), D.unit_stats()
    if not args.heads:
        bad, lines = judge(design, stats)
        print("\n".join(lines + ["걸린 것: " + b for b in bad]))
        return bool(bad)
    for how, minutes, run in series(design, stats, args.heads, args.plan, args.tries, skill=args.skill):
        print(f"{how} {minutes:.0f}분 {[c['id'] for c in run.cls]} 점수 {[round(x) for x in run.xp]} 디스크 {run.taken}")
        if args.log:
            print("\n".join("   " + " ".join(map(str, row)) for row in run.log))
    return 0


if __name__ == "__main__":
    sys.exit(main())
