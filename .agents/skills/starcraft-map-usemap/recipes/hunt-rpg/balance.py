#!/usr/bin/env python3
"""한 판을 흉내 내어 난이도가 정한 범위 안인지, 한 가지 방법만으로 이기지는 않는지 잰다.

    python3 balance.py 설계.json [--heads 1] [--plan 섞어] [--tries 4] [--log]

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

STEP = 6                      # 한 걸음의 프레임 수
FPS = 23.81                   # Fastest
SPEED = {"Zerg Zergling": 5.5, "Zerg Hydralisk": 3.7, "Zerg Ultralisk": 5.1, "Protoss Zealot": 4.0,
         "Protoss Dragoon": 5.2, "Terran Marine": 4.0, "Terran Firebat": 4.0}      # 적은 업그레이드가 없다
FACTOR = {0: (1, 1, 1), 1: (.5, .75, 1), 2: (1, .5, .25), 3: (1, 1, 1), 4: (1, 1, 1)}      # 폭발·진동·일반
LIMIT = 150 * 60              # 이만큼 지나도 안 끝나면 못 깬 것으로 친다
# 기준. 근거는 NOTES.md 의 "최소 품질" 에 있다
PASS = {"win": .75, "minutes": (15, 75), "rush": .25, "slower": 1.15,
        "step": (3, 25), "stuck": 40}      # 단계 사이의 보통 시간, 한 판이라도 넘으면 안 되는 시간


class Fighter:
    __slots__ = ("name", "role", "hp", "top", "sh", "stop", "armor", "dmg", "hits", "cd", "rng", "speed", "size",
                 "type", "air", "hits_air", "hits_ground", "x", "y", "wait", "splash", "aim", "who", "mark", "still", "score")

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
        self.speed = 0 if self.still else speed or SPEED.get(spec["unit"], 4.5)
        self.size, self.type = max(1, s["size"]), gun["ground_dmg_type"] or 3
        self.air, self.splash, self.score = s["flyer"], gun["splash_outer"], s["destroy_score"]
        self.x = self.y = self.wait = 0
        self.aim = self.who = self.mark = None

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


def fight(heroes, foes, rng, low=.38, limit=200.0):
    """(걸린 초, 물러난 사람들, 잡은 것). 다친 사람만 빠지고, low 가 0 이면 끝까지 싸운다."""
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
        if t > limit * FPS:
            break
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
        for h in heroes:
            h.wait -= STEP
            if not h.dmg:
                continue
            if h.aim not in foes:
                h.aim = min(foes, key=lambda q: (q.x - h.x) ** 2 + (q.y - h.y) ** 2)
            f = h.aim
            dx, dy = f.x - h.x, f.y - h.y
            d = math.hypot(dx, dy)
            if d > h.rng + 22:
                k = min(1, h.speed * STEP / d)
                h.x += dx * k
                h.y += dy * k
            elif h.wait <= 0:
                f.hit(h.dmg, h.hits, h.type)
                f.who, h.wait = h, h.cd / .9           # 조작하느라 놓치는 몫
                if h.splash:
                    for o in foes:
                        if o is not f and math.hypot(o.x - f.x, o.y - f.y) <= 30:
                            o.hit(h.dmg * .4, 1, h.type)
        dead = [f for f in foes if f.hp <= 0]
        if dead:
            foes[:] = [f for f in foes if f.hp > 0]
            kills += [(f, f.who or heroes[0]) for f in dead]
        heroes[:] = [h for h in heroes if h.hp > 0]
        for h in [h for h in heroes if foes and h.hp + h.sh < (h.top + h.stop) * low]:
            # 물러나는 동안 등 뒤에서 맞는다
            chase = [f for f in foes if f.mark is h and (f.hits_air if h.air else f.hits_ground)
                     and (f.speed > h.speed or f.rng > 60)][:6]
            for f in chase:
                for _ in range(max(1, int(FPS * 1.2 / f.cd))):
                    h.hit(f.dmg, f.hits, f.type)
            heroes.remove(h)
            if h.hp > 0:
                fled.append(h)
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
        self.every = {s["foe"]: s["every"] / D.crowd(design, 1, heads) for s in row["spawn"]}
        self.have = {k: float(v) for k, v in self.cap.items()}
        self.disk = any(d["base"] == row["id"] for d in design["disks"])
        self.seen = 0.0

    def grow(self, now):
        if self.nest.hp > 0:
            for k in self.have:
                self.have[k] = min(self.cap[k], self.have[k] + (now - self.seen) / self.every[k])
        self.seen = now

    @property
    def clear(self):
        return not self.guns and self.nest.hp <= 0 and not self.rest


class Run:
    """한 판. plan: 섞어, 공격만, 방어만, 강화없이, 돌격(안 물러나고 디스크부터), 배만(습격만 기다림)."""

    def __init__(self, design, stats, team, plan, seed):
        self.g, self.stats, self.plan, self.rng = design, stats, plan, random.Random(seed)
        self.n, self.cls = len(team), team
        self.known = D.known_units()
        self.t, self.log = float(design["ship"]["choose_seconds"]) / 2, []
        self.xp, self.spent = [0.0] * self.n, [0] * self.n
        self.level = [{"attack": 0, "armor": 0} for _ in team]
        self.alive, self.hp = [True] * self.n, [1.0] * self.n
        self.bases = [Base(design, stats, b, self.n, design["ship"]["at"]) for b in design["bases"]]
        self.helped, self.taken, self.next_raid = self.t, 0, float(design["raid"]["first"])
        self.when, self.away = {}, set()          # away: 다쳐서 먼저 돌아간 사람

    def stage(self, i):
        return sum(self.xp[i] >= x for x in self.g["growth"]["evolve"])

    def hero(self, i, hp=None):
        spec, lv = self.cls[i]["stages"][self.stage(i)], self.level[i]
        _, speed, _, reach, plate = self.known[spec["unit"]]
        h = Fighter(self.stats, spec, i, spec.get("bonus", 0) * lv["attack"], D.START_LEVEL + lv["armor"] + plate, speed, reach)
        part = self.hp[i] if hp is None else hp
        h.hp, h.sh = h.top * part, h.stop * part
        return h

    def team(self, hp=None):
        crew = [self.hero(i, hp) for i in range(self.n) if self.alive[i] and i not in self.away]
        # 아직 못 때리는 돕는 직업은 배에 남아 경험치를 받는다
        return [h for h in crew if h.dmg] or crew

    def spend(self):
        grow = self.g["growth"]
        for i in range(self.n):
            lv = self.level[i]
            points = min(grow["points"], int(self.xp[i] // grow["point_every"]))
            while self.spent[i] < points:
                want = {"공격만": ["attack"], "방어만": ["armor"], "강화없이": []}.get(self.plan, sorted(lv, key=lambda k: lv[k]))
                if not self.cls[i]["stages"][-1].get("damage"):
                    want = [k for k in want if k == "armor"]
                want = [k for k in want if lv[k] < grow[k]]
                if not want:
                    break
                lv[want[0]] += 1
                self.spent[i] += 1

    def home(self, base=None):
        self.away = set()
        if base:
            self.walk(base)
        self.hp = [1.0] * self.n
        self.spend()
        self.t += 4
        self.help()

    def help(self):
        for i, c in enumerate(self.cls):
            if "support" in c and self.alive[i] and self.stage(i) + 1 in c["support"]["stages"]:
                self.xp[i] += c["support"]["xp"] * (self.t - self.helped)
        self.helped = self.t

    def walk(self, base):
        self.t += base.far / min(h.speed for h in self.team()) / FPS

    def battle(self, foes, low):
        heroes = self.team()
        crew = list(heroes)
        took, fled, kills = fight(heroes, foes, self.rng, low)
        self.t += took
        for f, who in kills:
            self.xp[who.role] += f.score
        for h in crew:
            self.hp[h.role] = max(0.0, (h.hp + h.sh) / (h.top + h.stop))
            if h.hp <= 0:
                self.alive[h.role] = False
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
            armed = [h for h in self.team() if h.dmg]
            if not armed:
                return True
            rate = sum(max(.5, h.dmg - what.armor) * h.hits / h.cd * FPS for h in armed)
            self.t += what.hp / rate + 2
            what.hp = 0
            self.xp[self.rng.choice(armed).role] += what.score
        base.rest = []
        return False

    def visit(self, base, low, raze=True):
        self.walk(base)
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
            self.taken += 1
            self.when[f"디스크 {self.taken}"] = self.t

    def can_take(self):
        walk = [i for i in range(self.n) if self.alive[i] and i not in self.away and not D.flies(self.stats, self.cls[i])]
        return bool(walk) or any(self.alive)

    def trial(self, foes):
        """붙어 보고 얻는 감: 온전한 몸으로 상대해 보고 남는 체력."""
        crew = self.team(1.0)
        fight(list(crew), foes, self.rng, 0, 90)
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
        full = statistics.median_high(x for x, ok in zip(self.xp, self.alive) if ok) >= max(grow["evolve"][-1], grow["points"] * grow["point_every"] * .8)
        for b in self.bases:
            b.grow(self.t)
            if b.clear and not b.disk:
                continue
            safe, siege = self.risky(b)
            raze = safe > .45 and (siege > .3 or full)
            worth = sum(self.stats[self.g["foes"][k]["unit"]]["destroy_score"] * v for k, v in b.have.items())
            if raze:
                worth += sum(f.score for f in b.guns + b.rest) * .5 + b.nest.score * (b.nest.hp > 0) + 3000 * b.disk
                worth *= 1 + full
            best.append((safe > .45, worth / (60 + b.far / 60) if safe > .45 else safe, b.id, b, raze))
        return max(best)[3:] if best else None

    def raid(self):
        """습격은 배에 있을 때 만나면 회복하며 잡는다. 집을 비웠으면 수비대가 상대한다."""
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

    def play(self):
        self.was = [0] * self.n
        while self.t < LIMIT:
            if self.t >= self.next_raid:
                self.raid()
                self.next_raid = self.t - self.t % self.g["raid"]["every"] + self.g["raid"]["every"]
            if self.taken == len(self.g["disks"]):
                return "이김"
            if not any(self.alive):
                return "전멸"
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
                self.visit(base, .38, raze)
            for k in range(1, 1 + max(self.stage(i) for i in range(self.n))):
                self.when.setdefault(f"진화 {k}", self.t)
            if any(self.alive):
                self.home(base)
            self.log.append((round(self.t / 60, 1), base.id, [round(x) for x in self.xp],
                             [self.stage(i) + 1 for i in range(self.n)], [dict(v) for v in self.level], self.taken))
        return "못 끝냄"


def teams(design, heads, k):
    """k 번째 판의 직업 조합. 돌아가며 모든 직업이 나온다."""
    c = design["classes"]
    return [c[(k + i) % len(c)] for i in range(heads)]


def series(design, stats, heads, plan, tries, first=0):
    out = []
    for k in range(tries):
        run = Run(design, stats, teams(design, heads, first + k), plan, 100 * heads + k)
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
    """진화와 디스크 사이의 시간. 한 곳에서 오래 막히거나 휙 지나가면 알린다. (문제, 숫자 줄)"""
    bad, table = [], {}
    low, high = PASS["step"]
    names = [f"진화 {k}" for k in range(1, len(design["growth"]["evolve"]) + 1)]
    names += [f"디스크 {k}" for k in range(1, len(design["disks"]) + 1)]
    slow = {}
    for how, _, run in rows:
        if how != "이김":
            continue
        marks = sorted((t, names.index(k), k) for k, t in run.when.items())
        before = 0.0
        for t, _, name in marks:
            gap = (t - before) / 60
            table.setdefault(name, []).append(gap)
            if gap > PASS["stuck"]:
                slow.setdefault(name, []).append(f"{run.cls[0]['id']} {gap:.0f}분")
            before = t
    middle = {k: statistics.median(table[k]) for k in names if k in table}
    for name, gap in middle.items():
        fix = ("growth.evolve 의 그 점수를" if name.startswith("진화")
               else "디스크 기지의 spawn.cap 과 buildings 의 hp·damage 를")
        if gap > high:
            bad.append(f"{heads}인: '{name}' 까지 보통 {gap:.0f}분 막힙니다(기준 {high}분). {fix} 낮추세요")
        elif name.startswith("진화") and gap < low:
            bad.append(f"{heads}인: '{name}' 까지 {gap:.0f}분 만에 지나갑니다(기준 {low}분). {fix} 올리세요")
    for name, who in slow.items():
        bad.append(f"{heads}인: '{name}' 앞에서 {', '.join(who)} 막힙니다(한 판이라도 {PASS['stuck']}분을 넘으면 안 됩니다). 그 직업의 그 무렵 "
                   "단계(classes[].stages)의 damage·bonus 를 올리세요. 진동형 무기는 건물에 4분의 1만 들어갑니다")
    return bad, f"{heads}인 단계 사이(분): " + ", ".join(f"{k} {v:.0f}" for k, v in middle.items())


def judge(design, stats) -> tuple[list[str], list[str]]:
    """(문제, 숫자 줄). 문제가 하나라도 있으면 맵을 내보내지 않는다."""
    bad, lines, kinds = [], [], len(design["classes"])
    low, high = PASS["minutes"]
    mine = {}
    for heads in sorted({1, min(2, design["players"]), design["players"]}):
        rows = series(design, stats, heads, "섞어", kinds)
        mine[heads] = rows
        lines.append(f"{heads}인: 이김 {sum(r[0] == '이김' for r in rows)}/{len(rows)}, 보통 {pace(rows):.0f}분")
        lost = sorted({r[2].cls[0]["id"] for r in rows if r[0] != "이김"})
        if rate(rows) < PASS["win"]:
            bad.append(f"{heads}인이 {len(rows)}판 중 {round(rate(rows) * len(rows))}판만 이깁니다"
                       + (f"(못 이긴 직업: {', '.join(lost)})" if heads == 1 else "")
                       + ". foes 의 damage 나 bases[].spawn[].cap 을 줄이거나 그 직업 stages 의 hp·damage 를 올리세요")
        elif pace(rows) < low:
            bad.append(f"{heads}인이 {pace(rows):.0f}분 만에 끝납니다. {low}분은 넘게, foes·buildings 의 hp 나 growth.evolve 를 올리세요")
        elif pace(rows) > high:
            bad.append(f"{heads}인이 {pace(rows):.0f}분 걸립니다. {high}분 안에 끝나게 growth.evolve 나 buildings 의 hp 를 낮추세요")
        if rate(rows) >= PASS["win"]:
            more, line = steps(design, rows, heads)
            bad += more
            lines.append(line)
    tries = min(4, kinds)
    rows = [r for h in {1, design["players"]} for r in series(design, stats, h, "돌격", tries)]
    lines.append(f"물러나지 않고 디스크부터: 이김 {sum(r[0] == '이김' for r in rows)}/{len(rows)}")
    if rate(rows) > PASS["rush"]:
        bad.append("물러나지 않고 디스크부터 쳐도 이깁니다. 디스크 기지의 spawn.cap 이나 buildings 의 damage 를 올리세요")
    for plan, advice in (("공격만", "foes 의 damage 를 올리거나 stages 의 bonus 를 줄이세요"),
                         ("방어만", "foes·buildings 의 hp 나 stages 의 bonus 를 올리세요"),
                         ("강화없이", "stages 의 bonus 나 growth.evolve 를 올리세요"),
                         ("배만", "raid.every 를 늘리거나 bases[].raid 를 줄이세요")):
        rows = [r for h in {1, min(2, design["players"])} for r in series(design, stats, h, plan, kinds)]
        same = [r for h in {1, min(2, design["players"])} for r in mine[h]]
        slow = cost(rows) / cost(same)
        lines.append(f"{plan}: 이김 {sum(r[0] == '이김' for r in rows)}/{len(rows)}, 한 번 이기는 데 섞을 때의 {slow:.2f}배")
        if slow < PASS["slower"]:
            bad.append(f"'{plan}' 해도 섞어 할 때와 다르지 않습니다({slow:.2f}배). {advice}")
    return bad, lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--heads", type=int)
    ap.add_argument("--plan", default="섞어")
    ap.add_argument("--tries", type=int, default=4)
    ap.add_argument("--log", action="store_true")
    args = ap.parse_args()
    design, stats = D.load(args.design), D.unit_stats()
    if not args.heads:
        bad, lines = judge(design, stats)
        print("\n".join(lines + ["걸린 것: " + b for b in bad]))
        return bool(bad)
    for how, minutes, run in series(design, stats, args.heads, args.plan, args.tries):
        print(f"{how} {minutes:.0f}분 {[c['id'] for c in run.cls]} 점수 {[round(x) for x in run.xp]} 디스크 {run.taken}")
        if args.log:
            print("\n".join("   " + " ".join(map(str, row)) for row in run.log))
    return 0


if __name__ == "__main__":
    sys.exit(main())
