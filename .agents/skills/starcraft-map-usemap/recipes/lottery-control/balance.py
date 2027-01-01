"""한 판을 끝까지 여러 번 셈해, 설계가 고른 난이도에 맞는지와 긁을지 아낄지가 고민이 되는지 잰다.

싸움은 fight.py 의 어림이고, 여기서는 복권을 언제 몇 장 긁느냐를 정하는 사람을 흉내 낸다. 사람 수는 difficulty.people 로 잰다.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import math
import os
import random
import tempfile

import fight

HANDS = {"서툶": .25, "보통": .5, "잘함": .8}      # 손을 쓰는 정도
MARGINS = (.8, 1.1, 1.5, 2.)                    # 적의 몇 배만큼 모으고 시작하나. 가장 나은 것을 잘하는 사람으로 본다
PREP, CARD = 14, 2.2                            # 단계마다 읽고 움직이는 초, 한 장 긁는 데 드는 초
WAYS = {                                        # 견줄 버릇: (손, 고르는 법, 바꾸는 법, 업그레이드)
    "wise": (None, "match", "save", True),      # 이번 적을 보고 모자란 만큼만 긁는다. 보너스는 모아서 바꾼다
    "all": (None, "all", "now", True),          # 받는 대로 다 긁는다
    "blind": (None, "blind", "save", True),     # 적을 안 보고 늘 평균만큼 긁는다
    "change": (None, "match", "now", True),     # 보너스를 받는 대로 바꾼다
    "amove": (0., "match", "save", True),       # 어택땅만 한다
    "nolab": (None, "match", "save", False),    # 업그레이드를 안 산다
}
NAMES = {"all": "받는 대로 다 긁기", "blind": "적을 안 보고 긁기", "change": "보너스를 바로 바꾸기", "amove": "어택땅만", "nolab": "업그레이드 안 하기"}
SUPPORT = {"Terran Medic": .35, "Zerg Defiler": .5}    # 혼자서는 못 싸우는 유닛을 평균 유닛의 몇 몫으로 치나


# --- 설계에서 읽는 값 ---

def handout(d: dict, s: int, people: int = 1) -> int:
    """s 번째(0부터) 단계가 열릴 때 한 사람이 받는 복권. headcount 를 켠 맵만 사람 수에 따라 다르다."""
    key = "each" if s else "start"
    row = (d.get("headcount") or {}).get(key)
    return (row[people - 1] if row else d["tickets"][key]) + d["stages"][s].get("tickets", 0)


def comeback(d: dict) -> int:
    """목숨을 잃었을 때 더 받는 복권. 다음에 받는 것과 합쳐 처음 받은 장수만큼은 되어야 다시 해 볼 수 있다."""
    return max(0, d["tickets"]["start"] - d["tickets"]["each"])


def crowd(d: dict, stage: dict, foes: dict[str, int], people: int) -> dict[str, int]:
    """그 사람 수일 때의 적. headcount.foes 를 켰을 때만 는다: 혼자일 때 받는 복권의 몇 배를 나눠 주느냐에 grow 를 곱한다."""
    own = d.get("headcount") or {}
    if not own.get("foes") or people < 2:
        return dict(foes)
    row = own.get("each") or [d["tickets"]["each"]] * d["players"]
    more = row[people - 1] * people / max(1, row[0]) - 1
    return {u: max(1, int(n * (1 + max(0, more) * stage.get("grow", 1)) + .5)) for u, n in foes.items()}


def free_tickets(d: dict) -> float:
    """복권 한 장에서 평균 몇 장이 다시 나오나."""
    whole = d["blank"] + sum(p["weight"] for p in d["pool"])
    best = max((g / c for c, g in (d.get("bonus") or {}).get("trades", ())), default=0)
    return sum(p["weight"] * p["amount"] * (1 if p["gives"] == "ticket" else best) for p in d["pool"] if p.get("gives") in ("ticket", "token")) / max(1, whole)


def takers(d: dict, u: int) -> int:
    """그 업그레이드를 받는 유닛이 복권의 몇 칸인가."""
    out = 0
    for p in d["pool"]:
        if p.get("unit") in fight.facts():
            hits, plate = fight.upgrades_of(p["unit"])
            out += p["weight"] * (u in hits or u == plate or u in fight.facts()[p["unit"]].get("up", ()))
    return out


def mains(d: dict) -> list[int]:
    """받는 유닛이 많아 살 만한 공업과 방업. 난이도 셈의 사람은 이것만 산다."""
    whole = d["blank"] + sum(p["weight"] for p in d["pool"])
    return [u for u in (d.get("upgrades") or {}).get("ids", ()) if u < 16 and takers(d, u) >= whole * .15]


def place(d: dict, s: int) -> dict:
    """s 번째 단계의 싸움터: 내 자리에서 본 적 자리(픽셀)와 폭. 지형을 쟀으면 걸어가는 거리로 늘린다."""
    import design as plan
    k = plan.arena_of(d, s)
    a = d["places"]["arenas"][k]
    got = (d.get("_field") or {}).get(str(k), {})
    spots = {}
    for name, (x, y) in a["foes"].items():
        dx, dy = x - a["start"][0], y - a["start"][1]
        far = got.get("apart", {}).get(name, math.hypot(dx, dy)) / (math.hypot(dx, dy) or 1)
        spots[name] = (dx * far * 32, dy * far * 32)
    return {"spots": spots, "wide": got.get("wide", 15) * 32}


def rules_of(d: dict) -> dict:
    """싸움마다 같은 값: 능력치와 잠근 기술."""
    import design as plan
    ups, techs = plan.locked(d)
    return {"stats": d.get("stats") or {}, "off": (sorted(ups), sorted(techs))}


def battle(d: dict, s: int, people: int = 1) -> dict:
    """s 번째 단계의 싸움. 사람이 여럿이어도 저마다 싸우는 맵이면 한 사람 몫이다."""
    import design as plan
    return {"waves": plan.waves(d, s, people), "place": place(d, s), "aim": d["stages"][s].get("aim")}


# --- 유닛마다의 값 ---

def _one(job):
    unit, b, hand, kw = job
    return fight.share(unit, b["waves"], hand, place=b["place"], aim=b["aim"], **kw)


def spread(jobs: list, work) -> list:
    """일을 프로세스 둘에 나눈다. 환경 변수 SPLASH_PROCS 로 바꾼다."""
    procs = int(os.environ.get("SPLASH_PROCS", "2"))
    if len(jobs) < 8 or procs < 2:
        return [work(j) for j in jobs]
    with concurrent.futures.ProcessPoolExecutor(procs) as pool:
        return list(pool.map(work, jobs, chunksize=max(1, len(jobs) // (procs * 8))))


def worth(d: dict, hand: float) -> list[dict[str, tuple[float, float]]]:
    """단계마다 {유닛: (적 전체의 몇 몫, 싸움의 초)}. 잰 것은 임시 폴더에 모아 둔다."""
    kw, weight = rules_of(d), {}
    for p in d["pool"]:
        if "unit" in p:
            weight[p["unit"]] = weight.get(p["unit"], 0) + p["weight"]
    names = [u for u in weight if u not in SUPPORT]
    with open(fight.__file__, "rb") as f:
        code = hashlib.sha1(f.read()).hexdigest()
    path = os.path.join(tempfile.gettempdir(), "lottery-control-worth-2.json")
    try:
        with open(path, encoding="utf-8") as f:
            known = json.load(f)
    except (OSError, ValueError):
        known = {}
    if known.get("code") != code or len(known) > 30000:
        known = {"code": code}
    keys, todo = [], {}
    for s in range(len(d["stages"])):
        b = battle(d, s)
        for u in names:
            job = (u, b, hand, kw)
            key = hashlib.sha1(json.dumps(job, sort_keys=True).encode()).hexdigest()
            keys.append(key)
            if key not in known:
                todo[key] = job
    known.update(zip(todo, spread(list(todo.values()), _one)))
    if todo:
        tmp = f"{path}.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(known, f)
        os.replace(tmp, path)
    out, at = [], iter(keys)
    for _ in d["stages"]:
        row = {u: tuple(known[next(at)]) for u in names}
        mean = sum(v[0] * weight[u] for u, v in row.items()) / (sum(weight[u] for u in names) or 1)
        row.update({u: (mean * k, 0.) for u, k in SUPPORT.items() if u in weight})
        out.append(row)
    return out


def power(p: dict, row: dict) -> float:
    """복권 한 칸에서 나온 것이 이 단계의 적 몇 몫을 맡나."""
    return row[p["unit"]][0] * p.get("count", 1) if "unit" in p else 0.


def needs(d: dict, row: dict) -> float:
    """모두 합쳐 몇 장이면 비기나: 열 판에 일곱 판은 이 장수 안에 적과 맞먹는다. 꽝도 센다.

    평균으로 재면 거저 이기는 유닛 한둘이 끌어내려, 그 유닛이 안 나오면 못 깨는 단계가 쉬워 보인다.
    """
    step, total = 25, d["blank"] + sum(p["weight"] for p in d["pool"])
    gain = [0.] * (step + 1)                    # 한 장으로 얻는 힘의 확률
    gain[0] = d["blank"] / total
    for p in d["pool"]:
        gain[min(step, round(min(power(p, row), 1.) * step))] += p["weight"] / total
    have, before = [1.] + [0.] * step, 0.       # 지금까지 모은 힘의 확률. 끝 칸은 이미 비겼다는 뜻이다
    for n in range(1, 81):
        now = [0.] * (step + 1)
        now[step] = have[step]
        for i, a in enumerate(have[:step]):
            if a:
                for j, g in enumerate(gain):
                    if g:
                        now[min(step, i + j)] += a * g
        have = now
        if have[step] >= .7:
            return n - 1 + (.7 - before) / (have[step] - before)
        before = have[step]
    return 80.


# --- 한 판 ---

class Game:
    def __init__(self, d: dict, table: list, people: int, way: str, margin: float, seed: int, hand: float):
        self.d, self.table, self.n, self.rng = d, table, people, random.Random(seed)
        own, self.look, self.trade, self.lab = WAYS[way]
        self.hand, self.margin = hand if own is None else own, margin
        self.tickets, self.tokens, self.kills, self.blanks = ([0] * people for _ in range(4))
        self.ore = [(d.get("pay") or {}).get("start", 0)] * people
        self.bought, self.ups, self.lives, self.army = [0] * people, {}, d["rules"]["lives"], []
        self.bag = [p for p in d["pool"] for _ in range(p["weight"])] + [None] * d["blank"]
        self.mean = [sum(min(power(p, row), 1.) for p in self.bag if p) / len(self.bag) or 1 for row in table]
        self.luck, self.used, self.secs, self.spent = [], [], [], 0
        self.lines, self.kw = mains(d), rules_of(d)

    def change(self, p: int, best_only: bool) -> bool:
        """보너스를 복권으로 바꾼다. best_only 면 가장 이득인 비콘에서만."""
        trades = sorted((self.d.get("bonus") or {}).get("trades", ()), key=lambda t: t[1] / t[0], reverse=True)
        for cost, gain in trades[:1] if best_only else trades:
            if self.tokens[p] >= cost:
                self.tokens[p] -= cost
                self.tickets[p] += gain
                return True
        return False

    def buy(self, p: int) -> bool:
        shop = self.d.get("shop")
        if not shop or self.ore[p] < shop["ore"]:
            return False
        self.ore[p] -= shop["ore"]
        self.tickets[p] += shop["tickets"]
        return True

    def left(self) -> bool:
        """긁을 것이 있나. 복권이 떨어지면 있는 보너스를 바꾸고, 그것도 없으면 산다."""
        return any(self.tickets) or any(self.change(p, False) for p in range(self.n)) or any(self.buy(p) for p in range(self.n))

    def give(self, p: int, kind: str, n: int) -> None:
        row = {"ore": self.ore, "ticket": self.tickets, "token": self.tokens}[kind]
        row[p] += n

    def scratch(self, stage: int) -> dict | None:
        """복권을 가장 많이 가진 사람이 한 장 긁는다."""
        p = max(range(self.n), key=lambda k: self.tickets[k])
        self.tickets[p] -= 1
        got = self.rng.choice(self.bag)
        self.spent += 1
        self.luck.append((min(power(got, self.table[stage]), 1.) if got else 0) / self.mean[stage])
        self.blanks[p] = 0 if got else self.blanks[p] + 1
        if self.blanks[p] >= (self.d["tickets"].get("pity") or 99):
            self.blanks[p], self.tickets[p] = 0, self.tickets[p] + 1
        if got and "gives" in got:
            self.give(p, got["gives"], got["amount"])
            return None
        return got

    def shop(self) -> None:
        """업그레이드는 저마다 산다. 어림에서는 사람들의 평균을 모두에게 준다. 복권 가게가 있으면 절반은 남겨 둔다."""
        import design as plan
        cost = plan.lines(self.d)
        if not (self.lab and self.lines):
            return
        for p in range(self.n):
            while True:
                level, u = self.bought[p] // len(self.lines), self.lines[self.bought[p] % len(self.lines)]
                price = cost[u][0] + cost[u][1] * level
                if self.ore[p] < price * (2 if self.d.get("shop") else 1) or level >= cost[u][2]:
                    break
                self.ore[p] -= price
                self.bought[p] += 1
        mean = sum(self.bought) / self.n
        for i, u in enumerate(self.lines):
            self.ups[u] = min(cost[u][2], int((mean + len(self.lines) - 1 - i) // len(self.lines)))

    def stage(self, s: int, fresh: bool) -> bool:
        """한 단계. 이기면 참. fresh 는 이 단계를 처음 여는지."""
        row, stage, keep = self.table[s], self.d["stages"][s], self.d["rules"]["keep"]
        if keep == "none":
            self.army = []
        elif keep != "all":
            self.army = [(u, k) for u, k in self.army if u in keep]
        if self.d["rules"].get("heal"):
            self.army = [(u, 1.) for u, _ in self.army]
        self.tickets = [t + handout(self.d, s, self.n) for t in self.tickets]
        self.spent = 0
        for p in range(self.n):
            while self.change(p, self.trade == "save"):
                pass
        self.shop()
        b = battle(self.d, s, self.n)
        size = sum(sum(w["foes"].values()) for w in b["waves"]) / sum(sum(w["foes"].values()) for w in battle(self.d, s)["waves"])
        army, now = list(self.army), sum(row.get(u, (0,))[0] * k for u, k in self.army) / size
        while (any(self.tickets) if self.look == "all" else self.left()) and (self.look == "all" or now < self.margin):
            if got := self.scratch(s):
                army += [got["unit"]] * got.get("count", 1)
                now += (power(got, row) if self.look != "blind" else sum(min(power(got, r), 1.5) for r in self.table) / len(self.table)) / size
        still = all(not fight.facts()[u]["speed"][0] or w["order"] == "hold" for w in b["waves"] for u in w["foes"])

        def more(rest, mine):
            """지고 있으면 한 장 더 긁는다. 자리를 안 뜨는 적이면 다 죽은 뒤에 다시 모아서 간다."""
            now = sum(row.get(u.name, (0,))[0] * (u.hp + u.sh) / u.full for u in mine) / size
            if now > rest * .8 or still and mine:
                return []
            out = []
            while self.left():
                if got := self.scratch(s):
                    out += [got["unit"]] * got.get("count", 1)
                    now += power(got, row) / size
                if not still or now > rest * self.margin:
                    return out
            return out or None
        rest, self.army, secs = fight.fight(army, seed=self.rng.randrange(1 << 30), hand=self.hand, ups=self.ups, more=more, **b, **self.kw)
        self.used.append(self.spent / self.n)
        self.secs.append(PREP + CARD * self.spent / self.n + secs)
        if rest > 0:
            self.army = []
            return False
        pay, bonus = self.d.get("pay"), self.d.get("bonus")
        for _ in range(sum(sum(w["foes"].values()) for w in b["waves"]) if fresh else 0):     # 누가 잡았는지는 고르게 갈린다고 본다
            p = self.rng.randrange(self.n)
            self.kills[p] += 1
            if bonus:
                self.tokens[p] += self.kills[p] % bonus["kills"] == 0
            if pay:
                self.ore[p] += pay["ore"] * (self.kills[p] % pay["kills"] == 0)
        for kind, n in (stage.get("reward") or {}).items():
            for p in range(self.n):
                self.give(p, kind, n)
        return True

    def play(self) -> tuple[bool, int]:
        s, fresh, each, last = 0, True, self.d["rules"]["fight"] == "each", len(self.d["stages"]) - 1
        while s <= last:
            if self.stage(s, fresh):
                s, fresh = s + 1, True
                continue
            self.lives -= 1
            if self.lives < 1 or each and s == last:
                return False, s
            self.tickets = [t + comeback(self.d) for t in self.tickets]
            s, fresh = (s + 1, True) if each else (s, False)      # 저마다 싸우면 이번 단계를 쉬고 다음 단계에 돌아온다
        return True, last + 1


def _game(job):
    d, table, people, way, margin, seed, hand = job
    g = Game(d, table, people, way, margin, seed, hand)
    won, at = g.play()
    return won, at, sum(g.luck) / max(1, len(g.luck)), sum(g.secs), g.secs


def runs(d: dict, table: list, people: int, way: str, margin: float, games: int, hand: float, first: int = 0) -> list:
    return spread([(d, table, people, way, margin, first + s, hand) for s in range(games)], _game)


def rate(rows: list) -> float:
    return sum(r[0] for r in rows) / max(1, len(rows))


# --- 적의 수 맞추기 ---

def tune(d: dict, hand: float, some: list[int] | None = None, log=print) -> None:
    """단계의 need(모두 합쳐 몇 장이면 비기나)에 맞게 적의 수를 고친다. 종류와 묶음의 비율은 지키고, 설계가 적은 수의 네 배까지만 늘린다."""
    some = list(range(len(d["stages"]))) if some is None else some
    groups = lambda s: d["stages"][s].get("waves") or [d["stages"][s]]
    base = {s: [dict(w["foes"]) for w in groups(s)] for s in some}
    span, scale, best = {s: (0., None) for s in some}, {s: 1. for s in some}, {s: (9., base[s]) for s in some}
    boss = lambda s: (d["stages"][s].get("aim") or {}).get("leader")
    for _ in range(7):
        for s in some:
            for w, f in zip(groups(s), base[s]):
                w["foes"] = {u: n if u == boss(s) else min(80, 4 * n, max(1, round(n * scale[s]))) for u, n in f.items()}
        rows = worth(d | {"stages": [d["stages"][s] | {"arena": d["places"]["arenas"][place_no(d, s)]["name"]} for s in some]}, hand)
        for s, row in zip(some, rows):
            got, want = needs(d, row), d["stages"][s]["need"]
            off = abs(math.log(got / want))
            if off < best[s][0]:
                best[s] = off, [dict(w["foes"]) for w in groups(s)]
            low, high = span[s]
            low, high = (scale[s], high) if got < want else (low, scale[s])
            span[s] = low, high
            scale[s] = scale[s] * min(2.5, max(.4, want / got)) if high is None or not low else (low + high) / 2
    for s in some:
        for w, f in zip(groups(s), best[s][1]):
            w["foes"] = f
        far = math.exp(best[s][0]) - 1
        log(f"{s + 1:2} 바라는 값 {d['stages'][s]['need']}장에서 {far:.0%} 어긋남: " + " / ".join(str(f) for f in best[s][1])
            + (". 이 종류로는 못 맞춥니다. 더 세거나 약한 적으로 바꾸거나 섞으세요" if far > .3 else ""))


def place_no(d: dict, s: int) -> int:
    import design as plan
    return plan.arena_of(d, s)


def fit(d: dict, hand: float, log=print) -> None:
    """need 를 모두 같은 비율로 올리고 내려, 고른 난이도의 가운데에 오게 한다."""
    low, high = goal(d)
    want, base, a, b = (low + high) / 2, json.loads(json.dumps(d["stages"])), None, None
    k, best = 1., (9., 1., None, [])
    for _ in range(6):
        d["stages"][:] = json.loads(json.dumps(base))           # 늘 설계가 적은 수에서 시작한다
        for s in d["stages"]:
            s["need"] = round(s["need"] * k, 1)
        said: list[str] = []
        tune(d, hand, log=said.append)
        got = rate(wise(d, worth(d, hand), hand, 32)[1])
        log(f"need 를 {k:.2f}배로 하면 {got:.0%} 가 깹니다 (바라는 값 {want:.0%})")
        if abs(got - want) < best[0]:
            best = abs(got - want), k, json.loads(json.dumps(d["stages"])), said
        if low + .03 <= got <= high - .03 and abs(got - want) < .08:
            break
        a, b = (k, b) if got > want else (a, k)
        k = (a + b) / 2 if a and b else k * (1.3 if got > want else .75)
    d["stages"][:] = best[2]
    log("\n".join(best[3]))


# --- 재고 판정하기 ---

def goal(d: dict) -> tuple[float, float]:
    """잘하는 사람이 깨는 비율로 바라는 [낮은, 높은]."""
    import design as plan
    aim = d["difficulty"]
    return tuple(aim["win"]) if "win" in aim else plan.LEVELS[aim["level"]]


def crew(d: dict) -> int:
    """모의할 사람 수. 저마다 제 싸움터에서 싸우면 한 사람만 본다."""
    return 1 if d["rules"]["fight"] == "each" else d["difficulty"]["people"]


def wise(d: dict, table: list, hand: float, games: int, first: int = 0, people: int | None = None) -> tuple[float, list]:
    n = people or crew(d)
    tries = {m: runs(d, table, n, "wise", m, max(12, games // 2), hand, first) for m in MARGINS}
    best = max(tries, key=lambda m: (rate(tries[m]), sum(r[1] for r in tries[m])))
    return best, tries[best] + runs(d, table, n, "wise", best, games, hand, first + 1000)


def survey(d: dict, games: int = 64, seed: int = 0) -> dict:
    """버릇마다의 승률. 같은 seed 면 늘 같은 결과가 나온다."""
    first, hand = seed * 10000, HANDS[d.get("skill", "보통")]
    games = max(games, int(8 / max(.02, goal(d)[1])))         # 드물게 깨는 맵은 더 많이 돌려야 보인다
    table = worth(d, hand)
    best, rows = wise(d, table, hand, games, first)
    skip = ({"change"} if not d.get("bonus") else set()) | (set() if mains(d) else {"nolab"})
    low = worth(d, 0.)
    out = {"table": table, "margin": best, "wise": rows, "other": {}, "last": len(d["stages"])}
    for way in WAYS:
        if way != "wise" and way not in skip:
            out["other"][way] = runs(d, low if way == "amove" else table, crew(d), way, best, games, hand, first + 2000)
    if crew(d) > 1:                             # 혼자는 어려운 것이 맞다. 아주 잘하는 사람이 깰 길이 있는지만 보고 알린다
        out["alone"] = wise(d, worth(d, HANDS["잘함"]), HANDS["잘함"], 96, first + 5000, 1)[1]
    if not any(r[0] for r in rows):
        out["ace"] = wise(d, worth(d, HANDS["잘함"]), HANDS["잘함"], games, first + 7000)[1]
    return out


def falls(rows: list) -> dict[int, float]:
    """단계 → 거기서 진 판의 비율."""
    out: dict[int, float] = {}
    for r in rows:
        if not r[0]:
            out[r[1] + 1] = out.get(r[1] + 1, 0) + 1 / len(rows)
    return out


def table(found: dict, d: dict, full: bool = False) -> str:
    import design as plan
    ko = lambda row, us: " ".join(f"{fight.facts()[u]['ko']}({row[u][0]:.2f})" for u in us)
    out = ["단계: 모두 합쳐 몇 장이면 비기나 / 이 적에게 좋은 유닛 / 나쁜 유닛 (괄호 안: 적 전체의 몇 몫을 혼자 맡나. 1 이면 혼자 비기고 4 면 거저 이긴다)"]
    for i, row in enumerate(found["table"]):
        order = sorted((u for u in row if u not in SUPPORT), key=lambda u: -row[u][0])
        out.append(f"  {i + 1:2} {needs(d, row):5.1f}장  " + ", ".join(f"{fight.facts()[u]['ko']} {n}" for u, n in plan.foes_of(d, i).items())
                   + (f"  / {ko(row, order)}" if full else f"  / {ko(row, order[:3])} / {ko(row, order[-3:])}"))
    if "wise" in found:
        rows, (low, high) = found["wise"], goal(d)
        minutes = sorted(r[3] / 60 for r in rows if r[0]) or [0]
        out.append(f"{'저마다' if d['rules']['fight'] == 'each' else str(crew(d)) + '명'}: 잘하면 {rate(rows):.0%} 가 깹니다 (고른 난이도 {low:.0%}~{high:.0%}). 적의 힘의 {found['margin']}배까지 모으고 시작할 때가 가장 낫습니다. "
                   f"깬 판 {minutes[0]:.0f}~{minutes[-1]:.0f}분. " + ", ".join(f"{NAMES[k]} {rate(v):.0%}" for k, v in found["other"].items())
                   + (f". 혼자서 아주 잘하면 {rate(found['alone']):.0%}" if "alone" in found else ""))
        out.append("     진 단계 " + (", ".join(f"{k}단계 {v:.0%}" for k, v in sorted(falls(rows).items())) or "없음"))
    return "\n".join(out)


def problems(found: dict, d: dict) -> tuple[list[str], list[str]]:
    """(고른 난이도에 안 맞거나 놀 수 없는 것, 알릴 것)."""
    bad, told, rows, (low, high) = [], [], found["wise"], goal(d)
    best, other = rate(rows), {k: rate(v) for k, v in found["other"].items()}
    if not best and not any(r[0] for r in found.get("ace", ())):
        bad.append(f"아주 잘해도 한 판도 못 깹니다. 가장 많이 지는 {max(falls(rows).items(), key=lambda k: k[1])[0]}단계를 먼저 낮추세요")
    elif not low <= best <= high:
        bad.append(f"잘하는 사람이 {best:.0%} 깹니다. 고른 난이도는 {low:.0%}~{high:.0%} 입니다. `balance.py --fit` 이 단계의 need 를 고르게 옮겨 맞춥니다")
    if "alone" in found and not any(r[0] for r in found["alone"]):
        told.append(f"혼자서는 아주 잘해도 {max(r[1] for r in found['alone']) + 1}단계를 못 넘깁니다. 혼자 하는 사람도 있으니, 일부러 여럿용으로 만든 것이 아니면 people 을 낮추거나 더 쉬운 난이도로 --fit 하세요")
    done = [r for r in rows if r[0]] or found.get("ace", [])
    done = [r for r in done if r[0]]
    if done:
        long = sum(r[3] for r in done) / len(done) / 60
        if (want := d.get("minutes")) and not want[0] <= long <= want[1]:
            bad.append(f"깨는 데 평균 {long:.0f}분입니다. minutes 는 {want[0]}~{want[1]}분입니다. 단계 수를 고치세요")
    each = [[r[4][s] for r in rows if len(r[4]) > s] for s in range(found["last"])]
    slow = [f"{s + 1}단계 {sum(v) / len(v):.0f}초" for s, v in enumerate(each) if v and sum(v) / len(v) > max(260, (d["stages"][s].get("aim") or {}).get("hold", 0) + 120)]
    if slow:
        bad.append(f"싸움이 늘어집니다: {', '.join(slow)}. 서로 잘 못 잡는 짝이니 적을 바꾸세요")
    if "habits" not in d.get("bend", {}):
        for way, gap, text in (("all", .15, "받는 대로 다 긁어도 비슷하게 깹니다. 아낄 까닭이 없습니다. 쉬운 단계와 어려운 단계를 더 벌려 보세요"),
                               ("amove", .1, "어택땅만 해도 비슷하게 깹니다. 손으로 이득을 보는 유닛과 느린 적을 늘려 보세요"),
                               ("blind", .05, "적을 안 보고 긁어도 비슷하게 깹니다. 유닛마다 잘 잡는 적이 갈리게 해 보세요"),
                               ("change", -.06, "보너스를 바로 바꾸는 쪽이 낫습니다. bonus.trades 의 이득을 키워 보세요"),
                               ("nolab", -.06, "업그레이드를 사나 마나입니다. 값을 낮추거나 받는 돈을 올려 보세요")):
            if way in other and other[way] > best - (min(gap, best / 2) if gap > 0 else gap):
                told.append(f"{text} ({other[way]:.0%} 대 {best:.0%})")
    for s, v in falls(rows).items():
        if v > .35 and len(d["stages"]) > 3:
            told.append(f"판의 {v:.0%} 가 {s}단계에서 집니다. 한 단계만 튀게 하려던 것이 아니면 그 단계의 need 를 낮추세요")
    return bad, told


def main() -> int:
    import argparse
    import design as plan
    import land
    ap = argparse.ArgumentParser(description="난이도를 재거나 적의 수를 맞춘다.")
    ap.add_argument("--design", required=True)
    ap.add_argument("--tune", action="store_true", help="단계마다 need(모두 합쳐 몇 장이면 비기나)에 맞게 적의 수를 고쳐 설계에 적는다")
    ap.add_argument("--stage", type=int, action="append", help="--tune 에서 이 단계만 고친다. 여러 번 줄 수 있다")
    ap.add_argument("--fit", action="store_true", help="고른 난이도에 맞게 모든 need 를 같은 비율로 옮기고 적의 수를 맞춘다")
    ap.add_argument("--full", action="store_true", help="승률은 빼고, 단계마다 모든 유닛을 좋은 차례로 보여 준다 (몇 초)")
    ap.add_argument("--games", type=int, default=64, help="판 수. 기준 가까이면 늘려서 다시 잰다")
    ap.add_argument("--seed", type=int, default=0, help="다른 수를 주면 다른 판들로 다시 잰다")
    a = ap.parse_args()
    d, hand = plan.load(a.design), None
    if bad := plan.shape(d) or [w for rows in plan.check_rules(d).values() for w in rows]:
        raise SystemExit("\n".join(bad))
    hand = HANDS[d.get("skill", "보통")]
    d["_field"] = land.fields(d, land.survey(d))
    if a.tune or a.fit:
        some = [i - 1 for i in sorted(set(a.stage))] if a.stage and a.tune else list(range(len(d["stages"])))
        if missing := [i + 1 for i in some if "need" not in d["stages"][i]]:
            raise SystemExit(f"need 가 없는 단계: {missing}. 모두 합쳐 몇 장이면 비길지 적으세요")
        fit(d, hand) if a.fit else tune(d, hand, some)
        plan.write(a.design, lambda x: x.update(stages=d["stages"]))
        if why := plan.check_rules(d).get("stages"):    # 수를 고치면서 다른 기준을 넘었을 수 있다
            print("적의 수가 바뀌어 새로 걸리는 것:\n" + "\n".join("  - " + w for w in why))
        return 0
    if a.full:
        print(table({"table": worth(d, hand)}, d, True))
        return 0
    found = survey(d, a.games, a.seed)
    print(table(found, d))
    bad, told = problems(found, d)
    print("\n".join("  - " + w for w in bad) or "난이도 검사 통과")
    print("\n".join("  알림: " + w for w in told))
    return int(bool(bad))


if __name__ == "__main__":
    raise SystemExit(main())
