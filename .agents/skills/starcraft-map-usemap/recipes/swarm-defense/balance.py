"""설계대로 했을 때 이기는지 모의한다. 맵 없이 셈만 한다.

적은 한 번에 나온 무리째 길을 돈다. 사람은 자기 기지 앞 길가 한 곳을 지키고, 닿는 거리에 들어온 적만 때린다.
돈은 일꾼이 캐고, 손이 빠를수록(솜씨 0~1) 많이 짓고 뽑고 덜 남긴다. "필요한 솜씨" 는 겨우 이기는 솜씨다. 1 이면 아무리 잘해도 진다.
"""
import math
import random

import kit

ORE_RATE, ORE_FULL = 1.05, 2.0        # 일꾼 하나가 1초에 캐는 미네랄, 미네랄 한 덩이에 붙어 제 몫을 하는 일꾼 수
GAS_RATE = 1.5                        # 가스 일꾼 하나가 1초에 캐는 가스. 한 곳에 셋까지
LARVA = 342 / kit.FRAMES              # 해처리 한 채가 라바 하나를 내는 시간(초)
HIT = .8                              # 이미 죽는 적을 또 때리는 것을 뺀 몫
LANE, PACK = 5, 1.3                   # 떼가 퍼지는 너비(타일)와 한 칸에 들어가는 마릿수
LEAST, MOST = .25, .62                # 필요한 솜씨가 이 사이여야 한다(제대로 섞어 뽑을 때)


class Foe:
    """적 한 종류를 어떤 유닛이 몇 대에 잡나."""

    def __init__(self, plan, name):
        d, s = plan.design["foes"][name], plan.stat(name)
        self.name, self.hp, self.armor = name, d["hp"], d.get("armor", 0)
        self.size, self.air, self.speed = s["size"], s["flyer"], kit.FOES[name] * kit.FRAMES * kit.CYCLE / 32     # 타일/바퀴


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
        self.guns = {False: d.get("siege", d.get("damage")), True: d.get("air", d.get("damage"))}
        self.up = kit.ARM_UP.get(name)
        half, side = plan.road_width / 2, .5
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
        self.arms = {n: plan.arm(race, n) for n in self.d["arms"][race] if only is None or n in only}
        self.ore, self.gas = self.d["start"]["ore"], self.d["start"]["gas"]
        self.men, self.gasmen, self.supply_max, self.built, self.army = 4, 0, 9, {kit.HALL[race]: 1}, {}
        self.act, self.line, self.level, self.larva, self.lazy = 0, 0, {}, 3, lazy
        self.patches, self.wells = plan.mines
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
        dt, wells = kit.CYCLE, self.built.get(kit.GAS[self.race], 0)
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
        goal = min(58, round(self.patches * 1.8) + 3 * self.wells)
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
            self.larva -= 1
        elif not a.still:
            self.line -= n
        self.army[a.name] = self.army.get(a.name, 0) + 1
        return True

    def want_level(self, arms):
        u = self.d["upgrades"]
        for a in arms:
            now = self.level.get(a.up, 0)
            if a.up is None or now >= u["levels"] or self.army.get(a.name, 0) < 5:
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


def play(plan, race, people, skill, only=None, lazy=False, seed=0, trace=None):
    """(이겼나, 몇 초, 가장 많이 쌓인 몫, 단계가 시작된 때들). 모두 같은 종족, 같은 솜씨라고 본다."""
    rng = random.Random(f"{seed}-{race}-{people}")
    d, me, length = plan.design, Purse(plan, race, skill, only, lazy), plan.lap
    posts, limit, goal = plan.posts[:people], d["limit"][people - 1], d["goal"][people - 1]
    nest, step, stage, kills, worst, marks = 0.0, plan.queen_step, 0, 0.0, 0.0, [0]
    packs, timers = [], {}                # [적, 자리, 수, 다친 몫]
    clock, half = d["clock"] / kit.CYCLE, d["queen"]["crush"][0] / 2
    share = [.75 + .25 * rng.random() for _ in posts]
    mine, reach = 0.0, max(max(a.chord.values()) for a in me.arms.values()) / 2
    purse = list(d["purse"])
    for tick in range(int(3600 / kit.CYCLE)):
        # 단계
        while stage + 1 < len(plan.stages) and (tick >= clock if stage == 0 else kills >= plan.stages[stage + 1]["from"] * goal):
            stage += 1
            marks.append(round(tick * kit.CYCLE))
        nest = (nest + step) % length
        for i, lay in enumerate(plan.stages[stage]["lay"]):
            timers[i] = timers.get(i, 0) + 1
            if timers[i] >= lay["every"]:
                timers[i] = 0
                packs.append([plan.foes[lay["unit"]], nest, lay["count"] * people, 0.0])
        while purse and mine >= purse[0]["kills"]:
            row = purse.pop(0)
            keep = .3 + .7 * (1 - skill)                      # 잘하는 사람은 미리 써 둔다
            for k in ("ore", "gas"):
                cut = row.get(k, 0)
                setattr(me, k, max(0, getattr(me, k) + (cut if cut > 0 else cut * keep)))
        me.step(plan.need(stage), sum(q[2] for q in packs) / limit)
        for q in packs:
            q[1] = (q[1] + q[0].speed) % length
        before = kills
        for post, eff in zip(posts, share):
            gap = min((nest - post) % length, (post - nest) % length)
            close = []                                   # 이번 바퀴에 닿을 만한 무리만 추린다
            for q in packs:
                back = (q[1] - post) % length            # 방금 지나온 길이 닿는 곳과 겹치는지 잰다
                if back > length / 2:
                    back -= length
                if -reach < back < reach + q[0].speed:
                    close.append((q, back, q[0].speed))
            for name, n in list(me.army.items()):
                a = me.arms[name]
                if a.road and gap < half + 3 + step * (1.5 - skill):
                    if gap < half and rng.random() < .5:      # 못 피한 유닛은 부서진다
                        me.army[name] = n * (1 - .35 * (1 - skill) / people)
                    continue
                if not close:
                    continue
                level = me.level.get(a.up, 0)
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
                shots = n * a.shots * (.4 + .6 * skill) * eff * many * HIT * total / here
                for q, part in near:
                    dead = min(q[2] * part, shots * q[2] * part / total * a.kill(q[0], level))
                    q[2] -= dead
                    kills += dead
        mine += (kills - before) / people
        packs = [q for q in packs if q[2] > .05]
        alive = sum(q[2] for q in packs)
        worst = max(worst, alive / limit)
        if trace is not None and tick % 24 == 0:
            trace.append((round(tick * kit.CYCLE), stage, round(alive), round(kills), round(me.ore), round(me.gas), me.men + me.gasmen, {k: round(n) for k, n in me.army.items()}))
        if alive >= limit:
            return False, tick * kit.CYCLE, worst, marks
        if kills >= goal:
            return True, tick * kit.CYCLE, worst, marks
    return False, 3600, worst, marks


def mixes(plan, race):
    """사람이 할 만한 조합: 다 섞기, 그리고 땅에 좋은 것 둘과 하늘에 좋은 것 둘에서 하나씩 고른 짝."""
    rows = worth(plan)[race]
    best = [sorted(rows, key=lambda n: -rows[n][i])[:2] for i in (0, 1)]
    pairs = {tuple(sorted({g, a} | {kit.ARMS[n]["base"] for n in (g, a) if "base" in kit.ARMS[n]})) for g in best[0] for a in best[1]}
    return [None] + sorted(p for p in pairs if len(p) > 1)


def needed(plan, race, people, only=None, seeds=(0, 1)):
    """겨우 이기는 솜씨(0~1). 아무리 잘해도 지면 1.05. only 를 안 주면 할 만한 조합 가운데 가장 쉬운 것."""
    return best_way(plan, race, people, only, seeds)[0]


def best_way(plan, race, people, only=None, seeds=(0, 1)):
    """(필요한 솜씨, 첫 판에서 가장 쉬웠던 조합)."""
    ways, total, first = [only] if only else mixes(plan, race), 0, None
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


def tune(plan):
    """난이도를 맞춘다. 적의 체력을 한꺼번에 옮겨 세 종족의 평균을 가운데로 보내고, 종족마다 피해를 옮겨 셋을 나란히 한다.

    plan.design 을 고치고 (체력에 곱한 수, 종족마다 피해에 곱한 수) 를 돌려준다."""
    goal, counts, d = (LEAST + MOST) / 2, sorted({1, plan.people}), plan.design
    hps = {n: f["hp"] for n, f in d["foes"].items()}
    guns = {(r, n, k): list(a[k]) for r, rows in d["arms"].items() for n, a in rows.items() for k in ("damage", "air", "siege") if k in a}

    def gap(races, times, force):
        for n, f in d["foes"].items():
            f["hp"] = plan.foes[n].hp = max(1, round(hps[n] * times))
        for (r, n, k), v in guns.items():
            d["arms"][r][n][k] = [max(1, round(v[0] * force[r])), max(1, round(v[1] * force[r])) if v[1] else 0]
        plan._arms = {}
        got = run(plan, [(r, n, None, (0,)) for r in races for n in counts])
        return [sum(got[i:i + len(counts)]) / len(counts) for i in range(0, len(got), len(counts))]
    low, high, even = .3, 8.0, dict.fromkeys(kit.RACES, 1.0)
    for _ in range(4):
        mid = math.sqrt(low * high)
        low, high = (mid, high) if sum(gap(kit.RACES, mid, even)) / 3 < goal else (low, mid)
    times = math.sqrt(low * high)
    lows, highs = dict.fromkeys(kit.RACES, .4), dict.fromkeys(kit.RACES, 2.5)
    for _ in range(5):
        mids = {r: math.sqrt(lows[r] * highs[r]) for r in kit.RACES}
        for r, v in zip(kit.RACES, gap(kit.RACES, times, mids)):
            if v < goal:                              # 쉬우면 피해를 내린다
                highs[r] = mids[r]
            else:
                lows[r] = mids[r]
    force = {r: math.sqrt(lows[r] * highs[r]) for r in kit.RACES}
    gap(kit.RACES, times, force)
    return times, force


def judge(plan):
    """(고칠 것들, 보고 글)."""
    bad, text = [], []
    counts = list(range(1, plan.people + 1))
    jobs = [(r, n, None, (0, 1)) for r in kit.RACES for n in counts]
    mono = [(r, 1, (a,), (0,)) for r in kit.RACES for a in plan.design["arms"][r]]
    both = run(plan, jobs + mono, ways=True)
    got, how = [v for v, _w in both], {(j[0], j[1]): w for j, (_v, w) in zip(jobs, both)}
    mix = {(j[0], j[1]): v for j, v in zip(jobs, got)}
    word = lambda v: "못 이김" if v > 1 else f"{v:.2f}"
    text.append(f"필요한 솜씨(0 처음 하는 사람, 1 아주 잘하는 사람. {LEAST}~{MOST} 이면 통과)")
    for r in kit.RACES:
        text.append(f"  {kit.RACE_KO[r]}: " + ", ".join(f"{n}명 {word(mix[r, n])}" for n in counts))
        for n in counts:
            v = mix[r, n]
            if v > MOST:
                bad.append(f"{kit.RACE_KO[r]} {n}명: 너무 어렵습니다(필요한 솜씨 {word(v)}). arms.{r} 의 값을 내리거나 피해를 올리고, 모두 어려우면 --tune 으로 적의 체력을 맞추세요. {n}명만 어려우면 limit[{n - 1}] 을 올리거나 goal[{n - 1}] 을 내리세요")
            elif v < LEAST:
                bad.append(f"{kit.RACE_KO[r]} {n}명: 너무 쉽습니다(필요한 솜씨 {word(v)}). arms.{r} 의 값을 올리거나 피해를 내리고, 모두 쉬우면 --tune 으로 적의 체력을 맞추세요. {n}명만 쉬우면 limit[{n - 1}] 을 내리거나 goal[{n - 1}] 을 올리세요")
    for n, (a, b, c, total) in enumerate(unit_sum(plan), 1):
        text.append(f"맵의 유닛 수({n}명): 적 {a} + 우리 편 {b} + 나머지 {c} = {total} (게임 한도 {kit.CAP})")
    text.append("한 가지만 뽑을 때 필요한 솜씨(1명)")
    for r in kit.RACES:
        rows = [(j[2][0], v) for j, v in zip(jobs + mono, got) if j[2] and j[0] == r]
        text.append(f"  {kit.RACE_KO[r]}: " + ", ".join(f"{plan.design['arms'][r][a].get('name', a.split(' ', 1)[1])} {word(v)}" for a, v in rows))
        for a, v in rows:
            if v < .5 and (v < mix[r, 1] + .05 or v < LEAST):
                bad.append(f"arms.{r}.{a}: 이것만 뽑아도 섞은 것만큼 잘 막습니다({word(v)}, 섞으면 {word(mix[r, 1])}). 값을 올리거나 피해를 내리세요")
    # 쓸모없는 유닛: 땅이든 하늘이든 같은 돈으로 가장 좋은 것의 몇 할인가
    text.append("같은 돈으로 잡는 몫(땅/하늘, 세 종족에서 가장 좋은 것이 100)")
    table = worth(plan)
    top = [max(w[i] for rows in table.values() for w in rows.values()) or 1 for i in (0, 1)]
    for r in kit.RACES:
        text.append(f"  {kit.RACE_KO[r]}: " + ", ".join(f"{a.split(' ', 1)[1]} {w[0] / top[0] * 100:.0f}/{w[1] / top[1] * 100:.0f}" for a, w in table[r].items()))
        for name, w in table[r].items():
            best = [max(x[i] for x in table[r].values()) for i in (0, 1)]
            share = max(w[i] / best[i] if best[i] else 0 for i in (0, 1))
            if share < .3:
                bad.append(f"arms.{r}.{name}: 같은 돈으로 다른 유닛의 {share:.0%} 밖에 못 잡아 뽑을 까닭이 없습니다. 값을 내리거나 피해를 올리세요")
    # 떼는 톡톡 죽어야 하고, 종족끼리 같은 돈의 힘이 크게 다르면 안 된다
    weak = plan.foes[plan.stages[0]["lay"][0]["unit"]]
    for r in kit.RACES:
        hits = min((round(1 / a.kill(weak, 0)), a.name) for a in (plan.arm(r, n) for n in plan.design["arms"][r]) if a.kill(weak, 0))
        if hits[0] > 6:
            bad.append(f"foes.{weak.name}: 가장 약한 적인데 {kit.RACE_KO[r]}의 가장 센 유닛({hits[1]})도 {hits[0]}번 때려야 죽습니다. 6번 안에 죽게 체력을 내리거나 피해를 올리세요")
    for i, word_ in enumerate(("땅", "하늘")):
        tops = {r: max(w[i] for w in table[r].values()) for r in kit.RACES}
        high, low = max(tops, key=tops.get), min(tops, key=tops.get)
        if tops[high] > tops[low] * 3.5:
            bad.append(f"arms: {word_} 적을 잡는 힘이 같은 돈으로 {kit.RACE_KO[high]}가 {kit.RACE_KO[low]}의 {tops[high] / tops[low]:.1f}배입니다. 3.5배 안으로 맞추세요. "
                       f"{kit.RACE_KO[high]}에서 가장 높은 유닛 하나의 피해를 내리고 {kit.RACE_KO[low]}의 낮은 유닛 피해를 올립니다")
    # 손 놓은 사람과 한 판의 길이
    for r in kit.RACES:
        if play(plan, r, plan.people, .7, lazy=True)[0]:
            bad.append(f"{kit.RACE_KO[r]}: 병력 열두 기만 뽑고 손을 놓아도 이깁니다. 뒤 단계를 더 세게 하세요")
    spans = []
    for n in (1, plan.people):
        r = sorted(kit.RACES, key=lambda x: mix[x, n])[1]
        for more in (.1, .2, .3):                    # 겨우 이기는 사람보다 조금 나은 사람의 한 판
            won, seconds, worst, marks = play(plan, r, n, min(1, mix[r, n] + more), how[r, n])
            if won:
                break
        cuts = [b - a for a, b in zip(marks, marks[1:] + [seconds])]
        spans.append(seconds / 60)
        text.append(f"{n}명 한 판 {seconds / 60:.1f}분, 가장 많이 쌓였을 때 한도의 {worst:.0%}, 단계마다 {[round(c) for c in cuts]}초")
        if not won:
            bad.append(f"{n}명: 필요한 솜씨보다 조금 더 잘해도 질 때가 있어 한 판의 길이를 못 쟀습니다. 난이도를 먼저 맞추세요")
        if won and not 9 <= seconds / 60 <= 28:
            bad.append(f"{n}명 한 판이 {seconds / 60:.1f}분입니다. 9~28분이 되게 goal 과 단계의 count·every 를 고치세요")
        if won and len(cuts) < len(plan.stages):
            bad.append(f"{n}명일 때 끝 단계가 나오기 전에 이깁니다. 끝 단계의 from 을 앞으로 당기세요")
        for i, c in enumerate(cuts):
            if won and not 30 <= c <= 330:
                bad.append(f"stages[{i}]: {n}명일 때 {c:.0f}초 걸립니다. 30~330초가 되게 from 이나 clock 을 옮기세요")
        if won and worst < .35:
            bad.append(f"{n}명일 때 한도의 {worst:.0%} 까지밖에 안 쌓입니다. 쌓이는 고비가 없으니 limit[{n - 1}] 을 내리거나 산란을 늘리세요")
    return bad, "\n".join(text)


def worth(plan):
    """종족마다 유닛이 같은 돈으로 땅과 하늘의 떼를 잡는 몫."""
    out = {}
    for r in kit.RACES:
        me = Purse(plan, r, .6)
        out[r] = {a.name: [me.power(a, air) / (a.ore + a.gas * 1.2 + a.supply * 12) for air in (False, True)] for a in me.arms.values()}
    return out


def unit_sum(plan):
    """맵의 유닛 수 셈: 1명부터 다 찼을 때까지 (적 한도, 우리 편, 나머지, 합)."""
    big = max(plan.crowd().values())
    rest = plan.people * sum(plan.mines) + 1 + kit.SLACK + max(sum(x["count"] for x in s["lay"]) for s in plan.stages) * plan.people
    return [(plan.design["limit"][n - 1], big * n, rest, plan.design["limit"][n - 1] + big * n + rest) for n in range(1, plan.people + 1)]
