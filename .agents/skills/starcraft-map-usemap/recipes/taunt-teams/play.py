"""사람을 흉내 낸 봇으로 판을 돌려 인원마다 어느 편이 이기는지 잰다. 게임이 아니라 어림이다.

    python3 play.py 설계.json [--games 40] [--jobs 2] [--only 5:2 1:0] [--log]

규칙은 world.py 가 맵의 트리거로 돌린다. 여기 있는 것은 손뿐이다: 무엇을 사고, 어디로 가고, 언제 쏘고 빠지는가."""
from __future__ import annotations

import argparse
import collections
import json
import math
import multiprocessing
import os
import random
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "scripts")]
from design import BARRIERS, BUNKER, CITIZENS, CIVILIAN, PICKER, TAGGERS, TIMER_UNIT, Design, read  # noqa: E402
import rules  # noqa: E402
from world import Ground, World, parse  # noqa: E402

FAR = 999


def load_stats():
    import scmap
    raw = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout
    return by_name(json.loads(raw))


def by_name(raw):
    """번호 → 능력치 표를 이름 → 능력치로. 골리앗처럼 무기가 포탑(subunit1)에 달린 유닛은 포탑의 무기를 옮겨 적는다."""
    out = {}
    for v in raw.values():
        gun = raw.get(str(v["subunit1"]), {}) if v["ground_weapon"] >= 130 else {}
        out[v["name"]] = {**v, **{k: x for k, x in gun.items() if k.startswith("ground_")}}
    return out


class Arena:
    """설계 하나로 여러 판을 돌릴 준비. walk 를 주면 실제로 만든 지형의 걷는 타일을 쓴다."""

    def __init__(self, D, stats, walk=None, text=None):
        self.D, self.stats = D, stats
        self.walk = walk or {(x + i, y + j) for x, y, w, h in D.d["ground"]["areas"] for i in range(w) for j in range(h)}
        self.rows = parse(text or rules.Script(D).build())
        self.places = {k: (x * 32, y * 32, (x + w) * 32, (y + h) * 32) for k, (x, y, w, h) in D.places().items()}
        kinds = D.d["barrier_kinds"]
        lines = [(row, row["kind"], True, k) for k, row in enumerate(D.d["barriers"])] + [(row, 0, False, None) for row in D.d["den_doors"]]
        self.bars, tiles, self.line_of = [], [], []
        for row, kind, soft, k in lines:
            w, h = BARRIERS[kinds[kind]["unit"]]
            for x, y in D.line(row, kind):
                self.bars.append((kinds[kind]["unit"], (x - w // 2 + w / 2) * 32, (y - h // 2 + h / 2) * 32, soft))
                tiles.append({(x - w // 2 + i, y - h // 2 + j) for i in range(w) for j in range(h)})
                self.line_of.append(k)
        self.ground = Ground(*D.size, self.walk, tiles)
        self.spec = {u: s for _w, u, s, _n in D.specs()}
        self.spec.update({k["unit"]: k for k in kinds})
        self.spec[BUNKER] = D.people["bunker"]
        self.spec[PICKER] = {"hp": 100}
        self.pre = []
        px = lambda t: (t[0] * 32 + 16, t[1] * 32 + 16)
        for i, at in enumerate(D.d["homes"]):
            self.pre += [(CIVILIAN, i + 1, px(at)[0] + 20 * n, px(at)[1] - 64) for n in range(D.people["civilian"]["start"])]
            self.pre.append((BUNKER, i + 1, *px(at)))
            self.pre.append((PICKER, i + 1, *px(D.shop_wait("citizen"))))
        x, y, w, h = D.d["den"]
        for i in range(TAGGERS):
            self.pre += [(D.people["tagger"]["unit"], CITIZENS + 1 + i, *px((x + w // 2 + i * 2 - 1, y + h // 2))), (PICKER, CITIZENS + 1 + i, *px(D.shop_wait("tagger")))]

    def world(self, here, rng, log=None):
        W = World(self.rows, self.places, self.ground, self.stats, self.spec, self.pre, here, TIMER_UNIT, rng, log)
        W.attach_barriers(self.bars, {b[0] for b in self.bars})
        W.pc_side = "T" if not any(p > CITIZENS for p in here) else "C"
        return W

    def middle(self, name):
        l, t, r, b = self.places[name]
        return self.ground.snap((int((l + r) / 64), int((t + b) / 64)))


# ------------------------------------------------------------------ 봇

class Bot:
    def __init__(self, arena, W, me, rng, skill, style):
        self.A, self.D, self.W, self.me, self.rng, self.skill, self.style = arena, arena.D, W, me, rng, skill, style
        self.side = "citizen" if me <= CITIZENS else "tagger"
        self.goods = {g["id"]: (i, g) for i, g in enumerate(self.D.goods[self.side])}
        self.kinds = {g["kind"]: g["id"] for g in self.D.goods[self.side]}
        self.want, self.save = None, 0
        self.pads = [(f"pad {i}", self.D.pad_pay(p), arena.middle(f"pad {i}")) for i, p in enumerate(self.D.pads) if p["side"] == self.side]

    def steps(self, a, b, shut=None):
        """타일 a 에서 b 까지 걸음 수. 길막에 막혀 있으면 FAR."""
        g = self.A.ground
        b = g.snap((b[0] & ~1, b[1] & ~1))
        return g.field(b, self.W.shut() if shut is None else shut).get(g.snap(a), FAR)

    def go(self, u, tile, fight=False):
        u.goal, u.fight, u.target = self.A.ground.snap(tile), fight, None

    def buy(self, name):
        i, g = self.goods[name]
        if self.W.ore[self.me] < g["price"]:
            return False
        for u in self.W.mine(self.me, PICKER):       # 고르는 유닛을 비콘에 올린다. 다음 바퀴에 트리거가 판다
            l, t, r, b = self.A.places[f"{self.side} {i}"]
            u.x, u.y = (l + r) / 2, (t + b) / 2
        return True

    def level_up(self):
        """업그레이드 건물의 버튼."""
        W, u = self.W, self.D.d["upgrades"][self.side]
        lv = W.level[self.me]
        cost = u["price"] + u["step"] * lv
        if lv < u["levels"] and not W.busy[self.me] and W.ore[self.me] >= cost:
            W.ore[self.me] -= cost
            W.busy[self.me] = W.time + u["seconds"]
            return True
        return False

    def army(self, kinds):
        return [u for k in kinds for u in self.W.mine(self.me, k)]

    def worth(self, g):
        """돈 값: 피해와 버티는 힘을 곱해 값으로 나눈다."""
        st, n = self.A.stats[g["unit"]], g.get("count", 1)
        dps = (g["damage"] + g.get("bonus", 0) * self.W.level[self.me]) * max(1, st["ground_hits"]) / st["ground_cooldown"]
        body = g["hp"] + g.get("shields", 0)
        reach = 1 + st["ground_range"] / 160
        return n * math.sqrt(dps * body) * reach / g["price"]


class Citizen(Bot):
    """돈줄에 시민을 걸치고, 총 쏘는 유닛을 모아 술래를 괴롭힌다. 술래가 오면 시민을 빼거나 벙커에 넣는다."""

    def act(self):
        W, D, rng = self.W, self.D, self.rng
        civs = list(W.mine(self.me, CIVILIAN))
        if not civs or rng.random() > self.skill:
            return
        shut = W.shut()
        foes = [u for u in W.units if (u.own in (6, 7) or (u.own == 8 and W.pc_side == "T")) and u.dmg and not u.safe]
        out = W.timer_left < D.release if W.timer else False
        near = lambda u, r: [f for f in foes if abs(f.x - u.x) < r * 32 and abs(f.y - u.y) < r * 32]
        danger = lambda tile, u: min((self.steps(tile, f.tile(), shut) for f in near(u, 16)), default=FAR) if out else FAR
        homes = [b for p in range(1, 6) for b in W.mine(p, BUNKER) if p == self.me and b.done]
        used = set()
        self.scared = None
        for c in civs:
            here = c.tile()
            d = danger(here, c)
            if d < 13:
                self.scared = c
            if c.inside:
                if d > 18 and not any(W.inbox(c, n) for n, _p, _m in self.pads):
                    self.leave(c)
                else:
                    used |= {n for n, _p, _m in self.pads if W.inbox(c, n)}
                continue
            if d < 11:
                shelter = [b for b in homes if len(b.load) < 4 and self.steps(here, b.tile(), shut) < d * .6]
                if shelter:
                    b = min(shelter, key=lambda b: self.steps(here, b.tile(), shut))
                    if math.hypot(b.x - c.x, b.y - c.y) < 90:
                        self.enter(c, b)
                    else:
                        self.go(c, b.tile())
                    continue
                if self.style != "stand":
                    spots = [m for _n, _p, m in self.pads] + [self.A.middle("gate")]
                    threat = min(near(c, 16), key=lambda f: self.steps(here, f.tile(), shut)).tile()
                    self.go(c, max(spots, key=lambda m: min(40, self.steps(m, threat, shut)) - .6 * min(60, self.steps(here, m, shut)) - (99 if self.steps(here, m, shut) >= FAR else 0)))
                continue
            spot = next((n for n, _p, _m in self.pads if W.inbox(c, n) and n not in used), None)
            if spot and (not c.goal or rng.random() < .9):
                used.add(spot)
                c.goal = None
                b = next((b for b in homes if W.inbox(b, spot) and len(b.load) < 4), None)
                if b:                                # 돈줄 옆 벙커에 넣어 두면 안전하게 번다
                    self.enter(c, b) if math.hypot(b.x - c.x, b.y - c.y) < 90 else self.go(c, b.tile())
                continue
            if c.goal and rng.random() < .8:
                continue
            open_ = [(n, pay, m, s) for n, pay, m in self.pads if n not in used and (s := self.steps(here, m, shut)) < FAR]
            if open_ and self.style != "gun":
                den = self.A.middle("den")
                n, _pay, m, _s = max(open_, key=lambda r: r[1] * 14 - .35 * r[3] + min(45, self.steps(r[2], den, ())) * (.5 if self.skill > .6 else .1) + rng.random() * 12)
                used.add(n)
                self.go(c, m)
        self.guns(foes, civs, out, shut)
        self.build(civs, homes)
        self.shop(civs, homes, foes)

    def enter(self, c, b):
        c.inside, c.goal = b, None
        b.load.append(c)

    def leave(self, c):
        c.inside.load.remove(c)
        c.x, c.y, c.inside = c.x, c.y + 40, None

    def guns(self, foes, civs, out, shut):
        W = self.W
        units = self.army([g["unit"] for g in self.D.goods["citizen"] if g["kind"] == "unit"])
        if not units:
            return
        # 우리 편 시민 곁으로 온 적, 없으면 힘이 될 때 술래를 찾아간다
        hot = []
        if out:
            for p in range(1, 6):
                for c in W.mine(p, CIVILIAN):
                    hot += [f for f in foes if abs(f.x - c.x) + abs(f.y - c.y) < 13 * 32]
        mine = sum(u.dmg * u.hits / u.cool for u in units)
        lead = min(units, key=lambda u: u.born)
        prey = min(hot, key=lambda f: abs(f.x - lead.x) + abs(f.y - lead.y), default=None)
        if prey is None and foes and out:
            f = min(foes, key=lambda f: abs(f.x - lead.x) + abs(f.y - lead.y))
            if mine * 24 * 25 > sum(x.hp + x.sh for x in foes if abs(x.x - f.x) + abs(x.y - f.y) < 400) or self.style == "gun":
                prey = f
        home = civs[0].tile()
        for u in units:
            if prey is None:
                if abs(u.x - civs[0].x) + abs(u.y - civs[0].y) > 200:
                    self.go(u, home, True)
                continue
            close = min((math.hypot(f.x - u.x, f.y - u.y) for f in foes if f.range < 100), default=9999)
            if close < 90 and u.ready > 6 and self.rng.random() < self.skill * .7 and u.range > 100:      # 붙으면 한 대 쏘고 빠진다
                f = min(foes, key=lambda f: math.hypot(f.x - u.x, f.y - u.y))
                dx, dy = u.x - f.x, u.y - f.y
                gap = max(1, math.hypot(dx, dy))
                self.go(u, (int(u.x + dx / gap * 128) // 32, int(u.y + dy / gap * 128) // 32))
            else:
                self.go(u, prey.tile(), True)

    def build(self, civs, homes):
        W, B = self.W, self.D.people["bunker"]
        for job in [j for j in getattr(self, "jobs", []) if W.time >= j[0]]:
            job[1].done = True
            self.jobs.remove(job)
        self.jobs = getattr(self, "jobs", [])
        if not W.mine(self.me, self.D.people["builder"]["unit"]) or W.ore[self.me] < B["price"] or self.jobs:
            return
        if W.timer_left <= self.D.crumble:
            return
        s = W.mine(self.me, self.D.people["builder"]["unit"])[0]
        if self.style != "gun":
            for k in range(len(self.D.d["traps"])):  # 술래가 구석에 있고 건축가가 가까우면 가둔다
                for p in (6, 7):
                    if any(W.inbox(h, f"nook {k}") for h in W.mine(p, self.D.people["tagger"]["unit"])):
                        m = self.A.middle(f"mouth {k}")
                        gap = self.steps(s.tile(), m)
                        if gap < 3:
                            self.place(s, m)
                            return
                        if gap < 22 and self.rng.random() < self.skill:
                            self.go(s, m)
                            return
        need = [c for c in civs if not c.inside and any(W.inbox(c, n) for n, _p, _m in self.pads) and not any(abs(b.x - c.x) + abs(b.y - c.y) < 200 and len(b.load) < 4 for b in homes)]
        if need and len(homes) < 4:
            c = need[0]
            if math.hypot(s.x - c.x, s.y - c.y) < 130:
                self.place(s, c.tile())
            else:
                self.go(s, c.tile())

    def place(self, s, tile):
        W, B = self.W, self.D.people["bunker"]
        W.ore[self.me] -= B["price"]
        b = W.make(BUNKER, self.me, tile[0] * 32 + 16, tile[1] * 32 + 16)
        b.done = False
        self.jobs.append((W.time + B["seconds"], b))
        s.goal = None

    def shop(self, civs, homes, foes):
        W, rng, ore = self.W, self.rng, self.W.ore[self.me]
        price = lambda k: self.goods[k][1]["price"]
        life, builder = self.kinds["life"], self.kinds["builder"]
        guns = [g for _i, g in self.goods.values() if g["kind"] == "unit"]
        have = self.army([g["unit"] for g in guns])
        if self.style == "hide":
            if not W.mine(self.me, self.D.people["builder"]["unit"]) and ore >= price(builder):
                self.buy(builder)
            elif len(civs) < self.goods[life][1].get("limit", 8) and ore >= price(life) and (len(homes) or len(civs) < 2):
                self.buy(life)
            return
        if self.want is None:                        # 무엇을 모을지 정한다
            pool = []
            if not W.mine(self.me, self.D.people["builder"]["unit"]) and self.style != "gun":
                pool.append((3 if len(have) > 1 else 1.2, builder))
            if len(civs) < 3 and self.style != "gun":
                pool.append((2.2 if len(civs) == 1 else 1.0, life))
            best = max(self.worth(g) for g in guns)
            pool += [((self.worth(g) / best) ** 2 * 3.5, g["id"]) for g in guns if g["price"] <= 250 + W.time * 1.2]
            if len(have) >= 4:
                pool.append((1.5, "upgrade"))
            if len(have) >= 5 and foes:
                pool += [(.35, self.kinds["guard"]), (.6, self.kinds["jam"])]
            total = rng.random() * sum(w for w, _ in pool)
            for w, k in pool:
                total -= w
                if total <= 0:
                    self.want = k
                    break
        if self.want == "upgrade":
            if self.level_up() or W.busy[self.me] or W.level[self.me] >= self.D.d["upgrades"]["citizen"]["levels"]:
                self.want = None
        elif self.want and self.buy(self.want):
            self.want = None
        lim = self.goods.get(self.want, (0, {}))[1].get("limit")
        if lim and len(W.mine(self.me, self.D.good_unit(self.side, self.goods[self.want][1]))) >= lim:       # 더는 못 사는 물건
            self.want = None


class Tagger(Bot):
    """돈줄에서 돈을 모으고, 졸개를 데리고 시민을 찾아가 잡는다. 약해지면 물러나 회복한다."""

    def act(self):
        W, D, rng = self.W, self.D, self.rng
        hero = next(iter(W.mine(self.me, D.people["tagger"]["unit"])), None)
        if hero is None or rng.random() > self.skill:
            return
        self.shop(hero)
        out = W.timer_left < D.release if W.timer else False
        shut = W.shut()
        worker = W.mine(self.me, D.people["worker"]["unit"])
        taken = {n for u in worker for n, _p, _m in self.pads if W.inbox(u, n)}
        for u in worker:                             # 일꾼은 돈줄에 세워 둔다
            if not u.goal and not any(W.inbox(u, n) for n, _p, _m in self.pads):
                spots = [(p - .04 * self.steps(u.tile(), m, shut), n, m) for n, p, m in self.pads if n not in taken and self.steps(u.tile(), m, shut) < FAR]
                if spots:
                    _s, n, m = max(spots)
                    taken.add(n)
                    self.go(u, m)
        pack = self.army([g["unit"] for g in D.goods["tagger"] if g["kind"] == "unit"])
        body = (hero.hp + hero.sh) / (hero.max + hero.smax)
        guns = [u for u in W.units if (u.own <= 5 or (u.own == 8 and W.pc_side == "C")) and u.dmg and not u.inside]
        farm = lambda: max(((p - .05 * self.steps(hero.tile(), m, shut), m) for n, p, m in self.pads if n not in taken and self.steps(hero.tile(), m, shut) < FAR), default=(0, self.A.middle("den")))[1]
        if not out:
            return
        self.back = getattr(self, "back", False)
        if body < (.35 if self.skill > .6 else .2):
            self.back = True
        elif body > .55 or (self.back and rng.random() < .01):
            self.back = False
        prey = [c for p in (1, 2, 3, 4, 5, 8) for c in W.mine(p, CIVILIAN)]
        if not prey:
            return
        last = W.timer_left <= D.crumble
        if self.style == "farm" and not last or self.back and not last or not last and (len(pack) < min(4, W.time / 70) * self.skill and rng.random() < .97 and self.style != "rush"):
            if not (self.back and self.style != "farm" and min((abs(c.x - hero.x) + abs(c.y - hero.y) for c in prey), default=9999) < 160):
                spot = farm()
                if math.hypot(spot[0] * 32 + 16 - hero.x, spot[1] * 32 + 16 - hero.y) > 80:
                    self.go(hero, spot, self.style != "rush" and not self.back)
                else:
                    hero.goal, hero.fight = None, True
                for u in pack:
                    if abs(u.x - hero.x) + abs(u.y - hero.y) > 160:
                        self.go(u, hero.tile(), True)
                return
        here = hero.tile()

        def cost(c):
            s = self.steps(here, c.tile(), shut)
            if s >= FAR:                             # 길막 너머. 부수는 시간을 더한다
                s = self.steps(here, c.tile(), ()) + 30
            fire = sum(g.dmg * g.hits / g.cool for g in guns if abs(g.x - c.x) + abs(g.y - c.y) < 9 * 32) * 24
            return s + fire * .12 + (8 if c.inside else 0)
        old = getattr(self, "aim", None)
        if old is None or old.hp <= 0 or rng.random() < .12:
            self.aim = old = min(prey, key=cost)
        target = old.inside or old
        near = [g for g in guns if math.hypot(g.x - hero.x, g.y - hero.y) < 110]
        wall = None
        if self.steps(here, target.tile(), shut) >= FAR:
            wall = min((u for k, u in W.bar_units.items() if u.hp > 0 and not u.safe), key=lambda u: self.steps(here, u.tile(), ()) + self.steps(u.tile(), target.tile(), ()), default=None)
        for u in [hero, *pack]:
            u.fight = True
            if near and u is hero and rng.random() < .5:
                u.target = min(near, key=lambda g: g.hp)
            elif wall is not None:
                u.target, u.goal = wall, None
                if math.hypot(wall.x - u.x, wall.y - u.y) > 130:
                    self.go(u, wall.tile(), True)
            elif math.hypot(target.x - u.x, target.y - u.y) < 200:
                u.target, u.goal = target, None
            else:
                self.go(u, target.tile(), True)

    def shop(self, hero):
        W, rng, D = self.W, self.rng, self.D
        ore = W.ore[self.me]
        price = lambda k: self.goods[k][1]["price"]
        if self.style == "rush":
            return
        body = (hero.hp + hero.sh) / (hero.max + hero.smax)
        heal = self.kinds["heal"]
        if body < .45 and ore >= price(heal):
            self.buy(heal)
            return
        units = [g for _i, g in self.goods.values() if g["kind"] == "unit"]
        if self.want is None:
            pool = []
            if len(W.mine(self.me, D.people["worker"]["unit"])) < 2:
                pool.append((2.0, self.kinds["worker"]))
            best = max(self.worth(g) for g in units)
            pool += [((self.worth(g) / best) ** 2 * 3, g["id"]) for g in units if g["price"] <= 250 + W.time * 1.2]
            if W.time > 120:
                pool += [(1.3, "upgrade"), *[(.25, k) for k, (_i, g) in self.goods.items() if g["kind"] == "lock"]]
            if body < .7:
                pool.append((2.5, heal))
            total = rng.random() * sum(w for w, _ in pool)
            for w, k in pool:
                total -= w
                if total <= 0:
                    self.want = k
                    break
        if self.want == "upgrade":
            if self.level_up() or W.busy[self.me] or W.level[self.me] >= D.d["upgrades"]["tagger"]["levels"]:
                self.want = None
        elif self.want and self.buy(self.want):
            self.want = None


# ------------------------------------------------------------------ 판

LEVELS = {"서투름": .3, "보통": .65, "잘함": .95}


def game(arena, cits, tags, seed, skill=(.65, .65), style=("normal", "normal"), log=None):
    rng = random.Random(f"{cits}:{tags}:{seed}:{skill}:{style}")
    here = rng.sample(range(1, 6), cits) + rng.sample((6, 7), tags)
    W = arena.world(here, rng, log)
    bots = [(Citizen if p <= CITIZENS else Tagger)(arena, W, p, rng, min(1, max(.1, skill[p > CITIZENS] + rng.uniform(-.1, .1))), style[p > CITIZENS]) for p in here]
    falls, before, first = [], len([u for u in W.units if u.kind == CIVILIAN]), None
    while W.deaths[8, rules.VAR["phase"]] <= rules.PLAY and W.time < 60 * 60:
        W.advance()
        for b in bots:
            b.act()
        dead = sum(v for (p, k), v in W.deaths.items() if k == CIVILIAN)
        if dead > len(falls):
            falls += [W.time] * (dead - len(falls))
    end = W.deaths[8, rules.VAR["phase"]]
    alive = sum(1 for p in here if p <= CITIZENS and W.mine(p, CIVILIAN))
    return {"end": {rules.KILL: "잡음", rules.TIME: "버팀", rules.CATCH: "잡힘"}.get(end, "안 끝남"), "citizens": end in (rules.KILL, rules.TIME), "time": W.time, "falls": falls,
            "alive": alive, "said": dict(W.said), "bars": sum(u.hp > 0 for u in W.bar_units.values()), "ore": W.ore[:9], "kills": dict(W.kills)}


_ARENA = None


def _start(path, walk, stats):
    global _ARENA
    _ARENA = Arena(Design(read(path)) if isinstance(path, str) else Design(path), stats, walk)


def _one(job):
    return job, game(_ARENA, *job)


def measure(design, stats, jobs, walk=None, workers=2):
    """jobs: [(시민 수, 술래 수, 씨앗, (시민 실력, 술래 실력), (시민 버릇, 술래 버릇))]. 같은 조건끼리 묶어 돌려준다."""
    with multiprocessing.get_context("spawn").Pool(workers, _start, (design, walk, stats)) as pool:
        out = collections.defaultdict(list)
        for job, r in pool.imap_unordered(_one, jobs, 2):
            out[job[0], job[1], job[3], job[4]].append(r)
    return out


def line(rows):
    n = len(rows)
    ends = collections.Counter(r["end"] for r in rows)
    first = statistics.median([r["falls"][0] for r in rows if r["falls"]] or [0])
    return (f"시민 승 {sum(r['citizens'] for r in rows) / n:4.0%}  길이 {statistics.median(r['time'] for r in rows) / 60:4.1f}분  첫 잡힘(잡힌 판만) {first / 60:4.1f}분  술래를 잡음/다 잡힘/버팀: "
            + "/".join(str(ends[k]) for k in ("잡음", "잡힘", "버팀")) + (f" 안 끝남 {ends['안 끝남']}" if ends["안 끝남"] else ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("design")
    ap.add_argument("--games", type=int, default=20)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--skill", nargs=2, type=float, default=(.65, .65))
    ap.add_argument("--style", nargs=2, default=("normal", "normal"))
    ap.add_argument("--walk", help="recipe.py --dump-walk 이 남긴 파일. 없으면 설계의 네모를 땅으로 본다")
    ap.add_argument("--log", action="store_true")
    a = ap.parse_args()
    stats = load_stats()
    walk = {tuple(t) for t in read(a.walk)} if a.walk else None
    pairs = [tuple(map(int, s.split(":"))) for s in a.only] if a.only else [(c, t) for t in (1, 2, 0) for c in (1, 2, 3, 4, 5)] + [(0, 1), (0, 2)]
    if a.log:
        log = []
        r = game(Arena(Design(read(a.design)), stats, walk), *pairs[0], 1, tuple(a.skill), tuple(a.style), log)
        for row in log:
            print(*row)
        print(r)
        return
    got = measure(a.design, stats, [(c, t, s, tuple(a.skill), tuple(a.style)) for c, t in pairs for s in range(a.games)], walk, min(2, a.jobs))
    for c, t in pairs:
        print(f"{c}:{t}  {line(got[c, t, tuple(a.skill), tuple(a.style)])}")


if __name__ == "__main__":
    main()
