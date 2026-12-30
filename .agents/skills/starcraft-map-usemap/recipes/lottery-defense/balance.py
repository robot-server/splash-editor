#!/usr/bin/env python3
"""설계대로 한 판을 여러 번 셈해 보고, 난이도와 복권의 쓸모가 기준 안인지 잰다.

게임을 돌리는 것이 아니라 셈이다. 적은 한 마리씩 걷지 않고 길에 고르게 퍼진 것으로 보고, 유닛은 자리마다
길에 닿는 몫만큼 쏜다. 고개 돌리기·길 막힘·시민 옮기는 시간은 없다. 그 몫으로 화력을 EFF 만큼 깎는다.

    python3 balance.py --design 설계.json             # 기준 검사
    python3 balance.py --design 설계.json --table     # 복권값, 웨이브마다 쌓인 수까지
    python3 balance.py --design 설계.json --tune      # 웨이브 체력과 crowd, limit 을 찾아 설계 파일에 적는다
"""
import argparse
import collections
import math
import random
import statistics

import design
import land as land_
from design import FACTOR, prize

EFF = .7                             # 이론 화력 중 실제로 나오는 몫
STEP = 2                             # 한 번에 넘기는 타이머 값
FRAMES = 16                          # 타이머 1 = 16프레임
REACH = 18                           # 사거리는 가장자리끼리 잰다. 두 유닛의 반지름을 작게 잡은 값(픽셀)
ALERT = .6                           # 이만큼 차면 모으지 않고 바로 쓸 유닛을 산다

# 기준. 까닭은 NOTES.md "기준값"
WIN, EASY, UNLUCKY = .7, .95, .5     # 보고 고르면 이 사이로 이겨야 한다(사람 수마다) / 그중 운 나쁜 20% 판
SPAM, DICE = .4, .7                  # 한 가지만 사면 / 아무거나 사면 이보다 많이 이기면 안 된다
WEAK, WEAK_WIN = .4, .7              # 화력이 이만큼으로 떨어지면(손을 놓으면) 승률이 이 아래여야 한다
PEAK = .25                           # 이긴 판에서도 한 번은 한도의 이만큼 쌓여야 긴장이 있다
SPOTS, TOUCH = 10, 4                 # 한 사람마다 길 TOUCH 칸 넘게 쏠 수 있는 자리가 이만큼은 있어야 한다. 길 길이와 상관없다
TURNS, SAFE = 24, .85                # --tune 이 되풀이하는 수, 맞추는 승률
GOAL = (.1, .5)                     # --tune 이 맞추는 값: 첫 웨이브와 끝 웨이브에서 가장 쌓였을 때 한도의 몫
EARLY = .05                          # 첫 두 웨이브에서 지는 판이 이보다 많으면 안 된다. 뭘 해 보기도 전에 끝난다
FIRST, HOG = .02, .8                 # 복권마다 제일 나은 때가 이만큼은 있어야 한다 / 한 복권이 이보다 자주 1등이면 안 된다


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
        hit = (w["damage"] + w["bonus"] * level) * FACTOR.get(w["type"], {}).get(wave["size"], 1.)
        hp = wave["hp"]
        return hp / math.ceil(hp / max(hit, .5)) * w["hits"] / w["cooldown"] * FRAMES


class Table:
    """설계 하나에서 판마다 되풀이해 쓰는 값."""

    def __init__(self, c, land):
        self.c, self.field = c, Field(c, land)
        self.guns = {r: Gun(c, r) for r in c.units}
        self.waves = [{"hp": w["hp"], "air": c.stats[w["unit"]]["flyer"], "size": c.stats[w["unit"]]["size"], "seconds": w["seconds"]}
                      for w in c.waves]
        self.slots = {t["id"]: [prize(k) for k in t["slots"]] for t in c.tickets}
        self.cost = {t["id"]: t["cost"] for t in c.tickets}
        self.blank = {t["id"]: t["slots"].count("none") / 8 for t in c.tickets}
        self.rates, self.worths = {}, {}

    def rate(self, role, level, n):
        key = role, level, n
        if key not in self.rates:
            self.rates[key] = self.guns[role].rate(level, self.waves[n])
        return self.rates[key]


class Seat:
    def __init__(self, game, policy):
        self.g, self.t, self.policy = game, game.t, policy
        d = game.t.c.d
        self.citizens, self.ore, self.kills, self.dry = d["start"]["citizens"], 0, 0., 0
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
        gun, last = self.t.guns[role], len(self.t.waves) - 1
        near = 1 - (1 - self.g.spot(gun)) ** 12
        return near * sum(self.t.rate(role, self.level[gun.upgrade], min(max(i, 0), last)) for i in (n, n + 1)) / 2

    def price(self, upgrade):
        u = self.t.c.d["upgrades"]
        return u["cost"] + u["step"] * self.level[upgrade]

    def gain(self, upgrade, n):
        """미네랄 1 로 이 업그레이드에서 늘어나는 피해."""
        d, lv = self.t.c.d["upgrades"], self.level[upgrade]
        if lv >= d["max"]:
            return 0.
        now = sum(self.worth(r, n) * a.total() for r, a in self.army.items() if self.t.guns[r].upgrade == upgrade)
        return now * d["bonus"] / (1 + d["bonus"] * lv) / self.price(upgrade)

    def values(self, n):
        """복권마다 시민 한 명당 늘어나는 피해의 기댓값."""
        best = max((self.gain(u, n) for u in {g.upgrade for g in self.t.guns.values()}), default=0.)
        out, plain = {}, {}
        for tid, slots in self.t.slots.items():
            plain[tid] = sum(self.worth(r, n) * k if w == "unit" else best * .8 * k if w == "minerals" else 0. for w, r, k in slots)
        coin = max(plain[tid] / self.t.cost[tid] for tid in plain) / 8
        for tid, slots in self.t.slots.items():
            back = sum(k for w, _, k in slots if w == "citizens") / 8 + self.streak(self.t.blank[tid])
            out[tid] = (plain[tid] / 8 + back * coin) / self.t.cost[tid]
        return out

    def streak(self, blank):
        """이 복권을 긁으면 연속 꽝으로 돌려받을 몫이 시민 몇 명어치 달라지는가. 한 번만 더 꽝이면 받을 때는 꽝이 많은 복권이 좋다."""
        pity = self.t.c.d["pity"]
        after = [pity["citizens"] * .4 ** (pity["blanks"] - i) for i in range(pity["blanks"] + 1)]     # .4: 다음 것도 꽝일 확률의 어림
        return blank * after[self.dry + 1] + (1 - blank) * after[0] - after[self.dry]

    # -- 한 차례 --
    def spend(self, n):
        while self.ore:
            u = max((g.upgrade for g in self.t.guns.values()), key=lambda u: self.gain(u, n))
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
        if self.poor >= self.t.c.d["aid"]:
            self.poor = 0
            self.citizens += 1

    def choose(self, n, full):
        v = self.values(max(n, 0))
        if full > ALERT:                                     # 급하면 지금 살 수 있는 유닛 복권 중 제일 나은 것
            now = [t for t in v if self.t.cost[t] <= self.citizens and sum(w == "unit" for w, _, _ in self.t.slots[t]) >= 4]
            if now:
                self.g.ranks.append({t: v[t] for t in now})
                return max(now, key=v.get)
        self.g.ranks.append(v)
        return max(v, key=v.get)

    def scratch(self, tid, n):
        self.citizens -= self.t.cost[tid]
        self.bought[tid] += 1
        what, role, k = self.g.rng.choice(self.t.slots[tid])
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
        pity = self.t.c.d["pity"]
        if self.dry >= pity["blanks"]:
            self.dry = 0
            self.citizens += pity["citizens"]


class Game:
    SEAT = Seat                      # 선택 항목의 셈은 이것을 바꿔 끼운다
    swift = {}                       # 역할 → 공격이 몇 배 빠른가 (선택 항목 eud_haste)

    def __init__(self, t, seats, policy, seed, eff=EFF):
        self.t, self.k, self.eff, self.rng = t, seats, eff, random.Random(seed)
        self.crowd, self.ranks = [0, 0], []
        self.limit = t.c.d["limit"][seats - 1]
        self.seats = [self.SEAT(self, policy) for _ in range(seats)]
        self.foes, self.hurt, self.peak = [0] * len(t.waves), [0.] * len(t.waves), []

    def spot(self, gun):
        """다음 유닛이 설 자리에서 길에 닿는 몫. 나는 유닛은 셋씩 겹쳐 뜬다고 본다."""
        spots, n = self.t.field.cover(gun.range, gun.flyer), self.crowd[gun.flyer]
        return spots[min(n // 3 if gun.flyer else n, len(spots) - 1)]

    def play(self):
        c = self.t.c
        for clock in range(0, c.d["prep"], STEP):
            self.turn(-1)
        for n, w in enumerate(c.waves):
            total, out, top = c.total(w, self.k), 0, 0
            steps, spend = w["seconds"] // STEP, total / len(c.spawns) * c.gap(w, self.k) / design.TICK     # 다 나오는 데 걸리는 시간
            for i in range(steps):
                come = min(total, round(total * (i + 1) * STEP / spend))
                self.foes[n] += come - out
                out = come
                self.shoot(n)
                pile = sum(self.foes)
                top = max(top, pile)
                if pile >= self.limit:
                    return self.over(False, n, top)
                self.turn(n)
            self.peak.append(top / self.limit)
        return self.over(True, n, 0)

    def turn(self, n):
        full = sum(self.foes) / self.limit
        for s in self.seats:
            s.act(n, full)

    def shoot(self, now):
        waves = self.t.waves
        alive = [i for i in range(now + 1) if self.foes[i]]
        n = {a: sum(self.foes[i] for i in alive if waves[i]["air"] == a) for a in (False, True)}
        dealt = []
        for s in self.seats:
            mine = [0.] * len(alive)
            for role, spots in s.army.items():
                gun, level = self.t.guns[role], s.level[self.t.guns[role].upgrade]
                seen = [i for i in alive if (gun.air if waves[i]["air"] else gun.ground)]
                foes = sum(self.foes[i] for i in seen)
                if not foes:
                    continue
                busy = sum(m * (1 - (1 - v) ** foes) for v, m in spots.items()) * STEP * self.eff * self.swift.get(role, 1)
                for j, i in enumerate(alive):
                    if i in seen:
                        mine[j] += busy * self.t.rate(role, level, i) * self.foes[i] / foes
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
        """웨이브 i 의 적이 피해 hit 를 받고 몇 마리 죽는가. 하나씩 차례로 잡는 것으로 본다."""
        self.hurt[i] += hit
        hp = self.t.waves[i]["hp"]
        dead = min(self.foes[i], int(self.hurt[i] / hp))
        self.hurt[i] = self.hurt[i] - dead * hp if dead < self.foes[i] else 0.
        self.foes[i] -= dead
        return dead

    def over(self, win, n, top):
        self.peak.append(top / self.limit)
        return {"win": win, "wave": n + 1, "peak": self.peak, "luck": sum(s.luck for s in self.seats) / self.k, "ranks": self.ranks,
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
    """사거리가 짧아 길에 닿을 자리가 모자란 유닛."""
    road = len(t.field.road)
    for role, gun in t.guns.items():
        good = sum(v * road >= TOUCH for v in t.field.cover(gun.range, gun.flyer))
        if not gun.flyer and good < SPOTS * c.players:
            yield (f"units.{role}: 사거리 {gun.range / 32:.0f}칸으로 길을 {TOUCH}칸 넘게 쏠 자리가 {good}곳뿐입니다 (한 사람에 {SPOTS}곳, {c.players}명이면 "
                   f"{SPOTS * c.players}곳). places.path 를 유닛 자리 쪽으로 당기거나, map.paint 에서 유닛 자리를 길 쪽으로 넓히거나, 사거리가 긴 유닛으로 바꾸세요")


def judge(c, land, n=20, say=lambda s: None):
    """기준에 어긋난 것을 까닭과 고칠 방향으로 모두 돌려준다. 사람 수마다 승률은 2n 판, 나머지는 n 판이나 그 절반으로 잰다."""
    t, watched = Table(c, land), []
    bad = list(reach(c, t))
    for k in range(1, c.players + 1):
        res = runs(t, k, "watch", 2 * n)
        watched += res
        win, low, top = rate(res), worst(res), peak(res)
        lost = [r["wave"] for r in res if not r["win"]]
        say(f"{k}명: 보고 고르면 {win:4.0%} (운 나쁜 20%판 {low:4.0%}), 이긴 판에서 가장 쌓였을 때 한도의 {top:.0%}, "
            f"진 웨이브 {statistics.median(lost) if lost else '-'}, 유닛 {statistics.mean(r['units'] for r in res):.0f}기, "
            f"업그레이드 {statistics.mean(r['level'] for r in res):.0f}단계")
        if win < WIN or low < UNLUCKY:
            bad.append(f"{k}명일 때 너무 어렵습니다: 보고 골라도 승률 {win:.0%}, 운 나쁜 판 {low:.0%} (기준 {WIN:.0%}, {UNLUCKY:.0%} 이상). 주로 "
                       f"{statistics.median(lost):.0f}웨이브에서 집니다. limit 의 {k}번째 값을 늘리거나 {'waves 의 hp 를' if k == 1 else f'crowd 의 {k}번째 값을'} 낮추세요")
        elif win > EASY:
            bad.append(f"{k}명일 때 너무 쉽습니다: 승률 {win:.0%} (기준 {EASY:.0%} 이하). limit 의 {k}번째 값을 줄이거나 "
                       f"{'waves 의 hp 를' if k == 1 else f'crowd 의 {k}번째 값을'} 올리세요")
        if win and top < PEAK:
            bad.append(f"{k}명일 때 이긴 판은 아슬아슬한 때가 없습니다: 가장 쌓였을 때 한도의 {top:.0%} (기준 {PEAK:.0%} 이상). limit 의 {k}번째 값을 줄이고, "
                       "그래서 어려워지면 뒤쪽 웨이브의 hp 를 낮추세요")
        if sum(x <= 2 for x in lost) > EARLY * len(res):
            bad.append(f"{k}명일 때 {sum(x <= 2 for x in lost)}/{len(res)} 판이 첫 두 웨이브에서 끝납니다 (기준 {EARLY:.0%} 이하). waves 의 첫 두 hp 를 낮추거나 "
                       f"start.citizens 를 늘리거나 limit 의 {k}번째 값을 늘리세요")
        if len(lost) >= 6 and collections.Counter(lost).most_common(1)[0][1] > len(lost) * .7 and statistics.mode(lost) < len(c.waves):
            at = statistics.mode(lost)
            bad.append(f"{k}명일 때 진 판의 대부분이 {at}웨이브({c.waves[at - 1]['id']}) 하나에서 집니다. 그 웨이브의 hp 나 count 를 낮추고 앞뒤와 고르게 하세요")
    for k in sorted({1, c.players}):
        weak = rate(runs(t, k, "watch", n // 2, WEAK))
        dice = rate(runs(t, k, "random", n))
        say(f"{k}명: 유닛을 아무 데나 두면(화력 {WEAK:.0%}) {weak:4.0%}, 아무거나 사면 {dice:4.0%}")
        if weak > WEAK_WIN:
            bad.append(f"{k}명일 때 유닛을 아무 데나 둬도 {weak:.0%} 이깁니다 (기준 {WEAK_WIN:.0%} 이하). waves 의 hp 를 올리세요")
        if dice > DICE:
            bad.append(f"{k}명일 때 아무거나 사도 {dice:.0%} 이깁니다 (기준 {DICE:.0%} 이하). 비싼 복권에 꽝을 늘리거나 limit 를 줄이세요")
        spam = {x["id"]: rate(runs(t, k, x["id"], n // 2)) for x in c.tickets}
        say("      한 가지만 사면: " + ", ".join(f"{c.ticket_name(x)} {spam[x['id']]:.0%}" for x in c.tickets))
        for x in c.tickets:
            if spam[x["id"]] > SPAM:
                bad.append(f"{k}명일 때 {c.ticket_name(x)}만 사도 {spam[x['id']]:.0%} 이깁니다 (기준 {SPAM:.0%} 이하). "
                           f"tickets 의 {x['id']} 값을 올리거나 상품을 줄이고, 다른 복권을 낫게 하세요")
    for x in c.tickets:
        tid = x["id"]
        top, first = usefulness(c, watched)[tid]
        say(f"{c.ticket_name(x)}: 1등인 때 {first:.0%}, 가장 좋을 때 1등의 {top:.0%}")
        if first < FIRST:
            how = ("citizens 칸을 늘리거나(값보다는 작게) 꽝을 늘려 연속 꽝을 노릴 때 쓰이게 하세요" if any(w == "citizens" for w, _, _ in t.slots[tid])
                   else "none 칸을 줄이거나 나오는 유닛의 power, minerals 를 올리세요")
            bad.append(f"tickets 의 {tid}: 제일 나은 때가 {first:.1%} 뿐이라 살 까닭이 없습니다 (기준 {FIRST:.0%} 이상, 가장 좋을 때도 1등의 {top:.0%}). {how}")
        if first > HOG:
            bad.append(f"tickets 의 {tid}: {first:.0%} 의 때에 제일 낫습니다 (기준 {HOG:.0%} 이하). 고민이 없어지니 상품을 줄이세요")
    idle = statistics.median(r["idle"] for r in watched)
    say(f"시민이 한 명도 없이 가장 오래 기다린 시간(타이머) {idle:.0f}")
    if idle > 90:
        bad.append(f"할 일 없이 기다리는 시간이 {idle:.0f} 까지 갑니다 (기준 90 이하). aid 를 줄이거나 waves 의 count 를 늘리세요")
    return bad


# --- 값 맞추기 ---

def nice(x):
    """읽기 좋게 두 자리로 맞춘 값."""
    k = 10 ** max(0, int(math.log10(x)) - 1)
    return max(1, round(x / k) * k)


def tune(c, land, n=10, hp=True):
    """웨이브마다 쌓이는 양이 고르게 늘도록 체력을 맞춘 뒤, 사람 수마다 crowd 와 limit 을 찾는다. 못 맞춘 것을 돌려준다."""
    last = len(c.waves) - 1
    want = [GOAL[0] + (GOAL[1] - GOAL[0]) * i / last for i in range(last + 1)]
    size = [math.log(w["hp"]) for w in c.waves]
    for turn in range(TURNS if hp else 0):
        res = runs(Table(c, land), 1, "watch", n, seed=100 * turn)
        off = [math.log(statistics.median(max(.05, r["peak"][i]) if len(r["peak"]) > i else 1.5 for r in res) / want[i]) for i in range(last + 1)]
        pull = .3 * (1 - turn / TURNS) + .05                  # 갈수록 조금씩만 고쳐 한곳에 멎게 한다
        size = [s - pull * max(-1., min(1., o)) for s, o in zip(size, off)]
        size = [statistics.mean(size[max(0, i - 1):i + 2]) if 0 < i < last else s for i, s in enumerate(size)]
        for i, w in enumerate(c.waves):                       # 뒤 웨이브가 앞보다 약해지지 않게
            size[i] = max(size[i], size[i - 1] + .03) if i else size[i]
            w["hp"] = nice(math.exp(size[i]))
    for _ in range(8 if hp else 0):                                        # 쌓이는 양은 맞아도 이기는 판이 모자라면 조금씩 낮춘다
        res = runs(Table(c, land), 1, "watch", 20)
        if rate(res) >= SAFE and worst(res) >= UNLUCKY:
            break
        for w in c.waves:
            w["hp"] = nice(w["hp"] * .95)
    print("waves 의 hp:", " ".join(str(w["hp"]) for w in c.waves), flush=True)
    # 사람 수마다: crowd 로 적의 수를, limit 으로 승률을 맞춘다. limit 을 한껏 늘려 놓고 돌린 뒤 SAFE 만큼 이기는 선을 고른다
    note, crowd, limit, asked = [], [1], [], c.d["limit"][:]
    for k in range(1, c.players + 1):
        found = []
        for x in [10] if k == 1 else range(round(k * 12), round(k * 9) - 1, -max(1, k // 2)):
            c.d["limit"][k - 1], c.d["crowd"][k - 1] = 500, max(x / 10, crowd[-1] + .1 if k > 1 else 1)
            res = runs(Table(c, land), k, "watch", 16, seed=k * 100)
            tops = sorted(max(r["peak"]) * 500 for r in res)
            start = max(max(r["peak"][:2]) for r in res) * 500 * 1.25           # 첫 두 웨이브에서는 지지 않게
            line = math.ceil(max(20, tops[round(SAFE * len(tops)) - 1] * 1.03, start) / 5) * 5
            found.append((abs(math.log(line / asked[k - 1])), c.d["crowd"][k - 1], line))
        tried = []
        for _, c.d["crowd"][k - 1], line in sorted(found)[:3]:  # 바란 한도에 가까운 것부터 다시 재어 조금씩 맞춘다
            for _ in range(5):
                line = c.d["limit"][k - 1] = min(500, max([line, *limit[-1:]]))
                res = runs(Table(c, land), k, "watch", 40)
                win = rate(res)
                tried.append((abs(win - SAFE) + 3 * max(0, PEAK + .02 - peak(res)), c.d["crowd"][k - 1], line, win))
                if WIN + .05 <= win <= EASY - .025 and peak(res) >= PEAK + .02:
                    break
                line = round(line * (1.1 if win < SAFE else .93) / 5) * 5
            else:
                continue
            break
        else:
            _, c.d["crowd"][k - 1], line, win = min(tried)
            c.d["limit"][k - 1] = line
            note.append(f"{k}명일 때 승률이 {win:.0%} 에서 더 맞지 않습니다. " + (
                "너무 쉽습니다. kills_per_citizen 을 늘리거나(수입이 준다) waves 의 count 를 늘린 뒤 다시 해 보세요" if win > SAFE else
                "너무 어렵거나 들쭉날쭉합니다. kills_per_citizen 을 줄이거나 waves 의 count 를 줄인 뒤 다시 해 보세요"))
        crowd.append(c.d["crowd"][k - 1])
        crowd = crowd[1:] if k == 1 else crowd
        limit.append(line)
        print(f"{k}명: crowd {crowd[-1]}, limit {line}, 승률 {win:.0%}", flush=True)
    if limit[0] < 60 or limit[-1] > 450:
        note.append(f"limit 이 {limit[0]}~{limit[-1]} 입니다. 60~450 을 벗어나면 숫자가 어색하거나 유닛이 너무 많습니다. waves 의 count 를 "
                    f"{'늘리세요' if limit[0] < 60 else '줄이세요'}")
    return note


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    design.add_options(ap)
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--table", action="store_true")
    ap.add_argument("--tune", action="store_true")
    ap.add_argument("--crowd", action="store_true", help="--tune 에서 웨이브 체력은 두고 crowd 와 limit 만 찾는다")
    a = ap.parse_args()
    c = design.load(a)
    land = land_.survey(c)
    if a.tune:
        note = tune(c, land, hp=not a.crowd)

        def change(d):
            for w, x in zip(d["waves"], c.waves):
                w["hp"] = x["hp"]
            d.update(crowd=c.d["crowd"], limit=c.d["limit"])
        design.write(a.design, change)
        print(f"찾은 hp, crowd, limit 을 {a.design} 에 적었습니다")
        if note:
            raise design.CliError("맞추지 못한 것이 있습니다. 찾은 데까지는 적었습니다\n" + "\n".join(f"  - {x}" for x in note))
        return
    if a.table:
        t = Table(c, land)
        for k in (1, c.players):
            res = runs(t, k, "watch", 10)
            m = max(len(r["peak"]) for r in res)
            print(f"{k}명, 웨이브마다 쌓인 최대(한도의 몫):", " ".join(f"{statistics.median(r['peak'][i] for r in res if len(r['peak']) > i):.2f}" for i in range(m)))
            print("   산 것:", dict(sum((r["bought"] for r in res), collections.Counter())))
    say = lambda s: print(s, flush=True)
    bad = judge(c, land, a.runs, say) + balance_options.judge(c, land, say=say)
    print("\n".join(f"  - {b}" for b in bad) or "난이도 검사 통과")
    raise SystemExit(bool(bad))


import balance_options  # noqa: E402  이 파일의 이름을 쓰므로 끝에서 부른다

if __name__ == "__main__":
    try:
        main()
    except design.CliError as e:
        raise SystemExit(f"실패: {e}")
