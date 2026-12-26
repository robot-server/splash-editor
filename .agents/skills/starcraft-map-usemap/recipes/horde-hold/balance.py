"""설계를 모의로 굴려 난이도를 맞추고, 놀이가 안 되는 설계를 거른다.

    python3 recipe.py --design 설계.json --check

게임이 아니라 어림이다. 유닛을 하나씩 굴리지 않고 1초마다 묶음으로 센다. 가정은 NOTES.md 에 있다.
"""
import math
import random
import time

import waves

# 솜씨: 싸움에서 내는 힘, 번 돈에서 쓰는 몫, 다음 것을 사기까지 쉬는 초, 벙커를 고치는가
SKILL = {"서툶": (.70, .75, 4.0, False), "보통": (.85, .90, 1.5, True), "능숙": (1.0, 1.0, .3, True)}
TARGET = {"쉬움": "서툶", "보통": "보통", "어려움": "능숙"}     # 그 난이도에서 이겨야 하는 솜씨
MARGIN = .9                 # 겨우 버티는 세기에서 이만큼 낮춘다
FACTOR = {1: {1: .5, 2: .75, 3: 1}, 2: {1: 1, 2: .5, 3: .25}, 3: {1: 1, 2: 1, 3: 1}}   # 피해 형식별 크기 배율
LONGEST = 3600
QUICK, SLOW, LONG_STAGE = 5, 75, .4     # 무리 사이의 가장 짧은 초와 긴 초, 한 단계가 차지해도 되는 몫


class TooWeak(Exception):
    """최소 품질에 못 미치는 설계. 까닭과 고칠 방향을 적는다."""


class Fighter:
    """우리 편 유닛 한 종류가 1초에 내는 힘."""

    def __init__(self, plan, name):
        d, rule = plan.kit[name], plan.rules["fighters"][name]
        self.name, self.label, self.slot, self.focus = name, rule["label"], rule["slot"], rule["focus"]
        self.maker, self.needs_shop = rule["maker"], "Terran Machine Shop" in rule["needs"]
        self.cost, self.seconds, self.hp, self.armor = d["minerals"], d["seconds"], d["hp"], d["armor"]
        self.supply = 2 if self.maker == "Terran Factory" else 1
        tank = name.startswith("Terran Siege Tank")
        number = 30 if tank else plan.ids[name]
        self.damage, self.bonus = d["siege"] if tank else (d["damage"], d["bonus"])
        self.siege = tank
        self.guns = {}
        for air in (False, True):
            gun, reach, cool, hits, kind, splash = waves.weapon_of(plan.stats, number, air)
            self.guns[air] = None if gun == 130 or not cool else (reach, cool, hits, kind, 6 if tank else 2.5 if splash and not air else 1)
        ups = plan.upgrades
        self.power = next((k for k in ("7", "8") if k in ups and name in plan.rules["upgrades"][k]["for"]), None)
        self.guard = next((k for k in ("0", "1") if k in ups and name in plan.rules["upgrades"][k]["for"]), None)


class Lane:
    def __init__(self, sim, skill, rng):
        self.sim, self.skill = sim, SKILL[skill]
        plan = sim.plan
        self.luck = rng.uniform(.95, 1.05)
        self.money, self.bank = plan.design["money"]["start"] * 1.0, 0.0
        start = plan.design["base"]["start"]
        self.army = {f.name: float(start.get(f.name, 0)) for f in sim.fighters}
        names = [n for n, _s, _a in plan.buildings()]
        self.bunkers = float(names.count("Terran Bunker"))
        self.bunker_hp = plan.kit["Terran Bunker"]["hp"]
        self.walls = self.full = sum(plan.kit[n]["hp"] for n in names if n != "Terran Bunker") * 1.0
        self.makers = {m: [0.0] * names.count(m) for m in ("Terran Barracks", "Terran Factory")}
        self.spent = dict.fromkeys([f.name for f in sim.fighters] + ["강화", "벙커"], 0.0)
        self.levels = dict.fromkeys(plan.upgrades, 0)
        self.busy = {}
        self.shop = 0.0 if any(f.needs_shop for f in sim.fighters) else None
        self.due, self.next_buy = [], 0.0
        self.foes, self.queue, self.alive = [], 0, True       # 적 묶음: [역할, 수, 거리]
        self.idle = 0

    def buy(self, clock, way, progress):
        sim, (_e, share, pause, _r) = self.sim, self.skill
        for item in [d for d in self.due if d[0] <= clock]:
            self.due.remove(item)
            if item[1] in self.army:
                self.army[item[1]] += 1
            elif item[1] == "벙커":
                self.bunkers += 1
            else:
                self.levels[item[1]] += 1
        if clock < self.next_buy or way.get("nothing") or self.walls < self.full * .5:
            return
        plan = sim.plan
        # 처음에는 싼 병력부터 뽑고, 팩토리 유닛과 시즈탱크는 조금 뒤에 간다. 한 가지만 뽑는 방법은 처음부터 그것만 뽑는다
        want = [f for f in sim.fighters if way["only"] == f.name] if "only" in way else [
            f for f in sim.fighters if f.name not in way.get("skip", ())
            and progress >= (.3 if f.needs_shop else .12 if f.maker == "Terran Factory" else 0)]
        used = sum(self.army[f.name] * f.supply for f in sim.fighters) + sum(
            f.supply for _t, n in self.due for f in sim.fighters if f.name == n) + 4
        choices = []
        for f in want:
            if any(t <= clock for t in self.makers[f.maker]) and used + f.supply <= plan.supply:
                choices.append((self.spent[f.name], f.name, f))
        if way.get("upgrade", True) and progress > .3:
            for key, u in plan.upgrades.items():
                rule = plan.rules["upgrades"][key]
                if self.levels[key] < u["levels"] and self.busy.get(rule["at"], 0) <= clock \
                        and any(f.name in rule["for"] for f in want):
                    choices.append((self.spent["강화"] * 1.3, key, u))
                    break
        if self.bunkers < 3 and progress > .1 and any(f.name == "Terran Marine" for f in want):
            choices.append((self.spent["벙커"] * 2, "벙커", plan.kit["Terran Bunker"]))
        if not choices:
            return
        _s, name, item = min(choices, key=lambda c: (c[0], c[1]))
        if isinstance(item, Fighter):
            cost = item.cost
            if item.needs_shop and not self.shop:
                cost = plan.kit["Terran Machine Shop"]["minerals"]
                if self.money >= cost:
                    self.money -= cost
                    self.shop = 1.0
                    self.next_buy = clock + plan.kit["Terran Machine Shop"]["seconds"]
                return
            if self.money < cost:
                return
            line = self.makers[item.maker]
            line[line.index(min(line))] = clock + item.seconds
            self.due.append((clock + item.seconds, name))
        elif name == "벙커":
            cost = item["minerals"]
            if self.money < cost:
                return
            self.due.append((clock + item["seconds"], name))
        else:
            cost = item["minerals"] + item["more"] * self.levels[name]
            if self.money < cost:
                return
            self.busy[plan.rules["upgrades"][name]["at"]] = clock + item["seconds"]
            self.due.append((clock + item["seconds"], name))
            name = "강화"
        self.money -= cost
        self.spent[name] += cost
        self.next_buy = clock + pause

    def fight(self):
        sim, (eff, share, _p, repair) = self.sim, self.skill
        self.foes.sort(key=lambda g: g[2])
        front = sum(n for f in sim.fighters for n in [self.army[f.name]] if f.slot < 2) + self.bunkers * 3
        gain = 0.0
        for f in sim.fighters:
            n = self.army[f.name]
            if n <= 0:
                continue
            level = self.levels.get(f.power, 0)
            for air in (False, True):
                gun = f.guns[air]
                if not gun:
                    continue
                reach, cool, hits, kind, splash = gun
                shots = n * eff * self.luck * waves.FRAMES / cool
                near = [g for g in self.foes if g[1] > 0 and g[2] <= reach + 40 and sim.role[g[0]]["air"] == air]
                if f.siege and front < 6:
                    shots *= .35                    # 붙은 적은 시즈모드로 못 쏜다
                near.sort(key=lambda g: ((g[0] == "boss") != (f.focus == "대장"), g[2]))
                crowd = sum(g[1] for g in near)
                for g in near:
                    r = sim.role[g[0]]
                    hit = max(.5, (f.damage + f.bonus * level) * FACTOR[kind][r["size"]] - r["armor"]) * hits
                    many = 1 + min(splash - 1, crowd / 12) * .6 if splash > 1 and g[0] != "boss" else 1
                    need = max(1, math.ceil(r["hp"] / hit)) / many
                    dead = min(g[1], shots / need)
                    g[1] -= dead
                    shots -= dead * need
                    gain += dead * r["pay"]
                    if shots <= .01:
                        break
        self.money += gain * share
        self.bank += gain * (1 - share)
        self.foes = [g for g in self.foes if g[1] > .05]
        # 적이 때린다. 한꺼번에 붙을 수 있는 수에는 한계가 있다
        targets = []
        marines = self.army.get("Terran Marine", 0)
        for f in sim.fighters:
            n = self.army[f.name]
            if n > 0:
                out = n - min(n, self.bunkers * 4) if f.name == "Terran Marine" else n
                targets.append([out * (2.5, 1.5, .5)[f.slot], f])
        targets.append([min(self.bunkers, marines / 2 + 1) * 8, "벙커"])
        targets.append([1.5, "건물"])
        whole = sum(t[0] for t in targets)
        room = 12 + min(26, front * 1.2)
        for g in self.foes:
            r = sim.role[g[0]]
            stop = r["reach"]
            if g[2] > stop:
                g[2] = max(stop, g[2] - r["speed"] * waves.FRAMES)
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
                        lost = max(0, lost - (18 * min(self.bunkers, 2) if repair else 0))
                        self.bunkers = max(0, self.bunkers - lost / self.bunker_hp)
                elif t == "건물":
                    self.walls -= mine * max(.5, r["damage"] - 1) * r["hits"]
                else:
                    hit = max(.5, r["damage"] - t.armor - self.levels.get(t.guard, 0)) * r["hits"]
                    self.army[t.name] = max(0, self.army[t.name] - mine / max(1, math.ceil(t.hp / hit)))
        if self.walls <= 0:
            self.alive = False


class Sim:
    def __init__(self, plan, strength, skills, way=None, seed=1):
        self.plan, self.way = plan, way or {}
        self.fighters = [Fighter(plan, n) for n in plan.fighters]
        score = plan.stats[str(plan.roles["main"]["id"])]["destroy_score"]
        self.role = {}
        for key, r in plan.roles.items():
            spec = plan.design["foe"][key]
            s = plan.stats[str(r["id"])]
            _g, reach, cool, hits, _k, splash = waves.weapon_of(plan.stats, r["id"])
            d = waves.enemy_stats(plan.stats, r["id"], {"hp": spec["hp"], "dps": spec["dps"], "armor": spec.get("armor", 0)}, strength)
            self.role[key] = {**d, "reach": reach, "cool": cool, "hits": hits, "splash": splash, "size": s["size"], "air": bool(s["flyer"]),
                              "speed": r["speed"], "pay": plan.design["money"]["per_kill"] * s["destroy_score"] / score}
        rng = random.Random(seed)
        self.lanes = [Lane(self, s, rng) for s in skills]
        land = plan.land
        self.far = [(land.ahead(i, land.nests[i - 1]) - 9) * 32 for i in range(1, len(skills) + 1)]

    def run(self):
        plan, number, clock, quiet, dull = self.plan, 0, 0, 0, 0
        calls = []            # 무리가 나온 시각
        while clock < LONGEST:
            clock += 1
            alive = [x for x in self.lanes if x.alive]
            if not alive:
                return {"won": False, "wave": number, "clock": clock, "dull": dull}
            left = sum(g[1] for x in self.lanes for g in x.foes)
            waiting = any(x.queue for x in self.lanes)
            if number == len(plan.waves) and not waiting and left < 1:
                return {"won": True, "wave": number, "clock": clock, "dull": dull, "calls": calls}
            if number < len(plan.waves) and not waiting and clock > plan.design["money"]["first_wait"] \
                    and left <= plan.caps[plan.waves[max(0, number - 1)]["stage"]] * len(self.lanes):
                w = plan.waves[number]
                number += 1
                calls.append(clock)
                for i, x in enumerate(self.lanes):
                    x.queue += w["size"]
                    for role in ("boss", "escort"):
                        if w[role]:
                            x.foes.append([role, float(w[role]), self.far[i]])
            busy = False
            for i, x in enumerate(self.lanes):
                if x.queue:
                    n = 3 if x.queue >= 3 else 1
                    x.queue -= n
                    x.foes.append(["main", float(n * waves.HORDE_SIZE), self.far[i]])
                if not x.alive:                 # 무너진 기지의 적은 가장 가까운 남은 기지로 간다
                    to = min(alive, key=lambda y: abs(self.lanes.index(y) - i))
                    to.foes += [[r, n, max(d, 450)] for r, n, d in x.foes]
                    x.foes = []
                    continue
                x.buy(clock, self.way, number / len(plan.waves))
                x.fight()
                busy = busy or any(g[2] < 450 for g in x.foes)
            quiet = 0 if busy or clock < plan.design["money"]["first_wait"] else quiet + 1
            dull = max(dull, quiet)
        return {"won": False, "wave": number, "clock": clock, "dull": dull, "stuck": True}


def limit(plan, skills, way=None, seeds=(1, 2)):
    """이 솜씨와 이 방법으로 버티는 가장 센 적."""
    low, high = .02, 40.0

    def holds(s):
        return all(Sim(plan, s, skills, way, seed).run()["won"] for seed in seeds)
    if not holds(low):
        return 0.0
    if holds(high):
        return high
    while high / low > 1.03:
        mid = math.sqrt(low * high)
        low, high = (mid, high) if holds(mid) else (low, mid)
    return low


def settle(plan):
    """적의 세기를 난이도에 맞춘다. (혼자 버티는 세기, 맞춘 세기)"""
    who, seats = TARGET[plan.level], plan.land.seats
    solo, full = limit(plan, [who]), limit(plan, [who] * seats, seeds=(1,))
    best = min(solo, full)
    if best <= .03:
        raise TooWeak("적을 가장 약하게 해도 버티지 못합니다. money.start, money.per_kill 을 늘리거나 kit 의 minerals 를 낮추세요.")
    if max(solo, full) >= 39:
        raise TooWeak("적을 40배로 해도 버팁니다. money 나 kit 의 hp·damage 를 줄이거나 hordes 를 늘리세요.")
    if max(solo, full) > best * 1.9:
        raise TooWeak(f"혼자일 때와 {seats}명일 때의 난이도가 너무 다릅니다(버티는 세기 {solo:.2f} 대 {full:.2f}). stages 의 next_when 을 바꿔 보세요.")
    plan.set_strength(best * MARGIN)
    return solo, best * MARGIN


def ways(plan, solo, strength):
    """한 가지만 뽑을 때, 하나를 안 뽑을 때, 업그레이드를 안 할 때 버티는 세기."""
    who = TARGET[plan.level]
    rows = {n: (limit(plan, [who], {"only": n}) / strength, limit(plan, [who], {"skip": (n,)}) / solo) for n in plan.fighters}
    return rows, limit(plan, [who], {"upgrade": False}) / solo


ALONE, USELESS = .97, 1.05      # 이보다 크면 한 가지만으로 이기는 것이고, 안 뽑는 쪽이 나은 것이다


def tune(plan, rounds=10):
    """우리 유닛과 업그레이드의 값을 조금씩 옮겨 고민이 생기게 한다. 바꾼 것을 {이름: (전, 후)} 로 돌려준다."""
    before = {n: plan.kit[n]["minerals"] for n in plan.fighters} | {k: u["minerals"] for k, u in plan.upgrades.items()}
    worst, saved, until = 9e9, None, time.time() + 45

    def prices():
        return {n: plan.kit[n]["minerals"] for n in plan.fighters}, {k: u["minerals"] for k, u in plan.upgrades.items()}
    for _ in range(rounds):
        rows, plain = ways(plan, *settle(plan))
        bad = sum(max(0, o - ALONE + .04) + max(0, w - USELESS + .02) for o, w in rows.values()) + max(0, plain - USELESS + .02)
        if bad < worst:
            worst, saved = bad, prices()
        if time.time() > until:
            break
        # 여유를 조금 두고 맞춘다. 딱 맞추면 배치만 조금 바꿔도 다시 어긋난다
        strong = [n for n, (only, _w) in rows.items() if only > ALONE - .04]
        weak = [n for n, (_o, without) in rows.items() if without > USELESS - .02 and n not in strong]
        if not strong and not weak and plain <= USELESS - .02:
            break
        for n in strong:
            plan.kit[n]["minerals"] = max(plan.kit[n]["minerals"] + 1, round(plan.kit[n]["minerals"] * 1.1))
        for n in weak:
            plan.kit[n]["minerals"] = max(1, round(plan.kit[n]["minerals"] * .92))
        if plain > USELESS - .02:
            for u in plan.upgrades.values():
                u["minerals"] = max(1, round(u["minerals"] * .85))
    for name, price in saved[0].items():
        plan.kit[name]["minerals"] = price
    for key, price in saved[1].items():
        plan.upgrades[key]["minerals"] = price
    after = {n: plan.kit[n]["minerals"] for n in plan.fighters} | {k: u["minerals"] for k, u in plan.upgrades.items()}
    return {k: (before[k], after[k]) for k in before if before[k] != after[k]}


def pace(plan, run):
    """무리 사이와 단계의 시간이 고른지 본다."""
    out, calls = [], run["calls"]
    if len(calls) < len(plan.waves):
        return out
    for i, gap in enumerate(b - a for a, b in zip(calls, calls[1:])):
        stage = plan.waves[i]["stage"] + 1
        if gap < QUICK:
            out.append(f"무리 {i + 1}번 다음이 {gap}초 만에 옵니다. stages 의 {stage}번째.next_when 을 줄이세요.")
        elif gap > SLOW:
            out.append(f"무리 {i + 1}번에서 {gap}초 동안 막힙니다. stages 의 {stage}번째.size, boss, escort 를 줄이거나 next_when 을 올리세요.")
    ends = calls[1:] + [run["clock"]]
    for s, stage in enumerate(plan.stages, 1):
        spent = sum(b - a for a, b, w in zip(calls, ends, plan.waves) if w["stage"] == s - 1)
        if spent > run["clock"] * LONG_STAGE:
            out.append(f"stages 의 {s}번째가 한 판의 {spent / run['clock']:.0%} 를 차지합니다. waves 를 줄이거나 단계를 나누세요.")
    return out


def judge(plan):
    """난이도를 맞추고 최소 품질을 잰다. 어긋나면 TooWeak."""
    who, seats = TARGET[plan.level], plan.land.seats
    solo, strength = settle(plan)
    found, plain = ways(plan, solo, strength)
    rows, faults = [], []
    labels = {n: plan.rules["fighters"][n]["label"] for n in plan.fighters}
    for name in plan.fighters:
        only, without = found[name]
        rows.append((labels[name], only, without))
        if only >= ALONE:
            faults.append(f"{labels[name]}만 뽑아도 이깁니다(버티는 세기가 맞춘 값의 {only:.2f}배). kit.{name}.minerals 를 올리거나 damage 를 낮추고, "
                          "그 유닛이 약한 적을 foe.boss 나 foe.escort 로 넣으세요(foe.boss.armor 를 올려도 됩니다).")
        if without > USELESS:
            faults.append(f"{labels[name]}{'은' if (ord(labels[name][-1]) - 0xAC00) % 28 else '는'} 안 뽑는 쪽이 더 잘 버팁니다({without:.2f}배). kit.{name}.minerals 를 내리거나 hp·damage 를 키우세요.")
    if plan.upgrades and plain > USELESS:
        faults.append(f"업그레이드를 안 하는 쪽이 더 잘 버팁니다({plain:.2f}배). upgrades 의 minerals 를 내리거나 kit 의 bonus 를 키우세요.")
    lazy = Sim(plan, strength, [who], {"nothing": True}).run()
    if lazy["won"] or lazy["wave"] > len(plan.waves) * .6:
        faults.append(f"가만히 있어도 무리 {lazy['wave']}번까지 버팁니다. base.start 의 병력이나 kit 의 건물 hp 를 줄이세요.")
    table, runs = [], {}
    for skill in SKILL:
        for n in sorted({1, 2, seats}):
            got = [Sim(plan, strength, [skill] * n, None, s).run() for s in range(1, 6 if n == 1 else 4)]
            runs[skill, n] = got
            wins = sum(g["won"] for g in got)
            fail = [g["wave"] for g in got if not g["won"]]
            table.append(f"  {n}인 {skill}: {len(got)}판 중 {wins}판 이김" + (f", 질 때는 무리 {sum(fail) // len(fail)}/{len(plan.waves)}번째" if fail else ""))
    for n in (1, seats):
        if not all(g["won"] for g in runs[who, n]):
            faults.append(f"맞춘 세기에서도 {n}인 {who}이 집니다. 단계 사이에서 물량이 갑자기 뛰는 곳이 없는지 보세요.")
    one = runs[who, 1][0]
    minutes = one["clock"] / 60
    if not 7 <= minutes <= 35:
        faults.append(f"한 판이 {minutes:.0f}분입니다. 7~35분이 되게 부대 수와 무리 수를 고치세요.")
    if one["dull"] > 45:
        faults.append(f"할 일 없이 {one['dull']}초를 기다리는 때가 있습니다. stages 의 next_when 을 올리거나 land.nests 를 당기세요.")
    faults += pace(plan, one)
    below = list(SKILL)[max(0, list(SKILL).index(who) - 1)]        # 한 단계 서툰 사람도 앞부분은 놀 수 있어야 한다
    early = min(g["wave"] for g in runs[below, 1])
    if early < len(plan.waves) * .25:
        faults.append(f"{below}인 사람은 무리 {early}번째에 집니다. 앞쪽 stages 의 size·next_when 을 줄이세요.")
    text = [f"난이도 {plan.level}: 적의 세기 {strength:.2f} (적 체력 {plan.roles['main']['hp']}, 한 대 {plan.roles['main']['damage']} / "
            f"대장 체력 {plan.roles['boss']['hp']}, 한 대 {plan.roles['boss']['damage']}), 한 판 약 {minutes:.0f}분, 가장 긴 빈 시간 {one['dull']}초",
            *table, "  한 가지만 뽑을 때 버티는 세기(1보다 작으면 진다): " + ", ".join(f"{a} {b:.2f}" for a, b, _c in rows),
            "  안 뽑을 때 버티는 세기(1보다 작아야 쓸모가 있다): " + ", ".join(f"{a} {c:.2f}" for a, _b, c in rows) + f", 업그레이드 {plain:.2f}"]
    if faults:
        raise TooWeak("최소 품질에 못 미쳐 맵을 만들지 않습니다.\n- " + "\n- ".join(faults) + "\n" + "\n".join(text)
                      + "\n값만 어긋났다면 --tune 새설계.json 이 우리 유닛과 업그레이드의 값을 맞춰 줍니다.")
    return {"text": "\n".join(text), "strength": strength, "minutes": minutes, "runs": runs, "rows": rows}
