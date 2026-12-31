"""설계를 모의로 굴려 고른 난이도에 맞추고, 놀이가 안 되는 설계를 거른다.

    python3 recipe.py --design 설계.json --check

게임이 아니라 어림이다. 유닛을 하나씩 굴리지 않고 1초마다 묶음으로 센다. 가정은 NOTES.md 에 있다.
난이도는 설계의 party(몇 명)에 맞춘다. 사람이 적다고 적을 줄이거나 돈을 더 주지 않는다.
"""
import math
import random
import time

import waves

# 솜씨: 싸움에서 내는 힘, 번 돈에서 쓰는 몫, 다음 것을 사기까지 쉬는 초, 벙커를 고치는가
SKILL = {"서툶": (.70, .75, 4.0, False), "보통": (.85, .90, 1.5, True), "능숙": (1.0, 1.0, .3, True), "달인": (1.12, 1.0, .1, True)}
TARGET = {"쉬움": "서툶", "보통": "보통", "어려움": "능숙", "아주 어려움": "달인"}     # 그 난이도에서 이겨야 하는 솜씨
MARGIN = .9                 # 겨우 버티는 세기에서 이만큼 낮춘다
FACTOR = {1: {1: .5, 2: .75, 3: 1}, 2: {1: 1, 2: .5, 3: .25}, 3: {1: 1, 2: 1, 3: 1}}   # 피해 형식별 크기 배율
QUICK, SLOW, LONG_STAGE = 4, 90, .45    # 무리 사이의 가장 짧은 초와 긴 초, 한 단계가 차지해도 되는 몫
ALONE, USELESS = .97, 1.08      # 이보다 크면 한 가지만으로 이기는 것이고, 안 뽑는 쪽이 나은 것이다. 재는 눈금이 4% 라 두 눈금을 봐준다
BUNKER, MARINE = "Terran Bunker", "Terran Marine"
LARVA = 14                  # 해처리 하나가 라바를 하나 내는 초


class TooWeak(Exception):
    """최소 품질에 못 미치는 설계. 까닭과 고칠 방향을 적는다."""


class Fighter:
    """우리 편 유닛이나 쏘는 건물 한 종류가 1초에 내는 힘."""

    def __init__(self, plan, name, side):
        d, rule = plan.kit[name], plan.rules["fighters"].get(name, {})
        self.name, self.label = name, plan.label(name)
        self.guard, self.slot, self.focus = not rule, rule.get("slot", 0), rule.get("focus", "떼")
        self.makers = [b[0] for b in side["buildings"] if b[0] in rule.get("at", ())]
        self.shop = "Terran Machine Shop" if "Terran Machine Shop" in rule.get("needs", ()) and "Terran Machine Shop" in side["builds"] else None
        self.larva = rule.get("race") == "저그"
        self.cost, self.hp, self.armor = d.get("minerals", 0), d["hp"] + d.get("shields", 0), d.get("armor", 0)
        self.seconds = max(d.get("seconds", 1), LARVA) if self.larva else d.get("seconds", 1)
        self.pair = 2 if name == "Zerg Zergling" else 1
        self.supply = plan.stats[str(plan.ids[name])]["supply"] / 2 * self.pair
        self.siege = name.startswith("Terran Siege Tank")
        self.damage, self.bonus = d["siege"] if self.siege else (d["damage"], d["bonus"])
        self.guns = {}
        for air in (False, True):
            gun, reach, cool, hits, kind, splash = waves.weapon_of(plan.stats, 30 if self.siege else plan.ids[name], air)
            self.guns[air] = None if gun == 130 or not cool else (reach, cool, hits, kind, 6 if self.siege else 2.5 if splash and not air else 1)
        ups = {k: plan.rules["upgrades"][k] for k in plan.upgrades}
        self.power, self.shield = (next((k for k, r in ups.items() if r["kind"] == kind and name in r["for"]), None) for kind in ("공격", "방어"))


class Side:
    """기지 한 가지. 같은 기지를 쓰는 자리가 함께 쓴다."""

    def __init__(self, plan, name):
        s, load = plan.design["sides"][name], plan.loadout[name]
        self.name, self.spec, self.load = name, s, load
        owned = [n for n in dict.fromkeys([*load["fighters"], *[n for n in s["start"] if n in plan.rules["fighters"]]])]
        guards = [n for n in load["guards"] if "damage" in plan.kit[n]]
        self.fighters = [Fighter(plan, n, s) for n in owned + guards]
        self.by = {f.name: f for f in self.fighters}
        self.buyable = [f for f in self.fighters if (f.guard and f.name in s["builds"]) or (f.name in load["fighters"])]
        names = [b[0] for b in s["buildings"]]
        self.army = {f.name: float(names.count(f.name) if f.guard else s["start"].get(f.name, 0)) for f in self.fighters}
        self.bunkers = names.count(BUNKER)
        self.walls = sum(plan.kit[n]["hp"] + plan.kit[n].get("shields", 0) for n in names if n != BUNKER and n not in guards)
        self.upgrades = {k: u for k, u in load["upgrades"].items() if plan.rules["upgrades"][k]["kind"] in ("공격", "방어")}
        self.cheap = min((f.cost for f in self.buyable if not f.guard), default=0)
        workers = s["start"].get(load["worker"], 0)
        self.mining = min(workers, len(s.get("mine", {}).get("fields", [])) * 2) * 1.05       # 일꾼 하나가 1초에 캐는 양
        self.repair = s["race"] == "테란" and workers > 0


class Lane:
    def __init__(self, sim, side, skill, rng):
        self.sim, self.side, self.skill = sim, side, SKILL[skill]
        self.luck = rng.uniform(.95, 1.05)
        self.money = sim.plan.design["money"]["start"] * 1.0
        self.army, self.bunkers = dict(side.army), float(side.bunkers)
        self.bunker_hp = sim.plan.kit[BUNKER]["hp"] if BUNKER in sim.plan.kit else 1
        self.walls = self.full = side.walls * 1.0
        self.lines = {}
        for f in side.fighters:
            for m in f.makers:
                self.lines.setdefault(m, [0.0] * f.makers.count(m) * (2 if f.larva else 1))
        self.spent = dict.fromkeys([f.name for f in side.fighters] + ["강화", BUNKER], 0.0)
        self.levels = dict.fromkeys(side.upgrades, 0)
        self.busy, self.shop = {}, False
        self.due, self.next_buy = [], 0.0
        self.foes, self.queue, self.alive, self.leaked = [], {}, True, 0.0       # 적 묶음: [이름, 수, 거리]

    def buy(self, clock, way, progress):
        side, plan, (_e, _share, pause, _r) = self.side, self.sim.plan, self.skill
        for item in [d for d in self.due if d[0] <= clock]:
            self.due.remove(item)
            if item[1] in self.army:
                self.army[item[1]] += side.by[item[1]].pair
            elif item[1] == BUNKER:
                self.bunkers += 1
            else:
                self.levels[item[1]] += 1
        if clock < self.next_buy or way.get("nothing") or self.walls < self.full * .5:
            return
        # 처음에는 싼 병력부터 뽑고, 비싼 것과 딸린 건물이 필요한 것은 조금 뒤에 간다. 한 가지만 뽑는 방법은 처음부터 그것만 뽑는다
        if "only" in way:
            want = [f for f in side.buyable if f.name == way["only"]]
        else:
            want = [f for f in side.buyable if f.name not in way.get("skip", ())
                    and progress >= (.1 if f.guard else .3 if f.shop else .12 if f.cost > side.cheap * 3 else 0)]
        used = 4 + sum(self.army[f.name] * f.supply / f.pair for f in side.fighters) + sum(side.by[n].supply for _t, n in self.due if n in side.by)
        choices = []
        for f in want:
            if f.guard:
                if self.army[f.name] < side.army[f.name] + 4:
                    choices.append((self.spent[f.name] * 2, f.name, f))
            elif used + f.supply <= side.load["supply"] and any(t <= clock for m in f.makers for t in self.lines[m]):
                choices.append((self.spent[f.name], f.name, f))
        if way.get("upgrade", True) and progress > .3:
            for key, u in side.upgrades.items():
                rule = plan.rules["upgrades"][key]
                if self.levels[key] < u["levels"] and self.busy.get(rule["at"], 0) <= clock and any(f.name in rule["for"] for f in want):
                    choices.append((self.spent["강화"] * 1.3, key, u))
                    break
        if BUNKER in side.spec["builds"] and self.bunkers < side.bunkers + 2 and progress > .1 and any(f.name == MARINE for f in want):
            choices.append((self.spent[BUNKER] * 2, BUNKER, plan.kit[BUNKER]))
        if not choices:
            return
        _s, name, item = min(choices, key=lambda c: (c[0], c[1]))
        if isinstance(item, Fighter):
            if item.shop and not self.shop:
                shop = plan.kit[item.shop]
                if self.money >= shop["minerals"]:
                    self.money -= shop["minerals"]
                    self.shop, self.next_buy = True, clock + shop["seconds"]
                return
            cost, seconds = item.cost, item.seconds
        else:
            cost, seconds = item["minerals"] + item.get("more", 0) * self.levels.get(name, 0), item["seconds"]
        if self.money < cost:
            return
        if isinstance(item, Fighter) and not item.guard:
            line = min((self.lines[m] for m in item.makers), key=min)
            line[line.index(min(line))] = clock + seconds
        elif name in self.levels:
            self.busy[plan.rules["upgrades"][name]["at"]] = clock + seconds
        self.due.append((clock + seconds, name))
        self.money -= cost
        self.spent["강화" if name in self.levels else name] += cost
        self.next_buy = clock + pause

    def fight(self):
        sim, side, (eff, share, _p, repair) = self.sim, self.side, self.skill
        self.foes.sort(key=lambda g: g[2])
        front = sum(self.army[f.name] for f in side.fighters if f.slot < 2) + self.bunkers * 3
        gain = 0.0
        for f in side.fighters:
            n = self.army[f.name]
            if n <= 0:
                continue
            level = self.levels.get(f.power, 0)
            shots_left = 1.0
            for air in (False, True):
                gun = f.guns[air]
                near = [g for g in self.foes if gun and g[1] > 0 and g[2] <= gun[0] + 40 and sim.foe[g[0]]["air"] == air]
                if not near or shots_left < .01:
                    continue
                reach, cool, hits, kind, splash = gun
                shots = most = n * eff * self.luck * waves.FRAMES / cool * shots_left
                if f.siege and front < 6:
                    shots *= .35                    # 붙은 적은 시즈모드로 못 쏜다
                near.sort(key=lambda g: (sim.foe[g[0]]["big"] != (f.focus == "큰 적"), g[2]))
                crowd = sum(g[1] for g in near)
                for g in near:
                    r = sim.foe[g[0]]
                    hit = max(.5, (f.damage + f.bonus * level) * FACTOR[kind][r["size"]] - r["armor"]) * hits
                    many = 1 + min(splash - 1, crowd / 12) * .6 if splash > 1 and not r["big"] else 1
                    need = max(1, math.ceil(r["hp"] / hit)) / many
                    dead = min(g[1], shots / need)
                    g[1] -= dead
                    shots -= dead * need
                    gain += dead * r["pay"]
                    if shots <= .01:
                        break
                shots_left *= max(0, shots) / most      # 땅을 쏘고 남은 만큼만 하늘을 쏜다
        self.money += gain * share
        self.foes = [g for g in self.foes if g[1] > .05]
        # 적이 때린다. 한꺼번에 붙을 수 있는 수에는 한계가 있다
        targets, marines = [], self.army.get(MARINE, 0)
        for f in side.fighters:
            n = self.army[f.name]
            if n > 0:
                out = n - min(n, self.bunkers * 4) if f.name == MARINE else n
                targets.append([out * (2.5, 1.5, .5)[f.slot], f])
        targets.append([min(self.bunkers, marines / 2 + 1) * 8, "벙커"])
        targets.append([1.5, "건물"])
        whole = sum(t[0] for t in targets)
        room = 12 + min(26, front * 1.2)
        for g in self.foes:
            r = sim.foe[g[0]]
            if g[2] > r["reach"]:
                g[2] = max(r["reach"], g[2] - r["speed"] * waves.FRAMES)
                continue
            if sim.lives and whole < 3:              # 막을 것이 없으면 기지 안으로 들어가 목숨을 깎는다
                gone = min(g[1], 4)
                g[1] -= gone
                self.leaked += gone
                continue
            hands = room * (1 + r["reach"] / 48) if r["reach"] > 40 else room / (1.6 if r["size"] == 3 else 1)
            many = min(g[1], max(0, hands))
            room -= many / (1 + r["reach"] / 48) if r["reach"] > 40 else many * (1.6 if r["size"] == 3 else 1)
            shots = many * waves.FRAMES / r["cool"] * (1.5 if r["splash"] else 1)
            for weight, t in targets:
                mine = shots * weight / whole
                if t == "벙커":
                    if self.bunkers > 0:
                        lost = mine * max(.5, r["damage"] - 1) * r["hits"]
                        lost = max(0, lost - (18 * min(self.bunkers, 2) if repair and side.repair else 0))
                        self.bunkers = max(0, self.bunkers - lost / self.bunker_hp)
                elif t == "건물":
                    self.walls -= mine * max(.5, r["damage"] - 1) * r["hits"]
                else:
                    hit = max(.5, r["damage"] - t.armor - self.levels.get(t.shield, 0)) * r["hits"]
                    self.army[t.name] = max(0, self.army[t.name] - mine / max(1, math.ceil(t.hp / hit)))
        if self.walls <= 0:
            self.alive = False


class Sim:
    """skills 는 사람이 앉은 자리마다의 솜씨. as_side 를 주면 모두 그 기지로 한다."""

    def __init__(self, plan, strength, skills, way=None, seed=1, as_side=None):
        self.plan, self.way = plan, way or {}
        d = plan.design
        self.lives = d["breach"].get("lives", 0) if d["breach"]["how"] == "목숨" else 0
        self.foe, least = {}, min(f["spec"]["hp"] for f in plan.foes.values())
        for name, f in plan.foes.items():
            s = plan.stats[str(f["id"])]
            _g, reach, cool, hits, _k, splash = waves.weapon_of(plan.stats, f["id"])
            self.foe[name] = {**waves.enemy_stats(plan.stats, f["id"], f["spec"], strength), "reach": reach, "cool": cool, "hits": hits, "splash": splash,
                              "size": s["size"], "air": f["air"], "speed": f["speed"], "pay": plan.pay(name), "big": f["spec"]["hp"] > least * 6}
        rng = random.Random(seed)
        sides = {n: Side(plan, n) for n in ([as_side] if as_side else set(d["seats"]))}
        self.lanes = [Lane(self, sides[as_side or d["seats"][i]], s, rng) for i, s in enumerate(skills)]
        # 사람 없는 줄에서도 나오는 맵이면 그 줄의 적은 남은 기지로 온다
        self.orphans = len(plan.seats) - len(skills) if plan.shared else 0
        self.far = {g: [max(5, math.dist(p, plan.land.bases[i]) - 14) * 32 for i, p in enumerate(points)] for g, points in plan.land.gates.items()}

    def drop(self, i, name, count, gate):
        """i 번째 줄에 적을 보낸다. 주인 없는 줄이면 남은 기지로 돌아 간다."""
        alive = [k for k, x in enumerate(self.lanes) if x.alive]
        if i < len(self.lanes) and self.lanes[i].alive:
            self.lanes[i].foes.append([name, float(count), self.far[gate][i]])
        elif alive:
            to = min(alive, key=lambda k: abs(k - i))
            self.lanes[to].foes.append([name, float(count), self.far[gate][i] + 450])

    def run(self):
        plan, m, win = self.plan, self.plan.design["money"], self.plan.design["win"]
        number, clock, quiet, dull, turn, calm, last, calls = 0, 0, 0, 0, 0, 0, 0, []
        until = win["minutes"] * 60 if win["how"] == "버티기" else None
        longest = until + 1 if until else 7800
        rows = len(self.lanes) + self.orphans
        queue, now = {}, None                     # (줄, 쪽) → 나올 부대 수

        def end(won, **more):
            return {"won": won, "wave": number, "clock": clock, "dull": dull, "calls": calls, **more}
        while clock < longest:
            clock += 1
            alive = [x for x in self.lanes if x.alive]
            if not alive or self.lives and sum(x.leaked for x in self.lanes) >= self.lives:
                return end(False)
            left = sum(g[1] for x in self.lanes for g in x.foes)
            if until and clock >= until:
                return end(True)
            if not until and number == len(plan.waves) and not queue:
                if left < 1 or win["how"] == "대장 잡기" and not any(g[0] == win["foe"] for x in self.lanes for g in x.foes):
                    return end(True)
            stage = plan.stages[now["stage"]] if now else {}
            cap = plan.caps[now["stage"]] if now else None
            calm = calm + 1 if cap is not None and not queue and left <= cap * rows else 0
            ready = clock > m["first_wait"] if now is None else not queue and (
                cap is not None and calm > stage.get("rest", 0) or "every" in stage and clock - last >= stage["every"])
            if ready and number == len(plan.waves) and until:
                number = next(i for i, w in enumerate(plan.waves) if w["stage"] == len(plan.stages) - 1)
            if ready and number < len(plan.waves):
                now, turn, last, calm = plan.waves[number], turn + 1, clock, 0
                number += 1
                calls.append(clock)
                gate = next(iter(now["split"]))
                gift = (m.get("per_wave", 0) if turn > 1 else 0) + (plan.stages[now["stage"]].get("bonus", 0) if now["first"] else 0)
                for x in alive:
                    x.money += gift
                for i in range(rows):
                    for g, size in now["split"].items():
                        if size:
                            queue[i, g] = queue.get((i, g), 0) + size
                    for name, count in now["extra"].items():
                        self.drop(i, name, count, gate)
                for name, count in now["once"].items():
                    self.drop(0, name, count, gate)
            for key in list(queue):
                n = 3 if queue[key] >= 3 else 1
                queue[key] -= n
                for name, count in plan.stages[now["stage"]]["horde"].items():
                    self.drop(key[0], name, count * n, key[1])
                if not queue[key]:
                    del queue[key]
            busy = False
            for i, x in enumerate(self.lanes):
                if not x.alive:                 # 무너진 기지의 적은 가까운 남은 기지로 간다
                    for name, count, far in x.foes:
                        to = min(alive, key=lambda y: abs(self.lanes.index(y) - i))
                        to.foes.append([name, count, max(far, 450)])
                    x.foes = []
                    continue
                x.money += x.side.mining + (m["every"]["minerals"] / m["every"]["seconds"] if "every" in m else 0)
                x.buy(clock, self.way, turn / len(plan.waves))
                x.fight()
                busy = busy or any(g[2] < 450 for g in x.foes)
            quiet = 0 if busy or clock < m["first_wait"] else quiet + 1
            dull = max(dull, quiet)
        return end(False, stuck=True)


def limit(plan, skills, way=None, seeds=(1, 2), as_side=None):
    """이 솜씨와 이 방법으로 버티는 가장 센 적."""
    low, high = .02, 40.0

    def holds(s):
        return all(Sim(plan, s, skills, way, seed, as_side).run()["won"] for seed in seeds)
    if not holds(low):
        return 0.0
    if holds(high):
        return high
    while high / low > 1.04:
        mid = math.sqrt(low * high)
        low, high = (mid, high) if holds(mid) else (low, mid)
    return low


def crew(plan):
    """난이도를 잴 때 앉히는 사람들. 줄마다 따로 싸우는 맵에서 자리가 모두 같은 기지면 한 줄만 보면 된다."""
    who, same = TARGET[plan.level], len(set(plan.design["seats"][:plan.party])) == 1
    return [who] * (1 if same and not plan.shared and plan.design["breach"]["how"] != "목숨" else plan.party)


def settle(plan):
    """적의 세기를 난이도에 맞춘다. 모든 적이 fixed 면 적은 값 그대로 쓴다."""
    if all(f["spec"].get("fixed") for f in plan.foes.values()):
        plan.set_strength(1.0)
        return 1.0
    best = limit(plan, crew(plan))
    if best <= .03:
        raise TooWeak(f"적을 가장 약하게 해도 {plan.party}명이 버티지 못합니다. money.start, money.per_kill 을 늘리거나 kit 의 minerals 를 낮추거나 hordes 를 줄이세요.")
    if best >= 39:
        raise TooWeak("적을 40배로 해도 버팁니다. money 나 kit 의 hp·damage 를 줄이거나 hordes 를 늘리세요.")
    # 한 단계 서툰 사람까지 이기면 고른 난이도가 아니다. 겨우 버티는 값을 안 넘는 데까지 올린다
    order, who = list(SKILL), TARGET[plan.level]
    below = limit(plan, [order[order.index(who) - 1]] * len(crew(plan))) if order.index(who) else 0
    strength = min(best * .97, max(best * MARGIN, below * 1.04))
    for _ in range(6):              # 한 줄로 쟀어도 정한 인원이 함께 할 때 이겨야 한다
        if all(Sim(plan, strength, [who] * plan.party, None, seed).run()["won"] for seed in (1, 2, 3)):
            break
        strength *= .95
    plan.set_strength(strength)
    return strength


def ways(plan):
    """기지마다: 한 가지만 뽑을 때, 하나를 안 뽑을 때, 업그레이드를 안 할 때 버티는 세기. 제대로 할 때를 1 로 본다."""
    out, who = {}, crew(plan)
    who = who if plan.shared else who[:1]
    for name in dict.fromkeys(plan.design["seats"]):
        fighters = plan.loadout[name]["fighters"]
        base = limit(plan, who, as_side=name)
        if not base:
            out[name] = (0, {}, None)
            continue
        rows = {n: (limit(plan, who, {"only": n}, as_side=name) / base / MARGIN, limit(plan, who, {"skip": (n,)}, as_side=name) / base)
                for n in fighters} if len(fighters) > 1 else {}
        out[name] = base, rows, limit(plan, who, {"upgrade": False}, as_side=name) / base if Side(plan, name).upgrades else None
    return out


def tune(plan, rounds=10):
    """우리 유닛과 업그레이드의 값을 조금씩 옮겨 고민이 생기게 한다. 바꾼 것을 {이름: (전, 후)} 로 돌려준다."""
    names = [n for n in plan.kit if n in plan.rules["fighters"] and "minerals" in plan.kit[n]]

    def prices():
        return {n: plan.kit[n]["minerals"] for n in names} | {k: u["minerals"] for k, u in plan.upgrades.items()}

    def write(new):
        for key, price in new.items():
            if key in plan.upgrades:
                plan.upgrades[key]["minerals"] = price
                for load in plan.loadout.values():
                    if key in load["upgrades"]:
                        load["upgrades"][key]["minerals"] = price
            else:
                plan.kit[key]["minerals"] = price
    before = saved = prices()
    worst, until = 9e9, time.time() + 40
    for _ in range(rounds):
        settle(plan)
        found = ways(plan)
        rows = {}
        for _base, one, _plain in found.values():
            for n, (only, without) in one.items():
                old = rows.get(n, (0, 0))
                rows[n] = max(old[0], only), max(old[1], without)
        plain = max((p for _b, _r, p in found.values() if p is not None), default=0)
        # 여유를 조금 두고 맞춘다. 딱 맞추면 배치만 조금 바꿔도 다시 어긋난다
        bad = sum(max(0, o - ALONE + .04) + max(0, w - USELESS + .02) for o, w in rows.values()) + max(0, plain - USELESS + .02)
        if bad < worst:
            worst, saved = bad, prices()
        if not bad or time.time() > until:
            break
        new = prices()
        for n, (only, without) in rows.items():
            if only > ALONE - .04:
                new[n] = max(new[n] + 1, round(new[n] * 1.1))
            elif without > USELESS - .02:
                new[n] = max(1, round(new[n] * .92))
        if plain > USELESS - .02:
            new.update({k: max(1, round(u["minerals"] * .85)) for k, u in plan.upgrades.items()})
        write(new)
    write(saved)
    return {k: (before[k], saved[k]) for k in before if before[k] != saved[k]}


def pace(plan, run):
    """무리 사이와 단계의 시간이 고른지 본다. 취향일 수 있어 알려 주기만 한다."""
    out, calls = [], run["calls"]
    order = [min(i, len(plan.waves) - 1) for i in range(len(calls))]
    for i, gap in enumerate(b - a for a, b in zip(calls, calls[1:])):
        stage = plan.waves[order[i]]["stage"] + 1
        if gap < QUICK:
            out.append(f"무리 {i + 1}번 다음이 {gap}초 만에 옵니다. 겹쳐 오는 것이 싫으면 stages 의 {stage}번째.next_when 을 줄이거나 rest 를 적으세요.")
        elif gap > SLOW:
            out.append(f"무리 {i + 1}번에서 {gap}초 동안 다음이 안 옵니다. stages 의 {stage}번째.size 와 큰 적을 줄이거나 next_when 을 올리거나 every 를 적으세요.")
    if len(calls) == len(plan.waves):
        ends = calls[1:] + [run["clock"]]
        for s in range(len(plan.stages)):
            spent = sum(b - a for a, b, w in zip(calls, ends, plan.waves) if w["stage"] == s)
            if spent > run["clock"] * LONG_STAGE and len(plan.stages) > 2:
                out.append(f"stages 의 {s + 1}번째가 한 판의 {spent / run['clock']:.0%} 를 차지합니다.")
    return out[:6]


def judge(plan):
    """난이도를 맞추고 최소 품질을 잰다. 못 놀면 TooWeak, 취향은 plan.notes 에 적는다."""
    who, party = TARGET[plan.level], plan.party
    strength = settle(plan)
    found, faults, soft = ways(plan), [], []
    label = {n: f"{plan.label(n)}" for n in plan.kit}
    lines = []
    for side, (base, rows, plain) in found.items():
        if rows:
            lines.append(f"  {side} - 한 가지만 뽑을 때(1보다 작으면 진다): " + ", ".join(f"{label[n]} {a:.2f}" for n, (a, _b) in rows.items()))
            lines.append(f"  {side} - 안 뽑을 때(1보다 작아야 쓸모가 있다): " + ", ".join(f"{label[n]} {b:.2f}" for n, (_a, b) in rows.items())
                         + (f", 업그레이드 {plain:.2f}" if plain is not None else ""))
        for n, (only, without) in rows.items():
            if only >= ALONE:
                soft.append(f"{side}: {label[n]}만 뽑아도 이깁니다(맞춘 세기의 {only:.2f}배까지 버팀). kit.{n}.minerals 를 올리거나 damage 를 낮추고, "
                            "그 유닛이 약한 적을 stages 의 with 에 넣으세요(큰 적의 armor 를 올려도 됩니다).")
            if without > USELESS:
                soft.append(f"{side}: {label[n]} 없이 하는 쪽이 더 잘 버팁니다({without:.2f}배). kit.{n}.minerals 를 내리거나 hp·damage 를 키우세요.")
        if plain is not None and plain > USELESS:
            soft.append(f"{side}: 업그레이드를 안 하는 쪽이 더 잘 버팁니다({plain:.2f}배). upgrades 의 minerals 를 내리거나 kit 의 bonus 를 키우세요.")
    power = [b for b, _r, _p in found.values()]
    if len(power) > 1 and max(power) > min(power) * 1.6:
        plan.notes.append("기지마다 힘이 다릅니다: " + ", ".join(f"{n} {b:.2f}" for n, (b, _r, _p) in found.items()) + ". 일부러 그런 것이 아니면 값을 맞추세요.")
    (faults if "balance" not in plan.bend else plan.notes).extend(soft)
    table, runs = [], {}
    for skill in SKILL:
        for n in sorted({1, party}):
            got = [Sim(plan, strength, [skill] * n, None, s).run() for s in range(1, 4)]
            runs[skill, n] = got
            fail = [g["wave"] for g in got if not g["won"]]
            table.append(f"  {n}명 {skill}: {len(got)}판 중 {len(got) - len(fail)}판 이김" + (f", 질 때는 무리 {sum(fail) // len(fail)}/{len(plan.waves)}번째" if fail else ""))
    done = [g for g in runs[who, party] if g["won"]]
    if len(done) < 2:
        raise TooWeak(f"{party}명이 {who}으로 해도 못 이깁니다. fixed 로 적은 적이 너무 세거나 단계 사이에서 물량이 갑자기 뜁니다.\n" + "\n".join(table))
    order = list(SKILL)
    if order.index(who) and all(g["won"] for g in runs[order[order.index(who) - 1], party]):
        plan.notes.append(f"난이도 {plan.level}인데 {order[order.index(who) - 1]}인 사람도 다 이깁니다. 돈과 인구가 남아돌아 솜씨 차이가 안 나거나 fixed 가 약합니다.")
    if party > 1 and not any(g["won"] for g in runs["달인", 1]):
        plan.notes.append("혼자서는 달인도 못 깹니다. 사람 수에 맞춰 쉬워지지 않는 맵이라 그대로 두어도 되지만, 안내에 몇 명 기준인지 적으세요.")
    one = done[0]
    lazy = Sim(plan, strength, [who] * party, {"nothing": True}).run()
    if lazy["won"] or lazy["clock"] > one["clock"] * .6 and len(lazy["calls"]) > len(one["calls"]) * .6:
        (faults if "idle" not in plan.bend else plan.notes).append(f"가만히 있어도 {lazy['clock'] / 60:.0f}분을 버팁니다(한 판 {one['clock'] / 60:.0f}분). sides 의 start 나 kit 의 건물 hp 를 "
                                                                   "줄이세요. 사용자가 바라면 bend.idle 에 적습니다.")
    minutes = one["clock"] / 60
    low, high = (2, 125) if "length" in plan.bend else (7, 35)
    if not low <= minutes <= high:
        faults.append(f"한 판이 {minutes:.0f}분입니다. {low}~{high}분이 되게 hordes 와 waves 를 고치세요. 사용자가 더 길거나 짧게 해 달라면 bend.length 에 그 말을 적으세요(2~120분).")
    if one["dull"] > 60:
        faults.append(f"할 일 없이 {one['dull']}초를 기다리는 때가 있습니다. stages 의 next_when 을 올리거나 rest·every 를 줄이거나 land.gates 를 당기세요.")
    plan.notes += pace(plan, one)
    early = min(g["wave"] for g in runs[order[max(0, order.index(who) - 1)], party])
    if early < len(plan.waves) * .2:
        plan.notes.append(f"한 단계 서툰 사람은 무리 {early}번째에 집니다. 앞을 더 놀게 하려면 앞쪽 stages 의 size·next_when 을 줄이세요.")
    foes = " / ".join(f"{f['label']} 체력 {f['hp']}, 한 대 {f['damage']}, 잡으면 {plan.pay(n):.1f}원" for n, f in plan.foes.items())
    text = "\n".join([f"난이도 {plan.level}({party}명 기준): 적의 세기 {strength:.2f} ({foes}), 한 판 약 {minutes:.0f}분, 가장 긴 빈 시간 {one['dull']}초", *table, *lines])
    if faults:
        raise TooWeak("최소 품질에 못 미쳐 맵을 만들지 않습니다.\n- " + "\n- ".join(faults) + "\n" + text
                      + "\n유닛의 값만 어긋났다면 --tune 새설계.json 이 맞춰 줍니다. 일부러 한 유닛이 센 맵이면 bend.balance 에 사용자의 말을 적으세요.")
    return {"text": text, "strength": strength, "minutes": minutes, "runs": runs, "found": found}
