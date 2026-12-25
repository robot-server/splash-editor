"""한 판을 모의로 돌려 난이도를 잰다: python3 balance.py [--games 200] [--rules 파일]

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
SKILL = {
    # 물러나는 체력, 자폭병을 터지기 전에 잡을 확률, 보스 근접 공격을 피하는 몫, 돈을 바로 쓰는가
    "good": {"retreat": .45, "shoot": .7, "dodge": .35, "visit": 60, "margin": 1.4},
    "poor": {"retreat": .2, "shoot": .35, "dodge": 0., "visit": 150, "margin": .9},
    # 물러나지 않고 힘이 모자라도 덤빈다
    "rash": {"retreat": 0., "shoot": .2, "dodge": 0., "visit": 9999, "margin": .3},
}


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

    def member(self, g):
        pool = self.sim.grades[g]
        if self.luck in self.levels:            # 한 계열만 나오는 사람
            pool = [k for k in pool if k["lane"] == self.luck] or pool
        return self.sim.rng.choice(pool)

    def gain(self, kind, counted=True):
        (self.units if self.home else self.waiting).append(Unit(kind))
        if counted:
            self.drawn[kind["grade"]] += 1

    def merge(self):
        while True:
            by = {}
            for u in sorted(self.units, key=lambda u: self.levels[u.kind["lane"]]):
                by.setdefault(u.kind["grade"], []).append(u)
            pair = next((by[g][:2] for g in (0, 1, 2) if len(by.get(g, ())) >= 2), None)
            # 넷 이상이 남을 때만 합친다. 머릿수가 너무 줄면 오히려 약해진다.
            if not pair or len(self.units) <= 4:
                return
            for u in pair:
                self.units.remove(u)
            self.gain(self.member(pair[0].kind["grade"] + 1))

    def shop(self):
        r, up = self.sim.r, self.sim.r["upgrade"]
        if self.research and self.sim.t >= self.research[1]:
            self.levels[self.research[0]] += 1
            self.research = None
        while len(self.units) + len(self.waiting) < r["slots"]:
            power = {}
            for u in self.units + self.waiting:
                power[u.kind["lane"]] = power.get(u.kind["lane"], 0) + u.kind["dps"]
            lane = max(power, key=power.get) if power else None
            if lane and not self.research and len(self.units) >= 4 and self.levels[lane] < up["levels"]:
                cost = up["price"] + up["step"] * self.levels[lane]
                if sum(self.levels.values()) * 2 < sum(self.drawn):
                    if self.ore < cost:
                        break
                    self.ore -= cost
                    self.research = (lane, self.sim.t + up["seconds"])
            if self.ore >= r["draw"]["premium_price"] and self.sim.opened >= 2:
                self.ore -= r["draw"]["premium_price"]
                self.gain(self.pick(r["odds"]["premium"]))
            elif self.ore >= r["draw"]["price"] and (self.sim.opened < 2 or len(self.units) < 4):
                self.ore -= r["draw"]["price"]
                self.dry += 1
                kind = self.pick(r["odds"]["pity" if self.dry >= r["draw"]["pity"] else "draw"])
                if kind["grade"] >= 2:
                    self.dry = 0
                self.gain(kind)
            else:
                break
        # 자리가 찼는데 돈이 남으면 강화에 쓴다
        if not self.research and len(self.units) + len(self.waiting) >= r["slots"]:
            lanes = sorted(self.levels, key=lambda x: -sum(u.kind["dps"] for u in self.units if u.kind["lane"] == x))
            for lane in lanes:
                cost = up["price"] + up["step"] * self.levels[lane]
                if self.levels[lane] < up["levels"] and self.ore >= cost:
                    self.ore -= cost
                    self.research = (lane, self.sim.t + up["seconds"])
                    break

    def fall(self, unit):
        """쓰러지면 별 하나 낮은 캐릭터로 마을에 돌아온다. 별 하나는 사라진다."""
        self.units.remove(unit)
        if unit.kind["grade"]:
            self.waiting.append(Unit(self.member(unit.kind["grade"] - 1)))


class Sim:
    def __init__(self, rules, kinds, foes, people, skill="good", luck="normal", seed=0):
        self.r, self.foes, self.n = rules, foes, people
        self.rng, self.t = random.Random(seed), 0.
        self.lanes = sorted({k["lane"] for k in kinds})
        self.grades = [[k for k in kinds if k["grade"] == g] for g in range(4)]
        self.opened = 1                         # 열린 사냥터 수. 4 면 보스 섬이 열렸다
        self.marks = {}
        self.mobs = [float(z["keep"][people - 1]) for z in rules["zones"]]
        self.fight = {}                         # 구역 -> 지금 맞붙은 적 [(종류, 체력)]
        self.pause = {}
        self.boss = None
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

    def goal(self):
        """모두가 함께 갈 구역. 이길 만하면 수문장이나 보스, 아니면 가장 벌이가 좋은 곳."""
        margin = self.players[0].s["margin"]
        z = min(self.opened, 3)
        if self.opened <= 3:
            g = self.r["zones"][z - 1]["guard"]
            # n 마리를 하나씩 잡으므로 맞는 양은 평균 (n+1)/2 마리 몫이다
            if self.strength(g, (self.n + 1) / 2, self.n * self.foes[g]["hp"]) > margin or self.grown():
                return "guard", z
        if self.opened == 4:
            hp = self.foes["boss"]["hp"] * self.r["boss"]["hp_percent"][self.n - 1] / 100
            if self.phase or self.strength("boss", 1.3, len(self.r["boss"]["bomb_seconds"]) * hp) > margin or self.grown():
                return "boss", 4
        while z > 1:
            m = self.r["zones"][z - 1]["mob"]
            if self.strength(m, 2.5 * self.n, 2.5 * self.n * self.foes[m]["hp"]) > margin * 1.3:
                break
            z -= 1
        return "mob", z

    def step(self):
        self.t += STEP
        r = self.r
        for i, z in enumerate(r["zones"]):
            if i < self.opened:
                self.mobs[i] = min(z["keep"][self.n - 1], self.mobs[i] + STEP * self.n / z["every"])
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
                  or (aim != "boss" and self.t - p.last_visit > p.s["visit"])):
                p.home, p.back_at, p.last_visit = True, self.t + BEACON_TRIP + 6, self.t
                p.units += p.waiting
                p.waiting = []
                for u in p.units:
                    u.hp = u.kind["hp"]
                p.merge()
            if not p.home:
                party += [(p, u) for u in p.units]
        if self.opened == 4 and self.phase:
            self.boss_clock()
        if not party:
            return
        foes = self.engage(aim, zone)
        if foes:
            self.clash(party, foes, aim)

    def engage(self, aim, zone):
        key = (aim, zone)
        if self.fight.get("key") != key:
            keep = self.fight.get("saved", {})
            keep[self.fight.get("key")] = [f for f in self.fight.get("foes", []) if f[0] in ("boss",) or f[0].startswith("guard")]
            self.fight = {"key": key, "foes": keep.pop(key, []), "saved": keep}
        foes = self.fight["foes"]
        if foes:
            return foes
        if self.t < self.pause.get(key, 0):
            return None
        if aim == "guard":
            g = self.r["zones"][zone - 1]["guard"]
            foes += [[g, self.foes[g]["hp"], {}] for _ in range(self.n)]
        elif aim == "boss":
            self.phase = max(self.phase, 1)
            self.clock.setdefault("bomb", self.t + 10)
            self.clock.setdefault("adds", self.t + 20)
            foes.append(["boss", self.foes["boss"]["hp"] * self.r["boss"]["hp_percent"][self.n - 1] / 100, {}])
        else:
            here = len([p for p in self.players if not p.home])
            for _ in range(min(int(self.mobs[zone - 1]), here * self.rng.randint(1, 4))):
                foes.append([self.r["zones"][zone - 1]["mob"], self.foes[self.r["zones"][zone - 1]["mob"]]["hp"], {}])
                self.mobs[zone - 1] -= 1
        return foes

    def boss_clock(self):
        b, k = self.r["boss"], self.phase - 1
        foes = self.fight["foes"] if self.fight.get("key") == ("boss", 4) else None
        here = [p for p in self.players if not p.home and p.units]
        if self.t >= self.clock["bomb"]:
            self.clock["bomb"] = self.t + b["bomb_seconds"][k]
            for p in here:                      # 사람마다 자폭병 둘
                for _ in range(2):
                    if self.rng.random() > p.s["shoot"] and p.units:
                        for u in self.rng.sample(p.units, min(2, len(p.units))):
                            u.hp -= self.foes["bomber"]["damage"] * .7
                            if u.hp <= 0:
                                self.falls += 1
                                p.fall(u)
        if self.t >= self.clock["adds"]:
            self.clock["adds"] = self.t + b["adds_seconds"][k]
            if foes is not None:
                role = b["adds_role"]
                foes[:0] = [[role, self.foes[role]["hp"], {}] for _ in range(b["adds"] * max(1, len(here)))]

    def clash(self, party, foes, aim):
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
                if dead[0].startswith("guard") and not foes:
                    self.opened += 1
                    self.marks[dead[0]] = self.t
                    for p in self.players:
                        p.ore += self.foes[dead[0]]["reward"]
                    break
                if dead[0] == "boss":
                    self.phase += 1
                    self.marks[f"boss{self.phase - 1}"] = self.t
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
            hurt = self.foes[f[0]]["dps"] * STEP * (1 - p.s["dodge"] if f[0] == "boss" else 1)
            u.hp -= hurt
            if u.hp <= 0:
                self.falls += 1
                p.fall(u)
                alive.remove((p, u))

    def lost(self):
        price = self.r["draw"]["price"]
        return all(not p.units and not p.waiting and p.ore < price for p in self.players)

    def run(self, limit=5400):
        while self.t < limit:
            self.step()
            if self.phase > len(self.r["boss"]["bomb_seconds"]):
                return "win"
            if self.lost():
                return "lose"
        return "slow"


def trial(rules, kinds, foes, people, games, **kw):
    runs = []
    for seed in range(games):
        sim = Sim(rules, kinds, foes, people, seed=seed, **kw)
        runs.append((sim.run(), sim))
    wins = [s for k, s in runs if k == "win"]
    mid = lambda xs: statistics.median(xs) if xs else float("nan")
    return {
        "win": len(wins) / games, "lose": sum(k == "lose" for k, _ in runs) / games,
        "slow": sum(k == "slow" for k, _ in runs) / games,
        "minutes": mid([s.t / 60 for s in wins]),
        "p90": sorted(s.t / 60 for s in wins)[int(len(wins) * .9)] if wins else float("nan"),
        "marks": [mid([s.marks[m] / 60 for s in wins]) for m in ("guard1", "guard2", "guard3", "boss1")],
        "four": mid([sum(p.drawn[3] for p in s.players) / people for s in wins]),
        "draws": mid([sum(sum(p.drawn) for p in s.players) / people for s in wins]),
        "falls": mid([s.falls / people for s in wins]),
    }


def report(rules, kinds, foes, games=100):
    print("사람 솜씨   운        이김  짐  못끝냄 | 중앙값 분 (90%) | 수문장1 2 3 보스1 | ★4 캐릭터 쓰러짐 (1인 몫)")
    lanes = sorted({k["lane"] for k in kinds})
    WORDS = {"good": "능숙", "poor": "서툼", "rash": "무모"}
    rows = [(n, s, "normal") for n in (1, 2, 3, 4) for s in SKILL]
    rows += [(1, "good", "worst"), (1, "poor", "worst"), (1, "rash", "worst")] + [(1, "good", lane) for lane in lanes]
    out = {}
    for n, skill, luck in rows:
        x = out[n, skill, luck] = trial(rules, kinds, foes, n, games, skill=skill, luck=luck)
        name = {"normal": "보통", "worst": "최악"}.get(luck, f"{luck}만")
        print(f"{n}인  {WORDS[skill]}   {name:6} {x['win']:5.0%} {x['lose']:4.0%} {x['slow']:5.0%}  |"
              f" {x['minutes']:5.1f} ({x['p90']:4.1f})  | " + " ".join(f"{m:4.1f}" for m in x["marks"])
              + f" | {x['four']:3.1f} {x['draws']:4.1f} {x['falls']:4.1f}")
    one = trial(rules, kinds, foes, 4, games, luck=["worst", "normal", "normal", "normal"])
    print(f"4인 가운데 한 명만 최악: 이김 {one['win']:.0%}, 중앙값 {one['minutes']:.1f}분")
    out["mixed"] = one
    return out


def main(argv=None):
    import recipe
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--games", type=int, default=100)
    recipe.add_design_options(ap)
    args = ap.parse_args(argv)
    design = recipe.Design.from_args(args)
    report(design.rules, design.kinds, design.foes, args.games)


if __name__ == "__main__":
    main()
