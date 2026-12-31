"""한 판을 끝까지 여러 번 셈해, 긁을지 아낄지가 정말 고민이 되고 운만으로 갈리지 않는지 잰다.

싸움은 fight.py 의 어림이고, 여기서는 복권을 언제 몇 장 긁느냐를 정하는 사람을 흉내 낸다.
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
SUPPORT = {"Terran Medic": .35, "Zerg Defiler": .5}    # 혼자서는 못 싸우는 유닛을 평균 유닛의 몇 몫으로 치나


def handout(d: dict, key: str, people: int) -> int:
    """그 사람 수일 때 한 사람이 받는 복권. 목록이 사람 수보다 짧으면 끝 값을 쓴다."""
    row = d["tickets"][key]
    return row[min(people, len(row)) - 1]


def takers(d: dict, u: int) -> int:
    """그 업그레이드를 받는 유닛이 복권의 몇 칸인가."""
    ups = {p["unit"]: fight.upgrades_of(p["unit"]) for p in d["pool"] if p["unit"] in fight.dat()}
    return sum(p["weight"] for p in d["pool"] if p["unit"] in ups and (u in ups[p["unit"]][0] or u == ups[p["unit"]][1]))


def mains(d: dict) -> list[int]:
    """받는 유닛이 많아 살 만한 업그레이드. 난이도 셈의 사람은 이것만 산다."""
    all_slots = d["blank"] + sum(p["weight"] for p in d["pool"])
    return [u for u in d["upgrades"]["ids"] if takers(d, u) >= all_slots * .15]


def crowd(d: dict, stage: dict, people: int) -> dict[str, int]:
    """그 사람 수일 때 나오는 적. 단계마다 나눠 주는 복권을 모두 합친 수가 는 만큼 grow 를 곱해 더 나온다."""
    more = handout(d, "each", people) * people / handout(d, "each", 1) - 1
    return {u: max(1, int(n * (1 + max(0, more) * stage.get("grow", 1)) + .5)) for u, n in stage["foes"].items()}


def line(foes: dict[str, int]) -> list[str]:
    return [u for u, n in foes.items() for _ in range(n)]


def field(d: dict) -> dict:
    """싸움터의 길이와 폭(픽셀). 지형을 쟀으면 그 값을 쓴다."""
    if got := d.get("_field"):
        return {k: v * 32 for k, v in got.items()}
    (ax, ay), (bx, by) = d["places"]["start"], d["places"]["foe"]
    return {"apart": math.hypot(ax - bx, ay - by) * 32, "wide": 16 * 32}


def _one(job):
    unit, foes, hand, kw = job
    return fight.share(unit, foes, hand, **kw)


def spread(jobs: list, work) -> list:
    """일을 프로세스 둘에 나눈다. 환경 변수 SPLASH_PROCS 로 바꾼다."""
    procs = int(os.environ.get("SPLASH_PROCS", "2"))
    if len(jobs) < 8 or procs < 2:
        return [work(j) for j in jobs]
    with concurrent.futures.ProcessPoolExecutor(procs) as pool:
        return list(pool.map(work, jobs, chunksize=max(1, len(jobs) // (procs * 8))))


def worth(d: dict, hand: float) -> list[dict[str, tuple[float, float]]]:
    """단계마다 {유닛: (적 전체의 몇 몫, 싸움의 초)}. 혼자일 때의 적을 기준으로 잰다. 잰 것은 임시 폴더에 모아 둔다."""
    kw = field(d) | {"stats": d.get("stats") or {}}
    names = [p["unit"] for p in d["pool"] if p["unit"] not in SUPPORT]
    keys, todo = [], {}
    with open(fight.__file__, "rb") as f:
        code = hashlib.sha1(f.read()).hexdigest()
    path = os.path.join(tempfile.gettempdir(), "lottery-control-worth.json")
    try:
        with open(path, encoding="utf-8") as f:
            known = json.load(f)
    except (OSError, ValueError):
        known = {}
    if known.get("code") != code or len(known) > 20000:
        known = {"code": code}
    for stage in d["stages"]:
        foes = line(stage["foes"])
        for u in names:
            job = (u, foes, hand, kw)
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
    weight = {p["unit"]: p["weight"] for p in d["pool"]}
    for _ in d["stages"]:
        row = {u: tuple(known[next(at)]) for u in names}
        mean = sum(v[0] * weight[u] for u, v in row.items()) / sum(weight[u] for u in names)
        row.update({u: (mean * k, 0.) for u, k in SUPPORT.items() if u in weight})
        out.append(row)
    return out


def needs(d: dict, row: dict) -> float:
    """몇 장이면 비기나: 열 판에 일곱 판은 이 장수 안에 적과 맞먹는다. 꽝도 센다.

    평균으로 재면 거저 이기는 유닛 한둘이 끌어내려, 그 유닛이 안 나오면 못 깨는 단계가 쉬워 보인다.
    """
    step, total = 25, d["blank"] + sum(p["weight"] for p in d["pool"])
    gain = [0.] * (step + 1)                    # 한 장으로 얻는 힘의 확률
    gain[0] = d["blank"] / total
    for p in d["pool"]:
        gain[min(step, round(min(row[p["unit"]][0], 1.) * step))] += p["weight"] / total
    have, before = [1.] + [0.] * step, 0.       # 지금까지 모은 힘의 확률. 끝 칸은 이미 비겼다는 뜻이다
    for n in range(1, 41):
        now = [0.] * (step + 1)
        now[step] = have[step]
        for i, a in enumerate(have[:step]):
            if a:
                for j, g in enumerate(gain):
                    now[min(step, i + j)] += a * g
        have = now
        if have[step] >= .7:
            return n - 1 + (.7 - before) / (have[step] - before)
        before = have[step]
    return 40.


class Game:
    """한 판."""

    def __init__(self, d: dict, table: list, people: int, way: str, margin: float, seed: int, hand: float):
        self.d, self.table, self.n, self.rng = d, table, people, random.Random(seed)
        own, self.look, self.trade, self.lab = WAYS[way]
        self.hand, self.margin = hand if own is None else own, margin
        self.big = max(1., handout(d, "each", people) * people / handout(d, "each", 1))    # 혼자일 때의 몇 배로 오나
        self.tickets = [handout(d, "start", people)] * people
        self.tokens, self.kills, self.ore, self.blanks = ([0] * people for _ in range(4))
        self.ups: dict[int, int] = {}
        self.bag = [p["unit"] for p in d["pool"] for _ in range(p["weight"])] + [None] * d["blank"]
        self.mean = [sum(min(row[p["unit"]][0], 1.) * p["weight"] for p in d["pool"]) / len(self.bag) or 1 for row in table]
        self.luck: list[float] = []
        self.used, self.secs = [], []

    def change(self, p: int, best_only: bool) -> bool:
        """보너스를 복권으로 바꾼다. best_only 면 가장 이득인 비콘에서만."""
        trades = sorted(self.d["bonus"]["trades"], key=lambda t: t[1] / t[0], reverse=True)
        for cost, gain in trades[:1] if best_only else trades:
            if self.tokens[p] >= cost:
                self.tokens[p] -= cost
                self.tickets[p] += gain
                return True
        return False

    def scratch(self, stage: int) -> str | None:
        """복권을 가장 많이 가진 사람이 한 장 긁는다."""
        p = max(range(self.n), key=lambda k: self.tickets[k])
        self.tickets[p] -= 1
        got = self.rng.choice(self.bag)
        self.spent += 1
        self.luck.append((min(self.table[stage][got][0], 1.) if got else 0) / self.mean[stage])
        if got:
            self.blanks[p] = 0
        else:
            self.blanks[p] += 1
            if self.blanks[p] >= self.d["tickets"]["pity"]:
                self.blanks[p], self.tickets[p] = 0, self.tickets[p] + 1
        return got

    def left(self) -> bool:
        """긁을 것이 있나. 복권이 떨어지면 있는 보너스를 바꾼다."""
        if any(self.tickets):
            return True
        return any(self.change(p, False) for p in range(self.n))

    def shop(self) -> None:
        up, ids = self.d["upgrades"], mains(self.d)
        for p in range(self.n):                 # 업그레이드는 저마다 산다. 어림에서는 사람들의 평균을 모두에게 준다
            while self.lab and ids:
                level = self.ups.get("bought", {}).get(p, 0)
                price = up["cost"] + up["step"] * (level // len(ids))
                if self.ore[p] < price or level >= up["max"] * len(ids):
                    break
                self.ore[p] -= price
                self.ups.setdefault("bought", {})[p] = level + 1
        mean = sum(self.ups.get("bought", {}).values()) / self.n
        for i, u in enumerate(ids):
            self.ups[u] = min(up["max"], int((mean + len(ids) - 1 - i) // len(ids)))

    def play(self) -> tuple[bool, int]:
        for s, stage in enumerate(self.d["stages"]):
            if s:
                self.tickets = [t + handout(self.d, "each", self.n) for t in self.tickets]
            self.spent = 0
            for p in range(self.n):
                while self.change(p, self.trade == "save"):
                    pass
            self.shop()
            row, army, power, size = self.table[s], [], 0., self.big
            while (any(self.tickets) if self.look == "all" else self.left()):
                if self.look == "all":
                    enough = False
                elif self.look == "blind":      # 유닛의 평균 값만 알고, 적이 무엇인지는 안 본다
                    enough = power >= self.margin
                else:
                    enough = power >= self.margin
                if enough:
                    break
                got = self.scratch(s)
                if got:
                    army.append(got)
                    if self.look == "blind":
                        power += sum(min(r[got][0], 1.5) for r in self.table) / len(self.table) / size
                    else:
                        power += row[got][0] / size
            foes = line(crowd(self.d, stage, self.n))

            still = not any(fight.facts()[u]["speed"][0] for u in stage["foes"])

            def more(rest, mine):
                """지고 있으면 한 장 더 긁는다. 자리를 안 뜨는 적이면 다 죽은 뒤에 다시 모아서 간다."""
                now = sum(row.get(u.name, (0,))[0] * (u.hp + u.sh) / u.full for u in mine) / size
                if now > rest * .8 or (still and mine):
                    return []
                fresh = []
                while self.left():
                    got = self.scratch(s)
                    fresh += [got] if got else []
                    now += row[got][0] / size if got else 0
                    if not still or now > rest * self.margin:
                        return fresh
                return fresh or None
            kw = field(self.d) | {"stats": self.d.get("stats") or {}, "ups": self.ups}
            rest, _, secs = fight.fight(army, foes, self.rng.randrange(1 << 30), self.hand, more=more, **kw)
            self.used.append(self.spent / self.n)
            self.secs.append(PREP + CARD * self.spent / self.n + secs)
            if rest > 0:
                return False, s
            for _ in foes:                      # 누가 잡았는지는 고르게 갈린다고 본다
                p = self.rng.randrange(self.n)
                self.kills[p] += 1
                self.tokens[p] += self.kills[p] % self.d["bonus"]["kills"] == 0
                self.ore[p] += self.d["pay"]["ore"] * (self.kills[p] % self.d["pay"]["kills"] == 0)
        return True, len(self.d["stages"])


def _game(job):
    d, table, people, way, margin, seed, hand = job
    g = Game(d, table, people, way, margin, seed, hand)
    won, at = g.play()
    return won, at, sum(g.luck) / max(1, len(g.luck)), sum(g.secs), g.used, g.secs


def runs(d: dict, table: list, people: int, way: str, margin: float, games: int, hand: float, first: int = 0) -> list:
    return spread([(d, table, people, way, margin, first + s, hand) for s in range(games)], _game)


def rate(rows: list) -> float:
    return sum(r[0] for r in rows) / max(1, len(rows))


def _grow(job):
    """사람이 가장 많을 때도 혼자일 때만큼 힘들도록 적이 느는 몫을 찾는다. 한곳에 모이면 더 세지는 적은 작아진다."""
    d, stage, need, hand, people = job
    bag = [p["unit"] for p in d["pool"] for _ in range(p["weight"])] + [None] * d["blank"]
    kw = field(d) | {"stats": d.get("stats") or {}}

    def wins(n, foes, games):
        good = 0
        for g in range(games):
            rng = random.Random(g)
            army = [u for u in rng.choices(bag, k=round(need * (n * more if n > 1 else 1))) if u]
            q, r, _ = fight.fight(army, foes, g, hand, **kw)
            good += q == 0
        return good / games
    more = handout(d, "each", people) / handout(d, "each", 1)     # 여럿이면 한 사람이 긁는 장수가 줄어든다
    alone, best = wins(1, line(stage["foes"]), 40), (9., 1.)
    low, high = .2, 1.6
    for _ in range(5):
        g = (low + high) / 2
        got = wins(people, line(crowd(d, stage | {"grow": g}, people)), 8)
        best = min(best, (abs(got - alone), g))
        low, high = (g, high) if got > alone else (low, g)
    return round(best[1], 2)


def tune(d: dict, hand: float, log=print, numbers=None) -> None:
    """단계의 need(몇 장이면 비기나)에 맞게 적의 수를 고친다. 종류의 비율은 지킨다."""
    base = [dict(s["foes"]) for s in d["stages"]]
    span = [(.0, None)] * len(base)
    best = [(9., dict(f)) for f in base]
    scale = [1.] * len(base)
    for _ in range(7):
        for s, f, k in zip(d["stages"], base, scale):
            s["foes"] = {u: max(1, round(n * k)) for u, n in f.items()}
        table = worth(d, hand)
        for i, (s, row) in enumerate(zip(d["stages"], table)):
            got = needs(d, row)
            off = abs(math.log(got / s["need"]))
            if off < best[i][0]:
                best[i] = off, dict(s["foes"])
            low, high = span[i]
            low, high = (scale[i], high) if got < s["need"] else (low, scale[i])
            span[i] = low, high
            scale[i] = scale[i] * min(2.5, max(.4, s["need"] / got)) if high is None or not low else (low + high) / 2
    for s, (_, foes) in zip(d["stages"], best):
        s["foes"] = foes
    table = worth(d, hand)
    if d["players"] > 1:
        jobs = [(d, s, needs(d, row), hand, d["players"]) for s, row in zip(d["stages"], table)]
        for s, g in zip(d["stages"], spread(jobs, _grow)):
            s["grow"] = g
    for i, s, row in zip(numbers or range(1, len(table) + 1), d["stages"], table):
        log(f"{i:2} {needs(d, row):5.1f}장 (바라는 값 {s['need']}) {s['foes']} 여럿이면 {s.get('grow', 1):g}배로 는다")


# --- 재고 판정하기 ---

def survey(d: dict, games: int = 48, seed: int = 0) -> dict:
    """사람 수와 버릇마다의 승률. 혼자, 둘, 중간, 가장 많을 때를 잰다. 같은 seed 면 늘 같은 결과가 나온다."""
    first = seed * 10000
    hand = HANDS[d.get("skill", "보통")]
    table = worth(d, hand)
    low, last = worth(d, 0.), len(d["stages"])
    out = {"table": table, "people": {}}
    for n in sorted({1, min(2, d["players"]), (d["players"] + 2) // 2, d["players"]}):
        many = games * 2 if n == 1 else games       # 혼자는 빨리 끝나고 가장 크게 흔들려 더 많이 본다
        tries = {m: runs(d, table, n, "wise", m, many // 2, hand, first) for m in MARGINS}
        best = max(tries, key=lambda m: (rate(tries[m]), sum(r[1] for r in tries[m])))
        rows = tries[best] + runs(d, table, n, "wise", best, many, hand, first + 1000)
        got = {"margin": best, "wise": rows, "other": {}}
        for way in WAYS:
            if way != "wise" and (n in (1, d["players"]) or way == "all"):
                got["other"][way] = runs(d, low if way == "amove" else table, n, way, best, many if n == 1 else games // 2, hand, first + 2000)
        out["people"][n] = got
    out["last"] = last
    return out


def thirds(rows: list) -> tuple[float, float]:
    """복권 운이 가장 나빴던 3분의 1과 가장 좋았던 3분의 1의 승률."""
    row = sorted(rows, key=lambda r: r[2])
    k = max(1, len(row) // 3)
    return rate(row[:k]), rate(row[-k:])


NAMES = {"all": "받는 대로 다 긁기", "blind": "적을 안 보고 긁기", "change": "보너스를 바로 바꾸기", "amove": "어택땅만", "nolab": "업그레이드 안 하기"}


def falls(rows: list) -> dict[int, float]:
    """단계 → 거기서 진 판의 비율."""
    out: dict[int, float] = {}
    for r in rows:
        if not r[0]:
            out[r[1] + 1] = out.get(r[1] + 1, 0) + 1 / len(rows)
    return out


def table(found: dict, d: dict, full: bool = False) -> str:
    out = ["단계: 몇 장이면 비기나 / 이 적에게 좋은 유닛 / 나쁜 유닛 (괄호 안: 적 전체의 몇 몫을 혼자 맡나. 1 이면 혼자 비기고 4 면 거저 이긴다)"]
    for i, (s, row) in enumerate(zip(d["stages"], found["table"]), 1):
        order = sorted((u for u in row if u not in SUPPORT), key=lambda u: -row[u][0])
        ko = lambda us: " ".join(f"{fight.facts()[u]['ko']}({row[u][0]:.2f})" for u in us)
        out.append(f"  {i:2} {needs(d, row):5.1f}장  " + ", ".join(f"{fight.facts()[u]['ko']} {n}" for u, n in s["foes"].items())
                   + (f"  / {ko(order)}" if full else f"  / {ko(order[:3])} / {ko(order[-3:])}"))
    for n, got in found["people"].items():
        rows = got["wise"]
        minutes = sorted(r[3] / 60 for r in rows if r[0]) or [0]
        out.append(f"{n}명: 잘 고르면 {rate(rows):.0%} (적의 힘의 {got['margin']}배까지 모으고 시작할 때가 가장 낫다), 깬 판 {minutes[0]:.0f}~{minutes[-1]:.0f}분, 운 나쁜/좋은 3분의 1 "
                   + "/".join(f"{v:.0%}" for v in thirds(rows)) + "; " + ", ".join(f"{NAMES[k]} {rate(v):.0%}" for k, v in got["other"].items()))
        out.append("     진 단계 " + (", ".join(f"{k}단계 {v:.0%}" for k, v in sorted(falls(rows).items())) or "없음"))
    return "\n".join(out)


def problems(found: dict, d: dict) -> list[str]:
    """품질 기준에 어긋나는 것. 기준의 까닭은 NOTES.md 에 있다."""
    out, table_ = [], found["table"]
    for n, got in found["people"].items():
        best, other = rate(got["wise"]), {k: rate(v) for k, v in got["other"].items()}
        who = f"{n}명"
        if best < .45:
            out.append(f"{who}: 잘 골라도 {best:.0%} 만 깹니다 (45% 넘게). tickets 의 {n}번째 값을 올리거나, 많이 지는 단계의 need 를 낮춰 --tune 하세요")
        if best > .93:
            out.append(f"{who}: {best:.0%} 가 깹니다 (93% 까지). tickets 의 {n}번째 값을 내리거나 need 를 올려 --tune 하세요")
        if other["all"] > min(.3, best - .25):
            out.append(f"{who}: 받는 대로 다 긁어도 {other['all']:.0%} 가 깹니다. 아낄 까닭이 없습니다. 쉬운 단계와 어려운 단계의 need 를 더 벌리세요")
        if "amove" in other and other["amove"] > best - .2:
            out.append(f"{who}: 어택땅만 해도 {other['amove']:.0%} 가 깹니다 (잘하면 {best:.0%}). 손으로 이득을 보는 유닛과 느린 적을 늘리세요")
        if n == 1:
            if other["blind"] > best - .1:
                out.append(f"다음 적을 안 보고 긁어도 {other['blind']:.0%} 가 깹니다 (보면 {best:.0%}). 유닛마다 잘 잡는 적이 갈리게 공중 단계와 떼 단계를 섞으세요")
            if other["change"] > best + .06:
                out.append(f"보너스를 바로 바꾸는 쪽이 낫습니다 ({other['change']:.0%} 대 {best:.0%}). bonus.trades 의 이득을 키우세요")
            if other["nolab"] > best + .06:
                out.append("업그레이드를 사나 마나입니다. upgrades 의 값을 낮추거나 pay.ore 를 올리세요")
            unlucky, _ = thirds(got["wise"])
            if unlucky < .2:
                out.append(f"복권 운이 나쁜 3분의 1은 잘해도 {unlucky:.0%} 만 깹니다 (20% 넘게). blank 를 줄이거나 tickets.pity 를 낮추세요")
            _, lucky = thirds(got["other"]["all"])
            if lucky > .5:
                out.append(f"운이 좋은 3분의 1은 막 긁어도 {lucky:.0%} 가 깹니다 (50% 까지). 한 장으로 단계를 끝내는 유닛의 weight 를 줄이세요")
        for s, v in falls(got["wise"]).items():
            if v > .25:
                out.append(f"{who}: 판의 {v:.0%} 가 {s}단계에서 집니다 (25% 까지). 그 단계의 need 나 grow 를 낮추세요")
        done = [r for r in got["wise"] if r[0]]
        if done:
            long = sum(r[3] for r in done) / len(done) / 60
            if not 6 <= long <= 40:
                out.append(f"{who}: 깨는 데 평균 {long:.0f}분입니다. 6~40분으로 맞추게 단계 수를 고치세요")
            each = [sum(r[5][s] for r in done) / len(done) for s in range(found["last"])]
            slow = [f"{s + 1}단계 {v:.0f}초" for s, v in enumerate(each) if v > 200]
            if slow:
                out.append(f"{who}: 싸움이 늘어집니다: {', '.join(slow)} (200초까지). 서로 잘 못 잡는 짝이니 적을 바꾸세요")
    costs = [needs(d, row) for row in table_]
    if max(costs[:2]) > .45 * min(d["tickets"]["start"][0], 99):
        out.append(f"처음 두 단계 가운데 하나에 {max(costs[:2]):.1f}장이 듭니다. 저마다 처음 복권({d['tickets']['start'][0]}장)의 45% 아래로 낮춰 배울 틈을 주세요")
    hard = sum(costs[-4:]) / 4
    if hard < 1.4 * sum(costs[:4]) / 4:
        out.append("뒤로 가도 어려워지지 않습니다. 마지막 네 단계의 need 를 처음 네 단계의 1.4배 넘게 두세요")
    for p in d["pool"]:
        u = p["unit"]
        if u in SUPPORT:
            continue
        ranks = [sorted(row, key=lambda k: -row[k][0]).index(u) for row in table_]
        if min(ranks) > len(d["pool"]) * .6:
            i = ranks.index(min(ranks))
            foes = ", ".join(f"{fight.facts()[k]['ko']} {n}" for k, n in d["stages"][i]["foes"].items())
            out.append(f"{fight.facts()[u]['ko']}: 가장 쓸 만한 {i + 1}단계({foes})에서도 {len(table_[0])}가지 가운데 {ranks[i] + 1}째입니다 "
                       f"({int(len(d['pool']) * .6) + 1}째 안에 드는 단계가 하나는 있어야 합니다). 그런 적을 더 약하고 많게 넣거나, 이 유닛을 빼세요")
    return out


def main() -> int:
    import argparse
    import design as plan
    import land
    ap = argparse.ArgumentParser(description="난이도를 재거나 적의 수를 맞춘다.")
    ap.add_argument("--design", required=True)
    ap.add_argument("--tune", action="store_true", help="단계마다 need(몇 장이면 비기나)에 맞게 적의 수와 grow 를 고쳐 설계에 적는다")
    ap.add_argument("--stage", type=int, action="append", help="--tune 에서 이 단계만 고친다. 여러 번 줄 수 있다")
    ap.add_argument("--full", action="store_true", help="승률은 빼고, 단계마다 모든 유닛을 좋은 차례로 보여 준다 (몇 초)")
    ap.add_argument("--games", type=int, default=48, help="판 수. 기준 가까이면 늘려서 다시 잰다")
    ap.add_argument("--seed", type=int, default=0, help="다른 수를 주면 다른 판들로 다시 잰다")
    a = ap.parse_args()
    d = plan.load(a.design)
    if bad := plan.shape(d):
        raise SystemExit("\n".join(bad))
    d["_field"] = land.field(d, land.survey(d))
    if a.tune:
        some = d["stages"] if not a.stage else [d["stages"][i - 1] for i in sorted(set(a.stage))]
        if missing := [i for i, s in enumerate(d["stages"], 1) if s in some and "need" not in s]:
            raise SystemExit(f"need 가 없는 단계: {missing}. 몇 장이면 비길지 적으세요")
        tune(d | {"stages": some}, HANDS[d.get("skill", "보통")], numbers=sorted(set(a.stage or ())))
        plan.write(a.design, lambda x: x.update(stages=d["stages"]))
        if why := plan.check_rules(d).get("stages"):    # 수를 고치면서 다른 기준을 넘었을 수 있다
            print("적의 수가 바뀌어 새로 걸리는 것:\n" + "\n".join("  - " + w for w in why))
        return 0
    if a.full:
        print(table({"table": worth(d, HANDS[d.get("skill", "보통")]), "people": {}}, d, True))
        return 0
    found = survey(d, a.games, a.seed)
    print(table(found, d))
    why = problems(found, d)
    print("\n".join("  - " + w for w in why) or "난이도 검사 통과")
    return int(bool(why))


if __name__ == "__main__":
    raise SystemExit(main())
