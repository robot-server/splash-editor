"""모의. 포탑은 못 옮기므로 어디에 지었는지가 그대로 남는다. 자리마다 길을 얼마나 덮는지 재서 좋은 자리와 나쁜 자리를 가른다.

솜씨(0~1)는 셋을 바꾼다: 지을 때 견주어 보는 자리의 수, 무엇을 살지 견주는 가짓수, 돈이 있을 때 쓰기까지 걸리는 시간.
사람을 재서 얻은 값이 아니라 정한 값이다. 난이도는 '절반 넘게 이기는 가장 낮은 솜씨' 로 말한다.
"""
import math
import os
import random
import statistics

import kit
import land
from design import LEVELS

STEP = .2                          # 모의의 한 걸음(초)
SKILLS = (.1, .3, .5, .7, .9)
BIN = 4                            # 겹겹이 덮인 곳을 이만큼(타일)씩 끊어 센다
SAMPLE = .8                        # 길을 이만큼(타일)씩 끊어 덮는지 본다


class Field:
    """길과 자리를 미리 셈해 둔 것. 한 설계의 모든 판이 함께 쓴다."""

    def __init__(self, d, ground):
        self.d, self.ground = d, ground
        self.roads = []
        for stops in ground.lines:
            pts = []
            for a, b in zip(stops, stops[1:]):
                n = max(1, round(math.dist(a, b) / SAMPLE))
                pts += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n)]
            self.roads.append(pts + [stops[-1]])
        self.length = [sum(math.dist(a, b) for a, b in zip(p, p[1:])) for p in self.roads]
        self.cache, self.best = {}, {}
        # 길 위에 짓는 저그 맵은 크립이 길가에서 시작한다. 가운데의 좋은 자리는 크립을 넓혀 가야 얻는다
        self.creep = {c for x, y in d.d["land"]["creep"] for c in land.creep_reach(x, y)} if d.race == "저그" else None

    def lanes_of(self, p):
        """이 자리의 사람이 지키는 길."""
        d = self.d
        return [i for i, l in enumerate(d.lanes) if d.rules["open"] != "자기 길" or l.get("seat") == p]

    def cover(self, spot, reach, least=0):
        """이 자리에서 닿는 길: {길: [(들어오는 곳, 나가는 곳)]}. 단위는 길을 따라 잰 타일."""
        key = spot, reach, least
        if key not in self.cache:
            out, (cx, cy) = {}, spot
            for i, pts in enumerate(self.roads):
                scale, runs, start = self.length[i] / max(1, len(pts) - 1), [], None
                for k, (x, y) in enumerate(pts):
                    on = least <= math.hypot(x - cx, y - cy) <= reach
                    if on and start is None:
                        start = k
                    elif not on and start is not None:
                        runs.append((start * scale, k * scale))
                        start = None
                if start is not None:
                    runs.append((start * scale, self.length[i]))
                if runs:
                    out[i] = runs
            self.cache[key] = out
        return self.cache[key]

    def good(self, key, p):
        """이 포탑의 좋은 자리가 덮는 길이. 자리의 값을 잴 때 1 로 본다."""
        if (key, p) not in self.best:
            row = self.spread(key, p)
            self.best[key, p] = max(1, statistics.mean(row[-max(1, len(row) // 5):]))
        return self.best[key, p]

    def spread(self, key, p):
        """포탑 하나의 자리마다 닿는 길이."""
        a = self.d.arms[key]
        gun = a["guns"].get("땅") or a["guns"]["하늘"]
        spots = self.ground.spots[p - 1]
        some = spots if len(spots) <= 700 else random.Random(1).sample(spots, 700)
        mine = set(self.lanes_of(p))
        return sorted(sum(b - s for i, r in self.cover((x + 1, y + 1), reach(gun, True), gun.get("least", 0)).items() if i in mine for s, b in r) for x, y in some)


def reach(gun, fixed):
    """가운데에서 재는 사거리. 게임은 몸 끝에서 재므로 두 몸의 반쪽을 더한다."""
    return gun["range"] + (.7 if fixed else .3) + .4


def hit(a, gun, side, foe, level):
    """한 번 쏠 때 이 적에게 주는 피해."""
    base = a.get("air", a["damage"]) if side == "하늘" else a["damage"]
    return max(.5, (base + a.get("plus", 0) * level - foe["armor"]) * kit.SIZE_FACTOR.get(gun["type"], (1, 1, 1))[foe["size"] - 1]) * gun["hits"]


class Game:
    """한 판. heads 명이 앉고, 솜씨는 skill. spot 을 주면 자리 고르는 솜씨만 따로 정한다. only 는 그것만 산다."""

    def __init__(self, field, heads, skill, seed=0, spot=None, only=None, idle=False, hp=1.0, crowd=None, watch=False, limit=None):
        self.f, self.d, self.heads, self.skill, self.only, self.idle, self.hp = field, field.d, heads, skill, only, idle, hp
        self.eye, self.watch, self.log = skill if spot is None else spot, watch, {}      # watch 면 지지 않고 끝까지 가며 적 종류마다 놓친 수를 적는다
        d, self.rng = self.d, random.Random(f"{seed}:{heads}:{skill}")
        self.crowd = crowd or d.crowd
        self.own = d.rules["lose"]["who"] == "저마다"
        self.people = [self.person(p) for p in range(1, heads + 1)]
        self.guns, self.foes = [], [[] for _ in d.lanes]
        self.time, self.step, self.clock, self.rest = 0.0, 0, d.rules["ready"], False
        self.queue, self.killed, self.total, self.pool, self.boss = [], 0, 0, 0, False
        by = d.rules["lose"]["by"]
        self.limit = limit or d.limit[heads - 1]
        self.life = self.limit + d.d["pay"]["start"].get("lives", 0) if by in ("닿으면", "목숨", "시간 안에") else 1
        for w in self.people:
            w["life"] = self.life
        self.hurt = 0.0
        self.full, self.peak, self.leaks, self.idle_time, self.waited = self.life, 0, 0, 0, 0
        self.stock = {j: g.get("stock", 10 ** 6) for j, g in enumerate(d.goods)}
        self.used, self.pile = set(), bool(d.stack or d.eud)      # pile 이면 같은 자리에 몇 개든 겹친다
        self.creep = set(field.creep) if field.creep is not None else None
        self.thick = [[0] * (int(n / BIN) + 1) for n in field.length]        # 길의 토막마다 몇 기가 덮고 있나
        self.speed = {}
        self.open = [i for i, l in enumerate(d.lanes) if d.together or l.get("seat", 99) <= heads]
        for w in self.people:
            self.give(w, d.d["pay"]["start"])

    def person(self, p):
        d = self.d
        return {"p": p, "ore": 0, "gas": 0, "token": 0, "worker": d.d["builder"]["start"], "free": [], "owed": 0, "next": self.rng.random() * 4, "kills": 0, "level": {u["id"]: u["start"] for u in d.d.get("upgrades", [])}, "spent": 0, "life": 0, "out": False, "dry": 0, "pylons": [tuple(x[:2]) for x in d.d["land"].get("pylons", []) if x[2] == p]}

    def give(self, w, bag):
        for k, n in (bag or {}).items():
            if k == "lives":
                if self.own:
                    w["life"] += n
                else:
                    self.life += n
            elif k in ("ore", "gas", "token", "worker"):
                w[k] += n
            else:
                for _ in range(n):
                    self.stand(w, k, None)

    # --- 사기 ---

    def choices(self, w):
        """지금 살 수 있는 것: (이름, 하는 일, 값 어림). 값은 미네랄로 어림하지 않고 아낀 만큼의 이득으로 견준다."""
        d, out = self.d, []
        money = d.shop["money"] if d.shop else None
        near = lambda kind, price: w[kind] >= price or self.skill > .2 and price <= w[kind] * 2 + 2        # 곧 살 수 있는 것도 본다. 그것이 더 나으면 모은다
        for n, t in enumerate(d.towers):
            left = w["worker"] if d.race == "저그" else min(1, w["worker"])
            grow = t.get("grow") or [{}]
            for g in grow:
                ore, gas = t["ore"] + g.get("ore", 0), t["gas"] + g.get("gas", 0)
                if left and near("ore", ore) and near("gas", gas):
                    out.append((f"tower {n} {g.get('arm', '')}", ("tower", n, g.get("arm"), ore, gas), ore + gas))
        for j, g in enumerate(d.goods):
            if self.stock[j] > 0 and near(money, g["cost"]) and g["way"] != "call" and (g["way"] != "promote" or any(x["key"] == g["promote"][0] and x["who"] is w for x in self.guns)):
                out.append((f"good {j}", ("good", j), g["cost"]))
        for n, u in enumerate(d.d.get("upgrades", [])):
            lv = w["level"].get(u["id"], 0)
            ore, gas = u["ore"] + u["more"] * lv * bool(u["ore"]), u["gas"] + u["more"] * lv * bool(u["gas"])
            if lv < u["levels"] and near("ore", ore) and near("gas", gas):
                out.append((f"up {n}", ("up", n, ore, gas), ore + gas))
        return out

    def ahead(self):
        """앞으로 두 웨이브에 올 적."""
        d = self.d
        rows = [d.foes[g["foe"]] for w in d.waves[max(0, self.step - 1):self.step + 2] for g in w["foes"]]
        return rows or [d.foes[g["foe"]] for g in d.waves[-1]["foes"]]

    def power(self, w, a, f, level=None):
        """이 쏘는 것 하나가 이 적에게 1초에 주는 피해."""
        side = "하늘" if f["flies"] else "땅"
        gun = a["guns"].get(side)
        if not gun:
            return 0
        lv = w["level"].get(gun["lab"], 0) if level is None else level
        return hit(a, gun, side, f, lv) / gun["every"] * (1.6 if gun.get("splash") else 1) * (reach(gun, a["fixed"]) / 7)

    def worth(self, w, key, level=None):
        """다가올 적에게 1초에 주는 피해. 지금 가진 것으로 잘 못 잡는 적(하늘, 방어력)에 더 무게를 둔다."""
        a = self.d.arms[key]
        rows = {f["id"]: f for f in self.ahead()}.values()
        if w.get("seen") != (self.step, len(self.guns)):       # 가진 힘은 산 것이 있을 때만 다시 센다
            w["seen"], w["have"], count = (self.step, len(self.guns)), {}, {}
            for x in self.guns:
                if x["who"] is w:
                    count[x["key"]] = count.get(x["key"], 0) + 1
            for f in rows:
                w["have"][f["id"]] = sum(n * self.power(w, self.d.arms[k], f) for k, n in count.items())
        have = [w["have"].get(f["id"], 0) / max(1, f["hp"]) for f in rows]
        base = max(have) * .25 + 1e-6
        weight = [1 / (h + base) for h in have]
        return sum(self.power(w, a, f, level) * x for f, x in zip(rows, weight)) / sum(weight)

    def bag_worth(self, w, bag, flat=False):
        d, got = self.d, 0
        tower = 0 if flat else max((self.tower_worth(w, t) for t in d.towers), default=0)
        dear = min((t["ore"] + t["gas"] for t in d.towers), default=0)
        for k, n in bag.items():
            if k == "worker":
                got += n * tower * (1 if d.race == "저그" and not dear else .3 if d.race == "저그" else .02)
            elif k == "lives":
                low = (w["life"] if self.own else self.life) / max(1, self.full)
                got += n * tower * (6 if low < .35 else 2.5 if low < .7 else .3)
            elif k in ("ore", "gas"):
                got += n / max(1, dear) * tower if dear else n * .01
            elif k == "token":
                got += n * tower * .5
            else:
                got += n * self.worth(w, k) * 1.2          # 영웅은 옮길 수 있다
        return got

    def tower_worth(self, w, t, grown=None):
        if t["way"] == "becomes":
            return self.worth(w, t["becomes"])
        if t["way"] == "grow":
            return max(self.worth(w, g["arm"]) for g in t["grow"] if grown in (None, g["arm"]))
        if t["way"] == "crew":
            return self.worth(w, t["crew"]["arm"]) * t["crew"]["n"]
        total = sum(r["weight"] for r in t["roll"])
        return sum(r["weight"] / total * (self.worth(w, r["arm"]) * r.get("n", 1) if "arm" in r else self.bag_worth(w, r["bag"], True) if "bag" in r else 0) for r in t["roll"])

    def value(self, w, what):
        d = self.d
        if what[0] == "tower":
            return self.tower_worth(w, d.towers[what[1]], what[2])
        if what[0] == "up":
            lab = d.d["upgrades"][what[1]]["id"]
            lv = w["level"].get(lab, 0)
            return sum(self.worth(w, x["key"], lv + 1) - self.worth(w, x["key"], lv) for x in self.guns if x["who"] is w and any(g["lab"] == lab for g in x["arm"]["guns"].values()))
        g = d.goods[what[1]]
        if g["way"] == "gives":
            return self.bag_worth(w, g["gives"])
        if g["way"] == "promote":
            return self.worth(w, g["promote"][1]) - self.worth(w, g["promote"][0])
        total = sum(r["weight"] for r in g["draw"])
        return sum(r["weight"] / total * self.bag_worth(w, r.get("bag") or {}) for r in g["draw"])

    def pick(self, rows):
        """weight 대로 하나."""
        n = self.rng.randrange(sum(r["weight"] for r in rows))
        for r in rows:
            n -= r["weight"]
            if n < 0:
                return r

    def buy(self, w):
        """살 것 하나를 고른다. 샀으면 True."""
        d = self.d
        options = self.choices(w)
        if self.only is not None:
            options = [o for o in options if o[0].startswith(self.only) or o[0].startswith("tower") and w["spent"] < 1]
        if not options:
            return False
        few = self.rng.sample(options, min(len(options), 1 + int(self.skill * 5)))
        rate = {}
        self.eyes = {}
        for name, what, cost in few:
            workers = 1 if what[0] == "tower" and d.race == "저그" else 0
            got = self.value(w, what)
            if what[0] == "tower":                         # 좋은 자리가 다 찼으면 포탑의 값도 떨어진다
                key = self.key_of(d.towers[what[1]], what[2])
                self.eyes[name] = self.look(w, d.towers[what[1]], key)
                got *= self.eyes[name][1] / self.f.good(key, w["p"]) if self.eyes[name][0] else 0
            elif what[0] == "good" and d.goods[what[1]]["way"] == "gives" and set(d.goods[what[1]]["gives"]) <= {"ore", "gas"}:
                kind = next(iter(d.goods[what[1]]["gives"]))
                got *= 1 / (1 + w[kind] / (4 * max(1, min(t[kind] for t in d.towers))))      # 못 쓰고 쌓인 돈이 많으면 더 안 받는다
            rate[name] = got / (cost + workers * 1.0 + .5)
        kept, chosen = set(), None
        for name, what, cost in sorted(few, key=lambda o: -rate[o[0]]):
            if rate[name] <= 0 and self.only is None:
                break
            need = {"ore": what[3], "gas": what[4]} if what[0] == "tower" else {"ore": what[2], "gas": what[3]} if what[0] == "up" else {d.shop["money"]: cost}
            need = {k: n for k, n in need.items() if n}
            if any(w[k] < n for k, n in need.items()):         # 더 나은 것을 사려고 이 돈은 모은다. 다른 돈으로 사는 것은 막지 않는다
                kept |= set(need)
            elif not kept & set(need):
                chosen = name, what, cost
                break
        if not chosen:
            return False
        name, what, _cost = chosen
        w["spent"] += 1
        if what[0] == "tower":
            return self.build(w, d.towers[what[1]], what[2], what[3], what[4], self.eyes[name][0])
        if what[0] == "up":
            u = d.d["upgrades"][what[1]]
            w["ore"] -= what[2]
            w["gas"] -= what[3]
            w["level"][u["id"]] = w["level"].get(u["id"], 0) + 1
            return True
        g = d.goods[what[1]]
        w[d.shop["money"]] -= g["cost"]
        self.stock[what[1]] -= 1
        if g["way"] == "gives":
            self.give(w, g["gives"])
        elif g["way"] == "draw":
            self.give(w, self.pick(g["draw"]).get("bag"))
        else:
            old = next(x for x in self.guns if x["key"] == g["promote"][0] and x["who"] is w)
            self.guns.remove(old)
            self.arm(w, g["promote"][1], old["spot"])
        return True

    def key_of(self, t, grown):
        d = self.d
        return grown or t.get("becomes") or (t["crew"]["arm"] if t["way"] == "crew" else next(r["arm"] for r in t["roll"] if d.arms.get(r.get("arm"), {}).get("fixed")))

    def look(self, w, t, key):
        """자리를 몇 군데 보고 가장 나은 곳을 고른다: (자리, 덮는 길이). 눈이 좋을수록 여러 곳을 본다."""
        d, spots = self.d, self.f.ground.spots[w["p"] - 1]
        looks = 1 + int(self.eye ** 1.5 * 40)
        best, spot = -1, None
        for _ in range(looks * (8 if self.creep is not None else 3) if spots else 0):
            if looks <= 0:
                break
            s = self.rng.choice(spots)
            foot = {(s[0] + a, s[1] + b) for a in (0, 1) for b in (0, 1)}
            if foot & self.used and not (self.pile and t["way"] == "becomes"):
                continue
            if self.creep is not None and not {(s[0] + a, s[1] + b) for a in (0, 1) for b in (0, 1)} <= self.creep:
                continue
            looks -= 1
            got = self.cover_worth(w, key, (s[0] + 1, s[1] + 1))
            if got > best:
                best, spot = got, s
        return spot, max(0, best)

    def build(self, w, t, grown, ore, gas, spot):
        """고른 자리에 짓는다. 다시 못 옮긴다."""
        d, key = self.d, self.key_of(t, grown)
        if spot is None:
            return False
        w["ore"] -= ore
        w["gas"] -= gas
        if d.race == "저그":
            w["worker"] -= 1
        at = (spot[0] + 1, spot[1] + 1)
        if self.creep is not None:
            self.creep.update(land.creep_reach(*at))
        if d.arms[key]["id"] == 162 and not d.eud and not any(land.powered(*p, *at) for p in w["pylons"]):      # 힘이 없으면 파일런부터
            p = d.d["builder"].get("pylon")
            if p:
                w["ore"] -= p["ore"]
                w["gas"] -= p["gas"]
                w["pylons"].append(at)
        self.used |= {(spot[0] + a, spot[1] + b) for a in (0, 1) for b in (0, 1)}
        if t["way"] == "roll":
            r = self.pick(t["roll"])
            if "arm" in r:
                for _ in range(r.get("n", 1)):
                    self.stand(w, r["arm"], at)
            else:
                self.give(w, r.get("bag"))
        elif t["way"] == "crew":
            for _ in range(t["crew"]["n"]):
                self.arm(w, key, at, 1)
        else:
            self.arm(w, key, at)
        return True

    def cover_worth(self, w, key, at):
        """여기 세우면 덮는 길이. 이미 여러 기가 덮는 토막은 덜 친다. 한곳에만 몰면 나머지 길에서 노는 탑이 생긴다."""
        a, mine, total = self.d.arms[key], set(self.f.lanes_of(w["p"])) & set(self.open), 0
        for gun in a["guns"].values():
            got = 0
            for i, runs in self.f.cover(at, reach(gun, a["fixed"]), gun.get("least", 0)).items():
                if i in mine:
                    thick = self.thick[i]
                    usual = sum(thick) / len(thick) * 2 + 1
                    for s, e in runs:
                        for k in range(int(s / BIN), int(e / BIN) + 1):
                            got += max(0, min(e, (k + 1) * BIN) - max(s, k * BIN)) / (1 + thick[min(k, len(thick) - 1)] / usual)
            total = max(total, got)
        return total

    def stand(self, w, key, at):
        """포탑은 지은 자리에, 걸어 다니는 유닛은 살펴본 자리 가운데 나은 곳에."""
        if at is None or not self.d.arms[key]["fixed"]:
            spots = self.f.ground.spots[w["p"] - 1]
            looks = [self.rng.choice(spots) for _ in range(2 + int(self.eye * 12))] if spots else [self.d.seats[w["p"] - 1]["at"]]
            at = max(((x + 1, y + 1) for x, y in looks), key=lambda s: self.cover_worth(w, key, s))
        self.arm(w, key, at)

    def arm(self, w, key, at, more=0):
        a = self.d.arms[key]
        sides = {side: (g, self.f.cover(at, reach(g, a["fixed"]) + more, g.get("least", 0))) for side, g in a["guns"].items()}
        for i, runs in max((c for _g, c in sides.values()), key=len).items():
            for s, e in runs:
                for k in range(int(s / BIN), min(int(e / BIN) + 1, len(self.thick[i]))):
                    self.thick[i][k] += 1
        self.guns.append({"key": key, "arm": a, "who": w, "spot": at, "sides": sides, "ready": self.time + 1, "aim": None})

    # --- 싸움 ---

    def spawn(self):
        d, keep = self.d, []
        for row in self.queue:
            at, lane, g, n = row
            if at > self.time:
                keep.append(row)
                continue
            f = d.foes[g["foe"]]
            for _ in range(n):
                self.foes[lane].append({"f": f, "born": self.time, "hp": f["hp"] * (self.hp[g["foe"]] if isinstance(self.hp, dict) else self.hp) * g.get("hp", 100) / 100, "key": g["foe"], "x": 0.0, "lane": lane, "on": True})
                self.total += 1
                if self.watch:
                    self.log.setdefault(g["foe"], [0, 0])[0] += 1
        self.queue = keep

    def begin(self, w):
        d = self.d
        self.step, self.rest = w, False
        for g in d.waves[w - 1]["foes"]:
            for k in range(math.ceil(g["count"] / g["batch"])):
                self.queue += [(self.time + g["after"] + k * g["gap"], i, g, d.pulse(g, self.heads, k % 4, self.crowd)) for i in self.open if i + 1 in g.get("lanes", [i + 1])]
        for p in self.people:
            self.give(p, d.d["pay"].get("wave"))
        self.clock = 0 if d.rules["next"]["by"] == "다 잡으면" else d.gap(w)
        if d.late and w == len(d.waves):
            self.clock = d.late

    def fire(self):
        if not any(self.foes):
            return
        spent = []
        for g in self.guns:
            if g["ready"] > self.time:
                continue
            shot, aim = None, g["aim"]
            if aim and aim["hp"] > 0 and aim["on"]:            # 노리던 적이 아직 닿으면 그대로 쏜다
                side = "하늘" if aim["f"]["flies"] else "땅"
                gun, cover = g["sides"][side]
                for s, e in cover.get(aim["lane"], ()):
                    if s <= aim["x"] <= e:
                        shot = side, gun, aim, aim["lane"]
                        break
            if not shot:
                for side, (gun, cover) in g["sides"].items():
                    fly = side == "하늘"
                    for lane, runs in cover.items():
                        for foe in self.foes[lane]:
                            if foe["hp"] > 0 and foe["f"]["flies"] == fly:
                                x = foe["x"]
                                for s, e in runs:
                                    if s <= x <= e:
                                        shot = side, gun, foe, lane
                                        break
                                if shot:
                                    break
                        if shot:
                            break
                    if shot:
                        break
            if not shot:
                g["ready"], g["aim"] = self.time + .4, None
                continue
            side, gun, foe, lane = shot
            g["aim"], g["ready"] = foe, self.time + gun["every"]
            lv = g["who"]["level"].get(gun["lab"], 0)
            foe["hp"] -= hit(g["arm"], gun, side, foe["f"], lv)
            foe["by"] = g["who"]
            if g["arm"].get("once"):                       # 한 번 때리면 죽는 유닛
                spent.append(g)
            if gun.get("splash"):
                near = [o for o in self.foes[lane] if o is not foe and o["hp"] > 0 and abs(o["x"] - foe["x"]) < gun["splash"] and o["f"]["flies"] == foe["f"]["flies"]][:5]
                for o in near:
                    o["hp"] -= hit(g["arm"], gun, side, o["f"], lv) * .5
                    o["by"] = g["who"]
        if spent:
            self.guns = [g for g in self.guns if not any(g is x for x in spent)]

    def stayed(self, foe):
        """이 적이 얼마나 오래 살았나. 도는 길에서는 이것이 압박이다."""
        self.log.setdefault(foe["key"] + "/산 시간", []).append(self.time - foe["born"])

    def lose_life(self, lane, n, key=None):
        self.leaks += 1
        if self.watch:
            self.log.setdefault(key, [0, 0])[1] += 1
            return
        if self.own:
            w = next((w for w in self.people if w["p"] == self.d.lanes[lane].get("seat")), None)
            if w:
                w["life"] -= n
        else:
            self.life -= n

    def bury(self):
        d, pay = self.d, self.d.d["pay"].get("kills")
        lose = d.rules["lose"]
        for lane, row in enumerate(self.foes):
            if not row:
                continue
            left, end, loop = [], self.f.length[lane], d.lanes[lane]["loop"]
            for foe in row:
                if foe["hp"] <= 0:
                    self.killed += 1
                    if self.watch:
                        self.stayed(foe)
                    by = foe.get("by") or self.people[0]
                    by["kills"] += 1
                    if pay:
                        if pay["who"] == "다 함께":
                            self.pool += 1
                            if self.pool >= pay["every"]:
                                self.pool = 0
                                for w in self.people:
                                    self.give(w, pay["gives"])
                        elif by["kills"] % pay["every"] == 0:
                            self.give(by, pay["gives"])
                    for m in d.d["pay"].get("milestones", []):
                        if by["kills"] == m["kills"]:
                            self.give(by, m["gives"])
                    if foe["f"]["boss"]:
                        for w in self.people:
                            self.give(w, foe["f"].get("gives"))
                        if d.rules["win"]["by"] == "보스" and d.foes[d.rules["win"]["foe"]] is foe["f"]:
                            self.boss = True
                    continue
                foe["x"] += foe["f"]["speed"] * STEP
                if foe["x"] >= end:
                    if loop:
                        foe["x"] -= end
                    else:
                        self.lose_life(lane, foe["f"]["costs"] if lose["by"] == "목숨" else 1, foe["key"])
                        if not lose.get("back") or self.watch:
                            foe["on"] = False
                            continue
                        foe["x"] = 0
                left.append(foe)
            self.foes[lane] = left

    def strike(self):
        """총공격 웨이브의 적이 포탑을 부순다. 길에 들어선 적이 시간의 반을 때린다고 본다."""
        here = sum(f["x"] > 8 for row in self.foes for f in row)
        self.hurt += here * .5 * STEP / self.d.rules.get("smash", 10)
        while self.hurt >= 1 and self.guns:
            self.hurt -= 1
            self.guns.pop(self.rng.randrange(len(self.guns)))

    def alive(self):
        return sum(map(len, self.foes))

    def play(self):
        """이겼으면 True. 끝나지 않으면 진 것으로 본다."""
        d, r = self.d, self.d.rules
        lose, win, last, again = r["lose"]["by"], r["win"], len(d.waves), d.repeats()
        time = d.d["pay"].get("time")
        top = 3600 if not again else 5400
        if self.watch:                                     # 적 종류마다 재는 판은 웨이브가 다 나온 뒤 오래 끌지 않는다
            walk = max(self.f.length) / min(f["speed"] for f in d.foes.values()) + 40
            top = min(top, r["ready"] + sum(d.gap(w) or walk for w in range(1, last + 1)) * 1.5 + (d.late or 120))
        tick = 0
        while self.time < top:
            self.time += STEP
            tick += STEP
            self.clock = max(0, self.clock - STEP)
            self.spawn()
            quiet = not self.queue
            n = self.alive()
            self.peak = max(self.peak, n)
            if lose == "시간 안에" and self.step and self.clock <= 0 and quiet and n:
                lane = next(i for i, row in enumerate(self.foes) if row)
                gone = self.foes[lane].pop()
                gone["on"] = False
                self.lose_life(lane, 1, gone["key"])
                n -= 1
            by = r["next"]["by"]
            if self.step and quiet and not n and (self.step < last or again):
                if by == "다 잡으면" and not self.rest:
                    self.rest, self.clock = True, r["next"]["rest"]
                elif by == "먼저 되는 것" and self.clock > r["next"]["rest"]:
                    self.clock = r["next"]["rest"]
            if self.clock <= 0 and quiet and (self.step < last or again) and (self.step == 0 or by != "다 잡으면" or self.rest) and (lose != "시간 안에" or not n):
                self.begin(min(last, self.step + 1))
            if time and self.step and tick >= time["every"]:
                tick = 0
                for w in self.people:
                    self.give(w, time["gives"])
            if not self.idle:
                for w in self.people:
                    if self.time >= w["next"] and not w["out"]:
                        w["next"] = self.time + 2 + (1 - self.skill) * 9 * self.rng.uniform(.6, 1.4)
                        done = 0
                        while done < 2 + self.skill * 10 and self.buy(w):
                            done += 1
                        w["dry"] = 0 if done else w["dry"] + 1
            self.fire()
            self.bury()
            if d.assault and self.step >= d.assault:
                self.strike()
            if d.late and self.step == last and self.clock <= 0 and quiet and self.alive():
                return False
            if self.own and not self.watch:
                for w in self.people:
                    zone = [i for i, l in enumerate(d.lanes) if l.get("seat") == w["p"]]
                    if lose == "쌓이면" and sum(len(self.foes[i]) for i in zone) >= self.limit:
                        w["life"] = 0
                    if w["life"] <= 0 and not w["out"]:
                        w["out"] = True
                        for i in zone:
                            self.foes[i], self.open = [], [o for o in self.open if o != i]
                        self.queue = [q for q in self.queue if q[1] not in zone]
                if all(w["out"] for w in self.people):
                    return False
            elif self.watch:
                if lose == "쌓이면" and n:
                    full = self.alive() / self.limit
                    for row in self.foes if full > 1.5 else []:        # 지지 않는 판이라 끝없이 쌓인다. 넘친 만큼 버린다
                        for x in row[:len(row) // 3]:
                            x["on"] = False
                            self.stayed(x)
                        del row[:len(row) // 3]
            elif self.life <= 0 or lose == "쌓이면" and self.alive() >= self.limit:
                return False
            if win["by"] == "시간" and self.time >= win["seconds"] or win["by"] == "수" and self.killed >= d.goal[self.heads - 1] or self.boss \
                    or win["by"] == "웨이브" and self.step == last and not self.queue and not self.alive():
                return True if not self.own else sum(not w["out"] for w in self.people) / self.heads      # 저마다 지는 맵은 살아남은 몫
        return False

    def left(self):
        """남은 여유 0~1."""
        d = self.d
        if d.rules["lose"]["by"] == "쌓이면":
            return max(0, 1 - self.peak / self.limit)
        return max(0, min(1, (statistics.median(w["life"] for w in self.people) if self.own else self.life) / self.full))


def wins(field, heads, skill, times=4, seed=0, **more):
    games = [Game(field, heads, skill, seed + s, **more) for s in range(times)]
    return sum(g.play() for g in games) / times, games


def smooth(rates):
    """솜씨가 늘면 이기는 몫도 늘거나 같다고 보고 다듬는다(뒤집힌 이웃은 평균)."""
    parts = []
    for r in rates:
        parts.append([r, 1])
        while len(parts) > 1 and parts[-2][0] > parts[-1][0]:
            r2, n2 = parts.pop()
            r1, n1 = parts.pop()
            parts.append([(r1 * n1 + r2 * n2) / (n1 + n2), n1 + n2])
    return [r for r, n in parts for _ in range(n)]


def edge(field, heads, times=None, **more):
    """절반 넘게 이기는 가장 낮은 솜씨. 못 이기면 1.2."""
    times = times or max(4, 8 // heads)
    rows = [(s, *wins(field, heads, s, times, **more)) for s in SKILLS]
    below = (0.0, 0.0)
    for s, r in zip(SKILLS, smooth([r for _s, r, _g in rows])):
        if r >= .5:
            s0, r0 = below
            return s0 + (s - s0) * (.5 - r0) / max(.01, r - r0), rows
        below = s, r
    return 1.2, rows


def crowds(d):
    """재 볼 인원: 정한 인원, 혼자, 꽉 찼을 때. 기준은 정한 인원에만 건다."""
    return [d.d["aim"], *sorted({1, d.people} - {d.d["aim"]})]


def job(args):
    """따로 도는 일감 하나. 하위 프로세스가 부른다."""
    what, field, heads, more = args
    if what == "edge":
        line, rows = edge(field, heads, **more)
        good = next((g for s, r, g in rows if r >= .5), rows[-1][2])
        return heads, line, [(s, r) for s, r, _g in rows], {"time": statistics.median(g.time for g in good), "left": statistics.mean(g.left() for g in good), "peak": max(g.peak for g in good),
                                                         "guns": statistics.mean(len(g.guns) for g in good), "units": max(g.peak + sum(2 if len(kit.parts(x["arm"]["id"])) > 1 else 1 for x in g.guns) for g in good), "leaks": statistics.mean(g.leaks for g in good)}
    rate, games = wins(field, heads, **more)
    return rate, statistics.mean(g.step + g.left() for g in games)


WORKERS = int(os.environ.get("TOWER_WORKERS", 2))      # 다른 일도 함께 도는 컴퓨터에서는 1 로 줄인다


def run(jobs, workers=WORKERS):
    """일감을 두 개씩 나눠 돌린다. 다른 세션도 함께 도는 컴퓨터라 둘을 넘기지 않는다."""
    if workers < 2 or len(jobs) < 2:
        return [job(j) for j in jobs]
    import multiprocessing
    with multiprocessing.get_context("spawn").Pool(min(workers, len(jobs))) as pool:
        return pool.map(job, jobs, chunksize=1)


def judge(d, ground, workers=WORKERS):
    """(보고 줄, 고쳐야 할 것, 알려 줄 것)."""
    lines, bad, notes = [], [], list(d.notes)
    field = Field(d, ground)
    low, high = LEVELS[d.d["difficulty"]]
    # 자리가 좋고 나쁜 것
    fixed = next(k for k, a in d.arms.items() if a["fixed"]) if any(a["fixed"] for a in d.arms.values()) else next(iter(d.arms))
    for p in range(1, d.people + 1):
        row = field.spread(fixed, p)
        top, mid = statistics.mean(row[-max(1, len(row) // 10):]), statistics.median(row)
        if p == 1:
            if not d.apart:
                lines.append(f"길 위: 적이 걷는 너비의 {ground.planted:.0%} 에 포탑을 지을 수 있다")
            lines.append(f"자리: {len(ground._pack(ground.spots[0]))}곳, 좋은 자리는 길을 {top:.0f}타일, 보통 자리는 {mid:.0f}타일 덮는다")
        if top < 3:
            bad.append(f"seats[{p}]: 어디에 지어도 길이 거의 안 닿습니다(가장 좋은 자리가 {top:.0f}타일). 짓는 땅을 길 가까이로 옮기세요")
        elif top < mid * 1.15:
            bad.append(f"seats[{p}]: 어디에 지어도 덮는 길이 비슷합니다({mid:.0f}~{top:.0f}타일). 자리를 고를 까닭이 없습니다. 길을 꺾거나 짓는 땅을 길에서 먼 곳까지 넓히세요")
    if bad:
        return lines, bad, notes
    many, aim = crowds(d), d.d["aim"]
    ends = run([("edge", field, h, {}) for h in many], workers)
    word = lambda s: next((k for k, (a, b) in LEVELS.items() if s < b - .02), "못 깬다")
    for h, line, rows, m in ends:
        lines.append(f"{h}명{'(정한 인원)' if h == aim else ''}: 솜씨 {line:.2f} 부터 이긴다({word(line) if line <= 1 else '못 깬다'}). " + " ".join(f"{s:.1f}:{r:.0%}" for s, r in rows) + f" / {m['time'] / 60:.1f}분, 여유 {m['left']:.0%}, 쏘는 것 {m['guns']:.0f}, 가장 많이 쌓임 {m['peak']}")
        if m["units"] > 1100:
            bad.append(f"{h}명이면 적과 포탑이 한꺼번에 {m['units']}개까지 갑니다(탱크와 골리앗은 둘로 셉니다). 맵 전체가 1700개를 넘으면 아무것도 안 나옵니다. "
                       "pay 를 줄이거나 towers 의 값을 올리세요")
        if h != aim:                                       # 혼자와 가득 찼을 때도 고른 난이도여야 한다. 혼자가 조금 어려운 것은 괜찮고, 더 쉬우면 안 된다
            fix = "--tune 이 적의 수(options.by_people)를 맞춰 줍니다" if d.scaled else "함께 쓰는 목숨(rules.lose.count)이나 목숨을 파는 수(stock)를 고치세요" if not d.together and d.rules["lose"]["who"] != "저마다" else "적의 수를 고치세요"
            if h < aim and line < ends[0][1] - .1:
                bad.append(f"{h}명이 정한 인원 {aim}명보다 쉽습니다(솜씨 {line:.2f}, {ends[0][1]:.2f}). {fix}")
            elif d.scaled or not d.together:
                if line > high + (.25 if h < aim else .15):
                    bad.append(f"{h}명이면 '{word(line) if line <= 1 else '못 깬다'}' 쯤입니다(솜씨 {line:.2f}). difficulty 는 '{d.d['difficulty']}' 입니다. {fix}")
                elif line < low - .1:
                    bad.append(f"{h}명이면 너무 쉽습니다(솜씨 {line:.2f}). difficulty 는 '{d.d['difficulty']}' 입니다. {fix}")
        elif line > 1:
            bad.append(f"정한 인원 {h}명이 잘해도 못 깹니다. foes 의 hp 를 낮추거나 pay 를 늘리세요. --tune 이 맞춰 줍니다")
        elif not low - .1 <= line <= high + .1:
            bad.append(f"정한 인원 {h}명이면 '{word(line)}' 쯤입니다. difficulty 는 '{d.d['difficulty']}' 입니다. foes 의 hp 를 {'올리세요' if line < low else '낮추세요'}. --tune 이 맞춰 줍니다")
    lines += prices(field)
    # 아무것도 안 하면 지고, 좋은 자리가 나쁜 자리보다 나은가. 한 가지만 사도 되는지는 알려 주기만 한다
    mid = min(.9, max(.3, ends[0][1] + .1))
    plans = [("idle", dict(skill=.5, times=1, idle=True)), ("good", dict(skill=mid, times=4, spot=1.0)), ("poor", dict(skill=mid, times=4, spot=0.0))]
    names = [(f"tower {n}", t["name"]) for n, t in enumerate(d.towers)] + [(f"good {j}", g["name"]) for j, g in enumerate(d.goods) if g["way"] != "call"] + [(f"up {n}", u["name"]) for n, u in enumerate(d.d.get("upgrades", []))]
    plans += [(name, dict(skill=mid, times=2, only=code)) for code, name in names] if len(names) > 1 else []
    got = dict(zip([n for n, _ in plans], run([("wins", field, aim, m) for _n, m in plans], workers)))
    if got["idle"][0] > 0:
        bad.append("아무것도 안 해도 이깁니다. 적을 늘리거나 단단하게 하세요")
    good, poor = got["good"], got["poor"]
    lines.append(f"자리 고르기(솜씨 {mid:.1f}): 좋은 자리만 {good[0]:.0%}, 아무 데나 {poor[0]:.0%}")
    if good[0] <= poor[0] and good[1] < poor[1] + .15:
        bad.append("좋은 자리를 고르나 아무 데나 지으나 결과가 같습니다. 길을 더 꺾거나 짓는 땅을 길에서 먼 곳까지 넓히세요")
    solo = [n for n, _ in plans[3:] if got[n][0] >= 1]
    if solo:
        notes.append(f"한 가지({', '.join(solo)})만 사도 이깁니다. 다른 것을 살 까닭이 있는지 보세요")
    return lines, bad, notes


def prices(field):
    """값 하나에 얻는 힘. 물건끼리 견주어 하나만 사게 되는지 본다."""
    d, out = field.d, []
    for at in (1, max(1, len(d.waves) // 2), len(d.waves)):
        g = Game(field, 1, .5, 0)
        g.step, w = at, g.people[0]
        w.update(ore=10 ** 6, gas=10 ** 6, token=10 ** 6, worker=50)
        for t in d.towers:                 # 바꿔 달기와 강화는 가진 것이 있어야 값이 나온다
            for r in [t.get("becomes")] + [x.get("arm") for x in t.get("grow", []) + t.get("roll", []) + [t.get("crew", {})]]:
                if r:
                    g.arm(w, r, tuple(d.seats[0]["at"]))
        rows = [((d.towers[x[1][1]]["name"] if x[1][0] == "tower" else d.goods[x[1][1]]["name"] if x[1][0] == "good" else d.d["upgrades"][x[1][1]]["name"]) + (f"({x[1][2]})" if x[1][0] == "tower" and x[1][2] else ""), g.value(w, x[1]), x[2]) for x in g.choices(w)]
        out.append(f"웨이브 {at} 때 1초 피해 / 값: " + ", ".join(f"{n} {v:.0f}/{c}" for n, v, c in rows))
    return out


def meet(args):
    """h 명이 솜씨 want 로 절반쯤 이기는 체력 배수. 하위 프로세스가 부른다."""
    field, h, want, start = args
    tries = 4 if h == 1 else 2
    free = h == field.d.d["aim"]

    def rate(x):                                           # 뜻한 솜씨와 그 양옆을 함께 본다. 한 솜씨만 보면 운에 흔들린다
        return statistics.mean(wins(field, h, s, tries, hp=x)[0] for s in (max(.05, want - .15), want, min(.95, want + .15)))
    if not free and .35 <= rate(start) <= .65:              # 이미 맞으면 설계가 적은 수를 그대로 둔다
        return start
    a = b = start
    if rate(start) >= .5:
        while rate(b) >= .5 and b < 60:
            a, b = b, b * 1.6
    else:
        while rate(a) < .5 and a > .02:
            a, b = a / 1.6, a
    for _ in range(5):
        mid = (a * b) ** .5
        a, b = (mid, b) if rate(mid) >= .5 else (a, mid)
    return (a * b) ** .5


def gather(field, h, want, hp, start):
    """h 명이 솜씨 want 로 절반쯤 이기는 적의 수 배수."""
    rate = lambda c: statistics.mean(wins(field, h, s, 2, hp=hp, crowd=[c] * field.d.people)[0] for s in (max(.05, want - .15), want, min(.95, want + .15)))
    a = b = start
    if rate(start) >= .5:
        while rate(b) >= .5 and b < 20:
            a, b = b, b * 1.4
    else:
        while rate(a) < .5 and a > .3:
            a, b = a / 1.4, a
    for _ in range(4):
        mid = (a * b) ** .5
        a, b = (mid, b) if rate(mid) >= .5 else (a, mid)
    return (a * b) ** .5


def even(field, want):
    """(정한 인원으로) 적 종류마다 체력을 따로 조인다. 놓치는 목숨이 한 종류에 몰리지 않고 고르게 나오게. {적: 배수}."""
    d = field.d
    rate, by = {k: 1.0 for k in d.foes}, d.rules["lose"]["by"]
    first = {k: min(i for i, w in enumerate(d.waves) for g in w["foes"] if g["foe"] == k) / max(1, len(d.waves) - 1) for k in d.foes}
    step, held = 2.0, {}
    for turn in range(16):
        logs = [Game(field, d.d["aim"], want, 50 + turn * 3 + s, hp=rate, watch=True) for s in range(2)]
        for g in logs:
            g.play()
            for foe in (x for row in g.foes for x in row):     # 끝까지 살아남은 적도 센다. 빼면 못 잡는 보스가 가장 약한 적으로 보인다
                g.stayed(foe)
        for k, f in d.foes.items():
            born, slip = (sum(g.log.get(k, [0, 0])[i] for g in logs) for i in (0, 1))
            if by == "쌓이면":
                ages = [t for g in logs for t in g.log.get(k + "/산 시간", [])]
                lap = field.length[0] / f["speed"]           # 산 시간은 몇 바퀴를 돌았나로 본다. 탑에 처음 닿을 때까지는 어차피 산다
                have, goal = statistics.mean(ages or [0]), .7 * (d.late or 2 * lap) if f["boss"] else lap * (.45 + .75 * first[k])
            else:                                          # 목숨을 마릿수에 고르게 나눈다. 처음 나오는 적은 조금 느슨하게
                total = sum(born for g in logs for key, v in g.log.items() if isinstance(v, list) and len(v) == 2 and not key.endswith("산 시간") for born in v[:1]) / len(logs)
                have, goal = slip / max(1, born), min(.5, d.limit[d.d["aim"] - 1] * (d.d["aim"] if d.rules["lose"]["who"] == "저마다" else 1) / max(1, total) * (.4 + 1.2 * first[k])) if not f["boss"] else .25
            if not born:                                   # 그 웨이브까지 못 간 판이다. 모르는 것은 그대로 둔다
                continue
            if have <= goal:
                held.setdefault(k, []).append(rate[k])
            rate[k] *= step if have < goal else 1 / step
        step = max(1.06, step ** .8)
    # 뚫리는 값과 막아 낸 값의 경계가 가파르다. 마지막 몇 번 가운데 막아 낸 값을 쓴다
    return {k: max(.01, statistics.median(held[k][-3:]) if k in held else x) for k, x in rate.items()}


def spread(jobs, workers=WORKERS):
    if workers < 2 or len(jobs) < 2:
        return [meet(j) for j in jobs]
    import multiprocessing
    with multiprocessing.get_context("spawn").Pool(min(workers, len(jobs))) as pool:
        return pool.map(meet, jobs, chunksize=1)


def tune(d, ground, workers=WORKERS, say=print):
    """적 체력을 정한 인원의 난이도에 맞춘다. 바꾼 설계를 돌려준다."""
    import copy
    field = Field(d, ground)
    low, high = LEVELS[d.d["difficulty"]]
    want = min(.9, max(.1, (low + high) / 2))
    out = copy.deepcopy(d.source)
    rate = even(field, want)
    for k, x in rate.items():
        out["foes"][k]["hp"] = d.foes[k]["hp"] = max(1, round(out["foes"][k]["hp"] * x))
    aim = d.d["aim"]
    hp = top = meet((field, 1 if d.scaled else aim, min(.9, want + .05) if d.scaled else want, 1.0))      # 적의 수를 늘리는 맵은 혼자일 때가 바탕이다
    say(f"체력({1 if d.scaled else aim}명에 맞춤): " + ", ".join(f"{d.foes[k]['name']} x{x * hp:.2f}" for k, x in rate.items()))
    if d.scaled:                                           # 체력은 그대로 두고 적의 수만 늘린다
        got = {1: 1.0}
        for h in sorted({aim, d.people} - {1}):
            got[h] = max(max(got.values()), gather(field, h, want, hp, d.crowd[h - 1]))
        known = sorted(got)
        curve = []
        for h in range(1, d.people + 1):                   # 재지 않은 사람 수는 양옆 사이로
            l, r = max(k for k in known if k <= h), min(k for k in known if k >= h)
            curve.append(round(got[l] if l == r else got[l] + (got[r] - got[l]) * (h - l) / (r - l), 2))
        curve[0] = 1
        out.setdefault("options", {})["by_people"] = curve
        say(f"사람 수마다 적의 수 배수 {curve}")
    for f in out["foes"].values():
        f["hp"] = max(1, round(f["hp"] * top))
    return out
