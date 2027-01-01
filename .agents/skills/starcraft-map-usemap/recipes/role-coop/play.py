#!/usr/bin/env python3
"""설계를 여러 번 놀아 보고 고른 난이도에 맞는지 잰다. 규칙은 진짜 트리거 글이 돌리고, 사람은 여기 적은 버릇대로 움직인다.

버릇은 서툰 편이다. 거점은 돈이 되는 대로 뽑아 모아 보내고, 영웅은 다치면 여관으로 물러나고 가스가 모이면 강화한다.
게임이 아니므로 숫자는 견주는 데만 쓴다. 난이도는 설계의 crew(자리의 절반쯤)로 맞추고, 혼자와 가득 찬 인원도 함께 잰다.
"""
from __future__ import annotations

import math
import statistics

import design as D
import rules
import world as W

MINE, SUCK = 0.95, 1.6        # 일꾼 하나가 1초에 캐는 미네랄과 가스
SUPPLY = {"Terran Command Center": 10, "Terran Supply Depot": 8, "Protoss Nexus": 9, "Protoss Pylon": 8, "Zerg Hatchery": 1, "Zerg Overlord": 8}


class Player:
    def __init__(self, w, who, plan):
        self.w, self.who, self.plan = w, who, plan
        self.queue, self.state, self.peak, self.since, self.out, self.dodged = [], "gather", 0, 0, 0, set()

    @property
    def role(self):
        return self.w.dead.get((self.who, self.w.var["role"]), 0)

    def mine(self, test=lambda u: True):
        return [u for u in self.w.units if u.owner == self.who and test(u)]

    def val(self, name):
        return self.w.dead.get((W.P8, self.w.var[name]), 0)

    def zone(self):
        return self.w.d["zones"][max(1, self.val("front")) - 1]

    def aim(self, z):
        """그 구역에서 목표가 있는 자리."""
        w = self.w
        unit = z["goal"].get("raze") or ("boss" in z["goal"] and z["boss"]["unit"])
        spots = [(u.x, u.y) for u in w.units if u.owner == W.P8 and u.s.name == unit and (w.inside(u, f"zone {z['id']}") or unit != z["goal"].get("raze"))] if unit else []
        return spots[0] if spots else w.centre(f"boss {z['id']}")

    def send(self, units, mode, where):
        x, y = self.w.centre(where) if isinstance(where, str) else where
        for u in units:
            if u.mode == "dodge":
                continue
            if u.goal is None or math.dist(u.goal, (x, y)) > 100 or u.mode != mode:
                self.w.order(u, mode, x, y)

    def build(self, name, spec, where):
        ore, gas = spec.get("ore", 0), spec.get("gas", 0)
        if self.w.ore.get(self.who, 0) < ore or self.w.gas.get(self.who, 0) < gas:
            return False
        self.w.ore[self.who] -= ore
        self.w.gas[self.who] = self.w.gas.get(self.who, 0) - gas
        self.queue.append([self.w.now + spec["seconds"], name, where])
        return True

    def finish(self):
        for job in [j for j in self.queue if self.w.now >= j[0]]:
            self.queue.remove(job)
            x, y = self.w.centre(job[2])
            self.w.make(self.who, job[1], x + self.w.rng.uniform(-90, 90), y + self.w.rng.uniform(-60, 60))

    def have(self, name, coming=True):
        return self.w.count(self.who, name) + coming * sum(j[1] == name for j in self.queue)

    def room(self):
        have = sum(SUPPLY.get(u.s.name, 0) for u in self.mine())
        used = sum(self.w.stats[u.s.name]["supply"] for u in self.mine()) + sum(self.w.stats[j[1]]["supply"] for j in self.queue)
        return min(200, have) - used / 2

    def rest_at(self, key, spare):
        """낫는 곳: 나를 고쳐 주고 돈이 되는 여관. 없으면 spare."""
        w = self.w
        good = [f"inn {i['id']}" for n, i in enumerate(w.d["inns"], 1) if key in i["for"] and ("base" not in i or self.val(f"inn {n}")) and w.ore.get(self.who, 0) >= i.get("price", 0)]
        return good or [spare]

    def alarm(self, bases, air=True):
        """그 거점에 적이 넷 넘게 들어왔으면 한가운데에서 가장 가까운 적의 자리."""
        w = self.w
        for i in bases:
            foes = [(u.x, u.y) for u in w.units if u.owner == W.P8 and u.s.men and (air or not u.s.air) and w.inside(u, f"base {i}")]
            if len(foes) > 3:
                return min(foes, key=lambda c: math.dist(c, w.centre(f"hall {i}")))

    def dodge(self):
        """떨어질 자리를 알려 주면 셋 가운데 둘쯤은 비켜선다."""
        w = self.w
        for n, (_, z, t) in enumerate(D.tricks(w.d), 1):
            if t["kind"] != "strike":
                continue
            if not self.val(f"hop {n}"):
                self.dodged.discard(n)
            elif n not in self.dodged:
                self.dodged.add(n)
                x, y = w.centre(f"omen {n}")
                for u in self.mine(lambda u: u.s.men and w.inside(u, f"omen {n}")):
                    if w.rng.random() < .67:
                        far = t["size"] * 16 + 60
                        w.order(u, "move", u.x + (far if u.x >= x else -far), u.y)

    def army(self, men, size, home, inn):
        """모이면 구역 어귀에서 컴퓨터 부대와 만나 함께 들어가고, 많이 줄면 돌아와 다시 모은다."""
        w, z = self.w, self.zone()
        if self.state == "gather":
            self.send(men, "attack", home)
            ready = sum(math.dist((u.x, u.y), w.centre(home)) < 500 for u in men)
            if self.since == 0 or not men:
                self.since = w.now
            if ready >= size or ready >= 3 and w.now - self.since > 120:      # 정한 수가 안 모여도 2분이면 나간다
                self.state, self.peak, self.out, self.since = "join", len(men), z["id"], w.now
        elif self.state == "join":
            self.send(men, "attack", f"rally {z['id']}")
            near = sum(math.dist((u.x, u.y), w.centre(f"rally {z['id']}")) < 300 for u in men)
            if len(men) < self.peak * .5 or z["id"] != self.out:
                self.state, self.since = "heal", w.now
            elif near * 2 > len(men) and (w.count(W.P7, "Men", f"rally {z['id']}") >= 8 or w.now - self.since > 100) or w.now - self.since > 200:
                self.state = "go"
        elif self.state == "go":
            self.peak = max(self.peak, len(men))
            if len(men) < self.peak * .5 or z["id"] != self.out:
                self.state, self.since = "heal", w.now
            else:
                self.send(men, "attack", self.aim(z))
        else:
            self.send(men, "move", inn)
            if w.now - self.since > 45:
                self.state, self.since = "gather", w.now

    # -- 거점 ----
    def base(self, b):
        w, i, tier = self.w, b["id"], self.val("tier")
        hall, worker, house, gas, *_ = D.RACES[b["race"]]
        folk, m = [u for u in self.mine(lambda u: u.s.name == worker)], b.get("mine")
        if m and self.have(hall, False):
            suck = min(3 if w.gas.get(self.who, 0) < 300 else 1, len(folk) // 4) if self.have(gas, False) else 0
            w.ore[self.who] = w.ore.get(self.who, 0) + MINE * min(len(folk) - suck, 2 * m["patches"])
            w.gas[self.who] = w.gas.get(self.who, 0) + SUCK * suck
        if self.plan.get("idle"):
            return
        lead = {s["unit"] for s in (b.get("leader"), D.heir(b)) if s}
        men = self.mine(lambda u: u.s.men and u.s.name not in {worker, "Zerg Overlord"} | lead)
        troops, makes, spent = [u for u, s in b["troops"].items() if s.get("damage")], D.built(b), False
        if m and self.have(worker) < min(2 * m["patches"] + 3, 19) and not any(j[1] == worker for j in self.queue):
            self.build(worker, m["worker"], f"hall {i}")
        if self.room() < 6 and "ore" in b["buildings"].get(house, {}) and sum(j[1] == house for j in self.queue) < 2:
            self.build(house, b["buildings"][house], f"yard {i}")
            spent = True
        if not spent and m:
            for unit in troops:
                chain, line = [], [x for x in ([gas] if b["troops"][unit].get("gas") else []) + D.needs(unit)]
                while line:                      # 요구 건물의 요구 건물부터
                    x = line.pop()
                    if x not in chain:
                        chain.append(x)
                        line += D.wants(x)
                for x in reversed(chain):
                    if x in makes and not self.have(x) and all(self.have(y, False) for y in D.wants(x)) and (unit == troops[0] or self.have(worker) >= 13):
                        self.build(x, b["buildings"][x], f"hall {i}")
                        spent = True
                        break
                if spent:
                    break
        for inn in w.d["inns"]:                  # 여관이 없으면 짓는다
            x = inn["unit"]
            if not spent and inn.get("base") == i and x in makes and not self.have(x) and all(self.have(y, False) for y in D.wants(x)):
                self.build(x, b["buildings"][x], f"yard {i}")
                spent = True
        if not spent:
            for unit in sorted(troops, key=lambda u: -b["troops"][u]["ore"] * (w.rng.random() < .6)):
                make = D.maker(unit)
                line = sum(j[1] in troops and D.maker(j[1]) == make for j in self.queue)
                if all(self.have(x, False) for x in D.needs(unit)) and line < self.have(make, False) * (2 if make == "Zerg Hatchery" else 1) and self.room() >= 2:
                    self.build(unit, b["troops"][unit], f"yard {i}")
            first = D.maker(troops[0])
            if first in makes and w.ore.get(self.who, 0) > 250 and self.have(first) < 4:
                self.build(first, b["buildings"][first], f"hall {i}")
        dear, spot = any(x.get("hall") == i for x in w.d["lose"]), self.alarm([i])      # 부서지면 지는 거점은 더 많이 남긴다
        stay = [u for u in men if w.inside(u, f"base {i}")][:99 if spot else 6 + 4 * tier if dear else 2 + 2 * tier if D.has_hall(b) else 0]
        self.send(stay, "attack", spot or f"yard {i}")
        keep = set(map(id, stay))
        self.army([u for u in men if id(u) not in keep], (10 if m else 4) + (6 if m else 3) * tier, f"yard {i}", self.rest_at(i, f"yard {i}")[0])

    # -- 영웅 ----
    def hero(self):
        w, h = self.w, self.w.d["heroes"]
        c = h["classes"][self.role - rules.HERO - 1]
        body = next(iter(self.mine(lambda u: u.s.name == c["unit"])), None)
        friends = self.mine(lambda u: u.s.men and u.s.name != c["unit"] and u.s.dmg)
        if not body or self.plan.get("idle"):
            return
        part, level = (body.hp + body.sh) / (body.s.hp + body.s.sh), w.level[self.who]
        ups = [(u, top) for u, top in zip(D.upgrades_of(w.stats, c["unit"]), (top for top, _ in D.levels(w.d).values())) if u is not None and level[u] < top]
        if self.plan.get("only") == "armor":    # 방어만 올리는 사람
            ups = [x for x in ups if x[0] == D.upgrades_of(w.stats, c["unit"])[1]]
        first = min(ups, key=lambda x: level[x[0]])[0] if ups else None
        price = h["cost"]["first"] + h["cost"]["step"] * level[first] if ups else 1e9
        rich, lab = w.gas.get(self.who, 0) >= (3 if self.state != "lab" else 1) * price and not self.plan.get("plain"), f"lab {c['id']}"
        spot = self.alarm([x["hall"] for x in w.d["lose"] if "hall" in x], body.s.up) if "survive" in w.d["win"] else None
        if part < .38 or self.state == "rest" and part < .95:
            self.state = "rest"
            self.send([body, *friends], "move", min(self.rest_at("heroes", "home"), key=lambda n: math.dist(w.centre(n), (body.x, body.y))))
        elif rich:
            self.state = "lab"
            self.send([body], "move", lab)
            if w.inside(body, lab):
                w.gas[self.who] -= price
                level[first] += 1
        elif spot:
            self.state = "guard"                 # 버티는 맵에서는 거점이 습격을 받으면 돌아와 막는다
            self.send([body, *friends], "attack", spot)
        else:
            z = self.zone()
            self.state = "hunt"
            if self.out != z["id"]:
                self.out, self.since = z["id"], w.now
            goal = self.aim(z) if w.now - self.since > self.plan.get("wait", 150) or "hold" in z["goal"] else f"nest {z['id']} {1 + int(w.now // 20) % D.spawns(z)}"
            self.send([body, *friends], "attack", goal)

    def think(self):
        self.finish()
        self.dodge()
        role, rows = self.role, D.bases(self.w.d)
        if 1 <= role <= len(rows) and not self.w.dead.get((self.who, self.w.var["exile"]), 0):
            self.base(rows[role - 1])
        elif role > rules.HERO:
            self.hero()


def seat(w, roles):
    """사람을 고른 역할의 비콘에 세운다."""
    for p, role in roles.items():
        for u in w.units:
            if role and u.owner == p and u.s.name == w.d["choose"]["unit"]:
                u.x, u.y = w.centre(f"pad {role}")


def play(design, stats, plan, text, var, roles, seed=0, style=None, limit=6000, log=False):
    """한 판. roles 는 {"Player 1": "town"} 처럼 적는다. 결과를 묶음으로 준다."""
    w = W.World(text, design, stats, plan, {int(p[-1]) for p in roles}, cycles=2, seed=seed)
    w.var = var
    people = [Player(w, p, (style or {}).get(p, {})) for p in roles]
    w.step(1)
    seat(w, roles)
    steps, zones = {}, design["zones"]
    while w.now < limit and not all(p in w.over or p in w.gone for p in roles):
        w.step(2)
        for p in people:
            if p.who not in w.over and p.who not in w.gone:
                p.think()
        for k, z in enumerate(zones, 1):
            if z["id"] not in steps and w.dead.get((W.P8, var[f"done {k}"]), 0):
                steps[z["id"]] = w.now / 60
        if log and int(w.now) % 60 == 0:
            z = people[0].zone()
            boss = next((round(u.hp + u.sh) for u in w.units if "boss" in z and u.s.name == z["boss"]["unit"]), 0)
            halls = [next((round(u.hp + u.sh) for u in w.units if u.s.name == D.hall(b)), 0) for b in D.bases(design) if D.has_hall(b)]
            print(f"{int(w.now) // 60:3}분 {z['id']} 우두머리{boss:6} 회관{halls} P7 {w.count(W.P7, 'Men'):3} P8 {w.count(W.P8, 'Men'):3} | "
                  + " ".join(f"{p.who[-1]}:{p.state[:6]} {w.count(p.who, 'Men')}명 {round(w.ore.get(p.who, 0))}/{round(w.gas.get(p.who, 0))} 킬{w.kills.get(p.who, 0)} L{max(w.level[p.who].values(), default=0)}" for p in people))
    heroes = [p for p in people if p.role > rules.HERO]
    return {"heroes": [sum(w.dead.get((p.who, var["fallen"]), 0) != rules.DEAD for p in heroes), len(heroes)], "won": any(v == "Victory" for v in w.over.values()), "ended": bool(w.over), "minutes": w.now / 60, "steps": steps, "over": dict(w.over), "world": w}


def prepare(design, stats, without=()):
    script = rules.Script(design, stats, cycles=2, without=without)
    return script.build(), script.var


def flat_plan(design, stats):
    """지형 도구 없이 밑그림만으로 만든 자리. 빨리 재 볼 때 쓴다."""
    import terrain
    f = terrain.floor(design)
    wide, high = design["size"]
    grid = [[bool(f[y // 4][x // 4]) for x in range(wide * 4)] for y in range(high * 4)]
    return terrain.layout(design, stats, grid, [[0 if f[y][x] else None for x in range(wide)] for y in range(high)])


# ------------------------------------------------------------------ 재기

_shared = {}


def groups(design) -> list:
    out = [b["id"] for b in D.bases(design)]
    return out + ["heroes"] * bool(D.heroes(design)["classes"])


def table(design, tries) -> list:
    """잴 판의 목록: (묶음, 역할들, 버릇, 뺄 역할, 씨). 견줄 두 묶음은 같은 씨를 쓴다."""
    crew, out = design["difficulty"]["crew"], []
    full = [*[b["id"] for b in D.bases(design)], *[c["id"] for c in D.heroes(design)["classes"]][:D.heroes(design)["seats"]]][:design["players"]]
    idle = 2 * bool(design["lose"] or "survive" in design["win"])      # 지는 길이 없으면 가만히 있는 판은 안 끝난다. 이기지만 않나 본다
    solo = [b["id"] for b in D.bases(design)] + [c["id"] for c in D.heroes(design)["classes"][:1]]
    for t in range(tries):
        out += [("crew", crew, {}, (), 10 * t + s) for s in range(10)]
        for s in range(3):
            out += [(f"-{g}", [r for r in crew if r != g and (g != "heroes" or r in groups(design))], {}, (g,), 10 * t + s) for g in groups(design)]
            if D.heroes(design)["classes"]:
                out.append(("plain", crew, {"plain": True}, (), 10 * t + s))
        out += [("idle", crew[:1], {"idle": True}, (), 10 * t + s) for s in range(idle or 1)]
        out += [(f"solo {who}", [who], {}, (), 10 * t + s) for s in range(2) for who in solo]
        out += [("full", full, {}, (), 10 * t + s) for s in range(6)]
    return [j for j in out if j[1]]


def _start(design, stats, plan):
    _shared.update(design=design, stats=stats, plan=plan, text={})


def _run(job):
    name, roles, style, without, seed = job
    d = _shared["design"]
    if without not in _shared["text"]:
        _shared["text"][without] = prepare(d, _shared["stats"], without)
    text, var = _shared["text"][without]
    r = play(d, _shared["stats"], _shared["plan"], text, var, {f"Player {i}": x for i, x in enumerate(roles, 1)}, seed,
             {f"Player {i}": style for i in range(1, len(roles) + 1)}, limit=60 * (cap(d) if name in ("crew", "plain", "full") or name.startswith("solo") or d["lose"] else d["difficulty"]["minutes"][1]))
    r.pop("world")
    return job, r


def cap(design) -> float:
    """이만큼 지나도 안 끝나면 안 끝난 판으로 친다(분)."""
    return max(design["difficulty"]["minutes"][1] * (2 if design["lose"] else 1.3), 40)


def measure(design, stats, plan, tries=1, workers=2):
    from multiprocessing import get_context
    with get_context("spawn").Pool(workers, _start, (design, stats, plan)) as pool:
        return pool.map(_run, table(design, tries), chunksize=1)


def judge(design, stats, plan, tries=1, notes=None) -> tuple:
    """(거절할 까닭들, 보여 줄 줄들). 고른 난이도와 길이에 맞는지, 가만히 있어도 끝이 나는지만 거절한다. 나머지는 notes 에 알린다."""
    notes, rows, bad = [] if notes is None else notes, {}, []
    for job, r in measure(design, stats, plan, tries):
        rows.setdefault(job[0], []).append(r)
    alone = [r for k, v in rows.items() if k.startswith("solo") for r in v]
    d, long_ = design["difficulty"], cap(design)
    rate = {k: sum(r["won"] for r in v) / len(v) for k, v in rows.items()}
    cost = {k: sum(r["minutes"] if r["won"] else long_ for r in v) / max(.5, sum(r["won"] for r in v)) for k, v in rows.items()}      # 한 번 이기는 데 드는 분
    label = {"crew": f"{len(d['crew'])}명({', '.join(d['crew'])})", "plain": "강화 없이", "full": f"{design['players']}명(가득)", "idle": "가만히 있기", **{f"-{g}": f"{g} 없이" for g in groups(design)}}
    lines = [f"난이도 {d['level']}: 서툰 사람들로 {D.LEVELS[d['level']][0]:.0%}~{D.LEVELS[d['level']][1]:.0%} 이겨야 합니다"]
    for k, v in rows.items():
        wins = [r for r in v if r["won"]]
        at = [f"{z['id']} {statistics.median(r['steps'][z['id']] for r in v if z['id'] in r['steps']):.0f}분({sum(z['id'] in r['steps'] for r in v)}판)" for z in design["zones"] if any(z["id"] in r["steps"] for r in v)]
        lines.append(f"{label.get(k, k.replace('solo ', '혼자 ')):<14} 이김 {len(wins)}/{len(v)}" + (f", 이긴 판 {statistics.median(r['minutes'] for r in wins):.0f}분" if wins else "") + (f" | 끝낸 때 {', '.join(at)}" if at else ""))
    low, high = D.LEVELS[d["level"]]
    if D.heroes(design)["classes"] and (not D.heroes(design)["revive"] or "lives" in D.heroes(design)["revive"]):
        alive, all_ = (sum(r["heroes"][n] for r in rows["crew"]) for n in (0, 1))
        lines.append(f"{label['crew']} 판에서 끝까지 산 영웅 {alive}/{all_}")
    if rate["crew"] > high and not design["lose"]:      # 지는 길이 없으면 시간만 있으면 이긴다. AI 의 습격도 여기에는 없다
        notes.append(f"difficulty: {d['level']} 인데 {rate['crew']:.0%} 이깁니다. 지는 길이 없고 적 본진의 습격도 못 재서 높게 나옵니다. 걸린 시간과 끝까지 산 영웅 수를 보고 맞추세요")
    elif not low <= rate["crew"] <= high:
        way = "낮추" if rate["crew"] < low else "올리"
        bad.append(f"difficulty: {d['level']} 인데 {rate['crew']:.0%} 이깁니다({low:.0%}~{high:.0%} 이어야 함). 막히는 구역의 적과 우두머리, raids.waves 를 {way}거나 level 을 바꾸세요")
    one, all_in = sum(r["won"] for r in alone) / len(alone), rate["full"]
    lines.append(f"혼자 {one:.0%}, {len(d['crew'])}명 {rate['crew']:.0%}, {design['players']}명 {all_in:.0%}")
    for who, x in (("혼자", one), (f"{design['players']}명", all_in)):      # 판 수가 적어 폭을 조금 넓게 본다
        if x < low - .15 or x > high + .15 and design["lose"]:
            bad.append(f"scale: {who} 하면 {x:.0%} 이깁니다({low:.0%}~{high:.0%} 이어야 함). scale.foes 로 나오는 적의 수를 {'줄' if x < low else '늘'}이세요")
    if one > all_in + .25:
        bad.append(f"scale: 혼자({one:.0%})가 {design['players']}명({all_in:.0%})보다 쉽습니다. scale.foes 의 앞쪽을 올리거나 뒤 구역의 수를 줄이세요")
    wins = [r["minutes"] for r in rows["crew"] if r["won"]] or [r["minutes"] for r in rows["crew"]]
    middle = statistics.median(wins)
    if not d["minutes"][0] * .85 <= middle <= d["minutes"][1] * 1.15:
        bad.append(f"difficulty.minutes: 보통 {middle:.0f}분 걸립니다. {d['minutes'][0]}~{d['minutes'][1]}분을 바랐습니다. 우두머리의 hp 나 goal.hold, 구역 수를 고치세요")
    if rate["idle"] > .34:
        bad.append("아무도 안 움직여도 이깁니다. 컴퓨터 부대(stand_in)를 줄이거나 survive 면 습격을 올리세요")
    if design["lose"] and any(not r["ended"] for r in rows["idle"]):
        bad.append(f"아무도 안 움직이면 {long_:.0f}분이 지나도 판이 안 끝납니다. raids.waves 의 마지막 습격을 올리거나 allies.wait 를 줄이거나 lose 에 minutes 를 더하세요")
    if any(not r["ended"] for k, v in rows.items() if k.startswith("solo") for r in v):
        notes.append(f"혼자 하면 {long_:.0f}분 안에 안 끝나는 판이 있습니다")
    if "roles" not in design.get("bend", {}):
        for g in groups(design):
            if f"-{g}" in cost and cost[f"-{g}"] < 1.15 * cost["crew"]:
                notes.append(f"{g} 역할이 통째로 없어도 비슷하게 이깁니다({cost[f'-{g}'] / cost['crew']:.2f}배 걸림). 그 역할만 할 수 있는 일이 있는지 보세요")
    if "plain" in cost and cost["plain"] < 1.1 * cost["crew"]:
        notes.append(f"강화를 안 해도 비슷합니다({cost['plain'] / cost['crew']:.2f}배 걸림). heroes.gas 를 올리거나 cost 를 내리고, 뒤 구역의 armor 를 보세요")
    return bad, lines
