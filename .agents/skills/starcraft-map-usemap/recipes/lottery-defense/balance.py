#!/usr/bin/env python3
"""설계대로 한 판을 여러 번 셈해 보고, 설계가 고른 난이도(difficulty)에 맞는지 잰다.

게임을 돌리는 것이 아니라 셈이다. 적은 한 마리씩 걷지 않고 길에 고르게 퍼진 것으로 보고, 유닛은 자리마다
길에 닿는 몫만큼 쏜다. 고개 돌리기·길 막힘·시민 옮기는 시간은 없다. 그 몫으로 화력을 EFF 만큼 깎는다.
거절하는 것은 고른 난이도에서 벗어난 것과 시작하자마자 끝나는 것뿐이고, 나머지는 알려 주기만 한다.

    python3 balance.py --design 설계.json             # 검사
    python3 balance.py --design 설계.json --table     # 산 복권, 웨이브마다 쌓인 수까지
    python3 balance.py --design 설계.json --tune      # 적의 체력을 찾아 설계 파일에 적는다
"""
import argparse
import collections
import math
import random
import statistics

import design
import land as land_
from design import FACTOR, prize, size, slots

EFF = .7                             # 이론 화력 중 실제로 나오는 몫
STEP = 2                             # 한 번에 넘기는 타이머 값
FRAMES = 16                          # 타이머 1 = 16프레임
REACH = 18                           # 사거리는 가장자리끼리 잰다. 두 유닛의 반지름을 작게 잡은 값(픽셀)
ALERT = .6                           # 이만큼 차면 모으지 않고 바로 쓸 유닛을 산다

FOCUS = 5                            # 보스는 손으로 찍어 때린다. 졸개 몇 마리어치의 화력이 몰린다고 보나

EARLY = {"easy": .03, "normal": .05, "hard": .1, "extreme": .2}      # 첫 두 웨이브에서 지는 판이 이보다 많으면 거절한다. 뭘 해 보기도 전에 끝난다
SPOTS, TOUCH = 10, 4                 # 한 사람마다 길 TOUCH 칸 넘게 쏠 수 있는 자리가 이만큼은 있으면 좋다. 길 길이와 상관없다
# 아래는 알려 주기만 하는 기준. 까닭은 NOTES.md "기준값"
SPAM, DICE = .4, .7                  # 한 가지만 사거나 아무거나 사도 이만큼 이기면 고를 까닭이 없다
WEAK, WEAK_WIN = .4, .7              # 화력이 이만큼으로 떨어져도(손을 놓아도) 이만큼 이기면 자리를 잡을 까닭이 없다
PEAK = .25                           # 이긴 판에서 가장 쌓였을 때가 한도의 이만큼도 안 되면 긴장이 없다
FIRST, HOG = .02, .8                 # 복권마다 제일 나은 때 / 한 복권이 이보다 자주 1등이면 고민이 없다
HOLD = .5                            # hold 를 안 적은 보스가 남은 시간 가운데 버티는 몫
TURNS = 24                           # --tune 이 고비의 모양(press)을 맞추려고 되풀이하는 수


class Field:
    """유닛 자리마다 길의 몇 할에 닿는지."""

    def __init__(self, c, land):
        pts, self.road = c.places["path"], []
        for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
            n = max(1, round(math.hypot(bx - ax, by - ay)))
            self.road += [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(n)]
        self.ground = land.stand(land_.parts(c, land)[1])
        self.memo = {}

    def cover(self, reach, flyer):
        """사거리 안에 드는 길의 몫. 많이 닿는 자리부터."""
        if (reach, flyer) not in self.memo:
            far = (reach + REACH) / 32
            spots = self.road if flyer else self.ground
            out = sorted((sum((x - a) ** 2 + (y - b) ** 2 <= far * far for a, b in self.road) / len(self.road) for x, y in spots), reverse=True)
            self.memo[reach, flyer] = [v for v in out if v] or [0.]
        return self.memo[reach, flyer]


class Gun:
    """역할 하나의 화력표. 어떤 크기의 적에게 한 발에 얼마인지."""

    def __init__(self, c, role):
        self.role, self.flyer = role, c.stats[c.unit(role)]["flyer"]
        self.ground, self.air = c.weapon(role), c.weapon(role, air=True)
        self.upgrade, self.range = self.ground["upgrade"], self.ground["range"]

    def rate(self, level, wave):
        """업그레이드 level 에서 이 웨이브의 적에게 주는 초(타이머)당 피해. 남는 피해는 버린다."""
        w = self.air if wave["air"] else self.ground
        if not w:
            return 0.
        hit = max(0, w["damage"] + w["bonus"] * level - wave["armor"]) * FACTOR.get(w["type"], {}).get(wave["size"], 1.)
        hp = wave["hp"]
        return hp / math.ceil(hp / max(hit, .5)) * w["hits"] / w["cooldown"] * FRAMES


class Table:
    """설계 하나에서 판마다 되풀이해 쓰는 값."""

    def __init__(self, c, land):
        self.c, self.field = c, Field(c, land)
        self.guns = {r: Gun(c, r) for r in c.units}
        self.names = list(c.foes)
        self.foes = [{"hp": x["hp"], "armor": x.get("armor", 0), "air": c.stats[x["unit"]]["flyer"], "size": c.stats[x["unit"]]["size"],
                      "boss": x.get("boss", False), "prize": x.get("prize", {})} for x in c.foes.values()]
        self.slots = {t["id"]: [(*prize(k), n) for k, n in slots(t).items()] for t in c.tickets}      # (갈래, 역할, 수, 칸)
        self.all = {t["id"]: size(t) for t in c.tickets}
        self.cost = {t["id"]: t["cost"] for t in c.tickets}
        self.blank = {t["id"]: slots(t).get("none", 0) / size(t) for t in c.tickets}
        self.lines = {g.upgrade for g in self.guns.values()} if "upgrades" in c.d else set()
        self.pity, self.aid = c.d.get("pity"), c.d.get("aid")
        self.rates, self.worths, self.plans = {}, {}, {}
        # 웨이브마다 적의 종류별 몫(체력으로 셈). 유닛의 값을 매길 때 쓴다
        self.mix = []
        for w in c.waves:
            row = collections.Counter()
            for s in w["send"]:
                row[self.names.index(s["foe"])] += c.lane(w, s)["total"] * c.foes[s["foe"]]["hp"]
            self.mix.append({i: v / row.total() for i, v in row.items()})
        # 웨이브마다 보스: (종류, 다 나온 때)
        self.bosses = [{self.names.index(s["foe"]): x["last"] / design.TICK for s in w["send"] if c.foes[s["foe"]].get("boss") for x in [c.lane(w, s)]}
                       for w in c.waves]

    def plan(self, n, seats):
        """n번째 웨이브에서 STEP 마다 나오는 적: [{종류: 수}]."""
        if (n, seats) not in self.plans:
            w = self.c.waves[n]
            out = [collections.Counter() for _ in range(w["seconds"] // STEP)]
            for s in w["send"]:
                x = self.c.lane(w, s, seats)
                for k in range(x["pops"]):
                    out[min(len(out) - 1, (x["first"] + k * x["gap"]) // (design.TICK * STEP))][self.names.index(s["foe"])] += x["each"] * len(x["gates"])
            self.plans[n, seats] = out
        return self.plans[n, seats]

    def rate(self, role, level, n):
        """n 은 적의 종류 번호."""
        key = role, level, n
        if key not in self.rates:
            self.rates[key] = self.guns[role].rate(level, self.foes[n])
        return self.rates[key]


class Seat:
    def __init__(self, game, policy):
        self.g, self.t, self.policy = game, game.t, policy
        d = game.t.c.d
        self.citizens, self.ore, self.kills, self.dry = d["start"]["citizens"], d["start"].get("minerals", 0), 0., 0
        self.level = collections.Counter()
        self.army = collections.defaultdict(collections.Counter)      # 역할 → 길에 닿는 몫마다 선 유닛 수
        self.bought, self.luck, self.idle, self.wait, self.poor = collections.Counter(), 0., 0, 0, 0
        for r in d["start"].get("units", []):
            self.unit(r)

    def unit(self, role):
        gun = self.t.guns[role]
        self.army[role][self.g.spot(gun)] += 1
        self.g.crowd[gun.flyer] += 1

    # -- 값 셈 --
    def worth(self, role, n):
        """유닛 한 기가 지금 웨이브와 다음 웨이브에 주는 피해. 좋은 자리가 찰수록 준다."""
        gun = self.t.guns[role]
        key = role, n, self.level[gun.upgrade], self.g.spot(gun)
        if key not in self.t.worths:
            self.t.worths[key] = self._worth(role, n)
        return self.t.worths[key]

    def _worth(self, role, n):
        gun, last = self.t.guns[role], len(self.t.mix) - 1
        near = 1 - (1 - self.g.spot(gun)) ** 12
        return near * sum(share * self.t.rate(role, self.level[gun.upgrade], i) for k in (n, n + 1) for i, share in self.t.mix[min(max(k, 0), last)].items()) / 2

    def price(self, upgrade):
        u = self.t.c.up(upgrade)
        return u["cost"] + u["step"] * self.level[upgrade]

    def gain(self, upgrade, n):
        """미네랄 1 로 이 업그레이드에서 늘어나는 피해."""
        d, lv = self.t.c.up(upgrade), self.level[upgrade]
        if lv >= d["max"]:
            return 0.
        now = sum(self.worth(r, n) * a.total() for r, a in self.army.items() if self.t.guns[r].upgrade == upgrade)
        return now * d["bonus"] / (1 + d["bonus"] * lv) / self.price(upgrade)

    def values(self, n):
        """복권마다 시민 한 명당 늘어나는 피해의 기댓값."""
        best = max((self.gain(u, n) for u in self.t.lines), default=0.)
        out, plain = {}, {}
        for tid, rows in self.t.slots.items():
            plain[tid] = sum((self.worth(r, n) * k if w == "unit" else best * .8 * k if w == "minerals" else 0.) * m for w, r, k, m in rows) / self.t.all[tid]
        coin = max(plain[tid] / self.t.cost[tid] for tid in plain)
        for tid, rows in self.t.slots.items():
            back = sum(k * m for w, _, k, m in rows if w == "citizens") / self.t.all[tid] + self.streak(self.t.blank[tid])
            out[tid] = (plain[tid] + back * coin) / self.t.cost[tid]
        return out

    def streak(self, blank):
        """이 복권을 긁으면 연속 꽝으로 돌려받을 몫이 시민 몇 명어치 달라지는가. 한 번만 더 꽝이면 받을 때는 꽝이 많은 복권이 좋다."""
        pity = self.t.pity
        if not pity:
            return 0.
        after = [pity["citizens"] * .4 ** (pity["blanks"] - i) for i in range(pity["blanks"] + 1)]     # .4: 다음 것도 꽝일 확률의 어림
        return blank * after[self.dry + 1] + (1 - blank) * after[0] - after[self.dry]

    # -- 한 차례 --
    def spend(self, n):
        while self.ore and self.t.lines:
            u = max(self.t.lines, key=lambda u: self.gain(u, n))
            if not self.army or self.price(u) > self.ore or self.gain(u, n) <= 0:
                return
            self.ore -= self.price(u)
            self.level[u] += 1

    def act(self, n, full):
        cost = self.t.cost
        if self.policy == "idle":
            return
        if self.policy == "random":
            pick = self.g.rng.choice(list(cost))
        elif self.policy == "watch":                            # 시민이 없으면 고를 것도 없다
            pick = self.choose(n, full) if self.citizens else min(cost, key=cost.get)
        else:
            pick = self.policy
        if self.citizens >= cost[pick]:
            self.scratch(pick, n)
            self.wait = 0
        elif self.citizens < min(cost.values()):                # 제일 싼 것도 못 사는 시간
            self.wait += STEP
        self.idle = max(self.idle, self.wait)
        self.poor = self.poor + STEP if not self.citizens else 0
        if self.t.aid and self.poor >= self.t.aid:
            self.poor = 0
            self.citizens += 1

    def choose(self, n, full):
        v = self.values(max(n, 0))
        if full > ALERT:                                     # 급하면 지금 살 수 있는 유닛 복권 중 제일 나은 것
            now = [t for t in v if self.t.cost[t] <= self.citizens and sum(m for w, _, _, m in self.t.slots[t] if w == "unit") * 2 >= self.t.all[t]]
            if now:
                self.g.ranks.append({t: v[t] for t in now})
                return max(now, key=v.get)
        self.g.ranks.append(v)
        return max(v, key=v.get)

    def scratch(self, tid, n):
        self.citizens -= self.t.cost[tid]
        self.bought[tid] += 1
        what, role, k, _ = self.g.draw(self.t.slots[tid], self.t.all[tid])
        self.luck -= (what == "none") * self.t.cost[tid]
        self.dry = self.dry + 1 if what == "none" else 0
        if what == "unit":
            for _ in range(k):
                self.unit(role)
        elif what == "minerals":
            self.ore += k
            self.spend(n)
        elif what == "citizens":
            self.citizens += k
            self.luck += k
        pity = self.t.pity
        if pity and self.dry >= pity["blanks"]:
            self.dry = 0
            self.citizens += pity["citizens"]


class Game:
    SEAT = Seat                      # 선택 항목의 셈은 이것을 바꿔 끼운다
    swift = {}                       # 역할 → 공격이 몇 배 빠른가 (선택 항목 eud_haste)

    def __init__(self, t, seats, policy, seed, eff=EFF):
        self.t, self.k, self.eff, self.rng = t, seats, eff, random.Random(seed)
        self.crowd, self.ranks = [0, 0], []
        self.limit = t.c.limit(seats)
        self.seats = [self.SEAT(self, policy) for _ in range(seats)]
        self.foes, self.hurt, self.peak = [0] * len(t.foes), [0.] * len(t.foes), []
        self.begin = []                                        # 웨이브가 열릴 때 앞 웨이브에서 남아 있던 것(한도의 몫)
        self.held = {}                                         # (웨이브, 보스) → 나온 뒤 남은 시간 가운데 버틴 몫

    def draw(self, rows, n):
        """칸 n 개에서 하나 뽑는다."""
        at = self.rng.randrange(n)
        for row in rows:
            at -= row[3]
            if at < 0:
                return row

    def gift(self, x, n):
        for s in self.seats if x else ():
            s.citizens += x.get("citizens", 0)
            s.ore += x.get("minerals", 0)
            s.spend(max(n, 0))

    def spot(self, gun):
        """다음 유닛이 설 자리에서 길에 닿는 몫. 나는 유닛은 셋씩 겹쳐 뜬다고 본다."""
        spots, n = self.t.field.cover(gun.range, gun.flyer), self.crowd[gun.flyer]
        return spots[min(n // 3 if gun.flyer else n, len(spots) - 1)]

    def play(self):
        c, t = self.t.c, self.t
        last, win, over, grace = len(c.waves) - 1, c.rules["win"], 0, c.rules["grace"]
        head, need = c.final_boss()
        head = t.names.index(head) if win == "boss" else None
        for clock in range(0, c.d["prep"], STEP):
            self.turn(-1)
        for n, w in enumerate(c.waves):
            self.begin.append(sum(self.foes) / self.limit)
            plan, top, killed = t.plan(n, self.k if c.head else None), 0, 0
            end = max((i for i, x in enumerate(plan) if x), default=0)
            self.gift(w.get("gift"), n)
            for i, come in enumerate(plan):
                for kind, k in come.items():
                    self.foes[kind] += k
                was = self.foes[:]
                self.shoot(n)
                for kind, x in enumerate(t.foes):
                    for _ in range(was[kind] - self.foes[kind] if x["prize"] else 0):
                        self.gift(x["prize"], n)
                killed += was[head] - self.foes[head] if head is not None and n == last else 0
                for kind, came in t.bosses[n].items():
                    if (n, kind) not in self.held and (i + 1) * STEP > came and not self.foes[kind]:
                        self.held[n, kind] = max(0., (i + 1) * STEP - came) / (w["seconds"] - came)
                pile = sum(self.foes)
                top = max(top, pile)
                over = over + STEP if pile >= self.limit else 0
                if over and over > grace:
                    return self.over(False, n, top)
                if n == last and (win == "clear" and i >= end and not pile or win == "boss" and killed >= need):
                    return self.over(True, n, top)
                self.turn(n)
                if c.rules["pace"] == "clear" and i >= end and not pile:
                    break
            if any(self.foes[t.names.index(s["foe"])] for s in w["send"] if s.get("must")):
                return self.over(False, n, top)
            self.peak.append(top / self.limit)
        self.peak.pop()
        return self.over(win == "time", n, top)

    def turn(self, n):
        full = sum(self.foes) / self.limit
        for s in self.seats:
            s.act(n, full)

    def shoot(self, now):
        kinds = self.t.foes
        alive = [i for i, k in enumerate(self.foes) if k]
        dealt = []
        for s in self.seats:
            mine = [0.] * len(alive)
            for role, spots in s.army.items():
                gun, level = self.t.guns[role], s.level[self.t.guns[role].upgrade]
                seen = {i: self.foes[i] * (FOCUS if kinds[i]["boss"] else 1) for i in alive if (gun.air if kinds[i]["air"] else gun.ground)}
                foes, pull = sum(self.foes[i] for i in seen), sum(seen.values())
                if not foes:
                    continue
                busy = sum(m * (1 - (1 - v) ** foes) for v, m in spots.items()) * STEP * self.eff * self.swift.get(role, 1)
                for j, i in enumerate(alive):
                    if i in seen:
                        mine[j] += busy * self.t.rate(role, level, i) * seen[i] / pull
            dealt.append(mine)
        for j, i in enumerate(alive):
            hit = sum(m[j] for m in dealt)
            if not hit:
                continue
            dead = self.fall(i, hit)
            for s, m in zip(self.seats, dealt):              # 자기가 잡은 만큼 자기 시민이 된다
                s.kills += dead * m[j] / hit
        need = self.t.c.d["kills_per_citizen"]
        for s in self.seats:
            got = int(s.kills / need)
            s.kills -= got * need
            s.citizens += got

    def fall(self, i, hit):
        """종류 i 의 적이 피해 hit 를 받고 몇 마리 죽는가. 하나씩 차례로 잡는 것으로 본다."""
        self.hurt[i] += hit
        hp = self.t.foes[i]["hp"]
        dead = min(self.foes[i], int(self.hurt[i] / hp))
        self.hurt[i] = self.hurt[i] - dead * hp if dead < self.foes[i] else 0.
        self.foes[i] -= dead
        return dead

    def over(self, win, n, top):
        self.peak.append(top / self.limit)
        return {"win": win, "wave": n + 1, "peak": self.peak, "begin": self.begin, "held": self.held, "luck": sum(s.luck for s in self.seats) / self.k, "ranks": self.ranks,
                "idle": max(s.idle for s in self.seats), "bought": sum((s.bought for s in self.seats), collections.Counter()),
                "units": sum(a.total() for s in self.seats for a in s.army.values()), "level": max(max(s.level.values(), default=0) for s in self.seats)}


def runs(t, seats, policy, n, eff=EFF, seed=0):
    return [Game(t, seats, policy, seed + i, eff).play() for i in range(n)]


def rate(res):
    return sum(r["win"] for r in res) / len(res)


def worst(res):
    return rate(sorted(res, key=lambda r: r["luck"])[:max(1, len(res) // 5)])


def peak(res):
    """이긴 판에서 가장 쌓였을 때 한도의 몫."""
    won = [max(r["peak"]) for r in res if r["win"]]
    return statistics.median(won) if won else 0


def usefulness(c, res):
    """복권마다 (제일 나은 복권에 견준 값의 최고, 1등이었던 몫)."""
    best, first, n = collections.Counter(), collections.Counter(), 0
    for r in res:
        for v in r["ranks"][::3]:
            top = max(v.values())
            if top <= 0:                                         # 연속 꽝을 잃는 몫이 더 크면 모두 0 아래다
                continue
            n += 1
            first[max(v, key=v.get)] += 1
            for k, x in v.items():
                best[k] = max(best[k], x / top)
    return {t["id"]: (best[t["id"]], first[t["id"]] / max(1, n)) for t in c.tickets}


def reach(c, t):
    """(못 노는 것, 알릴 것): 사거리가 짧아 길에 닿을 자리가 모자란 유닛."""
    bad, soft, road = [], [], len(t.field.road)
    for role, gun in t.guns.items():
        good = sum(v * road >= TOUCH for v in t.field.cover(gun.range, gun.flyer))
        if not gun.flyer and good < SPOTS * c.players:
            (bad if good < 2 * c.players else soft).append(
                f"units.{role}: 사거리 {gun.range / 32:.0f}칸으로 길을 {TOUCH}칸 넘게 쏠 자리가 {good}곳입니다 (한 사람에 {SPOTS}곳, {c.players}명이면 "
                f"{SPOTS * c.players}곳이 넉넉합니다). places.path 를 유닛 자리 쪽으로 당기거나, 유닛 자리를 길 쪽으로 넓히거나, 사거리가 긴 유닛으로 바꾸세요")
    return bad, soft


def skill(c, t, k, n, seed=0):
    """잘하는 사람의 승률: (승률, 보고 고른 판들, 한 가지만 산 승률). 보고 고르는 셈이 늘 가장 똑똑한 것은 아니라서, 한 가지만 사는 편이 나으면 그것을 친다."""
    res = runs(t, k, "watch", n, seed=seed)
    spam = {x["id"]: rate(runs(t, k, x["id"], max(6, n // 4), seed=seed)) for x in c.tickets}
    return max(rate(res), *spam.values()), res, spam


def judge(c, land, n=20, say=lambda s: None):
    """(거절할 것, 알릴 것). 난이도는 difficulty.seats 명으로만 맞춘다. 다른 사람 수는 승률을 알려 주기만 한다."""
    t, k = Table(c, land), c.seats
    bad, soft = reach(c, t)
    (lo, hi), level = c.level, c.d["difficulty"]["level"]
    win, res, spam = skill(c, t, k, 3 * n)
    low, top = worst(res), peak(res)
    lost = [r["wave"] for r in res if not r["win"]]
    say(f"{k}명: 보고 고르면 {rate(res):4.0%} ({level} 은 {lo:.0%}~{hi:.0%}), 운 나쁜 20%판 {low:.0%}, 이긴 판에서 가장 쌓였을 때 한도의 {top:.0%}, "
        f"진 웨이브 {statistics.median(lost) if lost else '-'}, 유닛 {statistics.mean(r['units'] for r in res):.0f}기, "
        f"업그레이드 {statistics.mean(r['level'] for r in res):.0f}단계")
    say("   웨이브마다 가장 쌓인 때(한도의 몫): " + " ".join(f"{x:.2f}" for x in peaks(res, len(c.waves))))
    others = [f"{j}명 {rate(runs(t, j, 'watch', n)):.0%}" for j in range(1, c.players + 1) if j != k]
    if others:
        say("   다른 사람 수의 승률(맞추지 않는다): " + ", ".join(others))
    if win < lo:
        bad.append(f"고른 난이도({level})보다 어렵습니다: {k}명이 잘해도 {win:.0%} 이깁니다 ({lo:.0%} 이상이어야 합니다). 주로 {statistics.median(lost) if lost else 0:.0f}웨이브에서 "
                   "집니다. --tune 을 돌리거나, foes 의 hp 를 낮추거나, limit 를 늘리거나, difficulty.level 을 바꾸세요")
    elif win > hi:
        bad.append(f"고른 난이도({level})보다 쉽습니다: {k}명이 {win:.0%} 이깁니다 ({hi:.0%} 이하여야 합니다). --tune 을 돌리거나, foes 의 hp 를 올리거나, limit 를 줄이거나, "
                   "difficulty.level 을 바꾸세요")
    first = min(2, len(c.waves) // 2)
    if sum(x <= first for x in lost) > EARLY[level] * len(res):
        bad.append(f"{sum(x <= first for x in lost)}/{len(res)} 판이 첫 {first}웨이브 안에 끝납니다 ({EARLY[level]:.0%} 까지). 처음 나오는 적의 hp 나 count 를 낮추거나 "
                   "start.citizens, prep 을 늘리세요")
    if win and top < PEAK:
        soft.append(f"이긴 판은 가장 쌓였을 때도 한도의 {top:.0%} 라 아슬아슬한 때가 없습니다. limit 를 줄이고 다시 --tune 하면 살아납니다")
    if len(lost) >= 8 and collections.Counter(lost).most_common(1)[0][1] > len(lost) * .8 and statistics.mode(lost) < len(c.waves):
        soft.append(f"진 판의 대부분이 {statistics.mode(lost)}웨이브 하나에서 집니다. 일부러 둔 고비가 아니면 그 웨이브를 낮추세요")
    weak, dice = rate(runs(t, k, "watch", n // 2, WEAK)), rate(runs(t, k, "random", n))
    say(f"   유닛을 아무 데나 두면(화력 {WEAK:.0%}) {weak:.0%}, 아무거나 사면 {dice:.0%}, 한 가지만 사면: "
        + ", ".join(f"{c.ticket_name(x)} {spam[x['id']]:.0%}" for x in c.tickets))
    if weak > WEAK_WIN and level != "easy":
        soft.append(f"유닛을 아무 데나 둬도 {weak:.0%} 이깁니다. 자리를 잡을 까닭이 적습니다")
    if dice > max(DICE, win - .1) and len(c.tickets) > 2:
        soft.append(f"아무거나 사도 {dice:.0%} 이깁니다. 비싼 복권에 꽝을 늘리면 고를 까닭이 생깁니다")
    for x in c.tickets:
        if spam[x["id"]] > max(SPAM, win - .15) and len(c.tickets) > 1:
            soft.append(f"{c.ticket_name(x)}만 사도 {spam[x['id']]:.0%} 이깁니다. tickets 의 {x['id']} 값을 올리거나 다른 복권을 낫게 하면 고민이 생깁니다")
    useful = usefulness(c, res)
    say("   복권마다 제일 나은 때: " + ", ".join(f"{c.ticket_name(x)} {useful[x['id']][1]:.0%}" for x in c.tickets))
    for x in c.tickets:
        top, first = useful[x["id"]]
        if first < FIRST:
            soft.append(f"tickets 의 {x['id']}: 제일 나은 때가 {first:.1%} 뿐입니다(가장 좋을 때도 1등의 {top:.0%}). 재미로 두는 것이 아니면 꽝을 줄이거나 상품을 올리세요")
        elif first > HOG and len(c.tickets) > 1:
            soft.append(f"tickets 의 {x['id']}: {first:.0%} 의 때에 제일 낫습니다. 고민이 적으니 상품을 줄여 보세요")
    idle = statistics.median(r["idle"] for r in res)
    say(f"   제일 싼 복권도 못 사고 가장 오래 기다린 시간(시계) {idle:.0f}")
    if idle > 90:
        soft.append(f"할 일 없이 기다리는 시간이 {idle:.0f} 까지 갑니다. aid 를 두거나 줄이고, 적의 수를 늘리면 짧아집니다")
    return bad, soft


def peaks(res, n, key="peak", lost=1.2):
    """웨이브마다 가장 쌓인 때의 가운뎃값. 앞에서 진 판은 넘친 것으로 센다."""
    return [statistics.median(r[key][i] if len(r[key]) > i else lost for r in res) for i in range(n)]


# --- 값 맞추기 ---

def nice(x):
    """읽기 좋게 두 자리로 맞춘 값."""
    k = 10 ** max(0, int(math.log10(x)) - 1)
    return max(1, round(x / k) * k)


def tune(c, land):
    """적의 체력을 찾는다. 웨이브마다 press 가 있으면 그 고비의 모양에 맞추고, 없으면 설계가 적은 체력끼리의 비율을 그대로 둔다.
    그다음 모든 체력에 같은 배수를 곱해 고른 난이도의 한가운데로 옮긴다. 모양은 설계의 것이고 여기서 펴지 않는다."""
    k, names, note = c.seats, list(c.foes), []
    size = {r: math.log(c.foes[r]["hp"]) for r in names}

    def put(add=0.):
        for r in names:
            c.foes[r]["hp"] = min(1000000, nice(math.exp(size[r] + add)))
    boss = [r for r in names if c.foes[r].get("boss")]
    shaped = bool(c.waves[0].get("press"))
    want = [w.get("press", 0) for w in c.waves]
    hold = {(n, names.index(s["foe"])): s.get("hold", HOLD) for n, w in enumerate(c.waves) for s in w["send"] if s["foe"] in boss}
    for turn in range(TURNS if shaped or boss else 0):
        res = runs(Table(c, land), k, "watch", 8, seed=100 * turn)
        pull, mix = .35 * (1 - turn / TURNS) + .06, Table(c, land).mix             # 갈수록 조금씩만 고쳐 한곳에 멎게 한다
        # 앞 웨이브에서 넘어온 것만으로 벌써 바란 만큼 쌓였으면 이 웨이브의 체력을 깎아도 소용없다. 그런 웨이브는 두고 앞을 고친다
        off = [0. if left > b * .7 or not b else max(-1., min(1., math.log(max(.03, a) / b)))
               for a, b, left in zip(peaks(res, len(want)), want, peaks(res, len(want), "begin", 0.))]
        far = max((len(r["peak"]) for r in res))                                   # 여기까지는 가 본 판이 있다. 못 가 본 곳은 고치지 않는다
        for i, r in enumerate(names):
            if r in boss:                                      # 보스는 쌓이는 수가 아니라 버티는 시간으로 맞춘다. 못 잡았으면 1.5 로 본다
                seen = [(1, math.log(max(.05, statistics.median(x["held"].get(at, 1.5) for x in res)) / v)) for at, v in hold.items() if at[1] == i and at[0] < far]
            else:
                seen = [(row[i], o) for row, o in list(zip(mix, off))[:far] if i in row] if shaped else []
            if seen:
                size[r] -= pull * max(-1., min(1., sum(s * o for s, o in seen) / sum(s for s, _ in seen)))
        put()
    if shaped or boss:
        res = runs(Table(c, land), k, "watch", 20)
        if shaped:
            full = [str(i) for i, (b, left) in enumerate(zip(want, peaks(res, len(want), "begin", 0.)), 1) if left > b * .7]
            if full:
                print(f"{', '.join(full)}웨이브는 앞 웨이브의 적이 남아 있어 바란 만큼 낮아지지 못합니다. 바로 앞 웨이브에 rest 를 두면 비울 틈이 생깁니다")
            print("바란 고비:", " ".join(f"{x:.2f}" for x in want))
            print("맞춘 모양:", " ".join(f"{x:.2f}" for x in peaks(res, len(want))))
        if boss:
            print("보스가 버틴 몫(바란 것):", ", ".join(f"{at[0] + 1}웨이브 {names[at[1]]} {statistics.median(r['held'].get(at, 1.5) for r in res):.2f}({v:.2f})" for at, v in hold.items()), flush=True)
    (lo, hi), add, step = c.level, 0., .3
    goal, best = (lo + min(hi, .97)) / 2, []
    for turn in range(9):
        put(add)
        win = skill(c, Table(c, land), k, 48)[0]
        best.append((abs(win - goal), add, win))
        if best[-1][0] < .04:
            break
        add, step = add + (step if win > goal else -step), step * .72
    _, add, win = min(best)
    put(add)
    if not lo <= win <= hi:
        note.append(f"승률이 {win:.0%} 에서 더 맞지 않습니다 (바란 것 {lo:.0%}~{hi:.0%}). " + (
            "kills_per_citizen 을 늘리거나(수입이 준다) limit 를 줄인 뒤 다시 해 보세요" if win > hi else
            "들쭉날쭉한 판입니다. limit 를 늘리거나 kills_per_citizen 을 줄인 뒤 다시 해 보세요"))
    print(f"{k}명 승률 {win:.0%}, 체력:", " ".join(f"{r} {c.foes[r]['hp']}" for r in names), flush=True)
    return note


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    design.add_options(ap)
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--table", action="store_true")
    ap.add_argument("--tune", action="store_true")
    a = ap.parse_args()
    c = design.load(a)
    land = land_.survey(c)
    say = lambda s: print(s, flush=True)
    if a.tune:
        note = tune(c, land)

        def change(d):
            for r, x in d["foes"].items():
                x["hp"] = c.foes[r]["hp"]
        design.write(a.design, change)
        say(f"찾은 hp 를 {a.design} 에 적었습니다")
        if note:
            raise design.CliError("맞추지 못한 것이 있습니다. 찾은 데까지는 적었습니다\n" + "\n".join(f"  - {x}" for x in note))
        return
    if a.table:
        res = runs(Table(c, land), c.seats, "watch", 10)
        say("산 것: " + str(dict(sum((r["bought"] for r in res), collections.Counter()))))
    bad, soft = judge(c, land, a.runs, say)
    say("\n".join(f"  알림: {x}" for x in [*soft, *balance_options.judge(c, land, say=say)]))
    say("\n".join(f"  - {x}" for x in bad) or "난이도 검사 통과")
    raise SystemExit(bool(bad))


import balance_options  # noqa: E402  이 파일의 이름을 쓰므로 끝에서 부른다

if __name__ == "__main__":
    try:
        main()
    except design.CliError as e:
        raise SystemExit(f"실패: {e}")
