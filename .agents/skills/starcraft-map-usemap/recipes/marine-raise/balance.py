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
PAIRED = {                       # 둘째 병종(options.second)이 있을 때 더 해 보는 것
    "두 병종 섞기": ("hero elite second second_elite level armor healer", "ready"),
    "둘째만": ("second second_elite level armor healer", "ready"),
    "둘째 뽑기만": ("second", "ready"),
    "섞어 뽑기만": ("hero second", "ready"),
    "섞어 돌격": ("hero elite second second_elite level armor healer", "always"),
}
RANKED = {"윗단계 없이": ("hero level armor elite healer", "ready")}       # 영웅 단계(options.ranks)가 있을 때 더 해 보는 것
MINUTES = (15, 60)               # 정한 인원(party)이 섞어 하기로 끝나는 시간의 범위
STALL = 5                        # 건물 하나를 부수고 다음 하나까지 가장 오래 걸려도 되는 분
BOUGHT = 30                      # 섞어 하기 한 판에 한 사람이 뽑는 수. 넘으면 키우는 유닛이 아니라 소모품이다
FRONT = 2                        # 붙어 싸우는 병종과 멀리서 쏘는 병종을 섞으면, 앞에 선 쪽이 한 기당 이만큼 더 맞는다
WORTH = 2                        # 병종마다, 섞었을 때도, 가장 싸게 먹히는 건물이 이만큼은 있어야 한다
RUSH = (6, 3.3)                  # 잇달아 여섯 채가 이보다 짧은 분에 무너지면 안 된다. 한 채에 무리 두 번과 뒷정리로 40초는 든다


def rough(plan):
    """그리기 전에 쓰는 거리 어림."""
    d, rooms = plan.d, {r["id"]: r for r in plan.d["rooms"]}
    line = {b: (a, pts) for a, b, pts, _w in terrain.roads(d["rooms"])}
    for r in d["rooms"]:                    # 언덕은 길 대신 램프로 올라간다
        if r.get("ramp"):
            line[r["id"]] = (r["from"], [terrain.middle(rooms[r["from"]]), r["ramp"]["at"], terrain.middle(r)])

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
    """n 키우는 유닛, e 그 영웅, m 둘째 병종, f 둘째 병종의 영웅. wound 들은 저마다 쌓인 피해다."""

    def __init__(self, n=0, e=0, wound=0.0, wound_e=0.0, m=0, f=0, wound_m=0.0, wound_f=0.0):
        self.n, self.e, self.wound, self.wound_e = n, e, wound, wound_e
        self.m, self.f, self.wound_m, self.wound_f = m, f, wound_m, wound_f

    def copy(self):
        return Army(self.n, self.e, self.wound, self.wound_e, self.m, self.f, self.wound_m, self.wound_f)

    def size(self):
        return self.n + self.e + self.m + self.f

    def strong(self):
        """물러날지 정할 때 세는 수. 영웅은 셋으로 친다."""
        return self.n + self.e * 3 + self.m + self.f * 3


class War:
    def __init__(self, plan, far, players=1, style="섞어 하기", skill=.8, seed=0, limit=6000, level=None):
        d = plan.d
        self.q = players if plan.scale else plan.party          # 적은 이 사람 수만큼 나온다
        self.plan, self.far, self.p, self.skill, self.limit, self.style = plan, far, players, skill, limit, style
        buys, self.when = {**STYLES, **PAIRED, **RANKED}[style]
        self.left_at = 0                        # 본진을 나설 때까지 치운 떼 수
        self.ranks, self.top = plan.ranks, 0          # top 은 윗단계까지 올린 영웅 수
        rows = {r["name"]: r for r in plan.levels["rows"]} if plan.levels else {}
        row = rows.get(level, {})
        self.rate = row.get("percent", 100) / 100 * (plan.crowd["percent"][players - 1] / 100 if plan.crowd else 1)
        self.buys, self.rng, self.t = set(buys.split()), random.Random(seed), 0.0
        h = plan.hero
        self.h = h
        if self.ranks and "elite" in self.buys and style not in RANKED:
            self.buys.add("top")
        self.gap = plan.gun(h["id"])["ground_cooldown"] / recipe.FRAMES
        self.melee = plan.gun(h["id"])["ground_range"] < 64
        self.level = self.armor = self.bought = 0
        s = self.s = plan.second
        if s:
            self.fh, self.gap2 = s["hp"] * s["elite_values"]["hp"], plan.gun(s["id"])["ground_cooldown"] / recipe.FRAMES
            self.melee2, self.wide2 = (test(plan.gun(s["id"])) for test in (lambda g: g["ground_range"] < 64, lambda g: g["splash_outer"] > 0))
            self.apart = s["weapon"] != h["weapon"]              # 공업을 따로 하는 짝(히드라와 저글링)
            self.front = FRONT if self.melee2 and not self.melee else 1 / FRONT if self.melee and not self.melee2 else 1
            self.worth2 = math.sqrt(s["elite_values"]["hp"] * s["elite_values"]["hit"])
        self.level2 = self.bought2 = self.elites2 = 0
        self.ore, self.score = d["start_ore"] * players, 0.0
        self.home, self.field, self.at = Army(h["start"] * players), Army(), "home"
        self.walk, self.goal, self.broken, self.queue, self.mend = 0, None, {}, 0.0, 0.0
        self.foes = {k: self.kind(f) for k, f in plan.foes.items()}
        self.here = {"home": {}, **{n["id"]: {} for n in plan.nests}}
        self.coming, self.waves, self.core = [], [], {n["id"]: n["hp"] for n in plan.nests}
        self.posts = {n["id"]: {} for n in plan.nests}
        for key, x, y in d["posts"]:
            if not d["hordes"]:
                self.add(self.posts[min(plan.nests, key=lambda n: math.dist(n["at"], (x, y)))["id"]], {key: 1})
        self.mobs, self.cleared = {n["id"]: [] for n in plan.nests}, []
        for k, h in enumerate(d["hordes"], 1):                   # 깔린 떼는 같은 방의 가까운 건물로 가는 길에 한 무리씩 만난다
            near = [n for n in plan.nests if terrain.depth(plan.rooms[n["room"]], *h["at"]) > 0] or plan.nests
            nest = min(near, key=lambda n: math.dist(n["at"], h["at"]))
            more = 1 + (k * row.get("hordes", 0) // 100 > (k - 1) * row.get("hordes", 0) // 100)          # 어려운 난이도는 고른 떼를 한 번 더 깐다
            group = {f: (n - n // 2 + n // 2 * self.q) * more for f, n in h["foes"].items()}
            for key, x, y in d["posts"]:        # 성큰은 가장 가까운 무리와 함께 만난다
                if min(d["hordes"], key=lambda o: math.dist(o["at"], (x, y))) is h:
                    group[key] = group.get(key, 0) + 1
            self.mobs[nest["id"]].append((-math.dist(nest["at"], h["at"]), len(self.mobs[nest["id"]]), group))
        for rows in self.mobs.values():
            rows.sort()
        self.free = d["elite"].get("after")
        self.traps = {n["id"]: {} for n in plan.nests}
        for t in d["traps"]:
            self.add(self.traps[min(plan.nests, key=lambda n: math.dist(n["at"], t["at"]))["id"]], t["foes"], self.q)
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
                "mine": plan.times(plan.hero["id"], f["id"]), "small": big["size"] == 1,
                **({"times2": plan.times(f["id"], plan.second["id"]), "mine2": plan.times(plan.second["id"], f["id"])} if plan.second else {}), "melee": gun["ground_range"] < 64, "wide": 2 if big["size"] == 3 else 1,
                "splash": 1.6 if gun["splash_outer"] else 1}

    def add(self, where, group, times=1):
        for k, n in group.items():
            where[k] = where.get(k, 0) + n * times * (self.foes[k]["hp"] + (self.plan.boss.get("shield", 0) if k == self.plan.boss["foe"] else 0))

    def lifted(self, key, least=0):
        """영웅 한 기의 평균 값. 윗단계로 올린 몫만큼 섞는다."""
        e, all_ = self.plan.d["elite"], self.home.e + self.field.e
        base = e.get(key, least)
        return base + (self.ranks.get(key, least) - base) * min(1, self.top / all_) if self.ranks and all_ else base

    @property
    def eh(self):
        return self.h["hp"] * self.lifted("hp")

    def hit(self, elite, armor, mult, level=None):
        h = self.h
        more = (h["bonus"] * (self.level if level is None else level) + h["hit"]) * (self.lifted("hit") if elite else 1)
        return max(.5, (more - armor) * mult) * (1 if elite else h.get("hits", 1))

    def hurt(self, f, extra, armor=None):
        mine = self.h["base_armor"] + recipe.START_LEVEL + (self.armor if armor is None else armor)
        return max(.5, (f["raw"] - (self.lifted("armor") + recipe.START_LEVEL + self.armor if extra else mine)) * f["times"]) * f["hits"]

    def hit2(self, elite, armor, mult, level=None):
        """둘째 병종의 한 번. 키우는 유닛과 같은 식이다."""
        s, e = self.s, self.s["elite_values"]
        level = (self.level2 if self.apart else self.level) if level is None else level
        more = (s["bonus"] * level + s["hit"]) * (e["hit"] if elite else 1)
        return max(.5, (more - armor) * mult) * s.get("hits", 1)

    def hurt2(self, f, extra, armor=None):
        mine = (self.s["elite_values"].get("armor", 0) if extra else self.s["base_armor"]) + recipe.START_LEVEL + (self.armor if armor is None else armor)
        return max(.5, (f["raw"] - mine) * f["times2"]) * f["hits"]

    def crowd(self, f, count):
        """둘레까지 태우는 유닛이 떼를 때릴 때의 덤. 작고 붙어 싸우는 적만 뭉친다고 본다. 적의 둘레 피해와 같은 1.6배까지다."""
        return 1 + .6 * min(1, (count - 1) / 4) if self.wide2 and f["melee"] and f["small"] else 1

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
            if self.s:
                power += self.power2(army, f, count, skill)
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
            if self.s:
                mult = recipe.MULTIPLY[plan.gun(self.s["id"])["ground_dmg_type"]][2]
                core -= DT / self.gap2 * skill * .85 * left * (army.m * self.hit2(False, armor, mult) + army.f * self.hit2(True, armor, mult))
        mass, mass2 = army.n + army.e * 1.5, (army.m + army.f * 1.5) * self.front if self.s else 0      # 앞에 선 쪽이 더 맞는다
        slots, share = 7 * math.sqrt(crowd), army.e * 1.5 / mass if mass else 0
        ours = mass / (mass + mass2) if mass2 else 1
        for k, pool in foes.items():
            f = self.foes[k]
            count = math.ceil(pool / f["hp"])
            if f["melee"]:
                count = min(count, max(0, slots) / f["wide"])
                slots -= count * f["wide"]
            blows = DT / f["gap"] * count * .85 * f["splash"]
            army.wound += blows * ours * (1 - share) * self.hurt(f, False)
            army.wound_e += blows * ours * share * self.hurt(f, True)
            if mass2:
                chief = army.f * 1.5 / (army.m + army.f * 1.5)
                army.wound_m += blows * (1 - ours) * (1 - chief) * self.hurt2(f, False)
                army.wound_f += blows * (1 - ours) * chief * self.hurt2(f, True)
        self.bury(army)
        return core

    def power2(self, army, f, count, skill):
        """둘째 병종이 DT 초에 넣는 피해."""
        reach = min(1, 5 * count * f["wide"] / army.m) if self.melee2 and army.m else 1

        def rate(elite):
            hit = self.hit2(elite, f["armor"], f["mine2"])
            return f["hp"] / math.ceil(f["hp"] / hit) if hit < f["hp"] else f["hp"]
        return DT / self.gap2 * skill * .85 * self.crowd(f, count) * (army.m * reach * rate(False) + army.f * rate(True))

    def bears(self, army):
        """병종마다 이만큼 다치면 하나 죽는다. 피해가 조금은 나뉘어 들어가므로, 부대가 클수록 첫 희생이 늦다.

        두 병종을 섞었다고 덜 죽지 않게, 섞은 부대는 전체 수로 셈한 뒤 맞는 몫대로 나눈다.
        """
        hp = self.h["hp"]
        if not self.s or not army.m + army.f:
            return hp * (.6 + .12 * army.n), self.eh * (.7 + .12 * army.e), 0, 0

        def part(mine, other, weight, base):
            total = mine + other * weight
            return max(base + .12, (base + .12 * (mine + other)) * mine / total) if mine else 0
        return (hp * part(army.n, army.m, self.front, .6), self.eh * part(army.e, army.f, self.front, .7),
                self.s["hp"] * part(army.m, army.n, 1 / self.front, .6), self.fh * part(army.f, army.e, 1 / self.front, .7))

    def bury(self, army):
        hp = self.h["hp"]
        while army.n and army.wound > self.bears(army)[0]:
            army.n, army.wound = army.n - 1, max(0, army.wound - hp)
        while army.e and army.wound_e > self.bears(army)[1]:
            army.e, army.wound_e = army.e - 1, max(0, army.wound_e - self.eh)
        while army.m and army.wound_m > self.bears(army)[2]:
            army.m, army.wound_m = army.m - 1, max(0, army.wound_m - self.s["hp"])
        while army.f and army.wound_f > self.bears(army)[3]:
            army.f, army.wound_f = army.f - 1, max(0, army.wound_f - self.fh)
        army.wound_m, army.wound_f = army.wound_m if army.m else 0, army.wound_f if army.f else 0
        army.wound, army.wound_e = army.wound if army.n else 0, army.wound_e if army.e else 0

    def earn(self, key, count):
        if not self.quiet:
            self.score += count * self.foes[key]["score"]

    quiet = False

    def heal(self, army, ore):
        """부대가 많이 다쳤으면 치료 유닛을 뽑는다. 쓴 돈을 돌려준다."""
        healer = self.plan.d["healer"]
        cost = healer["price"] * self.p
        limit = self.bears(army)
        red = army.wound > .5 * limit[0] or army.wound_e > .5 * limit[1] or army.wound_m > .5 * limit[2] or army.wound_f > .5 * limit[3]
        if "healer" in self.buys and self.t >= self.mend and ore >= cost and red:
            self.mend = self.t + healer["seconds"] + recipe.CYCLE / 2 + .8 / self.skill
            army.wound = army.wound_e = army.wound_m = army.wound_f = 0
            if not self.quiet:
                self.heals += 1
            return cost
        return 0

    def body(self, army):
        """부대의 덩치. 키우는 유닛 몇 기 몫의 체력인지로 센다."""
        out = army.n + army.e * self.lifted("hp")
        return out + (army.m * self.s["hp"] + army.f * self.fh) / self.h["hp"] if self.s else out

    def outlook(self, key):
        """지금 가면 얼마나 남을지 머릿속으로 싸워 본다."""
        army, keep = self.field.copy(), (self.t, self.mend)
        if self.at == "home":
            army = self.home.copy()
        self.quiet, ore, before, nest = True, self.ore, self.body(army), self.nest(key)
        foes, core, start = {}, self.core[key], self.t
        for group in (self.posts[key], self.traps[key], self.here[key]):
            for k, v in group.items():
                foes[k] = foes.get(k, 0) + v
        crowd = [g for _d, _i, g in self.mobs[key]]
        if crowd:                               # 다음 한 무리만 본다. 끊어 먹고 돌아올 수 있다
            foes = {k: v for k, v in self.here[key].items()}
            self.add(foes, crowd[0])
        flows = [n["stream"] for n in self.plan.nests if n.get("stream") and self.active(n, True)]
        for g in [c[2] for c in self.coming] + [s["foes"] for s in flows]:
            self.add(foes, g, self.q)
        waves, fell = [(b * nest.get("gap", 9), g) for b, g in enumerate(nest["bursts"])], None
        if crowd:
            while army.size() and foes and self.t < start + 60:
                self.t += DT
                self.clash(army, foes, None, 0, self.skill * self.sure)
                ore -= self.heal(army, ore)
            self.quiet, (self.t, self.mend) = False, keep
            return self.body(army) / max(1, before) if not foes else 0
        if key == self.plan.d["final"]:
            waves.append((len(waves) * nest.get("gap", 9), {self.plan.boss["foe"]: self.plan.boss.get("count", 1) / self.q}))
        foes = {k: v for k, v in foes.items() if v > 0}
        again = key in self.broken
        if again:
            fell, core, waves = start, None, []
        while army.size() and self.t < start + 240:
            self.t += DT
            for s in flows:
                if (self.t - start) % s["every"] < DT and (s is not nest.get("stream") or fell is None):
                    self.add(foes, s["foes"], self.q)
            core = self.clash(army, foes, core, nest["armor"], self.skill * self.sure)
            if core is not None and core <= 0:
                fell, core = self.t, None
            if fell is not None:
                while waves and self.t >= fell + waves[0][0]:
                    self.add(foes, waves.pop(0)[1], self.q)
                if not waves and (not foes or not again and self.t > fell + 60):
                    break
            ore -= self.heal(army, ore)
        won = fell is not None and not waves and not (again and foes)
        self.quiet, (self.t, self.mend) = False, keep
        return self.body(army) / max(1, before) if won else 0

    # --- 돈 ---

    def shop(self):
        d, h, p = self.plan.d, self.h, self.p
        self.queue = min(self.queue + DT * p / h["seconds"], 2 * p)
        if self.s:
            return self.shop2()
        if self.free and "elite" in self.buys and set(self.free) <= set(self.broken) and self.home.n and self.at == "home":
            self.home.e, self.elites, self.home.n = self.home.e + self.home.n, self.elites + self.home.n, 0
        n, e = self.home.n + self.field.n, self.home.e + self.field.e
        self.top = min(self.top, e)
        u, weight = d["upgrade"], d["elite"]["hp"] * d["elite"]["hit"]
        first = self.ranks and self.ranks.get("first")          # 돈을 내고 영웅으로 바꾸는 길
        strength = n + e * math.sqrt(weight)
        near = [self.foes[k] for g in self.coming_groups() for k in g] or [self.foes[k] for k in list(self.foes)[:2]]
        soft = sum(1 - self.hurt(f, False, self.armor + 1) / self.hurt(f, False) for f in near) / len(near)
        sharp = sum(self.hit(False, f["armor"], f["mine"], self.level + 1) / self.hit(False, f["armor"], f["mine"]) - 1 for f in near) / len(near)
        prices = {"hero": h["price"], "level": (u["first"] + u["step"] * self.level) * p, "armor": (u["first"] + u["step"] * self.armor) * p,
                  "elite": first or d["elite"]["price"] or 1}
        gains = {"hero": 2 * h.get("batch", 1) / max(1, strength), "level": sharp, "armor": soft, "elite": 2 * (math.sqrt(weight) - 1) / max(1, strength)}
        if self.ranks:
            prices["top"], gains["top"] = self.ranks["price"], 2 * (math.sqrt(self.ranks["hp"] * self.ranks["hit"]) - math.sqrt(weight)) / max(1, strength)
        can = {k for k in prices if k in self.buys}
        if self.at != "home" or self.top >= self.home.e or n + e < h["cap"] * p * .9:          # 새로 뽑는 편이 싸다. 부대를 채운 뒤에 윗단계로 올린다
            can.discard("top")
        if n >= h["cap"] * p:
            can.discard("hero")
        if self.style == "업글만" and n + e < h["start"] * p:
            can.add("hero")
        if self.free and not first or self.at != "home" or self.home.n < 1:
            can.discard("elite")
        if n + e < (1 if self.free else 3 * p) and "hero" in can:
            can = {"hero"}
        if not can:
            return
        best = max(can, key=lambda k: gains[k] / prices[k])
        # 나가 있을 때는 치료할 돈을 남긴다
        spare = self.ore - (d["healer"]["price"] * 3 * p if "healer" in self.buys and self.at != "home" else 0)
        if self.free and "healer" in self.buys and self.at == "home" and self.level >= 10:
            spare -= 2 * d["healer"]["price"] * p        # 멀리 나가기 전에 메딕 두 번 뽑을 돈은 남긴다
        if spare < prices[best] or best == "hero" and self.queue < 1:
            return
        self.ore -= prices[best]
        if best == "hero":
            self.queue -= 1
            self.home.n += h.get("batch", 1)
            self.bought += 1
        elif best == "top":
            self.top += 1
        elif best == "elite":
            self.home.n, self.home.e, self.elites = self.home.n - 1, self.home.e + 1, self.elites + 1
        else:
            setattr(self, best, getattr(self, best) + 1)

    def shop2(self):
        """두 병종 가운데서 산다. 쓰는 식은 shop 과 같고, 다음에 나올 적에게 어느 쪽이 나은지를 더 본다."""
        d, h, s, p = self.plan.d, self.h, self.s, self.p
        n, e, m, f = (getattr(self.home, k) + getattr(self.field, k) for k in "nemf")
        u, heavy = d["upgrade"], math.sqrt(d["elite"]["hp"] * d["elite"]["hit"])
        near = [(self.foes[k], c) for g in self.coming_groups() for k, c in g.items()] or [(x, 1) for x in list(self.foes.values())[:2]]
        mass = sum(c * x["hp"] for x, c in near)

        def value(hits, hurts, hp, gap, wide):
            """적 떼를 상대로 (초당 피해 × 버티는 시간) 의 제곱근."""
            blow = sum(c * x["hp"] * min(x["hp"], hits(x)) * (self.crowd(x, c) if wide else 1) for x, c in near) / mass / gap
            pain = sum(c * hurts(x) / x["gap"] for x, c in near) / sum(c for _x, c in near)
            return math.sqrt(blow * hp / pain)
        one = value(lambda x: self.hit(False, x["armor"], x["mine"]), lambda x: self.hurt(x, False), h["hp"], self.gap, False)
        two = value(lambda x: self.hit2(False, x["armor"], x["mine2"]), lambda x: self.hurt2(x, False), s["hp"], self.gap2, True)
        ratio = two / one
        strength = n + e * heavy + ratio * (m + f * self.worth2)
        part = ratio * (m + f * self.worth2) / strength if strength else (1 if "hero" not in self.buys else 0)
        soft = sum((1 - part) * (1 - self.hurt(x, False, self.armor + 1) / self.hurt(x, False))
                   + part * (1 - self.hurt2(x, False, self.armor + 1) / self.hurt2(x, False)) for x, _c in near) / len(near)
        sharp = sum(self.hit(False, x["armor"], x["mine"], self.level + 1) / self.hit(False, x["armor"], x["mine"]) - 1 for x, _c in near) / len(near)
        now = self.level2 if self.apart else self.level
        sharp2 = sum(self.hit2(False, x["armor"], x["mine2"], now + 1) / self.hit2(False, x["armor"], x["mine2"]) - 1 for x, _c in near) / len(near)
        cost = lambda level: (u["first"] + u["step"] * level) * p
        prices = {"hero": h["price"], "level": cost(self.level), "armor": cost(self.armor), "elite": d["elite"]["price"],
                  "second": s["price"], "second_elite": s["elite_values"]["price"], "level2": cost(self.level2)}
        gains = {"hero": 2 * h.get("batch", 1) / max(1, strength), "elite": 2 * (heavy - 1) / max(1, strength), "armor": soft,
                 "second": 2 * ratio * s.get("batch", 1) / max(1, strength), "second_elite": 2 * ratio * (self.worth2 - 1) / max(1, strength),
                 "level": sharp * (1 - part) + (0 if self.apart else sharp2 * part), "level2": sharp2 * part}
        can = {k for k in prices if k in self.buys or k == "level2" and self.apart and "level" in self.buys}
        if n / h["cap"] + m / s["cap"] >= p:              # 인구는 두 병종이 나눠 쓴다
            can -= {"hero", "second"}
        if self.at != "home" or self.home.n < 1:
            can.discard("elite")
        if self.at != "home" or self.home.m < 1:
            can.discard("second_elite")
        if n + e + m + f < 3 * p and can & {"hero", "second"}:
            can &= {"hero", "second"}
        if not can:
            return
        best = max(sorted(can), key=lambda k: gains[k] / prices[k])
        spare = self.ore - (d["healer"]["price"] * 3 * p if "healer" in self.buys and self.at != "home" else 0)
        if spare < prices[best] or best in ("hero", "second") and self.queue < 1:
            return
        self.ore -= prices[best]
        if best in ("hero", "second"):
            self.queue, self.bought = self.queue - 1, self.bought + 1
            if best == "hero":
                self.home.n += h.get("batch", 1)
            else:
                self.home.m, self.bought2 = self.home.m + s.get("batch", 1), self.bought2 + 1
        elif best == "elite":
            self.home.n, self.home.e, self.elites = self.home.n - 1, self.home.e + 1, self.elites + 1
        elif best == "second_elite":
            self.home.m, self.home.f, self.elites2 = self.home.m - 1, self.home.f + 1, self.elites2 + 1
        else:
            setattr(self, best, getattr(self, best) + 1)

    def coming_groups(self):
        target = self.target()
        return self.nest(target)["bursts"] if target else []

    def change(self):
        """환전 비콘에 올라간다. 작은 묶음부터 바꾼다."""
        for points, ore in self.plan.d["exchange"]:
            if self.score / self.p >= points:
                self.score, self.ore = self.score - points * self.p, self.ore + ore * self.rate * self.p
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
                self.add(self.here[w[1]], w[2], 1 if self.plan.boss["foe"] in w[2] else self.q)       # 보스는 몇 명이든 한 번만 나온다
            elif self.plan.boss["foe"] in w[2]:
                self.add(self.here[w[1]], w[2], 1)
            else:
                self.send(w[1], w[2])
        for c in [c for c in self.coming if c[0] <= self.t]:
            self.coming.remove(c)
            if c[1] == "home" or c[1] == (self.goal if self.walk else self.at) and self.field.size():
                self.add(self.here[c[1]], c[2], self.q)
            else:
                self.coming.append((self.t + self.far[c[1]] / 3, "home", c[2]))
        while self.raids and self.raids[0][0] <= self.t:
            self.add(self.here["home"], self.raids.pop(0)[1], self.q)
        self.shop()
        self.at_home()
        self.lead()
        everyone = self.home.size() + self.field.size()
        self.peak = max(self.peak, everyone)
        if everyone == 0 and self.ore < min(u["price"] for u in self.plan.squads) * p:
            self.result, self.why = "패", f"{len(self.broken)}채 부수고 부대도 돈도 없음"
        elif self.t >= self.limit:
            self.result, self.why = "패", f"{len(self.broken)}채 부수고 시간이 다 됨"

    def at_home(self):
        foes, squad = self.here["home"], self.home
        if foes and squad.size():
            self.clash(squad, foes)
            keep = .3 ** (DT / recipe.CYCLE)               # 회복 자리: 한 바퀴에 대부분 낫는다
            squad.wound, squad.wound_e = squad.wound * keep, squad.wound_e * keep
            squad.wound_m, squad.wound_f = squad.wound_m * keep, squad.wound_f * keep
        elif not foes:
            squad.wound = squad.wound_e = squad.wound_m = squad.wound_f = 0
        if squad.size() and (not foes or self.at == "home"):
            self.change()

    def lead(self):
        """부대를 움직이는 사람 몫."""
        army = self.field
        if self.walk:
            if self.goal != "home" and self.here[self.goal] and army.size():
                self.clash(army, self.here[self.goal])          # 가다가 만난 적부터 잡는다
                self.ore -= self.heal(army, self.ore)
                if self.mobs.get(self.goal) and self.when != "always" and army.size() and self.sore(army, .62):
                    back, foes = self.goal, self.here[self.goal]          # 다치면 하던 싸움을 끊고 메딕에게 돌아간다. 쫓아오는 적은 거기서 잡는다
                    self.coming.append((self.t + self.far[back] / 3, "home", {k: math.ceil(v / self.foes[k]["hp"]) / self.q for k, v in foes.items() if k != "sunken"}))
                    foes.clear()
                    self.go("home", self.far[back])
                return
            self.walk = max(0, self.walk - DT)
            if self.walk:
                return
            self.at = self.goal
            if self.at == "home":
                self.home.n, self.home.e = self.home.n + army.n, self.home.e + army.e
                self.home.wound, self.home.wound_e = self.home.wound + army.wound, self.home.wound_e + army.wound_e
                for k in ("m", "f", "wound_m", "wound_f"):
                    setattr(self.home, k, getattr(self.home, k) + getattr(army, k))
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
            if self.plan.d["hordes"] and self.when != "always" and self.score / self.p >= self.plan.d["exchange"][0][0]:
                return                           # 고스트 옆에서 가진 점수를 다 바꾸고 나선다
            if self.when == "always" or self.brave(target):
                self.field, self.home = self.home, Army()
                self.go(target, self.far[target])
            return
        key, foes = self.at, self.here[self.at]
        if not army.size():
            for k in [k for k in foes if k != self.plan.boss["foe"]]:            # 보스는 그 자리를 지킨다
                self.coming.append((self.t + self.far[key] / 3, "home", {k: math.ceil(foes.pop(k) / self.foes[k]["hp"]) / self.q}))
            self.at = "home"
            return
        for k, v in self.posts[key].items():
            foes[k] = foes.get(k, 0) + v
        self.posts[key] = {}
        self.ore -= self.heal(army, self.ore)
        if foes and self.when != "always" and army.strong() < .4 * self.left and self.ore < self.plan.d["healer"]["price"] * self.p:
            army.n, army.m = math.ceil(army.n * .7), math.ceil(army.m * .7)          # 가망이 없으면 물러난다. 뒤에 처진 유닛은 잃는다
            self.coming.append((self.t + self.far[key] / 3, "home", {k: math.ceil(v / self.foes[k]["hp"]) / self.q for k, v in foes.items()
                                                                     if k not in {x[0] for x in self.plan.d["posts"]} and k != self.plan.boss["foe"]}))
            for k in self.coming[-1][2]:
                del foes[k]
            self.go("home", self.far[key])
            return
        if self.mobs[key]:
            if foes:
                self.clash(army, foes)
                if self.when != "always" and army.size() and (self.flush() or self.sore(army, .62)):
                    self.mobs[key].insert(0, (0, 0, {k: math.ceil(v / self.foes[k]["hp"]) for k, v in foes.items()}))      # 남은 적은 제자리로 돌아간다
                    foes.clear()
                    self.go("home", self.far[key])
                return
            if self.when != "always" and (self.flush() or self.sore(army, .48) or not self.brave(key)):
                self.go("home", self.far[key])
            else:
                self.add(self.here[key], self.mobs[key].pop(0)[2])
                self.cleared.append((f"{key} 앞 떼", self.t))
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
        hurt = army.wound > .35 * army.n * self.h["hp"] or bool(self.s) and army.wound_m > .35 * army.m * self.s["hp"] and army.m > 0
        if self.when != "always" and (rich or hurt or self.home.n + self.home.m > .4 * army.size()) or not target or self.when != "always" and not self.brave(target):
            self.go("home", self.far[key])
        else:
            self.go(target, self.far["gap", key, target])

    def flush(self):
        """돌아가 바꿀 만큼 점수가 모였는가. 업글 여덟 번이면서 한 기 값의 1/3은 되어야 먼 길을 되돌아간다. 나온 김에 한 무리는 잡고 간다."""
        (points, ore), u = self.plan.d["exchange"][0], self.plan.d["upgrade"]
        score, enough = self.score / self.p, max(8 * (u["first"] + u["step"] * min(self.level, self.armor)), self.h["price"] / 3)
        if self.field.e or self.level >= 40:     # 영웅이 있거나 업글이 되면 웬만해서는 안 다친다. 넉넉히 모아서 간다
            enough = max(enough, 3 * self.h["price"])
        return score >= points and score * ore / points > enough and len(self.cleared) > self.left_at

    def sore(self, army, part):
        """물러날 만큼 다친 유닛이 있는가. 부대 전체의 상처가 아니라, 가장 먼저 쓰러질 한 기를 본다."""
        return army.n > 0 and army.wound > part * self.bears(army)[0]

    def brave(self, target):
        if self.when == "late" and self.t < 600 + 420 * len(self.broken) / 3:
            return False
        return self.outlook(target) >= .7

    def go(self, where, length):
        self.left, warp = self.field.strong(), self.plan.d["warp"]
        if self.at == "home":
            self.left_at = len(self.cleared)
        if self.at == "home" and warp and warp["after"] in self.broken:
            length = min(length, 15 + (self.far["gap", warp["after"], where] if where != warp["after"] else 0))
        speed = min([self.h["speed"]] + ([self.s["speed"]] if self.s and self.field.m + self.field.f else []))      # 느린 쪽에 맞춰 간다
        self.goal, self.walk = where, max(1, length / speed)
        if where != "home":                     # 오던 적은 길에서 만난다
            self.coming = [(t, where, g) for t, _w, g in self.coming]

    def smash(self, key):
        n = self.nest(key)
        self.broken[key] = round(self.t)
        self.score += n["score"] * self.p
        self.log.append((key, round(self.t / 60, 1), self.field.n, self.field.e, *((self.field.m, self.field.f) if self.s else ()), self.level, self.armor, self.heals))
        gap = n.get("gap", 9)
        self.waves += [(self.t + b * gap, key, g) for b, g in enumerate(n["bursts"])]
        if key == self.plan.d["final"]:
            self.boss = key
            self.waves.append((self.t + len(n["bursts"]) * gap, key, {self.plan.boss["foe"]: self.plan.boss.get("count", 1)}))

    def run(self):
        while not self.result:
            self.step()
        return self


def play(plan, far, players, style, skill, tries, level=None):
    games = [War(plan, far, players, style, skill, seed, level=level).run() for seed in range(tries)]
    won = [g for g in games if g.result == "승"]
    mean = lambda v: sum(v) / max(1, len(v))
    why = max((g.why for g in games if g.why), key=[g.why for g in games].count, default="")
    second = f"둘째 {mean([g.bought2 for g in games]) / players:.0f}번·영웅 {mean([g.elites2 for g in games]) / players:.0f} " if plan.second else ""
    text = (f"{players}인 {style:<7} {level + ' ' if level else ''}솜씨 {skill:.2f}  이김 {len(won)}/{tries}  {mean([g.t for g in games]) / 60:4.1f}분  많을 때 {mean([g.peak for g in games]) / players:.0f}기  "
            f"영웅 {mean([g.elites for g in games]) / players:.0f} {second}치료 {mean([g.heals for g in games]):.0f}번 공업 {mean([g.level for g in games]):.0f} 방업 {mean([g.armor for g in games]):.0f}  {why}")
    return len(won) / tries, mean([g.t for g in won or games]) / 60, text, games


def pace(plan, games):
    """이긴 판들에서 건물과 건물 사이 시간을 본다. (막힌 곳, 한꺼번에 무너진 곳) 을 글로 돌려준다."""
    won = [g for g in games if g.result == "승"]
    if not won:
        return []
    out, stalls, rushes = [], [], []
    for g in won:
        # 깔린 떼를 한 무리 치운 것도 나아간 것이다
        steps = [("시작", 0), *sorted([*g.broken.items(), *getattr(g, "cleared", [])], key=lambda s: s[1]), ("보스", g.t)]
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
    if fast < (RUSH[1] if not plan.d["hordes"] else RUSH[1] / 2):
        out.append(f"건물 {RUSH[0]}채({', '.join(names)})가 {fast:.1f}분 만에 무너집니다({RUSH[1]}분 넘게). "
                   f"이 건물들의 bursts 를 늘리거나 hp 를 올리고, 앞 건물의 score 를 줄이세요.")
    return out


def clears(war, key, army, limit=240):
    """이 부대가 치료 없이 건물을 부수고 쏟아지는 적까지 다 잡는가."""
    nest, foes, core, fell, t = war.nest(key), dict(war.posts[key]), war.core[key], None, 0
    waves = [(b * nest.get("gap", 9), g) for b, g in enumerate(nest["bursts"])]
    while army.size() and t < limit:
        t += DT
        core = war.clash(army, foes, core, nest["armor"], .8)
        if core is not None and core <= 0:
            fell, core = t, None
        if fell is not None:
            while waves and t >= fell + waves[0][0]:
                war.add(foes, waves.pop(0)[1])
            if not waves and not foes:
                return bool(army.size())
    return False


def cheapest(plan, far):
    """건물마다 병종별로 드는 돈을 셈한다. [(건물, {무엇으로: 돈})]. 못 넘으면 None 이고, 섞기는 한 병종만 쓰는 것보다 비싸도 None 이다.

    두 병종과 섞기는 그 건물을 넘는 가장 싼 부대의 값이다. 영웅은 한둘로도 넘는 곳이 많아 그것으로는 갈리지 않으므로,
    넘을 수 있는 가장 적은 수로 싸웠을 때 죽거나 다친 만큼을 값으로 친다.

    업그레이드는 첫 병종만으로 한 판 했을 때 그 건물에서의 단계로 맞춘다. 인구 안에서 되는 짝을 싼 것부터 본다.
    """
    war, h, s = War(plan, far).run(), plan.hero, plan.second
    war.quiet, chief, chief2 = True, h["price"] / h.get("batch", 1) + plan.d["elite"]["price"], s["price"] / s.get("batch", 1) + s["elite_values"]["price"]
    one, two = h["price"] / h.get("batch", 1), s["price"] / s.get("batch", 1)
    pairs = [(a, b) for a in range(h["cap"] + 1) for b in range(s["cap"] + 1) if a + b and a / h["cap"] + b / s["cap"] <= 1.001]
    teams = {"첫 병종": [(a * one, dict(n=a)) for a, b in pairs if not b], "둘째 병종": [(b * two, dict(m=b)) for a, b in pairs if not a],
             "섞기": [(a * one + b * two, dict(n=a, m=b)) for a, b in pairs if a and b]}
    out = []
    for key, *_rest, level, armor, _heals in war.log:
        war.level = war.level2 = level
        war.armor = armor
        row = {}
        for name, team in teams.items():
            # 섞기는 한 병종만 쓸 때보다 싼 짝만 본다. 그보다 비싸면 섞을 까닭이 없어 값을 알 필요가 없다
            top = min((row[k] for k in ("첫 병종", "둘째 병종") if name == "섞기" and row[k]), default=None)
            team = sorted((t for t in team if top is None or t[0] < top), key=lambda t: t[0])
            hopeless = top is None and not any(clears(war, key, Army(**squad)) for _ore, squad in team[-3:])
            row[name] = None if hopeless else next((round(ore) for ore, squad in team if clears(war, key, Army(**squad))), None)
        for name, kind, price, hp in (("첫 영웅", "e", chief, war.eh), ("둘째 영웅", "f", chief2, war.fh)):
            row[name] = None
            for k in range(1, 13):
                army = Army(**{kind: k})
                if clears(war, key, army):
                    row[name] = round(price * (k - getattr(army, kind) + (army.wound_e + army.wound_f) / hp))
                    break
        out.append((key, row))
    return out


def useful(rows):
    """cheapest 의 표에서 무엇이 가장 싸게 먹히는 건물들인지 센다."""
    far_off = 10 ** 9
    cost = lambda row, name: far_off if row[name] is None else row[name]
    return {"첫 병종": [k for k, row in rows if cost(row, "첫 병종") < cost(row, "둘째 병종")],
            "둘째 병종": [k for k, row in rows if cost(row, "둘째 병종") < cost(row, "첫 병종")],
            "섞기": [k for k, row in rows if cost(row, "섞기") < min(cost(row, "첫 병종"), cost(row, "둘째 병종"))],
            "첫 영웅": [k for k, row in rows if cost(row, "첫 영웅") < cost(row, "둘째 영웅")],
            "둘째 영웅": [k for k, row in rows if cost(row, "둘째 영웅") < cost(row, "첫 영웅")]}


def gate(plan, far, tries=5):
    """난이도가 범위 안인지 본다. 어긋나면 고칠 방향을 적어 거절한다."""
    want, lines, paces, full = plan.d["difficulty"], [], [], plan.d["players"]
    main = 1 if plan.scale else plan.party          # 난이도를 맞추는 사람 수. 사람 수에 따라 적이 늘지 않으면 혼자는 그만큼 어렵다
    low, high = want.get("minutes", MINUTES)

    def test(style, players=None, skill=.8, level=None):
        players = players or main
        rate, minutes, text, games = play(plan, far, players, style, skill, tries, level)
        lines.append(text)
        if style in ("섞어 하기", "두 병종 섞기") and rate >= .6 and not level and players >= main:
            found = pace(plan, games)
            # 진행 빠르기는 설계에 적힌 유닛으로 맞춘다. 유닛을 바꾼 판은 알려 주기만 한다
            if plan.switched or not plan.scale and players != main:          # 진행은 정한 인원으로 맞춘다. 다른 인원은 알려 주기만 한다
                lines.extend("  알림: " + f for f in found)
            else:
                paces.extend(f"{players}인: {f}" for f in found)
        return rate, minutes

    def need(ok, why):
        if not ok:
            raise recipe.RecipeError(why + "\n" + "\n".join(lines))
    def advise(ok, why, note=None, soft=False):
        """고를 것들의 값어치는 설계에 적힌 유닛으로 맞춘다. 유닛을 바꾼 판은 부대가 적어 크게 흔들리므로 알려 주기만 한다."""
        if (plan.switched or soft) and not ok:
            lines.append("  알림: " + why)
        else:
            need(ok, why)
        if ok and note:
            lines.append(note)
    rate, minutes = test("섞어 하기")
    need(rate >= .6, f"{main}명이 끝까지 깨지 못합니다. 쏟아지는 적(bursts)을 줄이거나, 앞쪽 건물의 score 와 stream 의 적을 늘려 돈이 더 들어오게 하세요.")
    need(low <= minutes, f"너무 빨리 끝납니다({minutes:.0f}분, {low}분 넘게). 건물을 늘리거나 뒤쪽 적의 hp·hit 을 올리세요.")
    need(minutes <= high, f"너무 오래 걸립니다({minutes:.0f}분, {high}분 안으로). 뒤쪽 건물의 score 를 올리거나 적의 hp 를 낮추세요.")
    if main > 1:                                # 혼자는 봐주지 않는다. 아주 잘하는 사람이 깰 길이 있는지만 본다
        need(test("섞어 하기", 1, .95)[0] > 0, "혼자서는 아주 잘해도 깰 길이 없습니다. 첫 건물의 stream 이나 첫 방의 떼를 조금 줄여 시작은 되게 하세요. 혼자라고 돈을 더 주지는 않습니다.")
    if full > main:
        need(test("섞어 하기", full)[0] >= .6, f"{full}명이 모이면 깨지 못합니다. 좁은 방에 적이 몰리는 건물의 bursts 를 줄이세요.")
    need(not paces, "진행이 고르지 않습니다. " + " ".join(paces))
    need(test("무조건 돌격")[0] <= .4, "생각 없이 밀기만 해도 이깁니다. 쏟아지는 적을 늘리거나 시작 미네랄을 줄이세요.")
    need(test("뽑기만")[0] <= .4, "업글도 영웅도 없이 뽑기만 해도 이깁니다. 뒤쪽 적의 hit·armor 를 올리거나 hero.cap 을 줄이세요.")
    need(plan.d["elite"].get("after") or test("업글만")[0] <= .4, "처음 부대에 업글만 해도 이깁니다. 쏟아지는 수를 늘리거나 업글 값(step)을 올리세요.")
    late, slow = test("오래 모으기")
    advise(late <= .6 or slow >= minutes * 1.25, "본진에서 오래 모으기만 하는 편이 낫습니다. 첫 건물의 stream 을 줄이거나 뒤쪽 건물의 score 를 올리세요.", soft=bool(plan.d["hordes"]))
    for style, what, fix in (("업글 없이", "공·방업", "upgrade 값을 낮추거나 뒤쪽 적의 armor·hit 을 올리세요"),
                             ("치료 없이", "치료 유닛", "healer 값을 낮추거나 쏟아지는 적의 hit 을 올리세요"),
                             ("영웅 없이", "영웅", "elite 값을 낮추거나 hp·hit 배수를 올리거나 hero.cap 을 줄이세요")):
        without, spent = test(style)
        if what == "영웅":        # 뒤로 가면 키우는 유닛만으로는 못 버텨야 한다
            advise(without <= .4, "영웅 없이도 이깁니다. 뒤쪽 적의 hit 을 올려 키우는 유닛은 금방 죽게 하고, 영웅은 elite.armor 를 크게 해 버티게 하세요.")
        else:
            advise(without < rate or spent >= minutes * 1.04, f"{what} 없이도 똑같이 이깁니다. 고를 까닭이 없으니 {fix}.", soft=bool(plan.d["hordes"]) and what == "치료 유닛")      # 떼를 끊어 먹는 설계는 돌아가면 공짜로 낫는다
    if plan.ranks:
        slower = test("윗단계 없이")[1]
        advise(slower >= minutes, f"영웅 단계 없이 하는 편이 빠릅니다({slower:.0f}분, 쓰면 {minutes:.0f}분). options.ranks 의 price 를 낮추거나 hp·hit 을 올리세요.", soft=True)
    if plan.levels:
        spent = {plan.levels["usual"]: minutes}
        for row in plan.levels["rows"]:
            name = row["name"]
            if name == plan.levels["usual"]:
                continue
            for players in dict.fromkeys((main, full)):
                rate_, took = test("섞어 하기", players, level=name)
                need(rate_ >= .6, f"난이도 '{name}' 은 {players}명이 깨지 못합니다. options.levels 에서 그 줄의 percent 를 올리거나 hordes 를 줄이세요.")
                need(took <= high * 1.3, f"난이도 '{name}' 은 {players}명이 {took:.0f}분 걸립니다({high * 1.3:.0f}분 안으로). percent 를 올리거나 hordes 를 줄이세요.")
                if players == main:
                    spent[name] = took
        rows = sorted(plan.levels["rows"], key=lambda r: (-r["percent"], r.get("hordes", 0)))
        times = [spent[r["name"]] for r in rows]
        need(times[-1] >= times[0] * 1.15, "난이도를 골라도 별로 다르지 않습니다(" + ", ".join(f"{r['name']} {spent[r['name']]:.0f}분" for r in rows) + "). options.levels 의 percent 와 hordes 를 더 벌리세요.")
    if plan.second:
        gate_second(plan, far, test, need, advise, minutes, (low, high))
        need(not paces, "두 병종을 섞었을 때 진행이 고르지 않습니다. " + " ".join(paces))
    return lines


def gate_second(plan, far, test, need, advise, minutes, span):
    """둘째 병종을 켰을 때: 그것만으로도, 섞어도 깨고, 뽑기만으로는 못 깨고, 둘 다 저마다 쓸 때가 있다."""
    where, spent = "options.second", {}
    for style in ("둘째만", "두 병종 섞기"):
        for players in dict.fromkeys((1 if plan.scale else plan.party, plan.d["players"])):
            rate, took = test(style, players)
            need(rate >= .6, f"{players}명이 {style} 로 하면 깨지 못합니다. {where} 의 hp 나 hit 을 올리거나 price 를 낮추세요.")
            if players == (1 if plan.scale else plan.party):
                spent[style] = took
                need(span[0] <= took <= span[1], f"{style} 로 하면 {took:.0f}분 걸립니다({span[0]}~{span[1]}분). {where} 의 hp·hit·price 를 고치세요.")
    for style in ("둘째 뽑기만", "섞어 뽑기만", "섞어 돌격"):
        need(test(style)[0] <= .4, f"{style} 해도 이깁니다. {where} 의 hp·hit 을 낮추거나 price 를 올리세요.")
    worst = max(minutes, spent["둘째만"])
    advise(spent["두 병종 섞기"] <= worst * 1.35, f"두 병종을 섞으면 오히려 훨씬 느립니다({spent['두 병종 섞기']:.0f}분, 하나만 하면 {worst:.0f}분). {where}.price 를 낮추세요.")
    good = useful(cheapest(plan, far))
    for name, fix in (("첫 병종", "hp·hit 을 낮추거나 price 를 올리세요"), ("둘째 병종", "hp·hit 을 올리거나 price 를 낮추세요"), ("섞기", "hit 이나 hp 를 고쳐 두 병종이 서로 다른 적에게 세게 하세요"),
                      ("첫 영웅", "elite 의 hp·hit 을 낮추거나 price 를 올리세요"), ("둘째 영웅", "elite 의 hp·hit 을 올리거나 price 를 낮추세요")):
        advise(len(good[name]) >= WORTH, f"{name} 쪽이 가장 싸게 먹히는 건물이 {len(good[name])}곳뿐입니다({WORTH}곳 넘게). 고를 까닭이 없으니 {where} 의 {fix}.", f"{name} 쪽이 싸게 먹히는 건물 {len(good[name])}곳: {', '.join(good[name])}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--design", required=True)
    p.add_argument("--tries", type=int, default=8)
    p.add_argument("--unit")
    p.add_argument("--options", help="선택 항목만 담은 JSON 조각")
    p.add_argument("--players", default="1")
    p.add_argument("--only", help="운영 방식 이름을 쉼표로")
    p.add_argument("--skill", default="0.8")
    p.add_argument("--stats", help="unit-stats --json 결과 파일. 없으면 설치본에서 읽는다")
    p.add_argument("--log", action="store_true")
    a = p.parse_args()
    stats = json.load(open(a.stats, encoding="utf-8")) if a.stats else recipe.unit_table()
    plan = recipe.Plan(stats, recipe.with_options(a.design, a.options), a.unit)
    styles = {**STYLES, **(PAIRED if plan.second else {}), **(RANKED if plan.ranks else {})}
    far = rough(plan)
    for players in map(int, a.players.split(",")):
        for style in (a.only.split(",") if a.only else styles):
            for skill in map(float, a.skill.split(",")):
                _rate, _minutes, text, games = play(plan, far, players, style, skill, a.tries)
                print(text, flush=True)
                if a.log:
                    print("   ", *games[0].log, sep="\n    ")
    if plan.second and not a.only:
        for key, row in cheapest(plan, far):
            print(f"{key:<10} 넘는 데 드는 돈  " + "  ".join(f"{name} {ore or ('더 비쌈' if name == '섞기' else '못 넘음')}" for name, ore in row.items()))


if __name__ == "__main__":
    main()
