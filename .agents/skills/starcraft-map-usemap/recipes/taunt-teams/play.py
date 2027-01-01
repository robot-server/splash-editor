"""사람을 흉내 낸 봇으로 판을 돌려 어느 편이 이기는지, 얼마나 걸리는지 잰다. 게임이 아니라 어림이다.

    python3 play.py 설계.json --walk walk.json [--games 16] [--only 5:2 1:0] [--style hide normal] [--set 칸=값 ...] [--log]

규칙은 world.py 가 맵의 트리거로 돌린다. 여기 있는 것은 손뿐이다: 무엇을 사고, 어디로 가고, 언제 쏘고 빠지는가. 봇도 가린 곳은 못 본다."""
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
from design import TIMER_UNIT, UPGRADES, Design, foot, read  # noqa: E402
import rules  # noqa: E402
from world import Ground, World, parse  # noqa: E402

FAR = 999
LONGEST = 60 * 60                      # 여기까지 안 끝나면 안 끝난 판으로 친다(실제 초)


def load_stats():
    import scmap
    raw = subprocess.run([scmap.find_cli(), "unit-stats", scmap.find_install(), "--json"], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout
    return by_name(json.loads(raw))


def by_name(raw):
    """번호 → 능력치 표를 이름 → 능력치로. 골리앗처럼 무기가 포탑(subunit1)에 달린 유닛은 포탑의 무기를 옮겨 적는다."""
    out = {}
    for v in raw.values():
        gun = raw.get(str(v["subunit1"]), {}) if v["ground_weapon"] >= 130 and v["air_weapon"] >= 130 else {}
        out[v["name"]] = {**v, **{k: x for k, x in gun.items() if k.startswith(("ground_", "air_"))}}
    return out


class Arena:
    """설계 하나로 여러 판을 돌릴 준비. walk 를 주면 실제로 만든 지형의 걷는 타일을 쓴다."""

    def __init__(self, D, stats, walk=None, text=None):
        self.D, self.stats, self.var = D, stats, rules.names(D)[0]
        self.walk = walk or {(x + i, y + j) for x, y, w, h in D.areas for i in range(w) for j in range(h)}
        self.rows = parse(text or rules.Script(D).build())
        self.places = {k: (x * 32, y * 32, (x + w) * 32, (y + h) * 32) for k, (x, y, w, h) in D.places().items()}
        kinds = D.d["barrier_kinds"]
        self.bars, tiles = [], []
        for row, kind, soft in [(row, row["kind"], True) for row in D.barriers] + [(row, 0, False) for row in D.d["den_doors"]]:
            w, h = foot(kinds[kind]["unit"])
            for x, y in D.line(row, kind):
                self.bars.append((kinds[kind]["unit"], (x - w // 2 + w / 2) * 32, (y - h // 2 + h / 2) * 32, soft))
                tiles.append({(x - w // 2 + i, y - h // 2 + j) for i in range(w) for j in range(h)})
        for k in range(len(D.portals)):              # 포탈 건물이 선 자리는 못 걷는다
            x, y, w, h = D.feet(k)
            self.walk = set(self.walk) - {(x + i, y + j) for i in range(w) for j in range(h)}
        self.ground = Ground(*D.size, self.walk, tiles)
        first = [sum(len(D.line(r, r["kind"])) for r in D.barriers[:k]) for k in range(len(D.barriers) + 1)]      # 길막 한 줄에 든 건물의 번호
        for k, p in enumerate(D.portals):
            x, y, w, h = D.places()[f"portal {k}"]
            bars = range(first[p["line"]], first[p["line"] + 1]) if "line" in p else ()
            for who in {"citizen": "C", "tagger": "T", "both": "CT"}[p["side"]]:
                self.ground.portal(who, [(x + i, y + j) for i in range(w) for j in range(h)], tuple(p["to"]), bars)
        self.spec = {**{u: s for _w, u, s, _n in D.specs()}, **{k["unit"]: k for k in kinds}, **({D.shelter["unit"]: D.shelter} if D.shelter else {})}
        self.pre, px = [], lambda t: (t[0] * 32 + 16, t[1] * 32 + 16)
        for i, at in enumerate(D.d["homes"]):
            self.pre += [(D.civilian, i + 1, px(at)[0] + 20 * n, px(at)[1] - 64) for n in range(D.people["civilian"]["start"])] + [(D.picker, i + 1, *px(D.shop_wait("citizen")))]
            if D.shelter:
                self.pre.append((D.shelter["unit"], i + 1, *px(at)))
        x, y, w, h = D.d["den"]
        for i, p in enumerate(D.seats("tagger")):
            self.pre += [(D.hero, p, *px((x + w // 2 + i * 2 - 1, y + h // 2))), (D.picker, p, *px(D.shop_wait("tagger")))]
        self.works = {w for s in rules.SIDES for w in D.works(s)}      # 부서질 수 있는 업그레이드 건물
        if D.once:                                   # 진열한 물건과 업그레이드 건물이 사라지는 것을 본다
            for side in rules.SIDES:
                a, b = D.d["shops"][side][:2]
                self.pre += [(w, p, *px((a + 2 + 4 * i, b + 2 + 4 * k))) for k, w in enumerate(D.works(side)) for i, p in enumerate(D.seats(side))]
                self.pre += [(D.show(side, g), 12, a * 32 + 48, b * 32 + 30) for g, (a, b) in zip(D.goods[side], D.shop_rows(side))]
        for r in D.loot:
            if r["how"] == "break":
                self.spec[r["unit"]] = r
            self.pre.append((r["unit"], 12, *px(r["at"])))
        for g in D.goals:
            if g["kind"] == "guard":
                self.spec[g["unit"]] = g
                self.pre.append((g["unit"], 12, *px(g["at"])))

    def world(self, here, rng, log=None):
        W = World(self.rows, self.places, self.ground, self.stats, self.spec, self.pre, here, TIMER_UNIT, rng, log, self.D.speeds(), self.D.C, self.D.picker, self.D.full)
        W.attach_barriers(self.bars, {b[0] for b in self.bars})
        for side in rules.SIDES:
            for u in self.D.d["upgrades"][side]:
                for p in self.D.seats(side):
                    W.level[p][UPGRADES[u["kind"]][0]] = u.get("start", 0)
        for u in W.units:
            if u.own < 8 and u.kind in self.works:
                u.safe = True
        for r in self.D.loot:
            if r["how"] == "break":
                for u in W.mine(12, r["unit"]):
                    u.safe = False
        for g in self.D.goals:                       # 지킬 건물은 부술 수 있는 중립이다
            if g["kind"] == "guard":
                for u in W.mine(12, g["unit"]):
                    u.safe = False
        W.pc_side = "T" if self.D.full or not any(p > self.D.C for p in here) else "C"      # 사람 여덟 판에서는 P8 이 술래다
        return W

    def middle(self, name):
        l, t, r, b = self.places[name]
        return self.ground.snap((int((l + r) / 64), int((t + b) / 64)))

    def lit(self, side):
        """처음부터 밝혀 둔 네모들(픽셀). 전부 보이면 None."""
        d, on, out = self.D.d, self.D.rules["sight"][side], []
        if "all" in on:
            return None
        if "home" in on:
            out += [[x - 8, y - 8, 17, 17] for x, y in (d["homes"] if side == "citizen" else [])] + ([d["den"]] if side == "tagger" else [])
        if "pads" in on:
            out += [p["rect"] for p in d["pads"] if p["side"] == side]
        if "traps" in on:
            out += [t["nook"] for t in self.D.traps]
        if "guard" in on:
            out += [[g["at"][0] - 9, g["at"][1] - 9, 19, 19] for g in self.D.goals if g["kind"] == "guard"]
        return [(x * 32, y * 32, (x + w) * 32, (y + h) * 32) for x, y, w, h in out]


# ------------------------------------------------------------------ 봇

class Bot:
    side = ""

    def __init__(self, arena, W, me, rng, skill, style):
        self.A, self.D, self.W, self.me, self.rng, self.skill, self.style = arena, arena.D, W, me, rng, skill, style
        self.goods = {g["id"]: (i, g) for i, g in enumerate(self.D.goods[self.side])}
        self.kinds = collections.defaultdict(list)
        for g in self.D.goods[self.side]:
            self.kinds[g["kind"]].append(g["id"])
        self.want, self.lit, self.seen = None, arena.lit(self.side), []
        self.pads = [(f"pad {i}", self.D.pad_pay(p), arena.middle(f"pad {i}")) for i, p in enumerate(self.D.pads) if p["side"] == self.side]
        self.barns = [g for g in self.D.goals if g["kind"] == "guard"]          # 지킬 건물
        self.purse = any(g["kind"] == "money" and g["side"] == "citizen" for g in self.D.goals)      # 시민이 돈을 모으면 이긴다
        self.guns = [g["unit"] for g in [*self.D.goods[self.side], *self.D.combos[self.side]] if g.get("damage") and g.get("kind", "unit") == "unit"]
        self.team = range(1, self.D.C + 1) if self.side == "citizen" else range(self.D.C + 1, 9 if self.D.full else 8)

    def steps(self, a, b, shut=None):
        """타일 a 에서 b 까지 걸음 수. 길막에 막혀 있으면 FAR."""
        g = self.A.ground
        return g.field(g.snap((b[0] & ~1, b[1] & ~1)), self.W.shut() if shut is None else shut, "C" if self.side == "citizen" else "T").get(g.snap(a), FAR)

    def go(self, u, tile, fight=False):
        u.goal, u.fight, u.target = self.A.ground.snap(tile), fight, None

    def foes(self, civs=False):
        """보이는 적. 밝혀 둔 곳, 우리 편 유닛 여덟 칸 안, 빌린 눈만 본다."""
        W, mine = self.W, "C" if self.side == "citizen" else "T"
        side = lambda p: "C" if p <= self.D.C else "T" if p <= 7 else W.pc_side
        units = [u for u in W.units if u.own <= 8 and side(u.own) != mine and u.kind != self.D.picker and (u.kind == self.D.civilian if civs else u.dmg and not u.inside)]
        if self.lit is None:
            return units
        eyes, ours = W.eyes.get(self.me, ()), {(int(u.x) >> 7, int(u.y) >> 7) for p in self.team for u in W.units if u.own == p}
        near = lambda u: any((int(u.x) >> 7) + a in xs for a in (-2, -1, 0, 1, 2) for xs in [rows.get((int(u.y) >> 7) + b, ()) for b in (-2, -1, 0, 1, 2)])
        rows = collections.defaultdict(set)
        for x, y in ours:
            rows[y].add(x)
        return [u for u in units if u.own in eyes or any(l <= u.x < r and t <= u.y < b for l, t, r, b in self.lit) or near(u)]

    def buy(self, name):
        i, g = self.goods[name]
        if self.gone(name):
            return True                              # 영영 막혔거나 다 팔렸다. 다른 것을 산다
        if self.W.ore[self.me] < g["price"] + g.get("rise", 0) * self.W.deaths[self.me if self.D.full else 8, self.A.var.get("locks")]:
            return False
        for u in self.W.mine(self.me, self.D.picker):         # 고르는 유닛을 비콘에 올린다. 다음 바퀴에 트리거가 판다
            l, t, r, b = self.A.places[f"{self.side} {i}"]
            u.x, u.y = (l + r) / 2, (t + b) / 2
        return True

    def gone(self, name):
        """진열한 것이 사라져 못 사는 물건인가."""
        i, g = self.goods[name]
        return self.D.once and not any(self.W.inbox(u, f"{self.side} stand {i}") for u in self.W.mine(12, self.D.show(self.side, g)))

    def carry(self):
        """산 표를 물건 위로 옮긴다. 술래는 목숨, 건축가, 센 총을 없애고, 시민은 그것부터 지킨다."""
        W, D = self.W, self.D
        for g in D.goods[self.side]:
            if g["kind"] in ("lock", "guard") and "seconds" not in g and "times" not in g:
                for u in list(W.mine(self.me, g["show"])):
                    left = [(i, x) for i, x in enumerate(D.goods["citizen"]) if not W.switch[f"safe {i}"] and any(W.inbox(n, f"citizen stand {i}") for n in W.mine(12, D.show("citizen", x)))]
                    if left:
                        worth = lambda r: {"life": 900, "builder": 500 if D.shelter else 0, "unit": r[1]["price"]}.get(r[1]["kind"], 200) * self.rng.uniform(.5, 1)
                        l, t, r, b = self.A.places[f"citizen stand {max(left, key=worth)[0]}"]
                        u.x, u.y = (l + r) / 2, (t + b) / 2

    def level_up(self):
        """업그레이드 건물의 버튼. 살 것이 없으면 None, 돈이 모자라면 False."""
        W = self.W
        rows = [u for u in self.D.d["upgrades"][self.side] if (not self.D.once or W.mine(self.me, UPGRADES[u["kind"]][1])) and W.level[self.me].get(UPGRADES[u["kind"]][0], 0) < self.D.most(u)]
        if not rows or W.busy[self.me]:
            return None
        u = rows[int(W.time) // 60 % len(rows)]
        n = UPGRADES[u["kind"]][0]
        cost = u["price"] + u["step"] * W.level[self.me].get(n, 0)
        if W.ore[self.me] < cost:
            return False
        W.ore[self.me] -= cost
        W.busy[self.me] = (W.time + self.D.wait(u) * .042, n)
        return True

    def army(self):
        return [u for k in dict.fromkeys(self.guns) for u in self.W.mine(self.me, k)]

    def worth(self, g):
        """돈 값: 피해와 버티는 힘을 곱해 값으로 나눈다."""
        st, n = self.A.stats[g["unit"]], g.get("count", 1)
        way = "ground" if st["ground_weapon"] < 130 else "air"
        dps = (g["damage"] + g.get("bonus", 0) * self.W.level[self.me].get(st[way + "_dmg_upgrade"], 0)) * max(1, st[way + "_hits"]) / (st["ground_cooldown"] or 30)
        birds = self.fliers()                        # 나는 적이 보이면 공중을 때리는 유닛을 찾고, 안 보이면 공중만 때리는 유닛은 안 산다
        fit = (.1 if way == "air" else 1) if not birds else 1.8 if st["air_weapon"] < 130 else .5
        return fit * n * math.sqrt(dps * (g["hp"] + g.get("shields", 0))) * (1 + st[way + "_range"] / 160) / g["price"]

    def fliers(self):
        return any(u.fly and u.dmg for u in self.seen)

    def shop(self, pool):
        """pool: [(무게, 물건 id 나 "upgrade")]. 하나를 정해 두고 돈이 될 때까지 모은다."""
        W, rng = self.W, self.rng
        guns = [self.goods[k][1] for k in self.kinds["unit"] if self.goods[k][1].get("damage") and not self.gone(k)]
        if self.want is None:
            best = max([self.worth(g) for g in guns], default=1)
            pool = [(w, k) for w, k in pool if k == "upgrade" or not self.gone(k)] + [((self.worth(g) / best) ** 2 * 3.2, g["id"]) for g in guns if g["price"] <= 250 + W.time * 1.2]
            total = rng.random() * sum(w for w, _ in pool)
            for w, k in pool:
                total -= w
                if total <= 0:
                    self.want = k
                    break
        if self.want == "upgrade":
            if self.level_up() is not False:
                self.want = None
        elif self.want:
            g = self.goods[self.want][1]
            unit = self.D.good_unit(self.side, g)
            if g.get("limit") and len(W.mine(self.me, unit)) >= g["limit"] or self.buy(self.want):
                self.want = None

    def toys(self, weight):
        """유닛이 아닌 물건들. 봇은 좋고 나쁨을 모르고 가끔 산다."""
        return [(weight, k) for kind in ("guard", "jam", "lock", "raze", "warp", "freeze", "shield", "gamble", "spy", "custom") for k in self.kinds[kind]] + [(2.0 if self.purse else weight, k) for k in self.kinds["steal"]]


class Citizen(Bot):
    """돈줄에 시민을 걸치고, 쏘는 유닛을 모아 술래를 괴롭힌다. 술래가 오면 시민을 빼거나 은신처에 숨긴다."""
    side = "citizen"

    def act(self):
        W, D, rng = self.W, self.D, self.rng
        civs = list(W.mine(self.me, D.civilian))
        if not civs or rng.random() > self.skill:
            return
        self.carry()
        shut, foes, out = W.shut(), [f for f in self.foes() if f.dmg > 2], W.time / W.unit_time > D.release
        self.seen = foes
        near = lambda u, r: [f for f in foes if abs(f.x - u.x) < r * 32 and abs(f.y - u.y) < r * 32]
        danger = lambda tile, u: min((self.steps(tile, f.tile(), shut) for f in near(u, 16)), default=FAR) if out else FAR
        homes = [b for b in W.mine(self.me, D.shelter["unit"]) if b.done] if D.shelter else []
        used, den = set(), self.A.middle("den")
        for c in civs:
            here, d = c.tile(), danger(c.tile(), c)
            if c.inside:
                if d > 18 and not any(W.inbox(c, n) for n, _p, _m in self.pads):
                    c.inside.load.remove(c)
                    c.y, c.inside = c.y + 40, None
                else:
                    used |= {n for n, _p, _m in self.pads if W.inbox(c, n)}
                continue
            if d < 11 and not c.safe:
                shelter = [b for b in homes if (len(b.load) < 4 or not D.inside) and self.steps(here, b.tile(), shut) < d * .6]
                if shelter:
                    self.hide(c, min(shelter, key=lambda b: self.steps(here, b.tile(), shut)))
                elif self.style != "stand":
                    threat = min(near(c, 16), key=lambda f: self.steps(here, f.tile(), shut)).tile()
                    away = lambda m: min(40, self.steps(m, threat, shut)) - .6 * min(60, self.steps(here, m, shut)) - (99 if self.steps(here, m, shut) >= FAR else 0)
                    self.go(c, max([*[m for _n, _p, m in self.pads], self.A.middle("gate")], key=away))
                    save = [k for kind in ("recall", "shield", "freeze", "warp") for k in self.kinds[kind] if W.ore[self.me] >= self.goods[k][1]["price"]]
                    if d < 5 and save and self.style == "normal" and rng.random() < self.skill * .5:
                        self.buy(rng.choice(save))
                continue
            spot = next((n for n, _p, _m in self.pads if W.inbox(c, n) and n not in used), None)
            if spot and (not c.goal or rng.random() < .9):
                used.add(spot)
                c.goal = None
                b = next((b for b in homes if W.inbox(b, spot) and len(b.load) < 4), None) if D.inside else None
                if b:                                # 돈줄 옆 은신처에 넣어 두면 안전하게 번다
                    self.hide(c, b)
                continue
            if c.goal and rng.random() < .8:
                continue
            near_loot = [m for k, r in enumerate(D.loot) if r["how"] == "pick" and any(W.inbox(u, f"loot {k}") for u in W.mine(12, r["unit"])) and self.steps(here, m := self.A.middle(f"loot {k}"), shut) < 30]
            if near_loot and self.style == "normal" and rng.random() < .5:
                self.go(c, near_loot[0])
                continue
            open_ = [(n, pay, m, s) for n, pay, m in self.pads if n not in used and (s := self.steps(here, m, shut)) < FAR]
            if open_ and self.style != "gun":
                n, _pay, m, _s = max(open_, key=lambda r: r[1] * 14 - .35 * r[3] + min(45, self.steps(r[2], den, ())) * (.5 if self.skill > .6 else .1) + rng.random() * 12)
                used.add(n)
                self.go(c, m)
        self.shoot(foes, civs, out)
        if D.shelter:
            self.build(civs, homes)
        self.spend(civs, homes, foes)

    def hide(self, c, b):
        if math.hypot(b.x - c.x, b.y - c.y) >= 90:
            self.go(c, b.tile())
        elif self.D.inside:
            c.inside, c.goal = b, None
            b.load.append(c)
        else:
            c.goal = None

    def shoot(self, foes, civs, out):
        W, units = self.W, self.army()
        if not units:
            return
        hot = [f for f in foes for p in self.team for c in W.mine(p, self.D.civilian) if abs(f.x - c.x) + abs(f.y - c.y) < 13 * 32] if out else []
        raid = [f for f in foes for g in self.barns if abs(f.x - g["at"][0] * 32) + abs(f.y - g["at"][1] * 32) < 12 * 32] if out else []
        hot = raid or hot                            # 지킬 건물이 있으면 그것부터 지킨다
        post = tuple(self.barns[0]["at"]) if self.barns else civs[0].tile()
        mine, lead = sum(u.dmg * u.hits / u.cool for u in units), min(units, key=lambda u: u.born)
        prey = min(hot, key=lambda f: abs(f.x - lead.x) + abs(f.y - lead.y), default=None)
        if prey is None and foes and out:
            f = min(foes, key=lambda f: abs(f.x - lead.x) + abs(f.y - lead.y))
            if mine * 24 * 25 > sum(x.hp + x.sh for x in foes if abs(x.x - f.x) + abs(x.y - f.y) < 400) or self.style == "gun":
                prey = f
        junk = next((u for r in self.D.loot if r["how"] == "break" for u in W.mine(12, r["unit"])), None) if not out or not foes else None
        for u in units:
            if prey is None and junk and u.gnd and self.style == "normal" and (u.fly or self.steps(u.tile(), junk.tile()) < 60):
                self.go(u, junk.tile(), True)        # 할 일이 없으면 부수면 돈이 되는 것을 부순다
                u.target = junk
                continue
            if prey is None:
                if abs(u.x - post[0] * 32) + abs(u.y - post[1] * 32) > 200:
                    self.go(u, post, True)
                continue
            f = min(foes, key=lambda f: math.hypot(f.x - u.x, f.y - u.y) + (0 if f.range < 100 else 9999))
            gap = math.hypot(f.x - u.x, f.y - u.y)
            if gap < 90 and f.range < 100 and u.ready > 6 and self.rng.random() < self.skill * .7 and u.range > 100:      # 붙으면 한 대 쏘고 빠진다
                self.go(u, (int(u.x + (u.x - f.x) / max(1, gap) * 128) // 32, int(u.y + (u.y - f.y) / max(1, gap) * 128) // 32))
            else:
                self.go(u, prey.tile(), True)

    def build(self, civs, homes):
        W, D, B = self.W, self.D, self.D.shelter
        self.jobs = getattr(self, "jobs", [])
        for job in [j for j in self.jobs if W.time >= j[0]]:
            job[1].done = True
            self.jobs.remove(job)
        hands = W.mine(self.me, D.people["builder"]["unit"]) if self.kinds["builder"] else []
        if not hands or W.ore[self.me] < B["price"] or self.jobs or D.crumble is not None and W.time / W.unit_time >= D.crumble or self.style == "gun":
            return
        s = hands[0]
        for k in range(len(D.traps)):                # 술래가 구석에 있고 짓는 유닛이 가까우면 가둔다
            if any(W.inbox(h, f"nook {k}") for p in D.seats("tagger") for h in W.mine(p, D.hero)):
                m = self.A.middle(f"mouth {k}")
                gap = self.steps(s.tile(), m)
                if gap < 3:
                    return self.place(s, m)
                if gap < 22 and self.rng.random() < self.skill:
                    return self.go(s, m)
        need = [c for c in civs if not c.inside and any(W.inbox(c, n) for n, _p, _m in self.pads) and not any(abs(b.x - c.x) + abs(b.y - c.y) < 200 and len(b.load) < 4 for b in homes)]
        if need and len(homes) < 4:
            self.place(s, need[0].tile()) if math.hypot(s.x - need[0].x, s.y - need[0].y) < 130 else self.go(s, need[0].tile())

    def place(self, s, tile):
        W, B = self.W, self.D.shelter
        W.ore[self.me] -= B["price"]
        b = W.make(B["unit"], self.me, tile[0] * 32 + 16, tile[1] * 32 + 16)
        b.done, s.goal = False, None
        if s.kind == "Zerg Drone":                   # 드론은 건물이 되어 없어진다
            W.drop(s)
        self.jobs.append((W.time + B["seconds"], b))

    def spend(self, civs, homes, foes):
        W, have, pool = self.W, len(self.army()), []
        lone = self.kinds["builder"] and not W.mine(self.me, self.D.people["builder"]["unit"])
        life = self.kinds["life"]
        if self.style == "hide":                     # 은신처와 목숨만 산다
            ore, price = W.ore[self.me], lambda k: self.goods[k][1]["price"]
            if lone and ore >= price(self.kinds["builder"][0]):
                self.buy(self.kinds["builder"][0])
            elif life and len(civs) < self.goods[life[0]][1].get("limit", 6) and ore >= price(life[0]) and (homes or len(civs) < 2 or not self.D.shelter):
                self.buy(life[0])
            return
        if self.style == "up" and have >= 4 and self.level_up() is not None:
            return                                   # 넷을 갖추면 업그레이드만 올린다
        if self.purse and have >= 3:
            return                                   # 지킬 만큼 갖췄으면 모은다
        if self.style != "gun":
            pool += [(3 if have > 1 else 1.2, self.kinds["builder"][0])] if lone else []
            pool += [(2.2 if len(civs) == 1 else 1.0, life[0])] if life and len(civs) < 3 else []
        pool += [(1.5, "upgrade")] if have >= 4 else []
        self.shop(pool + (self.toys(.4) if have >= 4 and foes or not self.guns else []))


class Tagger(Bot):
    """돈줄에서 돈을 모으고, 졸개를 데리고 시민을 찾아가 잡는다. 안 보이면 돈줄을 차례로 뒤진다. 약해지면 물러나 회복한다."""
    side = "tagger"

    def act(self):
        W, D, rng = self.W, self.D, self.rng
        hero, *spare = W.mine(self.me, D.hero) or [None]
        if hero is None or rng.random() > self.skill:
            return
        body = (hero.hp + hero.sh) / (hero.max + hero.smax)
        self.spend(body)
        self.carry()
        if W.time / W.unit_time <= D.release:
            return
        shut = W.shut()
        worker = W.mine(self.me, D.people["worker"]["unit"]) if self.kinds["worker"] else []
        taken = {n for u in worker for n, _p, _m in self.pads if W.inbox(u, n)}
        for u in worker:                             # 일꾼은 돈줄에 세워 둔다
            if not u.goal and not any(W.inbox(u, n) for n, _p, _m in self.pads):
                spots = [(p - .04 * self.steps(u.tile(), m, shut), n, m) for n, p, m in self.pads if n not in taken and self.steps(u.tile(), m, shut) < FAR]
                if spots:
                    _s, n, m = max(spots)
                    taken.add(n)
                    self.go(u, m)
        # 시계로 지는 맵이면 끝이 가까울 때, 아니면 한 판이 길어졌을 때 모두 몰고 나간다
        pack, last = [*self.army(), *spare], W.timer_left <= D.limit * .3 if D.timeout else W.time > D.d["aim"]["minutes"][1] * (60 if self.style == "farm" else 40)
        self.back = body < (.35 if self.skill > .6 else .2) or getattr(self, "back", False) and body <= .55 and rng.random() > .01
        prey, self.seen = self.foes(True), [f for f in self.foes() if f.dmg > 2] if any(g["unit"] for g in D.goods["citizen"] if g["kind"] == "unit" and self.A.stats[g["unit"]]["flyer"]) else []
        gather = self.style != "rush" and len(pack) < min(4, W.time / 70) * self.skill and rng.random() < .97 and self.guns
        if not last and (self.style == "farm" or self.back or gather):
            here = hero.tile()
            spot = max(((p - .05 * self.steps(here, m, shut), m) for n, p, m in self.pads if n not in taken and self.steps(here, m, shut) < FAR), default=(0, self.A.middle("den")))[1]
            if math.hypot(spot[0] * 32 + 16 - hero.x, spot[1] * 32 + 16 - hero.y) > 80:
                self.go(hero, spot, not self.back)
            else:
                hero.goal, hero.fight = None, True
            for u in pack:
                if abs(u.x - hero.x) + abs(u.y - hero.y) > 160:
                    self.go(u, hero.tile(), True)
            return
        self.hunt(hero, pack, prey, shut)

    def hunt(self, hero, pack, prey, shut):
        W, D, rng, here = self.W, self.D, self.rng, hero.tile()
        guns = [u for u in self.foes() if u.dmg > 2]

        def cost(c):
            s = self.steps(here, c.tile(), shut)
            s = s if s < FAR else self.steps(here, c.tile(), ()) + 30          # 길막 너머. 부수는 시간을 더한다
            return s + sum(g.dmg * g.hits / g.cool for g in guns if abs(g.x - c.x) + abs(g.y - c.y) < 9 * 32) * 2.9 + (8 if c.inside or c.safe else 0)
        old = getattr(self, "aim", None)
        if prey and (old not in prey or rng.random() < .12):
            self.aim = old = min(prey, key=cost)
        elif not prey:                               # 안 보인다. 시민 돈줄을 차례로 뒤진다
            self.aim = old = None
            spots = [self.A.middle(f"pad {i}") for i, p in enumerate(D.pads) if p["side"] == "citizen"] + [self.A.middle("gate")]
            self.been = getattr(self, "been", {})
            self.been.update({m: W.time for m in spots if self.steps(here, m, shut) < 6})
            if getattr(self, "look", None) in (None, *[m for m, t in self.been.items() if t == W.time]) or rng.random() < .02:
                self.look = min(spots, key=lambda m: self.steps(here, m, shut) - .7 * min(120, W.time - self.been.get(m, 0)) + rng.random() * 30)
        # 은신처 곁이라 안 맞는 시민은 은신처부터 부순다
        barn = next((b for g in self.barns for b in W.mine(12, g["unit"])), None)
        if barn and (len(pack) >= 5 and self.skill > .3 or not prey) and rng.random() > .02:
            old = barn
        cover = next((b for b in W.mine(old.own, D.shelter["unit"]) if abs(b.x - old.x) + abs(b.y - old.y) < 200), None) if old and old.safe and D.shelter else None
        target = cover or (old.inside or old if old else None)
        goal = target.tile() if target else getattr(self, "look", self.A.middle("gate"))
        near = [g for g in guns if math.hypot(g.x - hero.x, g.y - hero.y) < 110]
        wall = None
        if self.steps(here, goal, shut) >= FAR:
            wall = min((u for u in W.bar_units.values() if u.hp > 0 and not u.safe), key=lambda u: self.steps(here, u.tile(), ()) + self.steps(u.tile(), goal, ()), default=None)
        # 빈 은신처는 때려도 낫는다. 갈 길이 먼데 제자리에 오래 있으면 잠깐 그냥 지나간다
        was, since = getattr(self, "spot", (here, W.time))
        self.spot = (here, W.time) if max(abs(here[0] - was[0]), abs(here[1] - was[1])) > 3 or target is not None and math.hypot(target.x - hero.x, target.y - hero.y) < 260 else (was, since)
        if W.time - self.spot[1] > 40:
            self.pass_by, self.spot = W.time + 12, (here, W.time)
        passing = W.time < getattr(self, "pass_by", 0)
        for u in [hero, *pack]:
            u.fight = True
            if near and u is hero and rng.random() < .5:
                u.target = min(near, key=lambda g: g.hp)
            elif wall is not None:
                u.target, u.goal = wall, None
                if math.hypot(wall.x - u.x, wall.y - u.y) > 130:
                    self.go(u, wall.tile(), True)
            elif target is not None and math.hypot(target.x - u.x, target.y - u.y) < 200:
                u.target, u.goal = target, None
            else:
                self.go(u, goal, not passing)

    def spend(self, body):
        W, heal = self.W, self.kinds["heal"]
        if self.style == "rush":
            return
        if heal and body < .45 and W.ore[self.me] >= self.goods[heal[0]][1]["price"]:
            self.buy(heal[0])
            return
        if self.style == "up" and len(self.army()) >= 3 and self.level_up() is not None:
            return
        pool = [(2.0, self.kinds["worker"][0])] if self.kinds["worker"] and len(W.mine(self.me, self.D.people["worker"]["unit"])) < 2 else []
        life = self.kinds["life"]
        pool += [(1.0, life[0])] if life and len(W.mine(self.me, self.D.hero)) < self.goods[life[0]][1].get("limit", 2) and W.time > 240 else []
        pool += [(1.3, "upgrade"), *self.toys(.3)] if W.time > 120 or not self.guns else []
        self.shop(pool + ([(2.5, heal[0])] if heal and body < .7 else []))


# ------------------------------------------------------------------ 판

ENDS = {rules.KILL: "술래를 잡음", rules.TIME: "시계", rules.CATCH: "다 잡힘", rules.GOAL_C: "시민 목표", rules.GOAL_T: "술래 목표", rules.ALONE: "한 편이 빔"}


def game(arena, cits, tags, seed, skill=(.65, .65), style=("normal", "normal"), log=None, leave=()):
    """한 판. leave: [(초, 자리)] 그때 나가는 사람."""
    D, rng = arena.D, random.Random(f"{cits}:{tags}:{seed}:{skill}:{style}")
    here = rng.sample(list(D.seats("citizen")), cits) + rng.sample(list(D.seats("tagger")), tags)
    W = arena.world(here, rng, log)
    bots = {p: (Citizen if p <= D.C else Tagger)(arena, W, p, rng, min(1, max(.1, skill[p > D.C] + rng.uniform(-.1, .1))), style[p > D.C]) for p in here}
    falls, leave, at = [], sorted(leave), 0
    def phase():                                     # 사람 여덟 판에서는 남은 사람 누구에게나 같은 값이 있다
        return W.deaths[min(W.here) if D.full else 8, arena.var["phase"]] if W.here or not D.full else rules.ALONE
    while (at := phase()) <= rules.PLAY and W.time < LONGEST:
        W.advance()
        while leave and W.time >= leave[0][0]:
            p = leave.pop(0)[1]
            W.leave(p)
            bots.pop(p, None)
        for b in bots.values():
            b.act()
        dead = sum(v for (p, k), v in W.deaths.items() if k == D.civilian)
        falls += [W.time] * (dead - len(falls))
    end = at
    won = end in (rules.KILL, rules.GOAL_C) or end == rules.TIME and D.timeout == "citizen"
    return {"end": ENDS.get(end, "안 끝남"), "citizens": won, "time": W.time, "falls": falls, "said": dict(W.said), "ore": W.ore[:9], "kills": dict(W.kills), "levels": {p: max(W.level[p].values(), default=0) for p in bots}}


_ARENA = None


def _start(design, walk, stats):
    global _ARENA
    _ARENA = Arena(Design(design), stats, walk)


def _one(job):
    return job, game(_ARENA, *job)


def measure(design, stats, jobs, walk=None, workers=2):
    """jobs: [(시민 수, 술래 수, 씨앗, (시민 실력, 술래 실력), (시민 버릇, 술래 버릇))]. 같은 조건끼리 묶어 돌려준다."""
    out = collections.defaultdict(list)
    rules.Script(Design(design)).build()             # 못 만드는 설계면 여기서 멈춘다. 일꾼이 시작하다 죽으면 풀이 끝없이 되살린다
    with multiprocessing.get_context("spawn").Pool(workers, _start, (design, walk, stats)) as pool:
        for job, r in pool.imap_unordered(_one, jobs, 2):
            out[job[0], job[1], job[3], job[4]].append(r)
    return out


def line(rows):
    n, ends = len(rows), collections.Counter(r["end"] for r in rows)
    first = statistics.median([r["falls"][0] for r in rows if r["falls"]] or [0])
    return (f"시민 승 {sum(r['citizens'] for r in rows) / n:4.0%} ({n}판)  길이 {statistics.median(r['time'] for r in rows) / 60:4.1f}분  첫 잡힘(잡힌 판만) {first / 60:4.1f}분  "
            + ", ".join(f"{k} {v}" for k, v in ends.most_common()))


def put(data, pair):
    """'people.tagger.hp=3000' 을 설계에 적는다. 목록은 번호나 id 로 고른다."""
    path, value = pair.split("=", 1)
    *way, last = path.split(".")
    for k in way:
        data = (data[int(k)] if k.isdigit() else next(g for g in data if g.get("id") == k)) if isinstance(data, list) else data[k]
    data[int(last) if isinstance(data, list) else last] = json.loads(value)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("design")
    ap.add_argument("--games", type=int, default=16)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--only", nargs="*", metavar="시민:술래", help="0 은 컴퓨터")
    ap.add_argument("--skill", nargs=2, type=float, default=(.65, .65))
    ap.add_argument("--style", nargs=2, default=("normal", "normal"), help="시민: normal hide gun stand up, 술래: normal farm rush up (up 은 업그레이드부터)")
    ap.add_argument("--set", nargs="*", default=[], metavar="칸=값", help="설계를 안 고치고 칸을 바꿔 재 본다. 예: people.tagger.hp=3000 goods.citizen.life.price=100")
    ap.add_argument("--walk", help="recipe.py --dump-walk 이 남긴 파일. 없으면 설계의 네모를 땅으로 본다")
    ap.add_argument("--log", action="store_true")
    a = ap.parse_args()
    data, stats, walk = read(a.design), load_stats(), {tuple(t) for t in read(a.walk)} if a.walk else None
    for pair in a.set:
        put(data, pair)
    D = Design(data)
    pairs = [tuple(map(int, s.split(":"))) for s in a.only] if a.only else [(D.C, D.T)] + ([] if D.full else [(D.d["aim"]["against_computer"][0], 0), (0, D.d["aim"]["against_computer"][1])])
    if a.log:
        log = []
        r = game(Arena(D, stats, walk), *pairs[0], 1, tuple(a.skill), tuple(a.style), log)
        for row in log:
            print(*row)
        return print({k: r[k] for k in ("end", "time", "falls", "ore")})
    got = measure(data, stats, [(c, t, s, tuple(a.skill), tuple(a.style)) for c, t in pairs for s in range(a.games)], walk, min(2, a.jobs))
    for c, t in pairs:
        print(f"{c}:{t}  {line(got[c, t, tuple(a.skill), tuple(a.style)])}", flush=True)


if __name__ == "__main__":
    main()
