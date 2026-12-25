"""한 판을 모의로 돌려 난이도를 잰다: python3 balance.py [--games 100] [--rules 파일]

게임을 돌리는 것이 아니다. 몬스터 한 무리를 한 번의 싸움으로 보고 0.5초씩 나아가는
셈이라 지형, 길찾기, 투사체, 손놀림은 들어 있지 않다. 대신 뽑기 확률, 합치기, 강등,
공격 형태와 몸집, 방어력, 강화 값, 돈벌이는 맵과 같은 자료를 읽어 그대로 셈한다.
"""
from __future__ import annotations

import argparse
import random
import statistics

STEP = 0.5
FPS = 23.8                                      # Fastest 프레임/초
SIZE_FACTOR = {1: (.5, .75, 1.), 2: (1., .5, .25), 3: (1., 1., 1.), 4: (1., 1., 1.)}   # 폭발·진동·일반·무시
BEACON_TRIP = 7.0                               # 마을과 섬을 한 번 오가는 데 드는 초
# retreat 물러나는 체력, shoot 자폭병을 터지기 전에 잡을 확률, dodge 보스 공격을 피하는 몫, visit 마을에 들르는 간격(초),
# margin 대장에게 갈 때 바라는 여유, merge 합치는 법, draw 뽑는 법, upgrade 강화하는가
GOOD = {"retreat": .45, "shoot": .7, "dodge": .35, "visit": 60, "margin": 1.4, "merge": "wise", "draw": "mix", "upgrade": True}
SKILL = {
    "good": GOOD,                               # 나온 것을 보고 고른다
    "poor": GOOD | {"retreat": .2, "shoot": .35, "dodge": 0., "visit": 150, "margin": .9},
    # 아래는 한 가지만 되풀이하는 사람. 싸우는 솜씨는 good 과 같다
    "rash": GOOD | {"retreat": 0., "shoot": .2, "dodge": 0., "visit": 9999, "margin": .3},     # 무작정 덤빈다
    "farm": GOOD | {"margin": 99.},                                        # 자리와 강화가 다 찰 때까지 사냥만 한다
    "draw": GOOD | {"merge": "never", "upgrade": False},                   # 뽑기만 한다
    "forge": GOOD | {"draw": "few", "merge": "never"},                     # 처음 뽑은 것에 강화만 한다
    "fuse": GOOD | {"merge": "always", "upgrade": False},                  # 뽑아서 합치기만 한다
    "save": GOOD | {"draw": "premium"},                                    # 고급 뽑기만 한다
}
WORDS = {"good": "생각함", "poor": "서툼", "rash": "무작정", "farm": "사냥만", "draw": "뽑기만", "forge": "강화만",
         "fuse": "합치기만", "save": "고급만"}


class Unit:
    __slots__ = ("kind", "hp", "wait")

    def __init__(self, kind):
        self.kind, self.hp, self.wait = kind, kind["hp"], 0.


def dps(kind, level, foe) -> float:
    hit = max(.5, (kind["damage"] + kind["bonus"] * level - foe["armor"])
              * SIZE_FACTOR[kind["type"]][foe["size"] - 1])
    return hit * kind["rate"] * (.75 if kind["melee"] else .9)


class Player:
    def __init__(self, sim, skill, luck):
        self.sim, self.s, self.luck = sim, SKILL[skill], luck
        self.units, self.levels = [], dict.fromkeys(sim.lanes, 0)
        self.research = None
        self.ore = sim.r["draw"]["price"] * sim.r["draw"]["start_draws"]
        self.dry, self.home, self.back_at, self.last_visit = 0, True, 0., 0.
        self.drawn = [0, 0, 0, 0]
        self.waiting = []

    def pick(self, grade_weights):
        rng = self.sim.rng
        if self.luck == "worst":                # 나올 수 있는 가장 낮은 별만 나온다
            g = next(i for i, w in enumerate(grade_weights) if w)
        else:
            g = rng.choices(range(4), grade_weights)[0]
        return self.member(g)

    def member(self, g, lane=None):
        pool = self.sim.grades[g]
        if lane:                                # 같은 계열끼리 합쳤다
            pool = [k for k in pool if k["lane"] == lane] or pool
        if self.luck in self.levels:            # 한 계열만 나오는 사람
            pool = [k for k in pool if k["lane"] == self.luck] or pool
        return self.sim.rng.choice(pool)

    def gain(self, kind, counted=True):
        (self.units if self.home else self.waiting).append(Unit(kind))
        if counted:
            self.drawn[kind["grade"]] += 1

    def merge(self):
        how = self.s["merge"]
        while how != "never":
            # 넷 이상이 남을 때만 합친다. 머릿수가 너무 줄면 오히려 약해진다. (always 는 가리지 않는다)
            if len(self.units) <= (4 if how == "wise" else 1):
                return
            pairs = [(a, b) for i, a in enumerate(self.units) for b in self.units[i + 1:]
                     if a.kind["grade"] == b.kind["grade"] < 3]
            if not pairs:
                return
            level = lambda u: self.levels[u.kind["lane"]]
            if how == "wise":
                # 낮은 별부터. 강화한 계열끼리면 그 계열이 남고, 아니면 강화 안 한 것부터 버린다.
                a, b = min(pairs, key=lambda p: (p[0].kind["grade"],
                                                 -level(p[0]) if p[0].kind["lane"] == p[1].kind["lane"] else level(p[0]) + level(p[1])))
            else:
                a, b = pairs[0]
            self.units.remove(a)
            self.units.remove(b)
            same = a.kind["lane"] == b.kind["lane"] and a.kind["lane"]
            self.gain(self.member(a.kind["grade"] + 1, same))

    def buy_upgrade(self):
        """제일 센 계열의 공격력을 올린다. 돈을 모아야 하면 True."""
        up = self.sim.r["upgrade"]
        power = {}
        for u in self.units + self.waiting:
            power[u.kind["lane"]] = power.get(u.kind["lane"], 0) + u.kind["dps"]
        for lane in sorted(power, key=power.get, reverse=True):
            if self.levels[lane] < up["levels"]:
                cost = up["price"] + up["step"] * self.levels[lane]
                if self.ore < cost:
                    return True
                self.ore -= cost
                self.research = (lane, self.sim.t + up["seconds"])
                return False
        return False

    def shop(self):
        r = self.sim.r
        if self.research and self.sim.t >= self.research[1]:
            self.levels[self.research[0]] += 1
            self.research = None
        few = {"few": r["draw"]["start_draws"]}.get(self.s["draw"], r["slots"])
        while len(self.units) + len(self.waiting) < few:
            if (self.s["upgrade"] and not self.research and len(self.units) >= 4
                    and sum(self.levels.values()) * 2 < sum(self.drawn) and self.buy_upgrade()):
                return
            premium, price = r["draw"]["premium_price"], r["draw"]["price"]
            rich = self.sim.stage >= 3 if self.s["draw"] == "mix" else self.s["draw"] == "premium"
            start = sum(self.drawn) < r["draw"]["start_draws"] or len(self.units) + len(self.waiting) == 0
            if self.ore >= premium and rich and not start:
                self.ore -= premium
                self.gain(self.pick(r["odds"]["premium"]))
            elif self.ore >= price and (not rich or start or (self.s["draw"] == "mix" and len(self.units) < 4)):
                self.ore -= price
                self.dry += 1
                kind = self.pick(r["odds"]["pity" if self.dry >= r["draw"]["pity"] else "draw"])
                if kind["grade"] >= 2:
                    self.dry = 0
                self.gain(kind)
            else:
                break
        if self.s["upgrade"] and not self.research and len(self.units) + len(self.waiting) >= few:
            self.buy_upgrade()                  # 자리가 찼는데 돈이 남으면 강화에 쓴다

    def fall(self, unit):
        """쓰러지면 별 하나 낮은 캐릭터로 마을에 돌아온다. 별 하나는 사라진다."""
        self.units.remove(unit)
        if unit.kind["grade"]:
            self.waiting.append(Unit(self.member(unit.kind["grade"] - 1)))


class Sim:
    def __init__(self, rules, stages, kinds, foes, people, skill="good", luck="normal", seed=0):
        self.r, self.foes, self.n = rules, foes, people
        self.rng, self.t = random.Random(seed), 0.
        self.lanes = sorted({k["lane"] for k in kinds})
        self.grades = [[k for k in kinds if k["grade"] == g] for g in range(4)]
        self.stages = stages
        self.stage = 1                          # 지금 단계. 단계 수보다 크면 이겼다
        self.deadline = rules["clock"]["minutes"] * 60
        self.marks = []
        self.mobs = [float(st["keep"][people - 1]) if st["mob"] else 0. for st in stages]
        self.fight = {}                         # 지금 맞붙은 적 [(종류, 체력)]
        self.pause = {}
        self.phase, self.clock = 0, {}
        self.falls = 0
        self.players = [Player(self, skill, luck[i] if isinstance(luck, list) else luck) for i in range(people)]

    def pay(self, foe, killers):
        gain = self.foes[foe]["score"] / 50 * self.r["income"]["ore_per_50_kills_score"]
        total = sum(w for _, w in killers) or 1
        for p, w in killers:
            p.ore += gain * w / total

    def strength(self, foe, count, hp):
        """지금 마을과 섬에 있는 모두가 덤볐을 때 이길 여유. 1 이면 비긴다."""
        units = [(p, u) for p in self.players for u in p.units]
        if not units:
            return 0
        ours = sum(dps(u.kind, p.levels[u.kind["lane"]], self.foes[foe]) for p, u in units)
        health = sum(u.kind["hp"] for _, u in units)
        theirs = self.foes[foe]["dps"] * count
        return (health / theirs) / (hp / ours)

    def grown(self):
        """더 뽑아도 나아질 것이 거의 없는가: 자리가 차고 강화도 끝났다."""
        return all(len(p.units) >= self.r["slots"] - 1 and max(p.levels.values()) >= self.r["upgrade"]["levels"]
                   for p in self.players)

    def chief_hp(self, st):
        return self.foes[st["chief"]]["hp"] * st["hp_percent"][self.n - 1] / 100

    def goal(self):
        """모두가 함께 갈 구역. 이길 만하거나 시간이 다 되어 가면 대장, 아니면 가장 벌이가 좋은 사냥터."""
        margin = self.players[0].s["margin"]
        st = self.stages[self.stage - 1]
        count = st["count"][self.n - 1]
        # 대장이 여럿이면 하나씩 잡으므로 맞는 양은 평균 (n+1)/2 마리 몫이다
        power = self.strength(st["chief"], 1.3 if st["boss"] else (count + 1) / 2, count * st["lives"] * self.chief_hp(st))
        left = self.deadline - self.t
        if (self.phase and st["boss"]) or power > margin or self.grown() or (margin < 9 and left < 150):
            return "chief", self.stage
        hunts = [i for i in range(self.stage, 0, -1) if self.stages[i - 1]["mob"]]
        for z in hunts:
            m = self.stages[z - 1]["mob"]
            if self.strength(m, 2.5 * self.n, 2.5 * self.n * self.foes[m]["hp"]) > min(margin, 1.4) * 1.3:
                return "mob", z
        return ("mob", hunts[-1]) if hunts else ("chief", self.stage)

    def step(self):
        self.t += STEP
        r = self.r
        for i, st in enumerate(self.stages[:self.stage]):
            if st["mob"]:
                self.mobs[i] = min(st["keep"][self.n - 1], self.mobs[i] + STEP * self.n / st["every"])
        aim, zone = self.goal()
        party = []
        for p in self.players:
            p.ore += r["income"]["allowance"] * STEP / r["income"]["allowance_seconds"]
            p.shop()
            health = sum(u.hp for u in p.units) / (sum(u.kind["hp"] for u in p.units) or 1)
            if p.home:
                if self.t >= p.back_at and p.units:
                    p.home = False
            elif (not p.units or health < p.s["retreat"]
                  or (aim == "mob" and self.t - p.last_visit > p.s["visit"])):
                p.home, p.back_at, p.last_visit = True, self.t + BEACON_TRIP + 6, self.t
                p.units += p.waiting
                p.waiting = []
                for u in p.units:
                    u.hp = u.kind["hp"]
                p.merge()
            if not p.home:
                party += [(p, u) for u in p.units]
        if self.phase and self.stages[self.stage - 1]["boss"]:
            self.boss_clock()
        if not party:
            return
        foes = self.engage(aim, zone)
        if foes:
            self.clash(party, foes, aim)

    def engage(self, aim, zone):
        key, st = (aim, zone), self.stages[zone - 1]
        if self.fight.get("key") != key:
            keep = self.fight.get("saved", {})
            if self.fight.get("key", " ")[0] == "chief":        # 대장은 물러났다 와도 깎인 체력 그대로다
                keep[self.fight["key"]] = [f for f in self.fight["foes"] if f[0] == self.stages[self.fight["key"][1] - 1]["chief"]]
            self.fight = {"key": key, "foes": keep.pop(key, []), "saved": keep}
        foes = self.fight["foes"]
        if foes:
            return foes
        if self.t < self.pause.get(key, 0):
            return None
        if aim == "chief":
            if not self.phase:
                self.phase = 1
                self.clock = {"bomb": self.t + 10, "adds": self.t + 20}
            foes += [[st["chief"], self.chief_hp(st), {}] for _ in range(st["count"][self.n - 1])]
        else:
            here = len([p for p in self.players if not p.home])
            for _ in range(min(int(self.mobs[zone - 1]), here * self.rng.randint(1, 4))):
                foes.append([st["mob"], self.foes[st["mob"]]["hp"], {}])
                self.mobs[zone - 1] -= 1
        return foes

    def boss_clock(self):
        st, k = self.stages[self.stage - 1], self.phase - 1
        foes = self.fight["foes"] if self.fight.get("key") == ("chief", self.stage) else None
        here = [p for p in self.players if not p.home and p.units]
        if st["bomb_seconds"] and self.t >= self.clock["bomb"]:
            self.clock["bomb"] = self.t + st["bomb_seconds"][k]
            for p in here:                      # 사람마다 자폭병 둘
                for _ in range(2):
                    if self.rng.random() > p.s["shoot"] and p.units:
                        for u in self.rng.sample(p.units, min(2, len(p.units))):
                            u.hp -= self.foes["bomber"]["damage"] * .7
                            if u.hp <= 0:
                                self.falls += 1
                                p.fall(u)
        if st["adds_seconds"] and self.t >= self.clock["adds"]:
            self.clock["adds"] = self.t + st["adds_seconds"][k]
            if foes is not None:
                foes[:0] = [[st["adds"], self.foes[st["adds"]]["hp"], {}] for _ in range(st["adds_count"] * max(1, len(here)))]

    def chief_down(self):
        """대장이 다 쓰러졌다. 다시 살아나거나, 다음 단계가 열린다."""
        st = self.stages[self.stage - 1]
        if self.phase < st["lives"]:
            self.phase += 1
            return
        self.marks.append(self.t)
        self.stage, self.phase = self.stage + 1, 0
        if self.stage <= len(self.stages):
            self.deadline += st["minutes"] * 60
            for p in self.players:
                p.ore += st["reward"]

    def clash(self, party, foes, aim):
        st = self.stages[self.fight["key"][1] - 1]
        for p, u in party:
            if u.hp <= 0 or not foes:
                continue
            f = foes[0]
            d = dps(u.kind, p.levels[u.kind["lane"]], self.foes[f[0]]) * STEP
            f[1] -= d
            f[2][p] = f[2].get(p, 0) + d
            # 다음 적은 남은 화력이 나눠 때린다
            while foes and foes[0][1] <= 0:
                dead = foes.pop(0)
                self.pay(dead[0], list(dead[2].items()))
                if aim == "chief" and dead[0] == st["chief"] and not any(f[0] == st["chief"] for f in foes):
                    self.chief_down()
                    break
                if foes:
                    foes[0][1] += dead[1]
        if not foes:
            self.pause[self.fight["key"]] = self.t + self.rng.uniform(1.5, 3.5)
        alive = [(p, u) for p, u in party if u.hp > 0]
        for f in foes:
            if not alive:
                break
            weights = [3 if u.kind["melee"] else 1 for _, u in alive]
            p, u = self.rng.choices(alive, weights)[0]
            boss = st["boss"] and f[0] == st["chief"]
            u.hp -= self.foes[f[0]]["dps"] * STEP * (1 - p.s["dodge"] if boss else 1)
            if u.hp <= 0:
                self.falls += 1
                p.fall(u)
                alive.remove((p, u))

    def lost(self):
        price = self.r["draw"]["price"]
        return all(not p.units and not p.waiting and p.ore < price for p in self.players)

    def run(self):
        while True:
            self.step()
            if self.stage > len(self.stages):
                return "win"
            if self.t >= self.deadline:
                return "time"
            if self.lost():
                return "wipe"


def trial(design, people, games, **kw):
    runs = []
    for seed in range(games):
        sim = Sim(design.rules, design.stages, design.kinds, design.foes, people, seed=seed, **kw)
        runs.append((sim.run(), sim))
    wins = [s for k, s in runs if k == "win"]
    mid = lambda xs: statistics.median(xs) if xs else float("nan")
    share = lambda what: sum(k == what for k, _ in runs) / games
    return {
        "win": share("win"), "time": share("time"), "wipe": share("wipe"),
        "minutes": mid([s.t / 60 for s in wins]),
        "left": mid([(s.deadline - s.t) / 60 for s in wins]),
        "marks": [mid([s.marks[i] / 60 for s in wins]) for i in range(len(design.stages))],
        "reach": mid([s.stage for _, s in runs]),           # 진 판까지 넣어 가운데 판이 닿은 단계
        "falls": mid([s.falls / people for _, s in runs]),
    }


def row(design, people, games, skill="good", luck="normal"):
    x = trial(design, people, games, skill=skill, luck=luck)
    name = "하나만 최악" if isinstance(luck, list) else {"normal": "보통", "worst": "최악"}.get(luck, luck)
    print(f"{people}인  {WORDS[skill]:5} {name:8} 이김 {x['win']:4.0%}  시간 끝 {x['time']:4.0%}  전멸 {x['wipe']:4.0%} | "
          f"{x['minutes']:5.1f}분, 남은 시간 {x['left']:4.1f}분 | " + " ".join(f"{m:4.1f}" for m in x["marks"])
          + f" | 닿은 단계 {x['reach']:.0f}, 쓰러짐 {x['falls']:.0f}", flush=True)
    return x


def report(design, games=30):
    lanes = sorted({k["lane"] for k in design.kinds})
    top = design.rules["players"]
    for n in range(1, top + 1):
        for skill in ("good", "poor"):
            row(design, n, games, skill)
    for skill in ("good", "poor"):
        row(design, 1, games, skill, "worst")
    for lane in lanes:
        row(design, 1, games, "good", lane)
    if top > 1:
        row(design, top, games, "good", ["worst"] + ["normal"] * (top - 1))
    print("-- 한 가지만 되풀이하는 사람")
    for n in sorted({1, top}):
        for skill in list(SKILL)[2:]:
            row(design, n, games, skill)


def main(argv=None):
    import recipe
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--games", type=int, default=30)
    recipe.add_design_options(ap)
    args = ap.parse_args(argv)
    report(recipe.Design.from_args(args), args.games)


if __name__ == "__main__":
    main()
