"""난이도 모의: python3 balance.py [--tries 6] [--unit 드라군] [--players 1,2,4] [--only 이름,이름]

recipe.py 와 같은 데이터를 읽어 여러 운영 방식으로 끝까지 놀아 본다. 유닛 하나하나의 체력과 공격
간격은 따르지만 자리 잡기와 컨트롤은 어림값이다(근접 유닛이 둘러쌀 수 있는 수, 놀고 있는 화력의
비율). 그래서 숫자는 방식끼리 견주는 데 쓰고, 게임에서의 체감은 따로 확인해야 한다.
"""
import argparse
import json
import math
import random

import recipe
import terrain

DT = .25
PAD = 5                     # 비콘까지 걸어가 옮겨 가는 데 드는 초
ORDER = ["gate", "pool", "den", "nest", "cavern", "tunnel", "core"]
STYLES = {
    # 이름: (돈 쓰는 법, 밀 때를 고르는 법, 거점 순서)
    "섞어 하기": ("mix", 1.5, ORDER),
    "마린만": ("count", 1.5, ORDER),
    "업글만": ("level", 1.5, ORDER),            # 10기만 유지하고 나머지는 모두 업글
    "업글 먼저": ("first", 1.5, ORDER),         # 10기 뒤로 업글을 다 올리고 나서 뽑는다
    "무조건 돌격": ("mix", 0, ORDER),
    "다 키우고 밀기": ("mix", 99, ORDER),
    "지름길": ("mix", 1.5, ["gate", "pool", "nest", "core"]),
}


def damage(hit, armor, times):
    return max(.5, (hit - armor) * times)


class War:
    def __init__(self, plan, players=1, style="섞어 하기", skill=.8, seed=0, limit=3000):
        self.plan, self.r, self.n, self.skill, self.limit = plan, plan.rules, players, skill, limit
        self.spend, self.ready, order = STYLES[style]
        known = [s["id"] for s in plan.sites]
        self.order = [k for k in order if k in known]
        self.rng, self.t, h = random.Random(seed), 0.0, plan.hero
        self.sites = {s["id"]: s for s in plan.sites}
        self.map = self.paths()
        gun = plan.ground_gun(h["id"])
        self.gap, self.reach = gun["ground_cooldown"] / recipe.FRAMES, gun["ground_range"] / 32
        self.level, self.armor, self.lab = 0, 0, False
        self.ore = self.r["start_minerals"] * players
        self.home = [[h["hp"], h["hp"], 1.0] for _ in range(h["start"] * players)]    # [체력, 최대, 화력 배수]
        self.army, self.at, self.moving, self.goal = [], "home", 0, None
        self.queue, self.extra_cap, self.income = 0.0, 0, 0
        self.broken, self.front, self.heat, self.raid = set(), None, 0, self.r["first_raid"]
        self.hq, self.result, self.why, self.log = self.r["hq"]["hp"], None, "", []
        self.coming, self.here, self.waves = [], {k: [] for k in ("home", *self.sites)}, []
        self.guards = {k: self.group(s["guards"]) + [["turret", self.r["foes"]["turret"]["hp"]] for _ in range(s.get("turrets", 0))]
                       for k, s in self.sites.items()}
        self.core = {k: s["hp"] for k, s in self.sites.items()}
        self.lost = self.peak = 0
        self.last_break = 0

    # --- 길 ---

    def paths(self):
        at = {"home": terrain.HOME, **terrain.rooms(self.plan.sites)}
        edge = {k: {} for k in at}
        for a, b, bow in terrain.links(self.plan.sites):
            ka, kb = (next(k for k, v in at.items() if v == tuple(p)) for p in (a, b))
            line = terrain.bend(a, b, bow)
            edge[ka][kb] = edge[kb][ka] = sum(math.dist(p, q) for p, q in zip(line, line[1:]))
        out = {}
        for start in at:
            far, todo, via = {start: 0}, {start}, {start: [start]}
            while todo:
                k = min(todo, key=far.get)
                todo.remove(k)
                for j, d in edge[k].items():
                    if far[k] + d < far.get(j, 1e9):
                        far[j], via[j] = far[k] + d, via[k] + [j]
                        todo.add(j)
            out[start] = (far, via)
        return out

    # --- 값 ---

    def group(self, wanted):
        return [[role, self.r["foes"][role]["hp"]] for role, n in wanted.items() for _ in range(n * self.n)]

    def hit(self, power, role, armor=None):
        h = self.plan.hero
        value = (h["hit"] + h["bonus"] * self.level) * power
        if role == "building":
            times = recipe.MULTIPLY[self.plan.ground_gun(h["id"])["ground_dmg_type"]][2]
        else:
            armor, times = self.r["foes"][role]["armor"], self.plan.multiplier(h["id"], self.plan.foes[role]["id"])
        return damage(value, armor, times) * h.get("hits", 1)

    def hurt_with(self, role, more):
        foe = self.plan.foes[role]
        times = self.plan.multiplier(foe["id"], self.plan.hero["id"])
        return damage(self.plan.foe_hit(role), self.r["start_level"] + self.armor + more, times) * foe.get("hits", 1)

    def hurt(self, role):
        return self.hurt_with(role, 0)

    def odds(self, squad, key):
        """거점에서 나올 적과 견준 부대의 크기. 가장 벅찬 무리를 기준으로 하고, 몇 방에 잡는지도 센다."""
        if not squad:
            return 0
        s, best = self.sites[key], 1e9
        rate = (1.3 if self.lab and self.plan.hero["lab_techs"] else 1) / self.gap
        body = sum(u[0] for u in squad) * (1 + .05 * self.armor)
        power = sum(u[2] for u in squad) / len(squad)
        for wave in [s["guards"], *s["bursts"]]:
            foes = self.group(wave)
            shots = sum(math.ceil(hp / self.hit(power, role)) for role, hp in foes)
            seconds = shots / (len(squad) * rate)
            hurt = seconds * sum(self.r["foes"][role]["dps"] for role, _hp in foes)
            best = min(best, math.sqrt(body / hurt)) if foes else best
        return best

    def can_level(self):
        return min(self.level, self.armor) < self.r["upgrade"]["levels"]

    def cap(self):
        return round((self.plan.hero["cap"] + self.extra_cap) * self.n)

    # --- 돈 ---

    def best_level(self):
        """살 만한 강화와, 미네랄 하나로 세지는 비율. 다 올렸으면 (None, 0)."""
        u, h = self.r["upgrade"], self.plan.hero
        soft = sum(1 - self.hurt_with(role, 1) / self.hurt_with(role, 0) for role in ("swarm", "shooter")) / 2
        out = [(None, 0)]
        for kind, now, gain in (("level", self.level, h["bonus"] / (h["hit"] + h["bonus"] * self.level)), ("armor", self.armor, soft)):
            if now < u["levels"]:
                out.append((kind, gain / 2 / (u["first"] + u["step"] * now)))
        return max(out, key=lambda o: o[1])

    def shop(self):
        h, count = self.plan.hero, len(self.home) + len(self.army)
        self.queue = min(self.queue + DT * self.n * (2 if self.lab and h["lab"] == h["producer"] else 1) / h["seconds"], 3 * self.n)
        full = count >= self.cap()
        kind, worth = self.best_level()
        if self.spend == "count":
            kind = None
        elif self.spend in ("level", "first"):
            if count < 10 * self.n:
                kind = None
            elif not kind and self.spend == "level":
                return
        elif not full and worth < h.get("batch", 1) / h["minerals"] / max(1, count / self.n):
            kind = None
        if kind:
            cost = (self.r["upgrade"]["first"] + self.r["upgrade"]["step"] * getattr(self, kind)) * self.n
            if self.ore >= cost:
                self.ore -= cost
                setattr(self, kind, getattr(self, kind) + 1)
            return
        batch = h.get("batch", 1)
        while self.queue >= 1 and count < self.cap() and self.ore >= h["minerals"]:
            self.ore -= h["minerals"]
            self.queue -= 1
            count += batch
            self.home += [[h["hp"], h["hp"], 1.0] for _ in range(batch)]

    # --- 싸움 ---

    def fight(self, key, squad, foes, core=None):
        """한 자리에서 DT 초 싸운다. 남은 건물 체력을 돌려준다."""
        rng = self.rng
        melee = self.reach < 2
        targets = sorted(range(len(foes)), key=lambda i: ("swarm", "shooter", "boss", "tank", "turret").index(foes[i][0]))
        attackers = len(squad)
        if melee and foes:
            attackers = min(attackers, 5 * len(foes))
        rate = DT / self.gap * self.skill * (1.4 if self.lab and self.plan.hero["lab_techs"] else 1)
        i = 0
        for u in squad[:attackers]:
            for _ in range(int(rate) + (rng.random() < rate % 1)):
                while i < len(targets) and foes[targets[i]][1] <= 0:
                    i += 1
                if i < len(targets):
                    foes[targets[i]][1] -= self.hit(u[2], foes[targets[i]][0])
                elif core is not None:
                    core -= self.hit(u[2], "building", self.sites[key]["armor"])
        slots = 7 * math.sqrt(len(squad))
        for role, _hp in foes:
            gun = self.plan.ground_gun(self.plan.foes[role]["id"])
            if gun["ground_range"] < 64:
                slots -= 1
                if slots < 0:
                    continue
            rate = DT * recipe.FRAMES / gun["ground_cooldown"] * .85
            for _ in range(int(rate) + (rng.random() < rate % 1)):
                if squad:
                    k = min(rng.randrange(len(squad)), rng.randrange(len(squad)))
                    squad[k][0] -= self.hurt(role)
        dead = [f for f in foes if f[1] <= 0]
        for role, _hp in dead:
            score = self.plan.stats[str(self.plan.foes[role]["id"])]["destroy_score"] if role != "turret" else 0
            self.ore += score / 50 * self.plan.ore
        foes[:] = [f for f in foes if f[1] > 0]
        alive = [u for u in squad if u[0] > 0]
        self.lost += len(squad) - len(alive)
        squad[:] = alive
        return core

    # --- 흐름 ---

    def send(self, key, foes, wait=0):
        far, via = self.map[key]
        self.coming.append({"foes": foes, "stops": [(self.t + wait + far[k] / 3.2, k) for k in via["home"]][1:]})

    def step(self):
        self.t += DT
        r = self.r
        self.raid -= DT
        if self.raid <= 0:
            self.raid, self.heat = r["raid_every"], self.heat + 1
            self.ore += (r["stipend"] + self.income) * self.n
            for key, s in self.sites.items():
                if key not in self.broken and (not s["from"] or set(s["from"]) & self.broken):
                    foes = self.group(s["raid"])
                    for step in r["heat"]:
                        if self.heat >= step["from"]:
                            foes += self.group(step["add"])
                    self.send(key, foes)
        for w in [w for w in self.waves if w[0] <= self.t]:
            self.waves.remove(w)
            if self.at == w[1] and not self.moving and self.army:
                self.here[w[1]] += w[2]
            else:
                self.send(w[1], w[2])
        for c in list(self.coming):
            if c["stops"][0][0] <= self.t:
                key = c["stops"].pop(0)[1]
                if key == "home" or key == self.at and self.army and not self.moving:
                    self.here[key] += c["foes"]
                    self.coming.remove(c)
        self.shop()
        # 본진
        at_home = self.at == "home" and not self.moving
        squad = self.home + self.army if at_home else self.home
        foes = self.here["home"]
        if foes:
            if squad:
                self.fight("home", squad, foes)
                if at_home:
                    ids = {id(u) for u in self.army}
                    self.army = [u for u in squad if id(u) in ids]
                    self.home = [u for u in squad if id(u) not in ids]
            if not squad:
                self.hq -= sum(r["foes"][f[0]]["dps"] for f in foes) * DT * .8
                if self.hq <= 0:
                    self.result, self.why = "패", f"{len(self.broken)}곳 부수고 본부가 부서짐"
        else:
            for u in squad:
                u[0] = u[1]
        self.lead()
        self.peak = max(self.peak, len(self.home) + len(self.army))
        final = next(k for k, s in self.sites.items() if s.get("final"))
        if final in self.broken and not self.waves and not any(f[0] == "boss" for f in self.everyone()):
            self.result = "승"
        elif self.t >= self.limit:
            self.result, self.why = "패", f"{len(self.broken)}곳 부수고 시간이 다 됨"

    def everyone(self):
        return [f for v in self.here.values() for f in v] + [f for c in self.coming for f in c["foes"]]

    def go(self, where, seconds):
        self.moving, self.goal = seconds, where

    def lead(self):
        """부대를 움직이는 사람 몫."""
        if self.moving:
            self.moving = max(0, self.moving - DT)
            if not self.moving:
                self.at = self.goal
            return
        speed, key = self.plan.hero["speed"], self.at
        if key != "home":
            foes = self.here[key]
            if not self.army:
                if foes:
                    self.send(key, list(foes))
                    foes.clear()
                self.at = "home"
                return
            if key not in self.broken:
                squad, guard = self.army, self.guards[key]
                self.core[key] = self.fight(key, squad, foes or guard, None if foes or guard else self.core[key]) or self.core[key]
                if self.core[key] <= 0:
                    self.smash(key)
                return
            if foes:
                self.fight(key, self.army, foes)
                return
            if self.waves:
                return
        # 다음에 할 일
        danger = self.here["home"] or any(c["stops"][-1][0] < self.t + 9 for c in self.coming)
        if key == "home":
            if self.here["home"]:
                self.army += self.home
                self.home = []
                return
            self.army += self.home
            self.home = []
            target = next((k for k in self.order if k not in self.broken), None)
            if target is None or not self.army or danger:
                return
            start = self.front or "home"
            far = self.map[start][0][target] / speed + PAD
            full = len(self.army) >= self.cap() * .95 and not self.can_level()
            enough = self.odds(self.army, target) >= self.ready
            late = self.heat >= 5 and self.ready < 10
            if full or enough and len(self.army) >= 4 or late:
                self.go(target, far)
            return
        weak = sum(u[0] for u in self.army) < .75 * sum(u[1] for u in self.army)
        target = next((k for k in self.order if k not in self.broken), None)
        if danger or weak or len(self.home) >= 3 or target is None or self.odds(self.army, target) < self.ready:
            self.go("home", PAD)
        else:
            self.go(target, self.map[key][0][target] / speed)

    def smash(self, key):
        r, s, h = self.r, self.sites[key], self.plan.hero
        self.broken.add(key)
        self.front, self.heat, self.raid, self.hq = key, 0, r["calm"], r["hq"]["hp"]
        self.log.append((key, round(self.t), len(self.army), self.level, self.armor))
        self.waves += [[self.t + b * r["burst_gap"], key, self.group(g)] for b, g in enumerate(s["bursts"])]
        reward = s["reward"]
        self.ore += reward.get("minerals", 0) * self.n
        self.income += reward.get("income", 0)
        self.lab = self.lab or bool(reward.get("lab"))
        if reward.get("supply"):
            each = self.plan.stats[str(h["id"])]["supply"]
            self.extra_cap += self.plan.depots()[1] * reward["supply"] * 16 / each
        top = h["hp"] * r["elite"]["hp"]
        self.home += [[top, top, r["elite"]["hit"]] for _ in range(reward.get("elite", 0) * self.n)]

    def run(self):
        while not self.result:
            self.step()
        return self


def report(plan, players, style, skill, tries):
    games = [War(plan, players, style, skill, seed).run() for seed in range(tries)]
    won = [g for g in games if g.result == "승"]
    mean = lambda v: sum(v) / max(1, len(v))
    why = max((g.why for g in games if g.why), key=[g.why for g in games].count, default="")
    print(f"{players}인 {style:<9} 솜씨 {skill:.2f}  이김 {len(won)}/{tries}  평균 {mean([g.t for g in games]) / 60:4.1f}분  "
          f"많을 때 {mean([g.peak for g in games]) / players:.0f}기  잃은 수 {mean([g.lost for g in games]) / players:.0f}  "
          f"공업 {mean([g.level for g in games]):.0f} 방업 {mean([g.armor for g in games]):.0f}  {why}", flush=True)
    return games


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tries", type=int, default=6)
    p.add_argument("--unit", default="마린")
    p.add_argument("--players", default="1")
    p.add_argument("--only", help="운영 방식 이름을 쉼표로")
    p.add_argument("--skill", default="0.8")
    p.add_argument("--rules")
    p.add_argument("--stats", help="unit-stats --json 결과 파일. 없으면 설치본에서 읽는다")
    p.add_argument("--log", action="store_true")
    a = p.parse_args()
    stats = json.load(open(a.stats, encoding="utf-8")) if a.stats else recipe.unit_table()
    plan = recipe.Plan(stats, a.unit, rules=a.rules)
    for players in map(int, a.players.split(",")):
        for style in (a.only.split(",") if a.only else STYLES):
            for skill in map(float, a.skill.split(",")):
                games = report(plan, players, style, skill, a.tries)
                if a.log:
                    print("   ", games[0].log)


if __name__ == "__main__":
    main()
