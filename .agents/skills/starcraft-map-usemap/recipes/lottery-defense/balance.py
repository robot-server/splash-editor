#!/usr/bin/env python3
"""설계대로 한 판을 여러 번 셈해 보고, 난이도와 복권의 쓸모가 기준 안인지 잰다.

게임을 돌리는 것이 아니라 셈이다. 적은 한 마리씩 걷지 않고 길에 고르게 퍼진 것으로 보고, 유닛은 자리마다
길에 닿는 몫만큼 쏜다. 고개 돌리기·길 막힘·시민 옮기는 시간은 없다. 그 몫으로 화력을 EFF 만큼 깎는다.

    python3 balance.py --design 설계.json             # 기준 검사
    python3 balance.py --design 설계.json --table     # 복권값, 웨이브마다 쌓인 수까지
    python3 balance.py --design 설계.json --tune      # 웨이브 체력과 crowd 를 찾아 설계 파일에 적는다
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
WIN, UNLUCKY = .75, .5               # 보고 고르면 이만큼은 이겨야 한다 / 그중 운 나쁜 20% 판
SPAM, DICE = .4, .7                  # 한 가지만 사면 / 아무거나 사면 이보다 많이 이기면 안 된다
WEAK, WEAK_WIN = .4, .7              # 화력이 이만큼으로 떨어지면(손을 놓으면) 승률이 이 아래여야 한다
PEAK = .25                           # 이긴 판에서도 한 번은 한도의 이만큼 쌓여야 긴장이 있다
SPOTS = 10                           # 한 사람마다 가장 짧은 사거리로도 길에 닿는 자리가 이만큼은 있어야 한다
TURNS, SAFE = 24, .85
GOAL = (.2, .4)                     # --tune 이 맞추는 값: 첫 웨이브와 끝 웨이브에서 가장 쌓였을 때 한도의 몫
USE, HOG = .5, .8                    # 복권마다 제일 나은 복권의 이만큼은 하는 때가 있어야 한다 / 한 복권이 이보다 자주 1등이면 안 된다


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
            back = sum(k for w, _, k in slots if w == "citizens")
            out[tid] = (plain[tid] + back * coin) / 8 / self.t.cost[tid]
        return out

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
    def __init__(self, t, seats, policy, seed, eff=EFF):
        self.t, self.k, self.eff, self.rng = t, seats, eff, random.Random(seed)
        self.crowd, self.ranks = [0, 0], []
        self.limit = t.c.d["limit"][seats - 1]
        self.seats = [Seat(self, policy) for _ in range(seats)]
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
            steps = w["seconds"] // STEP
            for i in range(steps):
                come = min(total, round(total * (i + 1) / (steps * .95)))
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
                busy = sum(m * (1 - (1 - v) ** foes) for v, m in spots.items()) * STEP * self.eff
                for j, i in enumerate(alive):
                    if i in seen:
                        mine[j] += busy * self.t.rate(role, level, i) * self.foes[i] / foes
            dealt.append(mine)
        for j, i in enumerate(alive):
            hit = sum(m[j] for m in dealt)
            if not hit:
                continue
            self.hurt[i] += hit
            dead = min(self.foes[i], int(self.hurt[i] / waves[i]["hp"]))
            self.hurt[i] = self.hurt[i] - dead * waves[i]["hp"] if dead < self.foes[i] else 0.
            self.foes[i] -= dead
            for s, m in zip(self.seats, dealt):              # 자기가 잡은 만큼 자기 시민이 된다
                s.kills += dead * m[j] / hit
        need = self.t.c.kills(self.k)
        for s in self.seats:
            got = int(s.kills / need)
            s.kills -= got * need
            s.citizens += got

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
            if not top:
                continue
            n += 1
            first[max(v, key=v.get)] += 1
            for k, x in v.items():
                best[k] = max(best[k], x / top)
    return {t["id"]: (best[t["id"]], first[t["id"]] / max(1, n)) for t in c.tickets}


def judge(c, land, n=20, say=lambda s: None):
    """기준에 어긋난 것을 까닭과 고칠 방향으로 돌려준다."""
    t, bad, watched = Table(c, land), [], []
    for role, gun in t.guns.items():
        good = sum(v >= .03 for v in t.field.cover(gun.range, gun.flyer))
        if not gun.flyer and good < SPOTS * c.players:
            bad.append(f"{role}: 사거리 {gun.range / 32:.0f}칸으로 길에 닿는 자리가 {good}곳뿐입니다 (기준 {SPOTS * c.players}곳). "
                       "유닛 자리를 길 쪽으로 넓히거나 path 를 가까이 옮기거나 사거리가 긴 유닛으로 바꾸세요")
    if bad:
        return bad
    for k in range(1, c.players + 1):
        res = runs(t, k, "watch", n)
        watched += res
        win, low = rate(res), worst(res)
        lost = [r["wave"] for r in res if not r["win"]]
        top = peak(res)
        say(f"{k}명: 보고 고르면 {win:4.0%} (운 나쁜 20%판 {low:4.0%}), 이긴 판에서 가장 쌓였을 때 한도의 {top:.0%}, "
            f"진 웨이브 {statistics.median(lost) if lost else '-'}, 유닛 {statistics.mean(r['units'] for r in res):.0f}기, "
            f"업그레이드 {statistics.mean(r['level'] for r in res):.0f}단계")
        if win < WIN or low < UNLUCKY:
            bad.append(f"{k}명일 때 너무 어렵습니다: 보고 골라도 승률 {win:.0%}, 운 나쁜 판 {low:.0%} (기준 {WIN:.0%}, {UNLUCKY:.0%}). "
                       f"{'waves 의 hp 를 낮추거나' if k == 1 else f'crowd 의 {k}번째 값을 낮추거나'} limit 를 늘리세요. "
                       f"주로 {statistics.median(lost):.0f}웨이브에서 집니다")
        elif top < PEAK:
            bad.append(f"{k}명일 때 너무 쉽습니다: 가장 쌓였을 때도 한도의 {top:.0%} 입니다 (기준 {PEAK:.0%} 이상). "
                       f"{'waves 의 hp 를' if k == 1 else f'crowd 의 {k}번째 값을'} 올리세요")
    for k in sorted({1, c.players}):
        weak = rate(runs(t, k, "watch", n // 2, WEAK))
        dice = rate(runs(t, k, "random", n))
        say(f"{k}명: 유닛을 아무 데나 두면(화력 {WEAK:.0%}) {weak:4.0%}, 아무거나 사면 {dice:4.0%}")
        if weak > WEAK_WIN:
            bad.append(f"{k}명일 때 유닛을 아무 데나 둬도 {weak:.0%} 이깁니다 (기준 {WEAK_WIN:.0%} 이하). 적을 더 세게 하세요")
        if dice > DICE:
            bad.append(f"{k}명일 때 아무거나 사도 {dice:.0%} 이깁니다 (기준 {DICE:.0%} 이하). 복권마다 좋은 때가 다르게 하세요")
        for x in c.tickets:
            spam = rate(runs(t, k, x["id"], n // 2))
            say(f"      {c.ticket_name(x)}만 사면 {spam:4.0%}")
            if spam > SPAM:
                bad.append(f"{k}명일 때 {c.ticket_name(x)}만 사도 {spam:.0%} 이깁니다 (기준 {SPAM:.0%} 이하). "
                           "이 복권의 값을 올리거나 상품을 줄이고, 다른 복권을 낫게 하세요")
    for tid, (top, first) in usefulness(c, watched).items():
        say(f"{c.ticket_name({'id': tid})}: 가장 좋을 때 1등의 {top:.0%}, 1등인 때 {first:.0%}")
        if top < USE:
            bad.append(f"복권 {tid}: 가장 좋을 때도 제일 나은 복권의 {top:.0%} 값입니다 (기준 {USE:.0%}). 살 까닭이 없으니 상품을 좋게 하세요")
        if first > HOG:
            bad.append(f"복권 {tid}: {first:.0%} 의 때에 제일 낫습니다 (기준 {HOG:.0%} 이하). 고민이 없어지니 상품을 줄이세요")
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
    """웨이브마다 쌓이는 양이 고르게 늘도록 체력을 맞춘 뒤, 사람 수마다 crowd 와 kills_per_citizen 을 찾는다."""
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
    # 시민 한 명에 드는 처치 수가 정수라 수입이 껑충 뛴다. 반으로 좁히지 않고 큰 값부터 하나씩 내려온다
    crowd, kills = [1], c.d["kills_per_citizen"][:1]
    for k in range(2, c.players + 1):
        tries = [(x / 10, y) for x in range(round(k * 11), round(crowd[-1] * 10), -1)
                 for y in sorted({math.ceil(kills[0] * x / 10 / k), math.floor(kills[0] * x / 10 / k)}, reverse=True)]
        for c.d["crowd"][k - 1], c.d["kills_per_citizen"][k - 1] in tries:
            t = Table(c, land)
            res = runs(t, k, "watch", 5)
            if rate(res) < SAFE or not PEAK < peak(res) < GOAL[1] + .15:
                continue
            res += runs(t, k, "watch", 15, seed=5)
            if rate(res) >= SAFE and worst(res) >= UNLUCKY and peak(res) > PEAK + .02:
                break
        else:
            raise design.CliError(f"{k}명일 때 맞는 crowd 를 찾지 못했습니다. limit 를 늘리거나 줄인 뒤 다시 해 보세요")
        crowd.append(c.d["crowd"][k - 1])
        kills.append(c.d["kills_per_citizen"][k - 1])
        print("crowd:", crowd, "kills_per_citizen:", kills, flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    design.add_options(ap)
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--table", action="store_true")
    ap.add_argument("--tune", action="store_true")
    ap.add_argument("--crowd", action="store_true", help="--tune 에서 웨이브 체력은 두고 crowd 만 찾는다")
    a = ap.parse_args()
    c = design.load(a)
    land = land_.survey(c)
    if a.tune:
        tune(c, land, hp=not a.crowd)

        def change(d):
            for w, x in zip(d["waves"], c.waves):
                w["hp"] = x["hp"]
            d.update(crowd=c.d["crowd"], kills_per_citizen=c.d["kills_per_citizen"])
        return design.write(a.design, change)
    if a.table:
        t = Table(c, land)
        for k in (1, c.players):
            res = runs(t, k, "watch", 10)
            m = max(len(r["peak"]) for r in res)
            print(f"{k}명, 웨이브마다 쌓인 최대(한도의 몫):", " ".join(f"{statistics.median(r['peak'][i] for r in res if len(r['peak']) > i):.2f}" for i in range(m)))
            print("   산 것:", dict(sum((r["bought"] for r in res), collections.Counter())))
    bad = judge(c, land, a.runs, lambda s: print(s, flush=True))
    print("\n".join(f"  - {b}" for b in bad) or "난이도 검사 통과")
    raise SystemExit(bool(bad))


if __name__ == "__main__":
    try:
        main()
    except design.CliError as e:
        raise SystemExit(f"실패: {e}")
