"""선택 항목을 켰을 때의 쓸모를 잰다. 안 쓰고도 깰 수 있는지는 balance.py 의 judge 가 그대로 본다.

balance.py 의 셈에 세 가지를 더한다.
- 적마다 남은 체력. 체력 깎기는 "맞추는" 것이라 이미 많이 맞은 적은 회복되기 때문이다. 피해가 하나에 몰리는지
  모두에게 퍼지는지는 게임에서 재지 못했다. 그래서 두 끝인 even 0(하나씩 잡는다)과 1(모두 똑같이 맞는다)을 모두 본다.
- 팔아서 빈 자리. 다음 유닛이 그 자리에 선다.
- 같은 운. 같은 판에서 같은 복권을 몇 번째 긁느냐로 결과가 정해져, 쓴 판과 안 쓴 판을 짝지어 견줄 수 있다.
"""
import collections
import multiprocessing
import os
import random
import statistics

import balance
import options
from balance import EASY, SPAM, STEP, rate

RUNS = 40
EVEN = (0, 1)
CRISIS = .5                          # 한도의 이만큼 쌓이면 위기로 보고 깎기를 쓴다
SAVE = .25                           # 웨이브가 이만큼 지나면 한 사람이 깎기 값을 남겨 둔다
LATE, WORTH, EACH = .45, .5, 3       # 되팔기: 이때부터, 업그레이드 이득의 이 몫도 못 하는 유닛을, 한 번에 이만큼까지
CLEAR = .02                          # 가장 쌓였을 때가 한도의 이만큼은 달라야 나아지거나 나빠진 판으로 센다
HELP = .1                            # 나아진 판이 나빠진 판보다 전체의 이만큼은 많아야 쓸모가 있다


class Luck:
    def __init__(self, seed):
        self.seed, self.seen = seed, collections.Counter()

    def choice(self, items):
        key = str(items)
        self.seen[key] += 1
        return random.Random(f"{self.seed}/{key}/{self.seen[key]}").choice(items)


class Herd:
    """한 웨이브의 적들. 앞에 있을수록 많이 맞았다. 칸마다 [고르게 받은 피해를 셀 기준, 마리 수]."""

    def __init__(self, hp):
        self.hp, self.all, self.rows, self.n = hp, 0., collections.deque(), 0

    def left(self, base):
        return self.hp - (self.all - base)

    def add(self, k):
        if k > 0:
            self.rows.append([self.all, k])
            self.n += k

    def hit(self, damage, even):
        """피해의 even 만큼은 모두에게 고르게, 나머지는 가장 많이 맞은 적부터. 죽은 수를 돌려준다."""
        was, focus = self.n, damage * (1 - even)
        self.all += damage * even / max(1, self.n)
        while self.rows and self.left(self.rows[0][0]) <= 0:
            base, k = self.rows.popleft()
            focus -= self.left(base) * k                        # 넘친 피해는 다음 적에게 간다
            self.n -= k
        while self.rows and focus > 0:
            base, k = self.rows[0]
            need = self.left(base)
            dead = min(k, int(focus / need))
            focus -= dead * need
            self.n -= dead
            self.rows.popleft()
            if dead < k:
                rest = k - dead - 1
                if rest:
                    self.rows.appendleft([base, rest])
                self.rows.appendleft([base - focus, 1])
                focus = 0
        return was - self.n

    def cut(self, share):
        """모두 체력 share 로 맞춘다. 회복된 마리 수를 돌려준다."""
        healed = sum(k for base, k in self.rows if self.left(base) < share * self.hp)
        self.rows = collections.deque([[self.all - (1 - share) * self.hp, self.n]] if self.n else [])
        return healed


class Seat(balance.Seat):
    def __init__(self, game, policy):
        self.rows = []                                         # 가진 유닛: (역할, 자리 차례, 길에 닿는 몫)
        super().__init__(game, policy)

    def unit(self, role):
        gun, g = self.t.guns[role], self.g
        share, free = g.spot(gun), g.free[gun.flyer]
        at = min(free) if free else g.crowd[gun.flyer]
        if free:
            free.remove(at)
        else:
            g.crowd[gun.flyer] += 1
        self.army[role][share] += 1
        self.rows.append((role, at, share))

    def spend(self, n):
        keep = 0
        if self.g.wants(n) and (self.g.haste == "rush" or self is self.g.seats[0]):              # 공용 업그레이드 값. rush 는 모두가 모은다
            keep = self.g.next_price()
        if self.g.cut and self.g.left:
            if self.g.cut == "spam" or self is self.g.seats[0] and n >= SAVE * len(self.t.waves):
                keep = max(keep, self.g.cost)
        if self.ore > keep:
            self.ore -= keep
            super().spend(n)
            self.ore += keep

    def act(self, n, full):
        super().act(n, full)
        if n < 0 or not self.g.sell:
            return
        if self.g.sell == "dump":
            self.drop(list(self.rows))
        elif n >= LATE * len(self.t.waves):
            self.drop(self.weak(n, WORTH)[:EACH])
        self.spend(n)

    def weak(self, n, limit=float("inf")):
        """팔 수 있는 유닛을 팔기 좋은 것부터. 주는 피해가, 판 값으로 업그레이드해서 느는 피해의 limit 배 아래인 것만."""
        best = max(self.gain(u, n) for u in {g.upgrade for g in self.t.guns.values()})
        waves, last = (n, n + 1), len(self.t.waves) - 1

        def pays(role, share):
            level = self.level[self.t.guns[role].upgrade]
            own = (1 - (1 - share) ** 12) * sum(self.t.rate(role, level, min(i, last)) for i in waves) / 2
            return own / max(1e-9, best * self.g.prices[role])
        score = {k: pays(*k) for k in {(role, share) for role, _, share in self.rows if role in self.g.prices}}
        return sorted((x for x in self.rows if score.get((x[0], x[2]), limit) < limit), key=lambda x: score[x[0], x[2]])

    def drop(self, rows, until=None):
        """keep 기는 남기고 판다. until 이 있으면 돈이 그만큼 될 때까지만."""
        for x in rows:
            if x[0] not in self.g.prices or len(self.rows) <= self.g.keep or until is not None and self.ore >= until:
                continue
            role, at, share = x
            self.rows.remove(x)
            self.army[role][share] -= 1
            self.g.free[self.t.guns[role].flyer].append(at)
            self.ore += self.g.prices[role]
            self.g.sold += 1


class Game(balance.Game):
    """cut: None 안 씀, wise 위기에만, spam 돈이 되는 대로. sell: None, wise 중반부터 약한 것만, dump 나오는 대로 모두.
    haste: None, wise 내 업그레이드보다 나을 때, rush 모두가 무엇보다 먼저.
    sham: 돈은 똑같이 내는데 아무 일도 안 일어난다. 여럿일 때는 한 사람이 돈을 묶어 두기만 해도 처치와 시민이 나머지에게 몰려
    승률이 오른다(업그레이드가 사람마다 따로라서). 그 몫을 항목의 효과로 잘못 세지 않으려고 이것과도 견준다."""
    SEAT = Seat

    def __init__(self, t, seats, policy, seed, even=0, cut=None, sell=None, haste=None, sham=False):
        x, y = t.c.options.get("cut"), t.c.options.get("sell")
        self.even, self.cut, self.sell, self.free = even, cut, sell, [[], []]
        self.left, self.rest, self.used, self.healed, self.touched, self.sold = x["uses"] if x else 0, 0, 0, 0, 0, 0
        self.cost, self.prices, self.keep = x["cost"][seats - 1] if x else 0, y["prices"] if y else {}, y["keep"] if y else 0
        self.sham = sham
        self.haste, self.fast, self.lock, self.steps, self.seats = haste, 0, 0, [], []
        if haste:
            z = t.c.options["eud_haste"]
            self.pause, base = z["rest"], options.swift_weapons(t.c)
            for v in (100, *z["cooldown"]):                    # 반올림 때문에 무기마다 조금 다르다. 가장 덜 빨라지는 무기로 센다
                self.steps.append({r: min(base[w] / options.cooldown(base[w], v) for w in options.held(t.c, t.c.unit(r))) for r in t.c.units})
        self.herds = [Herd(w["hp"]) for w in t.waves]
        super().__init__(t, seats, policy, seed)
        self.rng = Luck(seed)

    def next_price(self):
        return options.price(self.t.c, self.k, self.fast)

    def wants(self, n):
        """공용 업그레이드를 살 때인가. wise 는 모두가 얻는 피해를 첫 사람이 제 업그레이드에서 얻는 것과 견준다."""
        if not self.haste or self.fast >= len(self.steps) - 1:
            return False
        if self.haste == "rush":
            return True
        n, me = max(n, 0), self.seats[0]
        now, then = self.steps[self.fast], self.steps[self.fast + 1]
        more = sum(s.worth(r, n) * a.total() * (then[r] / now[r] - 1) for s in self.seats for r, a in s.army.items())
        return more / self.next_price() > max(me.gain(u, n) for u in {g.upgrade for g in self.t.guns.values()})

    def spot(self, gun):
        free = self.free[gun.flyer]
        if not free:
            return super().spot(gun)
        spots, n = self.t.field.cover(gun.range, gun.flyer), min(free)
        return spots[min(n // 3 if gun.flyer else n, len(spots) - 1)]

    def fall(self, i, hit):
        dead = self.herds[i].hit(hit, self.even)
        self.foes[i] = self.herds[i].n
        return dead

    def shoot(self, now):
        self.herds[now].add(self.foes[now] - self.herds[now].n)
        super().shoot(now)
        self.rest, self.lock = max(0, self.rest - STEP), max(0, self.lock - STEP)
        payer = max(self.seats, key=lambda s: s.ore) if self.haste == "rush" else self.seats[0]
        if self.haste and not self.lock and self.wants(now) and payer.ore >= self.next_price():
            payer.ore -= self.next_price()
            self.fast, self.lock = self.fast + 1, self.pause
            self.swift = {} if self.sham else self.steps[self.fast]
        pile = sum(self.foes)
        if self.cut and self.left and not self.rest and pile and (self.cut == "spam" or pile >= CRISIS * self.limit):
            self.slash(now)

    def slash(self, now):
        buyer = max(self.seats, key=lambda s: s.ore)
        if self.sell == "wise":                                # 모자라면 약한 유닛을 팔아서 낸다
            buyer.drop(buyer.weak(now), until=self.cost)
        if buyer.ore < self.cost:
            return
        x = self.t.c.options["cut"]
        buyer.ore -= self.cost
        self.touched += sum(self.foes)
        if not self.sham:
            self.healed += sum(h.cut(x["percent"] / 100) for h in self.herds)
        self.left, self.rest, self.used = self.left - 1, x["rest"], self.used + 1

    def play(self):
        return {**super().play(), "used": self.used, "healed": self.healed, "touched": self.touched, "sold": self.sold, "fast": self.fast}


def _load(c, land):
    global _table
    _table = balance.Table(c, land)


def _one(job):
    seats, seed, policy, how = job
    return Game(_table, seats, policy, seed, **how).play()


def _better(mine, base):
    """(나아진 판, 나빠진 판). 이기고 지는 것이 바뀌었거나, 둘 다 이겼는데 덜 쌓였거나, 둘 다 졌는데 더 버틴 것."""
    good = bad = 0
    for a, b in zip(mine, base):
        if a["win"] != b["win"]:
            up = 1 if a["win"] else -1
        elif a["win"]:
            gap = max(b["peak"]) - max(a["peak"])
            up = 0 if abs(gap) < CLEAR else gap
        else:
            up = a["wave"] - b["wave"]
        good, bad = good + (up > 0), bad + (up < 0)
    return good, bad


def judge(c, land, n=RUNS, say=lambda s: None, counts=None):
    """켠 항목이 쓸모 있고, 그것만으로 이기지는 못하고, 너무 쉽게 만들지 않는지. 어긋난 것을 돌려준다.
    counts 는 잴 사람 수로, 비우면 모두 잰다(시험에서 한 가지만 볼 때 쓴다)."""
    if not c.options:
        return []
    on = [k for k in ("cut", "sell", "eud_haste") if k in c.options]
    ore = max(c.tickets, key=lambda t: sum(k.startswith("minerals") for k in t["slots"]))["id"]
    wise = {k.removeprefix("eud_"): "wise" for k in on}
    plans = {("base", e): ("watch", {"even": e}) for e in EVEN}
    for e in EVEN if "cut" in on else ():
        plans["cut", e] = "watch", {"even": e, "cut": "wise"}
    if "cut" in on:
        plans["cut sham", 0] = "watch", {"cut": "wise", "sham": True}
        plans["spam", 0] = "watch", {"cut": "spam"}
        plans["only", 0] = ore, {"cut": "spam"}
    if "sell" in on:
        plans["sell", 0] = "watch", {"sell": "wise"}
        plans["dump", 0] = "watch", {"sell": "dump"}
    if "eud_haste" in on:
        plans["haste", 0] = "watch", {"haste": "wise"}
        plans["haste sham", 0] = "watch", {"haste": "wise", "sham": True}
        plans["rush", 0] = "watch", {"haste": "rush"}
        plans["first", 0] = ore, {"haste": "rush"}
    plans["all", 0] = "watch", wise
    # 혼자와 다 함께일 때 모두 재고, 그 사이에서는 너무 쉬워지지 않는지만 본다
    each = {k: plans if k in (1, c.players) else {("all", 0): plans["all", 0]} for k in counts or range(1, c.players + 1)}
    jobs = [(k, i, *plan) for k in each for plan in each[k].values() for i in range(n)]
    order = sorted(range(len(jobs)), key=lambda i: -jobs[i][0])                              # 오래 걸리는 판부터 나눠 준다
    with multiprocessing.get_context("spawn").Pool(max(1, min(4, (os.cpu_count() or 2) // 2)), _load, (c, land)) as pool:
        out = dict(zip(order, pool.imap(_one, [jobs[i] for i in order], 4)))
    rows = iter([out[i] for i in range(len(jobs))])
    res = {k: {name: [next(rows) for _ in range(n)] for name in each[k]} for k in each}
    return [x for k in each for x in _verdict(c, k, res[k], n, say)]


def _verdict(c, k, res, n, say):
    mean = lambda rows, key: statistics.mean(r[key] for r in rows)

    def easy(rows, key, what):
        if rate(rows) > EASY:
            yield f"{k}명일 때 {what} 승률이 {rate(rows):.0%} 입니다 (기준 {EASY:.0%} 이하). {key}"

    def help_(name, what, key, least):
        good, bad = _better(res[name], res["base", name[1]])
        if good - bad < least * n:
            yield f"{k}명일 때 {what} 써도 나아지지 않습니다: 나아진 판 {good}, 나빠진 판 {bad} (나아진 판이 {least * n:.0f} 이상 많아야 합니다). {key}"
        if (f"{name[0]} sham", name[1]) in res:                # 돈만 내고 효과가 없는 판. 이것보다도 나아야 항목 덕이다
            good, bad = _better(res[name], res[f"{name[0]} sham", name[1]])
            say(f"      효과 없이 돈만 내면 {rate(res[f'{name[0]} sham', name[1]]):.0%} (그보다 나아진 판 {good}, 나빠진 판 {bad})")
            if good - bad < HELP * n:
                yield (f"{k}명일 때 {what} 써서 나아진 것이 항목 덕이 아닙니다: 효과 없이 돈만 낸 판보다 나아진 판 {good}, 나빠진 판 {bad} "
                       f"(나아진 판이 {HELP * n:.0f} 이상 많아야 합니다). {key}")
    full = res["all", 0]
    say(f"{k}명, 켠 것을 모두 잘 쓰면 {rate(full):.0%} (깎기 {mean(full, 'used'):.1f}번, 되판 유닛 {mean(full, 'sold'):.0f}기, 공격 속도 {mean(full, 'fast'):.1f}단계)")
    yield from easy(full, "options.cut.cost 나 options.eud_haste.cost 의 그 사람 수 값을 올리거나 options.sell.prices 를 낮추세요", "선택 항목을 잘 쓰면")
    if ("base", 0) not in res:
        return
    base = res["base", 0]
    if "cut" in c.options:
        for e in EVEN:
            rows = res["cut", e]
            good, bad = _better(rows, res["base", e])
            say(f"{k}명, 체력 깎기{' (피해가 퍼질 때)' if e else ''}: 안 쓰면 {rate(res['base', e]):.0%}, 위기에 쓰면 {rate(rows):.0%} (나아진 판 {good}, 나빠진 판 {bad}), "
                f"한 판에 {mean(rows, 'used'):.1f}번, 깎을 때 도리어 회복된 적 {sum(r['healed'] for r in rows) / max(1, sum(r['touched'] for r in rows)):.0%}")
            yield from help_(("cut", e), "체력 깎기를", "options.cut 의 cost 를 낮추거나 percent 를 낮추세요", 0 if e else HELP)
        spam, only = rate(res["spam", 0]), rate(res["only", 0])
        say(f"      돈이 되는 대로 쓰면 {spam:.0%}, 미네랄 복권만 긁어 깎기만 하면 {only:.0%}")
        if spam > max(rate(res["cut", 0]), rate(base)):
            yield f"{k}명일 때 체력 깎기를 돈이 되는 대로 쓰는 것({spam:.0%})이 위기에 쓰는 것({rate(res['cut', 0]):.0%})보다 낫습니다. options.cut 의 cost 를 올리거나 uses 를 줄이세요"
        if only > SPAM:
            yield f"{k}명일 때 체력 깎기만 되풀이해도 {only:.0%} 이깁니다 (기준 {SPAM:.0%} 이하). options.cut 의 uses 를 줄이세요"
    if "eud_haste" in c.options:
        rows, rush, first = res["haste", 0], rate(res["rush", 0]), rate(res["first", 0])
        good, bad = _better(rows, base)
        say(f"{k}명, 모두의 공격 속도: 안 쓰면 {rate(base):.0%}, 내 업그레이드보다 나을 때 사면 {rate(rows):.0%} (나아진 판 {good}, 나빠진 판 {bad}), 끝날 때 "
            f"{mean(rows, 'fast'):.1f}단계. 무엇보다 먼저 사면 {rush:.0%}, 미네랄 복권만 긁어 사면 {first:.0%}")
        yield from help_(("haste", 0), "모두의 공격 속도를", "options.eud_haste 의 cost 를 낮추거나 cooldown 을 줄이세요", HELP)
        if rush > max(rate(rows), rate(base)):
            yield (f"{k}명일 때 모두의 공격 속도를 무엇보다 먼저 사는 것({rush:.0%})이 때를 봐서 사는 것({rate(rows):.0%})보다 낫습니다. 고민이 없어지니 "
                   "options.eud_haste 의 cost 를 올리세요")
        if first > SPAM:
            yield f"{k}명일 때 유닛 없이 공격 속도만 사도 {first:.0%} 이깁니다 (기준 {SPAM:.0%} 이하). options.eud_haste 의 cost 를 올리세요"
    if "sell" in c.options:
        rows, dump = res["sell", 0], rate(res["dump", 0])
        good, bad = _better(rows, base)
        say(f"{k}명, 되팔기: 안 쓰면 {rate(base):.0%}, 중반부터 약한 것만 팔면 {rate(rows):.0%} (나아진 판 {good}, 나빠진 판 {bad}, 한 판에 {mean(rows, 'sold'):.0f}기), "
            f"나오는 대로 다 팔면 {dump:.0%}")
        yield from help_(("sell", 0), "되팔기를", "options.sell.prices 의 싼 유닛 값을 올리세요. 그래도 안 되면 유닛이 적게 나오는 설계라 이 항목이 안 맞습니다", HELP)
        if dump > SPAM:
            yield f"{k}명일 때 나오는 대로 다 팔아도 {dump:.0%} 이깁니다 (기준 {SPAM:.0%} 이하). options.sell.prices 를 낮추세요"
