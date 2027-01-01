"""난이도 모의. 혼자, 절반, 가득 찬 인원이 끝까지 놀아 보고, 바란 난이도(level)와 길이(minutes)에 맞는지 잰다.

    python3 balance.py 설계.json [--games 60] [--log]      # 지형을 그리지 않고 직선거리로 어림한다. 수치를 고칠 때 빠르다

유닛 하나하나의 자리는 없다. 부대 둘레에 붙은 적과 오는 중인 적을 세고, 때리고 맞는 양을 0.5초마다 셈한다. 솜씨는 판마다
흔들리는 수 하나로 어림한다. 그래서 방식끼리 견주는 데 쓰고, 게임에서의 체감은 따로 확인해야 한다.
피해는 방어를 뺀 뒤 피해 종류와 상대 크기의 배율을 곱한 값이다(cast.hit).
"""
from __future__ import annotations

import math
import random
from concurrent.futures import ProcessPoolExecutor

import cast
import form
import rules
import unit_facts

DT = .5
SEC = .672                                   # 화면 시계 1초의 실제 초
PIX = 23.81 / 32                             # 속도 1 이 1초에 가는 타일
# 방식: 솜씨, 앞에 서는 정도, 쓰는 것
ALL = frozenset(("kits", "barrels", "vehicles", "people", "bite", "back", "item"))
STYLES = {
    "제대로": (1.0, 1.0, ALL),
    "대충": (.75, 1.35, frozenset(("bite",))),
    "숨기만": (.45, .3, frozenset(("back",))),
    "구경만": (0, 0, frozenset()),
    "vehicles 없이": (1.0, 1.0, ALL - {"vehicles"}),
    "barrels 없이": (1.0, 1.0, ALL - {"barrels"}),
    "kits 없이": (1.0, 1.0, ALL - {"kits"}),
    "people 없이": (1.0, 1.0, ALL - {"people"}),
}
MAIN = ("제대로", "대충", "숨기만", "구경만")
WIN = {"easy": (.85, 1.0), "normal": (.55, .95), "hard": (.25, .7), "brutal": (.03, .35)}      # level → 제대로 할 때 이기는 비율
IDLE = .1                                    # 사람이 아무것도 안 해도 부대가 이기거나 끝없이 버티는 비율
STUCK = 900                                  # 한 구역에 이보다 오래(실제 초) 걸리면 못 끝낸 것
SLIP = .03                                   # 0.5초마다 떼에 둘러싸일 확률의 바탕


class Book:
    """설계에서 한 번만 셈해 두는 값."""

    def __init__(self, d, stats, far):
        self.d, self.far, u = d, far, d["units"]
        self.heroes = [h["unit"] for h in d["heroes"]]
        self.first = [i for i, h in enumerate(d["heroes"]) if h["start"]]
        self.side = {*self.heroes, *cast.troop(d), *(u[r] for r in ("commander", "vehicle", "risen") if r in u), *(s[k]["unit"] for s in d["sections"] for k in ("guard", "cargo") if k in s)}
        self.bosses = {b["foe"] for s in d["sections"] for b in s["bosses"]}
        self.foe, self.kill, self.wreck, self.sting = {}, {}, {}, {}
        for f, name in d["foes"].items():
            row = stats[name]
            self.foe[f] = {"hp": d["stats"][name]["hp"], "pace": cast.pace(stats, name) * PIX, "melee": cast.reach(stats, name) < 64, "air": row["flyer"],
                           "small": f in d["small"], "rate": cast.rate(stats, name), "dies": name in unit_facts.DIES,
                           "hit": {t: cast.hit(d, stats, name, t) if cast.touches(stats, name, t) else 0 for t in self.side}}
        for t in self.side:
            gun = cast.gun_of(stats, t)
            if t in cast.SPELLS:                     # 마법의 힘은 어림이다. 1.5초마다 60 을 조금 넓게 깎는다고 친다
                self.kill.update({(t, f): 1 / math.ceil(d["stats"][name]["hp"] / 60) for f, name in d["foes"].items()})
            if not cast.guns(stats, t):
                continue
            for f, name in d["foes"].items():
                if cast.hits_air(stats, t) if self.foe[f]["air"] else cast.hits_ground(stats, t):
                    shots = math.ceil(d["stats"][name]["hp"] / cast.hit(d, stats, t, name))
                    self.kill[t, f] = cast.rate(stats, t) / shots * (1.5 if gun["splash_outer"] else 1)
            if cast.hits_ground(stats, t):
                for s in d["sections"]:
                    for name, *_at in s["targets"]:
                        self.wreck[t, name] = cast.rate(stats, t) * cast.hit(d, stats, t, name)
            if "risen" in u and t in cast.troop(d) and cast.touches(stats, t, u["risen"]):
                self.sting[t] = cast.rate(stats, t) * cast.hit(d, stats, t, u["risen"])
        if d["death"]["as"] == "turn":
            self.bite = cast.rate(stats, u["risen"]) * cast.hit(d, stats, u["risen"], u["soldier"]) / d["stats"][u["soldier"]]["hp"]
        self.walk = [cast.pace(stats, h) * PIX for h in self.heroes]
        self.pace = {t: cast.pace(stats, t) * PIX for t in self.side if stats[t]["id"] < 106}
        self.march = min(min((self.pace[t] for t in self.side if self.pace.get(t) and t not in self.heroes and t != u.get("vehicle") and t != u.get("risen")), default=9), min(self.walk))
        self.hp = {t: d["stats"][t]["hp"] for t in self.side}


class Hero:
    def __init__(self, book, cls):
        self.book, self.cls, self.state, self.car, self.kills, self.away = book, cls, "hero", 0.0, 0.0, 0.0
        self.turned, self.lives = 0, book.d["death"].get("lives", 0)
        self.kits, self.turns, self.bites, self.rot, self.died, self.goal, self.trap, self.got, self.left = set(), 0, 0.0, 0.0, 0, None, 0.0, {}, 0.0
        self.hp = self.full

    @property
    def unit(self):
        return self.book.heroes[self.cls]

    @property
    def full(self):
        return self.book.hp[self.unit]


class Game:
    def __init__(self, book, people, style, seed):
        self.b, self.d, self.n, self.rng = book, book.d, people, random.Random(seed)
        self.skill, self.front, self.uses = STYLES[style]
        self.luck = self.rng.gauss(1, .1)
        u, first = self.d["units"], book.first
        armed = [i for i in first if any(who == book.heroes[i] for who, _f in book.kill)] or first      # 혼자인 사람이 총 없는 의무병을 고르지는 않는다
        seat = lambda i: first[0] if self.d["crew"] == "same" else first[i % len(first)] if self.d["crew"] == "seat" else self.rng.choice(first if people > 1 else armed)
        self.team = [Hero(book, seat(i)) for i in range(people)]
        self.chief = u.get("commander")
        self.chief_hp = book.hp[self.chief] if self.chief else 0
        self.troop = [[t, book.hp[t]] for t, n in self.d["army"].items() for _ in range(n)]
        self.mob, self.t, self.log, self.returned, self.lost, self.took = [], 0.0, [], 0, "", []
        self.prize, self.prize_unit, self.cargo = 0.0, None, {}           # 지킬 건물이나 짐
        self.barrels, self.cars, self.kits, self.progress, self.heal, self.target = 0, 0, [], {}, 0.0, None

    # 떼: [적, 수, 언제 사거리에 드나, 언제 붙나]
    def send(self, foe, n, tiles):
        if n:
            f = self.b.foe[foe]
            t = self.t + (max(0, tiles - 5) / f["pace"] if f["pace"] else 0)      # 안 움직이는 것은 우리가 다가간다
            self.mob.append([foe, n, t, t + (4 / f["pace"] if f["melee"] and f["pace"] else 0)])

    def near(self):
        out = {}
        for f, n, t, _t in self.mob:
            if t <= self.t:
                out[f] = out.get(f, 0) + n
        return out

    def cut(self, foe, n):
        """가까이 온 것부터 n 마리 없앤다. 실제로 없앤 수를 낸다."""
        done = 0
        for g in sorted((g for g in self.mob if g[0] == foe and g[2] <= self.t), key=lambda g: g[2]):
            k = min(g[1], n - done)
            g[1] -= k
            done += k
            if done >= n:
                break
        self.mob = [g for g in self.mob if g[1] > 0]
        return done

    def shoot(self, who, count, eff, near, hero=None):
        can = [(f, n) for f, n in near.items() if n > 0 and (who, f) in self.b.kill]
        if not can:
            return
        foe = self.rng.choices([f for f, _n in can], [n * (3 if self.b.foe[f]["melee"] else 1.5) for f, n in can])[0]
        gain = count * DT * self.b.kill[who, foe] * eff * self.luck
        self.progress[foe] = self.progress.get(foe, 0) + gain
        if hero is not None:
            hero.kills += min(gain, near[foe])
        whole = int(self.progress[foe])
        if whole:
            self.progress[foe] -= whole
            near[foe] -= self.cut(foe, whole)

    def step(self, section):
        self.t += DT
        d, u, near = self.d, self.d["units"], self.near()
        here = [h for h in self.team if h.state == "hero" and h.away <= 0]
        # 부대가 쏜다. 좀비가 된 사람이 옆에 있으면 일부가 그쪽을 쏜다
        risen = [h for h in self.team if h.state == "risen"]
        turn = 0 if not risen else (.45 if sum(near.values()) else .9)
        groups = {}
        for t, _hp in self.troop:
            groups[t] = groups.get(t, 0) + 1
        for t, n in groups.items():
            self.shoot(t, n, .62 * (1 - turn), near)
        if self.chief_hp > 0:
            self.shoot(self.chief, 1, .7 * (1 - turn), near)
        for h in here:
            if self.skill:
                self.shoot(u["vehicle"] if h.car > 0 else h.unit, 1, .85 * self.skill, near, h)
            if h.car > 0:
                for f in d["small"]:
                    if near.get(f, 0) >= 3:
                        near[f] -= self.cut(f, int(d["vehicle"]["crush"] / SEC * DT * self.rng.uniform(0, 1.4)))
        self.tricks(here, near)
        self.suffer(here, near, groups)
        for h in risen:
            self.gnaw(h, groups, turn / len(risen))
        for h in self.team:
            if h.state == "wait":
                h.rot -= DT
                if h.rot <= 0:
                    h.state, h.hp = "hero", h.full

    def tricks(self, here, near):
        d, b = self.d, self.b
        crowd = {f: n for f, n in near.items() if f not in b.bosses and n > 0}
        w, h_ = d["barrel"]["blast"]
        if self.barrels and "barrels" in self.uses and here and sum(crowd.values()) >= 7 and self.rng.random() < .3:
            self.barrels -= 1
            left = round(self.rng.uniform(.25, .6) * min(sum(crowd.values()), 28) * min(1.6, w * h_ / 60) * self.skill)
            for f in sorted(crowd, key=lambda f: -crowd[f]):
                k = self.cut(f, min(left, near[f]))
                near[f] -= k
                left -= k
            here[0].away = 1.5
        medics = sum(h.unit == "Terran Medic" for h in here) + sum(t == "Terran Medic" for t, _hp in self.troop)
        if medics:                           # 한 명이 마력 200(체력 400)을 들고 시작해 조금씩 찬다
            self.heal = min(400 * medics, self.heal + 1.5 * medics * DT)
            hurt = min((h for h in here if h.hp < h.full and h.car <= 0), key=lambda h: h.hp / h.full, default=None)
            if hurt:
                k = min(self.heal, 15 * medics * DT, hurt.full - hurt.hp)
                self.heal, hurt.hp = self.heal - k, hurt.hp + k
        for h in self.team:
            if h.state != "hero" or not self.skill:
                continue
            for k, s in enumerate(d["skills"]):
                if k not in h.got and h.kills >= s["by"].get("kills", 1e9):
                    self.gain(h, k)
                if k not in h.got or not s["every"]:
                    continue
                h.got[k] += DT
                if h.got[k] < s["every"] * SEC:
                    continue
                if s["kind"] == "sweep":
                    f = next((f for f in d["small"] if near.get(f, 0) > 0), None)
                    if not f or h.away > 0:
                        continue
                    near[f] -= self.cut(f, s["power"])
                elif s["kind"] == "heal":
                    h.hp = h.full
                elif s["kind"] == "ally" and len(self.troop) < 40:
                    self.join(d["units"]["soldier"], s["power"])
                h.got[k] = 0

    def gain(self, h, k):
        s = self.d["skills"][k]
        if h.unit not in s["for"] or k in h.got:
            return
        h.got[k] = 0.0
        if s["kind"] == "unit":
            h.cls = self.b.heroes.index(s["to"])
            h.hp = h.full
        elif s["kind"] == "heal":
            h.hp = h.full
        elif s["kind"] == "ally" and not s["every"]:
            self.join(self.d["units"]["soldier"], s["power"])

    def join(self, unit, n):
        self.troop += [[unit, self.b.hp[unit]] for _ in range(n)]

    def shield(self, h):
        """기술로 안 맞는 시간의 몫"""
        return 1 - max((s["power"] / s["every"] for k, s in enumerate(self.d["skills"]) if s["kind"] == "guard" and k in h.got), default=0)

    def suffer(self, here, near, groups):
        b, u = self.b, self.d["units"]
        targets = ([("chief", None, 1.5)] if self.chief_hp > 0 else []) + ([("troop", None, 1.0 * len(self.troop))] if self.troop else []) + ([("prize", None, 2.2)] if self.prize_unit else [])
        for h in here:
            low = "back" in self.uses and h.car <= 0 and h.hp < h.full * .45
            targets.append(("hero", h, (4.5 if h.car > 0 else 4) * max(self.front, .05) * (.3 if low else 1)))
        if not targets:
            return
        room = 3.2 * (1 + len(self.troop) + len(here) + 2 * bool(self.prize_unit)) + 3
        for f, n in near.items():
            foe = b.foe[f]
            if n <= 0:
                continue
            on = sum(g[1] for g in self.mob if g[0] == f and g[3] <= self.t)
            if foe["melee"]:
                on = min(on, room)
                room -= on
            able = [(kind, h, w) for kind, h, w in targets if self.reached(foe, kind, h, groups)]
            if not able:
                continue
            weight = sum(w for _k, _h, w in able)
            blows = on * foe["rate"] * DT * self.rng.uniform(.55, 1.0) * .8
            for kind, h, w in able:
                k = blows * w / weight
                if kind == "chief":
                    self.chief_hp -= k * foe["hit"][self.chief]
                elif kind == "prize":
                    self.prize -= k * foe["hit"][self.prize_unit]
                elif kind == "troop" and self.troop:
                    hurt = k                         # 맞던 한 기가 죽을 때까지 맞는다. 싸우는 유닛이 앞에 서서 두 배 맞는다
                    while hurt > 0 and self.troop:
                        if not any(self.target is t for t in self.troop):
                            self.target = self.rng.choices(self.troop, [1 if rules.meek(t[0]) else 2 for t in self.troop])[0]
                        one = self.target
                        if not foe["hit"][one[0]]:           # 이 적이 못 때리는 유닛이면 다른 병사가 맞는다
                            self.target = next((t for t in self.troop if foe["hit"][t[0]]), None)
                            if self.target is None:
                                break
                            one = self.target
                        need = one[1] / foe["hit"][one[0]]
                        one[1] -= min(hurt, need) * foe["hit"][one[0]]
                        hurt -= need
                        if hurt >= 0:
                            self.troop = [t for t in self.troop if t is not one]
                elif kind == "hero" and h.state == "hero":
                    if h.car > 0:
                        h.car -= k * foe["hit"][u["vehicle"]] * self.shield(h)
                    else:
                        self.wound(h, k * foe["hit"][h.unit] * self.shield(h) * (1.15 - .25 * self.skill * self.luck))
            if foe["dies"]:                          # 한 번 때리고 죽는다
                self.cut(f, round(min(n, blows)))
        # 실수: 떼에 둘러싸여 3초쯤 여럿에게 한꺼번에 맞는다. 붙은 적이 많을수록, 솜씨가 없을수록 잦다
        close = {f: sum(g[1] for g in self.mob if g[0] == f and g[3] <= self.t) for f in near if b.foe[f]["melee"]}
        many = sum(close.values())
        for h in here:
            if h.state != "hero" or not self.front or h.car > 0:
                continue
            if h.trap <= 0 and many >= 4 and self.rng.random() < SLIP * min(1, many / 20) * max(.2, 1.8 - self.skill * self.luck) * min(1, self.front):
                h.trap = 3.0
            if many == 0:
                h.trap = 0.0
            if h.trap > 0:
                h.trap -= DT
                f = max(close, key=lambda f: close[f] * b.foe[f]["hit"][h.unit])
                self.wound(h, min(6, close[f]) * b.foe[f]["rate"] * DT * b.foe[f]["hit"][h.unit] * self.shield(h) * self.rng.uniform(.6, 1))
        for h in here:                       # 많이 다치면 구급상자로 뛴다
            if h.state == "hero" and h.car <= 0 and h.hp < h.full * .35 and "kits" in self.uses:
                left = [k for k in self.kits if k not in h.kits]
                if left:
                    h.kits.add(left[0])
                    h.hp, h.away = h.full, 6.0

    def reached(self, foe, kind, h, groups):
        """이 적이 때릴 수 있는 상대인가. 땅만 때리는 적은 나는 유닛을 못 때린다."""
        u = self.d["units"]
        if kind == "troop":
            return any(foe["hit"][t] for t in groups)
        return foe["hit"][self.chief if kind == "chief" else self.prize_unit if kind == "prize" else u["vehicle"] if h.car > 0 else h.unit] > 0

    def wound(self, h, hurt):
        h.hp -= hurt
        if h.hp <= 0 and h.state == "hero":
            h.died, h.bites, h.away, h.goal = h.died + 1, 0.0, 0.0, None
            rule = self.d["death"]
            if rule["as"] == "turn" and (rule["revive"] == "every" or h.turned < rule["returns"]):
                h.state, h.rot, h.hp, h.turned = "risen", rule["seconds"] * SEC or math.inf, self.b.hp[self.d["units"]["risen"]], h.turned + 1
            elif rule["revive"] == "timer" and h.lives:
                h.state, h.rot, h.lives = "wait", rule["seconds"] * SEC, h.lives - 1
            else:
                h.state = "out"

    def gnaw(self, h, groups, turn):
        inf, soldier = self.d["death"], self.d["units"]["soldier"]
        h.rot -= DT
        prey = [t for t in self.troop if t[0] == soldier]
        if "bite" in self.uses and h.turns < inf["returns"] and len(prey) >= inf["bites"] - int(h.bites) and prey:
            before = int(h.bites)
            h.bites += self.b.bite * DT * .7 * self.luck
            for _ in range(int(h.bites) - before):
                if prey:
                    self.troop.remove(prey.pop())
            h.hp -= DT * turn * .55 * sum(self.b.sting.get(t, 0) * n for t, n in groups.items())
        if h.bites >= inf["bites"]:
            h.state, h.turns, h.hp, h.bites = "hero", h.turns + 1, h.full, 0.0
            self.returned += 1
        elif h.hp <= 0 or h.rot <= 0:
            h.state = "out"

    def alone(self, h, foes):
        """물건을 찾으러 간 사람이 그 자리의 적과 혼자 싸운다. 걸린 시간을 낸다."""
        spent = 0.0
        for f, n in foes.items():
            foe = self.b.foe[f]
            speed = self.b.kill.get((h.unit, f), .05) * .9 * self.skill * self.luck
            took = n / max(speed, .01)
            hurt = foe["hit"][h.unit] * foe["rate"] * min(n, 6) / 2 * took * (.5 if foe["melee"] else .7) * max(.5, 1.2 - .35 * self.skill) * self.shield(h)
            spent += took
            h.kills += n
            if h.car > 0:
                h.car -= hurt
            else:
                self.wound(h, hurt)
            if h.state != "hero":
                break
        return spent

    # --- 구역 하나 ---
    def play(self):
        d, last = self.d, len(self.d["sections"]) - 1
        for i, s in enumerate(d["sections"]):
            soldiers = len(self.troop)
            self.fight(i, s)
            if self.lost:
                break
            self.log.append((s["id"], self.took[-1], len(self.troop) - soldiers, max(0, self.chief_hp), [h.state for h in self.team], [round(h.kills) for h in self.team]))
            self.rest(s, i == last)
        return self

    def rest(self, s, over):
        d, b, u = self.d, self.b, self.d["units"]
        when = d["death"]["revive"]
        back = when == "every" and s["revive"] and d["death"]["as"] != "stay"
        for h in self.team:
            if when == "timer" and s["life"]:
                h.lives += s["life"]
                if h.state == "out":
                    h.state, h.rot, h.lives = "wait", d["death"]["seconds"] * SEC, h.lives - 1
            if when == "chapter" and s["revive"] and h.state != "out":
                h.state, h.hp = "hero", h.full
            if h.state != "hero" and back:
                h.state, h.hp = "hero", h.full
            h.away, h.goal = 0.0, None
            if over or h.state != "hero" or not self.skill:
                continue
            offer = [k for k, x in enumerate(d["skills"]) if x["by"].get("offer") == s["id"] and h.unit in x["for"]]
            if offer:
                self.gain(h, self.rng.choice(offer))
            for k, x in enumerate(d["skills"]):
                if x["by"].get("section") == s["id"] or "item" in x["by"] and "item" in self.uses and len(self.log) == 1:
                    self.gain(h, k)
        if s["clear"]:
            self.mob = []
        if "muster" in s:
            self.join(u["soldier"], max(0, s["muster"] - sum(t == u["soldier"] for t, _hp in self.troop)))
        if s["mend"]:
            self.chief_hp = b.hp[self.chief] if self.chief and self.chief_hp > 0 else self.chief_hp
            for one in self.troop:
                one[1] = b.hp[one[0]]
        self.t += rules.DONE_T * rules.TICK

    def fight(self, i, s):
        d, b, kind = self.d, self.b, s["kind"]
        fork, way, leg = next((f for f in d["options"]["forks"] if f["section"] == s["id"]), None), None, b.far["legs"][i]
        if fork:
            way = self.rng.choice("ab")
            leg = b.far["vias"].get((s["id"], way), leg)
            if "gift" in fork["ways"][way]:
                self.join(*fork["ways"][way]["gift"])
        trip = math.dist(s["trip"], s["stop"]) * 1.15 if "trip" in s else leg if kind in ("run", "escort") else 0
        self.t += max(2, (leg - trip) / b.march)
        start, arrive = self.t, self.t + trip / b.march
        self.progress, self.took = {}, self.took + [0.0]
        self.mob = [[f, n, self.t + 3, self.t + 4] for f, n, *_t in self.mob]
        nests, waves = b.far["nests"][i], [w for w in s["waves"] if w[4] in (None, way)]
        self.kits = [k for k in self.kits if k[0] >= i - 1] + [(i, k) for k in range(len(s["kits"]))]
        self.barrels, self.cars = len(s["barrels"]), self.cars + len(s["vehicles"])
        self.heal = 400 * (sum(h.unit == "Terran Medic" for h in self.team) + sum(t == "Terran Medic" for t, _hp in self.troop))
        self.prize_unit = s["guard"]["unit"] if "guard" in s else s["cargo"]["unit"] if "cargo" in s else None
        if self.prize_unit:
            self.prize = self.cargo.get(self.prize_unit, b.hp[self.prize_unit])
        for k, (_x, _y, n, unit) in enumerate(s["people"]) if "people" in self.uses else []:
            h = min((h for h in self.team if h.state == "hero"), key=lambda h: h.away, default=None)
            if h:
                h.away += b.far["people"][i][k] * 1.3 / b.walk[h.cls]
                self.join(unit, n)
        guards = [dict() for _ in s["finds"]]
        for f, count, p in s["sleepers"]:
            n = rules.count(d, count, self.n)
            if kind == "seek":
                k = min(range(len(guards)), key=lambda k: math.dist(s["finds"][k], p))
                if math.dist(s["finds"][k], p) < 11:
                    guards[k][f] = guards[k].get(f, 0) + n
            else:
                self.send(f, n, max(4, math.dist(p, s["stop"]) * 1.2))
        todo = sorted(range(len(guards)), key=lambda k: b.far["finds"][i][k])
        goal, found = s["need"] if kind == "seek" else 0, 0
        for x in [x for x in s["bosses"] if self.n >= x["from"] or not d["headcount"]["on"]]:
            self.send(x["foe"], 1, max(4, math.dist(x["at"], s["stop"]) * 1.2))
        walls = {k: d["stats"][t[0]]["hp"] for k, t in enumerate(s["targets"])}
        road = b.far.get("cargo", {}).get(i, 40)
        for h in self.team:
            h.left = leg if kind == "run" else 0
        sent, round_ = set(), 0
        while True:
            for h in self.team:                    # 버려진 차
                if self.cars and "vehicles" in self.uses and h.state == "hero" and h.car <= 0 and h.away <= 0:
                    h.car, self.cars = b.hp[d["units"]["vehicle"]], self.cars - 1
            clock = (self.t - start) / SEC - round_ * s["loop"]
            if s["loop"] and clock >= s["loop"]:
                round_ += 1
                sent, clock = set(), clock - s["loop"]
            for k, (t, foe, count, spot, _way) in enumerate(waves):
                if k not in sent and clock >= t:
                    sent.add(k)
                    if spot[0] != "#" or int(spot[1:]) in walls:
                        self.send(foe, rules.count(d, count, self.n), 1 if spot[0] == "@" else b.far["targets"][i][int(spot[1:])] if spot[0] == "#" else nests[spot])
            self.step(s)
            hands = [h for h in self.team if h.state == "hero" and h.away <= 0 and self.skill]
            press = min(1, sum(self.near().values()) / 25)
            for h in self.team:
                h.away = max(0.0, h.away - DT)
            if kind == "seek":
                for h in hands:
                    if h.goal is not None:
                        found, h.goal = found + 1, None
                    # 부대가 버틸 만할 때 떠난다
                    if todo and found + sum(x.goal is not None for x in self.team) < goal and (h.hp > .5 * h.full or h.car > 0):
                        h.goal = todo.pop(0)
                        k = h.goal
                        h.away = b.far["finds"][i][k] * 1.5 / b.walk[h.cls] + self.alone(h, guards[k])
                        if h.state != "hero":
                            todo.append(k)
                            h.goal, h.away = None, 0.0
            elif kind == "raze" and walls:         # 떼가 뜸할 때 건물을 때린다. 부대는 가까운 것만 때린다
                k = min(walls, key=lambda k: b.far["targets"][i][k])
                name, close = s["targets"][k][0], b.far["targets"][i][k] < 14
                hurt = sum(b.wreck.get((d["units"]["vehicle"] if h.car > 0 else h.unit, name), 0) for h in hands) * self.skill
                hurt += close * sum(b.wreck.get((t, name), 0) for t, _hp in self.troop) * .5 + close * b.wreck.get((self.chief, name), 0) * (self.chief_hp > 0)
                walls[k] -= hurt * DT * (1 - .75 * press) * .8
                walls = {k: v for k, v in walls.items() if v > 0}
            elif kind == "escort":
                pushed = 1 if not s["cargo"]["push"] else (.9 if self.skill >= 1 else .6) if hands else 0
                road -= b.pace[self.prize_unit] * DT * pushed
            elif kind == "run":
                for h in hands:
                    h.left -= b.walk[h.cls] * DT * (1 - .5 * press) * min(1, .55 + .4 * self.skill)
            self.took[-1] = self.t - start
            self.judge(s, start)
            if self.lost:
                return
            arrived, left = self.t >= arrive, sum(g[1] for g in self.mob)
            if (kind == "march" and arrived and (s["end"] == "arrive" or len(sent) == len(waves) and (left <= 3 or clock > rules.limit(s) / rules.CLOCK))
                    or kind == "seek" and found >= goal or kind == "hold" and self.t - start >= s["seconds"] * SEC
                    or kind == "boss" and not any(g[0] in {x["foe"] for x in s["bosses"]} for g in self.mob)
                    or kind == "raze" and not walls or kind == "escort" and road <= 0 or kind == "run" and self.home(s, start)):
                break
        if "cargo" in s:
            self.cargo[self.prize_unit] = self.prize
        self.prize_unit = None

    def home(self, s, start):
        """달리기: 쓰러지지 않은 사람이 모두 들어왔나. 시간이 다 되면 late 대로."""
        out = [h for h in self.team if h.state == "hero" and h.left > 0]
        if self.t - start < s["seconds"] * SEC:
            return not out and any(h.state == "hero" for h in self.team)
        if s["late"] == "lose" and out:
            self.lost = f"{s['id']} 늦음"
        for h in out:
            h.state = "out"
        if not self.lost and not any(h.state == "hero" for h in self.team):
            self.lost = f"{s['id']} 전멸"
        return True

    def judge(self, s, start):
        below = self.d["lose"]["below"]
        if self.d["lose"]["commander"] and self.chief_hp <= 0:
            self.lost = f"{s['id']} 대장"
        elif self.prize_unit and self.prize <= 0:
            self.lost = f"{s['id']} 지킬 것"
        elif below and sum(t == below[0] for t, _hp in self.troop) < below[1]:
            self.lost = f"{s['id']} 부대"
        elif not any(h.state in ("hero", "risen", "wait") for h in self.team):
            self.lost = f"{s['id']} 전멸"
        elif self.t - start > STUCK:
            self.lost = f"{s['id']} 못 끝냄"


def _batch(job):
    d, stats, far, style, people, seeds = job
    book, out, n = Book(d, stats, far), [], len(d["sections"])
    for seed in seeds:
        g = Game(book, people, style, seed).play()
        full = book.hp[g.chief] if g.chief else 1
        out.append({"win": not g.lost, "why": g.lost, "min": g.t / 60, "died": sum(h.died for h in g.team) / people, "back": g.returned, "deaths": sum(h.died for h in g.team),
                    "troop": len(g.troop), "score": (len(g.log) + (max(0, g.chief_hp) / full + min(1, len(g.troop) / 12)) / 2 * (not g.lost)) / n,
                    "took": g.took, "kills": sum(h.kills for h in g.team) / people})
    return style, people, out


def guess(d) -> dict:
    """땅을 그리지 않았을 때 쓰는 거리. 직선거리의 1.25배."""
    def far(a, b):
        return math.dist(a[:2], b[:2]) * 1.25
    out, prev, carry = {"legs": [], "nests": [], "finds": [], "people": [], "targets": [], "vias": {}, "cargo": {}}, d["camp"]["army"], {}
    for i, s in enumerate(d["sections"]):
        out["legs"].append(far(prev, s["stop"]))
        out["nests"].append({n: far(p, s["stop"]) for n, p in s["nests"].items()})
        out["targets"].append([far(t[1:], s["stop"]) for t in s["targets"]])
        for key in ("finds", "people"):
            out[key].append([far(p, s["stop"]) for p in s[key]])
        if "cargo" in s:
            out["cargo"][i] = far(s["cargo"].get("at") or carry.get(s["cargo"]["unit"], prev), s["stop"])
            carry[s["cargo"]["unit"]] = s["stop"]
        for f in d["options"]["forks"]:
            if f["section"] == s["id"]:
                out["vias"].update({(s["id"], k): far(prev, w["via"]) + far(w["via"], s["stop"]) for k, w in f["ways"].items()})
        prev = s["stop"]
    return out


def measure(d, stats, far=None, games=60, styles=None, workers=2) -> dict:
    """(방식, 인원) → 판의 목록. 제대로와 구경만은 혼자, 절반, 가득에서 모두 재고 나머지는 절반에서 잰다."""
    far, (one, half, full) = far or guess(d), sizes(d)
    jobs = []
    for style in styles or STYLES:
        key = style.split(" ")[0]
        if style.endswith("없이") and not any(s[key] for s in d["sections"]):
            continue
        for n in dict.fromkeys((one, half, full)) if style in (MAIN[0], MAIN[3]) else (half,):
            jobs.append((d, stats, far, style, n, range(games if style in MAIN[:1] else max(12, games // 2))))
    with ProcessPoolExecutor(workers) as pool:
        return {(style, n): out for style, n, out in pool.map(_batch, jobs)}


def sizes(d) -> tuple[int, int, int]:
    """난이도를 재는 세 인원: 혼자, 절반, 가득."""
    return 1, (d["players"] + 1) // 2, d["players"]


def mean(rows, key):
    return sum(r[key] for r in rows) / len(rows)


def reasons(rows) -> list[tuple[str, float]]:
    why = {}
    for r in rows:
        if r["why"]:
            why[r["why"]] = why.get(r["why"], 0) + 1 / len(rows)
    return sorted(why.items(), key=lambda x: -x[1])


def report(d, table) -> str:
    out = ["[모의] 이긴 비율 / 걸린 분 / 한 사람이 죽은 수 / 킬 / 남은 병사 / 많이 진 곳"]
    for (style, n), rows in sorted(table.items(), key=lambda x: list(STYLES).index(x[0][0])):
        most = ", ".join(f"{k} {v:.0%}" for k, v in reasons(rows)[:3])
        out.append(f"  {n}명 {style:12s} {mean(rows, 'win'):4.0%}  {mean(rows, 'min'):4.1f}분  죽음 {mean(rows, 'died'):.1f}  킬 {mean(rows, 'kills'):3.0f}  병사 {mean(rows, 'troop'):.0f}  {most}")
    rows = [r for r in table.get((MAIN[0], sizes(d)[1]), []) if len(r["took"]) == len(d["sections"])]
    if rows:
        out.append("  구역마다 싸운 초: " + ", ".join(f"{s['id']} {sum(r['took'][i] for r in rows) / len(rows):.0f}" for i, s in enumerate(d["sections"])))
    return "\n".join(out)


FIX = {"대장": "앞 구역에 mend 를 켜거나 muster 와 people 을 늘리고 떼를 줄이세요", "지킬": "지킬 것의 hp 를 올리거나 떼를 나눠 보내세요", "부대": "lose.below 를 낮추거나 army 를 늘리세요",
       "전멸": "kits 를 놓거나 heroes 의 hp 를 올리세요", "못": "need, 보스의 hp, 부술 건물의 hp 를 낮추세요", "늦음": "seconds 를 늘리거나 길을 줄이세요"}


def judge(d, table) -> tuple[list[str], list[str]]:
    """(거절할 것, 알려 줄 것)"""
    bad, note, (one, half, full) = [], [], sizes(d)
    rows, (low, high), say = table[MAIN[0], half], WIN[d["level"]], form.LEVELS[d["level"]]
    wins = {n: mean(table[MAIN[0], n], "win") for n in dict.fromkeys((one, half, full))}
    win = wins[half]
    for n, got in wins.items():
        worst = reasons(table[MAIN[0], n])[0][0] if reasons(table[MAIN[0], n]) else ""
        if "level" not in d["bend"] and got < low:
            spot, _, how = worst.partition(" ")
            bad.append(f"sections[{spot}]: {n}명이 제대로 해도 {got:.0%} 이깁니다. level 이 {say} 이면 {low:.0%}~{high:.0%} 입니다. 여기서 가장 많이 집니다({how}). {FIX.get(how.split(' ')[0], '')}. "
                       + ("혼자만 어려우면 waves 의 수를 줄이고 headcount.grow 를 올리세요" if n == one else "여럿이 어려우면 headcount.grow 를 줄이세요"))
        elif "level" not in d["bend"] and got > high:
            bad.append(f"sections.waves: {n}명이 {got:.0%} 이깁니다. level 이 {say} 이면 {low:.0%}~{high:.0%} 입니다. " + ("waves 의 수를 늘리세요" if n == one else "headcount.grow 를 올리거나 뒤쪽 구역의 떼를 늘리세요"))
        if got == 0:
            bad.append(f"sections: {n}명으로는 한 판도 못 이겼습니다. 깰 길이 있어야 합니다")
        long = mean([r for r in table[MAIN[0], n] if r["win"]] or table[MAIN[0], n], "min")
        if not d["minutes"][0] <= long <= d["minutes"][1]:
            bad.append(f"minutes: {n}명이 끝까지 {long:.1f}분 걸립니다. 바란 것은 {d['minutes'][0]}~{d['minutes'][1]}분입니다. 구역 수나 seconds, 떼의 간격을 고치거나 minutes 를 고치세요")
        idle = table[MAIN[3], n]
        lazy = sum(r["win"] or r["why"].endswith("못 끝냄") for r in idle) / len(idle)       # 못 끝냈어도 부대가 끝없이 버틴 것은 센다
        if lazy > IDLE:
            bad.append(f"army, sections.waves: {n}명이 아무것도 안 해도 {lazy:.0%} 이기거나 끝없이 버팁니다. 부대를 줄이거나 떼를 늘려 사람이 할 일을 만드세요")
    if d["headcount"]["on"] and "level" not in d["bend"] and one < half and wins[one] > max(wins[half], wins[full]) + .1:
        bad.append(f"headcount: 혼자({wins[one]:.0%})가 여럿일 때({wins[half]:.0%}, {wins[full]:.0%})보다 쉽습니다. waves 의 수를 늘리고 grow 를 줄이세요")
    for style, top, what in (("숨기만", .3, "부대 뒤에 숨기만 해도"), ("대충", win * .9, "아무것도 안 쓰고 앞에 서기만 해도")):
        got = mean(table[style, half], "win")
        if got > top and d["level"] != "easy":
            note.append(f"{what} {got:.0%} 이깁니다. 고를 것이 뜻이 있는지 보세요")
    if d["death"]["as"] == "turn":
        died, back = sum(r["deaths"] for r in rows), sum(r["back"] for r in rows)
        note.append(f"한 사람이 한 판에 {mean(rows, 'died'):.1f}번 죽고, 좀비가 된 뒤 {back / max(1, died):.0%} 가 물어서 돌아옵니다")
    kills = mean(rows, "kills")
    note += [f"skills[{i}]: {s['by']['kills']}킬에 배우는데 한 사람이 한 판에 {kills:.0f}킬쯤 합니다. 거의 못 배웁니다" for i, s in enumerate(d["skills"]) if s["by"].get("kills", 0) > kills]
    for (style, _n), got in table.items():
        if style.endswith("없이") and mean(rows, "score") - mean(got, "score") < .005:
            note.append(f"sections.{style.split(' ')[0]}: 안 써도 결과가 거의 같습니다. 어려운 구역에 놓거나 효과를 키우면 고를 것이 됩니다")
    full = [r for r in rows if len(r["took"]) == len(d["sections"])]
    for i, s in enumerate(d["sections"]):
        took = sum(r["took"][i] for r in full) / max(1, len(full))
        if full and s["kind"] == "boss" and took < 25:
            note.append(f"{s['id']}: 보스가 {took:.0f}초 만에 죽습니다")
        if full and took < 8:
            note.append(f"{s['id']}: {took:.0f}초 만에 끝납니다")
    return bad, note


def main():
    import argparse

    import recipe
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--games", type=int, default=40)
    ap.add_argument("--log", action="store_true", help="한 판을 구역마다 적는다")
    ap.add_argument("--people", type=int, help="--log 에서 몇 명이 하나. 안 적으면 절반")
    args = ap.parse_args()
    d, stats = form.expand(form.load(args.design)), recipe.unit_stats()
    if args.log:
        n = args.people or sizes(d)[1]
        g = Game(Book(d, stats, guess(d)), n, "제대로", 1).play()
        print(f"{n}명: {'이김' if not g.lost else '짐 ' + g.lost} {g.t / 60:.1f}분")
        for name, took, change, chief, states, kills in g.log:
            print(f"  {name:10s} {took:4.0f}초  병사 {change:+d}  대장 {chief:.0f}  {' '.join(states)}  킬 {kills}")
        return
    table = measure(d, stats, None, args.games)
    bad, note = judge(d, table)
    print(report(d, table))
    print("\n".join("- " + x for x in bad) or "난이도 통과")
    print("\n".join("  알림: " + x for x in note))


if __name__ == "__main__":
    main()
