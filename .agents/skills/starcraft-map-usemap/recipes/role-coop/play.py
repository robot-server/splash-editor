#!/usr/bin/env python3
"""설계를 여러 번 놀아 보고 최소 품질을 잰다. 규칙은 진짜 트리거 글이 돌리고, 사람은 여기 적은 버릇대로 움직인다.

사람 셋의 버릇은 서툰 편이다. 마을은 병사를 모아 보내고, 부족은 번 돈으로 전사를 뽑아 몰려다니고, 영웅은 다치면
여관으로 물러나고 가스가 모이면 강화한다. 게임이 아니므로 숫자는 견주는 데만 쓴다.
"""
from __future__ import annotations

import math
import statistics

import design as D
import rules
import world as W

LIMIT = 100 * 60              # 이만큼 지나도 안 끝나면 못 이긴 것으로 친다
MINE, SUCK = 0.95, 1.6        # 일꾼 하나가 1초에 캐는 미네랄과 가스
SUPPLY = {"Terran Command Center": 10, "Terran Supply Depot": 8, "Protoss Nexus": 9, "Protoss Pylon": 8, "Zerg Hatchery": 1, "Zerg Overlord": 8}


class Player:
    def __init__(self, w, who, plan):
        self.w, self.who, self.plan = w, who, plan
        self.queue, self.state, self.peak, self.since, self.out = [], "gather", 0, 0, 0

    @property
    def role(self):
        return self.w.dead.get((self.who, self.w.var["role"]), 0)

    def mine(self, test=lambda u: True):
        return [u for u in self.w.units if u.owner == self.who and test(u)]

    def stage(self):
        return self.w.dead.get((W.P8, self.w.var["stage"]), 1)

    def send(self, units, mode, where):
        x, y = self.w.centre(where)
        for u in units:
            if u.goal != (x, y) or u.mode != mode:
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

    def army(self, men, size, home, inn):
        """모이면 나가고, 많이 줄면 돌아와 다시 모은다."""
        w, k = self.w, self.stage()
        if self.state == "gather":
            self.send(men, "attack", home)
            ready = sum(math.dist((u.x, u.y), w.centre(home)) < 500 for u in men)
            if self.since == 0 or not men:
                self.since = w.now
            # 정한 수가 안 모여도 2분이 지나면 있는 대로 나간다
            if ready >= size or ready >= 3 and w.now - self.since > 120:
                self.state, self.peak, self.out, self.since = "join", len(men), k, w.now
        elif self.state == "join":               # 구역 어귀에서 컴퓨터 부대와 만나 같이 들어간다
            self.send(men, "attack", f"rally {k}")
            near = sum(math.dist((u.x, u.y), w.centre(f"rally {k}")) < 300 for u in men)
            if len(men) < self.peak * .5 or k != self.out:
                self.state, self.since = "heal", w.now
            elif near * 2 > len(men) and (w.count(W.P7, "Men", f"rally {k}") >= 8 or w.now - self.since > 150):
                self.state = "go"
        elif self.state == "go":
            self.peak = max(self.peak, len(men))
            if len(men) < self.peak * .5 or k != self.out:
                self.state = "heal"
                self.since = w.now
            elif w.count(W.P8, "Men", "town") > 5 and self.role == rules.TOWN:
                self.send(men, "attack", "hall")
            else:
                self.send(men, "attack", f"boss {k}")
        else:
            self.send(men, "move", inn)
            if w.now - self.since > 45:
                self.state, self.since = "gather", w.now

    # -- 마을 ----
    def town(self):
        w, t = self.w, self.w.d["town"]
        kit = D.TOWNS[t["kit"]]
        folk = [u for u in self.mine(lambda u: u.s.name == kit["worker"])]
        suck = min(3 if w.gas.get(self.who, 0) < 300 else 1, len(folk) // 4) if self.have(kit["gas"], False) else 0
        if self.have(kit["hall"], False):
            w.ore[self.who] = w.ore.get(self.who, 0) + MINE * min(len(folk) - suck, 2 * t["patches"])
            w.gas[self.who] = w.gas.get(self.who, 0) + SUCK * suck
        men = self.mine(lambda u: u.s.men and u.s.name not in (kit["worker"], t["leader"]["unit"]))
        if self.plan.get("idle"):
            return
        if self.have(kit["worker"]) < min(2 * t["patches"] + 3, 19) and sum(j[1] == kit["worker"] for j in self.queue) < 1:
            self.build(kit["worker"], {"ore": 50, "seconds": 12.6}, "hall")
        if self.room() < 6 and sum(j[1] == kit["house"] for j in self.queue) < 2:
            self.build(kit["house"], t["buildings"][kit["house"]], "yard")
            return
        troops = [u for u, s in t["troops"].items() if s.get("damage")]
        for unit in troops:
            for b in [x for x in [kit["gas"]] if t["troops"][unit].get("gas")] + D.needs(kit, unit):
                if not self.have(b) and (unit == troops[0] or self.have(kit["worker"]) >= 13):
                    self.build(b, t["buildings"][b], "hall")
                    return
        for unit in reversed(troops):
            make = D.needs(kit, unit)[0]
            line = sum(j[1] in troops and D.needs(kit, j[1])[0] == make for j in self.queue)
            if all(self.have(b, False) for b in D.needs(kit, unit)) and line < self.have(make, False) and self.room() >= 2:
                self.build(unit, t["troops"][unit], "yard")
        first = D.needs(kit, troops[0])[0]
        if w.ore.get(self.who, 0) > 250 and self.have(first) < 4:
            self.build(first, t["buildings"][first], "hall")
        # 마을을 비우지 않는다. 구역이 넘어갈수록 더 남긴다
        stay = [u for u in men if w.inside(u, "town")][:6 + 4 * self.stage()]
        self.send(stay, "attack", "yard")
        keep = set(map(id, stay))
        self.army([u for u in men if id(u) not in keep], 14 + 8 * self.stage() if not self.plan.get("home") else 999, "yard", "inn camp")

    # -- 야만족 ----
    def camp(self):
        w, c = self.w, self.w.d["camp"]
        chiefs = (c["chief"]["unit"], c["heir"]["unit"])
        men = self.mine(lambda u: u.s.men and u.s.name not in chiefs and u.s.dmg)
        if self.plan.get("idle"):
            return
        kit = D.CAMPS[c["kit"]]
        if kit["house"] == "Zerg Overlord" and self.room() < 5 and not any(j[1] == kit["house"] for j in self.queue):
            self.build(kit["house"], c["buildings"][kit["house"]], "tent")
        for unit in sorted(c["warriors"], key=lambda u: -c["warriors"][u]["ore"] * (w.rng.random() < .5)):
            make = D.needs(kit, unit)[0]
            line = sum(j[1] in c["warriors"] for j in self.queue)
            if line < self.have(make, False) * (2 if make == "Zerg Hatchery" else 1) and self.room() >= 2 and all(self.have(b, False) for b in D.needs(kit, unit)):
                self.build(unit, c["warriors"][unit], "tent")
        if self.plan.get("bold"):
            men += self.mine(lambda u: u.s.name in chiefs)
        self.army(men, 5 + 3 * self.stage(), "tent", "inn town")

    # -- 영웅 ----
    def hero(self):
        w, h = self.w, self.w.d["heroes"]
        c = h["classes"][self.role - rules.HERO - 1]
        body = next(iter(self.mine(lambda u: u.s.name == c["unit"])), None)
        friends = self.mine(lambda u: u.s.men and u.s.name != c["unit"] and u.s.dmg)
        if not body or self.plan.get("idle"):
            return
        part = (body.hp + body.sh) / (body.s.hp + body.s.sh)
        attack, armor = D.upgrades_of(w.stats, c)
        level = w.level[self.who]
        first = attack if level[attack] <= level[armor] or level[armor] >= D.START_LEVEL + h["levels"]["armor"] else armor
        price = h["cost"]["first"] + h["cost"]["step"] * (level[first] - D.START_LEVEL)
        rich, lab = w.gas.get(self.who, 0) >= (3 if self.state != "lab" else 1) * price and not self.plan.get("plain"), f"lab {c['id']}"
        if part < .38 or self.state == "rest" and part < .95:
            self.state = "rest"
            inns = sorted(("inn town", "inn camp"), key=lambda n: math.dist(w.centre(n), (body.x, body.y)))
            self.send([body, *friends], "move", inns[0])
        elif rich:
            self.state = "lab"
            self.send([body], "move", lab)
            if w.inside(body, lab):
                w.gas[self.who] -= price
                level[first] += 1
        else:
            k = self.stage()
            if self.state != f"hunt {k}":
                self.state = f"hunt {k}"
                self.since = max(self.since, 0)
            if self.out != k:
                self.out, self.since = k, w.now
            wait = self.plan.get("wait", 200)
            if w.now - self.since > wait * (1 if k > 1 else .8):
                goal = f"boss {k}"
            else:
                n = w.d["zones"][k - 1]["spawns"]
                goal = f"nest {k} {1 + int(w.now // 20) % (n if isinstance(n, int) else len(n))}"
            self.send([body, *friends], "attack", goal)

    def think(self):
        self.finish()
        role = self.role
        if role == rules.TOWN and not self.w.dead.get((self.who, self.w.var["exile"]), 0):
            self.town()
        elif role == rules.CAMP:
            self.camp()
        elif role >= rules.HERO:
            self.hero()


def seat(w, script, roles):
    """사람을 고른 역할의 비콘에 세운다."""
    for p, role in roles.items():
        x, y = w.centre(f"pad {role}")
        for u in w.units:
            if u.owner == p and u.s.name == w.d["choose"]["unit"]:
                u.x, u.y = x, y


def play(design, stats, plan, text, var, roles, seed=0, style=None, limit=LIMIT, before=None, log=False):
    """한 판. roles 는 {"Player 1": "town"} 처럼 적는다. 결과를 묶음으로 준다."""
    w = W.World(text, design, stats, plan, {int(p[-1]) for p in roles}, cycles=2, seed=seed)
    w.var = var
    people = [Player(w, p, (style or {}).get(p, {})) for p in roles]
    w.step(1)
    seat(w, None, roles)
    steps, opened, fights = [], 1, {}
    bosses = {z["boss"]["unit"]: k for k, z in enumerate(design["zones"], 1)}
    full = {}
    while w.now < limit and not all(p in w.over or p in w.gone for p in roles):
        w.step(2)
        for p in people:
            if p.who not in w.over and p.who not in w.gone:
                p.think()
        if before:
            before(w)
        for u in w.units:
            if u.owner == W.P8 and u.s.name in bosses:      # 반쯤 깎인 때부터 죽을 때까지
                k = bosses[u.s.name]
                full[k] = max(full.get(k, 0), u.hp + u.sh) if w.now > 60 else full.get(k, 0)
                if u.hp + u.sh < .5 * full[k]:
                    fights.setdefault(k, w.now)
        k = w.dead.get((W.P8, var["stage"]), 1)
        phase = w.dead.get((W.P8, var["phase"]), 0)
        if k > opened or phase == rules.WON and len(steps) < len(design["zones"]):
            steps.append(w.now)
            opened = k
        if log and int(w.now) % 60 == 0:
            men = lambda o: w.count(o, "Men")
            hall = next((round(u.hp) for u in w.units if u.s.name == D.TOWNS[design["town"]["kit"]]["hall"]), 0)
            boss = next((round(u.hp + u.sh) for u in w.units if bosses.get(u.s.name) == k), 0)
            print(f"{int(w.now) // 60:3}분 구역{k} 우두머리{boss:6} 회관{hall:5} P7 {men(W.P7):3} P8 {men(W.P8):3} | "
                  + " ".join(f"{p.who[-1]}:{p.state[:6]} {men(p.who)}명 {round(w.ore.get(p.who, 0))}/{round(w.gas.get(p.who, 0))} 킬{w.kills.get(p.who, 0)}"
                             + (f" L{'/'.join(str(w.level[p.who][u]) for u in D.upgrades_of(stats, design['heroes']['classes'][p.role - 11]))}" if p.role > 10 else "")
                             for p in people))
    won = any(v == "Victory" for v in w.over.values())
    return {"won": won, "minutes": w.now / 60, "steps": steps, "world": w, "stage": opened, "over": dict(w.over),
            "boss": [end - fights.get(k, end) for k, end in enumerate(steps, 1)]}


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


# ------------------------------------------------------------------ 기준

# 까닭은 NOTES.md 의 "최소 품질" 에 있다
PASS = {"role": .5, "solo": .67, "team": .75, "minutes": (15, 60), "step": (2, 35), "idle": .25, "plain": 1.15, "missing": 1.2, "boss": 25}
LOSS = 75                     # 진 판은 이만큼 걸린 것으로 친다. 빨리 지는 것이 빨리 이기는 것으로 보이지 않게
_shared = {}


def table(design, tries):
    """잴 판의 목록: (묶음, 역할들, 버릇, 뺄 역할, 씨). 견줄 두 묶음은 같은 영웅과 같은 씨를 쓴다."""
    heroes = [c["id"] for c in design["heroes"]["classes"]]
    full, out = ["town", "camp", *heroes][:design["players"]], []
    for t in range(tries):
        for i, who in enumerate(heroes):
            s = 100 * t + i
            out += [("혼자 영웅", [who], {}, (), s), ("강화 없이", [who], {"plain": True}, (), s),
                    ("마을 없이", [who], {}, ("town",), s), ("야만족 없이", [who], {}, ("camp",), s)]
        for s in (100 * t, 100 * t + 1, 100 * t + 2):
            out += [("혼자 마을", ["town"], {}, (), s), ("혼자 야만족", ["camp"], {}, (), s)]
        for s in (100 * t, 100 * t + 1):
            out += [("영웅 없이", ["town"], {}, ("hero",), s), ("모두", full, {}, (), s), ("둘", [heroes[s % len(heroes)], ("town", "camp")[s % 2]], {}, (), s),
                    ("가만히 있기", [heroes[0] if s % 2 else "town"], {"idle": True}, (), s)]
    return out


def _start(design, stats, plan):
    _shared.update(design=design, stats=stats, plan=plan, text={})


def _run(job):
    name, roles, style, without, seed = job
    if without not in _shared["text"]:
        _shared["text"][without] = prepare(_shared["design"], _shared["stats"], without)
    text, var = _shared["text"][without]
    r = play(_shared["design"], _shared["stats"], _shared["plan"], text, var, {f"Player {i}": x for i, x in enumerate(roles, 1)}, seed,
             {f"Player {i}": style for i in range(1, len(roles) + 1)}, limit=LOSS * 60)
    r.pop("world")
    return job, r


def measure(design, stats, plan, tries=1, workers=2):
    from multiprocessing import get_context
    jobs = table(design, tries)
    with get_context("spawn").Pool(workers, _start, (design, stats, plan)) as pool:
        return pool.map(_run, jobs, chunksize=1)


def judge(design, stats, plan, tries=1):
    """(거절할 까닭들, 보여 줄 줄들)."""
    rows, bad, lines = {}, [], []
    for job, r in measure(design, stats, plan, tries):
        rows.setdefault(job[0], []).append((job, r))
    rate = {k: sum(r["won"] for _, r in v) / len(v) for k, v in rows.items()}
    cost = {k: sum(r["minutes"] if r["won"] else LOSS for _, r in v) / max(.5, sum(r["won"] for _, r in v)) for k, v in rows.items()}      # 한 번 이기는 데 드는 분
    for k, v in rows.items():
        wins = [r for _, r in v if r["won"]]
        steps = [statistics.median(r["steps"][i] / 60 for r in wins) for i in range(len(design["zones"]))] if wins else []
        if not wins:
            lines.append(f"{k:<10} 0/{len(v)}, 한 번도 못 이김")
            continue
        lines.append(f"{k:<10} 이김 {len(wins)}/{len(v)}, 한 번 이기는 데 {cost[k]:.0f}분" + (f", 구역을 연 때 {'·'.join(f'{x:.0f}' for x in steps)}분" if steps else ""))
    solo = [rate["혼자 마을"], rate["혼자 야만족"], rate["혼자 영웅"]]
    for name, value in zip(("마을", "야만족", "영웅"), solo):
        if value < PASS["role"]:
            bad.append(f"{name}을 혼자 맡으면 {value * 100:.0f}%만 이깁니다. boss_share 의 첫 값이나 raids.waves 를 낮추거나 stand_in 을 올리세요")
    if sum(solo) / 3 < PASS["solo"]:
        bad.append(f"혼자 할 때 이기는 판이 {sum(solo) * 100 / 3:.0f}% 입니다. {PASS['solo'] * 100:.0f}% 이상이어야 합니다")
    for k in ("둘", "모두"):
        if rate[k] < PASS["team"]:
            bad.append(f"{k} 할 때 이기는 판이 {rate[k] * 100:.0f}% 입니다. crowd 와 boss_share 를 낮추세요")
    if rate["가만히 있기"] > PASS["idle"]:
        bad.append("아무것도 안 해도 이깁니다. stand_in 의 병력을 줄이거나 습격을 올리세요")
    if any(not r["over"] for _, r in rows["가만히 있기"]):
        bad.append(f"아무도 안 움직이면 {LOSS}분이 지나도 판이 안 끝납니다. raids.waves 의 마지막 습격을 올리거나 stand_in.wait 를 줄이세요")
    if cost["강화 없이"] < PASS["plain"] * cost["혼자 영웅"]:
        bad.append(f"강화를 안 해도 비슷하게 이깁니다({cost['강화 없이'] / cost['혼자 영웅']:.2f}배 걸림, {PASS['plain']}배 이상이어야 함). "
                   "heroes.gas 를 올리거나 cost 를 내려 강화를 자주 하게 하고, 그래도 안 되면 뒤 구역의 armor 와 bonus 를 올리세요")
    for name, base in (("마을", "혼자 영웅"), ("야만족", "혼자 영웅"), ("영웅", "혼자 마을")):
        if cost[f"{name} 없이"] < PASS["missing"] * cost[base]:
            bad.append(f"{name} 역할이 통째로 없어도 비슷하게 이깁니다({base}의 {cost[f'{name} 없이'] / cost[base]:.2f}배 걸림, {PASS['missing']}배 이상이어야 함). "
                       + ("4번째부터의 raids.waves 를 올리세요" if name == "마을" else f"stand_in.{'camp.squads' if name == '야만족' else 'hero.ranks'} 를 올리세요"))
    wins = [(j, r) for k in ("혼자 마을", "혼자 야만족", "혼자 영웅", "둘", "모두") for j, r in rows[k] if r["won"]]
    for j, r in wins:
        gaps = [(b - a) / 60 for a, b in zip([0, *r["steps"]], r["steps"])]
        if min(gaps) < PASS["step"][0] or max(gaps) > PASS["step"][1]:
            k = next(i for i, g in enumerate(gaps) if not PASS["step"][0] <= g <= PASS["step"][1])
            bad.append(f"{j[0]}: 구역 {design['zones'][k]['id']} 에 {gaps[k]:.0f}분 걸립니다. {PASS['step'][0]}~{PASS['step'][1]}분이어야 합니다. 그 우두머리의 hp 를 고치세요")
        if r["boss"][-1] < PASS["boss"]:
            bad.append(f"{j[0]}: 마법사가 반쯤 남았을 때부터 {r['boss'][-1]:.0f}초 만에 죽습니다. {PASS['boss']}초 이상 버티게 hp 나 armor 를 올리세요")
    if wins:
        middle = statistics.median(r["minutes"] for _, r in wins)
        if not PASS["minutes"][0] <= middle <= PASS["minutes"][1]:
            bad.append(f"한 판이 보통 {middle:.0f}분입니다. {PASS['minutes'][0]}~{PASS['minutes'][1]}분으로 맞추세요")
    return bad, lines
