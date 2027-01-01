#!/usr/bin/env python3
"""한 판을 흉내 내어 레벨 안내가 맞는지, 끝까지 깰 수 있는지, 한 가지 방법만으로 이기지는 않는지 잰다.

    python3 balance.py 설계.json [--heads 1] [--plan 섞어] [--tries 4] [--pair 영웅,영웅] [--log] [--judge]

기준은 하나다: 설계가 aim 에 적은 난이도와 길이에 혼자, 절반, 가득에서 모두 맞는가. 그 밖의 것은 알려 주기만 한다.
유닛은 점이고 달라붙는 자리만 센다. 영웅은 물러서지 않고 가까운 적부터 때린다. 실제 조작과 다르므로 숫자는 견주는 데만 쓴다.
"""
from __future__ import annotations

import argparse
import math
import random
import statistics
import sys

import design as D

FPS = 23.81                   # Fastest
STEP = 6                      # 한 걸음의 프레임 수
WALK = 4.0 * FPS / 32         # 표식이 1초에 가는 타일
FACTOR = {1: (.5, .75, 1), 2: (1, .5, .25)}      # 폭발형·진동형이 작은·중간·큰 유닛에 들어가는 몫
CROWD = {1: 6, 2: 8, 3: 10}   # 한 유닛을 둘러싸고 때릴 수 있는 수(작은·중간·큰)
MORE = {"Zerg Mutalisk": 2, "Kukulza (Mutalisk)": 2, "Protoss Reaver": 3, "Warbringer (Reaver)": 3, "Zerg Lurker": 2, "Terran Firebat": 2, "Gui Montag (Firebat)": 2, "Protoss Archon": 2, "Tassadar/Zeratul (Archon)": 2}  # 함께 맞는 수
LIMIT = 240 * 60
WINS = {"쉬움": .75, "보통": .5, "어려움": .25, "아주 어려움": .08}      # 한 판을 끝까지 해서 이기는 몫의 바닥
PLANS = ("섞어", "공격만", "방어만", "강화 없이", "바로 보스")
SIDE = {"left": (.17, .5), "right": (.83, .5), "top": (.5, .2), "bottom": (.5, .8), "center": (.5, .5)}


class Body:
    __slots__ = ("name", "hp", "top", "sh", "stop", "armor", "dmg", "hits", "cd", "rng", "speed", "size", "type", "more",
                 "fly", "low", "high", "score", "x", "y", "wait", "aim", "who", "boss", "tricks")

    def __init__(self, stats, s, bonus=0, plate=0, share=1.0, who=None):
        row, gun, know = stats[s["unit"]], D.guns(stats, s["unit"]), D.known_units()[s["unit"]]
        self.name, self.who = s["unit"], who
        self.top, self.stop = s["hp"], s.get("shields", 0)
        self.hp, self.sh = self.top * share, self.stop * share
        self.armor, self.dmg = s["armor"] + plate, s["damage"] + bonus
        self.hits, self.cd, self.type = max(1, gun["ground_hits"]), max(6, gun["ground_cooldown"]), gun["ground_dmg_type"]
        self.cd = 60 if D.AMMO.get(s["unit"]) == "Protoss Scarab" else self.cd
        self.rng, self.speed = max(18, gun["ground_range"] + know[3]), know[1]
        far = D.U.gun(s["unit"]) or D.U.gun(s["unit"], "air")
        if s["unit"] not in D.measured and far:         # 표에 없는 유닛의 무기는 공용 표에서. 캐리어는 인터셉터 여덟이 한꺼번에 때린다고 본다
            self.cd, self.type, self.rng = max(6, far["cooldown"]), far["type"], max(18, far["range"])
            self.hits = 8 if D.AMMO.get(s["unit"]) == "Protoss Interceptor" else far["hits"]
        self.fly, self.low, self.high = D.flies(stats, s["unit"]), gun["ground_weapon"] < 130, gun["air_weapon"] < 130
        self.size, self.score, self.more = max(1, row["size"]), row["destroy_score"], MORE.get(s["unit"], 0)
        self.x = self.y = self.wait = 0
        self.aim, self.boss, self.tricks = None, False, {t["do"]: t for t in s.get("tricks", [])}

    def can(self, other):
        """저것을 때릴 수 있나. 하늘을 못 쏘는 유닛은 나는 적을 못 때린다."""
        return self.high if other.fly else self.low

    def hit(self, dmg, hits, kind):
        for _ in range(hits):
            left = dmg
            if self.sh > 0:
                took = min(self.sh, left)
                self.sh, left = self.sh - took, left - took
            if left > 0:
                self.hp -= max(.5, (left - self.armor) * FACTOR.get(kind, (1, 1, 1))[self.size - 1])


def fight(ours, foes, field, rng, again=None, call=None):
    """한 싸움. (이겼나, 초, 잡은 것 [(누가, 점수, 보스인가)]). ours 의 체력은 그대로 남는다.

    field 는 싸움터의 칸(size, ours, foes), again 은 쓰러질 때 부적을 쓰는 함수, call 은 무리를 새로 내는 함수다.
    """
    wide, high = field["size"][0] * 32, field["size"][1] * 32

    def stand(bodies, sides, loose):
        for n, b in enumerate(bodies):
            fx, fy = SIDE[sides[n % len(sides)]]
            b.x, b.y = wide * fx + rng.uniform(-loose, loose), high * fy + rng.uniform(-loose, loose) * 1.5
            b.wait, b.aim = rng.uniform(0, 8), None
        return bodies
    stand(ours, [field["ours"]], 24)
    stand(foes, field["foes"], 50)
    kills, t = [], 0
    ours, foes = list(ours), list(foes)
    while ours and foes and t < 420 * FPS:
        t += STEP
        for b in [b for b in foes if b.tricks]:
            more, jump = b.tricks.get("summon"), b.tricks.get("leap")
            if more and t // STEP % max(1, round(more["every"] * FPS / STEP)) == 0 and t <= (more["times"] + .1) * more["every"] * FPS:
                foes += stand(call(more["group"]), field["foes"], 40)
            if jump and t // STEP % max(1, round(jump["every"] * FPS / STEP)) == 0:
                prey = rng.choice(ours)
                b.x, b.y, b.aim = prey.x + 30, prey.y, prey
        for side, other in ((ours, foes), (foes, ours)):
            held, plain = {}, side is ours and any("guard" not in o.tricks for o in foes)
            for b in side:
                if b.aim is not None and (b.aim.hp <= 0 or plain and "guard" in b.aim.tricks or b.rng <= 40 and held.get(id(b.aim), 0) >= CROWD[b.aim.size]):
                    b.aim = None
                if b.aim is None:
                    free = [o for o in other if o.hp > 0 and b.can(o) and not (plain and "guard" in o.tricks) and (b.rng > 40 or held.get(id(o), 0) < CROWD[o.size])]
                    if not free:
                        continue
                    b.aim = min(free, key=lambda o: (o.x - b.x) ** 2 + (o.y - b.y) ** 2)
                o = b.aim
                if b.rng <= 40:
                    held[id(o)] = held.get(id(o), 0) + 1
                gap = math.hypot(o.x - b.x, o.y - b.y) - 20
                b.wait -= STEP
                if gap > b.rng:
                    go = min(b.speed * STEP, gap - b.rng + 1) / (gap + 20)
                    b.x, b.y = b.x + (o.x - b.x) * go, b.y + (o.y - b.y) * go
                    b.aim = o if rng.random() < .8 else None
                elif b.wait <= 0:
                    b.wait += b.cd
                    o.hit(b.dmg, b.hits, b.type)
                    near = [q for q in other if q is not o and q.hp > 0 and b.can(q) and abs(q.x - o.x) < 34 and abs(q.y - o.y) < 34 and not (plain and "guard" in q.tricks)][:b.more]
                    for q in near:
                        q.hit(b.dmg / 2, b.hits, b.type)
                    for q in [o, *near]:
                        if q.hp <= 0 and side is ours:
                            kills.append((b.who, q.score, q.boss))
            if side is ours:
                for b in [b for b in foes if b.hp <= 0 and "rise" in b.tricks]:
                    rise = b.tricks.pop("rise")
                    b.hp, b.sh = b.top * rise["hp"] / 100, 0
                    foes += stand(call(rise.get("group", [])), field["foes"], 40)
                foes = [b for b in foes if b.hp > 0]
            else:
                for b in [b for b in ours if b.hp <= 0]:
                    if again and again(b):
                        b.hp, b.sh = b.top, b.stop
                ours = [b for b in ours if b.hp > 0]
    return bool(ours) and not foes, t / FPS, kills


class Party:
    """한 사람: 데리고 다니는 영웅들과 경험치, 골드, 강화."""

    def __init__(self, run, who, pick):
        self.run, self.who = run, who
        self.band = list(pick)                          # 고른 영웅들. 마을이 보태 준 동료는 뒤에 붙는다
        self.exp = self.gold = self.kills = self.levels = self.charms = self.lost = self.clock = 0
        self.up = {}                                    # 업그레이드 번호 -> 올린 단계
        self.stage, self.left = [0] * len(pick), [1.0] * len(pick)
        self.kinds = sorted({D.upgrades_of(run.stats, c) for c in pick})
        self.save, self.low, self.fought = "home", 0, 0

    def join(self, mate):
        self.band.append({"id": mate["unit"], "stages": [mate]})
        self.stage.append(0)
        self.left.append(1.0)

    def grow(self):
        """레벨은 한 번 오르면 경험치를 잃어도 안 내려간다."""
        levels = self.run.g["growth"]["levels"]
        while self.levels < len(levels) and self.exp >= levels[self.levels]:
            self.levels += 1
            self.spend(len(self.kinds))

    def spend(self, points):
        grow, plan = self.run.g["growth"], self.run.plan
        want = {"공격만": ("공격",), "방어만": ("방어",), "강화 없이": ()}.get(plan, ("공격", "방어"))
        for _ in range(points):
            slots = [(self.up.get(k[w], 0) * (1 if w == 0 else 1.6), k[w]) for k in self.kinds
                     for w, name, top in ((0, "공격", grow["attack"]), (1, "방어", grow["armor"])) if name in want and self.up.get(k[w], 0) + grow["start"] < top]
            if slots:
                pick = min(slots)[1]
                self.up[pick] = self.up.get(pick, 0) + 1

    def body(self, k):
        c = self.band[k]
        s, (attack, armor) = c["stages"][self.stage[k]], D.upgrades_of(self.run.stats, c)
        return Body(self.run.stats, s, s.get("bonus", 0) * self.up.get(attack, 0), self.run.g["growth"]["start"] + self.up.get(armor, 0), self.left[k], self.who)

    def set_level(self, n):
        """레벨 안내를 잴 때: 그 레벨까지 바로 키운다."""
        self.exp = self.run.g["growth"]["levels"][n - 1] if n else 0
        self.grow()

    def rest(self):
        self.left = [1.0] * len(self.band)


class Run:
    def __init__(self, design, stats, teams, plan="섞어", seed=0, log=None):
        self.g, self.stats, self.plan, self.log = {**design, "_purse": D.purse(design)}, stats, plan, log
        self.rng = random.Random(f"{seed} {plan} {[c['id'] for p in teams for c in p]}")
        self.team = [Party(self, n, p) for n, p in enumerate(teams)]
        self.done, self.marks, self.boss_time, self.last_time, self.falls, self.why = [], [], [], 0, 0, ""
        self.gaps = distances(design)
        self.charm, self.forge = (design.get("options", {}).get(k) for k in ("charm", "forge"))
        lose = design.get("lose", {})
        self.limit = min(LIMIT, D.seconds(lose["clock"]) * D.CLOCK if lose.get("clock") else LIMIT)
        self.most = lose.get("falls") or 10 ** 9

    def say(self, text):
        if self.log:
            self.log(text)

    def foes(self, group):
        return [Body(self.stats, self.g["foes"][k]) for k, n in group for _ in range(n)]

    def battle(self, party, foes, field):
        ours, owner = [p.body(k) for p in party for k in range(len(p.band))], [(p, k) for p in party for k in range(len(p.band))]
        idx, big = {id(b): o for b, o in zip(ours, owner)}, any(f.boss for f in foes)

        def again(b):
            p = idx[id(b)][0]
            if big and p.charms > 0:
                p.charms -= 1
                return True
            return False
        won, secs, kills = fight(ours, foes, field, self.rng, again, self.foes)
        fell = set()
        for b in ours:
            p, k = idx[id(b)]
            if b.hp <= 0:
                fell.add((p.who, k))
                self.falls += 1
                p.left[k], p.exp = self.g["fall"]["hp"] / 100, max(0, p.exp - self.g["fall"]["exp"])
            else:
                p.left[k] = (b.hp + b.sh) / (b.top + b.stop)
        purse = self.g["_purse"]
        for who, score, _ in kills:
            p = next(p for p in party if p.who == who)
            p.exp, p.kills = p.exp + score, p.kills + 1
            p.gold += purse["kill"] if purse and p.kills <= purse["most"] else 0
        for p in party:
            p.grow()
        return won, secs, fell

    def open_villages(self):
        return [v for v in self.g["villages"] if v["id"] not in self.done and set(v.get("gate", {}).get("after", [])) <= set(self.done)]

    def reachable(self, a, b):
        return self.gaps(tuple(sorted(self.closed())))[a].get(b)

    def closed(self):
        return [v["id"] for v in self.g["villages"] if "gate" in v and not set(v["gate"]["after"]) <= set(self.done)]

    def upgraded(self, p):
        return all(p.stage[k] == len(c["stages"]) - 1 for k, c in enumerate(p.band))

    def home(self, p, at):
        """가장 가까운 구한 마을로 가서 낫고, 골드를 쓴다: 승급, 부적, 강화 점수 차례."""
        way = [(self.reachable(at, t), t) for t in ["home", *self.done] if self.reachable(at, t) is not None]
        far, p.save = min(way) if way else (40, "home")
        p.clock += far / WALK + 3
        p.rest()
        for u, up in enumerate(self.g["promote"]):
            for k, c in enumerate(p.band):
                if up["village"] in self.done and p.stage[k] == u and u + 1 < len(c["stages"]) and p.exp >= up["exp"] and p.gold >= up["gold"]:
                    p.gold -= up["gold"]
                    p.stage[k] += 1
                    p.clock += 2 * (self.reachable(p.save, up["village"]) or 0) / WALK + 3
        if self.charm and self.plan == "부적" and self.charm["village"] in self.done:
            while p.charms < self.charm["max"] and p.gold >= self.charm["price"] and self.upgraded(p):
                p.gold, p.charms = p.gold - self.charm["price"], p.charms + 1
        if self.forge and self.forge["village"] in self.done and self.plan != "강화 없이":
            while self.upgraded(p) and p.gold >= self.forge["price"]:
                p.gold -= self.forge["price"]
                p.spend(self.forge["points"])
        return p.save

    def out(self, clock):
        """시간이나 쓰러진 횟수로 졌나."""
        self.why = "시계" if clock >= self.limit else "쓰러짐" if self.falls >= self.most else ""
        return bool(self.why)

    def grind(self, p, goal):
        """goal 레벨이 될 때까지 갈 수 있는 지역에서 싸운다."""
        at, bad = self.home(p, p.save), 0
        salve = any(D.gives(v, "salve") for v in self.g["villages"] if v["id"] in self.done)
        while p.levels < goal and not self.out(p.clock):
            zones = [z for z in self.g["zones"] if self.reachable("home", z["id"]) is not None]
            fit = [z for z in zones if z["level"] <= p.levels + 1 - p.low]
            zone = max(fit or [min(zones, key=lambda z: z["level"])], key=lambda z: z["level"])
            far = self.reachable(at, zone["id"])
            p.clock += (far if far is not None else 40) / WALK
            at = zone["id"]
            while p.levels < goal and not self.out(p.clock):
                pack = self.rng.choice(zone["packs"])
                won, secs, _ = self.battle([p], self.foes(pack["group"]), self.g["arenas"][zone["arena"]])
                p.fought += 1
                p.clock += secs + 9                     # 다음 적까지 걷고, 옮겨지는 동안
                if won:
                    p.gold += pack.get("gold", 0)
                    bad = 0
                    if salve:
                        p.rest()
                else:
                    p.lost += 1
                    bad += 1
                    p.low = min(3, p.low + (bad >= 2))
                    p.left = [self.g["fall"]["hp"] / 100] * len(p.band)
                    at = p.save
                    break
                if min(p.left) < .45:
                    break
                if p.fought % 12 == 0:
                    p.low = max(0, p.low - 1)
                    break
            at = self.home(p, at)

    def chief(self, v):
        """보스와 부하. 사람이 늘면 부하의 수만 는다."""
        out = [Body(self.stats, b) for b in v.get("bosses", [v.get("boss")])]
        for b in out:
            b.boss = True
        return out + self.foes(D.crew(self.g, v, len(self.team)))

    def boss(self, v):
        return self.chief(v), self.g["arenas"][v["arena"]]

    def last(self):
        return self.chief(self.g["final"]), self.g["final"]

    def rescued(self, v):
        self.done.append(v["id"])
        for p in self.team:
            p.exp, p.gold, p.save = p.exp + v["exp"], p.gold + v["gold"], v["id"]
            for g in D.gives(v, "mate"):
                p.join(self.g["mates"][g["id"]])
            p.grow()
            p.spend(sum(g["n"] for g in D.gives(v, "points")))

    def play(self):
        extra, top, final = {}, len(self.g["growth"]["levels"]), self.g.get("final")
        while self.open_villages():
            v = min(self.open_villages(), key=lambda v: v["level"])
            need = 0 if self.plan == "바로 보스" else v["level"]
            for p in self.team:
                self.grind(p, min(top, need + extra.get(v["id"], 0)))
                p.rest()
            now = max(p.clock for p in self.team)
            if self.out(now):
                return False, now
            now += (self.reachable("home", v["id"]) or 60) / WALK / 2
            won, secs, _ = self.battle(self.team, *self.boss(v))
            self.say(f"{now / 60:5.1f}분 {v['id']} 보스 {'잡음' if won else '짐'} {secs:.0f}초  " + self.state())
            for p in self.team:
                p.clock = now + secs + 5
            if won:
                self.marks.append((v["id"], now + secs))
                self.boss_time.append(secs)
                self.rescued(v)
            else:
                extra[v["id"]] = extra.get(v["id"], 0) + 1
                if self.out(now) or self.plan == "바로 보스" and extra[v["id"]] > 12 or extra[v["id"]] > 40:
                    return False, now
        now = max(p.clock for p in self.team)
        if not final:
            return not self.out(now), now
        goal = 0 if self.plan == "바로 보스" else final["level"]
        for again in range(30 if final.get("retry") else 1):
            for p in self.team:
                self.grind(p, min(top, goal + again))
                while goal and not self.upgraded(p) and p.levels < top and not self.out(p.clock):
                    self.grind(p, p.levels + 1)
                p.rest()
            now = max(p.clock for p in self.team) + final.get("gather", 0)
            if self.out(now):
                return False, now
            won, secs, _ = self.battle(self.team, *self.last())
            self.last_time = secs
            self.say(f"{now / 60:5.1f}분 마지막 {'이김' if won else '짐'} {secs:.0f}초  " + self.state())
            for p in self.team:
                p.clock = now + secs + 5
            if won or self.out(now):
                return won, now + secs
        self.why = "마지막 싸움"
        return False, now + secs

    def state(self):
        return " | ".join(f"{'+'.join(c['id'] for c in p.band)} 레벨{p.levels} 경험치{p.exp:.0f} 골드{p.gold} 승급{sum(p.stage)} 짐{p.lost}" for p in self.team)


def distances(design):
    """닫힌 문을 피해 가는 거리(타일). 문은 그 마을 앞을 막는다고 본다."""
    where = D.places(design)
    made = {}

    def table(closed):
        if closed in made:
            return made[closed]
        gates = {v["id"]: tuple(v["gate"].get("road", ())) for v in design["villages"] if "gate" in v}
        shut = {frozenset(gates[c]) for c in closed}
        far = {a: {b: 0 if a == b else None for b in where} for a in where}
        roads = [(a, b, math.dist(where[a], where[b]) * 1.12) for a, b, *_ in design["roads"] if frozenset((a, b)) not in shut]
        for a in where:
            line = [a]
            while line:
                x = line.pop(0)
                for p, q, d in roads + [(q, p, d) for p, q, d in roads]:
                    if p == x and (far[a][q] is None or far[a][x] + d < far[a][q] - 1e-6):
                        far[a][q] = far[a][x] + d
                        line.append(q)
        made[closed] = far
        return far
    return table


def picks(design, heads, seed):
    """겹치지 않게 나눠 고른 영웅들. seed 를 돌리면 모든 영웅이 고루 나온다.

    나는 보스가 있으면 안내대로 저마다 하늘을 쏘는 영웅을 하나는 챙긴다고 본다. 모자라면 있는 만큼만 나눈다.
    """
    cs, size = list(design["classes"]), design["party"]["size"]
    random.Random(f"{seed // len(cs)} 고르기").shuffle(cs)
    turn = seed % len(cs)
    cs = (cs[turn:] + cs[:turn]) * D.copies(design)      # 한 영웅을 여럿이 고를 수 있으면 그만큼 되풀이한다. 한 사람은 늘 서로 다른 영웅이다
    teams, rest, stats = [cs[n * size:(n + 1) * size] for n in range(heads)], cs[heads * size:], D.unit_stats()
    need, weak = [], D.helpers(design, stats)
    if weak:                                            # 때릴 무기가 없는 영웅만 데려가지는 않는다
        need.append({c["id"] for c in design["classes"]} - set(weak))
    if any(D.flies(stats, b["unit"]) for _, b in D.chiefs(design)):
        need.append(set(D.shooters(design, stats)))
    for able in need:
        aims = lambda row: [c for c in row if c["id"] in able]
        for team in teams:
            if not aims(team):
                give = next((row for row in [rest, *teams] if aims(row) and (row is rest or len(aims(row)) > 1 and team[-1] not in row)), None)
                if give is not None:
                    a, b = give.index(aims(give)[0]), len(team) - 1
                    team[b], give[a] = give[a], team[b]
    return teams


def counts(design):
    """난이도를 재는 인원: 혼자, 절반, 가득."""
    return sorted({1, math.ceil(design["players"] / 2), design["players"]})


def trial(design, stats, v, level, heads, tries, seed=0):
    """그 레벨로 보스에게 갔을 때 (이기는 몫, 이긴 판의 초, 이긴 짝들). v 가 없으면 마지막 싸움이다.

    승급과 마을이 준 것은 그때까지 받을 수 있었으면 받은 것으로 본다.
    """
    times, teams = [], []
    chain = D.order(design)
    before = chain[:chain.index(v["id"])] if v else chain
    for n in range(tries):
        run = Run(design, stats, picks(design, heads, n + seed), seed=n + 100)
        for p in run.team:
            p.set_level(level)
            for w in (w for w in design["villages"] if w["id"] in before and not (v and w["id"] == v["id"])):
                p.spend(sum(g["n"] for g in D.gives(w, "points")))
                for g in D.gives(w, "mate"):
                    p.join(design["mates"][g["id"]])
            for u, up in enumerate(design["promote"]):
                if up["village"] in before and p.exp >= up["exp"]:
                    for k in range(design["party"]["size"] if v is None else 1):
                        p.stage[k] = min(u + 1, len(p.band[k]["stages"]) - 1)
        foes, field = run.boss(v) if v else run.last()
        won, secs, _ = run.battle(run.team, foes, field)
        if won:
            times.append(secs)
        teams.append((won, [c["id"] for p in run.team for c in p.band[:design["party"]["size"]]]))
    return len(times) / tries, statistics.median(times) if times else 0, teams


def judge(design, stats, tries=None):
    """(거절할 까닭, 잰 것과 알림을 적은 줄들). 혼자, 절반, 가득에서 모두 고른 난이도여야 한다."""
    bad, lines, aim, bend = [], [], design["aim"], design.get("bend", {})
    low, high = D.HARD[aim["hard"]]
    note = lambda key, line: key in bend or lines.append("알림: " + line)
    spots = [*design["villages"], *([None] if design.get("final") else [])]
    hero, unsure, means, whole = {c["id"]: [] for c in design["classes"]}, False, {}, {}
    # 1. 안내한 레벨로 간 보스전이 고른 난이도에 맞나
    lines.append("보스전을 이기는 몫 (" + ", ".join(f"{h}명" for h in counts(design)) + ")")
    for v in spots:
        where, need, boss = (f"villages {v['id']}", v["level"], v["boss"]) if v else ("final", design["final"]["level"], design["final"]["bosses"][0])
        odd = D.hunted(stats, v or design["final"])      # 나는 보스와 리버는 재 보기만 하고 거절하지 않는다
        unsure |= bool(odd)
        fault = (lambda line: note("rough", line + f" ({', '.join(odd)} 라 어림일 뿐입니다)")) if odd else bad.append
        row = []
        for heads in counts(design):
            good, secs, teams = trial(design, stats, v, need, heads, 24 if heads == 1 else 12)
            row.append((heads, good, secs))
            means.setdefault(heads, []).append((good, bool(odd)))
            for won, ids in teams:
                for i in ids:
                    hero[i].append(won)
            if good < low / 2:
                fault(f"{where}: {heads}명이 안내한 레벨 {need} 로 가면 {good:.0%} 만 이깁니다. 고른 난이도({aim['hard']})보다 훨씬 셉니다. 보스나 crowd 를 낮추거나 level 을 올리세요")
            if secs > 300:
                fault(f"{where}: {heads}명의 싸움이 {secs:.0f}초나 걸립니다. 보스의 hp 를 낮추세요")
        early = trial(design, stats, v, need // 3, 1, 12)[0]
        more = ", ".join(f"{k} {n}" for k, n in D.crew(design, v or design["final"], design["players"])) or "없음"
        lines.append(f"  {where} 레벨 {need}: " + " / ".join(f"{g:.0%} {s:.0f}초" for _, g, s in row) + f", 레벨 {need // 3} 로 혼자 가면 {early:.0%}, 가득일 때 부하 {more}" + " (어림)" * bool(odd))
        want = boss.get("seconds")
        if row[0][1] and want and not want / 2 <= row[0][2] <= want * 2:
            note("hard", f"{where}: 혼자 {row[0][2]:.0f}초 걸려 적은 seconds {want} 와 다릅니다. tune.py 로 다시 맞추세요")
        if early > .7 and aim["hard"] != "쉬움":
            note("early", f"{where}: 레벨 {need // 3} 로 가도 {early:.0%} 이깁니다. 싸워서 키울 까닭이 약합니다")
    for heads, rows in means.items():
        sure = [g for g, odd in rows if not odd]
        whole[heads] = statistics.mean(g for g, _ in rows)
        mean = statistics.mean(sure) if sure else None
        lines.append(f"{heads}명 보스전 평균 {whole[heads]:.0%}" + (f", 제대로 잰 것만 {mean:.0%}" if sure and len(sure) < len(rows) else "") + f" (고른 난이도 {aim['hard']}: {low:.0%}~{high:.0%})")
        if sure and not low <= mean <= high:
            bad.append(f"{heads}명이 보스전을 평균 {mean:.0%} 이깁니다. aim.hard 가 {aim['hard']} 이면 {low:.0%}~{high:.0%} 여야 합니다. " + ("보스를 낮추거나" if mean < low else "보스를 올리거나") + (" crowd 를 고치거나" if heads > 1 else "") + " aim.hard 를 바꾸세요")
    if whole[1] > min(whole.values()) + .2:
        note("crowd", f"혼자가 여럿보다 쉽습니다({', '.join(f'{h}명 {m:.0%}' for h, m in whole.items())}). crowd 를 줄이세요")
    share = {k: statistics.mean(w) for k, w in hero.items() if w}
    lines.append("그 영웅이 낀 팀이 이기는 몫: " + ", ".join(f"{k} {w:.0%}" for k, w in share.items()))
    weak = [k for k, w in share.items() if w < statistics.mean(share.values()) * .75]
    if weak:
        note("hero", f"classes {', '.join(weak)}: 이 영웅이 끼면 눈에 띄게 덜 이깁니다. 일부러 어려운 영웅이면 hint 에 적으세요")
    if bad:
        return bad, lines
    # 2. 한 판 전체. 어림으로 잰 보스가 끼면 승률과 길이도 어림이라 거절하지 않는다
    fault = (lambda line: note("rough", line + " (나는 보스나 리버가 있어 어림입니다)")) if unsure else bad.append
    for heads in counts(design):
        many = tries or (10 if heads == 1 else 6)
        games = [Run(design, stats, picks(design, heads, k), seed=k) for k in range(many)]
        ends = [g.play() for g in games]
        wins, mins = sum(w for w, _ in ends), [t / 60 for w, t in ends if w] or [t / 60 for _, t in ends]
        long = statistics.median(mins)
        steps = [(b - a) / 60 for g, (_, end) in zip(games, ends) for a, b in zip([0] + [t for _, t in g.marks], [t for _, t in g.marks] + [end] * bool(design.get("final")))] or [0]
        first = statistics.median(min([t for _, t in g.marks], default=LIMIT) / 60 for g in games)
        why = [g.why for (w, _), g in zip(ends, games) if not w]
        lines.append(f"{heads}명 한 판: {wins}/{many} 이김{' (진 까닭 ' + ', '.join(sorted(set(filter(None, why)))) + ')' if any(why) else ''}, {long:.0f}분(적은 길이 {aim['minutes']}분), 첫 마을 {first:.0f}분, "
                     f"마을 사이 {statistics.median(steps):.1f}분(가장 긴 것 {max(steps):.0f}), 마지막 싸움 {statistics.median(g.last_time for g in games):.0f}초, "
                     f"한 사람이 싸움 {statistics.median(p.fought for g in games for p in g.team):.0f}번, 모두 쓰러진 횟수 {statistics.median(g.falls for g in games):.0f}, 끝에 남은 골드 {statistics.median(p.gold for g in games for p in g.team):.0f}")
        if wins / many < WINS[aim["hard"]]:
            fault(f"{heads}명이 {many}판에 {wins}판만 이깁니다. aim.hard 가 {aim['hard']} 이면 {WINS[aim['hard']]:.0%} 는 넘어야 합니다. 마지막 싸움이나 lose 를 고치세요")
        if aim["hard"] in ("어려움", "아주 어려움") and wins == many:
            note("hard", f"{heads}명이 {many}판을 다 이깁니다. 져도 다시 할 수 있어 끝내 이기는 것이니, 더 어렵게 하려면 lose.falls 나 lose.clock 을 조이세요")
        if not .6 <= long / aim["minutes"] <= 1.67:
            fault(f"{heads}명이 {long:.0f}분 걸립니다. aim.minutes 는 {aim['minutes']}분입니다. growth.levels 와 마을의 level 을 고치거나 aim.minutes 를 바꾸세요")
        if first > max(14, aim["minutes"] / 3):
            note("length", f"{heads}명이 첫 마을을 구하는 데 {first:.0f}분 걸립니다. 앞이 늘어질 수 있습니다")
        if max(steps) > 45:
            note("length", f"{heads}명일 때 한 마을을 구하는 데 {max(steps):.0f}분 걸린 판이 있습니다")
    # 3. 한 가지만 되풀이하기, 선택 항목. 혼자일 때로 재고 알려 주기만 한다
    many = tries or 5
    cost = lambda plan: (lambda e: sum(t / 60 for _, t in e) / max(.5, sum(w for w, _ in e)))([Run(design, stats, picks(design, 1, k), plan, seed=k).play() for k in range(many)])
    base = cost("섞어")
    for plan in PLANS[1:]:
        by = cost(plan) / base
        lines.append(f"{plan}: 한 번 이기는 데 {by:.2f}배")
        if by < 1.1:
            note("upgrade", f"{plan} 해도 거의 같습니다({by:.2f}배). 고를 것이 약합니다")
    if design.get("options", {}).get("charm"):
        lines.append(f"부적을 사며: 한 번 이기는 데 {cost('부적') / base:.2f}배")
    return bad, lines


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--heads", type=int, default=1, help="사람 수")
    ap.add_argument("--plan", default="섞어", choices=[*PLANS, "부적"])
    ap.add_argument("--tries", type=int, default=4)
    ap.add_argument("--pair", help="한 사람이 고른 영웅 id 들을 쉼표로")
    ap.add_argument("--log", action="store_true")
    ap.add_argument("--judge", action="store_true", help="모든 기준으로 잰다")
    a = ap.parse_args()
    design, stats = D.load(a.design), D.unit_stats()
    D.check(design, stats)
    if a.judge:
        bad, lines = judge(design, stats)
        print("\n".join(lines + ["거절: " + b for b in bad]))
        return bool(bad)
    for k in range(a.tries):
        teams = picks(design, a.heads, k)
        if a.pair:
            teams = [[next(c for c in design["classes"] if c["id"] == i) for i in a.pair.split(",")]]
        run = Run(design, stats, teams, a.plan, k, print if a.log else None)
        won, t = run.play()
        print(f"{'이김' if won else '짐 ' + run.why} {t / 60:.0f}분  {run.state()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
