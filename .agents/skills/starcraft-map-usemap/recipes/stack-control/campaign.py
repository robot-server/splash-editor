"""한 사람이 처음부터 끝까지 가 보는 모의. 사는 방식과 손놀림을 바꿔 가며 견주고, 기준에 못 미치면 까닭을 적는다."""
from __future__ import annotations

import collections
import concurrent.futures as pool
import math
import random
import statistics

import army
import design

# 설계가 고른 난이도마다: 잘 고르고 손놀림이 보통인 사람이 끝까지 가는 비율, 어택땅만 하는 사람의 위쪽 끝, 잘하는 사람의 아래쪽 끝.
# 앞의 것과 맨 뒤의 것은 어긋나면 거절하고, 나머지는 알려 준다. 근거는 NOTES 의 "난이도와 품질"에 있다
GOAL = {"쉬움": ((.75, 1.), 1., .8), "보통": ((.4, .9), .35, .5), "어려움": ((.12, .55), .15, .3), "아주 어려움": ((0., .25), .05, .06)}
MONO_UNIT, MONO_RACE = .12, .25      # 한 유닛만, 한 종족만 살 때 이 아래. 쉬움에서는 알리기만 한다
BLIND = .25                          # 아무거나 살 때는 잘 고를 때보다 이만큼 낮다
HURT = (.06, .06)                    # 초반에 많이 잃은 사람: 끝까지 가는 비율이 이 위이고, 안 잃은 사람보다 이만큼 낮다
REACH = .7                           # 초반에 많이 잃은 사람의 절반은 전체 라운드의 이만큼까지는 간다
SECONDS = (4, 130)                   # 라운드 싸움 시간의 가운데 값


class Side:
    """한 사람의 부대, 가스, 강화."""

    def __init__(self, d: dict):
        self.d, self.gas, self.ups = d, d["start_gas"], {l: up["start"] for l, up in d["lines"].items() if up["start"]}
        self.army: list[army.One] = []
        self.bought, self.passes, self.healed, self.hired = {}, 0, 0, 0
        self.got = frozenset(x for x, price in d["extras"].items() if not price)
        self.gain((k, n) for k, n in d.get("start_units", []) if not army.unmeasured(d["units"][k]["unit"]))

    def spec(self, key: str) -> dict:
        own, row = self.d["units"][key], army.stats()[self.d["units"][key]["unit"]]
        g = army.guns(own["unit"])
        gun = g.get("ground") or g.get("air")
        at = (self.ups.get(gun["ground_dmg_upgrade"], 0) if gun else 0, self.ups.get(row["armor_upgrade"], 0), self.ups.get(15, 0) if own["unit"].startswith("Protoss") else 0)
        memo = self.d.setdefault("_specs", {})
        if (key, *at, self.got) not in memo:
            memo[key, *at, self.got] = dict(army.spec(own["unit"], own, True, *at[:2], self.got, at[2]), key=key)
        return memo[key, *at, self.got]

    def refresh(self) -> None:
        """강화한 만큼 있던 유닛도 세진다."""
        for u in self.army:
            u.s = self.spec(u.s["key"])

    def seats(self, race: str) -> float:
        return sum(army.stats()[u.s["name"]]["supply"] / 2 for u in self.army if u.s["name"].lower().startswith(race))

    def can(self, key: str) -> bool:
        """비콘으로 사는 것은 게임이 인구를 안 본다."""
        c = self.d["cost"][key]
        old = self.base(c)
        if old and not any(u.s["name"] == old for u in self.army):
            return False
        return c["price"] <= self.gas and (not c["race"] or self.seats(c["race"]) + c["supply"] <= self.d["room"][c["race"]])

    def base(self, c: dict) -> str | None:
        """건물에서 사는 것 가운데 다른 유닛이 변해서 되는 것(뮤탈이 가디언으로)의 본디 유닛."""
        return army.GOODS[self.d["units"][c["units"][0][0]]["unit"]].get("from") if c["race"] else None

    def buy(self, key: str) -> None:
        c = self.d["cost"][key]
        if old := self.base(c):                       # 가장 다친 것을 바꾼다. 변하면 체력이 가득 찬다
            self.army.remove(min((u for u in self.army if u.s["name"] == old), key=lambda u: u.hp))
        self.gas -= c["price"]
        self.bought[key] = self.bought.get(key, 0) + 1
        self.gain(c["units"])

    def gain(self, units) -> None:
        self.army += [army.One(self.spec(k)) for k, n in units for _ in range(n)]

    def learn(self, name: str) -> None:
        self.gas -= self.d["extras"][name]
        self.got |= {name}

    def spend(self, what) -> None:
        {"good": self.buy, "line": self.improve, "extra": self.learn}[what[0]](what[1])

    def price(self, line: int) -> int | None:
        up, lv = self.d["lines"][line], self.ups.get(line, 0)
        return up["price"] + up["more"] * lv if lv < up["max"] else None

    def improve(self, line: int) -> None:
        self.gas -= self.price(line)
        self.ups[line] = self.ups.get(line, 0) + 1

    def rest(self) -> None:
        cure = 0.
        for u in self.army:
            u.sh = min(u.s["sh"], u.sh + .65 * army.REST)
            if u.s["zerg"]:
                u.hp = min(u.full, u.hp + .37 * army.REST)
            if u.s["heal"]:
                u.juice = min(400, u.juice + 1.4 * army.REST)
                cure += u.juice
        for u in self.army:
            if u.s["flesh"] and cure > 0:
                gain = min(u.full - u.hp, cure)
                u.hp += gain
                cure -= gain


def waves_of(d: dict, n: int) -> list[tuple]:
    """army.fight 이 받는 꼴의 적: [(앞 무리 뒤 몇 초, [(값, 수, 나오는 자리, 서 있는가)])]"""
    memo = d.setdefault("_foes", {})
    if n not in memo:
        one = lambda f: (army.spec(d["units"][f["unit"]]["unit"], d["units"][f["unit"]], False), f["count"], d["gates"][f.get("gate", "foe")], f.get("move") == "stand")
        memo[n] = [(after, [one(f) for f in group]) for after, group in design.waves(d["rounds"][n])]
    return memo[n]


def foes_of(d: dict, n: int) -> list[tuple[dict, int]]:
    return [row[:2] for _, group in waves_of(d, n) for row in group]


# --- 무엇을 살지 어림하기 ---

_PAIR: dict = {}


def _pair(a: dict, b: dict) -> tuple | None:
    """a 하나가 b 하나를 잡는 빠르기(제 체력만큼 깎는 양/프레임)와, 여럿에게 튀는가. 못 때리면 None."""
    key = id(a), id(b)
    if key not in _PAIR:
        gun = a["guns"][b["fly"]]
        if gun is not None and a["siege"] and not b["fly"]:
            gun = a["siege"]
        rate = None
        if gun is not None:
            rate = (b["hp"] + b["sh"]) / (b["sh"] / (max(.5, gun[0] - b["guard"]) * gun[1]) + b["hp"] / army.bite(gun, b)) / gun[3], gun is a["siege"] or bool(a["splash"])
        _PAIR[key] = (rate, a, b)                    # 유닛 값을 함께 쥐고 있어야 id 가 되쓰이지 않는다
    return _PAIR[key][0]


def strength(mine: list[tuple[dict, float]], foes: list[tuple[dict, int]]) -> float:
    """둘이 부딪칠 때 우리 쪽이 얼마나 나은가(로그). 사람이 머릿속으로 하는 상성 셈에 해당한다."""
    def rate(a_side, b_side, kite):
        """b 를 다 잡는 데 걸리는 시간의 역수."""
        work = [n * (b["hp"] + b["sh"]) for b, n in b_side]
        total = sum(work) or 1
        cap = [0., 0., 0.]                           # 땅만, 하늘만, 둘 다
        for a, n in a_side:
            ground, sky = a["guns"][0] is not None, a["guns"][1] is not None
            if not ground and not sky:
                continue
            got = weight = 0.
            for (b, m), w in zip(b_side, work):
                pair = _pair(a, b)
                if pair:
                    got += w * pair[0] * (1 + .35 * min(m - 1, 4) if pair[1] else 1)
                    weight += w
            if weight:
                cap[2 if ground and sky else 1 if sky else 0] += n * got / weight * (1.35 if kite and a["reach"] > 100 else 1.) * .85 ** a["lack"]
        air = sum(w for (b, _), w in zip(b_side, work) if b["fly"])
        land = total - air
        need = [total / (sum(cap) or 1e-9)]
        if air:
            need.append(air / (cap[1] + cap[2] or 1e-9))
        if land:
            need.append(land / (cap[0] + cap[2] or 1e-9))
        return 1 / max(need)
    if not any(a["reach"] for a, _ in mine):
        return -30.
    cure = sum(n for a, n in mine if a["heal"])
    flesh = sum(n for a, n in mine if a["flesh"] and not a["heal"])
    help_ = 1 + .5 * min(cure * 5, flesh) / (sum(n for _, n in mine) or 1)
    return max(-30., math.log(rate(mine, foes, True) / rate(foes, mine, False) * help_))


AHEAD = (1., .6, .35)                # 다음 라운드, 그다음, 그다음을 보는 무게


def allowed(d: dict, way: str) -> tuple[list, list, list]:
    """그 방식으로 살 수 있는 것, 강화, 업그레이드. way: smart, any, good:파는 것, race:종족, deep:강화에 쓰는 몫:종족."""
    kind, _, only = way.partition(":")
    only = only.rpartition(":")[2]
    goods = [k for k, c in d["cost"].items() if (kind in ("smart", "any") or not only or only in (k, c["race"])) and design.measured(d, c)]      # 마법 유닛과 일꾼은 힘을 몰라 안 산다
    used, names = {l for k in goods for l in d["cost"][k]["lines"]}, {d["units"][u]["unit"] for k in goods for u, _ in d["cost"][k]["units"]}
    return goods, [l for l in d["lines"] if l in used], [x for x, price in d["extras"].items() if price and army.EXTRAS[x][4] != "magic" and names & set(army.EXTRAS[x][2])]


def offers_of(side: Side, goods, lines, extras) -> list[tuple]:
    return [("good", k) for k in goods if side.can(k)] + \
           [("line", l) for l in lines if side.price(l) is not None and side.price(l) <= side.gas] + \
           [("extra", x) for x in extras if x not in side.got and side.d["extras"][x] <= side.gas]


def draft(side: Side, ahead: list, allow, rng, spread: float) -> list[tuple]:
    """상성 셈으로 가스를 쓰는 안 하나. spread 만큼 물건마다 좋아하는 정도를 흔들어 서로 다른 안이 나온다."""
    d, log = side.d, []
    taste = {k: math.exp(rng.uniform(-spread, spread)) for part in allow for k in part}
    for _ in range(60):
        offers = offers_of(side, *allow)
        if not offers:
            break
        count: dict = {}
        for u in side.army:
            count[u.s["key"]] = count.get(u.s["key"], 0) + (.5 + .5 * u.hp / u.full)

        def value(kind=None, what=None):
            have, ups, got = dict(count), dict(side.ups), side.got
            if kind == "good":
                for k, n in d["cost"][what]["units"]:
                    have[k] = have.get(k, 0) + n
            elif kind == "line":
                side.ups[what] = side.ups.get(what, 0) + 1
            elif kind == "extra":
                side.got = got | {what}
            mine = [(side.spec(k), c) for k, c in have.items()]
            side.ups, side.got = ups, got
            return sum(w * strength(mine, f) for w, f in ahead)
        base, best = value(), None
        for kind, what in offers:
            cost = d["cost"][what]["price"] if kind == "good" else d["extras"][what] if kind == "extra" else side.price(what)
            gain = (value(kind, what) - base) / cost * taste[what]
            if best is None or gain > best[0]:
                best = (gain, kind, what)
        if best[0] <= 0 and side.army:
            break
        what = best[1:] if best[0] > 0 else rng.choice([o for o in offers if o[0] == "good"] or offers)
        times = 1 + int(side.gas / d["cost"][what[1]]["price"] / 7) if what[0] == "good" else 1       # 많이 살 때는 몇 기씩 묶어 산다
        for _ in range(times):
            if what[0] != "good" or side.can(what[1]):
                side.spend(what)
                log.append(tuple(what))
    side.refresh()
    return log


def copy_of(side: Side) -> Side:
    new = Side(side.d)
    new.gas, new.ups, new.passes, new.got = side.gas, dict(side.ups), side.passes, side.got
    new.army = [army.One(u.s, u.hp, u.sh, u.juice) for u in side.army]
    return new


def worth(side: Side) -> float:
    """싸우고 남은 것의 값: 살아남은 유닛, 강화, 안 쓴 가스."""
    left = sum(side.d["value"].get(u.s["key"], max(side.d["value"].values())) * (.4 + .6 * u.hp / u.full) for u in side.army)
    return left + side.gas + sum(side.d["lines"][l]["price"] * n for l, n in side.ups.items()) + sum(side.d["extras"][x] for x in side.got)


PLANS = 6                            # 잘 고르는 사람이 라운드마다 머릿속으로 견주는 안의 수. 한 가지만 사는 사람은 고를 것이 적어 셋


def shop(side: Side, n: int, way: str, hand: float, rng) -> list[tuple]:
    """n 번째 라운드 앞에서 가스를 쓴다. 산 차례를 돌려준다. 아무거나 사는 사람 말고는 안 몇 개를 견줘 덜 잃는 것을 고른다."""
    d, log = side.d, []
    allow = allowed(d, way)
    if way == "any":
        while offers := offers_of(side, *allow):
            what = rng.choice(offers)
            side.spend(what)
            log.append(what)
        side.refresh()
        return log
    if way.startswith("deep") and allow[1] and n >= len(d["rounds"]) // 4:       # 부대를 갖춘 뒤로는 가스의 얼마를 늘 방어와 공격 강화에 몬다. 단계가 끝없이 열려 있으니 이 길이 너무 쉽지 않은지 본다
        left, lines = side.gas * (1 - float(way.split(":")[1])), sorted(allow[1], key=lambda l: l not in army.GUARD)
        while (cheap := [l for l in lines if (c := side.price(l)) is not None and side.gas - c >= left]):
            what = ("line", min(cheap, key=lambda l: side.ups.get(l, 0) + .5 * (l not in army.GUARD)))
            side.spend(what)
            log.append(what)
        side.refresh()
        allow = (allow[0], [], allow[2])
    ahead = [(w, foes_of(d, n + i)) for i, w in enumerate(AHEAD) if n + i < len(d["rounds"])]
    plans = []

    def test(trial):
        side_ = copy_of(trial)
        rest: list = []
        won = bool(side_.army) and army.fight(side_.army, waves_of(d, n), *d["field"], hand, rng, d["rules"]["limit"] or 240, rest)[0]
        return worth(side_) if won else -500 - .1 * sum(f.hp for f in rest)
    for k in range(PLANS if way == "smart" else 3):
        trial = copy_of(side)
        some = allow if k < 2 or len(allow[0]) < 3 else (rng.sample(allow[0], rng.choice((1, 1, 2, 3))), *allow[1:])      # 몇 가지로 몰아 사는 안도 견준다
        plan = draft(trial, ahead, some, rng, .9 if k else 0)
        have = collections.Counter(u.s["key"] for u in trial.army)
        after = strength([(trial.spec(key), c) for key, c in have.items()], ahead[1][1]) if len(ahead) > 1 and have else 0
        plans.append([test(trial) + 6 * after, plan, trial])
    plans.sort(key=lambda p: -p[0])
    if way == "smart":                               # 나아 보이는 둘은 한 번 더 붙여 본다
        for row in plans[:2]:
            row[0] = (row[0] + test(row[2])) / 2
    best = max(plans[:2], key=lambda p: p[0])
    for what in best[1]:
        side.spend(what)
    side.refresh()
    return log + best[1]


def spend_passes(side: Side, n: int, use: str) -> None:
    """선택 항목 치료권. use: heal(다치면 바로 치료), hire(모아서 용병만), mix(많이 다쳤을 때만 치료), none."""
    opt = side.d["options"].get("passes")
    if not opt or use == "none":
        return
    full = sum(u.full + u.s["sh"] for u in side.army) or 1
    lost = 1 - sum(u.hp + u.sh for u in side.army) / full
    line = {"heal": .08, "mix": .16}.get(use)
    if line and lost > line and side.passes >= opt["heal"]:
        side.passes -= opt["heal"]
        side.healed += 1
        for u in side.army:
            u.hp, u.sh = u.full, u.s["sh"]
    if use != "heal":
        while side.passes >= opt["hire"]:
            side.passes -= opt["hire"]
            side.hired += 1
            if not army.unmeasured(side.d["units"][opt["unit"]]["unit"]):
                side.army.append(army.One(side.spec(opt["unit"])))


def play(d: dict, way="smart", hand=.5, seed=0, hurt_at=None, use="mix", trace=None) -> dict:
    """끝까지 해 본다. hurt_at 이면 그 라운드를 깬 뒤 부대의 60% 를 잃는다."""
    rng, side = random.Random(f"{seed}-{way}-{hurt_at}"), Side(d)
    wide, far = d["field"]
    out = {"win": False, "round": 0, "seconds": [], "worst": [], "log": side.bought, "side": side, "crowd": {}}
    lives, n = d["rules"]["lives"], 0
    while n < len(d["rounds"]):
        bought = shop(side, n, way, hand, rng)
        spend_passes(side, n, use)
        won, before, seconds = False, len(side.army), 0.
        crowd = sum(army.bulk(u.s["name"]) for u in side.army) + sum(army.bulk(s["name"], True) * c for s, c in foes_of(d, n))
        out["crowd"][n] = max(crowd, out["crowd"].get(n, 0))             # 이 라운드에 게임의 유닛 칸을 몇 개 쓰는가
        if side.army:
            # 사람은 늘 똑같이 잘하지 않는다. 손놀림이 오르내리고, 여덟 판에 한 번쯤은 한눈을 판다
            now = max(0., min(.95, rng.gauss(hand, .15))) * (.25 if rng.random() < .12 else 1) if hand else 0.
            won, seconds = army.fight(side.army, waves_of(d, n), wide, far, now, rng, limit=d["rules"]["limit"] or 240)
        if len(out["seconds"]) == n:
            out["seconds"].append(seconds)
        if trace is not None:
            trace.append((n + 1, bought, before, len(side.army) if won else 0, seconds, side.gas))
        if not won:
            lives -= 1
            if not lives:
                return out
            side.gas += d["rules"]["retry_gas"]
            side.rest()
            continue
        n += 1
        out["round"] = n
        out["worst"].append(1 - len(side.army) / before)
        r = d["rounds"][n - 1]
        side.gas += r.get("gas", 0) + (d["pay"].get("flawless", 0) if len(side.army) == before else 0)
        if "kills" in d["pay"]:                       # 다 잡아야 깨니 점수는 늘 같다
            side.gas += sum(army.stats()[s["name"]]["destroy_score"] * c for s, c in foes_of(d, n - 1)) * d["pay"]["kills"]["gas"] // d["pay"]["kills"]["points"]
        side.passes += 1
        gift = r.get("reward", {})
        side.gain(gift.get("units", []))
        if gift.get("heal"):
            for u in side.army:
                u.hp, u.sh = u.full, u.s["sh"]
        if hurt_at == n:
            rng.shuffle(side.army)
            del side.army[max(1, round(len(side.army) * .4)):]
        side.rest()
    out["win"] = True
    return out


def _job(args) -> dict:
    d, way, hand, seed, hurt_at, use = args
    r = play(d, way, hand, seed, hurt_at, use)
    side = r.pop("side")
    r["got"], r["ups"], r["left"], r["healed"], r["hired"] = side.got, dict(side.ups), side.gas, side.healed, side.hired
    return r


def races(d: dict) -> list[str]:
    """한 종족만 사도 되는지 볼 종족. 한 종족만 파는 상점이면 볼 것이 없다."""
    got = list(dict.fromkeys(c["race"] for c in d["cost"].values() if c["race"] and design.measured(d, c)))
    return got if len(got) > 1 else []


def ways(d: dict) -> dict:
    """잴 것: 이름 -> (사는 방식, 손놀림, 많이 잃는 라운드, 치료권 쓰는 법)."""
    early = max(1, round(len(d["rounds"]) / 5))
    out = {"잘 고름, 보통": ("smart", army.HANDS["보통"], None, "mix"),
           "잘 고름, 잘함": ("smart", army.HANDS["잘함"], None, "mix"),
           "잘 고름, 어택땅": ("smart", army.HANDS["어택땅"], None, "mix"),
           "아무거나, 보통": ("any", army.HANDS["보통"], None, "mix"),
           f"{early}라운드 뒤 60% 잃음": ("smart", army.HANDS["보통"], early, "mix")}
    for race in races(d):
        out[f"{army.RACES[race]}만"] = (f"race:{race}", army.HANDS["보통"], None, "mix")
    for key, c in d["cost"].items():
        if design.measured(d, c) and any(army.guns(d["units"][u]["unit"]) for u, _ in c["units"]):
            out[f"{c['name']}만"] = (f"good:{key}", army.HANDS["보통"], None, "mix")
    if d["lines"]:                                   # 강화는 끝이 없다. 부대를 갖춘 뒤 가스의 40%, 70% 를 늘 강화에 쓰면 어떻게 되나
        for race in races(d) or [""]:
            for share in (".4", ".7"):
                out[f"{army.RACES.get(race, '')} 강화에 {float(share):.0%}".strip()] = (f"deep:{share}:{race}", army.HANDS["보통"], None, "mix")
    if d["options"].get("passes"):
        for use, what in (("none", "치료권 안 씀"), ("heal", "치료에만 씀"), ("hire", "용병에만 씀")):
            out[what] = ("smart", army.HANDS["보통"], None, use)
    return out


def survey(d: dict, games=24, workers=2, only=None, again=2) -> dict:
    """모든 방식을 재서 {이름: [판 결과]}. 기준 가까이에 걸린 것은 판을 늘려 다시 잰다."""
    todo, out = ways(d), {}
    d = {k: v for k, v in d.items() if k not in ("_specs", "_foes")}
    first = lambda name: games if name.startswith("잘 고름") or name.endswith("잃음") else max(8, games // 3)

    def limits(name):
        good = rate(out.get("잘 고름, 보통", [{"win": 1}]))
        if name == "잘 고름, 보통":
            return GOAL[d["level"]][0]
        if name == "잘 고름, 어택땅":
            return (GOAL[d["level"]][1],)
        if name == "잘 고름, 잘함":
            return (GOAL[d["level"]][2],)
        if name.endswith("잃음"):
            return HURT[0], good - HURT[1]
        if name == "아무거나, 보통":
            return good - BLIND,
        if name[:-1] in army.RACES.values():
            return MONO_RACE,
        return (MONO_UNIT,) if name.endswith("만") else ()

    with pool.ProcessPoolExecutor(workers) as ex:
        want = {name: first(name) for name in todo if not only or name in only}
        for _ in range(1 + again):
            jobs = [(name, (d, *todo[name][:2], seed, *todo[name][2:])) for name, n in want.items()
                    for seed in range(len(out.get(name, [])), n)]
            if not jobs:
                break
            for (name, _), r in zip(jobs, ex.map(_job, [j for _, j in jobs], chunksize=4)):
                out.setdefault(name, []).append(r)
            for name in want:
                n, p = len(out[name]), rate(out[name])
                near = 1.3 * math.sqrt(max(p * (1 - p), .06) / n)     # 이만큼은 운으로 흔들린다
                if n < 48 and any(abs(p - x) < near for x in limits(name)):
                    want[name] = min(48, n * 2)
    return out


def tune(d: dict, workers=2, games=6) -> str:
    """rounds 의 gas 를 모두 몇 배로 하면 어떻게 되는지. 셋이 함께 기준에 드는 줄을 고르면 된다."""
    names = [k for k in ways(d) if k.startswith("잘 고름") or k.endswith("잃음")]
    base = {k: v for k, v in d.items() if k not in ("_specs", "_foes")}
    grid = (.85, .93, 1., 1.08, 1.18)
    jobs = [(x, name, (dict(base, start_gas=round(d["start_gas"] * x), rounds=[dict(r, gas=round(r["gas"] * x)) if "gas" in r else r for r in d["rounds"]]),
                       *ways(d)[name][:2], seed, *ways(d)[name][2:])) for x in grid for name in names for seed in range(games)]
    got: dict = {}
    with pool.ProcessPoolExecutor(workers) as ex:
        for (x, name, _), r in zip(jobs, ex.map(_job, [j for *_, j in jobs], chunksize=4)):
            got.setdefault((x, name), []).append(r)
    out = ["가스     " + "   ".join(names) + f"   (끝까지 간 비율, {games}판씩이라 크게 흔들린다)"]
    for x in grid:
        out.append(f"x{x:<6g}" + "   ".join(f"{rate(got[x, n]):>{len(n) + 4}.0%}" for n in names))
    lost = collections.Counter(r["round"] + 1 for (x, n), rows in got.items() if n == names[0] for r in rows if not r["win"])
    out.append("잘 고르고도 진 라운드: " + (", ".join(f"{n}라운드 {c}번" for n, c in sorted(lost.items())) or "없음"))
    (low, high), plain, best = GOAL[d["level"]]
    out.append(f"{d['level']} 에서 바라는 것: 보통 {low:.0%}~{high:.0%}, 잘함 {best:.0%} 이상, 어택땅 {plain:.0%} 이하")
    return "\n".join(out)


def rate(rows: list[dict]) -> float:
    return sum(r["win"] for r in rows) / len(rows)


def table(d: dict, got: dict) -> str:
    out = ["방식                        끝까지   판   보통 어디까지"]
    for name, rows in got.items():
        out.append(f"{name:<24}{rate(rows):7.0%}{len(rows):6}   {statistics.median(r['round'] for r in rows):g}/{len(d['rounds'])}")
    main = got.get("잘 고름, 보통")
    if main:
        out.append("\n라운드마다 (잘 고름, 보통): 여기서 진 비율, 싸움 초, 잃은 비율")
        for n in range(len(d["rounds"])):
            here = [r for r in main if len(r["seconds"]) > n]
            if not here:
                break
            died = sum(r["round"] == n for r in here) / len(here)
            sec = statistics.median(r["seconds"][n] for r in here)
            lost = [r["worst"][n] for r in here if len(r["worst"]) > n]
            out.append(f"  {n + 1:2}  {died:4.0%}  {sec:4.0f}초  {statistics.mean(lost) if lost else 1:4.0%}")
        runs = [r for name in got if name.startswith("잘 고름") for r in got[name]]
        out.append("산 것(잘 고른 판의 평균): " + ", ".join(
            f"{d['cost'][k]['name']} {statistics.mean(r['log'].get(k, 0) for r in runs):.1f}" for k, c in d["cost"].items() if design.measured(d, c)))
        out.append("강화(평균 단계): " + ", ".join(
            f"{d['lines'][l]['name']} {statistics.mean(r['ups'].get(l, 0) for r in runs):.1f}" for l in d["lines"]))
        if any(price and army.EXTRAS[x][4] != "magic" for x, price in d["extras"].items()):
            out.append("업그레이드(산 비율): " + ", ".join(f"{x} {statistics.mean(x in r['got'] for r in runs):.0%}" for x, price in d["extras"].items() if price and army.EXTRAS[x][4] != "magic"))
        total = [sum(r["seconds"]) + 40 * len(r["seconds"]) for r in main if r["win"]]
        if total:
            out.append(f"한 판: 싸움과 고르는 시간(라운드마다 40초로 잡음)을 더해 {statistics.median(total) / 60:.0f}분쯤")
    return "\n".join(out)


def problems(d: dict, got: dict) -> tuple[list[str], list[str]]:
    """(거절할 것, 알려 줄 것). 고른 난이도와 다르거나 고를 것이 없는 맵만 거절한다."""
    out, look, main = [], [], got["잘 고름, 보통"]
    (low, high), limit, best = GOAL[d["level"]]
    good, plain, skilled = rate(main), rate(got["잘 고름, 어택땅"]), rate(got["잘 고름, 잘함"])
    dead = [r["round"] + 1 for r in main if not r["win"]]
    wall = max(set(dead), key=dead.count) if dead else None
    if good < low:
        out.append(f"'{d['level']}' 치고 너무 어렵습니다. 잘 골라도 {good:.1%} 만 끝까지 갑니다({low:.0%} 이상). 가장 많이 지는 곳은 {wall}라운드입니다. "
                   "rounds 의 그 적 수를 줄이거나 앞 라운드들의 gas 를 늘리세요")
    if good > high:
        out.append(f"'{d['level']}' 치고 너무 쉽습니다. 잘 고르면 {good:.1%} 가 끝까지 갑니다({high:.0%} 이하). 뒤쪽 라운드의 count 를 늘리거나 gas 를 줄이세요")
    if skilled < best:
        out.append(f"손놀림이 좋은 사람도 {skilled:.1%} 만 끝까지 갑니다('{d['level']}' 은 {best:.0%} 이상). 깰 길이 거의 없습니다")
    if plain > limit:
        look.append(f"어택땅만 해도 {plain:.1%} 가 끝까지 갑니다('{d['level']}' 은 {limit:.0%} 아래가 어울립니다). 쏘고 빠지면 덜 잃는 적(느린 근접, 사거리가 짧은 적)을 늘리면 내려갑니다")
    if skilled < good - .1:
        look.append(f"손놀림이 좋은 사람({skilled:.1%})이 보통({good:.1%})보다 못 갑니다. 피할 수 없는 적이 많습니다")
    blind = design.vague(d)
    if blind:                                        # 못 재는 것이 섞였으면 숫자가 어긋나도 막지 않는다
        look.append("난이도를 못 쟀습니다. 모의는 이런 것의 힘을 모릅니다: " + "; ".join(blind) + ". 아래 숫자는 이것을 하나도 안 쓰는 사람의 것이고, 적의 마법도 빠져 있습니다")
        look += [w + " (못 잰 것이 있어 알리기만 합니다)" for w in out]
        out.clear()
    any_ = rate(got["아무거나, 보통"])
    if any_ > good - BLIND and good > BLIND:
        look.append(f"아무거나 사도 {any_:.1%} 가 끝까지 갑니다. 라운드마다 약한 유닛이 뚜렷하면 고르는 맛이 커집니다")
    mono = out if d["level"] != "쉬움" and "mono" not in d["bend"] and not blind else look
    how = ". 사용자가 그런 맵을 바라면 그 말을 bend.mono 에 적으세요" if mono is out else ""
    for key, c in d["cost"].items():
        name = f"{c['name']}만"
        if name in got and rate(got[name]) > MONO_UNIT and len(d["cost"]) > 1:
            mono.append(f"{name} 사도 {rate(got[name]):.1%} 가 끝까지 갑니다({MONO_UNIT:.0%} 이하). shop.goods 의 price 를 올리거나, "
                        "그 유닛이 못 잡는 적을 넣거나, 인구를 줄이세요" + how)
    for race in races(d):                            # 원본은 인구가 넉넉해 한 종족으로 밀어도 된다. 그래서 알리기만 한다
        name = f"{army.RACES[race]}만"
        if rate(got[name]) > MONO_RACE:
            look.append(f"{name} 사도 {rate(got[name]):.1%} 가 끝까지 갑니다. 원본도 한 종족으로 밀 수 있습니다. 섞게 하고 싶으면 shop.supply.{race} 를 줄이세요")
    deep = {k: rate(rows) for k, rows in got.items() if " 강화에 " in " " + k}
    if deep and min(deep[k] for k in deep if k.endswith("70%")) > .9:
        look.append("가스의 70% 를 강화에만 써도 늘 깹니다. 방어만 올려도 안 죽는 것일 수 있습니다. 단계를 막지 말고 뒤 라운드에 한 방이 센 적과 방어가 있는 적을 넣으세요")
    late = next(k for k in got if k.endswith("잃음"))
    back, far = rate(got[late]), statistics.median(r["round"] for r in got[late]) / len(d["rounds"])
    if back < HURT[0] and good > .3 or far < REACH and d["level"] != "아주 어려움":
        look.append(f"{late} 사람은 {back:.1%} 만 끝까지 가고, 절반이 전체의 {far:.0%} 까지 갑니다. 되살아날 길을 넓히려면 초반에 많이 주는 라운드를 두거나, "
                    "바로 다음 라운드들을 덜 가파르게 하거나, rules.lives 를 늘리세요")
    if back > good - HURT[1] and good > HURT[1]:
        look.append(f"{late} 사람도 {back:.1%} 가 끝까지 갑니다(안 잃으면 {good:.1%}). 유닛을 아낀 보람이 적습니다")
    runs = [r for name in ("잘 고름, 보통", "잘 고름, 잘함", "잘 고름, 어택땅") for r in got[name]]
    idle = [c["name"] for key, c in d["cost"].items() if design.measured(d, c) and sum(r["log"].get(key, 0) > 0 for r in runs) < .15 * len(runs)]
    if idle:
        look.append(f"잘 고르는 사람이 거의 안 삽니다: {', '.join(idle)}. 값(price)을 내리거나 그 유닛이 답이 되는 라운드를 넣으세요")
    idle = [up["name"] for line, up in d["lines"].items() if sum(r["ups"].get(line, 0) > 0 for r in runs) < .1 * len(runs)]
    idle += [x for x, price in d["extras"].items() if price and army.EXTRAS[x][4] != "magic" and sum(x in r["got"] for r in runs) < .1 * len(runs)]
    if idle:
        look.append(f"거의 아무도 안 하는 강화: {', '.join(idle)}. 값을 내리거나 빼세요")
    for n in range(len(d["rounds"])):
        here = [r["seconds"][n] for r in main if len(r["seconds"]) > n]
        if len(here) >= 4 and not SECONDS[0] <= statistics.median(here) <= SECONDS[1]:
            look.append(f"{n + 1}라운드 싸움이 {statistics.median(here):.1f}초입니다")
    if d["rules"]["limit"] and any(statistics.median(x) > .8 * d["rules"]["limit"] for n in range(len(d["rounds"])) if (x := [r["seconds"][n] for r in main if len(r["seconds"]) > n])):
        look.append("시간 제한에 빠듯한 라운드가 있습니다. 적을 찾아 걷는 시간은 모의에 없으니 rules.limit 를 넉넉히 잡으세요")
    if d["options"].get("passes"):
        none, heal, hire = (rate(got[k]) for k in ("치료권 안 씀", "치료에만 씀", "용병에만 씀"))
        if good < none + .05:
            look.append(f"치료권을 써도({good:.1%}) 안 쓸 때({none:.1%})와 거의 같습니다. hire 를 줄이거나 용병을 세게 하세요")
        if abs(heal - hire) > .45:
            look.append(f"치료에만 쓸 때 {heal:.1%}, 용병에만 쓸 때 {hire:.1%} 로 한쪽이 늘 낫습니다")
    return out, look
