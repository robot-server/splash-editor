"""난이도 모의: python3 balance.py --design 설계.json [--tries 8] [--players 1,4] [--only 이름,이름] [--log]

설계를 여러 운영 방식으로 끝까지 놀아 본다. 무리의 체력과 수로 셈하고, 컨트롤은 솜씨 하나로 어림한다.
그래서 숫자는 방식끼리 견주는 데 쓰고, 게임에서의 체감은 따로 확인해야 한다. 거리는 recipe.py --check 가 재는
걷는 길이를 쓰고, 여기서 따로 돌릴 때는 방을 잇는 선의 길이로 어림한다.
"""
import argparse
import json
import math
import random

import recipe
import terrain

DT = .5
STYLES = {                       # 이름: (사는 것, 갈 때를 고르는 법)
    "섞어 하기": ("hero level armor elite healer", "ready"),
    "뽑기만": ("hero", "ready"),
    "업글만": ("level armor", "ready"),
    "무조건 돌격": ("hero level armor elite healer", "always"),
    "오래 모으기": ("hero level armor elite healer", "late"),
    "업글 없이": ("hero elite healer", "ready"),
    "치료 없이": ("hero level armor elite", "ready"),
    "영웅 없이": ("hero level armor healer", "ready"),
}
MINUTES = (15, 60)               # 혼자서 섞어 하기가 끝나는 시간의 범위
STALL = 5                        # 건물 하나를 부수고 다음 하나까지 가장 오래 걸려도 되는 분
BOUGHT = 30                      # 섞어 하기 한 판에 한 사람이 뽑는 수. 넘으면 키우는 유닛이 아니라 소모품이다
RUSH = (6, 3.3)                  # 잇달아 여섯 채가 이보다 짧은 분에 무너지면 안 된다. 한 채에 무리 두 번과 뒷정리로 40초는 든다


def rough(plan):
    """그리기 전에 쓰는 거리 어림."""
    d, rooms = plan.d, {r["id"]: r for r in plan.d["rooms"]}
    line = {b: (a, pts) for a, b, pts, _w in terrain.roads(d["rooms"])}

    def trail(room):
        return [] if room == "home" else trail(line[room][0]) + [room]

    def length(room):
        pts = line[room][1]
        return sum(math.dist(p, q) for p, q in zip(pts, pts[1:]))
    out, home = {}, d["home"]["heal"]
    for n in plan.nests:
        path = trail(n["room"])
        out[n["id"]] = sum(map(length, path)) + math.dist(terrain.middle(rooms[n["room"]]), n["at"]) + (0 if path else math.dist(home, terrain.middle(rooms["home"])))
    for n in plan.nests:
        for m in plan.nests:
            a, b = trail(n["room"]), trail(m["room"])
            apart = [r for r in a + b if (r in a) != (r in b)]
            out["gap", n["id"], m["id"]] = sum(map(length, apart)) + (math.dist(n["at"], m["at"]) if not apart else 6)
    return out


class Army:
    def __init__(self, n=0, e=0, wound=0.0, wound_e=0.0):
        self.n, self.e, self.wound, self.wound_e = n, e, wound, wound_e

    def copy(self):
        return Army(self.n, self.e, self.wound, self.wound_e)

    def size(self):
        return self.n + self.e


class War:
    def __init__(self, plan, far, players=1, style="섞어 하기", skill=.8, seed=0, limit=6000):
        d = plan.d
        self.plan, self.far, self.p, self.skill, self.limit, self.style = plan, far, players, skill, limit, style
        buys, self.when = STYLES[style]
        self.buys, self.rng, self.t = set(buys.split()), random.Random(seed), 0.0
        h = plan.hero
        self.h, self.eh = h, h["hp"] * d["elite"]["hp"]
        self.gap = plan.gun(h["id"])["ground_cooldown"] / recipe.FRAMES
        self.melee = plan.gun(h["id"])["ground_range"] < 64
        self.level = self.armor = self.bought = 0
        self.ore, self.score = d["start_ore"] * players, 0.0
        self.home, self.field, self.at = Army(h["start"] * players), Army(), "home"
        self.walk, self.goal, self.broken, self.queue, self.mend = 0, None, {}, 0.0, 0.0
        self.foes = {k: self.kind(f) for k, f in plan.foes.items()}
        self.here = {"home": {}, **{n["id"]: {} for n in plan.nests}}
        self.coming, self.waves, self.core = [], [], {n["id"]: n["hp"] for n in plan.nests}
        self.posts = {n["id"]: {} for n in plan.nests}
        for key, x, y in d["posts"]:
            self.add(self.posts[min(plan.nests, key=lambda n: math.dist(n["at"], (x, y)))["id"]], {key: 1})
        self.traps = {n["id"]: {} for n in plan.nests}
        for t in d["traps"]:
            self.add(self.traps[min(plan.nests, key=lambda n: math.dist(n["at"], t["at"]))["id"]], t["foes"], players)
        self.raids = [(r["seconds"], r["foes"]) for r in d["raids"]]
        self.timer = {}
        self.boss = self.result = None
        self.why, self.log, self.peak, self.heals, self.elites = "", [], 0, 0, 0
        self.income = []
        self.sure = self.rng.uniform(.9, 1.1)          # 스스로를 얼마나 크게 보는가

    # --- 값 ---

    def kind(self, f):
        plan = self.plan
        gun, big = plan.gun(f["id"]), plan.stats[str(f["id"])]
        return {**f, "gap": gun["ground_cooldown"] / recipe.FRAMES, "times": plan.times(f["id"], plan.hero["id"]),
                "mine": plan.times(plan.hero["id"], f["id"]), "melee": gun["ground_range"] < 64, "wide": 2 if big["size"] == 3 else 1,
                "splash": 1.6 if gun["splash_outer"] else 1}

    def add(self, where, group, times=1):
        for k, n in group.items():
            where[k] = where.get(k, 0) + n * times * (self.foes[k]["hp"] + (self.plan.boss.get("shield", 0) if k == self.plan.boss["foe"] else 0))

    def hit(self, elite, armor, mult, level=None):
        h, e = self.h, self.plan.d["elite"]
        more = (h["bonus"] * (self.level if level is None else level) + h["hit"]) * (e["hit"] if elite else 1)
        return max(.5, (more - armor) * mult) * (1 if elite else h.get("hits", 1))

    def hurt(self, f, extra, armor=None):
        mine = self.h["base_armor"] + recipe.START_LEVEL + (self.armor if armor is None else armor)
        return max(.5, (f["raw"] - (self.plan.d["elite"].get("armor", 0) + recipe.START_LEVEL + self.armor if extra else mine)) * f["times"]) * f["hits"]

    # --- 싸움 ---

    def clash(self, army, foes, core=None, armor=0, skill=None):
        """DT 초 싸운다. 남은 건물 체력을 돌려준다."""
        skill = self.skill if skill is None else skill
        left, crowd, plan = 1.0, army.size(), self.plan
        if not crowd:
            return core
        shots = DT / self.gap * skill * .85
        for k in sorted(foes, key=lambda k: -self.hurt(self.foes[k], False) / self.foes[k]["gap"] / self.foes[k]["hp"]):
            f, count = self.foes[k], math.ceil(foes[k] / self.foes[k]["hp"])
            reach = min(1, 5 * count * f["wide"] / army.n) if self.melee and army.n else 1

            def rate(elite):
                hit = self.hit(elite, f["armor"], f["mine"])
                return f["hp"] / math.ceil(f["hp"] / hit) if hit < f["hp"] else f["hp"]
            power = shots * (army.n * reach * rate(False) + army.e * rate(True))
            if k == plan.boss["foe"] and plan.boss.get("shield"):
                power = max(0, power - plan.boss["shield"] * DT / recipe.CYCLE)      # 보호막이 한 바퀴마다 다시 찬다
            if power * left < foes[k]:
                foes[k] -= power * left
                self.earn(k, count - math.ceil(foes[k] / f["hp"]))
                left = 0
                break
            left -= foes[k] / power
            self.earn(k, count)
            del foes[k]
        if left and core is not None:
            mult = recipe.MULTIPLY[plan.gun(self.h["id"])["ground_dmg_type"]][2]
            core -= shots * left * (army.n * self.hit(False, armor, mult) + army.e * self.hit(True, armor, mult))
        slots, share = 7 * math.sqrt(crowd), army.e * 1.5 / (army.n + army.e * 1.5)
        for k, pool in foes.items():
            f = self.foes[k]
            count = math.ceil(pool / f["hp"])
            if f["melee"]:
                count = min(count, max(0, slots) / f["wide"])
                slots -= count * f["wide"]
            blows = DT / f["gap"] * count * .85 * f["splash"]
            army.wound += blows * (1 - share) * self.hurt(f, False)
            army.wound_e += blows * share * self.hurt(f, True)
        self.bury(army)
        return core

    def bury(self, army):
        # 피해가 조금은 나뉘어 들어가므로, 부대가 클수록 첫 희생이 늦다
        hp = self.h["hp"]
        while army.n and army.wound > hp * (.6 + .12 * army.n):
            army.n, army.wound = army.n - 1, max(0, army.wound - hp)
        while army.e and army.wound_e > self.eh * (.7 + .12 * army.e):
            army.e, army.wound_e = army.e - 1, max(0, army.wound_e - self.eh)
        army.wound, army.wound_e = army.wound if army.n else 0, army.wound_e if army.e else 0

    def earn(self, key, count):
        if not self.quiet:
            self.score += count * self.foes[key]["score"]

    quiet = False

    def heal(self, army, ore):
        """부대가 많이 다쳤으면 치료 유닛을 뽑는다. 쓴 돈을 돌려준다."""
        healer = self.plan.d["healer"]
        cost = healer["price"] * self.p
        red = army.wound > .5 * self.h["hp"] * (.6 + .12 * army.n) or army.wound_e > .5 * self.eh * (.7 + .12 * army.e)
        if "healer" in self.buys and self.t >= self.mend and ore >= cost and red:
            self.mend = self.t + healer["seconds"] + recipe.CYCLE / 2 + .8 / self.skill
            army.wound = army.wound_e = 0
            if not self.quiet:
                self.heals += 1
            return cost
        return 0

    def outlook(self, key):
        """지금 가면 얼마나 남을지 머릿속으로 싸워 본다."""
        army, keep = self.field.copy(), (self.t, self.mend)
        if self.at == "home":
            army = self.home.copy()
        self.quiet, ore, before, nest = True, self.ore, army.n + army.e * self.plan.d["elite"]["hp"], self.nest(key)
        foes, core, start = {}, self.core[key], self.t
        for group in (self.posts[key], self.traps[key], self.here[key]):
            for k, v in group.items():
                foes[k] = foes.get(k, 0) + v
        flows = [n["stream"] for n in self.plan.nests if n.get("stream") and self.active(n, True)]
        for g in [c[2] for c in self.coming] + [s["foes"] for s in flows]:
            self.add(foes, g, self.p)
        waves, fell = [(b * nest.get("gap", 9), g) for b, g in enumerate(nest["bursts"])], None
        if key == self.plan.d["final"]:
            waves.append((len(waves) * nest.get("gap", 9), {self.plan.boss["foe"]: self.plan.boss.get("count", 1) / self.p}))
        foes = {k: v for k, v in foes.items() if v > 0}
        again = key in self.broken
        if again:
            fell, core, waves = start, None, []
        while army.size() and self.t < start + 240:
            self.t += DT
            for s in flows:
                if (self.t - start) % s["every"] < DT and (s is not nest.get("stream") or fell is None):
                    self.add(foes, s["foes"], self.p)
            core = self.clash(army, foes, core, nest["armor"], self.skill * self.sure)
            if core is not None and core <= 0:
                fell, core = self.t, None
            if fell is not None:
                while waves and self.t >= fell + waves[0][0]:
                    self.add(foes, waves.pop(0)[1], self.p)
                if not waves and (not foes or not again and self.t > fell + 60):
                    break
            ore -= self.heal(army, ore)
        won = fell is not None and not waves and not (again and foes)
        self.quiet, (self.t, self.mend) = False, keep
        return (army.n + army.e * self.plan.d["elite"]["hp"]) / max(1, before) if won else 0

    # --- 돈 ---

    def shop(self):
        d, h, p = self.plan.d, self.h, self.p
        self.queue = min(self.queue + DT * p / h["seconds"], 2 * p)
        n, e = self.home.n + self.field.n, self.home.e + self.field.e
        u, weight = d["upgrade"], d["elite"]["hp"] * d["elite"]["hit"]
        strength = n + e * math.sqrt(weight)
        near = [self.foes[k] for g in self.coming_groups() for k in g] or [self.foes[k] for k in list(self.foes)[:2]]
        soft = sum(1 - self.hurt(f, False, self.armor + 1) / self.hurt(f, False) for f in near) / len(near)
        sharp = sum(self.hit(False, f["armor"], f["mine"], self.level + 1) / self.hit(False, f["armor"], f["mine"]) - 1 for f in near) / len(near)
        prices = {"hero": h["price"], "level": (u["first"] + u["step"] * self.level) * p, "armor": (u["first"] + u["step"] * self.armor) * p,
                  "elite": d["elite"]["price"]}
        gains = {"hero": 2 * h.get("batch", 1) / max(1, strength), "level": sharp, "armor": soft, "elite": 2 * (math.sqrt(weight) - 1) / max(1, strength)}
        can = {k for k in prices if k in self.buys}
        if n >= h["cap"] * p:
            can.discard("hero")
        if self.style == "업글만" and n + e < h["start"] * p:
            can.add("hero")
        if self.at != "home" or self.home.n < 1:
            can.discard("elite")
        if n + e < 3 * p and "hero" in can:
            can = {"hero"}
        if not can:
            return
        best = max(can, key=lambda k: gains[k] / prices[k])
        # 나가 있을 때는 치료할 돈을 남긴다
        spare = self.ore - (d["healer"]["price"] * 3 * p if "healer" in self.buys and self.at != "home" else 0)
        if spare < prices[best] or best == "hero" and self.queue < 1:
            return
        self.ore -= prices[best]
        if best == "hero":
            self.queue -= 1
            self.home.n += h.get("batch", 1)
            self.bought += 1
        elif best == "elite":
            self.home.n, self.home.e, self.elites = self.home.n - 1, self.home.e + 1, self.elites + 1
        else:
            setattr(self, best, getattr(self, best) + 1)

    def coming_groups(self):
        target = self.target()
        return self.nest(target)["bursts"] if target else []

    def change(self):
        """환전 비콘에 올라간다. 작은 묶음부터 바꾼다."""
        for points, ore in self.plan.d["exchange"]:
            if self.score / self.p >= points:
                self.score, self.ore = self.score - points * self.p, self.ore + ore * self.p
                self.income.append((self.t, ore))

    # --- 흐름 ---

    def nest(self, key):
        return self.plan.nests[self.plan.order[key]]

    def active(self, nest, soon=False):
        s = nest["stream"]
        return nest["id"] not in self.broken and (soon or self.t >= s.get("first", 0)) and (not s.get("after") or s["after"] in self.broken)

    def target(self):
        """갈 수 있는 건물 가운데 설계 차례로 첫 번째."""
        if self.boss:                       # 물러났어도 보스가 살아 있으면 다시 간다
            return self.boss
        shut = set()
        for r in self.plan.d["rooms"]:
            if r.get("from") in shut or set(r.get("lock", [])) - set(self.broken):
                shut.add(r["id"])
        nests = sorted(self.plan.nests, key=lambda n: n["id"] == self.plan.d["final"])        # 더 얹은 건물은 목록 끝에 있다
        return next((n["id"] for n in nests if n["id"] not in self.broken and n["room"] not in shut), None)

    def send(self, source, group):
        """적 무리가 본진으로 간다. 가는 길에 우리 부대가 있으면 거기서 만난다."""
        where, far = "home", self.far[source]
        front = self.goal if self.walk else self.at
        if front != "home" and self.field.size():
            gap = self.far["gap", source, front]
            if gap + self.far[front] < far + 12 or gap < 14:
                where, far = front, gap
        self.coming.append((self.t + far / 3, where, group))

    def step(self):
        d, p = self.plan.d, self.p
        self.t += DT
        for i, n in enumerate(self.plan.nests):
            if n.get("stream") and self.active(n) and self.t >= self.timer.get(i, 0):
                self.timer[i] = self.t + n["stream"]["every"]
                self.send(n["id"], n["stream"]["foes"])
        if self.boss and self.plan.boss.get("stream") and self.t >= self.timer.get("boss", 0):
            self.timer["boss"] = self.t + self.plan.boss["stream"]["every"]
            self.send(d["final"], self.plan.boss["stream"]["foes"])
        for w in [w for w in self.waves if w[0] <= self.t]:
            self.waves.remove(w)
            if self.at == w[1] and not self.walk and self.field.size():
                self.add(self.here[w[1]], w[2], 1 if self.plan.boss["foe"] in w[2] else p)       # 보스는 몇 명이든 한 번만 나온다
            elif self.plan.boss["foe"] in w[2]:
                self.add(self.here[w[1]], w[2], 1)
            else:
                self.send(w[1], w[2])
        for c in [c for c in self.coming if c[0] <= self.t]:
            self.coming.remove(c)
            if c[1] == "home" or c[1] == (self.goal if self.walk else self.at) and self.field.size():
                self.add(self.here[c[1]], c[2], p)
            else:
                self.coming.append((self.t + self.far[c[1]] / 3, "home", c[2]))
        while self.raids and self.raids[0][0] <= self.t:
            self.add(self.here["home"], self.raids.pop(0)[1], p)
        self.shop()
        self.at_home()
        self.lead()
        everyone = self.home.size() + self.field.size()
        self.peak = max(self.peak, everyone)
        if everyone == 0 and self.ore < self.h["price"] * p:
            self.result, self.why = "패", f"{len(self.broken)}채 부수고 부대도 돈도 없음"
        elif self.t >= self.limit:
            self.result, self.why = "패", f"{len(self.broken)}채 부수고 시간이 다 됨"

    def at_home(self):
        foes, squad = self.here["home"], self.home
        if foes and squad.size():
            self.clash(squad, foes)
            keep = .3 ** (DT / recipe.CYCLE)               # 회복 자리: 한 바퀴에 대부분 낫는다
            squad.wound, squad.wound_e = squad.wound * keep, squad.wound_e * keep
        elif not foes:
            squad.wound = squad.wound_e = 0
        if squad.size() and (not foes or self.at == "home"):
            self.change()

    def lead(self):
        """부대를 움직이는 사람 몫."""
        army = self.field
        if self.walk:
            if self.goal != "home" and self.here[self.goal] and army.size():
                self.clash(army, self.here[self.goal])          # 가다가 만난 적부터 잡는다
                self.ore -= self.heal(army, self.ore)
                return
            self.walk = max(0, self.walk - DT)
            if self.walk:
                return
            self.at = self.goal
            if self.at == "home":
                self.home.n, self.home.e = self.home.n + army.n, self.home.e + army.e
                self.home.wound, self.home.wound_e = self.home.wound + army.wound, self.home.wound_e + army.wound_e
                self.field = Army()
            else:
                for k, v in self.traps[self.at].items():
                    self.here[self.at][k] = self.here[self.at].get(k, 0) + v
                self.traps[self.at] = {}
            return
        if self.at == "home":
            target = self.target()
            if self.here["home"] and self.when != "always" or not target or not self.home.size() or self.t % 4 >= DT:
                return
            if self.when == "always" or self.brave(target):
                self.field, self.home = self.home, Army()
                self.go(target, self.far[target])
            return
        key, foes = self.at, self.here[self.at]
        if not army.size():
            for k in [k for k in foes if k != self.plan.boss["foe"]]:            # 보스는 그 자리를 지킨다
                self.coming.append((self.t + self.far[key] / 3, "home", {k: math.ceil(foes.pop(k) / self.foes[k]["hp"]) / self.p}))
            self.at = "home"
            return
        for k, v in self.posts[key].items():
            foes[k] = foes.get(k, 0) + v
        self.posts[key] = {}
        self.ore -= self.heal(army, self.ore)
        if foes and self.when != "always" and army.n + army.e * 3 < .4 * self.left and self.ore < self.plan.d["healer"]["price"] * self.p:
            army.n = math.ceil(army.n * .7)          # 가망이 없으면 물러난다. 뒤에 처진 유닛은 잃는다
            self.coming.append((self.t + self.far[key] / 3, "home", {k: math.ceil(v / self.foes[k]["hp"]) / self.p for k, v in foes.items()
                                                                     if k not in {x[0] for x in self.plan.d["posts"]} and k != self.plan.boss["foe"]}))
            for k in self.coming[-1][2]:
                del foes[k]
            self.go("home", self.far[key])
            return
        if key not in self.broken:
            self.core[key] = self.clash(army, foes, self.core[key], self.nest(key)["armor"])
            if self.core[key] <= 0:
                self.smash(key)
            return
        if foes:
            self.clash(army, foes)
            return
        if self.boss and self.boss == key and not self.waves:
            self.result = "승"
            return
        if any(w[1] == key for w in self.waves):
            return
        target = self.target()
        rich = self.score / self.p >= 2 * self.h["price"] * self.plan.d["exchange"][0][0] / self.plan.d["exchange"][0][1]
        hurt = army.wound > .35 * army.n * self.h["hp"]
        if self.when != "always" and (rich or hurt or self.home.n > .4 * army.size()) or not target or self.when != "always" and not self.brave(target):
            self.go("home", self.far[key])
        else:
            self.go(target, self.far["gap", key, target])

    def brave(self, target):
        if self.when == "late" and self.t < 600 + 420 * len(self.broken) / 3:
            return False
        return self.outlook(target) >= .7

    def go(self, where, length):
        self.left, warp = self.field.n + self.field.e * 3, self.plan.d["warp"]
        if self.at == "home" and warp and warp["after"] in self.broken:
            length = min(length, 15 + (self.far["gap", warp["after"], where] if where != warp["after"] else 0))
        self.goal, self.walk = where, max(1, length / self.h["speed"])
        if where != "home":                     # 오던 적은 길에서 만난다
            self.coming = [(t, where, g) for t, _w, g in self.coming]

    def smash(self, key):
        n = self.nest(key)
        self.broken[key] = round(self.t)
        self.score += n["score"] * self.p
        self.log.append((key, round(self.t / 60, 1), self.field.n, self.field.e, self.level, self.armor, self.heals))
        gap = n.get("gap", 9)
        self.waves += [(self.t + b * gap, key, g) for b, g in enumerate(n["bursts"])]
        if key == self.plan.d["final"]:
            self.boss = key
            self.waves.append((self.t + len(n["bursts"]) * gap, key, {self.plan.boss["foe"]: self.plan.boss.get("count", 1)}))

    def run(self):
        while not self.result:
            self.step()
        return self


def play(plan, far, players, style, skill, tries):
    games = [War(plan, far, players, style, skill, seed).run() for seed in range(tries)]
    won = [g for g in games if g.result == "승"]
    mean = lambda v: sum(v) / max(1, len(v))
    why = max((g.why for g in games if g.why), key=[g.why for g in games].count, default="")
    text = (f"{players}인 {style:<7} 솜씨 {skill:.2f}  이김 {len(won)}/{tries}  {mean([g.t for g in games]) / 60:4.1f}분  많을 때 {mean([g.peak for g in games]) / players:.0f}기  "
            f"영웅 {mean([g.elites for g in games]) / players:.0f} 치료 {mean([g.heals for g in games]):.0f}번 공업 {mean([g.level for g in games]):.0f} 방업 {mean([g.armor for g in games]):.0f}  {why}")
    return len(won) / tries, mean([g.t for g in won or games]) / 60, text, games


def pace(plan, games):
    """이긴 판들에서 건물과 건물 사이 시간을 본다. (막힌 곳, 한꺼번에 무너진 곳) 을 글로 돌려준다."""
    won = [g for g in games if g.result == "승"]
    if not won:
        return []
    out, stalls, rushes = [], [], []
    for g in won:
        steps = [("시작", 0), *g.broken.items(), ("보스", g.t)]
        stalls.append(max(((b[1] - a[1]) / 60, a[0], b[0]) for a, b in zip(steps, steps[1:])))
        falls = list(g.broken.items())
        n = RUSH[0] - 1
        rushes.append(min(((falls[i + n][1] - falls[i][1]) / 60, i, [k for k, _t in falls[i:i + n + 1]]) for i in range(len(falls) - n)))
    slow, before, after = sorted(stalls)[len(won) // 2]
    if slow > STALL:
        what = "boss 의 hp·count·shield 를 낮추세요" if after == "보스" else (
            f"건물 {after} 의 bursts 나 그 앞을 지키는 posts·traps 를 줄이거나, 그 전 건물들의 score 를 올려 돈이 먼저 모이게 하세요")
        out.append(f"{before} 다음 {after} 까지 {slow:.1f}분 막힙니다({STALL}분 안으로). {what}.")
    bought = sorted(g.bought / g.p for g in won)[len(won) // 2]
    if bought > BOUGHT:
        out.append(f"한 사람이 {bought:.0f}번이나 새로 뽑습니다({BOUGHT}번 아래로). 한 기 한 기가 소모품이 됩니다. hero.price 와 hero.hp 를 함께 올리고 hero.cap 을 줄이세요.")
    fast, _i, names = sorted(rushes)[len(won) // 2]
    if fast < RUSH[1]:
        out.append(f"건물 {RUSH[0]}채({', '.join(names)})가 {fast:.1f}분 만에 무너집니다({RUSH[1]}분 넘게). "
                   f"이 건물들의 bursts 를 늘리거나 hp 를 올리고, 앞 건물의 score 를 줄이세요.")
    return out


def gate(plan, far, tries=5):
    """난이도가 범위 안인지 본다. 어긋나면 고칠 방향을 적어 거절한다."""
    want, lines, paces, full = plan.d["difficulty"], [], [], plan.d["players"]
    low, high = want.get("minutes", MINUTES)

    def test(style, players=1, skill=.8):
        rate, minutes, text, games = play(plan, far, players, style, skill, tries)
        lines.append(text)
        if style == "섞어 하기" and rate >= .6:
            found = pace(plan, games)
            # 진행 빠르기는 설계에 적힌 유닛으로 맞춘다. 유닛을 바꾼 판은 알려 주기만 한다
            if plan.switched:
                lines.extend("  알림: " + f for f in found)
            else:
                paces.extend(f"{players}인: {f}" for f in found)
        return rate, minutes

    def need(ok, why):
        if not ok:
            raise recipe.RecipeError(why + "\n" + "\n".join(lines))
    def advise(ok, why):
        """고를 것들의 값어치는 설계에 적힌 유닛으로 맞춘다. 유닛을 바꾼 판은 부대가 적어 크게 흔들리므로 알려 주기만 한다."""
        if plan.switched and not ok:
            lines.append("  알림: " + why)
        else:
            need(ok, why)
    rate, minutes = test("섞어 하기")
    need(rate >= .6, "혼자서 끝까지 깨지 못합니다. 쏟아지는 적(bursts)을 줄이거나, 앞쪽 건물의 score 와 stream 의 적을 늘려 돈이 더 들어오게 하세요.")
    need(low <= minutes, f"너무 빨리 끝납니다({minutes:.0f}분, {low}분 넘게). 건물을 늘리거나 뒤쪽 적의 hp·hit 을 올리세요.")
    need(minutes <= high, f"너무 오래 걸립니다({minutes:.0f}분, {high}분 안으로). 뒤쪽 건물의 score 를 올리거나 적의 hp 를 낮추세요.")
    if full > 1:
        need(test("섞어 하기", full)[0] >= .6, f"{full}명이 모이면 깨지 못합니다. 좁은 방에 적이 몰리는 건물의 bursts 를 줄이세요.")
    need(not paces, "진행이 고르지 않습니다. " + " ".join(paces))
    need(test("무조건 돌격")[0] <= .4, "생각 없이 밀기만 해도 이깁니다. 쏟아지는 적을 늘리거나 시작 미네랄을 줄이세요.")
    need(test("뽑기만")[0] <= .4, "업글도 영웅도 없이 뽑기만 해도 이깁니다. 뒤쪽 적의 hit·armor 를 올리거나 hero.cap 을 줄이세요.")
    need(test("업글만")[0] <= .4, "처음 부대에 업글만 해도 이깁니다. 쏟아지는 수를 늘리거나 업글 값(step)을 올리세요.")
    late, slow = test("오래 모으기")
    advise(late <= .6 or slow >= minutes * 1.25, "본진에서 오래 모으기만 하는 편이 낫습니다. 첫 건물의 stream 을 줄이거나 뒤쪽 건물의 score 를 올리세요.")
    for style, what, fix in (("업글 없이", "공·방업", "upgrade 값을 낮추거나 뒤쪽 적의 armor·hit 을 올리세요"),
                             ("치료 없이", "치료 유닛", "healer 값을 낮추거나 쏟아지는 적의 hit 을 올리세요"),
                             ("영웅 없이", "영웅", "elite 값을 낮추거나 hp·hit 배수를 올리거나 hero.cap 을 줄이세요")):
        without, spent = test(style)
        advise(without < rate or spent >= minutes * 1.04, f"{what} 없이도 똑같이 이깁니다. 고를 까닭이 없으니 {fix}.")
    return lines


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--design", required=True)
    p.add_argument("--tries", type=int, default=8)
    p.add_argument("--unit")
    p.add_argument("--players", default="1")
    p.add_argument("--only", help="운영 방식 이름을 쉼표로")
    p.add_argument("--skill", default="0.8")
    p.add_argument("--stats", help="unit-stats --json 결과 파일. 없으면 설치본에서 읽는다")
    p.add_argument("--log", action="store_true")
    a = p.parse_args()
    stats = json.load(open(a.stats, encoding="utf-8")) if a.stats else recipe.unit_table()
    plan = recipe.Plan(stats, a.design, a.unit)
    far = rough(plan)
    for players in map(int, a.players.split(",")):
        for style in (a.only.split(",") if a.only else STYLES):
            for skill in map(float, a.skill.split(",")):
                _rate, _minutes, text, games = play(plan, far, players, style, skill, a.tries)
                print(text, flush=True)
                if a.log:
                    print("   ", *games[0].log, sep="\n    ")


if __name__ == "__main__":
    main()
