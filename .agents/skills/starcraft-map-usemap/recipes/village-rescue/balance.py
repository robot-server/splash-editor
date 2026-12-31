#!/usr/bin/env python3
"""한 판을 흉내 내어 레벨 안내가 맞는지, 끝까지 깰 수 있는지, 한 가지 방법만으로 이기지는 않는지 잰다.

    python3 balance.py 설계.json [--heads 1] [--plan 섞어] [--tries 4] [--pair 영웅,영웅] [--log]

유닛은 점이고 달라붙는 자리만 센다. 영웅은 물러서지 않고 가까운 적부터 때린다. 실제 조작과 다르므로 숫자는 견주는 데만 쓴다.
"""
from __future__ import annotations

import argparse
import itertools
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
MORE = {"Terran Firebat": 2, "Gui Montag (Firebat)": 2, "Protoss Archon": 2, "Tassadar/Zeratul (Archon)": 2}  # 함께 맞는 수
LIMIT = 180 * 60
# 기준. 근거는 NOTES.md 의 "최소 품질" 에 있다
PASS = {"win": .75, "minutes": (18, 80), "gap": (1.5, 25), "stuck": 45, "advice": .6, "early": .4, "first": .7, "slower": 1.15,
        "last": (20, 240), "boss": 12, "charm": .1, "hero": .6, "first_town": 14, "pack": (.75, .3, .88)}
PLANS = ("섞어", "공격만", "방어만", "강화 없이", "바로 보스")


class Body:
    __slots__ = ("name", "hp", "top", "sh", "stop", "armor", "dmg", "hits", "cd", "rng", "speed", "size", "type", "more",
                 "score", "x", "y", "wait", "aim", "who", "boss")

    def __init__(self, stats, s, bonus=0, plate=0, share=1.0, who=None):
        row, gun, know = stats[s["unit"]], D.guns(stats, s["unit"]), D.known_units()[s["unit"]]
        self.name, self.who = s["unit"], who
        self.top, self.stop = s["hp"], s.get("shields", 0)
        self.hp, self.sh = self.top * share, self.stop * share
        self.armor, self.dmg = s["armor"] + plate, s["damage"] + bonus
        self.hits, self.cd, self.type = max(1, gun["ground_hits"]), max(6, gun["ground_cooldown"]), gun["ground_dmg_type"]
        self.rng, self.speed = max(18, gun["ground_range"] + know[3]), know[1]
        self.size, self.score, self.more = max(1, row["size"]), row["destroy_score"], MORE.get(s["unit"], 0)
        self.x = self.y = self.wait = 0
        self.aim, self.boss = None, False

    def hit(self, dmg, hits, kind):
        for _ in range(hits):
            left = dmg
            if self.sh > 0:
                took = min(self.sh, left)
                self.sh, left = self.sh - took, left - took
            if left > 0:
                self.hp -= max(.5, (left - self.armor) * FACTOR.get(kind, (1, 1, 1))[self.size - 1])


def fight(ours, foes, size, rng, again=None):
    """한 싸움. (이겼나, 초, 잡은 것 [(누가, 점수)]). ours 의 체력은 그대로 남는다. again 은 쓰러질 때 부적을 쓰는 함수."""
    wide, high = size[0] * 32, size[1] * 32
    for n, b in enumerate(ours):
        b.x, b.y = wide * .15 + rng.uniform(-24, 24), high * (.35 + .1 * n) + rng.uniform(-10, 10)
    for b in foes:
        b.x, b.y = wide * .85 + rng.uniform(-50, 50), high * .5 + rng.uniform(-90, 90)
    for b in ours + foes:
        b.wait, b.aim = rng.uniform(0, 8), None
    kills, t, start = [], 0, len(foes)
    ours, foes = list(ours), list(foes)
    while ours and foes and t < 420 * FPS:
        t += STEP
        for side, other in ((ours, foes), (foes, ours)):
            held = {}
            for b in side:
                if b.aim is not None and (b.aim.hp <= 0 or b.rng <= 40 and held.get(id(b.aim), 0) >= CROWD[b.aim.size]):
                    b.aim = None
                if b.aim is None:
                    free = [o for o in other if o.hp > 0 and (b.rng > 40 or held.get(id(o), 0) < CROWD[o.size])]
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
                    near = [q for q in other if q is not o and q.hp > 0 and abs(q.x - o.x) < 34 and abs(q.y - o.y) < 34][:b.more]
                    for q in near:
                        q.hit(b.dmg / 2, b.hits, b.type)
                    for q in [o, *near]:
                        if q.hp <= 0 and side is ours:
                            kills.append((b.who, q.score, q.boss))
            if side is ours:
                foes = [b for b in foes if b.hp > 0]
            else:
                for b in [b for b in ours if b.hp <= 0]:
                    if again and again(b):
                        b.hp, b.sh = b.top, b.stop
                ours = [b for b in ours if b.hp > 0]
    return bool(ours) and not foes, t / FPS, kills


class Party:
    """한 사람: 영웅 둘과 경험치, 골드, 강화."""

    def __init__(self, run, who, pair):
        self.run, self.who, self.pair = run, who, pair
        self.exp = self.gold = self.spent = 0
        self.up = {}                                    # 업그레이드 번호 -> 단계
        self.stage = [0, 0]
        kinds = [D.upgrades_of(run.stats, c) for c in pair]
        self.points = 1 if kinds[0] == kinds[1] else 2
        self.kinds = sorted(set(kinds))
        self.left = [1.0, 1.0]                          # 남은 체력의 몫
        self.levels = self.charms = self.lost = self.clock = 0
        self.save, self.low, self.fought = "home", 0, 0

    def grow(self):
        """레벨은 한 번 오르면 경험치를 잃어도 안 내려간다."""
        levels, grow = self.run.g["growth"]["levels"], self.run.g["growth"]
        while self.levels < len(levels) and self.exp >= levels[self.levels]:
            self.levels += 1
            for _ in range(self.points):
                self.spent += 1
                plan = self.run.plan
                if plan == "강화 없이":
                    continue
                want = ("공격", "방어") if plan in ("섞어", "바로 보스", "부적") else ("공격",) if plan == "공격만" else ("방어",)
                slots = [(self.up.get(k[w], 0) * (1 if w == 0 else 1.6), k[w]) for k in self.kinds
                         for w, name, top in ((0, "공격", grow["attack"]), (1, "방어", grow["armor"]))
                         if name in want and self.up.get(k[w], 0) < top]
                if slots:
                    pick = min(slots)[1]
                    self.up[pick] = self.up.get(pick, 0) + 1

    def body(self, k, full=False):
        c = self.pair[k]
        s, (attack, armor) = c["stages"][self.stage[k]], D.upgrades_of(self.run.stats, c)
        b = Body(self.run.stats, s, s["bonus"] * self.up.get(attack, 0), D.START_LEVEL + self.up.get(armor, 0),
                 1 if full else self.left[k], self.who)
        return b

    def set_level(self, n):
        """레벨 안내를 잴 때: 그 레벨까지 바로 키운다. 승급은 그 경험치로 할 수 있을 때만."""
        self.exp = self.run.g["growth"]["levels"][n - 1] if n else 0
        self.grow()


class Run:
    def __init__(self, design, stats, pairs, plan="섞어", seed=0, log=None):
        self.g, self.stats, self.plan, self.log = design, stats, plan, log
        self.rng = random.Random(f"{seed} {plan} {[c['id'] for p in pairs for c in p]}")
        self.team = [Party(self, n, p) for n, p in enumerate(pairs)]
        self.done, self.marks, self.boss_time, self.last_time = [], [], [], 0
        self.gaps = distances(design)
        self.charm = design.get("options", {}).get("charm") if plan == "부적" else None

    def say(self, text):
        if self.log:
            self.log(text)

    def foes(self, group, share=1.0):
        return [Body(self.stats, self.g["foes"][k]) for k, n in group for _ in range(n)]

    def battle(self, party, foes, size, last=False):
        ours = [p.body(k) for p in party for k in (0, 1)]
        owner = [(p, k) for p in party for k in (0, 1)]
        idx = {id(b): o for b, o in zip(ours, owner)}
        fell = set()

        def again(b):
            p = idx[id(b)][0]
            if p.charms > 0:
                p.charms -= 1
                return True
            return False
        won, secs, kills = fight(ours, foes, size, self.rng, again if self.charm and any(f.boss for f in foes) else None)
        for b in ours:
            p, k = idx[id(b)]
            if b.hp <= 0:
                fell.add((p.who, k))
                p.left[k] = self.g["fall"]["hp"] / 100
                p.exp = max(0, p.exp - self.g["fall"]["exp"])
            else:
                p.left[k] = (b.hp + b.sh) / (b.top + b.stop)
        for who, score, _ in kills:
            party_of = next(p for p in party if p.who == who)
            party_of.exp += score
        for p in party:
            p.grow()
        return won, secs, fell

    def open_villages(self):
        return [v for v in self.g["villages"] if v["id"] not in self.done and set(v.get("gate", {}).get("after", [])) <= set(self.done)]

    def reachable(self, a, b):
        return self.gaps(tuple(sorted(self.closed())))[a].get(b)

    def closed(self):
        return [v["id"] for v in self.g["villages"] if "gate" in v and not set(v["gate"]["after"]) <= set(self.done)]

    def towns(self):
        return ["home", *self.done]

    def home(self, p, at):
        """가장 가까운 구한 마을로 가서 낫는다."""
        way = [(self.reachable(at, t), t) for t in self.towns() if self.reachable(at, t) is not None]
        far, p.save = min(way) if way else (40, "home")
        p.clock += far / WALK + 3
        p.left, spot = [1.0, 1.0], p.save
        up = self.g["promote"]
        if up["village"] in self.done:
            for k in (0, 1):
                if not p.stage[k] and p.exp >= up["exp"] and p.gold >= up["gold"]:
                    p.gold -= up["gold"]
                    p.stage[k] = 1
                    p.clock += 2 * (self.reachable(spot, up["village"]) or 0) / WALK + 3
                    self.marks.append(("승급", p.clock))
        if self.charm and self.charm["village"] in self.done:
            while p.charms < self.charm["max"] and p.gold >= self.charm["price"] and all(p.stage):
                p.gold -= self.charm["price"]
                p.charms += 1
        return spot

    def grind(self, p, goal):
        """goal 레벨이 될 때까지 갈 수 있는 지역에서 싸운다."""
        at, bad = self.home(p, p.save), 0
        while p.levels < goal and p.clock < LIMIT:
            zones = [z for z in self.g["zones"] if self.reachable("home", z["id"]) is not None]
            fit = [z for z in zones if z["level"] <= p.levels + 1 - p.low]
            zone = max(fit or [min(zones, key=lambda z: z["level"])], key=lambda z: z["level"])
            far = self.reachable(at, zone["id"])
            p.clock += (far if far is not None else 40) / WALK
            at = zone["id"]
            while p.levels < goal and p.clock < LIMIT:
                pack = self.rng.choice(zone["packs"])
                won, secs, fell = self.battle([p], self.foes(pack["group"]), self.g["arena"]["size"])
                p.fought += 1
                p.clock += secs + 9                     # 다음 적까지 걷고, 옮겨지는 동안
                if won:
                    p.gold += pack["gold"]
                    bad = 0
                else:
                    p.lost += 1
                    bad += 1
                    p.low = min(3, p.low + (bad >= 2))
                    p.left = [self.g["fall"]["hp"] / 100] * 2
                    at = p.save
                    break
                if min(p.left) < .45:
                    break
                if p.fought % 12 == 0:
                    p.low = max(0, p.low - 1)
                    break
            at = self.home(p, at)

    def share(self):
        return self.g["crowd"][len(self.team) - 1] / 100

    def boss(self, v):
        foe = Body(self.stats, v["boss"], share=self.share())
        foe.boss = True
        return [foe, *self.foes(D.escort(self.g, v, len(self.team)) * len(self.team))]

    def last(self):
        chiefs = [Body(self.stats, b, share=self.share()) for b in self.g["final"]["bosses"]]
        for b in chiefs:
            b.boss = True
        return chiefs + self.foes(D.escort(self.g, self.g["final"], len(self.team)) * len(self.team))

    def play(self):
        extra = {}
        while self.open_villages():
            v = min(self.open_villages(), key=lambda v: v["level"])
            need = 0 if self.plan == "바로 보스" else v["level"]
            for p in self.team:
                self.grind(p, min(len(self.g["growth"]["levels"]), need + extra.get(v["id"], 0)))
                p.left = [1.0, 1.0]
            now = max(p.clock for p in self.team)
            if now >= LIMIT:
                return False, now
            now += (self.reachable("home", v["id"]) or 60) / WALK / 2
            won, secs, _ = self.battle(self.team, self.boss(v), self.g["arena"]["size"])
            self.say(f"{now / 60:5.1f}분 {v['id']} 보스 {'잡음' if won else '짐'} {secs:.0f}초  " + self.state())
            for p in self.team:
                p.clock = now + secs + 5
            if won:
                self.done.append(v["id"])
                self.marks.append((v["id"], now + secs))
                self.boss_time.append(secs)
                for p in self.team:
                    p.exp, p.gold, p.save = p.exp + v["exp"], p.gold + v["gold"], v["id"]
                    p.grow()
            else:
                extra[v["id"]] = extra.get(v["id"], 0) + 1
                if self.plan == "바로 보스" and extra[v["id"]] > 12:
                    return False, now
        if self.plan != "바로 보스":
            up = self.g["promote"]
            for p in self.team:
                self.grind(p, self.g["final"]["level"])
                while not all(p.stage) and p.clock < LIMIT and up["gold"] < 1e6:
                    self.grind(p, min(len(self.g["growth"]["levels"]), p.levels + 1))
                    if p.levels == len(self.g["growth"]["levels"]):
                        break
        now = max(p.clock for p in self.team) + 20
        if now >= LIMIT:
            return False, now
        for p in self.team:
            p.left = [1.0, 1.0]
        won, secs, _ = self.battle(self.team, self.last(), self.g["final"]["size"], True)
        self.last_time = secs
        self.say(f"{now / 60:5.1f}분 마지막 {'이김' if won else '짐'} {secs:.0f}초  " + self.state())
        return won, now + secs

    def state(self):
        return " | ".join(f"{p.pair[0]['id']}+{p.pair[1]['id']} 레벨{p.levels} 경험치{p.exp:.0f} 골드{p.gold} 승급{sum(p.stage)} 짐{p.lost}" for p in self.team)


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
    """겹치지 않는 영웅 짝들. seed 를 돌리면 모든 영웅이 고루 나온다."""
    cs = design["classes"]
    pairs = list(itertools.combinations(cs, 2))
    random.Random(7).shuffle(pairs)
    out, used = [], set()
    for k in range(len(pairs)):
        p = pairs[(seed * heads + k) % len(pairs)]
        if len(out) < heads and not used & {c["id"] for c in p}:
            out.append(p)
            used |= {c["id"] for c in p}
    rest = [c for c in cs if c["id"] not in used]
    while len(out) < heads:
        out.append((rest.pop(), rest.pop()))
    return out


def trial(design, stats, v, level, heads, tries, seed=0):
    """그 레벨로 보스에게 갔을 때 이기는 몫. v 가 없으면 마지막 싸움이다. 승급은 그때까지 할 수 있었으면 한 것으로 본다."""
    wins, times = 0, []
    chain = D.order(design)
    for n in range(tries):
        run = Run(design, stats, picks(design, heads, n + seed), seed=n + 100)
        up = design["promote"]
        ready = v is None or up["village"] in chain[:chain.index(v["id"])]
        for p in run.team:
            p.set_level(level)
            if ready and p.exp >= up["exp"]:
                p.stage = [1, 1] if v is None else [1, 0]
        foes = run.boss(v) if v else run.last()
        won, secs, _ = run.battle(run.team, foes, design["arena" if v else "final"]["size"])
        wins += won
        if won:
            times.append(secs)
    return wins / tries, statistics.median(times) if times else 0


def each_hero(design, stats, tries=2):
    """영웅 id -> 그 영웅이 든 모든 짝이 안내한 레벨에서 보스들을 이기는 몫(혼자 할 때)."""
    got, up, chain = {c["id"]: [] for c in design["classes"]}, design["promote"], D.order(design)
    for pair in itertools.combinations(design["classes"], 2):
        for v in [*design["villages"], None]:
            for n in range(tries):
                run = Run(design, stats, [pair], seed=n + 200)
                p = run.team[0]
                p.set_level(v["level"] if v else design["final"]["level"])
                if v is None:
                    p.stage = [1, 1]
                elif up["village"] in chain[:chain.index(v["id"])] and p.exp >= up["exp"]:
                    p.stage = [1, 0]
                won = run.battle([p], run.boss(v) if v else run.last(), design["arena" if v else "final"]["size"])[0]
                for c in pair:
                    got[c["id"]].append(won)
    return {k: sum(w) / len(w) for k, w in got.items()}


def doomed(design, stats, tries=4):
    """안내한 레벨로 마지막 싸움에 가면 거의 늘 지는 짝(네 번에 한 번도 못 이기거나 한 번만 이긴다)."""
    out = []
    for a, b in itertools.combinations(design["classes"], 2):
        wins = 0
        for n in range(tries):
            run = Run(design, stats, [(a, b)], seed=n + 300)
            run.team[0].set_level(design["final"]["level"])
            run.team[0].stage = [1, 1]
            wins += run.battle(run.team, run.last(), design["final"]["size"])[0]
        if wins < 2:
            out.append(f"{a['id']}+{b['id']}")
    return out


def judge(design, stats, tries=None):
    """(거절할 까닭, 잰 것을 적은 줄들)."""
    bad, lines, n = [], [], design["players"]
    pairs = len(design["classes"]) * (len(design["classes"]) - 1) // 2
    # 1. 레벨 안내: 그 레벨이면 이기고, 훨씬 못 미치면 진다
    for v in [*design["villages"], None]:
        where, need = (f"villages {v['id']}", v["level"]) if v else ("final", design["final"]["level"])
        for heads in sorted({1, n}):
            many = max(12, min(28, pairs)) if heads == 1 else 10
            good, secs = trial(design, stats, v, need, heads, many)
            early, _ = trial(design, stats, v, need // 3, heads, many)
            lines.append(f"{where} {heads}인: 레벨 {need} 이김 {good:.0%} ({secs:.0f}초), 레벨 {need // 3} 이김 {early:.0%}")
            if good < PASS["advice"]:
                bad.append(f"{where}: {heads}인이 안내한 레벨 {need} 로 가면 {good:.0%} 만 이깁니다. level 을 올리거나 보스의 hp·damage 를 낮추세요")
            # 첫 보스는 맛보기라 잘 고른 짝이면 일찍 잡아도 된다
            first = v is not None and v["id"] == D.order(design)[0]
            if early > PASS["first" if first else "early"] and not (first and heads > 1):
                bad.append(f"{where}: {heads}인이 레벨 {need // 3} 로 가도 {early:.0%} 이깁니다. 싸워서 키울 까닭이 없으니 보스의 hp·damage 를 올리세요")
            low, high = (PASS["last"] if v is None else (PASS["boss"], PASS["last"][1]))
            if good and not low <= secs <= high:
                bad.append(f"{where}: {heads}인이 {secs:.0f}초 만에 끝냅니다. {low}~{high}초가 되게 hp 나 crowd 를 고치세요")
    # 영웅마다 쓸모: 그 영웅이 든 모든 짝으로 안내한 레벨의 보스들을 잡아 본다
    share = each_hero(design, stats)
    lines.append("영웅마다 이기는 몫: " + ", ".join(f"{k} {w:.0%}" for k, w in share.items()))
    for k, w in share.items():
        if w < PASS["hero"]:
            bad.append(f"classes {k}: 이 영웅이 든 짝은 안내한 레벨의 보스를 {w:.0%} 만 이깁니다. hp·damage 를 올리세요")
    # 마지막 싸움은 한 번뿐이다. 어떤 짝이든 늘 지면 그 짝을 고른 사람은 끝에서 헛수고를 한다
    lost = doomed(design, stats)
    lines.append("마지막 싸움에서 늘 지는 짝: " + (", ".join(lost) or "없음"))
    if lost:
        bad.append(f"final: 안내한 레벨에서 늘 지는 짝이 있습니다({', '.join(lost)}). 그 영웅들을 올리거나 final.bosses 를 낮추세요")
    if bad:
        return bad, lines
    # 2. 한 판 전체
    base = None
    for heads in range(1, n + 1):
        many = tries or (10 if heads == 1 else 5)
        games = [Run(design, stats, picks(design, heads, k), seed=k) for k in range(many)]
        ends = [g.play() for g in games]
        wins = sum(w for w, _ in ends)
        mins = [t / 60 for _, t in ends]
        steps = [(b - a) / 60 for g in games for a, b in zip([0] + sorted(t for m, t in g.marks if m != "승급"),
                                                            sorted(t for m, t in g.marks if m != "승급") + [e for _, e in [ends[games.index(g)]]])]
        first = statistics.median(min([t for m, t in g.marks if m != "승급"], default=LIMIT) / 60 for g in games)
        if first > PASS["first_town"]:
            bad.append(f"{heads}인이 첫 마을을 구하는 데 {first:.0f}분 걸립니다. {PASS['first_town']}분 안이 되게 growth.levels 의 앞쪽을 낮추거나 첫 지역 group 을 늘리세요")
        lines.append(f"{heads}인: {wins}/{many} 이김, 첫 마을 {first:.0f}분, {statistics.median(mins):.0f}분, 마을 사이 {statistics.median(steps):.1f}분"
                     f"(가장 긴 것 {max(steps):.0f}), 마지막 싸움 {statistics.median(g.last_time for g in games):.0f}초, "
                     f"싸움 {statistics.median(p.fought for g in games for p in g.team):.0f}번, 진 것 {statistics.median(p.lost for g in games for p in g.team):.0f}번")
        if wins / many < PASS["win"]:
            bad.append(f"{heads}인이 {many}판에 {wins}판만 이깁니다. final.bosses 를 낮추거나 final.level 을 올리세요")
        if not PASS["minutes"][0] <= statistics.median(mins) <= PASS["minutes"][1]:
            bad.append(f"{heads}인이 {statistics.median(mins):.0f}분 걸립니다. {PASS['minutes'][0]}~{PASS['minutes'][1]}분이 되게 growth.levels 와 마을의 level 을 고치세요")
        if not PASS["gap"][0] <= statistics.median(steps) <= PASS["gap"][1] or max(steps) > PASS["stuck"]:
            bad.append(f"{heads}인: 한 마을을 구하는 데 보통 {statistics.median(steps):.1f}분, 가장 길면 {max(steps):.0f}분입니다. 그 사이 지역의 적과 level 을 고치세요")
        if heads == 1:
            base = (sum(mins) / max(.5, wins))
    # 3. 한 가지만 되풀이하기
    for plan in PLANS[1:]:
        many = tries or 8
        ends = [Run(design, stats, picks(design, 1, k), plan, seed=k).play() for k in range(many)]
        wins = sum(w for w, _ in ends)
        cost = sum(t / 60 for _, t in ends) / max(.5, wins)
        lines.append(f"1인 {plan}: {wins}/{many} 이김, 한 번 이기는 데 {cost / base:.2f}배")
        if cost / base < PASS["slower"]:
            bad.append(f"{plan} 해도 {cost / base:.2f}배면 이깁니다. " + {
                "공격만": "적의 damage 를 올려 방어가 쓸모 있게 하거나 classes 의 bonus 를 줄이세요",
                "방어만": "classes 의 bonus 를 올리거나 적의 damage 를 크게(방어로 다 막히지 않게) 하세요",
                "강화 없이": "마을의 보스를 올려 강화가 필요하게 하세요", "바로 보스": "보스를 올리세요"}[plan])
    # 4. 선택 항목
    if design.get("options", {}).get("charm"):
        many = tries or 8
        ends = [Run(design, stats, picks(design, 1, k), "부적", seed=k).play() for k in range(many)]
        wins = sum(w for w, _ in ends)
        lines.append(f"1인 부적을 사며: {wins}/{many} 이김, 한 번 이기는 데 {sum(t / 60 for _, t in ends) / max(.5, wins) / base:.2f}배")
        got = []
        need = max(2, design["final"]["level"] * 3 // 4)
        for charms in (0, design["options"]["charm"]["max"]):
            wins = 0
            for k in range(16):
                run = Run(design, stats, picks(design, 1, k), "부적", seed=k + 100)
                p = run.team[0]
                p.set_level(need)
                p.stage, p.charms = [1, 1], charms
                wins += run.battle([p], run.last(), design["final"]["size"])[0]
            got.append(wins / 16)
        lines.append(f"레벨 {need} 로 마지막 싸움: 부적 없이 {got[0]:.0%}, 다 사면 {got[1]:.0%}")
        if got[1] - got[0] < PASS["charm"]:
            bad.append("options.charm: 부적을 다 사도 마지막 싸움이 거의 나아지지 않습니다. max 를 올리거나 보스를 조정하세요")
    return bad, lines


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("design")
    ap.add_argument("--heads", type=int, default=1)
    ap.add_argument("--plan", default="섞어", choices=[*PLANS, "부적"])
    ap.add_argument("--tries", type=int, default=4)
    ap.add_argument("--pair", help="영웅 id 둘을 쉼표로")
    ap.add_argument("--log", action="store_true")
    ap.add_argument("--judge", action="store_true", help="모든 기준으로 잰다")
    a = ap.parse_args()
    design, stats = D.load(a.design), D.unit_stats()
    if a.judge:
        bad, lines = judge(design, stats)
        print("\n".join(lines + ["거절: " + b for b in bad]))
        return bool(bad)
    for k in range(a.tries):
        pairs = picks(design, a.heads, k)
        if a.pair:
            pairs = [tuple(next(c for c in design["classes"] if c["id"] == i) for i in a.pair.split(","))]
        run = Run(design, stats, pairs, a.plan, k, print if a.log else None)
        won, t = run.play()
        print(f"{'이김' if won else '짐'} {t / 60:.0f}분  {run.state()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
