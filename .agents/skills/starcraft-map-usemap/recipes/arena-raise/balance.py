"""싸움과 한 판을 모의로 돌려 난이도를 잰다. quality.py 가 쓴다.

싸움은 투기장 가운데에 뭉쳐 선 병사들과 문마다 걸어오는 상대다. 무기의 간격과 사거리, 방어를 뺀 뒤 곱하는 일반형·폭발형·진동형과
크기의 배율, 남는 피해가 버려지는 것, 칼을 든 상대가 한 번에 둘러설 수 있는 수, 다친 병사를 뒤로 빼는 것까지 셈한다. 사람의 치고 빠지기, 길막힘, 유닛끼리의 겹침은
모른다. 그래서 숫자는 설계끼리, 방식끼리 견주는 데 쓴다.

한 판은 준비실에서 돈을 쓰고 상대를 고르는 일을 되풀이한다. 노는 방식은 네 가지를 섞어 적는다.
  build   키우는 갈래의 번호들. (0,) 는 한 갈래만, (0, 2) 는 두 갈래를 섞는다. () 는 첫 병사만 사 모은다
  merge   "good" 은 힘이 늘 때만 합친다. "never" 는 절대 안 합친다. "asap" 은 되는 대로 합친다
  pick    "good" 은 이길 만한 상대 가운데 돈이 되는 것을 고르고, 모자라면 재도전한다. "low" 는 늘 가장 쉬운 상대를 고르고 재도전도
          가장 쉬운 것에 쓴다. "blind" 는 아무나 고른다
"""
import math
import random

import scmap
from design import KNOW

FPS = 23.81
FACTOR = {1: {1: .5, 2: .75, 3: 1.0}, 2: {1: 1.0, 2: .5, 3: .25}}     # 폭발형(1), 진동형(2)이 크기 1·2·3 에 주는 피해. 일반형은 모두 1
DT = .25
PREP_SECONDS = 35            # 준비실에서 쓰는 시간(가정). 한 판의 길이를 어림할 때만 쓴다


class Kind:
    """유닛 한 종류의 싸움 능력치."""
    __slots__ = ("name", "hp", "shield", "armor", "damage", "hits", "type", "size", "cool", "reach", "speed", "splash", "r", "melee", "worth", "flow", "row")

    def __init__(self, d, row, worth=0):
        s, g = d.stats[str(d.ids[row["unit"]])], d.gun(row["unit"])
        self.row, self.name = row, row["name"]
        self.hp, self.shield, self.armor, self.damage = row["hp"], row.get("shields", 0), row["armor"], row["damage"]
        self.hits, self.type, self.size = max(1, g["ground_hits"]), g["ground_dmg_type"], s["size"]
        self.cool = (g["ground_cooldown"] + 1) / FPS
        self.reach = g["ground_range"] / 32
        self.speed = KNOW["speeds"][row["unit"]] * FPS / 32
        self.splash = KNOW["splash"].get(row["unit"], 0)
        self.r = max(s["body"]) / 32
        self.melee = self.reach < 1.5
        self.worth = worth
        self.flow = row["count"] / row["gap"] * (self.hp + self.shield) if "count" in row else 0      # 한 사람 몫으로 1초에 들어오는 체력

    def shot(self, foe):
        """한 번 휘두를 때 상대의 체력을 얼마나 깎는가(방패는 배율을 안 받지만 어림에서는 같게 본다)."""
        return max(.5, (self.damage - foe.armor)) * FACTOR.get(self.type, {}).get(foe.size, 1.0) * self.hits


class Unit:
    __slots__ = ("k", "hp", "far", "next", "goal", "owner")

    def __init__(self, k, hp, far, first, owner=0):
        self.k, self.hp, self.far, self.next, self.goal, self.owner = k, hp, far, first, None, owner


class Balance:
    def __init__(self, design, path=None):
        d = self.d = design
        x, y = d.places["ring"][:2]              # 문에서 병사들까지의 길(타일). 땅을 아직 안 그렸으면 여덟 방향으로 걷는 거리로 어림한다
        steps = [(abs(g[0] - x), abs(g[1] - y)) for g in d.places["gates"]]
        self.path = round(path or sum(max(s) + .41 * min(s) for s in steps) / len(steps))
        self.base = Kind(d, d.soldier, d.soldier["price"])
        self.line = []                           # 갈래마다 단계들, 맨 뒤는 합친 병사
        for c in d.classes:
            worth, row = d.soldier["price"], []
            for t in c["tiers"]:
                worth += t["price"]
                row.append(Kind(d, t, worth))
            row.append(Kind(d, c["fuse"], worth * 2 + c["fuse"].get("price", 0)))
            self.line.append(row)
        self.foes = [Kind(d, f) for f in d.foes]
        self.bosses = [Kind(d, b) for b in d.bosses]
        self.shots = {}
        self.seconds = d.rules["time"] * scmap.GAME_TIME_UNIT
        self.boss_seconds = d.rules["boss_time"] * scmap.GAME_TIME_UNIT

    def shot(self, a, b):
        key = (a.name, b.name)
        if key not in self.shots:
            self.shots[key] = a.shot(b)
        return self.shots[key]

    # --- 싸움 ---

    def fight(self, armies, n, seed=0, heads=None):
        """armies 는 사람마다 병사 종류의 목록, n 은 상대 번호(0부터, len(foes) 면 보스). 결과: 남은 병사, 잡은 수, 걸린 시간."""
        d, rng, heads = self.d, random.Random(seed), heads or len(armies)
        boss = n == len(self.foes)
        mine = [Unit(k, k.hp + k.shield, 0, rng.uniform(0, k.cool), p) for p, army in enumerate(armies) for k in army]
        foes, kills, came = [], [0] * len(armies), 0
        ready, end = d.rules["ready"], self.boss_seconds if boss else self.seconds
        part = d.hp_part("boss_hp" if boss else "foe_hp", heads) / 100
        now, wave, most = 0.0, ready, 0
        if not boss:
            kind, count, gap = self.foes[n], d.foes[n]["count"] * heads, d.foes[n]["gap"]
        while now < end and mine:
            now += DT
            if boss:
                if now - DT < ready <= now:
                    foes = [Unit(k, (k.hp + k.shield) * part, self.path + rng.uniform(-2, 2), 0) for k in self.bosses * d.rules["boss_sets"][heads - 1]]
                if now >= ready and not foes:
                    break
            elif now >= wave:
                wave += gap
                foes += [Unit(kind, kind.hp * part + kind.shield, self.path + rng.uniform(-3, 3), 0) for _ in range(count)]
                most, came = max(most, len(foes)), came + count
            if not foes:
                continue
            # 병사들이 뭉친 크기. 칼을 든 상대는 둘레에 설 수 있는 만큼만 붙는다
            size = sum((2 * u.k.r + .15) ** 2 for u in mine)
            around = math.sqrt(size / math.pi)
            slots = 2 * math.pi * around + 2 * math.pi * foes[0].k.r + 2
            touching, live = 0.0, len(mine)
            for f in foes:
                k = f.k
                if k.melee:
                    room = touching + 2 * k.r + .1 <= slots
                    stop = 0 if room else 1.0 + 2 * k.r
                else:
                    room, stop = True, k.reach
                if f.far > stop:
                    f.far = max(stop, f.far - k.speed * DT)
                    if f.far > stop:
                        continue
                if k.melee:
                    if not room:
                        continue
                    touching += 2 * k.r + .1
                if now < f.next:
                    continue
                if f.goal is None or f.goal.hp <= 0:
                    live = [u for u in mine if u.hp > 0]
                    if not live:
                        break
                    f.goal = rng.choice(live)
                    if k.melee and not f.goal.k.melee and rng.random() < .5:       # 칼 든 병사가 앞에 선다
                        f.goal = rng.choice(live)
                elif f.goal.hp < .35 * (f.goal.k.hp + f.goal.k.shield) and len(mine) > 1 and rng.random() < .5:
                    f.goal = rng.choice(mine)            # 사람이 다친 병사를 뒤로 빼면 다른 병사를 때린다
                    if f.goal.hp <= 0:
                        continue
                f.next = max(f.next, now - DT) + k.cool
                f.goal.hp -= self.shot(k, f.goal.k)
                if k.splash and rng.random() < k.splash:
                    other = rng.choice(mine)
                    other.hp -= self.shot(k, other.k) * .5
            # 병사들이 때린다. 가까운 것부터 저마다 고른다
            near = sorted((f for f in foes if f.far <= 8), key=lambda f: f.far)
            for u in mine:
                k = u.k
                if now < u.next or not near:
                    continue
                g, walk = u.goal, 0.0
                if g is None or g.hp <= 0:
                    span, g = min(len(near), max(4, len(mine))), None
                    for _ in range(4):
                        f = near[int(rng.random() * span)]
                        if f.hp > 0:
                            g = f
                            break
                    u.goal = g = g or next((f for f in near if f.hp > 0), None)
                    if g is None:
                        continue
                    walk = max(.4 if k.melee else 0, g.far - k.reach - around * .5) / k.speed      # 사거리 밖이면 다가가서 때린다
                if walk > DT:
                    u.next = now + walk
                    continue
                u.next = max(u.next, now - DT) + k.cool
                hurt = [g]
                if k.splash:
                    more = int(k.splash) + (rng.random() < k.splash % 1)
                    hurt += [f for f in near[:12] if f is not g and f.hp > 0][:more]
                for f in hurt:
                    f.hp -= self.shot(k, f.k)
                    if f.hp <= 0:
                        kills[u.owner] += 1
            if any(f.hp <= 0 for f in foes):
                foes = [f for f in foes if f.hp > 0]
            if any(u.hp <= 0 for u in mine):
                mine = [u for u in mine if u.hp > 0]
        left = [[u.k for u in mine if u.owner == p] for p in range(len(armies))]
        return {"left": left, "kills": kills, "time": now, "share": 1.0 if boss else sum(kills) / max(1, came), "won": bool(mine) and not (boss and foes), "most": most,
                "health": sum(u.hp for u in mine) / max(1, sum(k.hp + k.shield for a in armies for k in a)),
                "rest": sum(max(0, f.hp) for f in foes) / (part * sum(k.hp + k.shield for k in self.bosses) * d.rules["boss_sets"][heads - 1]) if boss else 0}

    # --- 힘의 어림 ---

    def power(self, army, foe):
        """그 상대에게 군대가 얼마나 센가: 초마다 깎는 양 × 버티는 양."""
        hurt = stand = 0.0
        for k in army:
            s = self.shot(k, foe)
            whole = foe.hp + foe.shield
            hurt += min(whole, whole / math.ceil(whole / s)) / k.cool * (1 + k.splash * .8)
            stand += (k.hp + k.shield) / self.shot(foe, k)
        slow = min(1.0, hurt / foe.flow) ** 2 if foe.flow else 1.0      # 들어오는 만큼 못 잡으면 쌓여서 무너진다
        return hurt * stand * slow

    def goals(self, n, open_=None):
        """돈을 쓸 때 보는 상대와 무게. 가까운 상대 셋을 보고, 뒤로 갈수록 보스를 더 본다. n 은 이긴 상대의 수."""
        last = len(self.foes)
        near = self.foes[n:n + 3] if open_ is None else [self.foes[k] for k in open_[:3]]
        heavy = .15 + 1.2 * (n / last) ** 2 + (2 if n >= last else 0)
        return [(f, 1.0) for f in near] + [(b, heavy / len(self.bosses)) for b in self.bosses]

    def moves(self, army, build, merge):
        """할 수 있는 일: (값, 새 군대, 이름). 돈이 모자란 것도 돌려준다."""
        d, out, done = self.d, [], set()
        if len(army) < d.rules["cap"]:
            out.append((d.soldier["price"], army + [self.base], "병사"))
        for k in army:
            if k.name in done:
                continue
            done.add(k.name)
            rest = list(army)
            rest.remove(k)
            for c in build:
                line = self.line[c]
                steps = [self.base, *line[:-1]]
                if k in steps[:-1]:
                    new = steps[steps.index(k) + 1]
                    out.append((new.row["price"], rest + [new], new.name))
                if k is line[-2] and k in rest and merge != "never":
                    two = list(rest)
                    two.remove(k)
                    out.append((line[-1].row.get("price", 0), two + [line[-1]], line[-1].name))
        return out

    def spend(self, army, money, goals, build, merge="good", book=None):
        """돈을 쓴다. 힘이 값에 견주어 가장 많이 느는 일을 고른다. 그것이 조금 비싸면 다음 판까지 모은다."""
        total = sum(w for _f, w in goals)
        worth = lambda a: sum(w * math.log(max(1e-9, self.power(a, f))) for f, w in goals) / total
        fused = {line[-1].name for line in self.line}
        while True:
            now, able, wish = worth(army), None, 0.0
            for price, new, name in self.moves(army, build, merge):
                gain = worth(new) - now
                if name in fused:
                    if price <= money and (merge == "asap" or gain > 0):
                        able = (1e9, price, new, name)
                    continue
                value = gain / max(1, price)
                if price > money:
                    wish = max(wish, value if price <= 2 * money + 500 else 0)
                elif gain > 0 and (able is None or value > able[0]):
                    able = (value, price, new, name)
            if able is None or wish > 1.3 * able[0]:
                return army, money
            _v, price, army, name = able
            money -= price
            if book is not None:
                book[name] = book.get(name, 0) + 1

    # --- 한 판 ---

    def play(self, heads=1, build=(0,), merge="good", pick="good", seed=0):
        d, r, rng = self.d, self.d.rules, random.Random(seed * 77 + heads)
        armies, money, lives = [[self.base] * r["start_soldiers"] for _ in range(heads)], [r["start_minerals"]] * heads, [r["revives"]] * heads
        seen, again, log, book, clock = [0] * len(self.foes), r["repeats"], [], {}, 0.0
        while True:
            open_ = [n for n, s in enumerate(seen) if s == 0]
            repeat = [n for n, s in enumerate(seen) if s == 1] if again else []
            for p in range(heads):
                armies[p], money[p] = self.spend(armies[p], money[p], self.goals(len(self.foes) - len(open_), open_), build, merge, book)
            clock += PREP_SECONDS
            n = self.choose(armies, open_, repeat, pick, rng)
            if n is None:
                out = self.fight(armies, len(self.foes), rng.random())
                clock += out["time"]
                return {"won": out["won"], "round": len(log) + 1, "cleared": len(self.foes), "boss": out, "log": log, "book": book, "minutes": clock / 60,
                        "armies": armies, "money": money, "boss_time": out["time"], "again": again}
            turn = 1 if seen[n] == 0 else 2
            out = self.fight(armies, n, rng.random())
            clock += out["time"] + 2
            log.append((n, turn, out["health"], [len(a) for a in armies], out["most"]))
            if not out["won"]:
                return {"won": False, "round": len(log), "cleared": sum(s > 0 for s in seen), "boss": None, "log": log, "book": book,
                        "minutes": clock / 60, "armies": armies, "money": money, "boss_time": 0, "again": again}
            seen[n], again = turn, again - (turn == 2)
            f = d.foes[n]
            for p in range(heads):
                money[p] += out["kills"][p] * d.pay(f, turn) + (f["bonus"] if turn == 1 else 0)
                armies[p] = out["left"][p]
                if not armies[p] and lives[p]:
                    lives[p] -= 1
                    armies[p] = [self.base]
                if turn == 1 and all(seen):
                    money[p] += r["boss_bonus"]

    def choose(self, armies, open_, repeat, pick, rng):
        """다음 상대. None 이면 보스."""
        if pick == "low":                       # 쉬운 것부터, 재도전도 가장 쉬운 것에 다 쓴다
            return repeat[0] if repeat else open_[0] if open_ else None
        if pick == "blind":
            some = open_ + (repeat if rng.random() < .3 else [])
            return rng.choice(some) if some else None
        some = armies[:2]
        worth = lambda group: sum(k.worth for a in group for k in a)
        before = max(1, worth(some))

        def test(n, turn):
            """(남는 장사인가, 너끈한가). 앞의 두 사람 군대로 견주어 본다. 사람이 상대의 설명과 앞판의 여유를 보고 하는 어림을 대신한다."""
            f, runs = self.d.foes[n], [self.fight(some, n, rng.random(), heads=len(some)) for _ in range(2)]
            lost = sum(before - worth(r["left"]) for r in runs) / 2
            gain = sum(sum(r["kills"]) for r in runs) / 2 * self.d.pay(f, turn) + (f["bonus"] * len(some) if turn == 1 else 0)
            return gain - lost, all(r["won"] for r in runs) and lost <= .3 * before
        first = {n: test(n, 1) for n in open_[:3]}
        safe = [n for n, (_net, ok) in first.items() if ok]
        if safe:
            return max(safe, key=lambda n: first[n][0])
        second = {n: test(n, 2) for n in repeat[-4:]}
        paid = [n for n, (net, ok) in second.items() if ok and net > 0]
        if paid:
            return max(paid, key=lambda n: second[n][0])
        return open_[0] if open_ else None
