"""한 판을 셈해 본다. 게임을 돌리는 것이 아니다.

적은 무리째 길을 걷고, 유닛은 실제로 그린 땅에서 잰 자리에 서서 닿는 적을 쏜다. 길을 도는 부분은 하나이고, 유닛을 얻는 법만 사람(Player)의 살림에서 갈린다.
솜씨는 0(처음 하는 사람)에서 1(아주 잘하는 사람)이다. 솜씨가 낮으면 자리를 아무 데나 잡고, 늦게 사고, 덜 좋은 것을 산다.
"필요한 솜씨" 는 겨우 이기는 솜씨다. 난이도는 이 수 하나로 잰다.
"""
import collections
import math
import random

import base
from common import DAMAGE, FPS, TICK, pace, unit_facts
from plan import outcomes

STEP = .5                              # 한 걸음(초)
GROUPS = 10                            # 같은 유닛은 이만큼의 자리에 나눠 세고, 넘으면 한자리에 겹쳐 센다
BANDS = {"easy": (0, .36), "normal": (.3, .6), "hard": (.5, .8), "brutal": (.7, .98)}


def speed(s):
    """초에 가는 타일."""
    return pace(s["name"]) * FPS / 32


class Field:
    """설계와 잰 땅에서 모의가 되풀이해 쓰는 표."""

    def __init__(self, plan, ground):
        self.p, self.g = plan, ground
        lane = plan.lanes[0]
        self.tracks = [ground.track(lane, r) for r in range(len(plan.roads))]
        self.door = {}
        for r, x in enumerate(plan.roads):
            pts = plan.points(lane, r)
            at = [0]
            for a, b in zip(pts, pts[1:]):
                at.append(at[-1] + max(1, round(math.dist(a, b) / .5)))
            self.door.update({(r, i): v for i, v in enumerate(at)})
        self.length = sum(map(len, self.tracks))
        self.gun = {(k, air): plan.weapon(k, air) for k in plan.units for air in (False, True)}
        self.chase = {k: .5 if plan.open and self.gun[k, False] and self.gun[k, False]["range"] < 128 else 1 for k in plan.units}      # 길 위에서 쫓아다니는 유닛은 반은 걷느라 못 때린다
        self.lines = {k: (self.gun[k, False] or self.gun[k, True] or {}).get("line") for k in plan.units}
        self.house = {k: next((h for h, x in plan.lines.items() if self.lines[k] in x["numbers"]), None) for k in plan.units}
        far = max((g["range"] for k in plan.fighters for g in plan.guns(k)), default=0) / 32 + .4
        some = ground.seats[1][::7]
        self.start = [next((i / len(t) for i, q in enumerate(t) if any(math.dist(c, q) <= far for c in some)), 0) for t in self.tracks]      # 길마다 유닛이 처음 닿는 곳
        self.near, self.rank, self.hits, self.worths, self.onroad = {}, {}, {}, {}, set(ground.road)
        self.kinds = {k: dict(hp=f["hp"], armor=f["armor"], size=plan.stats[f["unit"]]["size"], air=plan.flies(k), speed=speed(plan.stats[f["unit"]]), leak=f["leak"], again=f["again"], boss=f["boss"], prize=f["prize"]) for k, f in plan.foes.items()}
        for m in plan.mothers:                             # 잡아야 하는 산란체도 무엇을 뽑을지 고를 때 적으로 친다
            if m["hp"]:
                x = plan.stats[m["unit"]]
                self.kinds[f"산란체 {m['id']}"] = dict(hp=m["hp"], armor=m["armor"], size=x["size"], air=x["flyer"], speed=0, leak=0, again=0, boss=1, prize=None)
        self.pays = [(x["every"], x.get("from", 0), x.get("upto") or 10 ** 9, x["give"]) for x in plan.d["income"]["kills"]]
        self.use = collections.Counter(k for r in plan.merge.get("rules", []) for k in r["needs"])
        self.recipes = [(r["needs"], outcomes(r)) for r in plan.merge.get("rules", [])]
        self.people = 1 if plan.each or plan.heads else plan.d["target"]["people"]
        self.share = plan.d["target"]["people"] if plan.each and plan.lose["who"] == "all" else 1

    def fresh(self):
        """체력을 바꾼 뒤 셈해 둔 것을 지운다."""
        self.hits, self.worths = {}, {}

    def spots(self, role, seat):
        """그 사람이 이 유닛을 세울 만한 칸을 좋은 차례로 [(칸, 닿는 길의 표들)]. 표는 길마다 반 칸씩이다."""
        air = self.p.stat(role)["flyer"]
        guns = [g for g in (self.p.weapon(role), self.p.weapon(role, True)) if g]
        reach = max((g["range"] for g in guns), default=0) / 32 + .4
        close = self.p.open and reach < 4                 # 길 위에 서서 쫓아다니며 때린다
        if close:
            unit = self.p.units[role]["unit"]
            reach = base.ARMS[unit][4].get("chase", 8) / 2 if unit in base.ARMS else 4
        key = seat, air, round(reach, 2), close
        if self.p.units[role]["posts"]:                   # 미리 서 있는 포탑은 정해진 자리에만 선다
            return self.p.posts(self.p.lane(seat), role), reach
        if key not in self.rank:
            rows = []
            cells = self.g.road if close else (self.g.air if air else self.g.seats)[seat]
            for c in cells[::max(1, len(cells) // 1200)]:
                n = sum(math.dist(c, q) <= reach for t in self.tracks for q in t[::2])
                if n:
                    rows.append((n, c))
            rows.sort(key=lambda x: -x[0])
            self.rank[key] = [c for _n, c in rows[:160]], reach
        return self.rank[key]

    def table(self, c, reach):
        key = c, round(reach, 2)
        if key not in self.near:
            self.near[key] = [bytes(math.dist(c, q) <= reach for q in t) for t in self.tracks]
        return self.near[key]

    def hit(self, role, kind, level, soft=1):
        """한 번 쏴서 줄이는 적의 몫(1 이면 한 방). 못 치면 0. soft 는 나올 때의 체력 비율이다."""
        key = role, kind, level, soft
        if key not in self.hits:
            f = self.kinds[kind]
            g, out = self.p.weapon(role, f["air"]), 0
            if g and self.p.units[role]["unit"] not in unit_facts.DIES:      # 한 번 때리고 죽는 유닛은 줄곧 쏘는 것으로 세면 너무 세진다. 빼고 잰다
                one = max(.5, (g["damage"] + self.p.bonus(g) * level - f["armor"]) * DAMAGE.get(g["type"], (1, 1, 1))[f["size"] - 1])
                out = g["hits"] / math.ceil(f["hp"] * soft / one) if g["hits"] > 2 else 1 / math.ceil(f["hp"] * soft / (one * g["hits"]))
            self.hits[key] = out
        return self.hits[key]

    def mass(self, i):
        """i 번 라운드부터 몇 라운드 동안 올 적의 체력이 갈래마다 차지하는 몫."""
        out = collections.Counter()
        for j, w in enumerate(self.p.waves[max(0, i - 1):i + 4]):
            for g in w["groups"]:
                for f in g["foes"]:
                    out[f] += self.p.born(max(0, i - 1) + j, g) / len(g["foes"]) * self.kinds[f]["hp"] * g["hp"] / 100
        rest = sum(out.values())
        for m in self.p.mothers:
            if m["hp"]:
                out[f"산란체 {m['id']}"] = max(m["hp"] / 2, .25 * rest)       # 꼭 잡아야 하니 체력이 작아도 잊지 않는다
        total = sum(out.values()) or 1
        return {k: v / total for k, v in out.items()}

    def split(self, role, i, level, seat=1):
        """이 유닛 하나가 그 무렵의 (땅, 하늘) 적에게 내는 초당 체력. 닿는 길의 몫을 곱한다."""
        key = role, i, level
        if key not in self.worths:
            spots, reach = self.spots(role, seat)
            cover = sum(sum(map(sum, self.table(c, reach))) for c in spots[:8]) / 8 / self.length if spots else 0
            total = [0, 0]
            for k, share in self.mass(i).items():
                air = self.kinds[k]["air"]
                g = self.gun[role, air]
                if g:
                    total[air] += share * self.hit(role, k, level) * self.kinds[k]["hp"] / g["cooldown"] * FPS * (1 + g["splash"] / 32)
            self.worths[key] = total[0] * cover * self.chase[role], total[1] * cover * self.chase[role]
        return self.worths[key]

    def power(self, role, i, level, seat=1):
        return sum(self.split(role, i, level, seat))


class Player:
    """한 사람의 살림과 부대. only 를 주면 그 비콘만 쓴다. lazy 면 아무것도 안 한다."""

    def __init__(self, field, seat, skill, rng, only=None, upgrades=True, lazy=False, merges=True):
        self.f, self.p, self.seat, self.s, self.rng, self.only, self.ups, self.lazy, self.merges = field, field.p, seat, skill, rng, only, upgrades, lazy, merges
        self.ore, self.gas, self.tok, self.bench = 0, 0, collections.Counter(), collections.Counter()      # bench 는 싸우지 않는 재료
        self.army, self.taken, self.level, self.busy = [], set(), collections.Counter({n: x["start"] for x in field.p.lines.values() for n in x["numbers"]}), collections.Counter()    # army: [유닛, 닿는 길의 표, 수, _, 길 위에 섰으면 그 자리]
        self.kills, self.paid, self.bought, self.dry, self.lives, self.bombs, self.wait = 0.0, 0, collections.Counter(), collections.Counter(), 0, 0, rng.random() * 3
        self.homes = []                                   # 강화 건물을 몇 채만 남기는 맵에서 남은 것. 먼저 가진 유닛이 정한다
        self.weak, self.best, self.mood, self.got, self.packs = 0, {}, {}, collections.Counter(), set()      # got: 적마다 잡은 수, packs: 이미 받은 상

    def have(self):
        out = collections.Counter(self.bench)
        for role, _t, n, *_c in self.army:
            out[role] += n
        return out

    def get(self, give):
        for k, n in (give or {}).items():
            if k == "ore":
                self.ore += n
            elif k == "gas":
                self.gas += n
            elif k == "lives":
                self.lives += n
            elif k == "bomb":
                self.bombs += 1
            elif k == "weaken":
                self.weak = n
            elif k in self.p.tokens:
                self.tok[k] += n
            elif k.startswith("mana "):
                pass                                      # 마법은 재지 않는다
            elif self.p.units[k]["power"]:
                self.place(k, n)
            else:
                self.bench[k] += n

    def place(self, role, n=1):
        """솜씨만큼 좋은 자리에 세운다."""
        house = self.f.house.get(role)
        if house and house not in self.homes:
            self.homes.append(house)
        spots, reach = self.f.spots(role, self.seat)
        air, big = self.p.stat(role)["flyer"], self.p.stat(role)["size"] == 3
        for _ in range(n):
            mine = [a for a in self.army if a[0] == role]
            if len(mine) >= GROUPS:
                min(mine, key=lambda a: a[2])[2] += 1
                continue
            free = [c for c in spots if air or c not in self.taken][:4 + int((1 - self.s) * 30)]
            if not free:
                self.bench[role] += 1
                continue
            c = self.rng.choice(free)
            if not air and not (self.p.open and c in self.f.onroad):
                self.taken |= {c, (c[0] + 1, c[1]), (c[0], c[1] + 1), (c[0] + 1, c[1] + 1)} if big else {c}
            self.army.append([role, self.f.table(c, reach), 1, 0.0, c if c in self.f.onroad else None])

    def take(self, role, n):
        """재료로 쓸 유닛을 뺀다."""
        own = min(n, self.bench[role])
        self.bench[role] -= own
        for a in reversed(self.army):
            if n > own and a[0] == role:
                k = min(n - own, a[2])
                a[2] -= k
                own += k
        self.army = [a for a in self.army if a[2] > 0]

    # --- 쓰기 ---

    def values(self, i):
        """지금 저마다의 값: 유닛은 싸우는 힘이나 합쳤을 때의 몫, 토큰과 돈은 그것으로 살 수 있는 가장 좋은 것."""
        key = i, tuple(sorted(self.level.items())), len(self.army), sum(a[2] for a in self.army) // 4
        if self.best.get("key") == key:
            return self.best
        f, p = self.f, self.p
        parts, mine = {k: f.split(k, i, self.level[self.line(k)]) for k in p.fighters}, [0, 0]
        for a in self.army:
            for c in (0, 1):
                mine[c] += a[2] * parts[a[0]][c]
        # 땅과 하늘 가운데 모자란 쪽을 메우는 유닛이 더 값지다
        sky = sum(v for k, v in f.mass(i).items() if f.kinds[k]["air"])
        lack = [(share / (mine[c] + .15 * sum(mine) + 1e-9)) ** 2 if sum(mine) else 1 for c, share in enumerate((1 - sky, sky))]
        fight = {k: (g * lack[0] + a * lack[1]) / max(1e-12, sum(lack)) for k, (g, a) in parts.items()}
        unit = {k: fight.get(k, 0.0) for k in p.units}
        for _ in range(4):
            for needs, rows in f.recipes if self.merges else ():
                total = sum(r[0] for r in rows)
                out = sum(n * sum(unit.get(k, 0) * v for k, v in (g or {}).items()) for n, g, _b in rows) / total
                for k in needs:
                    unit[k] = max(unit[k], .9 * out / sum(needs.values()))
        ore, tok = 1e-9, collections.Counter()
        for _house, num, cost, gain in self.raises(i) if self.ups else ():       # 강화에 쓰는 것이 더 나으면 그것이 돈의 값이다
            ore = max(ore, gain / cost)
        for k in p.build["arms"] if p.build else ():
            want, gas = base.spend(p, k)
            ore = max(ore, .5 * unit[k] / (want + gas * 1.2))      # 돈이 있어도 라바와 생산 줄이 받쳐 줘야 병력이 된다
        def worth(give):
            return sum(n * (ore if k == "ore" else tok[k] if k in p.tokens else unit.get(k, 0)) for k, n in (give or {}).items() if k not in ("lives", "bomb", "weaken", "gas") and not k.startswith("mana "))
        for _ in range(3):
            for pad in p.offers:
                (k, n), = p.cost(pad, i).items()
                if not self.open(pad, i) or not n:
                    continue
                rows = outcomes(pad)
                v = sum(n * worth(g) for n, g, _b in rows) / sum(r[0] for r in rows)
                if k == "ore":
                    ore = max(ore, v / n)
                else:
                    tok[k] = max(tok[k], v / n)
        self.best = {"key": key, "fight": fight, "unit": unit, "ore": ore, "tok": tok, "worth": worth}
        return self.best

    def raises(self, i):
        """올릴 수 있는 강화: [(건물, 번호, 값, 느는 힘)]."""
        out = []
        keep = self.p.d["upgrade"].get("keep")
        for house, x in self.p.lines.items():
            if keep and house not in self.homes[:keep]:
                continue
            for num in x["numbers"]:
                level = self.level[num]
                if level >= x["levels"]:
                    continue
                # 한 단계로는 죽이는 발 수가 안 줄 수도 있어 네 단계를 올렸을 때의 평균으로 본다
                mine = sum(a[2] * (self.f.power(a[0], i, level + 4) - self.f.power(a[0], i, level)) / 4 for a in self.army if self.line(a[0]) == num)
                if mine > 0:
                    out.append((house, num, x["ore"] + x["step"] * (level + 1.5), mine))
        return out

    def line(self, role):
        return self.f.lines[role]

    def open(self, pad, i):
        if self.only is not None and pad["id"] not in self.only or pad["stock"] and self.bought[pad["id"]] >= pad["stock"]:
            return False
        if pad["own"] and any(self.have()[k] < n for k, n in pad["own"].items()) or pad["trade"]:      # 바꿔 주는 것은 모의에서 얻는 것이 없다
            return False
        if any(self.p.units[k]["posts"] and self.have()[k] >= len(self.p.units[k]["posts"]) for _n, g, _b in outcomes(pad) for k in g or {} if k in self.p.units):
            return False
        return not pad["waves"] or pad["waves"][0] <= max(1, i) <= pad["waves"][1]

    def spend(self, i, now, danger):
        if self.lazy:
            return
        for _ in range(40):
            if not self.one(i, now, danger):
                return

    def one(self, i, now, danger):
        """가장 이득인 것 하나를 한다. 할 것이 없으면 False."""
        v, p, rng = self.values(i), self.p, self.rng
        own = self.have() if self.f.recipes else None
        for needs, rows in self.f.recipes if self.merges else ():
            if all(own[k] >= n for k, n in needs.items()):
                out = sum(n * v["worth"](g) for n, g, _b in rows) / sum(r[0] for r in rows)
                lost = sum(n * (v["fight"].get(k, 0)) for k, n in needs.items())
                if out > lost * (1.02 if rng.random() < self.s else .5):
                    for k, n in needs.items():
                        self.take(k, n)
                    self.get(self.roll(rows))
                    return True
        slack = lambda: 1 - (1 - self.s) * .6 * rng.random()
        rows, ups = [], self.raises(i) if self.ups else []
        cheap = min([c for _h, _n, c, _g in ups] + [p.cost(pad, i)["ore"] for pad in p.pads if pad["pay"].get("ore")] or [1e9])
        for pad in p.offers:
            (k, n), = p.cost(pad, i).items()
            if n and self.open(pad, i):
                outs = outcomes(pad)
                special = {x for _n, g, _b in outs for x in g or {}} & {"lives", "bomb", "weaken"}
                gain = sum(m * v["worth"](g) for m, g, _b in outs) / sum(r[0] for r in outs)
                if k != "ore" and self.ore >= cheap and any("ore" in (g or {}) for _m, g, _b in outs):
                    gain *= .15                                # 올릴 돈이 이미 있으면 더 바꿀 까닭이 없다
                if special:
                    gain += (danger > .6) * 3 * n * (v["ore"] if k == "ore" else v["tok"][k])
                rows.append((gain / n * slack(), k, n, pad))
        for house, num, cost, gain in ups:
            if self.busy[house] <= now:
                rows.append((gain / cost * slack(), "ore", cost, (house, num)))
        for kind in sorted({r[1] for r in rows}):
            purse = self.ore if kind == "ore" else self.tok[kind]
            hold = 1 if kind == "ore" else .04                # 토큰을 모으는 동안 아무도 안 늘어나는 것을 조금 깎는다
            mine = sorted(((r[0] * (1 - hold * max(0, r[2] - purse) if kind != "ore" else 1), *r[1:]) for r in rows if r[1] == kind and r[0] > 0), key=lambda r: -r[0])
            for gain, _k, n, what in mine:
                patient, floor = self.mood.setdefault(kind, (rng.random() < .25 + .6 * self.s, .85 if rng.random() < self.s else .3))
                if gain < mine[0][0] * floor:
                    break
                if purse < n:
                    if patient and danger < .4:                # 한 번 마음먹으면 좋은 것을 살 때까지 모은다. 급하면 있는 것으로 산다
                        break
                    continue
                del self.mood[kind]
                if kind == "ore":
                    self.ore -= n
                else:
                    self.tok[kind] -= n
                if isinstance(what, tuple):
                    self.level[what[1]] += 1
                    self.busy[what[0]] = now + p.d["upgrade"]["seconds"]
                else:
                    self.bought[what["id"]] += 1
                    got = self.roll(outcomes(what))
                    self.get(got)
                    if what["pity"]:
                        self.dry[what["id"]] = 0 if got else self.dry[what["id"]] + 1
                        if self.dry[what["id"]] >= what["pity"]["blanks"]:
                            self.dry[what["id"]] = 0
                            self.get(what["pity"]["give"])
                return True
        return False

    def roll(self, rows):
        return self.rng.choices([g for _n, g, _b in rows], [n for n, _g, _b in rows])[0]


class Pack:
    __slots__ = ("kind", "road", "at", "n", "must", "fresh", "born", "soft")

    def __init__(self, kind, road, at, n, must, born, soft):
        self.kind, self.road, self.at, self.n, self.must, self.fresh, self.born, self.soft = kind, road, at, n, must, True, born, soft


def play(field, skill, seed=0, mode=None, people=None, immortal=False, log=None, **how):
    """한 판. {won, wave, seconds, why, peaks(라운드마다 가장 벅찼던 정도)}."""
    plan, d = field.p, field.p.d
    rng = random.Random(f"{seed}-{people}-{mode}")
    level = plan.levels[mode or 0]
    n = (people or field.people) if not plan.each else 1
    who = people or (field.people if not plan.each else field.share)      # 판에 앉은 사람
    heads = (plan.heads[who - 1] if plan.heads else 100) / 100
    crew = [Player(field, q, skill, rng, **how) for q in range(1, n + 1)]
    for c in crew:
        if plan.build:
            c.build = base.Home(c, plan.seat_race(c.seat, seed))
        c.get(d["income"]["start"])
    lose, win, last = plan.lose, plan.win, len(plan.waves)
    lives, limit = (lose["lives"] or 0) / (who if field.share > 1 else 1), lose["pile"] and lose["pile"] * (heads if not plan.each else 1)
    packs, now, wave, clock, kills, full, peaks = [], 0.0, 0, d["ready"], 0.0, 0.0, [0.0] * last
    force = {}                                            # 보스 건물이 나오는 라운드에 한 사람의 부대가 그 건물에 내는 초당 피해
    queues, seconds, eff = [], {i: 0.0 for i, _x in enumerate(d["income"]["seconds"])}, .35 + .6 * skill
    danger, mothers, ages = 0.0, mothers_of(field, plan.downs(who) if plan.heads else 1), collections.defaultdict(list)       # ages: 보스가 얼마나 버텼나(초)
    poor, team = [0.0] * n, collections.Counter()
    whole = d["ready"] + sum(plan.clock(i) for i in range(last)) * TICK
    fell = lambda: {m.row["id"]: (m.gone or now / max(.05, 1 - m.left)) / whole for m in mothers if m.row["hp"]}      # 전체 시간의 몇 할에 떨어지나. 못 잡았으면 이대로 쏠 때의 어림
    done = lambda won, why: {"won": won, "wave": wave, "seconds": now, "why": why, "peaks": peaks, "crew": crew, "ages": ages, "fell": fell(), "force": force}
    while now < 9000:
        now += STEP
        clock -= STEP
        for m in mothers:
            if m.left <= 0 and m.gone is None:
                m.gone = now
        alive = sum(q.n for q in packs)
        # 라운드
        nxt = plan.waves[wave - 1]["next"] if wave else "clock"
        idle = wave and not any(q[1] for q in queues)
        if wave and clock > 1.5 and wave < last and (nxt == "clear" and idle and alive < .5 or isinstance(nxt, dict) and (kills >= nxt.get("kills", 1e9) * heads or "left" in nxt and alive <= nxt["left"] and plan.waves[wave - 1]["seconds"] - clock > 8)):
            clock = 1.3
        if clock <= 0:
            late = next((q for q in packs if q.must == "lose" and q.n > .01), None)
            if late and not immortal:
                return done(False, "보스")
            for q in packs:
                if q.must and q.must != "lose":
                    if q.must != "leave":
                        for c in crew:
                            c.ore = max(0, c.ore - q.must["ore"])
                    q.n = 0
            if wave == last:
                return done("time" in win["by"] or "boss" in win["by"] and bool(plan.arena) and not plan.boss_groups(), "시간")      # 보스 건물은 따로 잰다
            wave += 1
            w = plan.waves[wave - 1]
            clock = plan.clock(wave - 1) * TICK
            queues = [[g, plan.pulses(wave - 1, g, level["count"]), g["start"]] for g in w["groups"]]
            for j, b in enumerate(plan.arena.get("bosses", [])):
                if b["from"] == wave:
                    force[j] = sum(siege(field, c, b) for c in crew) / len(crew)
            for c in crew:
                for role, v in plan.units.items():
                    if v["until"] == wave:
                        c.take(role, c.have()[role])
                c.get({k: v * level["pay"] / 100 if k == "ore" else v for k, v in (w["give"] or {}).items()})
        for m in mothers:
            m.step(now)
            if m.row["crush"] and m.left > 0:              # 길 위의 유닛은 산란체가 지나갈 때 못 피한 만큼 부서진다
                x, y = field.tracks[m.road][int(m.at)]
                for c in crew:
                    for a in c.army:
                        if a[4] and math.dist(a[4], (x, y)) < m.row["crush"] / 2:
                            a[2] *= 1 - .3 * (1 - skill) * STEP
                    c.army = [a for a in c.army if a[2] > .5]
        for q in queues:
            g = q[0]
            while q[1] and q[2] <= 0:
                q[1] -= 1
                q[2] += plan.pace(g)
                kind = rng.choice(g["foes"])
                mother = plan.mother_of(g)
                where = [(mothers[mother].road, mothers[mother].at)] if mother is not None and mothers[mother].left > 0 else [] if mother is not None else [(r, field.door[r, i]) for r, i in plan.doors_of(g)]
                for r, at in where:
                    packs.append(Pack(kind, r, at, g["burst"] * heads, g["must"] if field.kinds[kind]["boss"] else None, now, plan.percent(g, level) / 100))
            q[2] -= STEP
        # 걷기
        for q in packs:
            if q.fresh:
                q.fresh = False
                continue
            k = field.kinds[q.kind]
            q.at += k["speed"] * STEP * 2
            size = len(field.tracks[q.road])
            if q.at >= size:
                if plan.roads[q.road]["loop"]:
                    q.at -= size
                else:
                    lives -= k["leak"] * q.n
                    if k["again"]:
                        q.at = 0
                    else:
                        q.n = 0
                    if immortal:
                        lives = max(lives, 1)
        # 쏘기
        crowd = collections.Counter()
        for q in packs:
            crowd[q.road, int(q.at) >> 2] += q.n
        bosses = [q for q in packs if field.kinds[q.kind]["boss"]]
        first = bosses + [q for q in packs if not field.kinds[q.kind]["boss"]] if bosses else packs      # 잘하는 사람일수록 여러 유닛이 보스부터 쏜다
        for c in crew:
            before = c.kills
            for j, a in enumerate(c.army):
                role, table, count = a[:3]
                left = {}
                for q in first if j % 10 < 3 + 6 * skill else packs:
                    if q.n <= 0 or not table[q.road][int(q.at)]:
                        continue
                    air = field.kinds[q.kind]["air"]
                    g = field.gun[role, air]
                    if not g:
                        continue
                    if not left:
                        left["shots"] = count * eff * field.chase[role] * STEP * FPS / g["cooldown"]
                    near = crowd[q.road, int(q.at) >> 2]
                    many = 1 + min(near - 1, g["splash"] / 32 * near * .5) * .7 if g["splash"] and near > 1 else 1
                    one = field.hit(role, q.kind, c.level[g["line"]], q.soft)
                    if not one:
                        continue
                    dead = min(q.n, left["shots"] * one * many)
                    left["shots"] -= dead / one / many
                    q.n -= dead
                    c.kills += dead
                    c.got[q.kind] += dead
                    team[q.kind] += dead
                    prize = field.kinds[q.kind]["prize"]
                    if q.n <= .001:
                        q.n = 0
                        if field.kinds[q.kind]["boss"]:
                            ages[q.kind].append((now - q.born, plan.clock(wave - 1) * TICK))
                        if prize:
                            for other in crew if not plan.each else (c,):
                                other.get(prize)
                    if left["shots"] <= .001:
                        break
            for m in mothers:
                m.shoot(c, field, eff)
            kills += c.kills - before
            for every, low, upto, give in field.pays:
                a, b = int(min(c.paid, upto) // every), int(min(c.kills, upto) // every)
                for m in range(a + 1, b + 1):
                    if m * every >= low:
                        c.get(give)
            for x in d["income"]["tolls"]:
                if c.paid < x["kills"] <= c.kills:
                    c.ore, c.gas = max(0, c.ore - x.get("ore", 0)), max(0, c.gas - x.get("gas", 0))
            for j, x in enumerate(d["income"]["packs"]):
                if j not in c.packs and all((c.got if plan.each else team)[f] > many - .5 for f, many in x["foes"].items()):
                    c.packs.add(j)
                    c.get(x["give"])
            c.paid = c.kills
        packs = [q for q in packs if q.n > 0]
        for i, x in enumerate(d["income"]["seconds"]):
            if wave or True:
                seconds[i] += STEP
                if seconds[i] >= x["every"]:
                    seconds[i] -= x["every"]
                    for c in crew:
                        c.get(x["give"])
        idle_ = d["income"]["idle"]
        for j, c in enumerate(crew) if idle_ else ():
            poor[j] = poor[j] + STEP if c.tok[idle_["token"]] < 1 and wave else 0
            if poor[j] >= idle_["seconds"]:
                poor[j], c.tok[idle_["token"]] = 0, c.tok[idle_["token"]] + 1
        # 벅찬 정도
        alive = sum(q.n for q in packs)
        ahead = max((max(0, q.at / len(field.tracks[q.road]) - field.start[q.road]) / (1 - field.start[q.road]) for q in packs if not plan.roads[q.road]["loop"]), default=0)
        danger = max(alive / limit if limit else 0, ahead)
        if wave:
            peaks[wave - 1] = max(peaks[wave - 1], danger)
        for c in crew:
            c.wait -= STEP
            if c.wait <= 0:
                c.wait = .5 + (1 - skill) * 4 * rng.random()
                c.spend(wave, now, danger)
            if c.lives:
                lives, c.lives = lives + c.lives, 0
            if c.bombs and danger > .5:
                c.bombs = 0
                packs = [q for q in packs if field.kinds[q.kind]["boss"]]
            if c.weak and danger > .5:
                for q in packs:
                    if not field.kinds[q.kind]["boss"]:
                        q.n *= .5 + c.weak / 200
                c.weak = 0
            if c.build and not c.lazy:
                c.build.step(STEP, max(1, wave), danger)
        if log is not None and int(now / STEP) % 20 == 0:
            log.append((round(now), wave, round(alive), round(lives, 1), round(kills), [(round(c.ore), dict(+c.tok), dict(c.have()), dict(+c.level)) for c in crew[:1]]))
        # 끝
        if immortal:
            continue_ = True
        else:
            if limit and alive >= limit:
                full += STEP
                if full > lose["grace"]:
                    return done(False, "쌓임")
            else:
                full = 0
            if lose["lives"] and lives <= 0:
                return done(False, "라이프")
        idle = wave == last and not any(q[1] for q in queues)
        by = win["by"]
        late = [i for i, _k, _g, _f in plan.boss_groups()]
        if "clear" in by and idle and not packs:
            return done(True, "다 잡음")
        if "boss" in by and late and wave > late[-1] and not any(field.kinds[q[0]["foes"][0]]["boss"] and q[1] for q in queues) and not any(field.kinds[q.kind]["boss"] for q in packs):
            return done(True, "보스 잡음")
        if "kills" in by and kills >= win["kills"] * heads:
            return done(True, "정한 수")
        if "mothers" in by and mothers and all(m.left <= 0 for m in mothers if m.row["hp"]):
            return done(True, "산란체 잡음")
    return done(False, "끝이 안 남")


def siege(field, c, b):
    """한 사람의 부대가 모두 이 보스 건물을 쏠 때의 초당 피해."""
    out, air = 0, field.p.stats[b["unit"]]["flyer"]
    for role, _t, n, *_c in c.army:
        g = field.gun[role, air]
        if g and not field.p.units[role]["posts"]:
            one = max(.5, (g["damage"] + field.p.bonus(g) * c.level[g["line"]] - b.get("armor", 0)) * DAMAGE.get(g["type"], (1, 1, 1))[2])
            out += n * one * g["hits"] / g["cooldown"] * FPS
    return out


PARTY = 1 / 3                                              # 저마다 부대의 이만큼을 보스에게 보낸다고 본다. 나머지는 길을 지킨다


def raid(field, runs, people):
    """보스 건물마다 [걸리는 초, 주어진 초]. 여럿이면 저마다 부대의 1/3 을, 혼자면 반을 보낸다. 사람이 많으면 보스도 여러 채다."""
    p, out = field.p, []
    for j, b in enumerate(p.arena.get("bosses", [])):
        rows = [r["force"][j] for r in runs if j in r["force"]]
        mean = sum(rows) / len(rows) if rows else 0
        out.append([b["hp"] * p.bosses_at(people) / (mean * (PARTY if people > 1 else .5) * people + 1e-9), sum(p.clock(i - 1) for i in range(b["from"], b["until"] + 1)) * TICK])
    return out


class Mother:
    def __init__(self, field, row, times=1):
        self.times = times                                 # 몇 번 떨어뜨려야 하나
        self.row, self.road, self.at = row, row["road"] - 1, float(field.door[row["road"] - 1, row["from"] - 1])
        self.size, self.left, self.gone = len(field.tracks[self.road]), 1.0, None
        self.speed = speed(field.p.stats[row["unit"]]) * STEP * 2 * (-1 if row["back"] else 1)
        self.air, self.body = field.p.stats[row["unit"]]["flyer"], field.p.stats[row["unit"]]["size"]

    def step(self, _now):
        self.at = (self.at + self.speed) % self.size

    def shoot(self, c, field, eff):
        """잡을 수 있는 산란체는 닿는 유닛이 셋에 하나꼴로 골라 쏜다고 본다."""
        if not self.row["hp"] or self.left <= 0:
            return
        for role, table, count, *_x in c.army:
            g = field.p.weapon(role, self.air)
            if g and table[self.road][int(self.at)]:
                one = max(.5, (g["damage"] + field.p.bonus(g) * c.level[g["line"]] - self.row["armor"]) * DAMAGE.get(g["type"], (1, 1, 1))[self.body - 1]) * g["hits"]
                self.left -= count * eff * .35 * STEP * FPS / g["cooldown"] * one / self.row["hp"]
        if self.left <= 0:
            c.get(self.row["prize"])
            self.times -= 1
            self.left = 1.0 if self.times else 0


def mothers_of(field, times=1):
    return [Mother(field, m, times) for m in field.p.mothers]


Player.build = None


# --- 난이도 ---

def wins(field, skill, mode=0, tries=None, **how):
    """이 솜씨로 반 넘게 이기나. 뽑기가 있으면 판마다 많이 달라 여러 판을 본다."""
    tries = tries or (3 if field.p.build else 7)
    won = 0
    for seed in range(tries):
        won += play(field, skill, seed, mode, **how)["won"]
        if won * 2 > tries or (won + tries - seed - 1) * 2 < tries:
            break
    return won * 2 > tries


def needed(field, mode=0, tries=None, **how):
    """반 넘게 이기는 가장 낮은 솜씨(0~1). 아무리 잘해도 지면 1.05."""
    if not wins(field, 1, mode, tries, **how):
        return 1.05
    low, high = -.02, 1.0
    while high - low > .04:
        mid = (low + high) / 2
        low, high = (low, mid) if wins(field, max(0, mid), mode, tries, **how) else (mid, high)
    return max(0, high)


def crowds(p):
    """재 볼 사람 수: 혼자, 절반, 가득."""
    return sorted({1, (p.people + 1) // 2, p.people})


def word(v):
    return "못 이김" if v > 1 else f"{v:.2f}"


def judge(field, quick=False):
    """(거절할 것, 알릴 것, 보고). 고른 난이도와 길이에 맞는지 본다."""
    p, bad, look, text = field.p, [], [], []
    seeds, tries = (0, 1), 1 if quick else None
    hard = []
    for m, level in enumerate(p.levels):
        low, high = BANDS[level["level"]]
        v = needed(field, m, tries)
        hard.append(v)
        name = f"난이도 {level['name']}" if level["name"] else "이 맵"
        text.append(f"{name}({level['level']}): 필요한 솜씨 {word(v)} (바라는 폭 {low}~{high})")
        if v > high + .02:
            r = play(field, high, 0, m)
            bad.append(f"{name}: {level['level']} 보다 어렵습니다(필요한 솜씨 {word(v)}, 바라는 폭 {low}~{high}). 솜씨 {high} 이면 {r['wave']}라운드 {r['seconds']:.0f}초에 집니다({r['why']}). --tune 으로 체력을 맞추거나, 그 라운드의 count 를 줄이거나, 앞에서 받는 것을 늘리세요")
        elif v < low - .02:
            bad.append(f"{name}: {level['level']} 보다 쉽습니다(필요한 솜씨 {word(v)}, 바라는 폭 {low}~{high}). --tune 으로 체력을 맞추거나 count 를 늘리거나, 지는 수를 낮추세요")
    if p.heads and not p.fixed or field.share > 1:      # 몇 명이 하든 고른 난이도여야 한다
        for m, level in enumerate(p.levels):
            low, high = BANDS[level["level"]]
            rows = {n: needed(field, m, tries, people=n) for n in crowds(p)}
            text.append("  사람 수마다 필요한 솜씨: " + ", ".join(f"{n}명 {word(v)}" for n, v in rows.items()))
            for n, v in rows.items():
                if not low - .1 <= v <= high + .08:
                    bad.append(f"options.headcount: {n}명이 하면 필요한 솜씨가 {word(v)} 라 고른 난이도({low}~{high})에서 벗어납니다. --tune 으로 맞추거나 그 인원의 % 를 고치세요")
            if rows[1] < rows[p.people] - .2:
                bad.append(f"options.headcount: 혼자({word(rows[1])})가 가득 찼을 때({word(rows[p.people])})보다 쉽습니다. 여럿일 때의 % 를 줄이세요")
    top = min(.97, hard[0] + .2)
    good = next((r for r in (play(field, top, seed, 0) for seed in range(7)) if r["won"]), None) or play(field, 1, 0, 0)
    mins, (a, b) = good["seconds"] / 60, p.d["target"]["minutes"]
    text.append(f"이기는 판의 길이 {mins:.1f}분, 가장 벅찬 때 " + " ".join(f"{x:.0%}" for x in good["peaks"]))
    if not a <= mins <= b:
        bad.append(f"한 판이 {mins:.1f}분입니다. target.minutes 는 {a}~{b}분입니다. 라운드의 seconds 나 수를 고치거나 target.minutes 를 맞추세요")
    import bake
    own = max(sum(c.have().values()) + sum(c.tok.values()) + (c.build.men + c.build.gasmen + sum(c.build.built.values()) + 10 if c.build else 0) for c in good["crew"])
    full = len(bake.layout(p, field.g)) + p.crowd() * len(p.lanes) + own * p.people
    text.append(f"{p.people}명이 다 앉고 적이 가장 많을 때의 유닛 {full:.0f}기(게임의 한도 1700)")
    if full > 1650:
        bad.append(f"{p.people}명이 다 앉으면 맵의 유닛이 {full:.0f}기까지 늘어 게임의 한도(1700)에 걸립니다. lose.pile 이나 한꺼번에 나오는 적을 줄이세요")
    if play(field, 1, 0, 0, lazy=True)["won"]:
        bad.append("아무것도 안 해도 이깁니다. 지는 수를 낮추거나 적을 늘리세요")
    if len(p.lanes) == 1 and field.people > 1:
        alone = play(field, 1, 0, 0, people=1)["won"]
        text.append("혼자서 아주 잘하면: " + ("깰 수 있음" if alone else "못 깸"))
        if not alone:
            look.append("혼자서는 아주 잘해도 모의로는 못 깹니다. 시작과 진행은 되고 끝에는 집니다")
    for k, b in enumerate(p.arena.get("bosses", [])):
        rows = {n: raid(field, [good], n)[k] for n in crowds(p)}
        have = next(iter(rows.values()))[1]
        text.append(f"  보스 건물 {b['name']}: 주어진 시간 {have:.0f}초. " + ", ".join(f"{n}명이면 {p.bosses_at(n)}채 {r[0]:.0f}초" for n, r in rows.items()))
        need = max(r[0] for r in rows.values())
        if need > have * .97:
            bad.append(f"arena.bosses {b['name']}: 체력이 많아 시간 안에 못 부숩니다({need:.0f}초 걸리는데 {have:.0f}초). --tune 으로 맞추거나 hp 를 줄이세요")
    if p.unsure():
        look.append(f"모의가 재지 못해 뺀 것: {', '.join(p.unsure())}. 난이도는 이것 없이 잰 것이라 실제로는 더 쉽거나(쓰는 쪽) 더 바쁠 수 있습니다")
    if "pick" in p.race:
        for race in p.races:
            p.__dict__["all_race"] = race
            text.append(f"  모두 {race} 를 고르면: {word(needed(field, 0, 3))}")
        p.__dict__.pop("all_race")
    for i in sorted({2, len(p.waves) // 2, len(p.waves) - 1}):
        one, rows = good["crew"][0], collections.defaultdict(list)
        v = one.values(i)
        for pad in p.offers:
            (k, n), = p.cost(pad, i).items()
            if not n or pad["trade"] or pad["own"]:
                continue
            outs = outcomes(pad)
            rows[k].append((sum(m * v["worth"](g) for m, g, _b in outs) / sum(r[0] for r in outs) / n, pad["id"]))
        if rows:
            text.append(f"{i}라운드에 같은 값으로 얻는 힘(가장 나은 것이 100): " + " / ".join(f"{p.name(k) if k != 'ore' else '미네랄'} " + ", ".join(f"{name} {g / (max(x[0] for x in got) or 1) * 100:.0f}" for g, name in got) for k, got in rows.items()))
    for needs, rows in field.recipes:                  # 합친 것이 재료보다 세야 합친다. 재료는 다음 조합까지 쳐 준다
        v, last = Player(field, 1, 1, random.Random(0)).values(len(p.waves) - 1), " + ".join(f"{p.name(k)} {n}" for k, n in needs.items())
        out = sum(n * v["worth"](g) for n, g, _b in rows) / sum(r[0] for r in rows)
        have = sum(n * v["fight"].get(k, 0) for k, n in needs.items())
        if any(p.units[k]["spells"] for _n, g, _b in rows for k in g or {} if k in p.units):
            continue                                   # 마법을 쓰는 유닛의 힘은 재지 못한다
        if out < have * .95:
            bad.append(f"merge.rules: {last} 을 합치면 도리어 약해집니다(재료의 {out / have:.0%}). 결과의 power 를 올리거나 재료를 줄이세요")
        elif have and out < have * 1.15:
            look.append(f"merge.rules: {last} 을 합쳐도 재료의 {out / have:.0%} 라 잘 안 합칩니다")
    used = collections.Counter()
    for seed in seeds:
        for c in play(field, min(1, hard[0] + .15), seed, 0)["crew"]:
            used.update(c.bought)
    for pad in p.pads:
        if not used[pad["id"]] and not pad["own"] and not pad["trade"] and not any(x in ("lives", "bomb", "weaken") or x.startswith("mana ") or x in p.units and p.units[x]["spells"] for _n, g, _b in outcomes(pad) for x in g or {}):
            look.append(f"pads.{pad['id']}: 모의에서 아무도 안 썼습니다. 값을 내리거나, 이것이 나은 때를 만드세요")
    ways = [(f"{pad['name']}만 사기", {"only": {pad["id"]}}) for pad in p.pads if "ore" in pad["pay"] or not p.d["runner"]]
    ways += [("강화 안 하기", {"upgrades": False})] * bool(p.lines) + [("안 합치기", {"merges": False})] * bool(field.recipes)
    top_mode = max(range(len(p.levels)), key=lambda m: p.levels[m]["hp"])
    for name, how in ways if not quick else ():
        v = needed(field, top_mode, 3, **how)           # 고를 수 있으면 가장 어려운 것에서 본다. 쉬운 것은 무엇을 해도 깨진다
        text.append(f"  {name}: {word(v)}")
        if v < BANDS[p.levels[top_mode]["level"]][0] - .1:
            bad.append(f"{name}: 이것만 해도 바라는 난이도보다 훨씬 쉽습니다(필요한 솜씨 {word(v)}). 그 비콘이 주는 것을 줄이거나 값을 올리고, 안 듣는 적을 넣으세요")
        if v <= hard[top_mode] + .04 and v < 1:
            look.append(f"{name}: 이것만으로도 똑같이 이깁니다({word(v)}). 고를 맛을 바라면 그것이 안 듣는 적을 넣거나 값을 올리세요")
    return bad, look, text


def tune(field, rounds=5, say=print):
    """적의 체력만 옮긴다. 먼저 라운드마다의 press 에 모양을 맞추고, 다음에 모두 같은 배수로 고른 난이도에 옮긴다. plan.foes 를 고친다."""
    p = field.p
    top = max(range(len(p.levels)), key=lambda m: p.levels[m]["hp"])      # 체력이 100% 인 가장 어려운 난이도에 맞추고, 나머지는 체력 비율로 맞춘다
    goal = sum(BANDS[p.levels[top]["level"]]) / 2

    def put(k, hp):
        p.foes[k]["hp"] = field.kinds[k]["hp"] = max(1, round(hp))
        field.fresh()

    bosses = [k for k, f in p.foes.items() if f["boss"]]
    big = [m for m in p.mothers if m["hp"]]

    def scale(times, base):
        for k, hp in base.items():
            put(k, hp * times)

    def giants():
        """보스와 산란체는 버티는 시간으로 따로 맞춘다. 떼와 함께 옮기면 보스 하나 때문에 떼가 시시해진다."""
        for _ in range(3):
            runs = [play(field, goal + .05, s, top, immortal=True) for s in (0, 1, 2)]
            for k in bosses:
                rows = [a / b for x in runs for a, b in x["ages"].get(k, [])]
                hold = .62 if any(g["must"] == "lose" for *_x, g, f in p.boss_groups() if f == k) else .8      # 못 잡으면 지는 보스는 조금 일찍 쓰러지게
                put(k, p.foes[k]["hp"] * (max(.5, min(1.8, hold / (sum(rows) / len(rows) + .01))) if rows else .5))
            for b, (need, have) in zip(p.arena.get("bosses", []), raid(field, runs, 1)):      # 혼자 부대의 반을 보내도 시간 안에 부서지게
                b["hp"] = max(1, round(b["hp"] * max(.05, min(20, have * .8 / need))))
            for m in big:
                mean = sum(x["fell"][m["id"]] for x in runs) / len(runs)
                m["hp"] = field.kinds[f"산란체 {m['id']}"]["hp"] = max(1, round(m["hp"] * max(.5, min(1.8, .7 / mean))))
                field.fresh()

    def fit(lo, hi, turns, whole=False):
        """goal 만큼 하는 사람이 반쯤 이기는 배수를 찾는다."""
        base, ships = {k: f["hp"] for k, f in p.foes.items() if whole or k not in bosses}, [m["hp"] for m in big]
        for _ in range(turns):
            mid = math.sqrt(lo * hi)
            scale(mid, base)
            for m, hp in zip(big if whole else (), ships):
                m["hp"] = field.kinds[f"산란체 {m['id']}"]["hp"] = max(1, round(hp * mid))
            lo, hi = (mid, hi) if wins(field, goal, top) else (lo, mid)
        scale(lo, base)
        for m, hp in zip(big if whole else (), ships):
            m["hp"] = field.kinds[f"산란체 {m['id']}"]["hp"] = max(1, round(hp * lo))
        return lo
    giants()
    times = fit(.1, 10, 8)
    say(f"모두 x{times:.2f}")
    for turn in range(rounds if any(w["press"] is not None for w in p.waves) else 0):
        peaks = [play(field, goal + .05, s, top, immortal=True)["peaks"] for s in (0, 1)]
        pull = collections.defaultdict(list)
        for i, w in enumerate(p.waves):
            total = sum(p.born(i, g) * p.foes[f]["hp"] * g["hp"] / len(g["foes"]) for g in w["groups"] for f in g["foes"]) or 1
            for g in w["groups"]:
                for f in g["foes"]:
                    have = sum(x[i] for x in peaks) / len(peaks)
                    if w["press"] is not None:
                        pull[f].append((p.born(i, g) * p.foes[f]["hp"] * g["hp"] / len(g["foes"]) / total, (w["press"] + .05) / (have + .05)))
        for f, rows in pull.items():
            if f in bosses:
                continue
            mean = math.exp(sum(a * math.log(b) for a, b in rows) / sum(a for a, _b in rows))
            put(f, p.foes[f]["hp"] * max(.6, min(1.6, mean ** .6)))
        giants()
        times = fit(.5, 2, 5)
        say(f"{turn + 1}번째: 모양을 맞추고 모두 x{times:.2f}, 벅찬 때 " + " ".join(f"{sum(x[i] for x in peaks) / len(peaks):.0%}" for i in range(len(p.waves))))
    say(f"마지막으로 보스까지 함께 x{fit(.5, 2, 6, True):.2f}")
    low, high = BANDS[p.levels[top]["level"]]
    for _ in range(8):                                     # 뽑기 운이 큰 맵은 한 번에 안 맞는다. 잰 솜씨가 폭 안에 들 때까지 조금씩 옮긴다
        v = needed(field, top)
        if low + .02 <= v <= high - .02:
            break
        step = (.75 if v > high + .15 else .9) if v > high - .02 else 1.25 if v < low - .1 else 1.1
        scale(step, {k: f["hp"] for k, f in p.foes.items()})
        say(f"필요한 솜씨 {word(v)} 라 모두 x{step}")
    if p.heads and not p.each and not p.fixed:      # 절반과 가득일 때 같은 솜씨로 반쯤 이기는 적의 수를 찾고, 사이는 잇는다
        known, table = {1: 100}, p.heads
        for n in crowds(p)[1:]:
            lo, hi = max(known[max(known)] * 1.05, 60 * n), 150 * n      # 적이 늘면 킬로 버는 것도 늘어 모의는 끝없이 버틴다고 본다. 사람 수의 1.5배에서 멈춘다
            for _ in range(7):
                table[n - 1] = round(math.sqrt(lo * hi))
                lo, hi = (table[n - 1], hi) if wins(field, goal, top, people=n) else (lo, table[n - 1])
            known[n] = table[n - 1] = round(lo)
            say(f"{n}명: 혼자일 때의 {known[n]}%")
        for a, b in zip(sorted(known), sorted(known)[1:]):
            for n in range(a + 1, b):
                table[n - 1] = round(known[a] * (known[b] / known[a]) ** (math.log(n / a) / math.log(b / a)))
    for m, level in enumerate(p.levels):
        if m != top:
            lo, hi, aim = 10, 100, sum(BANDS[level["level"]]) / 2
            while hi - lo > 3:
                level["hp"] = (lo + hi) // 2
                lo, hi = (level["hp"], hi) if wins(field, aim, m) else (lo, level["hp"])
            level["hp"] = lo
            low, high = BANDS[level["level"]]
            for _ in range(5):
                v = needed(field, m)
                if low - .02 < v <= high - .02:
                    break
                level["hp"] = lo = max(5, min(100, round(level["hp"] * (.92 if v > high - .02 else 1.08))))
            say(f"난이도 {level['name']}: 체력 {lo}%")
