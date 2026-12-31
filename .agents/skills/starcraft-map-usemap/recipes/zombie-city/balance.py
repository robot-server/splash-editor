"""난이도 모의. 여러 방식으로 끝까지 놀아 보고, 너무 쉬운 설계와 못 깨는 설계를 모두 거른다.

    python3 balance.py 설계.json [--games 60] [--log]      # 지형을 그리지 않고 직선거리로 어림한다. 수치를 고칠 때 빠르다

유닛 하나하나의 자리는 없다. 부대 둘레에 붙은 적과 오는 중인 적을 세고, 때리고 맞는 양을 0.5초마다 셈한다. 솜씨는 판마다
흔들리는 수 하나로 어림한다. 그래서 방식끼리, 인원끼리 견주는 데 쓰고, 게임에서의 체감은 따로 확인해야 한다.
피해는 방어를 뺀 뒤 피해 종류와 상대 크기의 배율을 곱한 값이다(cast.hit).
"""
from __future__ import annotations

import math
import random
from concurrent.futures import ProcessPoolExecutor

import cast
import rules

DT = .5
SEC = .672                                   # 화면 시계 1초의 실제 초
PIX = 23.81 / 32                             # 속도 1 이 1초에 가는 타일
# 방식: 솜씨, 앞에 서는 정도, 쓰는 것
ALL = frozenset(("kits", "barrels", "vehicles", "people", "bite", "back"))
STYLES = {
    "제대로": (1.0, 1.0, ALL),
    "대충": (.75, 1.35, frozenset(("bite",))),
    "숨기만": (.45, .3, frozenset(("back",))),
    "구경만": (0, 0, frozenset()),
    "차 없이": (1.0, 1.0, ALL - {"vehicles"}),
    "연료통 없이": (1.0, 1.0, ALL - {"barrels"}),
    "구급 없이": (1.0, 1.0, ALL - {"kits"}),
    "시민 없이": (1.0, 1.0, ALL - {"people"}),
    "안 물기": (1.0, 1.0, ALL - {"bite"}),
}
MAIN = ("제대로", "대충", "숨기만", "구경만")
PARTS = {"차 없이": ("vehicles", "vehicles"), "연료통 없이": ("barrels", "barrels"), "구급 없이": ("kits", "kits"), "시민 없이": ("people", "people")}
WIN = (.6, .985)                             # 제대로 할 때
LAZY = {"대충": .5, "숨기만": .25, "구경만": .05}
MINUTES = (7, 30)
SLIP = .03                                   # 0.5초마다 둘러싸일 확률의 바탕
BOSS = 40                                    # 보스 구역의 가장 짧은 싸움(실제 초)
FIGHT = (15, 330)                            # 구역 하나의 싸움(실제 초)


class Book:
    """설계에서 한 번만 셈해 두는 값."""

    def __init__(self, d, stats, far):
        self.d, self.far, u = d, far, d["units"]
        self.side = {u["hero"], u["soldier"], u["commander"], u["vehicle"], u["risen"], *d["army"], *(s["guard"]["unit"] for s in d["sections"] if "guard" in s)}
        self.foe = {}
        for f, name in d["foes"].items():
            row = stats[name]
            self.foe[f] = {"hp": d["stats"][name]["hp"], "pace": cast.pace(stats, name) * PIX, "melee": cast.reach(stats, name) < 64, "air": row["flyer"],
                           "small": f in d["small"], "rate": cast.rate(stats, name), "hit": {t: cast.hit(d, stats, name, t) for t in self.side}}
        self.kill = {}
        for t in self.side:
            row = cast.barrel_gun(stats, t)
            for f, name in d["foes"].items():
                if not cast.guns(stats, t) or self.foe[f]["air"] and row["air_weapon"] >= 130:
                    continue
                shots = math.ceil(d["stats"][name]["hp"] / cast.hit(d, stats, t, name))
                self.kill[t, f] = cast.rate(stats, t) / shots * (1.5 if row["splash_outer"] else 1)
        s = u["soldier"]
        self.bite = cast.rate(stats, u["risen"]) * cast.hit(d, stats, u["risen"], s) / d["stats"][s]["hp"]
        self.sting = {t: cast.rate(stats, t) * cast.hit(d, stats, t, u["risen"]) for t in d["army"] if cast.guns(stats, t)}
        self.walk = cast.pace(stats, u["hero"]) * PIX
        self.march = min(cast.pace(stats, u["commander"]), 4) * PIX
        self.hp = {t: d["stats"][t]["hp"] for t in self.side}


class Hero:
    def __init__(self, book):
        self.hp, self.state, self.car, self.kills, self.away = book.hp[book.d["units"]["hero"]], "hero", 0.0, 0.0, 0.0
        self.kits, self.turns, self.bites, self.rot, self.died, self.clock, self.goal, self.trap = set(), 0, 0.0, 0.0, 0, {}, None, 0.0


class Game:
    def __init__(self, book, people, style, seed):
        self.b, self.d, self.n, self.rng = book, book.d, people, random.Random(seed)
        self.skill, self.front, self.uses = STYLES[style]
        self.luck = self.rng.gauss(1, .1)
        u = self.d["units"]
        self.team = [Hero(book) for _ in range(people)]
        self.boss_hp = book.hp[u["commander"]]
        self.boss_max = self.boss_hp
        self.troop = [[t, book.hp[t]] for t, n in self.d["army"].items() for _ in range(n)]
        self.mob, self.t, self.log, self.returned, self.lost, self.guard, self.took = [], 0.0, [], 0, "", None, []
        self.barrels, self.cars, self.used = [], 0, {"barrels": 0, "vehicles": 0, "kits": 0, "people": 0}
        self.progress = {}

    # 떼: [적, 수, 언제 사거리에 드나, 언제 붙나]
    def send(self, foe, count, tiles):
        base, per = count
        n = base + per * self.n
        if n:
            f = self.b.foe[foe]
            t = self.t + max(0, tiles - 5) / f["pace"]
            self.mob.append([foe, n, t, t + (4 / f["pace"] if f["melee"] else 0)])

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
        b, d, u, near = self.b, self.d, self.d["units"], self.near()
        here = [h for h in self.team if h.state == "hero" and h.away <= 0]
        # 부대가 쏜다. 좀비가 된 사람이 옆에 있으면 일부가 그쪽을 쏜다
        risen = [h for h in self.team if h.state == "risen"]
        total = sum(near.values())
        turn = 0 if not risen else (.45 if total else .9)
        groups = {}
        for t, _hp in self.troop:
            groups[t] = groups.get(t, 0) + 1
        for t, n in groups.items():
            self.shoot(t, n, .62 * (1 - turn), near)
        self.shoot(u["commander"], 1, .7 * (1 - turn), near)
        for h in here:
            if self.skill:
                self.shoot(u["vehicle"] if h.car > 0 else u["hero"], 1, .85 * self.skill, near, h)
            if h.car > 0:
                for f in d["small"]:
                    if near.get(f, 0) >= 3:
                        near[f] -= self.cut(f, int(d["vehicle"]["crush"] / SEC * DT * self.rng.uniform(0, 1.4)))
        self.tricks(here, near)
        self.suffer(section, here, near)
        for h in risen:
            self.gnaw(h, groups, turn / len(risen))

    def tricks(self, here, near):
        d = self.d
        crowd = sum(n for f, n in near.items() if not any(s.get("boss", {}).get("foe") == f for s in d["sections"]))
        w, h_ = d["barrel"]["blast"]
        if self.barrels and "barrels" in self.uses and here and crowd >= 7 and self.rng.random() < .3:
            self.barrels.pop()
            self.used["barrels"] += 1
            left = round(self.rng.uniform(.25, .6) * min(crowd, 28) * min(1.3, w * h_ / 60) * self.skill)
            for f in sorted(near, key=lambda f: -near[f]):
                if any(s.get("boss", {}).get("foe") == f for s in d["sections"]):
                    continue
                k = self.cut(f, min(left, near[f]))
                near[f] -= k
                left -= k
            here[0].away = 1.5
        for h in self.team:
            if h.state != "hero":
                continue
            for k, s in enumerate(d["skills"]):
                if h.kills < s["kills"] or not self.skill:
                    continue
                h.clock[k] = h.clock.get(k, 0) + DT
                if h.clock[k] >= s["every"] * SEC:
                    if s["kind"] == "heal":
                        h.hp, h.clock[k] = self.b.hp[d["units"]["hero"]], 0
                    elif s["kind"] == "sweep":
                        f = next((f for f in d["small"] if near.get(f, 0) > 0), None)
                        if f and h.away <= 0:
                            near[f] -= self.cut(f, s["power"])
                            h.clock[k] = 0
                    else:
                        h.clock[k] = 0

    def shield(self, h):
        """기술로 안 맞는 시간의 몫"""
        return 1 - max((min(1, s["power"] / s["every"]) for s in self.d["skills"] if s["kind"] == "guard" and h.kills >= s["kills"]), default=0)

    def suffer(self, section, here, near):
        b, u = self.b, self.d["units"]
        guard = self.guard is not None
        full = b.hp[u["hero"]]
        targets = [("commander", None, 1.5)] + [("troop", None, 1.0 * len(self.troop))] * bool(self.troop) + ([("guard", None, 2.2)] if guard else [])
        for h in here:
            low = "back" in self.uses and h.car <= 0 and h.hp < full * .45
            targets.append(("hero", h, (4.5 if h.car > 0 else 4) * self.front * (.3 if low else 1)))
        weight = sum(w for _k, _h, w in targets)
        room = 3.2 * (1 + len(self.troop) + len(here) + 2 * guard) + 3
        for f, n in near.items():
            foe = b.foe[f]
            if n <= 0:
                continue
            on = sum(g[1] for g in self.mob if g[0] == f and g[3] <= self.t)
            if foe["melee"]:
                on = min(on, room)
                room -= on
            blows = on * foe["rate"] * DT * self.rng.uniform(.55, 1.0) * .8
            for kind, h, w in targets:
                k = blows * w / weight
                if kind == "commander":
                    self.boss_hp -= k * foe["hit"][u["commander"]]
                elif kind == "guard":
                    self.guard -= k * foe["hit"][section["guard"]["unit"]]
                elif kind == "troop" and self.troop:
                    one = self.troop[0]
                    one[1] -= k * foe["hit"][one[0]]
                    if one[1] <= 0:
                        rest = one[1]
                        self.troop.pop(0)
                        if self.troop:
                            self.troop[0][1] += rest
                elif kind == "hero" and h.state == "hero":
                    if h.car > 0:
                        h.car -= k * foe["hit"][u["vehicle"]] * self.shield(h)
                    else:
                        self.wound(h, k * foe["hit"][u["hero"]] * self.shield(h) * (1.15 - .25 * self.skill * self.luck))
        # 실수: 떼에 둘러싸여 3초쯤 여럿에게 한꺼번에 맞는다. 붙은 적이 많을수록, 솜씨가 없을수록 잦다
        close = {f: sum(g[1] for g in self.mob if g[0] == f and g[3] <= self.t) for f in near if b.foe[f]["melee"]}
        many = sum(close.values())
        for h in here:
            if h.state != "hero" or not self.front or h.car > 0:
                continue
            if h.trap <= 0 and many >= 4 and self.rng.random() < SLIP * min(1, many / 20) * (1.8 - self.skill * self.luck) * min(1, self.front):
                h.trap = 3.0
            if many == 0:
                h.trap = 0.0
            if h.trap > 0:
                h.trap -= DT
                f = max(close, key=lambda f: close[f] * b.foe[f]["hit"][u["hero"]])
                self.wound(h, min(6, close[f]) * b.foe[f]["rate"] * DT * b.foe[f]["hit"][u["hero"]] * self.shield(h) * self.rng.uniform(.6, 1))
        # 많이 다치면 구급상자로 뛴다
        for h in here:
            if h.state == "hero" and h.car <= 0 and h.hp < full * .35 and "kits" in self.uses:
                left = [k for k in self.kits if k not in h.kits]
                if left:
                    h.kits.add(left[0])
                    h.hp, h.away = full, 6.0
                    self.used["kits"] += 1

    def wound(self, h, hurt):
        h.hp -= hurt
        if h.hp <= 0:
            h.state, h.died, h.rot, h.bites, h.away = "risen", h.died + 1, self.d["infection"]["seconds"] * SEC, 0.0, 0.0
            h.hp = self.b.hp[self.d["units"]["risen"]]

    def gnaw(self, h, groups, turn):
        inf, soldier = self.d["infection"], self.d["units"]["soldier"]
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
            h.state, h.turns, h.hp = "hero", h.turns + 1, self.b.hp[self.d["units"]["hero"]]
            self.returned += 1
        elif h.hp <= 0 or h.rot <= 0:
            h.state = "out"

    def alone(self, h, foes):
        """물건을 찾으러 간 사람이 그 자리의 적과 혼자 싸운다. 걸린 시간을 낸다."""
        hero, spent = self.d["units"]["hero"], 0.0
        for f, n in foes.items():
            foe = self.b.foe[f]
            speed = self.b.kill.get((hero, f), .05) * .9 * self.skill * self.luck
            took = n / max(speed, .01)
            hurt = foe["hit"][hero] * foe["rate"] * min(n, 6) / 2 * took * (.5 if foe["melee"] else .7) * (1.2 - .35 * self.skill) * self.shield(h)
            spent += took
            h.kills += n
            if h.car > 0:
                h.car -= hurt
            else:
                self.wound(h, hurt)
            if h.state != "hero":
                break
        return spent

    def play(self):
        d, b, u = self.d, self.b, self.d["units"]
        self.kits = []
        fork = d.get("options", {}).get("fork")
        for i, s in enumerate(d["sections"]):
            leg, way = b.far["legs"][i], None
            if fork and fork["section"] == s["id"]:
                way = self.rng.choice("ab")
                leg = b.far["vias"].get(way, leg)
                self.troop += [[u["soldier"], b.hp[u["soldier"]]] for _ in range(fork["ways"][way].get("gift", 0))]
            trip = math.dist(s["trip"], s["stop"]) * 1.15 if "trip" in s else 0
            self.t += max(2, (leg - trip) / b.march)
            start, arrive = self.t, self.t + trip / b.march
            self.mob, self.progress = [], {}
            nests, waves = b.far["nests"][i], [w for w in s["waves"] if len(w) == 4 or w[4] == way]
            self.kits = [k for k in self.kits if k[0] >= i - 1] + [(i, k) for k in range(len(s.get("kits", [])))]
            self.barrels = list(range(len(s.get("barrels", []))))
            self.cars += len(s.get("vehicles", []))
            self.guard = b.hp[s["guard"]["unit"]] if "guard" in s else None
            if "people" in self.uses:
                for k, (_x, _y, n) in enumerate(s.get("people", [])):
                    h = min((h for h in self.team if h.state == "hero"), key=lambda h: h.away, default=None)
                    if h:
                        h.away += b.far["people"][i][k] * 1.3 / b.walk
                        self.troop += [[u["soldier"], b.hp[u["soldier"]]] for _ in range(n)]
                        self.used["people"] += 1
            guards = [dict() for _ in s.get("finds", [])]
            for f, count, p in s.get("sleepers", []):
                n = count[0] + count[1] * self.n
                if s["kind"] == "seek":
                    k = min(range(len(guards)), key=lambda k: math.dist(s["finds"][k], p))
                    if math.dist(s["finds"][k], p) < 11:
                        guards[k][f] = guards[k].get(f, 0) + n
                else:
                    self.send(f, count, max(4, math.dist(p, s["stop"]) * 1.2))
            todo = sorted(range(len(guards)), key=lambda k: b.far["finds"][i][k])
            goal, found = rules.need(s, self.n) if s["kind"] == "seek" else 0, 0
            if s["kind"] == "boss":
                boss = s["boss"]["foe"]
                self.send(boss, [1, 0], max(4, math.dist(s["boss"]["at"], s["stop"]) * 1.2))
                share = s["boss"]["alone"] + (100 - s["boss"]["alone"]) * (self.n - 1) / max(1, d["players"] - 1)
                self.progress[boss] = 1 - share / 100
            sent, round_, soldiers = set(), 0, len(self.troop)
            while True:
                for h in self.team:                    # 버려진 차
                    if self.cars and "vehicles" in self.uses and h.state == "hero" and h.car <= 0 and h.away <= 0:
                        h.car, self.cars = b.hp[u["vehicle"]], self.cars - 1
                        self.used["vehicles"] += 1
                clock = (self.t - start) / SEC - round_ * s.get("loop", 0)
                if "loop" in s and clock >= s["loop"]:
                    round_ += 1
                    sent, clock = set(), clock - s["loop"]
                for k, w in enumerate(waves):
                    if k not in sent and clock >= w[0]:
                        sent.add(k)
                        self.send(w[1], w[2], nests[w[3]])
                self.step(s)
                for h in self.team:
                    h.away = max(0.0, h.away - DT)
                    if s["kind"] == "seek" and self.skill and h.state == "hero" and h.away <= 0:
                        if h.goal is not None:
                            found += 1
                            h.goal = None
                        # 부대가 버틸 만할 때 떠난다
                        if todo and found + sum(x.goal is not None for x in self.team) < goal and (h.hp > .5 * b.hp[u["hero"]] or h.car > 0):
                            h.goal = todo.pop(0)
                            spent = b.far["finds"][i][h.goal] * 1.5 / b.walk + self.alone(h, guards[h.goal])
                            h.away = spent
                            if h.state != "hero":
                                todo.append(h.goal)
                                h.goal, h.away = None, 0.0
                self.took = self.took[:i] + [self.t - start]
                if self.boss_hp <= 0:
                    self.lost = f"{s['id']} 대장"
                elif self.guard is not None and self.guard <= 0:
                    self.lost = f"{s['id']} 건물"
                elif not any(h.state in ("hero", "risen") for h in self.team):
                    self.lost = f"{s['id']} 전멸"
                elif self.t - start > 700:
                    self.lost = f"{s['id']} 못 끝냄"
                if self.lost:
                    return self
                left = sum(g[1] for g in self.mob)
                if s["kind"] == "march" and self.t >= arrive and len(sent) == len(waves) and (left <= 3 or clock > rules.limit(s) / rules.CLOCK):
                    break
                if s["kind"] == "seek" and found >= goal:
                    break
                if s["kind"] == "hold" and self.t - start >= s["seconds"] * SEC:
                    break
                if s["kind"] == "boss" and not any(g[0] == s["boss"]["foe"] for g in self.mob):
                    break
            self.log.append((s["id"], self.t - start, len(self.troop) - soldiers, self.boss_hp / self.boss_max, [h.state for h in self.team], [round(h.kills) for h in self.team]))
            for h in self.team:
                if h.state != "hero":
                    h.state, h.hp = "hero", b.hp[u["hero"]]
                h.away, h.goal = 0.0, None
            want = s["muster"][0] + s["muster"][1] * self.n if "muster" in s else 0
            self.troop += [[u["soldier"], b.hp[u["soldier"]]] for _ in range(want - sum(t == u["soldier"] for t, _hp in self.troop))]
            if s.get("mend"):
                self.boss_hp = self.boss_max
                for one in self.troop:
                    one[1] = b.hp[one[0]]
            self.t += rules.DONE_T * rules.TICK
        return self


def _batch(job):
    d, stats, far, style, people, seeds = job
    book, out = Book(d, stats, far), []
    for seed in seeds:
        g = Game(book, people, style, seed).play()
        last = len(d["sections"])
        out.append({"win": not g.lost, "why": g.lost, "min": g.t / 60, "died": sum(h.died for h in g.team) / people, "back": g.returned, "deaths": sum(h.died for h in g.team),
                    "troop": len(g.troop), "score": (len(g.log) + (max(0, g.boss_hp) / g.boss_max + min(1, len(g.troop) / 12)) / 2 * (not g.lost)) / last,
                    "took": g.took, "kills": sum(h.kills for h in g.team) / people, "used": g.used})
    return style, people, out


def guess(d) -> dict:
    """땅을 그리지 않았을 때 쓰는 거리. 직선거리의 1.25배."""
    def far(a, b):
        return math.dist(a[:2], b[:2]) * 1.25
    out, prev = {"legs": [], "nests": [], "finds": [], "people": [], "vias": {}}, d["camp"]["army"]
    fork = d.get("options", {}).get("fork")
    for s in d["sections"]:
        out["legs"].append(far(prev, s["stop"]))
        out["nests"].append({n: far(p, s["stop"]) for n, p in s["nests"].items()})
        for key in ("finds", "people"):
            out[key].append([far(p, s["stop"]) for p in s.get(key, [])])
        if fork and fork["section"] == s["id"]:
            out["vias"] = {k: far(prev, w["via"]) + far(w["via"], s["stop"]) for k, w in fork["ways"].items()}
        prev = s["stop"]
    return out


def crowds(d) -> list[int]:
    n = d["players"]
    return sorted({1, 2, (n + 1) // 2 + (n > 3), n} & set(range(1, n + 1)))


def measure(d, stats, far=None, games=60, styles=None, workers=2) -> dict:
    far = far or guess(d)
    people = crowds(d)
    jobs = []
    for style in styles or STYLES:
        if style in PARTS and not any(s.get(PARTS[style][1]) for s in d["sections"]):
            continue
        for n in people:
            jobs.append((d, stats, far, style, n, range(games if style in MAIN[:2] else max(12, games // 2))))
    with ProcessPoolExecutor(workers) as pool:
        got = list(pool.map(_batch, jobs))
    return {(style, n): out for style, n, out in got}


def mean(rows, key):
    return sum(r[key] for r in rows) / len(rows)


def report(d, table) -> str:
    out = ["[모의] 방식과 인원마다 이긴 비율 / 걸린 분 / 한 사람이 죽은 수 / 물어서 돌아온 비율 / 킬 / 많이 진 곳"]
    for (style, n), rows in table.items():
        why = {}
        for r in rows:
            if r["why"]:
                why[r["why"]] = why.get(r["why"], 0) + 1
        most = ", ".join(f"{k} {v / len(rows):.0%}" for k, v in sorted(why.items(), key=lambda x: -x[1])[:3])
        back = sum(r["back"] for r in rows) / max(1, sum(r["deaths"] for r in rows))
        out.append(f"  {style:8s} {n}명  {mean(rows, 'win'):4.0%}  {mean(rows, 'min'):4.1f}분  죽음 {mean(rows, 'died'):.1f}  복귀 {back:3.0%}  킬 {mean(rows, 'kills'):3.0f}  병사 {mean(rows, 'troop'):.0f}  {most}")
    n = crowds(d)[0]
    for people in (n, crowds(d)[-1]):
        rows = [r for r in table.get(("제대로", people), []) if len(r["took"]) == len(d["sections"])]
        if rows:
            out.append(f"  구역마다 싸운 초({people}명): " + ", ".join(f"{s['id']} {sum(r['took'][i] for r in rows) / len(rows):.0f}" for i, s in enumerate(d["sections"])))
    return "\n".join(out)


def judge(d, table) -> list[str]:
    bad = []
    for n in crowds(d):
        rows = table["제대로", n]
        win, long = mean(rows, "win"), mean([r for r in rows if r["win"]] or rows, "min")
        why = {}
        for r in rows:
            if r["why"]:
                why[r["why"]] = why.get(r["why"], 0) + 1
        worst = max(why, key=why.get) if why else ""
        if win < WIN[0]:
            spot, _, how = worst.partition(" ")
            fix = {"대장": "mend 를 켜거나 앞 구역의 muster 와 people 을 늘리고 떼를 줄이세요", "건물": "guard 의 hp 를 올리거나 떼를 나눠 보내세요",
                   "전멸": "kits 를 놓거나 hero 의 hp 를 올리세요", "못": "need 나 보스의 hp, alone 을 낮추세요"}.get(how.split()[0] if how else "", "")
            if any(s["id"] == spot and s["kind"] == "boss" for s in d["sections"]):
                fix = "보스의 hp, damage, alone 을 낮추거나 이 구역의 떼를 줄이세요. 부대의 피해 종류가 보스 크기에 잘 듣는지도 --units 로 보세요"
            bad.append(f"sections[{spot}]: {n}명이 제대로 해도 {win:.0%} 만 이깁니다({WIN[0]:.0%} 이상). 여기서 가장 많이 집니다({how}). {fix}. {'혼자일 때는 떼의 바탕 수가, ' if n == 1 else '여럿일 때는 떼의 사람마다 더하는 수가 '}난이도를 정합니다")
        if win > WIN[1] and mean(table["대충", n], "win") > LAZY["대충"] * .8:
            bad.append(f"sections.waves: {n}명이면 거의 늘 이깁니다({win:.0%}). 뒤쪽 구역의 떼를 늘리거나 센 적을 섞으세요")
        for style, top in LAZY.items():
            got = sum(r["win"] or r["why"].endswith("못 끝냄") for r in table[style, n]) / len(table[style, n])     # 물건을 안 찾아 못 끝냈어도 부대가 끝없이 버틴 것은 센다
            if got > top:
                what = {"대충": "아무것도 안 쓰고 앞에 서기만 해도", "숨기만": "부대 뒤에 숨기만 해도", "구경만": "사람이 아무것도 안 해도"}[style]
                bad.append(f"army, sections.waves: {n}명이 {what} {got:.0%} 이기거나 끝없이 버팁니다({top:.0%} 이하). 부대를 줄이거나 떼를 늘려 사람이 할 일을 만드세요")
        if not MINUTES[0] <= long <= MINUTES[1]:
            bad.append(f"sections: {n}명이 끝까지 {long:.0f}분 걸립니다({MINUTES[0]}~{MINUTES[1]}분). 구역 수나 seconds, 떼의 간격을 고치세요")
        full = [r for r in rows if len(r["took"]) == len(d["sections"])]
        for i, s in enumerate(d["sections"]):
            took = sum(r["took"][i] for r in full) / max(1, len(full))
            if full and not FIGHT[0] <= took <= FIGHT[1]:
                bad.append(f"sections[{s['id']}]: {n}명일 때 {took:.0f}초 싸웁니다({FIGHT[0]}~{FIGHT[1]}초). {'떼를 더 넣으세요' if took < FIGHT[0] else '줄이세요. 한곳에 너무 오래 있습니다'}")
            if full and s["kind"] == "boss" and took < BOSS:
                bad.append(f"stats.{d['foes'][s['boss']['foe']]}.hp: {n}명일 때 보스가 {took:.0f}초 만에 죽습니다({BOSS}초 이상). 체력을 올리세요. {'혼자일 때만 그러면 alone 을 올립니다' if n == 1 else ''}")
        if full:
            quiet = [s["id"] for i, s in enumerate(d["sections"]) if s["kind"] == "march" and rules.last_wave(s) < rules.ticks(12)]
            bad += [f"sections[{q}].waves: 12초 안에 떼가 다 나옵니다. 숨 돌릴 틈을 두고 나눠 보내세요" for q in quiet if n == 1]
        if mean(rows, "died") < .1 and win > .9:
            bad.append(f"stats.{d['units']['hero']}.hp: {n}명일 때 거의 안 죽습니다(한 판에 {mean(rows, 'died'):.2f}번). 좀비가 되는 일이 없으면 이 놀이의 절반이 빠집니다")
    both = [r for n in crowds(d) for r in table["제대로", n]]
    died, back = sum(r["deaths"] for r in both), sum(r["back"] for r in both)
    if died >= 20:
        share = back / died
        if share < .12:
            bad.append(f"infection, stats.{d['units']['risen']}: 좀비가 되면 물어서 돌아오는 일이 {share:.0%} 뿐입니다(12% 이상). seconds 나 risen 의 hp, damage 를 올리거나 bites 를 줄이세요")
        if share > .92:
            bad.append(f"infection, stats.{d['units']['risen']}: 좀비가 돼도 {share:.0%} 는 바로 돌아옵니다(92% 이하). 죽어도 잃는 것이 없습니다. bites 를 늘리거나 risen 의 hp 를 낮추세요")
    for style, (key, field) in PARTS.items():
        if (style, 1) not in table:
            continue
        gain = max(mean(table["제대로", n], "score") - mean(table[style, n], "score") for n in crowds(d))
        if gain < .01:
            what = {"vehicles": "차를", "barrels": "연료통을", "kits": "구급상자를", "people": "시민을"}[key]
            bad.append(f"sections.{field}: {what} 안 써도 결과가 같습니다. 어려운 구역으로 옮기거나 효과를 키우세요")
    return bad


def main():
    import argparse

    import recipe
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--games", type=int, default=40)
    ap.add_argument("--log", action="store_true", help="한 판을 구역마다 적는다")
    args = ap.parse_args()
    d, stats = recipe.form.expand(recipe.form.load(args.design)), recipe.unit_stats()
    if args.log:
        for n in crowds(d):
            g = Game(Book(d, stats, guess(d)), n, "제대로", 1).play()
            print(f"{n}명: {'이김' if not g.lost else '짐 ' + g.lost} {g.t / 60:.1f}분")
            for name, took, change, hp, states, kills in g.log:
                print(f"  {name:10s} {took:4.0f}초  병사 {change:+d}  대장 {hp:.0%}  {' '.join(states)}  킬 {kills}")
        return
    table = measure(d, stats, None, args.games)
    print(report(d, table))
    print("\n".join("- " + x for x in judge(d, table)) or "난이도 통과")


if __name__ == "__main__":
    main()
