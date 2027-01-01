"""설계대로 했을 때 이기는지 모의한다. 맵 없이 셈만 한다.

적은 한 번에 나온 무리째 길을 돈다. 사람은 길마다 자기 기지에서 가장 가까운 길가 한 곳을 지키고, 닿는 거리에 들어온 적만 때린다. 길이 여럿이면 부대를 똑같이 나눈다.
돈은 일꾼이 캐고, 손이 빠를수록(솜씨 0~1) 많이 짓고 뽑고 덜 남긴다. "필요한 솜씨" 는 겨우 이기는 솜씨다. 1 이면 아무리 잘해도 진다.
"""
import math
import random

import kit
from design import SKILLS

ORE_RATE, ORE_FULL = 1.05, 2.0        # 일꾼 하나가 1초에 캐는 미네랄, 미네랄 한 덩이에 붙어 제 몫을 하는 일꾼 수
GAS_RATE = 1.5                        # 가스 일꾼 하나가 1초에 캐는 가스. 한 곳에 셋까지
LARVA = 342 / kit.FRAMES              # 해처리 한 채가 라바 하나를 내는 시간(초)
HIT = .8                              # 이미 죽는 적을 또 때리는 것을 뺀 몫
LANE, PACK = 5, 1.3                   # 떼가 퍼지는 너비(타일)와 한 칸에 들어가는 마릿수
LONGEST = 7200                        # 모의를 그만두는 때(초)


class Foe:
    """적 한 종류를 어떤 유닛이 몇 대에 잡나."""

    def __init__(self, plan, name, hp, armor, speed):
        s = plan.stat(name)
        self.name, self.hp, self.armor = name, hp, armor
        self.size, self.air, self.speed = s["size"], s["flyer"], speed * kit.FRAMES * kit.CYCLE / 32     # 타일/바퀴


class Arm:
    def __init__(self, plan, race, name):
        a, d, s = kit.ARMS[name], plan.design["arms"][race][name], plan.stat(name)
        self.name, self.a, self.road, self.still = name, a, a.get("road", False), a.get("still", False)
        self.ore, self.gas = d["minerals"], d["gas"]
        if "base" in a:                              # 히드라에서 러커처럼 바뀌는 유닛은 앞 유닛 값도 든다
            self.ore += plan.design["arms"][race][a["base"]]["minerals"]
            self.gas += plan.design["arms"][race][a["base"]]["gas"]
        n = a.get("pair", 1)
        self.ore, self.gas, self.supply = self.ore * n, self.gas * n, s["supply"] / 2
        if a.get("twin"):                            # 라바 하나에서 두 마리가 나온다
            self.ore, self.gas = d["minerals"] / 2, d["gas"] / 2
        self.guns = {False: d["siege"] or d["damage"], True: d["air"] or d["damage"]}
        self.up = kit.ARM_UP.get(name)
        half, side = min(r.width for r in plan.rings) / 2, .5
        self.chord = {}
        for air in (False, True):
            r = a["reach"][air]
            if not r:
                self.chord[air] = 0
            elif self.road:
                self.chord[air] = a["chase"]
            else:                      # 길가에 서서 가운데로 흐르는 적에 닿는 길이. 조금 가까운 쪽과 먼 쪽을 평균한다
                self.chord[air] = sum(2 * math.sqrt(max(0, (r + .5) ** 2 - (half + side + off) ** 2)) for off in (-1.5, 0, 1.5)) / 3
        self.shots, self.known = kit.CYCLE * kit.FRAMES / a["beat"], {}

    def kill(self, foe, level):
        """한 번 쏴서 줄이는 적의 몫(1 이면 한 방)."""
        key = foe.name, foe.hp, level
        if key not in self.known:
            self.known[key] = self._kill(foe, level)
        return self.known[key]

    def _kill(self, foe, level):
        gun = self.guns[foe.air]
        if not gun or not self.chord[foe.air]:
            return 0
        kind = self.a.get("air_kind", self.a["kind"]) if foe.air else self.a["kind"]
        hits = self.a.get("air_hits", self.a.get("hits", 1)) if foe.air else self.a.get("hits", 1)
        one = max(.5, (gun[0] + gun[1] * level - foe.armor) * kit.SCALE[kind][foe.size - 1])
        if hits > 2:                   # 인터셉터와 미사일은 흩어져 맞는다
            return hits / math.ceil(foe.hp / one)
        return 1 / math.ceil(foe.hp / (one * hits))


class Purse:
    """한 사람의 살림. 부대는 {이름: 수}."""

    def __init__(self, plan, race, skill, only=None, lazy=False):
        self.p, self.race, self.s, self.d = plan, race, skill, plan.design
        self.arms = {n: plan.arm(race, n) for n in self.d["arms"][race] if "spell" not in kit.ARMS[n] and (only is None or n in only)}
        self.ore, self.gas = self.d["start"]["ore"], self.d["start"]["gas"]
        self.men, self.gasmen, self.supply_max, self.built, self.army = 4, 0, 9, {kit.HALL[race]: 1}, {}
        self.act, self.line, self.level, self.larva, self.lazy = 0, 0, {}, 3, lazy
        mines = plan.land.mines()
        self.patches, self.wells = (sum(len(m[k]) for m in mines) / len(mines) for k in (0, 1))
        self.score = {}

    def used(self):
        return self.men + self.gasmen + sum(n * self.arms[a].supply for a, n in self.army.items() if not self.arms[a].still)

    def pay(self, ore, gas, act):
        room = 1 + (1 - self.s) * .8                 # 서툴수록 돈을 남기고 늦게 쓴다
        if self.ore < ore * room or self.gas < gas or self.act < act:
            return False
        self.ore, self.gas, self.act = self.ore - ore, self.gas - gas, self.act - act
        return True

    def build(self, name):
        ore, gas = self.p.price(name)
        if name not in kit.MORPHS and self.race == "zerg":
            ore += self.p.price("Zerg Drone")[0]
        if not self.pay(ore, gas, 2):
            return False
        self.built[name] = self.built.get(name, 0) + 1
        return True

    def lacking(self, names):
        """아직 없는 건물 가운데 지금 지을 수 있는 것."""
        for n in sorted(kit.closure(names), key=lambda x: len(kit.closure([x]))):
            if n not in self.built and n != kit.SUPPLY[self.race]:
                return n
        return None

    def step(self, need, full=0):
        """트리거 한 바퀴. need: (땅, 하늘) 로 나올 적의 몫. full: 한도의 몇 할이 쌓였나. 많이 쌓이면 병력부터 뽑는다."""
        self.full = full
        dt, wells = kit.CYCLE, min(self.wells, self.built.get(kit.GAS[self.race], 0))
        self.ore += min(self.men, self.patches * ORE_FULL) * ORE_RATE * dt * (.75 + .25 * self.s)
        self.gas += min(self.gasmen, wells * 3) * GAS_RATE * dt
        while self.gasmen < 3 * wells and self.men > 6 and self.gas < 300:
            self.men, self.gasmen = self.men - 1, self.gasmen + 1
        if self.gas > 700 and self.gasmen:           # 가스가 남으면 미네랄로 돌린다
            self.men, self.gasmen = self.men + self.gasmen, 0
        self.act = min(12, self.act + (8 + 80 * self.s) / 60 * dt)
        halls = self.built[kit.HALL[self.race]]
        self.larva = min(3 * halls, self.larva + halls * dt / LARVA)
        slots = max(1, sum(self.built.get(b, 0) for b in self.makers()))
        self.line = min(slots * 5, self.line + slots * dt / self.d["works"]["unit_seconds"])
        for _ in range(12):
            if not self.spend(need):
                break

    def makers(self):
        return {a.a["need"][0] for a in self.arms.values() if not a.still}

    def spend(self, need):
        used, zerg = self.used(), self.race == "zerg"
        if zerg and self.larva < 1:                  # 저그는 라바가 막히면 해처리부터 늘린다
            hall = "Zerg Hatchery"
            if self.built[hall] < min(12, 1 + (self.men + self.gasmen) // 5) and self.ore > self.p.price(hall)[0] + self.p.price("Zerg Drone")[0] and self.men >= 4:
                self.men -= 1
                self.ore += self.p.price("Zerg Drone")[0]
                return self.build(hall)
        goal = min(58, round(self.patches * 1.8 + 3 * self.wells))
        if self.supply_max < 200 and used + 4 + self.s * 8 > self.supply_max and not (zerg and self.larva < 1):
            if not self.pay(*self.p.price(kit.SUPPLY[self.race]), 1):
                return False
            self.supply_max, self.larva = min(200, self.supply_max + 8), self.larva - zerg
            return True
        fighting = sum(self.army.values())
        if self.men + self.gasmen < (12 if self.full > .45 else goal if fighting >= 6 or self.full < .15 else 16) and used < 200:
            if zerg and self.larva < 1 or not self.pay(*self.p.price(kit.WORKER[self.race]), .3):
                return False
            self.larva -= zerg
            if self.gasmen < 3 * self.built.get(kit.GAS[self.race], 0) and self.gas < 300:
                self.gasmen += 1
            else:
                self.men += 1
            return True
        # 건물: 먼저 싼 병력 하나, 다음에 나머지를 차례로 연다
        order = sorted(self.arms.values(), key=lambda a: (len(kit.closure(a.a["need"])), a.ore))
        useful = [a for a in order if any(a.chord[air] and need[air] for air in (0, 1))] or order
        open_ = [a for a in useful if all(n in self.built for n in kit.closure(a.a["need"]) if n != kit.SUPPLY[self.race])]
        gassy = any(a.gas or any(self.p.price(b)[1] for b in kit.closure(a.a["need"])) for a in useful)
        if gassy and self.built.get(kit.GAS[self.race], 0) < self.wells and self.men >= 9:
            return self.build(kit.GAS[self.race])
        if len(open_) < len(useful) and (not open_ or fighting >= 6 + 6 * len(open_) and self.full < .5):
            b = self.lacking(next(a for a in useful if a not in open_).a["need"])
            if b and self.build(b):
                return True
            if not open_ or self.ore < 500:
                return False
        if not open_:
            return False
        if self.lazy and fighting >= 12:
            return False
        # 병력: 모자란 쪽을 가장 싸게 메우는 것
        rows = sorted(((self.gain(a, need), -i, a) for i, a in enumerate(open_)), key=lambda r: r[:2], reverse=True)
        best, a = rows[0][::2]
        if a.gas > self.gas:                         # 가스가 모자라면 당장 살 수 있는 것 가운데 쓸 만한 것
            best, a = next(((g, x) for g, _i, x in rows if x.gas <= self.gas and g > best * .25), (best, a))
        if best > 0 and self.want_level(open_) and self.ore > 250 and fighting >= 10:
            return True
        n = a.a.get("pair", 1)
        if best <= 0 or (not a.still and used + a.supply > 200):
            return False
        hatch = zerg and not a.still and "base" not in a.a
        if zerg and not a.still and self.larva < 1:
            return False
        if not zerg and not a.still and self.line < n:
            return self.ore > 350 and self.built.get(a.a["need"][0], 0) < 8 and self.build(a.a["need"][0])
        if a.still and self.army.get(a.name, 0) >= kit.STILLS or not self.pay(a.ore, a.gas, (1 if a.still else .3) * n + (0 if hatch or "base" not in a.a else .4)):
            return False
        if zerg and not a.still:
            self.larva -= 1 / a.a.get("twin", 1)
        elif not a.still:
            self.line -= n
        self.army[a.name] = self.army.get(a.name, 0) + 1
        return True

    def want_level(self, arms):
        for a in arms:
            now, u = self.level.get(a.up, 0), self.p.upgrade(a.up) if a.up is not None else {"levels": 0}
            if now >= u["levels"] or self.army.get(a.name, 0) < 5:
                continue
            _n, place, two, three = kit.UPGRADES[a.up]
            b = self.lacking([place] + ([two] if now >= 1 and two else []) + ([three] if now >= 2 and three else []))
            if b:
                return self.build(b)
            if self.pay(u["ore"] + u["more"] * now, u["gas"] + u["more"] * now, 1):
                self.level[a.up] = now + 1
                return True
        return False

    def power(self, a, air):
        """이 유닛 하나가 땅(하늘) 적에게 하는 몫. 예상되는 적의 평균으로 본다."""
        level = self.level.get(a.up, 0)
        if (a.name, air, level) not in self.score:
            foes = [f for f in self.p.foes.values() if f.air == air]
            one = sum(a.kill(f, level) for f in foes) / len(foes) if foes else 0
            self.score[a.name, air, level] = one * a.shots * a.chord[air] * (1 + a.a.get("area", 0) * .8) * (.5 if a.road else 1)
        return self.score[a.name, air, level]

    def gain(self, a, need):
        cost = a.ore + a.gas * 1.2 + a.supply * 12
        have = [sum(n * self.power(self.arms[k], air) for k, n in self.army.items()) for air in (False, True)]
        return sum(need[i] * self.power(a, bool(i)) / (have[i] + 3) for i in (0, 1)) / cost


class Mother:
    """산란하는 것 하나, 또는 가만히 있는 구멍 하나(row 가 없다)."""

    def __init__(self, plan, row, road, at):
        self.row, self.road, self.at = row, road, at
        self.speed = kit.QUEENS[row["unit"]] * 31 / 32 * (1 if row["way"] == "앞" else -1) if row else 0
        self.crush = row["crush"][0] / 2 if row and row["crush"] else None
        self.foe = Foe(plan, row["unit"], row["hp"], row["armor"], 0) if row and row["hp"] else None
        self.left = row["hp"] if self.foe else None
        self.stops = row["stops"] if row else None

    def resting(self, now):
        return bool(self.stops) and now % (self.stops["go"] + self.stops["rest"]) >= self.stops["go"]


def play(plan, race, people, skill, only=None, lazy=False, seed=0, trace=None):
    """(이겼나, 몇 초, 가장 많이 쌓인 몫, 단계가 시작된 때들). 모두 같은 종족, 같은 솜씨라고 본다."""
    rng = random.Random(f"{seed}-{race}-{people}")
    d, me, rings = plan.design, Purse(plan, race, skill, only, lazy), plan.rings
    times = {k: (rows or [1] * people)[people - 1] for k, rows in {"lay": None, "goal": None, "limit": None, **(d["headcount"] or {})}.items()}
    limit, win, lose, inc = d["lose"]["limit"] * times["limit"], d["win"], d["lose"]["seconds"], d["income"]
    # 지키는 곳: 사람마다, 길마다 하나. (길, 자리, 그날의 솜씨, 부대의 몫)
    posts = [(r, ring.nearest(b)[1], .75 + .25 * rng.random(), 1 / len(rings)) for b, _s in plan.land.bases[:people] for r, ring in enumerate(rings)]
    sources = {m["id"]: Mother(plan, m, m["road"], sum(rings[m["road"]].lengths[:m["from"]])) for m in plan.mothers}
    sources |= {name: Mother(plan, None, r, rings[r].nearest(at)[1]) for name, at, r in plan.mouths}
    stage, kills, worst, marks, since = 0, 0.0, 0.0, [0], 0
    packs, timers = [], {}                # [적, 자리, 수, 길]
    mine, reach = 0.0, max(max(a.chord.values()) for a in me.arms.values()) / 2
    purse, gained = list(inc["purse"]), 0.0
    for tick in range(int(LONGEST / kit.CYCLE)):
        now, alive = tick * kit.CYCLE, sum(q[2] for q in packs)
        while stage + 1 < len(plan.stages):
            s = plan.stages[stage + 1]["start"]
            if not (s["kills"] and kills >= s["kills"] * times["goal"] or s["seconds"] and now - since >= s["seconds"] or s["left"] is not None and now - since > 10 and alive <= s["left"]):
                break
            stage, since, timers = stage + 1, now, {}
            marks.append(round(now))
        for m in sources.values():
            if not m.resting(now):
                m.at = (m.at + m.speed) % rings[m.road].lap
        for i, lay in enumerate(plan.stages[stage]["lay"]):
            m = sources[lay["at"]]
            timers[i] = timers.get(i, 0) + 1
            b = lay["burst"]
            if timers[i] < lay["every"] or m.left is not None and m.left <= 0 or b and (now - since) % (b["on"] + b["off"]) >= b["on"] or lay["only"] and not m.resting(now):
                continue
            timers[i], kinds = 0, plan.units_of(lay)
            for u in kinds:
                packs.append([plan.foes[u], m.at, lay["count"] * times["lay"] / len(kinds), m.road])
        while purse and mine >= purse[0]["kills"]:
            row = purse.pop(0)
            keep = .3 + .7 * (1 - skill)                      # 잘하는 사람은 미리 써 둔다
            for k in ("ore", "gas"):
                setattr(me, k, max(0, getattr(me, k) + (row[k] if row[k] > 0 else row[k] * keep)))
        for row, count in ((inc["bounty"], mine), (inc["wage"], now)):
            if row and count // row["every"] > (count - (gained if row is inc["bounty"] else kit.CYCLE)) // row["every"] and count >= row["every"]:
                me.ore, me.gas = me.ore + row["ore"], me.gas + row["gas"]
        me.step(plan.need(stage), alive / limit)
        for q in packs:
            q[1] = (q[1] + q[0].speed) % rings[q[3]].lap
        before = kills
        for road, post, eff, part_ in posts:
            length = rings[road].lap
            danger = [m for m in sources.values() if m.crush is not None and m.road == road and (m.left is None or m.left > 0)]
            gap = min([min((m.at - post) % length, (post - m.at) % length) - m.crush - 3 - abs(m.speed) * (1.5 - skill) for m in danger] or [99])
            hit = any(min((m.at - post) % length, (post - m.at) % length) < m.crush for m in danger)
            prey = [m for m in sources.values() if m.left and m.left > 0 and m.road == road and min((m.at - post) % length, (post - m.at) % length) < reach]
            close = []                                   # 이번 바퀴에 닿을 만한 무리만 추린다
            for q in packs:
                if q[3] != road:
                    continue
                back = (q[1] - post) % length            # 방금 지나온 길이 닿는 곳과 겹치는지 잰다
                if back > length / 2:
                    back -= length
                if -reach < back < reach + q[0].speed:
                    close.append((q, back, q[0].speed))
            for name, n in list(me.army.items()):
                a, level = me.arms[name], me.level.get(me.arms[name].up, 0)
                if a.road and gap < 0:
                    if hit and rng.random() < .5:        # 못 피한 유닛은 부서진다
                        me.army[name] = n * (1 - .35 * (1 - skill) * part_ / people)
                    continue
                fire = n * part_ * a.shots * (.4 + .6 * skill) * eff
                for m in prey:                           # 큰 것이 지나가면 솜씨만큼 골라 쏜다
                    if a.chord[m.foe.air]:
                        aim = .15 + .5 * skill
                        m.left -= fire * aim * a.kill(m.foe, level) * m.foe.hp
                        fire *= 1 - aim
                        if m.left <= 0:
                            prize = m.row["prize"] or {}
                            me.ore, me.gas, kills = me.ore + prize.get("ore", 0), me.gas + prize.get("gas", 0), kills + 1
                near, total = [], 0.0
                for q, back, v in close:
                    w = a.chord[q[0].air] / 2
                    if not w or q[2] <= 0:
                        continue
                    part = min(back, w) - max(back - v, -w)
                    if part > 0:
                        part = min(1, part / v)
                        near.append((q, part))
                        total += q[2] * part
                if not total:
                    continue
                # 떼는 길 폭 가운데 LANE 타일에 퍼져 가고 한 칸에 PACK 마리까지만 들어간다. 넘치면 줄이 길어져 그만큼 오래 지나간다
                room = max(a.chord[False], a.chord[True]) * LANE * PACK
                here = min(total, room)
                many = min(here, 1 + here / room * PACK * a.a.get("area", 0))
                shots = fire * many * HIT * total / here
                for q, part in near:
                    dead = min(q[2] * part, shots * q[2] * part / total * a.kill(q[0], level))
                    q[2] -= dead
                    kills += dead
        gained = (kills - before) / people
        mine += gained
        packs = [q for q in packs if q[2] > .05]
        alive = sum(q[2] for q in packs)
        worst = max(worst, alive / limit)
        if trace is not None and tick % 24 == 0:
            trace.append((round(now), stage, round(alive), round(kills), round(me.ore), round(me.gas), me.men + me.gasmen, {k: round(n) for k, n in me.army.items()}))
        done = [x for x in (win["kills"] and kills >= win["kills"] * times["goal"], win["survive"] and now >= win["survive"],
                            win["mothers"] and all(m.left is not None and m.left <= 0 for m in sources.values() if m.row)) if x is not None and x != 0 or x is False]
        if done and (all(done) if win["need"] == "all" else any(done)):
            return True, now, worst, marks
        if alive >= limit or lose and now >= lose:
            return False, now, worst, marks
    return False, LONGEST, worst, marks


def mixes(plan, race):
    """사람이 할 만한 조합: 다 섞기, 그리고 땅에 좋은 것 둘과 하늘에 좋은 것 둘에서 하나씩 고른 짝."""
    rows = worth(plan)[race]
    best = [sorted((n for n in rows if rows[n][i]), key=lambda n: -rows[n][i])[:2] for i in (0, 1)]
    pairs = {tuple(sorted({g, a} | {kit.ARMS[n]["base"] for n in (g, a) if "base" in kit.ARMS[n]})) for g in best[0] for a in best[1]}
    return [None] + sorted(p for p in pairs if len(p) > 1)


def needed(plan, race, people, only=None, seeds=(0, 1)):
    """겨우 이기는 솜씨(0~1). 아무리 잘해도 지면 1.05. only 를 안 주면 할 만한 조합 가운데, "any" 면 한 가지만 뽑는 것까지 넣어 가장 쉬운 것."""
    return best_way(plan, race, people, only, seeds)[0]


def best_way(plan, race, people, only=None, seeds=(0, 1)):
    """(필요한 솜씨, 첫 판에서 가장 쉬웠던 조합)."""
    alone = [(n,) for n, w in worth(plan)[race].items() if any(w)] if only == "any" else []
    ways, total, first = [only] if only and only != "any" else mixes(plan, race) + alone, 0, None
    for seed in seeds:
        best = 1.05
        for way in ways:
            if not play(plan, race, people, min(1, best - .03), way, seed=seed)[0]:
                continue
            low, high = 0.0, min(1, best - .03)
            while high - low > .04:
                mid = (low + high) / 2
                if play(plan, race, people, mid, way, seed=seed)[0]:
                    high = mid
                else:
                    low = mid
            best = high
            if seed == seeds[0]:
                first = way
        total += max(0, best)
    return total / len(seeds), first


# --- 판정 ---

def _job(job):
    plan, race, people, only, seeds = job
    return best_way(plan, race, people, only, seeds)


def run(plan, jobs, ways=False):
    """일을 둘로 나눠 돌린다. 세션 여럿이 한 컴퓨터를 쓰므로 둘을 넘기지 않는다."""
    import multiprocessing
    with multiprocessing.get_context("spawn").Pool(2) as pool:
        got = pool.map(_job, [(plan, *j) for j in jobs], chunksize=1)
    return got if ways else [v for v, _way in got]


def span(plan):
    """설계가 고른 난이도: 필요한 솜씨의 [낮게, 높게]."""
    skill = plan.design["difficulty"]["skill"]
    return SKILLS[skill] if isinstance(skill, str) else tuple(skill)


def tune(plan):
    """난이도를 맞춘다. 적의 체력을 한꺼번에 옮겨 세 종족의 평균을 가운데로 보내고, 종족마다 피해를 옮겨 셋을 나란히 한다.

    plan.design 을 고치고 (체력에 곱한 수, 종족마다 피해에 곱한 수) 를 돌려준다."""
    goal, d, races = sum(span(plan)) / 2, plan.design, plan.races
    hps = {n: f["hp"] for n, f in d["foes"].items()}
    bigs = [(m, m["hp"]) for m in plan.mothers if m["hp"]]
    guns = {(r, n, k): list(a[k]) for r, rows in d["arms"].items() for n, a in rows.items() for k in ("damage", "air", "siege") if a[k]}

    def gap(times, force):
        for n, f in d["foes"].items():
            f["hp"] = plan.foes[n].hp = max(1, round(hps[n] * times))
        for m, hp in bigs:
            m["hp"] = max(1, min(9999, round(hp * times)))
        for (r, n, k), v in guns.items():
            d["arms"][r][n][k] = [max(1, round(v[0] * force[r])), max(1, round(v[1] * force[r])) if v[1] else 0]
        plan._arms = {}
        return run(plan, [(r, plan.people, "any", (0, 1)) for r in races])
    low, high, even = .15, 12.0, dict.fromkeys(races, 1.0)
    for _ in range(5):
        mid = math.sqrt(low * high)
        low, high = (mid, high) if sum(gap(mid, even)) / len(races) < goal else (low, mid)
    times = math.sqrt(low * high)
    lows, highs = dict.fromkeys(races, .4), dict.fromkeys(races, 2.5)
    near = {}                                         # 종족마다 바라는 난이도에 가장 가까웠던 값. 모의가 매끈하지 않아 마지막 값이 늘 가장 좋지는 않다
    for _ in range(6):
        mids = {r: math.sqrt(lows[r] * highs[r]) for r in races}
        for r, v in zip(races, gap(times, mids)):
            near[r] = min(near.get(r, (9, 1)), (abs(v - goal), mids[r]))
            if v < goal:                              # 쉬우면 피해를 내린다
                highs[r] = mids[r]
            else:
                lows[r] = mids[r]
    force = {r: near[r][1] for r in races}
    gap(times, force)
    return times, force


def judge(plan):
    """(거절할 것, 알릴 것, 보고 글). 설계가 고른 난이도와 길이에 맞는지 본다. 사람 수는 설계가 정한 difficulty.people 하나로만 잰다."""
    bad, look, text, d, n = [], [], [], plan.design, plan.people
    low, high = span(plan)
    jobs = [(r, n, None, (0, 1)) for r in plan.races]
    mono = [(r, n, (a,), (0,)) for r in plan.races for a in d["arms"][r] if "spell" not in kit.ARMS[a]]
    both = run(plan, jobs + mono, ways=True)
    mix, how = {j[0]: v for j, (v, _w) in zip(jobs, both)}, {j[0]: w for j, (_v, w) in zip(jobs, both)}
    # 섞는 것보다 한 가지만 뽑는 것이 쉬우면 그것이 이 맵의 진짜 난이도다
    hard = {r: min([mix[r]] + [v for j, (v, _w) in list(zip(jobs + mono, both))[len(jobs):] if j[0] == r]) for r in plan.races}
    word = lambda v: "못 이김" if v > 1 else f"{v:.2f}"
    text.append(f"필요한 솜씨({n}명, 0 처음 하는 사람, 1 아주 잘하는 사람. 설계가 바라는 폭 {low}~{high})")
    text.append("  " + ", ".join(f"{kit.RACE_KO[r]} {word(hard[r])}" for r in plan.races))
    for r, v in hard.items():
        if v > high:
            _won, when, _worst, marks = play(plan, r, n, high, how[r])
            bad.append(f"{kit.RACE_KO[r]}: 설계가 고른 난이도보다 어렵습니다(필요한 솜씨 {word(v)}, 바라는 폭 {low}~{high}). 솜씨 {high} 이면 {len(marks)}번째 단계, {when:.0f}초에 집니다. "
                       f"앞 단계에서 지면 부대를 갖출 틈이 없는 것이니 그 앞 단계를 늘리거나 count 를 줄이세요. 뒤에서 지면 --tune 으로 맞추거나, arms.{r} 의 값을 내리거나 피해를 올리거나, lose.limit 을 올리세요")
        elif v < low - .01:
            bad.append(f"{kit.RACE_KO[r]}: 설계가 고른 난이도보다 쉽습니다(필요한 솜씨 {word(v)}, 바라는 폭 {low}~{high}). --tune 으로 맞추거나, arms.{r} 의 값을 올리거나 피해를 내리거나, lose.limit 을 내리세요")
    if n > 1:
        alone = {r: play(plan, r, 1, 1.0, how[r])[0] for r in plan.races}
        text.append("혼자서 아주 잘하면: " + ", ".join(f"{kit.RACE_KO[r]} {'깰 수 있음' if v else '못 깸'}" for r, v in alone.items()))
        if not any(alone.values()):
            look.append("혼자서는 아주 잘해도 모의로는 못 깹니다. 시작과 진행은 되고 끝에는 집니다. 혼자 할 사람이 있으면 difficulty.people 을 낮추세요")
    ours = plan.unit_sum()
    text.append("맵의 유닛이 가장 많을 때: 적 {} + 우리 편 {} + 나머지 {} = {} (게임 한도 {})".format(*ours, kit.CAP))
    text.append("한 가지만 뽑을 때 필요한 솜씨")
    for r in plan.races:
        rows = [(j[2][0], v) for j, (v, _w) in list(zip(jobs + mono, both))[len(jobs):] if j[0] == r]
        text.append(f"  {kit.RACE_KO[r]}: " + ", ".join(f"{d['arms'][r][a]['name'] or a.split(' ', 1)[1]} {word(v)}" for a, v in rows))
        for a, v in rows:
            if len(rows) > 1 and v < .5 and v < mix[r] + .05:
                look.append(f"arms.{r}.{a}: 이것만 뽑아도 섞은 것만큼 잘 막습니다({word(v)}, 섞으면 {word(mix[r])}). 고를 맛을 주려면 값을 올리거나 피해를 내리세요")
    table = worth(plan)
    top = [max(w[i] for rows in table.values() for w in rows.values()) or 1 for i in (0, 1)]
    text.append("같은 돈으로 잡는 몫(땅/하늘, 가장 좋은 것이 100)")
    for r in plan.races:
        text.append(f"  {kit.RACE_KO[r]}: " + ", ".join(f"{a.split(' ', 1)[1]} {w[0] / top[0] * 100:.0f}/{w[1] / top[1] * 100:.0f}" for a, w in table[r].items()))
        best = [max(x[i] for x in table[r].values()) for i in (0, 1)]
        for name, w in table[r].items():
            share = max(w[i] / best[i] if best[i] else 0 for i in (0, 1))
            if share < .3:
                look.append(f"arms.{r}.{name}: 같은 돈으로 다른 유닛의 {share:.0%} 밖에 못 잡습니다. 다른 쓸모가 없으면 아무도 안 뽑습니다")
    first = next(s["lay"][0] for s in plan.stages if s["lay"])
    weak = plan.foes[plan.units_of(first)[0]]
    for r in plan.races:
        hits = min(((round(1 / a.kill(weak, 0)), a.name) for a in (plan.arm(r, x) for x in table[r]) if a.kill(weak, 0)), default=(0, ""))
        if hits[0] > 6:
            look.append(f"foes.{weak.name}: 처음 나오는 적인데 {kit.RACE_KO[r]}의 가장 센 유닛({hits[1]})도 {hits[0]}번 때려야 죽습니다. 떼를 쓸어 담는 맛이 줄어듭니다")
    for i, word_ in enumerate(("땅", "하늘")):
        tops = {r: max(w[i] for w in table[r].values()) for r in plan.races}
        big, small = max(tops, key=tops.get), min(tops, key=tops.get)
        if tops[big] > tops[small] * 4:
            look.append(f"arms: {word_} 적을 잡는 힘이 같은 돈으로 {kit.RACE_KO[big]}가 {kit.RACE_KO[small]}의 {tops[big] / max(tops[small], 1e-9):.1f}배입니다. 저그는 라바가 모자라 조금 높아도 됩니다")
        idle = [r for r in plan.races if play(plan, r, n, min(1, hard[r] + .05), lazy=True)[0]] if i == 0 else []
        for r in idle:
            (look if low < .15 else bad).append(f"{kit.RACE_KO[r]}: 병력 열두 기만 뽑고 손을 놓아도 이깁니다. 뒤 단계를 더 세게 하세요")
    r = sorted(plan.races, key=lambda x: mix[x])[len(plan.races) // 2]
    for more in (.1, .2, .3):                        # 겨우 이기는 사람보다 조금 나은 사람의 한 판
        won, seconds, worst, marks = play(plan, r, n, min(1, mix[r] + more), how[r])
        if won:
            break
    cuts = [b - a for a, b in zip(marks, marks[1:] + [seconds])]
    short, long_ = d["difficulty"]["minutes"]
    text.append(f"{n}명 한 판 {seconds / 60:.1f}분(바라는 길이 {short}~{long_}분), 가장 많이 쌓였을 때 한도의 {worst:.0%}, 단계마다 {[round(c) for c in cuts]}초")
    if not won:
        bad.append("필요한 솜씨보다 더 잘해도 질 때가 있어 한 판의 길이를 못 쟀습니다. 난이도를 먼저 맞추세요")
    elif not short <= seconds / 60 <= long_:
        bad.append(f"한 판이 {seconds / 60:.1f}분입니다. difficulty.minutes({short}~{long_}분)에 맞게 win 이나 단계의 start, count·every 를 고치세요")
    if won and len(cuts) < len(plan.stages):
        look.append(f"{len(cuts)}번째 단계에서 이겨 뒤 단계가 안 나옵니다")
    look += [f"stages[{i}]: {c:.0f}초 걸립니다. {'글을 읽기도 전에 지나갑니다' if c < 25 else '같은 것이 오래 이어집니다'}" for i, c in enumerate(cuts) if won and not 25 <= c <= 360]
    if won and worst < .35:
        look.append(f"한도의 {worst:.0%} 까지밖에 안 쌓입니다. 질 것 같은 고비가 없습니다")
    return bad, look, "\n".join(text)


def worth(plan):
    """종족마다 유닛이 같은 돈으로 땅과 하늘의 떼를 잡는 몫."""
    out = {}
    for r in plan.races:
        me = Purse(plan, r, .6)
        out[r] = {a.name: [me.power(a, air) / max(1, a.ore + a.gas * 1.2 + a.supply * 12) for air in (False, True)] for a in me.arms.values()}
    return out
