"""한 판을 모의로 돌려 난이도를 잰다: python3 balance.py --design 설계.json [--games 24]

게임을 돌리는 것이 아니다. 무리 하나를 한 번의 싸움으로 보고 0.5초씩 나아가는 셈이라 지형, 길찾기,
투사체, 손놀림은 들어 있지 않다. 대신 뽑기와 합치기 확률, 골드와 환전, 업그레이드 값, 공격 형태와 몸집,
방어력, 기지에서 목표까지 걷는 거리는 설계의 값을 그대로 쓴다.
"""
from __future__ import annotations

import argparse
import collections
import math
import random
import statistics

STEP = 0.5
FPS = 23.8                                      # Fastest 프레임/초
SIZE_FACTOR = {0: (1., 1., 1.), 1: (.5, .75, 1.), 2: (1., .5, .25), 3: (1., 1., 1.), 4: (1., 1., 1.)}   # 폭발·진동·일반·무시
SPEED = 3.0                                     # 초당 걷는 타일
LIMIT = 100 * 60                                # 이만큼 지나도 안 끝나면 못 이긴 것으로 친다
# retreat 물러나는 체력, pull 한 번에 끌어오는 무리의 몫, need 싸우러 갈 때 바라는 여유, waste 환전하러 가기 전 머뭇거리는 초
GOOD = {"retreat": .4, "pull": .5, "need": 1.5, "waste": 6, "merge": "wise", "buy": True, "upgrade": True}
SKILL = {
    "good": GOOD,                               # 나온 것을 보고 고른다
    "poor": GOOD | {"retreat": .18, "pull": .75, "need": 1.05, "waste": 25},
    # 아래는 한 가지만 되풀이하는 사람. 싸우는 솜씨는 good 과 같다
    "rash": GOOD | {"retreat": 0., "pull": 1., "need": 0.},                       # 무작정 목표로 간다
    "farm": GOOD | {"need": 99.},                                                 # 소굴 앞에서 약한 적만 잡는다
    "luck": GOOD | {"merge": "never", "upgrade": False},                          # 돈을 뽑기권에만 쓴다
    "forge": GOOD | {"merge": "never", "buy": False},                             # 처음 뽑은 것에 업그레이드만 한다
    "fuse": GOOD | {"merge": "always", "upgrade": False},                         # 뽑아서 합치기만 한다
}
# 선택 항목을 쓰는 사람. 위의 사람들은 options 가 있어도 쓰지 않는다. 그래서 위의 기준은 "안 써도 깰 수 있는가" 가 된다.
WITH = {"cast": {"cast": "wise"}}
SKILL |= {
    "spam": GOOD | {"merge": "never", "upgrade": False, "buy": False, "cast": "always"},      # 돈을 스킬에만 쓴다
}
WORDS = {"good": "생각함", "poor": "서툼", "rash": "돌격만", "farm": "사냥만", "luck": "뽑기만", "forge": "업글만", "fuse": "합치기만", "spam": "스킬만",
         "good+cast": "스킬 씀", "poor+cast": "서툼+스킬"}
HABITS = ("rash", "farm", "luck", "forge", "fuse")


class Unit:
    __slots__ = ("kind", "hp")

    def __init__(self, kind):
        self.kind, self.hp = kind, float(kind["hp"])


class Player:
    def __init__(self, sim, skill, luck):
        who, _, extra = skill.partition("+")
        self.sim, self.luck = sim, luck
        self.s = SKILL[who] | {k: v for k, v in WITH.get(extra, {}).items()}
        self.ready, self.casts = 0., 0
        self.units, self.weapon, self.plate = [], collections.Counter(), collections.Counter()
        self.gold = self.ore = 0.
        self.kills, self.got, self.used = collections.Counter(), set(), False
        self.tickets = collections.Counter({k: v for k, v in sim.p["start"].items() if k != "ore"})
        self.ore += sim.p["start"].get("ore", 0)
        if sim.p.get("few"):
            self.tickets["draw"] += sim.p["few"]["draw"][sim.n - 1]
        self.bought = 0

    def rows(self, pool):
        """지금 이 주머니에서 나올 수 있는 줄. 팀이 이미 가진 것은 게임에서 다시 던지므로 뺀다. 모두 가졌으면 겹쳐도 나온다."""
        d, rows = self.sim.d, self.sim.d.pools[pool]
        have = {u.kind["name"] for p in self.sim.players for u in p.units}
        return [r for r in rows if not (d.once(pool, r[0]) and r[0]["name"] in have)] or rows

    def pull(self, pool):
        rows = self.rows(pool)
        if self.luck == "worst" and not pool.startswith("merge"):     # 뽑기에서 늘 가장 낮은 별만 나온다
            low = min(k["stars"] for k, *_ in rows if "stars" in k)
            rows = [r for r in rows if r[0].get("stars") == low and "unit" in r[0]]
        got = self.sim.rng.choices([r[0] for r in rows], [r[2] - r[1] + 1 for r in rows])[0]
        if "give" in got:
            self.tickets[got["give"]] += got["n"]
        else:
            self.units.append(Unit(got))

    def spend(self):
        """기지에서 하는 일 전부. 걸린 초를 돌려준다."""
        p, took = self.sim.p, 0.
        self.reward()
        b = p["bank"]
        greed = next((u.kind["skill"]["percent"] / 100 for u in self.units if u.kind["skill"].get("type") == "greed"), 1)
        for gold, ore in sorted([(b["gold"], b["ore"])] + ([tuple(b["bulk"])] if b.get("bulk") else []), reverse=True):
            n = self.gold // gold
            self.gold -= n * gold
            self.ore += n * ore * greed
        self.reward()
        for _ in range(60):
            if sum(self.tickets.values()):
                kind = "rare" if self.tickets["rare"] else "draw"
                self.tickets[kind] -= 1
                self.pull(kind)
                took += 3
            elif self.fuse():
                took += 4
            elif self.buy():
                took += 2
            else:
                break
        return took

    def reward(self):
        for n, r in enumerate(self.sim.p["rewards"]):
            (how, what), = r["when"].items()
            have = {"kills": lambda: self.kills[what[0]] >= what[1], "all_kills": lambda: sum(self.kills.values()) >= what,
                    "gold": lambda: self.gold >= what, "ore": lambda: self.ore >= what}[how]()
            if have and n not in self.got:
                self.got.add(n)
                self.take(r["give"])

    def take(self, give):
        self.gold += give.get("gold", 0)
        self.ore += give.get("ore", 0)
        for k in ("draw", "rare"):
            self.tickets[k] += give.get(k, 0)

    def worth(self, kind):
        """지금 업그레이드에서 이 캐릭터의 힘. 아직 남은 적의 평균 방어와 피해에 견준다."""
        armor, blow = self.sim.ahead
        g = kind["guns"]["ground"]
        fire = max(.5, g["damage"] + g["bonus"] * self.weapon[kind["lane"]] - armor) * g["rate"]
        tough = kind["hp"] / max(.05, 1 - (kind["armor"] + self.plate[kind["armor_upgrade"]]) / max(1, blow))
        return math.sqrt(fire * tough)

    def fuse(self):
        how = self.s["merge"]
        if how == "never" or len(self.units) < 2:
            return False
        order = sorted(self.units, key=lambda u: (u.kind["stars"], self.worth(u.kind)))
        a, b = order[0], order[1]
        total = a.kind["stars"] + b.kind["stars"]
        if how == "wise":
            if a.kind["stars"] == self.sim.d.stars or len(self.units) < 3:
                return False
            kept, self.units = self.units, [u for u in self.units if u is not a and u is not b]      # 올리는 둘은 다시 나올 수 있다
            rows, self.units = self.rows(f"merge{total}"), kept
            hope = (sum((hi - lo + 1) * (self.worth(k) if "unit" in k else self.worth(a.kind) * k["n"]) for k, lo, hi, _ in rows)
                    / sum(hi - lo + 1 for _, lo, hi, _ in rows))
            # 셋 넘게 남으면 머릿수보다 센 캐릭터 하나가 낫다. 회복하고 업그레이드할 것도 줄어든다.
            if hope * (1.25 if len(self.units) > 4 else 1.05) < self.worth(a.kind) + self.worth(b.kind):
                return False
        elif a.kind["stars"] == b.kind["stars"] == self.sim.d.stars:
            return False
        self.units.remove(a)
        self.units.remove(b)
        self.pull(f"merge{total}")
        return True

    def main(self):
        """지금 가장 세서 업그레이드할 공격 계열과 방어."""
        power = collections.Counter()
        for u in self.units:
            power[u.kind["lane"], u.kind["armor_upgrade"]] += u.kind["dps"]
        return power.most_common(1)[0][0]

    def reserve(self):
        """스킬 한 번 값은 남겨 둔다. 업그레이드가 반은 되기 전에는 업그레이드가 먼저다."""
        if self.s.get("cast") != "wise" or not self.sim.d.skill or not any(u.kind["name"] in self.sim.heroes for u in self.units):
            return 0
        return self.sim.d.skill["price"] if max(self.weapon.values(), default=0) >= self.sim.p["upgrade"]["levels"] / 2 else 0

    def cast(self, rows, pull, whole):
        """스킬을 쓴다. 죽은 적은 골드를 안 준다. 둘레에 끌려온 적만 죽는다."""
        how, s = self.s.get("cast"), self.sim.d.skill
        if not how or not s or self.sim.t < self.ready or self.ore < s["price"]:
            return
        for c in s["casts"]:
            if not any(u.kind["name"] == c["character"] and u.hp > 0 for u in self.units):
                continue
            room, hit = c["reach"] ** 2 / 2, []             # 한 타일에 반 마리쯤 선다
            for row in rows:
                n = int(min(c["kills"].get(row[0], 0), math.ceil(row[1] * pull), room))
                if n > 0:
                    hit.append((row, n))
                    room -= n
            if not hit:
                continue
            crew = self.sim.crew()
            saved = sum(n * self.sim.life[row[0]]
                        / max(1e-6, sum(self.sim.ours(p, u.kind, self.sim.foes[row[0]]) for p, u in crew)) for row, n in hit)
            # 싸움을 4초 넘게 줄이거나, 다쳤는데 1초는 줄일 때 쓴다. 아니면 아낀다.
            if how == "wise" and saved < (1 if sum(u.hp for _, u in crew) < .7 * whole else 4):
                continue
            for row, n in hit:
                row[1] -= n
                if row[1] <= 0:
                    rows.remove(row)
            self.ore -= s["price"]
            self.ready, self.casts = self.sim.t + s["cooldown"], self.casts + 1
            return

    def cost(self, level):
        up = self.sim.p["upgrade"]
        return up["price"] + up["step"] * level

    def buy(self):
        up, price = self.sim.p["upgrade"], self.sim.p["prices"]["draw"]
        want = []
        if self.s["upgrade"] and self.units:
            lane, plate = self.main()
            if self.weapon[lane] < up["levels"]:
                want.append((self.cost(self.weapon[lane]), "weapon", lane))
            if self.plate[plate] < up["levels"]:
                want.append((self.cost(self.plate[plate]) * 1.1, "plate", plate))
        if self.s["buy"] and (not self.s["upgrade"] or not want or price < 2.2 * min(want)[0]):
            want = [(price, "ticket", None)]
        if not want:
            return False
        cost, what, key = min(want, key=lambda w: w[0])
        cost = price if what == "ticket" else self.cost((self.weapon if what == "weapon" else self.plate)[key])
        if self.ore < cost + self.reserve():
            return False
        self.ore -= cost
        if what == "ticket":
            self.tickets["draw"] += 1
            self.bought += 1
        else:
            (self.weapon if what == "weapon" else self.plate)[key] += 1
        return True


class Sim:
    def __init__(self, design, far, people, skill="good", luck="normal", seed=0):
        self.d, self.p, self.n, self.rng, self.t = design, design.plan, people, random.Random(seed), 0.
        self.foes = dict(design.foes)
        self.boss, self.call = design.last_boss(), None
        if design.boss:                             # 보스는 사람 수마다 정한 체력 그대로이고 부하를 부른다
            c = design.boss["call"]
            self.foes[self.boss], self.call = design.body(people), (c["mob"], c["count"][people - 1], c["every"], c["cap"][people - 1])
        self.life = {m: f["hp"] for m, f in self.foes.items()}
        self.wound, self.duel = self.life.get(self.boss, 0), 0.      # 물러나도 보스가 다친 것은 남는다. 보스와 싸운 초
        self.regions = sorted(design.regions, key=lambda r: far.get(r["id"], 50))
        self.far = {r["id"]: far.get(r["id"], 50) for r in self.regions}
        self.camps, self.hurt = {}, {}
        for r in self.regions:
            rows = [self.fit(g["mobs"]) for g in r["groups"]] + [{r["target"]["role"]: 1}]
            self.camps[r["id"]] = rows
        self.sprung, self.marks, self.falls = set(), [], 0
        self.heroes = {c["character"] for c in design.skill["casts"]} if design.skill else set()
        self.players = [Player(self, skill, luck) for _ in range(people)]
        self.look_ahead()
        self.idle = 0

    def fit(self, mobs):
        """사람 수에 맞춘 적의 수."""
        return {m: self.d.share(n, self.n) for m, n in mobs.items()}

    def look_ahead(self):
        """남은 적의 평균 방어와 피해. 무엇을 키울지 고를 때 본다."""
        left = [(self.foes[m], n) for r in self.regions[:len(self.marks) + 2] for c in self.camps[r["id"]] for m, n in c.items()]
        total = sum(n * f["hp"] for f, n in left) or 1
        armor = sum(f["armor"] * n * f["hp"] for f, n in left) / total
        hits = [(max(g["damage"] for g in f["guns"].values()), n) for f, n in left if f["guns"]]
        self.ahead = armor, sum(d * n for d, n in hits) / max(1, sum(n for _, n in hits))

    # --- 화력 ---

    def ours(self, p, kind, foe):
        g = kind["guns"].get("air" if foe["flyer"] else "ground")
        if not g:
            return 0.
        hit = max(.5, (g["damage"] + g["bonus"] * p.weapon[kind["lane"]] - foe["armor"]) * SIZE_FACTOR[g["type"]][foe["size"] - 1])
        extra = 0.
        s = kind["skill"]
        if s.get("type") == "summon":
            extra = sum(max(.5, s["damage"] - foe["armor"]) * w["rate"] for side, w in self.d.guns(s["unit"]).items()
                        if side == ("air" if foe["flyer"] else "ground")) * s["cap"] * .5
        return hit * g["rate"] * (.75 if kind["melee"] else .9) + extra

    def theirs(self, foe, p, kind):
        g = foe["guns"].get("air" if kind["flyer"] else "ground")
        if not g:
            return 0.
        armor = kind["armor"] + p.plate[kind["armor_upgrade"]] * (.6 if kind["shielded"] else 1)      # 실드에는 방어가 안 먹는다
        return max(.5, (g["damage"] - armor) * SIZE_FACTOR[g["type"]][kind["size"] - 1]) * g["rate"] * (.7 if foe["melee"] else .85)

    def crew(self):
        return [(p, u) for p in self.players for u in p.units]

    def margin(self, camp, pull=1.):
        """이 무리와 싸울 때의 여유. 1 이면 비긴다."""
        crew = self.crew()
        if not crew:
            return 0.
        time = 0.
        for m, n in camp.items():
            fire = sum(self.ours(p, u.kind, self.foes[m]) for p, u in crew)
            if not fire:
                return 0.
            time += n * self.life[m] / fire
        call = self.call if self.boss in camp else None
        if call:                                    # 보스를 때리는 동안 나오는 부하도 잡아야 한다
            fire = sum(self.ours(p, u.kind, self.foes[call[0]]) for p, u in crew)
            time += time // call[2] * call[1] * self.life[call[0]] / max(1, fire)
            camp = {**camp, call[0]: camp.get(call[0], 0) + call[1]}
        pain = sum(min(n * pull, 6 * len(crew)) * sum(self.theirs(self.foes[m], p, u.kind) for p, u in crew) / len(crew) for m, n in camp.items())
        return sum(u.hp for _, u in crew) / max(1e-6, pain * time * .55)

    # --- 싸움 ---

    def fight(self, camp, extra=None, stop=None) -> bool:
        """camp 를 다 잡으면 True. 물러나면 남은 만큼 camp 에 남긴다."""
        s = self.players[0].s
        stop = s["retreat"] if stop is None else stop
        rows = [[m, n, self.life[m]] for m, n in camp.items() if n > 0]
        call = self.call if self.boss in camp else None
        for row in rows:
            if row[0] == self.boss:
                row[2] = self.wound
        # 때리는 적부터 잡고 건물은 나중에
        rows.sort(key=lambda r: (not self.foes[r[0]]["guns"], self.foes[r[0]]["still"], self.foes[r[0]]["hp"]))
        whole = sum(u.kind["hp"] for _, u in self.crew())
        ours = {(id(p), id(u.kind), m): self.ours(p, u.kind, self.foes[m]) for p, u in self.crew() for m, *_ in rows}
        begin, more, wait = self.t, 0., 0.
        if call:
            ours |= {(id(p), id(u.kind), call[0]): self.ours(p, u.kind, self.foes[call[0]]) for p, u in self.crew()}
        while rows and self.crew():
            self.t += STEP
            if self.boss in camp:
                self.duel += STEP
            if call:
                wait += STEP
                here = next((x for x in rows if x[0] == call[0]), None)
                if wait >= call[2] and (here[1] if here else 0) <= call[3] - call[1]:
                    wait = 0.
                    if here:
                        here[1] += call[1]
                    else:                           # 부하부터 잡는다
                        rows.insert(0, [call[0], call[1], self.life[call[0]]])
            if extra:
                more += STEP * extra[1]
                if more >= 1 and extra[0]:
                    n = int(more)
                    more -= n
                    crew = self.crew()
                    hit = self.foes[extra[0]]
                    for _ in range(n):              # 소굴에서 나온 적 하나를 잡는 동안 맞는 몫
                        fire = sum(self.ours(p, u.kind, hit) for p, u in crew) or 1
                        p, u = self.rng.choice(crew)
                        u.hp -= self.theirs(hit, p, u.kind) * min(10, self.life[extra[0]] / fire + 1)
                        self.pay(extra[0], crew)
            for p in self.players:
                p.cast(rows, s["pull"], whole)
            crew = self.crew()
            for p, u in crew:
                if not rows:
                    break
                power = ours[id(p), id(u.kind), rows[0][0]] * STEP
                if not power:                       # 이 적을 못 때리면 때릴 수 있는 적으로
                    row = next((r for r in rows if ours[id(p), id(u.kind), r[0]]), None)
                    if row is None:
                        continue
                    power = ours[id(p), id(u.kind), row[0]] * STEP
                else:
                    row = rows[0]
                row[2] -= power
                while row[2] <= 0 and row in rows:
                    self.pay(row[0], crew)
                    row[1] -= 1
                    row[2] += self.life[row[0]]
                    if row[1] <= 0:
                        rows.remove(row)
            width = 7 * len(crew)
            for m, n, _ in rows:
                foe = self.foes[m]
                if not foe["guns"] or width <= 0:
                    continue
                n = min(max(1, math.ceil(n * s["pull"])), width)
                width -= n
                for part in range(min(3, n)):
                    alive = [(p, u) for p, u in crew if u.hp > 0]
                    if not alive:
                        break
                    p, u = self.rng.choices(alive, [2 if u.kind["melee"] else 1 for _, u in alive])[0]
                    u.hp -= self.theirs(foe, p, u.kind) * STEP * n / min(3, n)
            self.wound = next((x[2] for x in rows if x[0] == self.boss), self.wound)
            self.bury()
            if sum(u.hp for _, u in self.crew()) < stop * whole or self.t - begin > 600:
                camp.clear()
                camp.update({m: n for m, n, _ in rows})
                return False
        camp.clear()
        camp.update({m: n for m, n, _ in rows})
        return not rows

    def bury(self):
        for p in self.players:
            dead = [u for u in p.units if u.hp <= 0]
            if dead:
                self.falls += len(dead)
                p.units = [u for u in p.units if u.hp > 0]
                if not p.units and not p.used and not sum(p.tickets.values()):
                    p.used = True
                    p.tickets["draw"] += 1

    def pay(self, role, crew):
        """마지막으로 때린 한 사람이 점수를 갖는다."""
        p, _ = self.rng.choice(crew)
        p.gold += self.foes[role]["score"]
        p.kills[role] += 1

    # --- 한 판 ---

    def run(self) -> dict:
        s = self.players[0].s
        far_nest = sorted((self.far[r["id"]] * .6, r["id"], n) for r in self.regions for n in r.get("nests", ()))
        while self.t < LIMIT:
            self.t += s["waste"] + max(p.spend() for p in self.players)
            for p in self.players:
                for u in p.units:
                    u.hp = u.kind["hp"]
            if not self.crew():
                if any(sum(p.tickets.values()) for p in self.players):
                    continue
                return self.result("wipe")
            self.look_ahead()
            open_ = [(r, self.camps[r["id"]][0]) for r in self.regions if self.camps[r["id"]]]
            best = [(self.margin(c, s["pull"]) / (1 + self.far[r["id"]] / 400), n, r, c) for n, (r, c) in enumerate(open_)]
            best = [b for b in best if b[0] >= s["need"]]
            if best:                                # 이길 만한 곳 가운데 가장 가까운 구역
                _, _, r, _ = min(best, key=lambda b: b[1])
            elif s["need"] == 0 or (self.idle > 14 and s["need"] < 9):
                r = open_[0][0]                     # 더 나아질 것이 없으면 부딪혀 본다
            else:
                self.hunt(far_nest)
                continue
            self.idle = 0
            self.go(r)
            if len(self.marks) == len(self.regions):
                return self.result("win")
        return self.result("time")

    def hunt(self, nests):
        """소굴에서 나오는 약한 적을 잡아 골드를 모은다."""
        before = sum(p.gold + p.ore * 10 for p in self.players)
        alive = [x for x in nests if self.camps[x[1]] or True]
        for dist, rid, nest in sorted(alive, key=lambda x: -self.foes[x[2]["mob"]]["score"]):
            wave = {nest["mob"]: self.d.brood(nest["count"], self.n)}
            if self.margin(wave) > 2.5:
                self.t += dist / SPEED * 2
                stop = self.t + 60
                while self.t < stop and self.crew():
                    gap = nest["every"]
                    start = self.t
                    if not self.fight(dict(wave), stop=.5):
                        break
                    self.t = max(self.t, start + gap)
                break
        else:
            self.t += 30
        gain = sum(p.gold + p.ore * 10 for p in self.players) - before
        rich = min(self.cost_next(p) for p in self.players) if self.players else 0
        self.idle += 1 if gain <= 0 or rich == math.inf else .35

    @staticmethod
    def cost_next(p):
        up = p.sim.p["upgrade"]
        grow = p.s["upgrade"] and any(p.weapon[u.kind["lane"]] < up["levels"] for u in p.units)
        return 0 if grow or p.s["buy"] else math.inf

    def go(self, r):
        s, camps = self.players[0].s, self.camps[r["id"]]
        whole = len(r["groups"]) + 1
        step = self.far[r["id"]] / whole
        self.t += self.far[r["id"]] * (.4 + .6 * (whole - len(camps)) / whole) / SPEED
        nest = next(((n["mob"], self.d.brood(n["count"], self.n) / n["every"]) for n in r.get("nests", ())), None)
        if r.get("ambush") and r["id"] not in self.sprung:
            self.sprung.add(r["id"])
            surprise = self.fit(r["ambush"]["mobs"])
            if not self.fight(surprise, stop=min(s["retreat"], .25)):
                camps.insert(0, surprise)
                self.t += self.far[r["id"]] / SPEED
                return
        while camps:
            if self.margin(camps[0], s["pull"]) < s["need"] * .8 and self.idle == 0 and s["need"] and len(camps) < whole:
                break
            if not self.fight(camps[0], nest):
                break
            camps.pop(0)
            self.t += step / SPEED
        if not camps:
            self.marks.append(self.t)
            for p in self.players:
                p.take(r.get("bonus", {}))
        self.t += self.far[r["id"]] / SPEED

    def result(self, how):
        return {"how": how, "t": self.t, "marks": self.marks, "falls": self.falls,
                "level": max((max(p.weapon.values(), default=0) for p in self.players), default=0),
                "stars": max((u.kind["stars"] for _, u in self.crew()), default=0), "bought": sum(p.bought for p in self.players),
                "duel": self.duel, "casts": sum(p.casts for p in self.players)}


def trial(design, far, people, games, skill="good", luck="normal", seed=0) -> dict:
    runs = [Sim(design, far, people, skill, luck, seed + i).run() for i in range(games)]
    won = [r for r in runs if r["how"] == "win"]
    share = lambda how: sum(r["how"] == how for r in runs) / games
    gaps = [[b - a for a, b in zip([0, *r["marks"]], r["marks"])] for r in won]
    slow = collections.Counter(g.index(max(g)) for g in gaps).most_common(1)
    fast = collections.Counter(g.index(min(g)) for g in gaps).most_common(1)
    middle = lambda values: statistics.median(values) if won else math.nan
    return {"win": share("win"), "wipe": share("wipe"), "time": share("time"),
            "minutes": statistics.median(r["t"] for r in won) / 60 if won else math.nan,
            "first": statistics.median(r["marks"][0] if r["marks"] else LIMIT for r in runs) / 60,
            "gap": middle([max(g) / 60 for g in gaps]), "share": middle([max(g) / r["t"] for g, r in zip(gaps, won)]),
            "rush": middle([min(g) / 60 for g in gaps]), "slow": slow[0][0] + 1 if slow else 0, "fast": fast[0][0] + 1 if fast else 0,
            "marks": [statistics.median(r["marks"][i] for r in won) / 60 for i in range(len(design.regions))] if won else [],
            "reach": statistics.median(len(r["marks"]) for r in runs), "falls": statistics.median(r["falls"] for r in runs),
            "level": statistics.median(r["level"] for r in runs), "stars": statistics.median(r["stars"] for r in runs),
            "duel": middle([r["duel"] for r in won]), "casts": statistics.mean(r["casts"] for r in runs)}


def line(x, people, skill, luck="normal") -> str:
    return (f"{people}인 {WORDS[skill]:4} {'운 최악' if luck == 'worst' else '운 보통'} | 이김 {x['win']:4.0%}  전멸 {x['wipe']:4.0%}  안 끝남 {x['time']:4.0%} | "
            f"{x['minutes']:5.1f}분, 끝낸 구역 {x['reach']:.0f}, 업글 {x['level']:.0f}, 쓰러짐 {x['falls']:.0f}"
            + (" | " + " ".join(f"{m:.0f}" for m in x["marks"]) if x["marks"] else "")
            + (f" | 보스 {x['duel']:.0f}초" if x["duel"] > 0 else "") + (f" | 스킬 {x['casts']:.1f}번" if x["casts"] else ""))


# 최소 품질의 기준. 근거는 NOTES.md 에 있다.
RULE = {"good": .8, "poor": .35, "worst": .5, "habit": .25, "shortest": 20, "longest": 70, "first": 12, "gap": 12, "share": .4, "rush": 1, "kill": 10, "boss": (45, 120),
        "drop": .1, "cast": .3}         # 선택 항목: 써서 떨어져도 되는 승률, 스킬을 쓸 만한 때가 한 판에 오는 수


def first_kill(design, far) -> float:
    """정원이 다 찼을 때, 막 뽑은 가장 약한 별 1 이 가장 가까운 소굴의 졸개 하나를 잡는 초. 길면 첫 캐릭터가 형편없어 보인다."""
    sim = Sim(design, far, design.people)
    mobs = [n["mob"] for r in sim.regions for n in r.get("nests", ())]
    if not mobs:
        return 0.
    foe = design.foes[mobs[0]]
    return max(foe["hp"] / max(.01, sim.ours(sim.players[0], k, foe)) for k in design.kinds if k["stars"] == 1)


def verdict(design, far, games=16) -> tuple[list[str], list[str]]:
    """설계를 돌려 보고 (보고 줄, 거절할 까닭) 을 낸다."""
    report, bad = [], []

    def run(people, skill, luck="normal", n=games):
        x = trial(design, far, people, n, skill, luck)
        report.append(line(x, people, skill, luck))
        return x
    duels = {}
    crowds = sorted({1, design.people} | ({(design.people + 1) // 2} if design.people > 2 else set()))
    for people in crowds:
        x = run(people, "good")
        duels[people] = x["duel"]
        if games < 64 and x["win"] >= RULE["good"] and (x["gap"] > RULE["gap"] or x["share"] > RULE["share"] or not RULE["shortest"] <= x["minutes"] <= RULE["longest"]):
            x = run(people, "good", n=64)                       # 판이 적으면 가운데 값이 흔들린다. 걸리면 늘려서 정한다
        if x["win"] < RULE["good"]:
            bad.append(f"{people}인이 잘해도 {x['win']:.0%} 만 이깁니다({RULE['good']:.0%} 는 되어야 합니다). "
                       f"막힌 곳은 {x['reach'] + 1:.0f}번째 구역입니다. 그 구역 적의 armor 나 수를 줄이거나 mob_percent 의 {people}인 몫을 낮추세요")
            continue
        if not RULE["shortest"] <= x["minutes"] <= RULE["longest"]:
            way = "적의 체력이나 수를 늘리세요" if x["minutes"] < RULE["shortest"] else "적의 체력을 줄이거나 환전 비율을 올리세요"
            bad.append(f"{people}인 한 판이 {x['minutes']:.0f}분입니다. {RULE['shortest']}~{RULE['longest']}분에 맞추세요. {way}")
        if x["first"] > RULE["first"]:
            bad.append(f"{people}인이 첫 구역을 끝내는 데 {x['first']:.0f}분 걸립니다. {RULE['first']}분 안쪽이 되게 첫 구역을 약하게 하세요")
        if x["gap"] > RULE["gap"] or x["share"] > RULE["share"]:
            bad.append(f"{people}인이 {x['slow']}번째로 끝내는 구역에서 {x['gap']:.0f}분 막힙니다(한 판의 {x['share']:.0%}). {RULE['gap']}분, "
                       f"{RULE['share']:.0%} 안쪽으로 줄이세요. 그 구역 무리의 damage 를 먼저 낮추고, 안 풀리면 armor 를 낮추거나 앞 구역 bonus 를 올리세요")
        if x["rush"] < RULE["rush"]:
            bad.append(f"{people}인이 {x['fast']}번째 구역을 {x['rush'] * 60:.0f}초 만에 지나갑니다. {RULE['rush']}분은 걸리게 무리를 늘리거나 앞 구역과 합치세요")
    if design.last_boss():                          # 보스는 사람 수마다 다르니 모든 사람 수로 잰다
        for people in range(1, design.people + 1):
            took, (low, high) = duels[people] if people in duels else run(people, "good")["duel"], RULE["boss"]
            if took < low:
                bad.append(f"{people}인이 마지막 보스를 {took:.0f}초 만에 잡습니다. {low}초는 버텨야 합니다. "
                           + ("boss.fewer 나 그 역할의 hp 를 올리세요" if design.boss else "boss 를 적어 사람 수마다 체력을 정하세요. 체력이 하나면 사람 수마다 시간이 크게 달라집니다"))
            elif took > high:
                bad.append(f"{people}인이 마지막 보스와 {took:.0f}초 싸웁니다. {high}초 안쪽이 되게 hp 나 boss.call 의 count 를 줄이세요")
    slow = first_kill(design, far)
    if slow > RULE["kill"]:
        bad.append(f"막 뽑은 별 1 이 처음 나오는 졸개 하나를 잡는 데 {slow:.0f}초 걸립니다({design.people}인). {RULE['kill']}초 안쪽이 되게 그 졸개의 hp 를 낮추세요. "
                   "별 1 을 세게 하면 업그레이드 없이도 이기게 됩니다")
    for people in {1, design.people}:
        x = run(people, "poor")
        if x["win"] < RULE["poor"]:
            bad.append(f"{people}인이 서툴게 하면 {x['win']:.0%} 만 이깁니다. 초반 구역을 쉽게 하거나 보상을 늘리세요")
    x = run(1, "good", "worst")
    if .25 <= x["win"] < RULE["worst"] and games < 64:          # 판이 적으면 59% 도 31% 로 나온다. 애매하면 늘려서 정한다
        x = run(1, "good", "worst", n=64)
    if x["win"] < RULE["worst"]:
        bad.append("뽑기 운이 나쁘면 이길 수 없습니다. 합치기의 성공 몫이나 별 1 의 능력치를 올리세요")
    for habit in HABITS:
        x = run(1, habit)
        if RULE["habit"] < x["win"] < .5 and games < 64:        # 판이 적으면 17% 도 31% 로 나온다. 애매하면 늘려서 정한다
            x = run(1, habit, n=64)
        if x["win"] > RULE["habit"]:
            tip = {"rash": "첫 구역부터 지키는 무리를 늘리세요", "farm": "소굴의 적이 주는 골드를 줄이세요", "luck": "뒤 구역 적의 armor 를 올리세요",
                   "forge": "뒤 구역 적을 늘리거나 upgrade.levels 를 낮추세요", "fuse": "뒤 구역 적의 armor 를 올리세요"}[habit]
            bad.append(f"{WORDS[habit]} 해도 {x['win']:.0%} 이깁니다. 고민할 것이 없어집니다. {tip}")
    if design.skill:
        extra(design, run, crowds, bad)
    if design.eud:                                  # 끈 채로도 놀 만해야 한다. 모자란 것을 EUD 로 메우지 않는다
        plain = design.without_eud()
        for people, skill, luck, key in [(n, "good", "normal", "good") for n in crowds] + [(n, "poor", "normal", "poor") for n in sorted({1, design.people})] \
                + [(1, "good", "worst", "worst")]:
            x = trial(plain, far, people, games, skill, luck)
            report.append("EUD 끔: " + line(x, people, skill, luck))
            if x["win"] < RULE[key]:
                bad.append(f"options.eud_roles 를 끄면 {people}인 {WORDS[skill]}{'(운 최악)' if luck == 'worst' else ''} 이 {x['win']:.0%} 만 이깁니다. 끈 채로 먼저 맞춘 다음 켜세요")
    return report, bad


def extra(design, run, crowds, bad) -> None:
    """선택 항목을 켰을 때만 더 본다. 앞의 줄은 모두 안 쓰는 사람이라, 거기서 통과했으면 안 써도 깰 수 있다."""
    for people in crowds:
        x = run(people, "good+cast")
        if x["win"] < RULE["good"]:
            bad.append(f"options 를 쓰면 {people}인이 {x['win']:.0%} 만 이깁니다. 쓸수록 손해입니다. skill.price 를 낮추세요")
        elif not RULE["shortest"] <= x["minutes"] <= RULE["longest"]:
            bad.append(f"options 를 쓰면 {people}인 한 판이 {x['minutes']:.0f}분입니다. {RULE['shortest']}~{RULE['longest']}분에 맞추세요. "
                       "짧으면 skill 의 kills 를 줄이거나 cooldown 을 늘리고, 길면 반대로 하세요")
    used = 0.
    for people in sorted({1, design.people}):
        without, x = run(people, "poor", n=48)["win"], run(people, "poor+cast", n=48)
        used = max(used, x["casts"])
        if x["win"] < without - RULE["drop"]:
            bad.append(f"options.skill: {people}인이 서툴 때 쓰면 이기는 판이 {without:.0%} 에서 {x['win']:.0%} 로 줄어듭니다. price 를 낮추세요")
        if run(people, "spam")["win"] > RULE["habit"]:
            bad.append(f"options.skill: {people}인이 {WORDS['spam']} 해도 이깁니다. kills 를 줄이거나 cooldown 을 늘리세요")
    if used < RULE["cast"]:
        bad.append(f"options.skill: 쓸 만한 때가 한 판에 {used:.1f}번뿐입니다({RULE['cast']}번은 되어야 합니다). "
                   "kills 나 reach 를 늘리거나, price 를 낮추거나, 별이 낮은 캐릭터에게 주세요")


def main() -> None:
    import recipe
    ap = argparse.ArgumentParser(description="설계의 난이도를 모의로 잰다")
    ap.add_argument("--games", type=int, default=24)
    recipe.add_design_options(ap)
    args = ap.parse_args()
    design = recipe.design_from(args)
    import os
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        _, _, bad, far = recipe.survey(design, os.path.join(tmp, "a.scx"))
    recipe.refuse(bad)
    report, bad = verdict(design, far, args.games)
    print("\n".join(report + ["", *(bad or ["기준을 모두 통과했습니다"])]))


if __name__ == "__main__":
    main()
