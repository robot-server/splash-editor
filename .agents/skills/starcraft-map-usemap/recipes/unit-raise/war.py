"""난이도 모의: 설계를 여러 운영 방식으로 끝까지 놀아 본다.

    python3 war.py --design 설계.json [--piece 조각.json] [--players 1,3] [--only 이름,이름] [--log]

무리의 체력과 수로 셈하고 컨트롤은 솜씨 하나로 어림한다. 숫자는 설계끼리, 방식끼리 견주는 데 쓰고 게임에서의
느낌은 따로 확인한다. 유닛이 몇 종류든, 뽑든 고르든 합치든 같은 식으로 센다. 능력(skill), 순간이동(jump), 스스로 움직이는
적 기지(towns)는 못 센다. 기지는 부술 건물의 체력으로만 친다.
"""
import argparse
import math
import random

import rules
from plan import item
from common import CYCLE, MULTIPLY, RecipeError

DT = .5
EVERY = "train draw merge hero power armor healer"
STYLES = {"제대로": (EVERY, "ready"), "무조건 돌격": (EVERY, "always"), "오래 모으기": (EVERY, "late"), "업글 없이": ("train draw merge hero healer", "ready"),
          "업글만": ("power armor healer", "ready"), "영웅 없이": ("train draw merge power armor healer", "ready"), "합치기 없이": ("train draw hero power armor healer", "ready")}
STALL = 6                         # 한 무리나 건물 다음까지 이만큼(분) 걸리면 알린다


class War:
    def __init__(self, plan, far, players=None, style="제대로", skill=.8, seed=0, limit=7200, level=None, pick=0):
        d = plan.d
        self.plan, self.d, self.far, self.skill, self.limit = plan, d, far, skill, limit
        self.p = players or plan.half
        buys, self.when = STYLES[style]
        self.buys, self.rng, self.t = set(buys.split()), random.Random(seed), 0.0
        row = next((r for r in (plan.levels or {}).get("rows", []) if r["name"] == level), {})
        self.rate = row.get("percent", 100) / 100
        self.kinds, self.foes = plan.ours, plan.foes
        self.lines = {k: self.line(u) for k, u in self.kinds.items()}
        self.power, self.armor = ({line[i]: d["upgrade"]["start"] for line in self.lines.values()} if d["upgrade"]["start"] else {} for i in (0, 1))      # 업그레이드 번호 → 단계
        self.ore, self.score, self.tickets, self.queue, self.rare = d["start"]["ore"] * self.p, 0.0, 0, 0.0, d["start"]["rare"] * self.p
        self.home, self.field, self.wound = {}, {}, {}
        self.at, self.goal, self.walk, self.boss, self.result, self.why = "home", None, 0.0, None, None, ""
        self.broken, self.cleared, self.bought, self.made, self.heals = {}, [], 0, 0, 0
        self.here = {"home": {}, **{s["id"]: {} for s in plan.sites}}
        self.core = {s["id"]: s["hp"] for s in plan.sites}
        for t in plan.towns:                                     # 컴퓨터가 무엇을 짓고 보낼지는 모른다. 놓인 건물을 부수는 시간만 더한다
            near = min((s for s in plan.sites if s["need"]), key=lambda s: math.dist(s["at"], t["at"]))
            self.core[near["id"]] += sum(plan.stat(u)["hp"] + plan.stat(u)["shields"] for u, *_ in t["placed"] if plan.stat(u)["hp"] < 99999)
        self.coming, self.waves, self.clock, self.mend, self.trip = [], [], {}, 0.0, 0
        self.idle, self.kills, self.paid, self.lives = 0.0, {}, set(), d["start"]["revive"]
        self.raids = sorted((r["seconds"], r["foes"]) for r in d["raids"])
        self.sure = self.rng.uniform(.9, 1.1)
        start = d["start"]
        if start["how"] == "given":
            self.home = {k: n * self.p for k, n in start["give"].items()}
        elif start["how"] == "pick":
            one = start["picks"][pick]
            self.home = {one["unit"]: one.get("count", 1) * self.p}
        self.tickets = start["tickets"] * self.p
        self.spread(row.get("laid", 0))

    def spread(self, extra):
        """깔린 떼, 포탑, 매복을 그것을 만날 건물에 나눠 맡긴다. 먼 것부터 만난다."""
        plan, self.mobs = self.plan, {s["id"]: [] for s in self.plan.sites}
        for i, h in enumerate(plan.hordes, 1):
            near = [s for s in plan.sites if s["room"] == h["room"] and s["need"]] or [s for s in plan.sites if s["need"]]
            site = min(near, key=lambda s: math.dist(s["at"], h["at"]))
            times = 1 + (i * extra // 100 > (i - 1) * extra // 100)
            group = {k: plan.laid(n, self.p) * times for k, n in h["foes"].items()}
            for key, x, y in plan.posts:
                if min(plan.hordes, key=lambda o: math.dist(o["at"], (x, y))) is h:
                    group[key] = group.get(key, 0) + 1
            self.mobs[site["id"]].append((-math.dist(site["at"], h["at"]), i, group))
        for t in self.d["traps"]:
            site = min(plan.sites, key=lambda s: math.dist(s["at"], t["at"]))
            self.mobs[site["id"]].append((-math.dist(site["at"], t["at"]), 0, self.more(t["foes"])))
        if not plan.hordes:
            for key, x, y in plan.posts:
                site = min(plan.sites, key=lambda s: math.dist(s["at"], (x, y)))
                self.mobs[site["id"]] = self.mobs[site["id"]] or [(0, 0, {})]
                self.mobs[site["id"]][0][2][key] = self.mobs[site["id"]][0][2].get(key, 0) + 1
        for rows in self.mobs.values():
            rows.sort(key=lambda r: r[:2])

    def more(self, group):
        """설계에 혼자일 때로 적은 무리가 이 사람 수에서 나오는 수."""
        return {k: self.plan.many(n, self.p) for k, n in group.items()}

    # --- 값 ---

    def line(self, u):
        """유닛이 받는 (공업, 방업) 번호."""
        parts = self.plan.parts(u["id"])
        gun = next((s["ground_dmg_upgrade"] for s in parts if s["ground_weapon"] < 130), next((s["air_dmg_upgrade"] for s in parts), 61))
        return gun, parts[0]["armor_upgrade"]

    def hit(self, k, f, more=0):
        """우리 k 가 적 f 를 한 번 때려 깎는 체력. 못 때리면 0."""
        u = self.kinds[k]
        if not u["air" if f["flyer"] else "ground"]:
            return 0
        blow = u["hit"] + u["bonus"] * (self.power.get(self.lines[k][0], 0) + more)
        return max(.5, (blow - f["armor"]) * MULTIPLY[u["type"]][f["size"]]) * u["hits"]

    def hurt(self, f, k, more=0):
        u = self.kinds[k]
        if u["flyer"] and not f["air"]:
            return 0
        return max(.5, (f["hit"] - u["armor"] - self.armor.get(self.lines[k][1], 0) - more) * MULTIPLY[f["type"]][u["size"]]) * f["hits"]

    def pool(self, f):
        return f["hp"] + f["shield"]

    def body(self, k):
        return self.kinds[k]["hp"] + self.kinds[k]["shield"]

    def worth(self, k, near):
        """유닛 하나의 값어치: 다음 적을 상대로 (초당 피해 × 버티는 시간) 의 제곱근."""
        whole = sum(near.values())
        blow = sum(n * min(self.pool(self.foes[f]), self.hit(k, self.foes[f])) for f, n in near.items()) / whole / self.kinds[k]["gap"]
        pain = sum(n * self.hurt(self.foes[f], k) / self.foes[f]["gap"] for f, n in near.items()) / whole
        return math.sqrt(blow * self.body(k) / max(.2, pain)) + .01

    def next_foes(self):
        """다음에 만날 적들 {이름: 수}."""
        out, target = {}, self.target()
        if target:
            s = self.site(target)
            for g in [m[2] for m in self.mobs[target][:2]] + s["burst"] + [w["foes"] for w in s["spawn"]]:
                for k, n in g.items():
                    out[k] = out.get(k, 0) + n
        return out or {next(iter(self.foes)): 1}

    # --- 싸움 ---

    def clash(self, army, wound, foes, core=None, armor=0, skill=None):
        """DT 초 싸운다. 남은 건물 체력을 돌려준다."""
        skill, crowd = self.skill if skill is None else skill, sum(army.values())
        if not crowd:
            return core
        left, shots = 1.0, {k: n * DT / self.kinds[k]["gap"] * skill * .85 for k, n in army.items()}
        for key in sorted(foes, key=lambda k: -self.foes[k]["hit"] / self.foes[k]["gap"] / self.pool(self.foes[k])):
            f = self.foes[key]
            pool, count = self.pool(f), math.ceil(foes[key] / self.pool(f))
            power = 0
            for k, n in shots.items():
                blow = self.hit(k, f)
                if blow:
                    reach = 1 if self.kinds[k]["far"] else min(1, 5 * count / max(1, army[k]))
                    burn = 1 + .6 * min(1, (count - 1) / 4) if self.kinds[k]["wide"] and not f["far"] else 1
                    power += n * reach * burn * (pool / math.ceil(pool / blow))
            if power * left < foes[key]:
                foes[key] -= power * left
                self.earn(key, count - math.ceil(foes[key] / pool))
                left = 0 if power else left
                if power:
                    break
                continue
            left -= foes[key] / power
            self.earn(key, count)
            del foes[key]
        if left and core is not None:
            stone = {"armor": armor, "flyer": False, "size": 2}
            core -= sum(n * left * self.hit(k, stone) for k, n in shots.items())
        near = any(self.kinds[k]["far"] for k in army)
        mass = {k: n * (1 if self.kinds[k]["far"] or not near else 2) * (1.5 if k in self.plan.heroes else 1) for k, n in army.items()}
        whole, slots = sum(mass.values()), 7 * math.sqrt(crowd)
        for key, pool in foes.items():
            f = self.foes[key]
            count = math.ceil(pool / self.pool(f))
            if not f["far"]:
                count = min(count, max(0, slots) / (f["size"] or 1))
                slots -= count * (f["size"] or 1)
            blows = DT / f["gap"] * count * .85 * (1.6 if f["wide"] else 1)
            for k, m in mass.items():
                wound[k] = wound.get(k, 0) + blows * m / whole * self.hurt(f, k)
        for k in list(army):
            while army[k] and wound.get(k, 0) > self.bears(army, k):
                army[k] -= 1
                wound[k] = max(0, wound[k] - self.body(k))
            if not army[k]:
                del army[k]
                wound.pop(k, None)
        return core

    def bears(self, army, k):
        """이만큼 다치면 한 기가 쓰러진다. 많을수록 나눠 맞는다."""
        return self.body(k) * (.6 + .12 * army[k])

    def earn(self, key, n):
        if self.quiet:
            return
        self.score += n * self.foes[key]["score"]
        self.kills[key] = self.kills.get(key, 0) + n
        for i, f in enumerate(self.d["feats"]):
            if f["foe"] == key and i not in self.paid and self.kills[key] / self.p >= f["kills"]:
                self.paid.add(i)
                self.reward(f["reward"])
    quiet = False

    def sore(self, army, wound, part):
        """가장 먼저 쓰러질 한 기가 이만큼 다쳤는가."""
        return any(wound.get(k, 0) > part * self.bears(army, k) for k in army)

    def cure(self, army, wound, ore):
        """건물에서 치료 유닛을 뽑아 부대 전체를 고친다. 쓴 돈."""
        h = self.plan.healer
        if h and "healer" in self.buys and ore >= h["price"] * self.p and self.t >= self.mend and self.sore(army, wound, .5):
            self.mend = self.t + h["seconds"] + CYCLE + .8 / self.skill
            wound.clear()
            self.heals += not self.quiet
            return h["price"] * self.p
        return 0

    def strength(self, army, near):
        return sum(n * self.worth(k, near) for k, n in army.items())

    # --- 돈 쓰기 ---

    def all(self, k):
        return self.home.get(k, 0) + self.field.get(k, 0)

    def gain(self, what):
        """주사위 하나를 굴린다."""
        for _ in range(200):                                     # 팀에 하나뿐인 것을 이미 가졌으면 다시 굴린다
            roll = self.rng.randrange(128)
            got = next(w for w, lo, hi in self.plan.pools[what] if lo <= roll <= hi)
            if not self.plan.once(what, got) or not self.all(item(got)[0]):
                break
        got, n = item(got)
        if got == "ticket":
            self.tickets += n
        elif got == "rare":
            self.rare += n
        elif got != "none":
            self.home[got] = self.home.get(got, 0) + n

    def offers(self, near):
        """지금 살 수 있는 것들 [(값어치, 값, 하는 일, 이름)]."""
        plan, d, p = self.plan, self.d, self.p
        army = {k: self.all(k) for k in {*self.home, *self.field}}
        value = {k: self.worth(k, near) for k in self.kinds}
        whole, out = max(.01, sum(n * value[k] for k, n in army.items())), []
        fair = sorted(value.values())

        def worth(pool, what, n):
            if what in ("ticket", "rare"):
                return n * fair[0 if what == "ticket" else len(fair) // 2]
            return 0 if plan.once(pool, what) and army.get(what) else n * value.get(what, 0)
        mean = lambda pool: sum((hi - lo + 1) / 128 * worth(pool, *item(w)) for w, lo, hi in plan.pools[pool])
        at_home, limit = self.at == "home", d["hero_limit"] * p or 10 ** 6
        heroes = sum(army.get(k, 0) for k in plan.heroes)
        if "train" in self.buys and plan.train:
            used = sum(n * self.kinds[k]["supply"] / 2 for k, n in army.items())
            for k in plan.train["units"]:
                if used + self.kinds[k]["supply"] / 2 <= plan.room_for() * p and self.queue >= 1:
                    def train(k=k):
                        self.queue, self.bought = self.queue - 1, self.bought + 1
                        self.home[k] = self.home.get(k, 0) + (2 if self.kinds[k]["id"] in (37, 47) else 1)
                    out.append((2 * value[k] / whole, self.kinds[k]["price"], train, k))
        if "draw" in self.buys and plan.draw and at_home and plan.draw["price"]:
            def draw():
                self.bought += 1
                self.gain("draw")
            out.append((2 * mean("draw") / whole, plan.draw["price"], draw, "뽑기"))
        if "merge" in self.buys and plan.merge and plan.merge["sums"] and at_home and sum(army.values()) > 2 + p:
            have, best = [k for k in self.home if self.kinds[k]["stars"]], None
            pairs = [(a, b) for i, a in enumerate(have) for b in have[i:] if a != b or self.home[a] > 1]
            for a, b in pairs:                                   # 별이 달라도 아무나 둘. 가장 남는 짝을 찾는다
                pool = f"sum{self.kinds[a]['stars'] + self.kinds[b]['stars']}"
                better = mean(pool) - value[a] - value[b]
                if best is None or better > best[0]:
                    best = better, a, b, pool
            if best and best[0] > 0:
                def pour(best=best):
                    for k in best[1:3]:
                        self.home[k] -= 1
                        if not self.home[k]:
                            del self.home[k]
                    self.made += 1
                    self.gain(best[3])
                out.append((2 * best[0] / whole, max(1, plan.merge["price"]), pour, "합치기"))
        if "merge" in self.buys and plan.merge and at_home:
            for i, r in enumerate(plan.merge["rules"], 1):
                parts = dict(r.get("of") or {})
                if not parts:
                    same = sorted((k for k in self.home if self.kinds[k]["stars"] == r["stars"] and k not in plan.heroes), key=value.get)
                    for k in same:
                        take = min(self.home[k], r["count"] - sum(parts.values()))
                        parts.update({k: take} if take else {})
                    if sum(parts.values()) < r["count"]:
                        continue
                if any(self.home.get(k, 0) < n for k, n in parts.items()):
                    continue
                better = mean(f"merge{i}") - sum(value[k] * n for k, n in parts.items())
                if better > 0 and sum(army.values()) > sum(parts.values()) + (p if whole else 0):
                    def fuse(parts=parts, i=i):
                        for k, n in parts.items():
                            self.home[k] -= n
                            if not self.home[k]:
                                del self.home[k]
                        self.made += 1
                        self.gain(f"merge{i}")
                    out.append((2 * better / whole, max(1, plan.merge["price"]), fuse, "합치기"))
        if "hero" in self.buys and at_home:
            for h in d["heroes"]:
                if h["by"] == "ore" and self.home.get(h["from"]) and (heroes < limit or h["from"] in plan.heroes):
                    out.append((2 * (value[h["unit"]] - value[h["from"]]) / whole, h["price"], lambda h=h: self.rise(h), h["unit"]))
        up = d["upgrade"]
        for name, table, i in (("power", self.power, 0), ("armor", self.armor, 1)):
            first, step = up["armor"] or (up["first"], up["step"]) if name == "armor" else (up["first"], up["step"])
            for line in {self.lines[k][i] for k in army} if name in self.buys else ():
                if line > 15 or table.get(line, 0) >= up["max"]:
                    continue
                better = 0
                for k, n in army.items():
                    if self.lines[k][i] != line:
                        continue
                    change = sum(c * (self.hit(k, self.foes[f], 1) / max(.5, self.hit(k, self.foes[f])) - 1 if name == "power" else 1 - self.hurt(self.foes[f], k, 1) / max(.5, self.hurt(self.foes[f], k)))
                                 for f, c in near.items()) / sum(near.values())
                    better += n * value[k] / whole * change

                def study(table=table, line=line):
                    table[line] = table.get(line, 0) + 1
                out.append((better, (first + step * table.get(line, 0)) * p or 1, study, name))
        return out

    def rise(self, h):
        self.home[h["from"]] -= 1
        if not self.home[h["from"]]:
            del self.home[h["from"]]
        self.home[h["unit"]] = self.home.get(h["unit"], 0) + 1
        self.made += 1

    def shop(self):
        d, plan, p = self.d, self.plan, self.p
        slow = max([self.kinds[k]["seconds"] for k in (plan.train or {}).get("units", [])] or [1])
        self.queue = min(self.queue + DT * p / slow, 2 * p)
        if self.at == "home" and self.home and "hero" in self.buys:
            for h in d["heroes"]:
                if h["by"] == "goal" and set(h["after"]) <= set(self.broken):
                    limit = d["hero_limit"] * p or 10 ** 6
                    while self.home.get(h["from"]) and sum(self.all(k) for k in plan.heroes) < limit:
                        self.rise(h)
        if self.tickets and self.t % 2 < DT:
            self.tickets -= 1
            self.gain("draw")
        elif self.rare and self.t % 2 < DT:
            self.rare -= 1
            self.gain("rare")
        if self.t % 1 >= DT:
            return
        near = self.next_foes()
        rows = [o for o in self.offers(near) if o[0] > 0]
        army = sum(self.home.values()) + sum(self.field.values())
        bodies = [o for o in rows if o[3] in self.kinds or o[3] == "뽑기"]
        if army < p and bodies:                                  # 혼자 남았으면 머릿수부터
            rows = bodies
        if not rows:
            return
        _g, price, do, _n = max(rows, key=lambda o: o[0] / o[1])
        spare = plan.healer["price"] * p * 2 if plan.healer and "healer" in self.buys and self.at != "home" else 0
        if self.ore - spare >= price:
            self.ore -= price
            do()

    def change(self):
        for points, ore in self.d["exchange"]:
            if self.score / self.p >= points:
                self.score, self.ore = self.score - points * self.p, self.ore + ore * self.rate * self.p

    # --- 흐름 ---

    def site(self, key):
        return self.plan.sites[self.plan.order[key] - 1]

    def live(self, s, w, soon=False):
        return s["id"] not in self.broken and w["how"] == "march" and (soon or self.t >= w["first"]) and (not w["after"] or w["after"] in self.broken)

    def target(self):
        if self.boss:
            return self.boss
        shut = set()
        for r in self.d["rooms"]:
            if r["from"] in shut or set(r["lock"]) - set(self.broken):
                shut.add(r["id"])
        last = self.d["end"]["boss"]["after"] if self.d["end"]["win"] == "boss" else None
        rows = [s for s in self.plan.sites if s["need"] and s["id"] not in self.broken and s["room"] not in shut]
        return min(rows, key=lambda s: s["id"] == last)["id"] if rows else None

    def send(self, source, group):
        """적 무리가 본진으로 간다. 가는 길에 우리가 있으면 거기서 만난다."""
        where, far = "home", self.far[source]
        front = self.goal if self.walk else self.at
        if front not in ("home", None) and self.field:
            gap = self.far[source, front] if source != front else 0
            if gap + self.far[front] < far + 12 or gap < 14:
                where, far = front, gap
        self.coming.append((self.t + far / 3, where, group))

    def put(self, where, group, times=1):
        for k, n in group.items():
            self.here[where][k] = self.here[where].get(k, 0) + n * times * self.pool(self.foes[k])

    def step(self):
        self.t += DT
        for s in self.plan.sites:
            for i, w in enumerate(s["spawn"]):
                inside = w["how"] == "inside" and s["id"] not in self.broken and self.field and not self.walk and self.at in self.here and self.at != "home" \
                    and self.site(self.at)["room"] == s["room"] and (not w["after"] or w["after"] in self.broken) \
                    and sum(v / self.pool(self.foes[k]) for k, v in self.here[self.at].items()) <= self.plan.many(w["limit"], self.p)
                if (inside or self.live(s, w)) and self.t >= self.clock.get((s["id"], i), 0):
                    self.clock[s["id"], i] = self.t + w["every"]
                    self.put(self.at, self.more(w["foes"])) if inside else self.send(s["id"], self.more(w["foes"]))
        b = self.d["end"]["boss"]
        if self.boss and b["spawn"] and self.t >= self.clock.get("boss", 0):
            self.clock["boss"] = self.t + b["spawn"]["every"]
            self.send(self.boss, self.more(b["spawn"]["foes"]))
        for w in [w for w in self.waves if w[0] <= self.t]:
            self.waves.remove(w)
            if w[3] or self.at == w[1] and self.field and not self.walk:
                self.put(w[1], w[2])
            else:
                self.send(w[1], w[2])
        for c in [c for c in self.coming if c[0] <= self.t]:
            self.coming.remove(c)
            if c[1] == "home" or c[1] == (self.goal if self.walk else self.at) and self.field:
                self.put(c[1], c[2])
            else:
                self.coming.append((self.t + self.far[c[1]] / 3, "home", c[2]))
        while self.raids and self.raids[0][0] <= self.t:
            self.put("home", self.more(self.raids.pop(0)[1]))
        self.shop()
        self.at_home()
        self.lead()
        prices = [self.kinds[k]["price"] for k in (self.plan.train or {}).get("units", [])] + ([self.plan.draw["price"]] if self.plan.draw and self.plan.draw["price"] else [])
        if not self.home and not self.field and not self.tickets and not self.rare and (not prices or self.ore < min(prices) * self.p):
            if self.lives:
                self.lives -= 1
                start = self.d["start"]
                one = start["picks"][0] if start["how"] == "pick" else {}
                self.home = {k: n * self.p for k, n in (start["give"] or ({one["unit"]: one.get("count", 1)} if one else {})).items()}
                self.tickets = self.p if start["how"] == "draw" else 0
                return
            self.result, self.why = "패", f"{len(self.broken)}채 부수고 모두 쓰러짐"
        elif self.t >= self.limit:
            self.result, self.why = "패", f"{len(self.broken)}채 부수고 시간이 다 됨"

    def at_home(self):
        foes, heal = self.here["home"], self.d["heal"]["home"]
        if foes and self.home:
            self.clash(self.home, self.resting, foes)
        if heal:
            keep = .3 ** (DT / CYCLE) if foes else 0
            for k in self.resting:
                self.resting[k] *= keep
        else:
            self.ore -= self.cure(self.home, self.resting, self.ore)
        if self.home and (not foes or self.at == "home"):
            self.change()

    @property
    def resting(self):
        return self.__dict__.setdefault("_rest", {})

    def lead(self):
        """부대를 움직이는 사람 몫."""
        army = self.field
        if self.walk:
            if self.goal != "home" and self.here[self.goal] and army:
                self.clash(army, self.wound, self.here[self.goal])
                self.ore -= self.cure(army, self.wound, self.ore)
                if self.when != "always" and army and self.sore(army, self.wound, .62):
                    self.retreat(self.goal)
                return
            self.walk = max(0, self.walk - DT)
            if self.walk:
                return
            self.at = self.goal
            if self.at == "home":
                for k, n in army.items():
                    self.home[k] = self.home.get(k, 0) + n
                    self.resting[k] = self.resting.get(k, 0) + self.wound.get(k, 0)
                self.field, self.wound = {}, {}
            return
        if self.at == "home":
            target = self.target()
            if not target and not self.waves and not self.boss and self.home:
                self.result = "승"
            if self.here["home"] and self.when != "always" or not target or not self.home or self.t % 4 >= DT:
                return
            if self.when != "always" and self.score / self.p >= self.d["exchange"][0][0]:
                return                                           # 가진 점수를 다 바꾸고 나선다
            self.idle += 4
            if self.when == "always" or self.brave(target):
                self.idle = 0
                self.field, self.home, self.wound = self.home, {}, dict(self.resting)
                self.resting.clear()
                self.trip = len(self.cleared)
                self.go(target)
            return
        key, foes = self.at, self.here[self.at]
        if not army:
            back = {k: math.ceil(v / self.pool(self.foes[k])) for k, v in foes.items() if self.foes[k]["body"] == 1 and not self.is_boss(k)}
            for k in back:
                del foes[k]
            self.coming += [(self.t + self.far[key] / 3, "home", back)] if back else []
            self.at = "home"
            return
        self.ore -= self.cure(army, self.wound, self.ore)
        if self.when != "always" and self.sore(army, self.wound, .62) and (not self.plan.healer or self.ore < self.plan.healer["price"] * self.p or "healer" not in self.buys):
            self.retreat(key)
            return
        if foes:
            self.clash(army, self.wound, foes)
            return
        if self.when != "always" and self.flush():
            self.go("home")
            return
        if self.mobs[key]:
            if self.when != "always" and (self.sore(army, self.wound, .48) or not self.brave(key)):
                self.go("home")
            else:
                self.put(key, self.mobs[key].pop(0)[2])
                self.cleared.append((f"{key} 앞 떼", self.t))
            return
        if key not in self.broken:
            if self.when != "always" and self.farm(key):
                return
            self.core[key] = self.clash(army, self.wound, foes, self.core[key], self.site(key)["armor"])
            if self.core[key] <= 0:
                self.smash(key)
            return
        if any(w[1] == key for w in self.waves):
            return
        if self.boss == key:
            self.result = "승"
            return
        target = self.target()
        if not target:
            self.result = "승"
            return
        if self.when != "always" and (self.sore(army, self.wound, .48) or sum(self.home.values()) > .4 * sum(army.values()) or not self.brave(target)):
            self.go("home")
        else:
            self.go(target)

    def farm(self, key):
        """이 건물이 부서지면 돈줄이 끊기고 다음이 벅차면, 살려 두고 더 번다."""
        s = self.site(key)
        if not any(w["how"] == "inside" for w in s["spawn"]) or any(self.live(o, w) for o in self.plan.sites if o is not s for w in o["spawn"]):
            return False
        self.broken[key] = 0
        after = self.target()
        ready = not after or self.outlook(after) >= .85
        del self.broken[key]
        return not ready

    def retreat(self, key):
        """싸움을 끊고 돌아간다. 쫓아오는 적은 본진에서 잡는다. 못 움직이는 것은 남는다."""
        foes = self.here[key]
        chase = {k: math.ceil(v / self.pool(self.foes[k])) for k, v in foes.items() if self.foes[k]["body"] == 1 and not self.is_boss(k)}
        for k in chase:
            del foes[k]
        if chase:
            self.coming.append((self.t + self.far[key] / 3, "home", chase))
        self.go("home")

    def is_boss(self, k):
        return bool(self.plan.boss) and k == self.plan.boss["foe"]

    def flush(self):
        """돌아가 바꿀 만큼 점수가 모였는가. 나온 김에 한 무리는 잡고 간다."""
        (points, ore), up = self.d["exchange"][0], self.d["upgrade"]
        level, prices = min(self.power.values(), default=0), [self.kinds[k]["price"] for k in (self.plan.train or {}).get("units", [])] + ([self.plan.draw["price"]] if self.plan.draw else [])
        unit = max(prices or [0])
        enough = max(6 * (up["first"] + up["step"] * level), unit / 3) if level < 30 else max(6 * (up["first"] + up["step"] * level), 2.5 * unit)
        busy = len(self.cleared) > self.trip or not self.mobs[self.at]
        return busy and self.score / self.p >= points and self.score / self.p * ore / points * self.rate > enough

    def brave(self, target):
        if self.when == "late" and self.t < 600 + 420 * len(self.broken) / 3:
            return False
        near = self.d["heal"]["home"] and self.far[target] < 60          # 가까우면 다쳐도 돌아와 공짜로 낫는다
        need = (.5 if near else .7) - (.1 * self.idle // 30 * .5 if self.at == "home" else 0)      # 오래 기다려도 나아질 것이 없으면 부딪쳐 본다
        return self.idle > 150 or self.outlook(target) >= max(.2, need)

    def go(self, where):
        spot = self.goal if self.walk else self.at               # 가던 길에 돌아서면 가던 곳에서부터 잰다
        length = self.far[spot if where == "home" else where] if "home" in (where, spot) else self.far[spot, where]
        speed = min(self.kinds[k]["speed"] for k in self.field)
        self.goal, self.walk = where, max(1, length / speed)
        if where != "home":
            self.coming = [(t, where, g) for t, _w, g in self.coming]

    def outlook(self, key):
        """지금 가면 얼마나 남을지 머릿속으로 싸워 본다. 다음 한 무리나, 건물과 쏟아지는 적까지."""
        army = dict(self.field if self.field else self.home)
        keep, self.quiet, ore, s = (self.t, self.mend, self.heals), True, self.ore, self.site(key)
        wound, start, near = {}, self.t, self.next_foes()
        before, foes = self.strength(army, near), dict(self.here[key])

        def lay(group, times):
            for k, n in group.items():
                foes[k] = foes.get(k, 0) + n * times * self.pool(self.foes[k])
        flows = [w for o in self.plan.sites for w in o["spawn"] if self.live(o, w, True)] + [w for w in s["spawn"] if w["how"] == "inside" and key not in self.broken]
        for w in flows:
            lay(self.more(w["foes"]), 1)
        guess, crowd = self.skill * self.sure, self.mobs[key]
        won = False
        if not crowd and key not in self.broken and any(w["how"] == "inside" for w in s["spawn"]):      # 부수지는 못해도 버티며 벌 수는 있는가
            stand, hurt_, pile = dict(army), {}, dict(foes)
            while stand and self.t < start + 40:
                self.t += DT
                for w in flows:
                    if (self.t - start) % w["every"] < DT:
                        for k, n in self.more(w["foes"]).items():
                            pile[k] = pile.get(k, 0) + n * self.pool(self.foes[k])
                self.clash(stand, hurt_, pile, skill=guess)
            self.t = start
            size = sum(v / self.pool(self.foes[k]) for k, v in pile.items())
            if self.strength(stand, near) >= .8 * before and size <= self.plan.many(12, self.p):
                self.quiet, (self.t, self.mend, self.heals) = False, keep
                return .75
        if crowd:
            lay(crowd[0][2], 1)
            while army and foes and self.t < start + 60:
                self.t += DT
                self.clash(army, wound, foes, skill=guess)
                ore -= self.cure(army, wound, ore)
            won = not foes
        else:
            core, waves = (None if key in self.broken else self.core[key]), [(b * s["gap"], self.more(g), 1) for b, g in enumerate(s["burst"])]
            b = self.d["end"]["boss"]
            if self.d["end"]["win"] == "boss" and b["after"] == key and key not in self.broken:
                waves.append((len(waves) * s["gap"], {b["foe"]: b["count"]}, 1))
            fell = None
            if core is None:
                waves = []
                fell = start
            while army and self.t < start + 240:
                self.t += DT
                for w in flows:
                    if (self.t - start) % w["every"] < DT and (w not in s["spawn"] or fell is None):
                        lay(self.more(w["foes"]), 1)
                core = self.clash(army, wound, foes, core, s["armor"], guess)
                if core is not None and core <= 0:
                    fell, core = self.t, None
                while fell is not None and waves and self.t >= fell + waves[0][0]:
                    lay(waves[0][1], waves.pop(0)[2])
                if fell is not None and not waves and (not foes or self.t > fell + 60 and not self.boss):
                    won = True
                    break
                ore -= self.cure(army, wound, ore)
        self.quiet, (self.t, self.mend, self.heals) = False, keep
        return self.strength(army, near) / max(.01, before) if won else 0

    def smash(self, key):
        s = self.site(key)
        self.broken[key] = self.t
        self.reward(s["reward"])
        self.waves += [(self.t + b * s["gap"], key, self.more(g), False) for b, g in enumerate(s["burst"])]
        b = self.d["end"]["boss"]
        if self.d["end"]["win"] == "boss" and b["after"] == key:
            self.boss = key
            self.waves.append((self.t + len(s["burst"]) * s["gap"], key, {b["foe"]: b["count"]}, True))

    def reward(self, r):
        r = r or {}
        self.score += r.get("score", 0) * self.p
        self.ore += r.get("ore", 0) * self.p
        self.tickets += r.get("tickets", 0) * self.p
        self.rare += r.get("rare", 0) * self.p
        for k, n in (r.get("units") or {}).items():
            self.home[k] = self.home.get(k, 0) + n * self.p

    def run(self):
        while not self.result:
            self.step()
        return self


def play(plan, far, players, style="제대로", skill=.8, tries=5, level=None, pick=0):
    games = [War(plan, far, players, style, skill, seed, level=level, pick=pick).run() for seed in range(tries)]
    won, mean = [g for g in games if g.result == "승"], lambda v: sum(v) / max(1, len(v))
    why = max((g.why for g in games if g.why), key=[g.why for g in games].count, default="")
    who = f"{players}인 {style}" + (f" ({level})" if level else "") + (f" [{plan.ours[plan.d['start']['picks'][pick]['unit']]['name']}]" if plan.d["start"]["how"] == "pick" else "")
    text = (f"{who}  솜씨 {skill:.2f}  이김 {len(won)}/{tries}  {mean([g.t for g in games]) / 60:.0f}분  산 유닛 {mean([g.bought for g in games]) / players:.0f}  영웅·합치기 {mean([g.made for g in games]) / players:.0f}  "
            f"공업 {mean([max(g.power.values(), default=0) for g in games]):.0f} 방업 {mean([max(g.armor.values(), default=0) for g in games]):.0f}  치료 {mean([g.heals for g in games]):.0f}  {why}")
    return len(won) / tries, mean([g.t for g in won or games]) / 60, text, games


def stalls(games):
    """이긴 판에서 가장 오래 제자리였던 곳."""
    rows = []
    for g in (g for g in games if g.result == "승"):
        steps = sorted([(0, "시작"), *((t, k) for k, t in g.broken.items()), *((t, k) for k, t in g.cleared), (g.t, "끝")])
        rows.append(max(((b[0] - a[0]) / 60, a[1], b[1]) for a, b in zip(steps, steps[1:])))
    return sorted(rows)[len(rows) // 2] if rows else None


def gate(plan, far, tries=5):
    """고른 난이도와 길이에 맞는지 혼자, 절반, 가득 찬 인원에서 모두 본다. 못 노는 것만 거절하고 나머지는 알린다. 줄들을 돌려준다."""
    d, lines = plan.d, []
    skill, least, fails = rules.LEVELS[d["difficulty"]["level"]]
    low, high = d["difficulty"]["minutes"]

    def test(style="제대로", players=None, skill_=None, **more):
        rate, minutes, text, games = play(plan, far, players or plan.half, style, skill_ or skill, tries, **more)
        lines.append(text)
        return rate, minutes, games

    def need(ok, why):
        if not ok:
            raise RecipeError(why + "\n" + "\n".join(lines))
    picks = range(len(d["start"]["picks"])) if d["start"]["how"] == "pick" else (0,)
    took = {}
    for people in sorted({1, plan.half, d["players"]}):
        spent = []
        for i in picks:
            rate, minutes, games = test(players=people, pick=i)
            need(rate >= least, f"고른 난이도({d['difficulty']['level']})에서 {people}명이 끝까지 깨지 못합니다. 막힌 곳의 적(burst, laid, spawn)을 줄이거나, 여럿일 때만 막히면 grow 를, 혼자일 때만 막히면 설계의 수를 낮추고 grow 를 올리세요.")
            spent.append(minutes)
            slow = stalls(games)
            if slow and slow[0] > STALL:
                lines.append(f"  알림: {slow[1]} 다음 {slow[2]} 까지 {slow[0]:.0f}분 걸립니다. 그 앞에서 벌이가 모자라거나 그곳이 벅찹니다.")
        took[people] = sum(spent) / len(spent)
        need(low <= took[people], f"{people}명이면 너무 빨리 끝납니다({took[people]:.0f}분, {low:.0f}분 넘게). 뒤쪽 적을 세게 하거나 여럿일 때만 그러면 grow 를 올리세요.")
        need(took[people] <= high, f"{people}명이면 너무 오래 걸립니다({took[people]:.0f}분, {high:.0f}분 안으로). 뒤쪽 보상을 늘리거나 적의 수를 줄이세요.")
        if len(spent) > 1 and max(spent) > 1.6 * min(spent):
            lines.append("  알림: 무엇을 고르느냐에 따라 걸리는 시간이 많이 다릅니다.")
    need(d["players"] == 1 or took[1] >= .85 * took[d["players"]], f"혼자({took[1]:.0f}분)가 가득 찼을 때({took[d['players']]:.0f}분)보다 쉽습니다. grow 를 낮추거나 설계의 수를 올리세요.")
    if fails:
        for people in sorted({1, plan.half, d["players"]}):
            need(test(players=people, skill_=fails)[0] <= .6, f"'{d['difficulty']['level']}' 치고 쉽습니다. {people}명이 솜씨 {fails} 로도 이깁니다.")
    for r in (plan.levels or {}).get("rows", []):
        if r["name"] != plan.levels["usual"]:
            need(test(level=r["name"])[0] >= .4, f"난이도 고르기의 '{r['name']}' 은 깨지 못합니다. options.levels 의 percent 를 올리거나 laid 를 줄이세요.")
    asked = ["무조건 돌격", "업글 없이", "업글만"] + (["영웅 없이"] if d["heroes"] else []) + (["합치기 없이"] if plan.merge else [])
    easy = [s for s in asked if test(s)[0] > .4]
    if easy:
        lines.append(f"  알림: {', '.join(easy)} 도 이깁니다. 그것이 뜻한 것이 아니면 고를 까닭이 줄어듭니다.")
    return lines


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--design", required=True)
    a.add_argument("--piece")
    a.add_argument("--players")
    a.add_argument("--only", default="제대로")
    a.add_argument("--skill", type=float, default=.8)
    a.add_argument("--tries", type=int, default=3)
    a.add_argument("--log", action="store_true")
    args = a.parse_args()
    import tempfile

    import plan as planner
    import recipe
    p = planner.Plan(args.design, args.piece)
    with tempfile.TemporaryDirectory() as temp:
        far = recipe.ground(p, temp + "/m.scx")[0]
    for n in map(int, (args.players or str(p.half)).split(",")):
        for style in args.only.split(","):
            for i in range(len(p.d["start"]["picks"])) if p.d["start"]["how"] == "pick" else (0,):
                _r, _m, text, games = play(p, far, n, style, args.skill, args.tries, pick=i)
                print(text)
                if args.log:
                    print("  " + ", ".join(f"{k} {t / 60:.0f}분" for k, t in games[0].broken.items()), stalls(games))


if __name__ == "__main__":
    main()
