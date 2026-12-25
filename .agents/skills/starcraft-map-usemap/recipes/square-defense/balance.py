#!/usr/bin/env python3
"""난이도를 모의로 잰다. 게임을 돌린 값이 아니다.

    python3 balance.py --design 설계.json [--runs 24]
    python3 balance.py --design 설계.json --suggest 새설계.json     # 흐름에 맞는 적 체력을 찾아 적는다

적은 수백 마리라 한 마리씩 움직이지 않고, 1초마다 종류별 마릿수로 셈한다. 유닛마다 "몇 초에 한 발, 몇 발에
한 마리"를 구하고, 서 있는 자리에서 닿는 길의 비율로 쏠 것이 있을 확률을 곱한다. 엉뚱한 적을 겹쳐 쏘고 몸을
돌리느라 잃는 몫은 판마다 SKILL 범위에서 뽑는다. 못 넣은 것은 NOTES.md 의 "난이도" 절에 적었다.
"""
from __future__ import annotations

import argparse
import collections
import copy
import functools
import json
import math
import random
import statistics
import sys

import land
from design import FACTOR, FPS, START_LEVEL, CliError, add_options, load, refuse

SKILL = (.6, .85)                 # 화력에서 실제로 쓰는 몫
BODY = 14                         # 사거리는 몸 가장자리끼리 잰다. 두 몸의 반지름 합을 작게 잡는다
# 최소 품질의 기준. 근거는 NOTES.md 의 "난이도".
GOOD, PLAIN, BLIND, LINE = .60, (.03, .75), .15, .25


class Table:
    """설계에서 한 번만 셈해 두는 표."""

    def __init__(self, des):
        self.des = des
        self.pts = land.track(des)
        self.seats = [(x * 32, y * 32) for x, y in land.stand(des)]
        self.cover = functools.lru_cache(None)(self._cover)
        self.kps = functools.lru_cache(None)(self._kps)
        self.line = {r: des.building(r) for r in des.guns}

    @functools.lru_cache(None)
    def near(self, reach):
        """자리마다 닿는 길의 비율. 좋은 자리부터."""
        pts = self.pts[::24]
        return sorted((sum(math.dist(s, p) <= reach + BODY for p in pts) / len(pts) for s in self.seats), reverse=True)

    def _cover(self, role, air, count, good):
        g = self.des.gun(role, air)
        c = self.near(g["range"]) if g else [0]
        c = c[:max(8, count)] if good else c
        return sum(c) / len(c)

    def _kps(self, role, foe, level):
        """늘 쏠 것이 있을 때 유닛 하나가 1초에 잡는 수."""
        f = self.des.foes[foe]
        st = self.des.stats[f["unit"]]
        g = self.des.gun(role, bool(st["flyer"]))
        if not g:
            return 0
        hit = max(.5, (g["base"] + g["bonus"] * (START_LEVEL + level) - f.get("armor", 0)) * FACTOR[g["type"]][st["size"] - 1])
        return FPS / g["cooldown"] / math.ceil(f["hp"] / (hit * g["hits"]))


class Player:
    """buy: 'plan' 다음 적을 보고 고름 · 'any' 아무거나 · 역할 이름 하나만.
    line: 강화 계열을 정해 둠('?' 는 아무 계열).  good: 좋은 자리에 세움.  upgrade: 강화함 · 안 함 · 'only' 유닛은 넷만 사고 강화만."""

    def __init__(self, tab, rng, buy="plan", line=None, good=True, upgrade=True, trade=None):
        self.t, self.des, self.rng = tab, tab.des, rng
        self.buy, self.want, self.good, self.upgrade, self.fixed = buy, line, good, upgrade, trade
        if line == "?":                                        # 계열 하나는 정하지만 무엇이 좋은지는 모르는 사람
            self.want = rng.choice(self.des.buildings())
        self.ore, self.level, self.line = self.des.rules["start_ore"], 0, None
        self.units, self.purse, self.kills, self.done = collections.Counter(), collections.Counter(), 0, 0
        self.gifts = list(self.des.rewards().items())
        self.used = collections.Counter()
        self.taste = {r: rng.lognormvariate(0, .15) for r in self.des.guns}      # 사람마다 어림이 조금씩 다르다

    def lv(self, role):
        return self.level if self.t.line[role] == self.line else 0

    def power(self, foe, units, up=0):
        return sum(n * self.t.kps(r, foe, self.lv(r) + up * (self.t.line[r] == self.line)) for r, n in units.items())

    def strain(self, n, units, up=0):
        """이번과 다음 두 라운드의 적을 다 잡는 데 걸리는 시간의 어림(로그). 작을수록 좋다."""
        out = 0
        for k, weight in ((n, 1), (n + 1, .8), (n + 2, .5)):
            if 1 <= k <= len(self.des.rounds):
                r = self.des.round(k)
                out += weight * math.log(sum(c / (.02 + self.power(f, units, up)) for f, c in r["foes"].items()))
                if "boss" in r:
                    out += .4 * weight * math.log(1 / (.0005 + self.power(r["boss"], units, up)))
        return out

    def add(self, role, count):
        self.units[role] += count
        self.used[role] += 1
        if self.line is None:
            self.line = self.t.line[role]

    def spend_tickets(self, n):
        rules = self.des.rules
        for i in ("big", "small"):
            while self.purse[i]:
                ways = [t for t in self.des.trade if t["ticket"] == i and t.get("need", 1) <= self.purse[i]]
                if not ways:
                    break
                if self.fixed:                                  # 정해 둔 것 하나만 되풀이
                    t = next((t for t in ways if t.get("hero") == self.fixed or self.fixed == "ore" and "ore" in t), ways[0])
                elif self.buy != "plan":
                    t = self.rng.choice([t for t in ways if self.t.line.get(t.get("hero"), self.want) == self.want] or ways)
                else:
                    base = self.strain(n, self.units)
                    rate = self.best(n, base)[0]
                    def worth(t):
                        if "ore" in t:
                            return rate * t["ore"] / t.get("need", 1)
                        d = base - self.strain(n, self.units + collections.Counter({t["hero"]: t["count"]}))
                        return d * self.taste[t["hero"]] * (1.6 if self.t.line[t["hero"]] == (self.want or self.line) else 1)
                    t = max(ways, key=worth)
                self.purse[i] -= t.get("need", 1)
                lucky = self.rng.random() < .5 ** rules["luck_switches"]
                if "ore" in t:
                    self.ore += t["ore"] + t["bonus"] * lucky
                    self.used["ore"] += 1
                else:
                    self.add(t["hero"], t["count"] + t.get("bonus", 1) * lucky)

    def best(self, n, base):
        """돈 1원에 가장 크게 나아지는 것: (이득, 값, 무엇)"""
        out, up = [], self.des.rules["upgrade"]
        for r in self.des.shop:
            cost = self.des.price(r, n)
            if cost and not (self.line is None and self.want and self.t.line[r] != self.want):
                gain = base - self.strain(n, self.units + collections.Counter({r: 1}))
                out.append((gain * self.taste[r] / cost, cost, r))
        if self.upgrade and self.line and self.level < up["levels"] - START_LEVEL:
            out.append(((base - self.strain(n, self.units, 1)) / up["ore"], up["ore"], "up"))
        return max(out, default=(0, 0, None))

    def shop(self, n):
        n = max(1, n)
        while self.done < len(self.gifts) and self.kills >= self.gifts[self.done][0]:
            gold, tickets = self.gifts[self.done][1]
            self.ore += gold; self.purse.update(tickets); self.done += 1
        self.spend_tickets(n)
        for _ in range(60):
            if self.buy == "plan" and self.upgrade != "only":
                gain, cost, what = self.best(n, self.strain(n, self.units))
            elif self.upgrade == "only" and sum(self.units.values()) >= 4:
                cost, what = self.des.rules["upgrade"]["ore"], "up"
            else:
                pool = [r for r in self.des.shop if self.des.price(r, n) and (self.buy in ("any", "plan") or r == self.buy)]
                pool = [r for r in pool if self.t.line[r] == self.want] or pool if self.want else pool
                if self.want:                                   # 못 쏘는 적이 있으면 그것을 쏘는 유닛부터 산다
                    need = [a for a in (False, True) if not any(self.des.gun(r, a) for r in self.units)]
                    pool = [r for r in pool if need and self.des.gun(r, need[0])] or pool
                pool += ["up"] * bool(self.upgrade and self.line and self.buy == "any") * max(1, len(pool))
                if not pool:
                    return
                what = self.rng.choice(pool)
                cost = self.des.rules["upgrade"]["ore"] if what == "up" else self.des.price(what, n)
            if what is None or self.ore < cost:
                return
            self.ore -= cost
            if what == "up":
                self.level = min(self.level + 1, self.des.rules["upgrade"]["levels"] - START_LEVEL); self.used["up"] += 1
            else:
                self.add(what, 1)


class Game:
    """한 사람의 한 판. run(n) 을 1라운드부터 차례로 부른다."""

    def __init__(self, tab, seed, **style):
        self.tab, rng = tab, random.Random(seed)
        self.me, self.skill = Player(tab, rng, **style), rng.uniform(*SKILL)
        self.live, self.hurt, self.peaks, self.end = collections.Counter(), collections.Counter(), [], None
        self.air = {f: bool(tab.des.stats[d["unit"]]["flyer"]) for f, d in tab.des.foes.items()}
        self.me.shop(0)

    def copy(self):
        new = copy.copy(self)
        new.me = copy.copy(self.me)
        new.live, new.hurt, new.peaks = self.live.copy(), self.hurt.copy(), self.peaks[:]
        for k in ("units", "purse", "used"):
            setattr(new.me, k, getattr(self.me, k).copy())
        new.me.rng = random.Random(self.me.rng.random())
        return new

    def run(self, n):
        """n 라운드를 치른다. 끝났으면 self.end 에 까닭을 적는다."""
        tab, me, live, hurt, air = self.tab, self.me, self.live, self.hurt, self.air
        des, rules, last = tab.des, tab.des.rules, len(tab.des.rounds)
        r, peak, loop = des.round(n), 0, len(tab.pts)
        me.ore += r["ore"]
        rate = {f: c * len(des.land["arena"]["mouths"]) / rules["spawn_gap_seconds"] for f, c in r["foes"].items()}
        bounty = {x["boss"]: x["boss_ore"] for x in des.rounds[:n] if "boss" in x}
        if "boss" in r:
            live[r["boss"]] += 1
        for t in range(int(r["seconds"] + (rules["final_seconds"] if n == last else 0))):
            if t < r["spawn_seconds"]:
                for f, c in rate.items():
                    live[f] += c
            if t % 12 == 0:
                me.shop(n)
            both = sum(live.values())
            fly = sum(c for f, c in live.items() if air[f])
            for role, count in me.units.items():
                can = [a for a in (False, True) if des.gun(role, a)]
                pool = both if len(can) == 2 else fly if can[0] else both - fly
                if pool < .5:
                    continue
                busy = 1 - math.exp(-tab.cover(role, can[0], count, me.good) * pool)
                splash = 1 + min(3, pool / loop * 2 * des.gun(role, can[0])["splash"])
                for f, have in live.items():
                    if have > 0 and air[f] in can:
                        hurt[f] += count * busy * self.skill * splash * have / pool * tab.kps(role, f, me.lv(role))
            for f, k in list(hurt.items()):
                have = live[f]
                whole = have if have <= k or (have < 1 and k >= .5 and t >= r["spawn_seconds"]) else int(k)
                live[f] -= whole
                me.kills += whole
                hurt[f] = max(0, k - whole)
                if live[f] <= .01:
                    del live[f], hurt[f]
                    me.ore += bounty.get(f, 0)
            total = sum(live.values())
            peak = max(peak, total)
            if total >= rules["stack_limit"]:
                self.end = "쌓임"
                break
            if n == last and t >= r["spawn_seconds"] and total < .5:
                self.end = "승리"
                break
        else:
            self.end = "남음" if n == last else None
        self.peaks.append(round(peak))
        return peak


def play(tab, seed, **style):
    """한 판을 끝까지. (깬 라운드 수, 라운드마다 가장 많이 쌓인 수, 까닭, 산 것)"""
    g, last = Game(tab, seed, **style), len(tab.des.rounds)
    for n in range(1, last + 1):
        g.run(n)
        if g.end:
            break
    return n - (g.end != "승리"), g.peaks, g.end, g.me.used


def suggest(des, low=.3, high=.6, say=print):
    """잘하는 사람이 갈수록 한도의 low → high 만큼 쌓이게 체력을 정한다. 한 라운드 안의 체력 비율은 설계대로 둔다."""
    last, limit = len(des.rounds), des.rules["stack_limit"]
    lines = [dict(line=b) for b in des.buildings()]
    guess = 1
    for turn in range(2):                                      # 다음 라운드를 보고 사므로 두 번 훑는다
        tab = Table(des)
        games = [Game(tab, 50 + s, **st) for st in lines for s in range(2)]
        for n in range(1, last + 1):
            r, goal = des.round(n), limit * (low + (high - low) * (n - 1) / (last - 1))
            wave = {f: des.foes[f]["hp"] for f in r["foes"]}
            boss = r.get("boss")

            def attempt(scale, big=None):
                for f, hp in wave.items():
                    des.foes[f]["hp"] = max(5, round(hp * scale))
                if boss:
                    des.foes[boss]["hp"] = max(5, round(big or 1))
                tab.kps.cache_clear()
                out = [g.copy() for g in games]
                return statistics.mean(min(limit, g.run(n)) for g in out), out
            lo = hi = guess if turn == 0 else 1
            while attempt(hi)[0] < goal and hi < 1e6:
                lo, hi = hi, hi * 1.6
            while attempt(lo)[0] > goal and lo > 1e-4:
                lo, hi = lo / 1.6, lo
            for _ in range(5):
                mid = (lo * hi) ** .5
                lo, hi = (mid, hi) if attempt(mid)[0] < goal else (lo, mid)
            scale, big = lo, None
            if boss:                                           # 보스는 그 라운드가 끝날 때쯤 겨우 잡히게 한다
                lo = max(des.foes[f]["hp"] for f in wave)
                hi = lo * 400
                for _ in range(8):
                    big = (lo * hi) ** .5
                    out = attempt(scale, big)[1]
                    dead = sum(boss not in g.live for g in out) / len(out)
                    lo, hi = (big, hi) if dead > .7 else (lo, big)
                big = lo
            peak, games = attempt(scale, big)
            for g in games:                                    # 여기서는 난이도의 흐름만 본다. 진 판도 이어 간다
                g.end = None
                if sum(g.live.values()) > limit * .8:
                    g.live.clear(); g.hurt.clear()
            guess = scale if turn == 0 else 1
            if turn:
                say(f"  {n}라운드 " + ", ".join(f"{f} {des.foes[f]['hp']}" for f in [*wave, *([boss] if boss else [])]) + f"  쌓임 {peak:.0f}")
    for f in des.foes.values():                                # 끝자리를 다듬는다
        f["hp"] = float(f"{f['hp']:.2g}").__int__()


def styles(des):
    first = next(iter(des.heroes))
    out = {"계열 " + b: dict(line=b) for b in des.buildings()}
    out |= {"계열만 맞춰 대충 함": dict(buy="any", line="?"), "아무거나 삼": dict(buy="any"), "잘 고르고 아무 자리": dict(good=False)}
    out |= {f"{r} 만 삼": dict(buy=r, upgrade=False, trade=first) for r in des.shop}
    out |= {"유닛만 삼": dict(buy="any", upgrade=False), "강화만 함": dict(upgrade="only", trade="ore")}
    return out


def measure(des, runs=12):
    """방식마다 여러 판을 돌린 (깬 비율, 결과들)."""
    tab, last, out = Table(des), len(des.rounds), {}
    for name, style in styles(des).items():
        rows = [play(tab, 1000 + s, **style) for s in range(runs)]
        out[name] = (sum(r[0] == last for r in rows) / runs, rows)
    return tab, out


def judge(des, tab, got) -> list[str]:
    """난이도가 기준 안인지 본다. 어긋나면 무엇을 고칠지까지 적는다."""
    bad = []
    lines = {k: v[0] for k, v in got.items() if k.startswith("계열 ")}
    top = max(lines.values())
    if top < GOOD:
        bad.append(f"잘하는 사람도 {top:.0%} 만 깹니다 ({GOOD:.0%} 이상이어야 함). 막히는 라운드의 체력을 낮추거나 돈을 늘리세요: "
                   + where(max((v for k, v in got.items() if k in lines), key=lambda v: v[0])[1], len(des.rounds)))
    for k, v in lines.items():
        if v < LINE:
            bad.append(f"{k[3:]} 계열로 가면 {v:.0%} 만 깹니다. 이 계열 유닛의 dps 를 올리거나 약한 상대를 메울 유닛을 넣으세요: "
                       + where(got[k][1], len(des.rounds)))
    v = got["계열만 맞춰 대충 함"][0]
    if not PLAIN[0] <= v <= PLAIN[1]:
        bad.append(f"계열만 맞춰 대충 하는 사람이 {v:.0%} 깹니다 ({PLAIN[0]:.0%}~{PLAIN[1]:.0%} 여야 함). 체력이나 물량을 {'올리' if v > PLAIN[1] else '내리'}세요")
    early = statistics.median(r[0] for r in got["계열만 맞춰 대충 함"][1])
    if early < 3:
        bad.append(f"대충 하는 사람의 절반이 {early:.0f}라운드까지만 버팁니다. 앞쪽 라운드의 spawn_seconds 를 줄이거나 체력을 낮추세요")
    for k, (v, rows) in got.items():
        if k.endswith(("만 삼", "만 함", "아무거나 삼")) and v > BLIND:
            bad.append(f"'{k}' 만 되풀이해도 {v:.0%} 깹니다 ({BLIND:.0%} 이하여야 함). 그 방법이 안 듣는 적을 뒤쪽 라운드에 넣으세요")
    used = sum((r[3] for k in lines for r in got[k][1]), collections.Counter())
    idle = [r for r in [*des.guns, "ore"] if not used[r] and (r != "ore" or any("ore" in t for t in des.trade))]
    if idle:
        bad.append("잘하는 사람이 한 번도 고르지 않는 것이 있습니다: " + ", ".join(idle) + ". 값이나 화력을 고치거나 빼세요")
    for role in des.guns:
        for a in (False, True):
            if des.gun(role, a) and tab.near(des.gun(role, a)["range"])[0] < .04:
                bad.append(f"{role}: 가장 좋은 자리에서도 길의 4%가 안 닿습니다. 길을 언덕에 붙이거나 사거리가 긴 유닛을 쓰세요")
                break
    return bad


def where(rows, last):
    lost = collections.Counter(r[0] + 1 for r in rows if r[0] < last)
    return ", ".join(f"{n}라운드에서 {c}판" for n, c in lost.most_common(3)) or "막히는 곳 없음"


def report(des, tab, got, out=sys.stdout):
    last, runs = len(des.rounds), len(next(iter(got.values()))[1])
    say = lambda *a: print(*a, file=out)
    total = sum(des.round(n)["seconds"] for n in range(1, last + 1)) + des.rules["prep_seconds"]
    say(f"{last}라운드 {total / 60:.0f}분, 한 사람 앞의 적 {sum(des.total(n) for n in range(1, last + 1))}마리, "
        f"길 한 바퀴 {len(tab.pts) / 32:.0f}칸, 설 자리 {len(tab.seats)}곳")
    say(f"\n한 사람이 끝까지 깬 비율 ({runs}판)        가운데값  라운드마다 가장 많이 쌓인 수(가운데값)")
    for name, (win, rows) in got.items():
        peak = [round(statistics.median(x[1][i] for x in rows if len(x[1]) > i)) for i in range(last) if any(len(x[1]) > i for x in rows)]
        say(f"  {name:<26} {win:5.0%}  {statistics.median(x[0] for x in rows):4.1f}  {peak}")
    best = max((k for k in got if k.startswith("계열 ")), key=lambda k: got[k][0])
    rng, a, b = random.Random(3), got[best][1], got["계열만 맞춰 대충 함"][1]
    say("\n앉은 사람 수마다 (잘하는 사람과 대충 하는 사람이 반반일 때, 2000번 뽑기)")
    for seats in range(1, des.people + 1):
        wins = [[rng.choice(rng.choice((a, b)))[0] == last for _ in range(seats)] for _ in range(2000)]
        say(f"  {seats}명: 하나라도 깸 {sum(map(any, wins)) / 2000:4.0%}   모두 깸 {sum(map(all, wins)) / 2000:4.0%}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=24)
    ap.add_argument("--suggest", metavar="새설계.json", help="적 체력을 찾아 넣은 설계를 쓴다")
    ap.add_argument("--stack", default="30,60", metavar="처음,끝", help="잘하는 사람에게 쌓일 양(한도의 %%). 클수록 어렵다")
    add_options(ap)
    args = ap.parse_args()
    if not args.design:
        ap.error("--design 설계.json 이 필요합니다")
    try:
        des = load(args.design, args.unit, args.set)
    except CliError as e:
        sys.exit(str(e))
    if args.suggest:
        suggest(des, *(float(v) / 100 for v in args.stack.split(",")))
        with open(args.suggest, "w", encoding="utf-8") as f:
            json.dump(des.data, f, ensure_ascii=False, indent=1)
    tab, got = measure(des, args.runs)
    report(des, tab, got)
    bad = judge(des, tab, got)
    print("\n" + (refuse(bad) if bad else "난이도 기준에 맞습니다"))


if __name__ == "__main__":
    main()
