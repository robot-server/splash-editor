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
import items
from design import BOX, FACTOR, FPS, CliError, add_options, load, refuse

SKILL = (.6, .85)                 # 화력에서 실제로 쓰는 몫
WASTE = (.3, 1)                   # 찍어 둔 보스가 사거리를 벗어난 동안 노는 몫. 잘하는 사람은 풀어 주고, 찍고 잊는 사람은 계속 논다
BODY = 14                         # 사거리는 몸 가장자리끼리 잰다. 두 몸의 반지름 합을 작게 잡는다
# 최소 품질의 기준. 근거는 NOTES.md 의 "난이도".
# 설계가 고른 난이도마다 (가장 나은 계열이 깨는 비율, 어느 계열이든 적어도, 계열만 맞춰 대충 하는 사람, 한 가지만 되풀이하는 사람의 한도)
BANDS = {"easy": ((.9, 1), .6, (.4, 1), 1), "normal": ((.6, 1), .25, (.03, .75), .15), "hard": ((.25, .85), .08, (0, .3), .1), "brutal": ((.03, .45), 0, (0, .15), .05)}
AIMS = {"easy": (.1, .25), "normal": (.22, .48), "hard": (.35, .65), "brutal": (.45, .85)}      # --suggest 가 처음과 끝에 쌓이게 하는 양(한도의 몇 배)
ONE, ONESIDED = ("물량만 봄", "보스만 봄"), 48      # 한쪽만 보는 사람. 12판으로는 한두 판에 판정이 뒤집혀 더 많이 돌린다
HEAVY, SLACK = .6, (1 / 3, .1)     # 노는 몫은 게임에서 재지 못한 값이다. 두 배로 잡아도 가장 나은 계열은 셋에 한 판, 어느 계열이든 열에 한 판은 깨야 한다
SPARE = .7                        # --suggest 가 기한 있는 보스에 두는 여유. 겨우 잡히는 체력에 곱한다
HELP, WAIT, DIRE, STOCK = .05, .5, .75, .5              # 물건을 때맞춰 쓰면 깨는 비율이 적어도 이만큼 는다. 잘하는 사람은 한도의 절반이 쌓일 때까지 아끼고, 4분의 3이 쌓이면 산다
USEFUL, PROBE = .05, (45, 12)      # 물건 하나를 쓰면 12초 뒤 쌓인 수가 적어도 한도의 이만큼 줄어야 한다. 라운드 45초째에 써 본다
MISS = .25                        # 기한 있는 보스 하나를 잘하는 사람이 놓치는 비율. 이보다 많으면 거절한다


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
    def near(self, reach, fly=False):
        """자리마다 닿는 길의 비율. 좋은 자리부터. 나는 유닛은 길 위에도 선다."""
        pts = self.pts[::24]
        return sorted((sum(math.dist(s, p) <= reach + BODY for p in pts) / len(pts) for s in self.seats + pts * fly), reverse=True)

    def _cover(self, role, air, count, good):
        g = self.des.gun(role, air)
        c = self.near(g["range"], bool(self.des.stats[self.des.guns[role]["unit"]]["flyer"])) if g else [0]
        c = c[:max(8, count)] if good else c
        return sum(c) / len(c)

    def _kps(self, role, foe, level):
        """늘 쏠 것이 있을 때 유닛 하나가 1초에 잡는 수."""
        f = self.des.foes[foe]
        st = self.des.stats[f["unit"]]
        g = self.des.gun(role, bool(st["flyer"]))
        if not g:
            return 0
        hit = max(.5, (g["base"] + g["bonus"] * (self.des.start + level) - f.get("armor", 0)) * FACTOR[g["type"]][st["size"] - 1])
        return FPS / g["cooldown"] / math.ceil(f["hp"] / (hit * g["hits"]))


class Player:
    """buy: 'plan' 다음 적을 보고 고름 · 'any' 아무거나 · 역할 이름 하나만.
    line: 강화 계열을 정해 둠('?' 는 아무 계열).  good: 좋은 자리에 세움.  upgrade: 강화함 · 안 함 · 'only' 유닛은 넷만 사고 강화만.
    기한 있는 보스에만 쓰는 것. eye: 살 것을 고를 때 (물량, 보스)를 보는 무게.  aim: 보스를 찍어 때리는 유닛의 몫. None 은 모자란 만큼만.  idle: 찍은 유닛이 노는 몫.
    boxes: 물건 상자. None 안 씀 · 'wise' 급할 때 쓰고 모자라면 삼 · 'now' 받는 대로 씀 · 'only' 유닛은 넷만 사고 상자만 삼."""

    def __init__(self, tab, rng, buy="plan", line=None, good=True, upgrade=True, trade=None, eye=(1, .4), aim=.5, idle=None, boxes=None):
        self.boxes = boxes
        self.eye, self.aim, self.due = eye, aim, tab.des.due()
        self.idle = WASTE[aim is not None] if idle is None else idle
        self.t, self.des, self.rng = tab, tab.des, rng
        self.buy, self.want, self.good, self.upgrade, self.fixed = buy, line, good, upgrade, trade
        if line == "?":                                        # 계열 하나는 정하지만 무엇이 좋은지는 모르는 사람
            self.want = rng.choice(self.des.buildings())
        self.ore, self.level, self.lines = self.des.rules["start_ore"], collections.Counter(), []      # 강화할 수 있는 계열과 그 단계
        self.units, self.purse, self.kills, self.done = collections.Counter(), collections.Counter(), 0, 0
        self.gifts = list(self.des.rewards().items())
        self.used = collections.Counter()
        self.taste = {r: rng.lognormvariate(0, .15) for r in self.des.guns}      # 사람마다 어림이 조금씩 다르다
        self.purse.update(self.des.rules.get("start_tickets", {}))
        for r, n in self.des.rules.get("start_units", {}).items():
            self.add(r, n)

    def toll(self, line):
        """그 계열을 한 단계 더 올리는 값."""
        up = self.des.up(line)
        return up["ore"] + up["step"] * (self.des.start + self.level[line])

    def lv(self, role):
        return self.level[self.t.line[role]]

    def power(self, foe, units, up=None):
        return sum(n * self.t.kps(r, foe, self.lv(r) + (self.t.line[r] == up)) for r, n in units.items())

    def strain(self, n, units, up=None):
        """이번과 다음 두 라운드의 적을 다 잡는 데 걸리는 시간의 어림(로그). 작을수록 좋다."""
        out, near = 0, {n, n + 1, n + 2} & set(self.due)
        crowd = self.eye[0] if near else 1                      # 보스만 보는 사람도 보스가 멀면 남들처럼 산다
        for k, weight in ((n, 1), (n + 1, .8), (n + 2, .5)):
            if 1 <= k <= len(self.des.rounds):
                r = self.des.round(k)
                out += crowd * weight * math.log(sum(c / (.02 + self.power(f, units, up)) for f, c in r["foes"].items()))
                for b in dict.fromkeys(r["bosses"]):
                    out += self.eye[1] * weight * math.log(1 / (.0005 + self.power(b, units, up)))
        return out

    def add(self, role, count):
        self.units[role] += count
        self.used[role] += 1
        if self.t.line[role] not in self.lines and len(self.lines) < self.des.rules["upgrade"]["lines"]:
            self.lines.append(self.t.line[role])

    def spend_tickets(self, n):
        rules = self.des.rules
        for i in reversed(self.des.tickets):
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
                        return d * self.taste[t["hero"]] * (1.6 if self.t.line[t["hero"]] in ([self.want] if self.want else self.lines) else 1)
                    t = max(ways, key=worth)
                self.purse[i] -= t.get("need", 1)
                lucky = self.rng.random() < .5 ** self.des.luck(t) and self.des.luck(t) > 0
                if "ore" in t:
                    self.ore += t["ore"] + t.get("bonus", 0) * lucky
                    self.used["ore"] += 1
                else:
                    self.add(t["hero"], t["count"] + t.get("bonus", 1) * lucky)

    def best(self, n, base):
        """돈 1원에 가장 크게 나아지는 것: (이득, 값, 무엇)"""
        out, up = [], self.des.rules["upgrade"]
        for r in self.des.shop:
            cost = self.des.price(r, n)
            if cost and not (not self.lines and self.want and self.t.line[r] != self.want):
                gain = base - self.strain(n, self.units + collections.Counter({r: 1}))
                out.append((gain * self.taste[r] / cost, cost, r))
        for line in self.lines if self.upgrade else ():
            if self.level[line] < up["levels"] - self.des.start:
                out.append(((base - self.strain(n, self.units, line)) / self.toll(line), self.toll(line), ("up", line)))
        return max(out, key=lambda x: (x[0], x[1], str(x[2])), default=(0, 0, None))

    def shop(self, n):
        n = max(1, n)
        while self.done < len(self.gifts) and self.kills >= self.gifts[self.done][0]:
            gold, tickets = self.gifts[self.done][1]
            self.ore += gold; self.purse.update(tickets); self.done += 1
        self.spend_tickets(n)
        for _ in range(60):
            if self.boxes == "only" and sum(self.units.values()) >= 4:
                return
            if self.buy == "plan" and self.upgrade != "only":
                gain, cost, what = self.best(n, self.strain(n, self.units))
            elif self.upgrade == "only" and sum(self.units.values()) >= 4:
                line = self.lines[0] if len(self.lines) == 1 else self.rng.choice(self.lines)
                cost, what = self.toll(line), ("up", line)
            else:
                pool = [r for r in self.des.shop if self.des.price(r, n) and (self.buy in ("any", "plan") or r == self.buy)]
                pool = [r for r in pool if self.t.line[r] == self.want] or pool if self.want else pool
                if self.want:                                   # 못 쏘는 적이 있으면 그것을 쏘는 유닛부터 산다
                    need = [a for a in (False, True) if not any(self.des.gun(r, a) for r in self.units)]
                    pool = [r for r in pool if need and self.des.gun(r, need[0])] or pool
                pool += ["up"] * bool(self.upgrade and self.lines and self.buy == "any") * max(1, len(pool))
                if not pool:
                    return
                what = self.rng.choice(pool)
                if what == "up":                                # 생각 없이 올리는 사람은 가진 계열 가운데 아무거나 올린다
                    what = "up", self.lines[0] if len(self.lines) == 1 else self.rng.choice(self.lines)
                cost = self.toll(what[1]) if isinstance(what, tuple) else self.des.price(what, n)
            if what is None or self.ore < cost:
                return
            self.ore -= cost
            if isinstance(what, tuple):
                self.level[what[1]] = min(self.level[what[1]] + 1, self.des.rules["upgrade"]["levels"] - self.des.start); self.used["up"] += 1
            else:
                self.add(what, 1)


class Game:
    """한 사람의 한 판. run(n) 을 1라운드부터 차례로 부른다."""

    def __init__(self, tab, seed, **style):
        self.tab, rng = tab, random.Random(seed)
        self.me, self.skill = Player(tab, rng, **style), rng.uniform(*SKILL)
        self.live, self.hurt, self.peaks, self.end = collections.Counter(), collections.Counter(), [], None
        self.due, self.slain = tab.des.due(), {}                 # 기한 있는 보스, 라운드 → (잡은 초, 그때까지 가장 많이 쌓인 수)
        self.air = {f: bool(tab.des.stats[d["unit"]]["flyer"]) for f, d in tab.des.foes.items()}
        self.kit = Kit(self) if tab.des.items else None
        self.me.shop(0)

    def copy(self):
        new = copy.copy(self)
        new.me = copy.copy(self.me)
        new.live, new.hurt, new.peaks, new.slain = self.live.copy(), self.hurt.copy(), self.peaks[:], dict(self.slain)
        for k in ("units", "purse", "used", "level", "lines"):
            setattr(new.me, k, getattr(self.me, k).copy())
        if self.kit:
            new.kit = copy.copy(self.kit)
            new.kit.g, new.kit.weak, new.kit.used = new, self.kit.weak.copy(), self.kit.used.copy()
        new.me.rng = random.Random(self.me.rng.random())
        return new

    def run(self, n):
        """n 라운드를 치른다. 끝났으면 self.end 에 까닭을 적는다."""
        tab, me, live, hurt, air = self.tab, self.me, self.live, self.hurt, self.air
        des, rules, last = tab.des, tab.des.rules, len(tab.des.rounds)
        r, peak, loop = des.round(n), 0, len(tab.pts)
        me.ore += r["ore"]
        rate = {f: c * len(des.mouths(n, f)) / r["gap"] for f, c in r["foes"].items()}
        bounty, stop = {b: o for b, _, o, k in des.prizes() if k <= n}, r["delay"] + r["spawn_seconds"]
        if r["boss_when"] == "start":
            live.update(r["bosses"])
        if self.kit:
            self.kit.open(n)
        mark, long = self.due.get(n), int(r["seconds"] + (rules["final_seconds"] if n == last else 0))
        for t in range(long):
            if r["delay"] <= t < stop:
                for f, c in rate.items():
                    live[f] += c * min(1, stop - t)
            if r["boss_when"] == "end" and t == math.ceil(stop):
                live.update(r["bosses"])
            if t % 12 == 0:
                if self.kit:
                    self.kit.buy()                             # 급하면 유닛보다 상자를 먼저 산다
                me.shop(n)
            both = sum(live.values())
            fly = sum(c for f, c in live.items() if air[f])
            if self.kit:
                self.kit.turn(n, t, long, mark)
                both = sum(live.values())
                fly = sum(c for f, c in live.items() if air[f])
            aim = self.focus(mark, long - t, both) if mark in live else 0
            for role, count in me.units.items():
                can = [a for a in (False, True) if des.gun(role, a)]
                pool = both if len(can) == 2 else fly if can[0] else both - fly
                if pool < .5:
                    continue
                hit = 0                                            # 보스를 찍느라 물량을 못 쏘는 몫
                if aim and air[mark] in can:
                    reach = tab.cover(role, air[mark], count, me.good)
                    hurt[mark] += count * aim * reach * self.skill * tab.kps(role, mark, me.lv(role))
                    hit = aim * (reach + (1 - reach) * me.idle)
                busy = 1 - math.exp(-tab.cover(role, can[0], count, me.good) * pool)
                splash = 1 + min(3, pool / loop * 2 * des.gun(role, can[0])["splash"])
                if self.kit and self.kit.heap[1] > 0:           # 막 모인 적은 한 발에 여럿이 맞는다
                    splash += (1 + 3 * (des.gun(role, can[0])["splash"] > 0) - splash) * min(1, self.kit.heap[0] / pool)
                for f, have in live.items():
                    if have > 0 and air[f] in can:
                        shots = count * (1 - hit) * busy * self.skill * splash * have / pool
                        hurt[f] += shots * tab.kps(role, f, me.lv(role)) if not self.kit else self.kit.hits(role, f, shots, me.lv(role))
            for f, k in list(hurt.items()):
                have = live[f]
                whole = have if have <= k or (have < 1 and k >= .5 and t >= stop) else int(k)
                live[f] -= whole
                me.kills += whole
                if f == BOX and me.boxes:
                    self.kit.have += round(whole)
                hurt[f] = max(0, k - whole)
                if live[f] <= .01:
                    del live[f], hurt[f]
                    me.ore += bounty.get(f, 0)
                    if f == mark:
                        self.slain[n] = t + 1, round(max(peak, sum(live.values())))
            total = sum(live.values())
            peak = max(peak, total)
            if total >= rules["stack_limit"]:
                self.end = "쌓임"
                break
            if n == last and t > stop and (rules["end"] == "clear" and total < .5 or rules["end"] == "boss" and not any(b in live for b in r["bosses"])):
                self.end = "승리"
                break
        else:
            self.end = "보스" if mark in live else None if n < last else "승리" if rules["end"] in ("survive", "last_one") else "남음"
        self.peaks.append(round(peak))
        return peak

    def focus(self, boss, left, stack):
        """기한 있는 보스를 찍어 때릴 유닛의 몫. 잘하는 사람은 덜 쌓였을 때 셋에 하나를 붙이고, 쌓이면 물량으로 돌리고, 시간이 모자라면 더 붙인다."""
        me, tab = self.me, self.tab
        if me.aim is not None:
            return me.aim
        fast = sum(c * tab.cover(r, self.air[boss], c, me.good) * tab.kps(r, boss, me.lv(r)) for r, c in me.units.items()) * SKILL[0]
        return min(1, max(.3 * (stack < .6 * tab.des.rules["warn_at"][0]), (1 - self.hurt[boss]) / max(1e-9, fast * left)))


class Kit:
    """선택 항목 '물건' 을 한 판에 얹는다. 적이 길에 고르게 퍼져 있다고 보고, 효과가 닿는 길의 비율만큼 듣는다."""

    def __init__(self, game):
        self.g, self.o, self.have, self.rest = game, game.tab.des.items, 0, 0
        self.weak, self.casts, self.gap, self.heap, self.heavy = collections.Counter(), 0, 0, (0, 0), 1
        self.used, des = collections.Counter(), game.tab.des
        self.force, self.trace = None, []                 # probe 가 정해진 때에 정해진 물건을 써 볼 때만 쓴다
        self.plain = {f for f, d in des.foes.items() if d["unit"] in items.common_foes(des)}
        self.share = {}
        for k in self.o["kinds"]:
            if "at" in k:
                l, t, r, b = (v * 32 for v in items.area(des, k))
                self.share[k["id"]] = 1 if k["effect"] == "gather" else sum(l <= x <= r and t <= y <= b for x, y in game.tab.pts) / len(game.tab.pts)

    def open(self, n):
        for row in self.o.get("carrier", {}).get("rounds", []):
            if row["round"] == n:
                self.g.live[BOX] += 1
                self.heavy = row["percent"] / 100

    def hits(self, role, f, shots, level):
        """이번 초에 잡는 수. 체력이 1 이 된 몫은 한 발에 하나씩 잡힌다."""
        tab, have = self.g.tab, self.g.live[f]
        full = tab.kps(role, f, level) / (self.heavy if f == BOX else 1)
        w = min(self.weak[f], have)
        if w <= 0 or not full:
            return shots * full
        gun = tab.des.gun(role, self.g.air[f])
        easy = min(w, shots * w / have * FPS / gun["cooldown"])
        self.weak[f] = w - easy
        return easy + shots * (1 - w / have) * full

    def worth(self, k):
        """지금 쓰면 앞으로 8초 동안 더 줄어들 마릿수의 어림."""
        g, des = self.g, self.g.tab.des
        live, q, total = g.live, self.share.get(k["id"], 1), sum(g.live.values())
        crowd = {f: c for f, c in live.items() if f in self.plain}
        if k["effect"] == "clear":                      # 킬이 안 올라 돈과 교환권을 놓친다. 정말 급할 때만 제값이다
            return sum(min(k["count"], q * c) for c in crowd.values()) * (1 if total >= DIRE * des.rules["stack_limit"] else .3)
        if k["effect"] == "storm":
            return self.storms(k) * self.catch() * sum(c * min(1, k["damage"] / des.foes[f]["hp"]) for f, c in crowd.items()) / max(1, total)
        gain = 0
        if k["effect"] == "gather" and self.casts > 0:       # 부른 유닛의 스톰이 남았을 때 모으면 한 번에 여럿이 든다
            more = max(0, min(40, total) * .3 - self.catch())
            gain = min(3, self.casts) * more * sum(c * min(1, self.damage / des.foes[f]["hp"]) for f, c in crowd.items()) / max(1, total)
        for f, c in crowd.items():
            for r, n in g.me.units.items():
                gun = des.gun(r, g.air[f])
                if gun:
                    full = g.tab.kps(r, f, g.me.lv(r))
                    more = FPS / gun["cooldown"] - full if k["effect"] == "weaken" else full * 3 * (gun["splash"] > 0) * .6
                    gain += n * g.skill * c / total * more * (8 * q if k["effect"] == "weaken" else 5)
        return min(gain, sum(crowd.values()) * q if k["effect"] == "weaken" else 40)

    def storms(self, k):
        return k["caster"]["count"] * (items.FULL // items.STORM_ENERGY)

    def catch(self):
        """스톰 하나에 드는 마릿수. 길 네 칸 몫이고, 빽빽한 곳을 골라 1.5배로 본다. 막 모아 둔 적이면 그 셋에 하나."""
        spread = sum(self.g.live.values()) / len(self.g.tab.pts) * 128 * 1.5
        return max(spread, self.heap[0] * .3 if self.heap[1] > 0 else 0)

    def buy(self):
        me, o, short = self.g.me, self.o, sum(self.g.live.values()) >= STOCK * self.g.tab.des.rules["stack_limit"]
        if self.force is None and "buy" in o and self.have < o["max"] and me.ore >= o["buy"]["price"]:
            if me.boxes == "only" and sum(me.units.values()) >= 4 or me.boxes == "wise" and short and not self.have:
                me.ore -= o["buy"]["price"]; self.have += 1; self.used["삼"] += 1

    def turn(self, n, t, long, mark):
        """1초. 쓸지 정하고 효과를 낸다."""
        g, me, o = self.g, self.g.me, self.o
        live, limit = g.live, g.tab.des.rules["stack_limit"]
        self.rest -= 1
        self.heap = (self.heap[0], self.heap[1] - 1)
        total = sum(live.values())
        if self.force is not None:
            self.trace.append(total)
            for k in self.force if t == PROBE[0] else ():
                self.have = 9
                self.spend(k)
            return self.cast(total)
        hot = total >= WAIT * limit or mark in live and long - t < 35 or n == len(g.tab.des.rounds) and t > g.tab.des.round(n)["delay"] + g.tab.des.round(n)["spawn_seconds"] and total > 1
        if me.boxes and self.rest <= 0 and self.have and total > 10 and (hot or me.boxes == "now"):
            ways = [k for k in o["kinds"] if k.get("need", 1) <= self.have]
            if ways:
                self.spend(max(ways, key=self.worth) if me.boxes != "now" else me.rng.choice(ways))
        self.cast(total)

    def cast(self, total):
        g, live = self.g, self.g.live
        if self.casts > 0 and total > 5:
            self.gap -= 1
            if self.gap <= 0:                          # 스톰 하나에 2초쯤 든다
                self.casts, self.gap, caught = self.casts - 1, 2, self.catch()
                for f, c in live.items():
                    g.hurt[f] += min(c, caught * c / total * min(1, self.damage / (g.tab.des.foes[f]["hp"] * (self.heavy if f == BOX else 1))))

    def spend(self, k):
        live, q = self.g.live, self.share.get(k["id"], 1)
        self.have -= k.get("need", 1); self.rest = self.o["rest"]; self.used[k["id"]] += 1
        if k["effect"] == "storm":
            self.casts, self.damage = self.storms(k), k["damage"]
        elif k["effect"] == "gather":
            self.heap = min(40, sum(live.values())), 5
        for f in [f for f in live if f in self.plain]:
            if k["effect"] == "clear":
                gone = min(k["count"], q * live[f])
                live[f] -= gone; self.weak[f] = min(self.weak[f], live[f])
                if live[f] <= .01:
                    del live[f]
                    self.g.hurt.pop(f, None)
            elif k["effect"] == "weaken":
                self.weak[f] += q * (live[f] - min(live[f], self.weak[f]))


def play(tab, seed, **style):
    """한 판을 끝까지. (깬 라운드 수, 라운드마다 가장 많이 쌓인 수, 까닭, 산 것)"""
    g, last = Game(tab, seed, **style), len(tab.des.rounds)
    for n in range(1, last + 1):
        g.run(n)
        if g.end:
            break
    return n - (g.end != "승리"), g.peaks, g.end, g.me.used, g.slain, g.kit.used if g.kit else {}


def suggest(des, low=.3, high=.6, say=print):
    """잘하는 사람이 갈수록 한도의 low → high 만큼 쌓이게 체력을 정한다. 한 라운드 안의 체력 비율은 설계대로 둔다."""
    last, limit = len(des.rounds), des.rules["stack_limit"]
    due = des.due().values()
    lines = [dict(line=b, aim=None) for b in des.buildings()]
    guess = 1
    for turn in range(2):                                      # 다음 라운드를 보고 사므로 두 번 훑는다
        tab = Table(des)
        games, done = [Game(tab, 50 + s, **st) for st in lines for s in range(2)], set()
        for n in range(1, last + 1):
            r = des.round(n)
            goal = limit * r.get("press", low + (high - low) * (n - 1) / max(1, last - 1))
            goal = min(goal, .7 * (des.total(n) + statistics.mean(sum(g.live.values()) for g in games)))      # 나오는 수보다 많이 쌓이게는 못 한다
            wave = {f: des.foes[f]["hp"] for f in r["foes"] if f not in done}      # 앞 라운드에서 정한 적은 다시 건드리지 않는다
            boss = [b for b in dict.fromkeys(r["bosses"]) if b not in done]        # 같이 나오는 보스는 체력을 같게 잡는다
            done |= {*wave, *boss}
            if not wave and not boss:
                games = [g for g in games if not g.run(n) or True]
                for g in games:
                    g.end = None
                continue

            def attempt(scale, big=None):
                for f, hp in wave.items():
                    des.foes[f]["hp"] = max(5, round(hp * scale))
                for b in boss:
                    des.foes[b]["hp"] = max(5, round(big or 1))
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
                lo = max(des.foes[f]["hp"] for f in r["foes"])
                hi = lo * 400
                for _ in range(8):
                    big = (lo * hi) ** .5
                    out = attempt(scale, big)[1]                # 못 잡으면 지는 보스는 거의 다 잡히는 데까지만 올리고 여유를 둔다
                    dead = sum(not any(b in g.live for b in boss) for g in out) / len(out)
                    lo, hi = (big, hi) if dead > (.95 if {*boss} & {*due} else .7) else (lo, big)
                big = lo * (SPARE if {*boss} & {*due} else 1)
            peak, games = attempt(scale, big)
            for g in games:                                    # 여기서는 난이도의 흐름만 본다. 진 판도 이어 간다
                g.end = None
                if sum(g.live.values()) > limit * .8:
                    g.live.clear(); g.hurt.clear()
            guess = scale if turn == 0 else 1
            if turn:
                say(f"  {n}라운드 " + ", ".join(f"{f} {des.foes[f]['hp']}" for f in [*wave, *boss]) + f"  쌓임 {peak:.0f}")
    for f in des.foes.values():                                # 끝자리를 다듬는다
        f["hp"] = float(f"{f['hp']:.2g}").__int__()
    for b in due:                                              # 기한이 있을 때의 체력은 options 에 적는다. foes 의 값은 그대로 둔다
        des.deadline["bosses"][b]["hp"] = des.foes[b]["hp"]


def styles(des):
    first = next(iter(des.heroes), None)
    out = {"계열 " + b: dict(line=b) for b in des.buildings()}
    out |= {"계열만 맞춰 대충 함": dict(buy="any", line="?"), "아무거나 삼": dict(buy="any"), "잘 고르고 아무 자리": dict(good=False)}
    out |= {f"{r} 만 삼": dict(buy=r, upgrade=False, trade=first) for r in des.shop}
    out |= {"유닛만 삼": dict(buy="any", upgrade=False), "강화만 함": dict(upgrade="only", trade="ore")}
    if des.due():                                            # 기한 있는 보스가 있을 때만. 한쪽만 보는 사람도 가장 나은 계열로 견준다
        for k, v in out.items():
            if k.startswith("계열 ") or k == "잘 고르고 아무 자리":
                v["aim"] = None
        for b in des.buildings():
            out[f"물량만 봄 ({b})"] = dict(line=b, eye=(1, 0), aim=0)
            out[f"보스만 봄 ({b})"] = dict(line=b, eye=(0, 1), aim=1)
            out[f"찍은 유닛이 오래 놂 ({b})"] = dict(line=b, aim=None, idle=HEAVY)
    if des.items:                                            # 물건을 켰을 때만. 같은 씨앗으로 안 쓴 사람과 견준다
        aim = {"aim": None} if des.due() else {}
        for how, boxes in (("안 씀", None), ("때맞춰 씀", "wise"), ("받는 대로 씀", "now")):
            for b in des.buildings():
                out[f"물건 {how} ({b})"] = dict(line=b, boxes=boxes, **aim)
        out |= {"물건만 삼": dict(buy="any", boxes="only", trade="ore"), "대충 하며 물건 씀": dict(buy="any", line="?", boxes="now")}
    return out


def measure(des, runs=12):
    """방식마다 여러 판을 돌린 (깬 비율, 결과들)."""
    tab, last, out = Table(des), len(des.rounds), {}
    for name, style in styles(des).items():
        near = des.rules["difficulty"] != "normal" and name.startswith("계열")      # 폭이 좁은 난이도는 판을 늘려야 판정이 안 흔들린다
        games = max(runs, ONESIDED) if near or name.startswith((*ONE, "찍은", "물건 ")) else runs
        rows = [play(tab, 1000 + s, **style) for s in range(games)]
        out[name] = (sum(r[0] == last for r in rows) / games, rows)
    return tab, out


def judge(des, tab, got) -> list[str]:
    """난이도가 기준 안인지 본다. 어긋나면 무엇을 고칠지까지 적는다."""
    bad, level = [], des.rules["difficulty"]
    (GOOD, MOST), LINE, PLAIN, BLIND = BANDS[level]
    lines = {k: v[0] for k, v in got.items() if k.startswith("계열 ")}
    top = max(lines.values())
    if top > MOST:
        bad.append(f"{level} 로 적었는데 잘하는 사람이 {top:.0%} 깹니다 ({MOST:.0%} 이하여야 함). 체력이나 물량을 올리거나 rules.difficulty 를 낮추세요")
    if top < GOOD:
        bad.append(f"{level} 인데 잘하는 사람도 {top:.0%} 만 깹니다 ({GOOD:.0%} 이상이어야 함). 막히는 라운드의 체력을 낮추거나 돈을 늘리세요: "
                   + where(max((v for k, v in got.items() if k in lines), key=lambda v: v[0])[1], len(des.rounds)))
    for k, v in lines.items():
        if v < LINE:
            bad.append(f"{k[3:]} 계열로 가면 {v:.0%} 만 깹니다. 이 계열 유닛의 dps 를 올리거나 약한 상대를 메울 유닛을 넣으세요: "
                       + where(got[k][1], len(des.rounds)))
    v = got["계열만 맞춰 대충 함"][0]
    if not PLAIN[0] <= v <= PLAIN[1]:
        bad.append(f"계열만 맞춰 대충 하는 사람이 {v:.0%} 깹니다 ({PLAIN[0]:.0%}~{PLAIN[1]:.0%} 여야 함). 체력이나 물량을 {'올리' if v > PLAIN[1] else '내리'}세요")
    early = statistics.median(r[0] for r in got["계열만 맞춰 대충 함"][1])
    if early < min(3, len(des.rounds) / 3) and level in ("easy", "normal"):
        bad.append(f"대충 하는 사람의 절반이 {early:.0f}라운드까지만 버팁니다. 앞쪽 라운드의 spawn_seconds 를 줄이거나 체력을 낮추세요")
    for k, (v, rows) in got.items():
        most = BLIND * (1 + k.endswith("아무거나 삼"))            # 이것저것 사는 것은 한 가지만 되풀이하는 것보다 낫다
        if k.endswith(("만 삼", "만 함", "아무거나 삼")) and v > most:
            bad.append(f"'{k}' 만 되풀이해도 {v:.0%} 깹니다 ({most:.0%} 이하여야 함). 그 방법이 안 듣는 적을 뒤쪽 라운드에 넣으세요")
        if k.startswith(ONE) and v > BLIND:
            bad.append(f"options.boss_deadline: '{k}' 이어도 {v:.0%} 깹니다 ({BLIND:.0%} 이하여야 함). "
                       + ("보스의 hp 를 올리거나 seconds 를 줄이세요" if k[0] == "물" else "보스의 hp 를 올리거나 보스 라운드의 물량을 늘리세요"))
    if des.items:
        bad += judge_items(des, tab, got, PLAIN)
    slow = {k: v[0] for k, v in got.items() if k.startswith("찍은 유닛이 오래 놂")}
    if slow and (max(slow.values()) < SLACK[0] or min(slow.values()) < SLACK[1]):
        bad.append(f"options.boss_deadline: 보스를 찍은 유닛이 {HEAVY:.0%} 놀면 잘하는 사람도 계열마다 {' / '.join(f'{v:.0%}' for v in slow.values())} 만 깹니다"
                   f" (가장 나은 계열 {SLACK[0]:.0%}, 어느 계열이든 {SLACK[1]:.0%} 이상이어야 함). 보스의 hp 를 낮추거나 seconds 를 늘리세요")
    for n, (come, slain) in fights(des, got).items():
        if come and 1 - len(slain) / come > MISS:
            bad.append(f"options.boss_deadline.bosses.{des.due()[n]}: 잘하는 사람도 {n}라운드에서 {come}판 가운데 {come - len(slain)}판을 기한이나 쌓임으로 집니다"
                       f" ({MISS:.0%} 이하여야 함). 보스의 hp 를 낮추거나 seconds 를 늘리세요")
    used = sum((r[3] for k in lines for r in got[k][1]), collections.Counter())
    idle = [r for r in [*des.guns, "ore"] if not used[r] and (r != "ore" or any("ore" in t for t in des.trade))]
    if idle:
        des.notes.append("모의에서 잘하는 사람이 한 번도 고르지 않은 것이 있습니다: " + ", ".join(idle) + ". 값이나 화력을 고치면 고를 까닭이 생깁니다")
    for role in des.guns:
        for a in (False, True):
            if des.gun(role, a) and tab.near(des.gun(role, a)["range"], bool(des.stats[des.guns[role]["unit"]]["flyer"]))[0] < .04:
                bad.append(f"{role}: 가장 좋은 자리에서도 길의 4%가 안 닿습니다. 길을 언덕에 붙이거나 사거리가 긴 유닛을 쓰세요")
                break
    return bad


def helped(got):
    """물건을 (안 쓴, 때맞춰 쓴, 받는 대로 쓴) 사람이 깬 비율. 계열을 고루 본다."""
    return [statistics.mean(v[0] for k, v in got.items() if k.startswith(f"물건 {how}")) for how in ("안 씀", "때맞춰", "받는")]


def judge_items(des, tab, got, PLAIN=BANDS["normal"][2]):
    """안 써도 깰 수 있는지와 물건만 사서는 못 이기는지는 뼈대의 기준이 함께 본다. 여기서는 쓰면 나아지는지와 물건마다 쓸모를 본다."""
    bad, here = [], "options.items"
    none, wise, _ = helped(got)
    if wise < min(none + HELP, .97):
        bad.append(f"{here}: 때맞춰 써도 {none:.0%} 에서 {wise:.0%} 가 될 뿐입니다 ({HELP:.0%}p 이상 나아져야 함). carrier.rounds 를 늘리거나 kinds 의 radius·count·damage 를 올리세요")
    if got["대충 하며 물건 씀"][0] > PLAIN[1]:
        bad.append(f"{here}: 대충 하는 사람도 물건을 쓰면 {got['대충 하며 물건 씀'][0]:.0%} 깹니다 ({PLAIN[1]:.0%} 이하여야 함). 상자를 줄이거나 rest 를 늘리세요")
    limit, less = des.rules["stack_limit"], probe(des, tab)
    for k in des.items["kinds"]:
        if less and less.get(k["id"], 0) < USEFUL * limit:
            bad.append(f"{here}.kinds.{k['id']}: 써도 {PROBE[1]}초 뒤 쌓인 수가 {less.get(k['id'], 0):.0f}마리밖에 안 줄어듭니다 (한도의 {USEFUL:.0%} 인 {USEFUL * limit:.0f}마리 이상이어야 함). "
                       + {"gather": "모으기는 스톰과 함께 두거나 탱크·러커처럼 넓게 쏘는 유닛이 많을 때 힘이 납니다", "weaken": "radius 를 늘리거나 at 을 언덕에 가까운 곳으로 옮기세요",
                          "clear": "count 나 radius 를 늘리세요", "storm": "damage 나 caster.count 를 올리세요"}[k["effect"]])
    return bad


def probe(des, tab):
    """물건마다, 써 본 판과 안 쓴 판이 PROBE 초 뒤 몇 마리 차이 나는지. 모으기는 스톰이 있으면 스톰을 부른 채로 견준다."""
    by, out = {k["effect"]: k for k in des.items["kinds"]}, collections.defaultdict(list)
    limit, (when, after) = des.rules["stack_limit"], PROBE
    for b in des.buildings():
        for s in range(3):
            g = Game(tab, 1000 + s, line=b, **({"aim": None} if des.due() else {}))
            for n in range(1, len(des.rounds)):
                if n % 2 and n > 2 and des.round(n)["seconds"] > when + after:
                    def left(*ks):
                        new = g.copy()
                        new.kit.force, new.kit.trace = ks, []
                        new.run(n)
                        return new.kit.trace[when + after] if len(new.kit.trace) > when + after else limit, new.kit.trace[min(when, len(new.kit.trace) - 1)]
                    none, stack = left()
                    if .25 * limit < stack < limit and none < limit:
                        for k in des.items["kinds"]:
                            both = [by["storm"]] if k["effect"] == "gather" and "storm" in by else []
                            out[k["id"]].append((left(*both)[0] if both else none) - left(*both, k)[0])
                g.run(n)
                if g.end:
                    break
    return {k: statistics.mean(v) for k, v in out.items()}


def fights(des, got):
    """기한 있는 보스의 라운드 → (잘하는 사람이 그 라운드에 온 판 수, 잡은 판의 (초, 가장 많이 쌓인 수))."""
    rows = [r for k, v in got.items() if k.startswith("계열 ") for r in v[1]]
    return {n: (sum(r[0] >= n - 1 for r in rows), [r[4][n] for r in rows if n in r[4]]) for n in des.due()}


def where(rows, last):
    lost = collections.Counter(r[0] + 1 for r in rows if r[0] < last)
    return ", ".join(f"{n}라운드에서 {c}판" for n, c in lost.most_common(3)) or "막히는 곳 없음"


def report(des, tab, got, out=sys.stdout):
    last, runs = len(des.rounds), len(next(iter(got.values()))[1])
    say = lambda *a, **k: print(*a, file=out, **k)
    total = sum(des.round(n)["seconds"] for n in range(1, last + 1)) + des.rules["prep_seconds"]
    say(f"{last}라운드 {total / 60:.0f}분, 한 사람 앞의 적 {sum(des.total(n) for n in range(1, last + 1))}마리, "
        f"길 한 바퀴 {len(tab.pts) / 32:.0f}칸, 설 자리 {len(tab.seats)}곳")
    say(f"\n한 사람이 끝까지 깬 비율 ({runs}판)        가운데값  라운드마다 가장 많이 쌓인 수(가운데값)")
    for name, (win, rows) in got.items():
        peak = [round(statistics.median(x[1][i] for x in rows if len(x[1]) > i)) for i in range(last) if any(len(x[1]) > i for x in rows)]
        say(f"  {name:<26} {win:5.0%}  {statistics.median(x[0] for x in rows):4.1f}  {peak}")
    for n, (come, slain) in fights(des, got).items():
        if slain:
            say(f"\n기한 있는 보스 {n}라운드: 잘하는 사람 {come}판 가운데 {len(slain)}판 잡음. {statistics.median(s for s, _ in slain):.0f}초쯤"
                f"(기한 {des.round(n)['seconds']}초), 그때까지 쌓인 수 가운데값 {statistics.median(p for _, p in slain):.0f}, 최대 {max(p for _, p in slain)}"
                f" (한도 {des.rules['stack_limit']})", end="")
    say() if des.due() else None
    if des.items:
        none, wise, now = helped(got)
        uses = sum((collections.Counter(r[5]) for k, v in got.items() if k.startswith("물건 때맞춰") for r in v[1]), collections.Counter())
        games = sum(len(v[1]) for k, v in got.items() if k.startswith("물건 때맞춰"))
        say(f"\n물건: 안 쓰면 {none:.0%}, 때맞춰 쓰면 {wise:.0%}, 받는 대로 쓰면 {now:.0%}. 한 판에 쓴 수 " + ", ".join(f"{k} {v / games:.1f}" for k, v in uses.items()))
        say("하나 썼을 때 12초 뒤 줄어든 마릿수: " + ", ".join(f"{k} {v:.0f}" for k, v in probe(des, tab).items()))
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
    ap.add_argument("--stack", metavar="처음,끝", help="잘하는 사람에게 쌓일 양(한도의 %%). 클수록 어렵다. 안 적으면 rules.difficulty 를 따르고, rounds[].press 를 적은 라운드는 그 값을 쓴다")
    add_options(ap)
    args = ap.parse_args()
    if not args.design:
        ap.error("--design 설계.json 이 필요합니다")
    try:
        des = load(args.design, args.unit, args.set, args.options)
    except CliError as e:
        sys.exit(str(e))
    if args.suggest:
        suggest(des, *([float(v) / 100 for v in args.stack.split(",")] if args.stack else AIMS[des.rules["difficulty"]]))
        with open(args.suggest, "w", encoding="utf-8") as f:
            json.dump(des.data, f, ensure_ascii=False, indent=1)
    tab, got = measure(des, args.runs)
    report(des, tab, got)
    bad = judge(des, tab, got)
    print("\n" + (refuse(bad) if bad else f"고른 난이도({des.rules['difficulty']})에 맞습니다"))
    for s in des.notes:
        print("  알림:", s)


if __name__ == "__main__":
    main()
