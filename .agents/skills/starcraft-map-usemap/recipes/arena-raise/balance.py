"""싸움과 한 판을 모의로 돌려 난이도를 잰다. quality.py 가 쓴다.

싸움은 투기장 가운데에 뭉쳐 선 병사들과 문마다 걸어오는 상대다. 무기의 간격과 사거리, 방어를 뺀 뒤 곱하는 일반형·폭발형·진동형과
크기의 배율, 하늘을 때릴 수 있는지, 남는 피해가 버려지는 것, 칼을 든 상대가 한 번에 둘러설 수 있는 수, 다친 병사를 뒤로 빼는 것까지 셈한다. 사람의 치고 빠지기, 길막힘, 유닛끼리의 겹침은
모른다. 그래서 숫자는 설계끼리, 방식끼리 견주는 데 쓴다.

한 판은 준비실에서 돈을 쓰고 상대를 고르는 일을 되풀이한다. 노는 방식은 네 가지를 섞어 적는다.
  build   키우는 갈래의 번호들. (0,) 는 한 갈래만, (0, 2) 는 두 갈래를 섞는다. () 는 첫 병사만 사 모은다
  merge   "good" 은 힘이 늘 때만 합친다. "never" 는 절대 안 합친다. "asap" 은 되는 대로 합친다
  pick    "good" 은 이길 만한 상대 가운데 돈이 되는 것을 고르고, 모자라면 이긴 상대와 다시 싸워 번다. "low" 는 늘 가장 쉬운 상대로만
          번다. "blind" 는 아무나 고른다
다시 싸우는 횟수를 막지 않은 맵에서는 얼마든지 벌 수 있다. 그래서 바란 길이(rules.minutes)의 가운데까지만 벌고 그다음은 앞으로 간다고 본다.
patience 를 주면 그 배수만큼 더 오래 번다.
"""
import math
import random
import statistics

import scmap
import unit_facts as facts
from design import ENDLESS, KNOW

FPS = 23.81
FACTOR = {1: {1: .5, 2: .75, 3: 1.0}, 2: {1: 1.0, 2: .5, 3: .25}}     # 폭발형(1), 진동형(2)이 크기 1·2·3 에 주는 피해. 일반형은 모두 1
DT = .25
PREP_SECONDS = 35            # 준비실에서 쓰는 시간(가정). 한 판의 길이를 어림할 때만 쓴다


class Kind:
    """유닛 한 종류의 싸움 능력치."""
    __slots__ = ("name", "hp", "shield", "armor", "damage", "guns", "size", "cool", "reach", "speed", "splash", "r", "melee", "fly", "worth", "row", "gold", "dies")

    def __init__(self, d, row, worth=0):
        s, ground, air = d.stats[str(d.ids[row["unit"]])], d.gun(row["unit"]), d.gun(row["unit"], "air")
        g = ground or air
        self.row, self.name = row, row["name"]
        self.hp, self.shield, self.armor, self.damage = row["hp"], row.get("shields", 0), row["armor"], row["damage"]
        self.guns = {False: (max(1, ground["ground_hits"]), ground["ground_dmg_type"]) if ground else None, True: (max(1, air["air_hits"]), air["air_dmg_type"]) if air else None}     # 땅과 하늘을 때리는 무기
        self.size, self.cool, self.reach = s["size"], (g["ground_cooldown"] + 1) / FPS, g["ground_range"] / 32
        self.speed = d.pace(row["unit"]) * FPS / 32
        known = row["unit"] in KNOW["speeds"]      # 표에 없는 유닛은 퍼지는 넓이로 몇이 더 맞는지 어림한다
        self.splash, self.r = KNOW["splash"].get(row["unit"], 0) if known else min(2.0, (facts.gun(row["unit"]) or {"splash": 0})["splash"] / 30), max(s["body"]) / 32
        self.dies = row["unit"] in facts.DIES
        self.fly, self.melee = s["flyer"], self.reach < 1.5
        self.worth, self.gold = worth, d.score(row["unit"])

    def shot(self, foe):
        """한 번 휘두를 때 상대의 체력을 얼마나 깎는가(방패는 배율을 안 받지만 어림에서는 같게 본다). 못 때리면 0."""
        gun = self.guns[foe.fly]
        return max(.5, (self.damage - foe.armor)) * FACTOR.get(gun[1], {}).get(foe.size, 1.0) * gun[0] if gun else 0


class Unit:
    __slots__ = ("k", "hp", "far", "next", "goal", "owner")

    def __init__(self, k, hp, far, first, owner=0):
        self.k, self.hp, self.far, self.next, self.goal, self.owner = k, hp, far, first, None, owner


class Balance:
    def __init__(self, design, path=None, party=None):
        """party 를 주면 설계의 가운데 인원 말고 그 인원으로 잰다."""
        d = self.d = design
        x, y = d.places["ring"][:2]              # 문에서 병사들까지의 길(타일). 땅을 아직 안 그렸으면 여덟 방향으로 걷는 거리로 어림한다
        steps = [(abs(g[0] - x), abs(g[1] - y)) for g in d.places["gates"]]
        self.path = round(path or sum(max(s) + .41 * min(s) for s in steps) / len(steps))
        self.base = Kind(d, d.soldier, d.soldier["price"])
        self.line, self.fused, self.chain = [], [], []       # 갈래마다 돈으로 오르는 단계들, 처음 합친 병사(없으면 None), 이어서 합치는 병사들
        for c in d.classes:
            worth, row = d.soldier["price"], []
            for t in c["tiers"]:
                worth += t["price"]
                row.append(Kind(d, t, worth))
            chain = []
            for f in d.fuses(c):                 # 앞의 것 둘이 하나가 되므로 값이 두 배가 된다
                worth = worth * 2 + f.get("price", 0)
                chain.append(Kind(d, f, worth))
            self.chain.append(chain)
            self.fused.append(chain[0] if chain else None)
            self.line.append(row)
        kinds = {r["name"]: Kind(d, r) for r in d.theirs()}
        self.bosses, self.party, self.last = [kinds[b["name"]] for b in d.bosses], party or d.rules["party"], len(d.foes)
        # 싸움마다 나오는 것: [(처음 나오는 때, 간격, 횟수, 한 번에 몇, 종류)]
        self.sizes = {h: [[(d.rules["ready"] + w["start"], w["gap"], w["times"], d.amount(n, w, h), kinds[w["row"]["name"]]) for w in d.waves(n)] for n in range(self.last + bool(d.bosses))]
                      for h in {1, self.party, *d.seats}}
        self.waves = self.sizes[self.party]
        self.seconds = [(d.clock(n) or ENDLESS) * scmap.GAME_TIME_UNIT for n in range(len(self.waves))]
        self.lead = [kinds[d.lead(n)["name"]] for n in range(self.last)]
        self.gold = [[d.rate(n, t) / d.step(n) for t in range(1, d.turns() + 1)] for n in range(self.last)]      # 킬 점수 1점의 돈
        self.hired = [(price, next(k for k in [self.base, *(k for row in self.line for k in row), *(k for row in self.chain for k in row)] if k.name == row["name"])) for _at, row, price in d.recruits()]
        self.shots = {}

    def shot(self, a, b):
        key = (a.name, b.name)
        if key not in self.shots:
            self.shots[key] = a.shot(b)
        return self.shots[key]

    def team(self, army):
        """설계한 인원이 모두 같은 병사를 가진 편."""
        return [army] * self.party

    # --- 싸움 ---

    def coming(self, n, heads):
        """그 싸움에 나오는 차례: [(때, 종류, 몇)]. 보스는 따로 나온다."""
        end = self.seconds[n]
        return sorted(((at + i * gap, kind, count) for at, gap, times, count, kind in self.sizes[heads][n] if count for i in range(times) if at + i * gap < end), key=lambda e: -e[0])

    def fight(self, armies, n, seed=0):
        """armies 는 사람마다 병사 종류의 목록, n 은 상대 번호(0부터, len(foes) 면 보스). 결과: 남은 병사, 번 킬 점수, 걸린 시간."""
        d, rng, heads = self.d, random.Random(seed), len(armies)
        boss, ready, end = n == self.last, self.d.rules["ready"], self.seconds[n]
        winged = any(k.fly for army in armies for k in army)
        mine = [Unit(k, k.hp + k.shield, 0, rng.uniform(0, k.cool), p) for p, army in enumerate(armies) for k in army]
        foes, gold, came, due = [], [0] * len(armies), 0, self.coming(n, heads)
        many = dict(zip(self.bosses, d.boss_counts(heads))) if boss else {}
        steps = [] if not boss else [self.bosses] if d.rules["boss_order"] == "together" else [[b] for b in self.bosses]
        now, most, after, big, whole = 0.0, 0, ready, [], 0
        while now < end and mine:
            now += DT
            if boss and now >= after and not any(f.k in big for f in foes):
                if not steps:
                    break
                # 하나씩 나오면 앞의 보스가 쓰러지고 잠깐 뒤에 나온다. 집합(set)에 담으면 차례가 메모리 주소를 따라 달라져 실행마다 결과가 바뀐다
                big = list(steps.pop(0))
                new = [Unit(k, k.hp + k.shield, self.path + rng.uniform(-2, 2), 0) for k in big for _ in range(many[k])]
                foes += new
                whole += sum(f.hp for f in new)
            while due and due[-1][0] <= now:
                _at, kind, count = due.pop()
                foes += [Unit(kind, kind.hp + kind.shield, self.path + rng.uniform(-3, 3), 0) for _ in range(count)]
                most, came = max(most, len(foes)), came + count * kind.gold
            if not foes:
                if not due and not boss:
                    break                        # 더 나올 것이 없고 다 잡았다
                continue
            # 병사들이 뭉친 크기. 칼을 든 상대는 둘레에 설 수 있는 만큼만 붙는다
            size = sum((2 * u.k.r + .15) ** 2 for u in mine)
            around = math.sqrt(size / math.pi)
            slots = 2 * math.pi * around + 2 * math.pi * foes[0].k.r + 2
            touching = 0.0
            for f in foes:
                k = f.k
                if k.melee and not k.fly:
                    room = touching + 2 * k.r + .1 <= slots
                    stop = 0 if room else 1.0 + 2 * k.r
                else:
                    room, stop = True, k.reach
                if f.far > stop:
                    f.far = max(stop, f.far - k.speed * DT)
                    if f.far > stop:
                        continue
                if k.melee and not k.fly:
                    if not room:
                        continue
                    touching += 2 * k.r + .1
                if now < f.next:
                    continue
                if f.goal is None or f.goal.hp <= 0:
                    live = [u for u in mine if u.hp > 0]
                    if not live:
                        break
                    if winged:                   # 못 때리는 하늘 병사는 안 쫓는다
                        live = [u for u in live if self.shot(k, u.k)]
                        if not live:
                            continue
                    f.goal = rng.choice(live)
                    if k.melee and not f.goal.k.melee and rng.random() < .5:       # 칼 든 병사가 앞에 선다
                        f.goal = rng.choice(live)
                elif f.goal.hp < .35 * (f.goal.k.hp + f.goal.k.shield) and len(mine) > 1 and rng.random() < .5:
                    f.goal = rng.choice(mine)            # 사람이 다친 병사를 뒤로 빼면 다른 병사를 때린다
                    if f.goal.hp <= 0 or winged and not self.shot(k, f.goal.k):
                        continue
                f.next = max(f.next, now - DT) + k.cool
                f.goal.hp -= self.shot(k, f.goal.k)
                if k.splash and rng.random() < k.splash:
                    other = rng.choice(mine)
                    other.hp -= self.shot(k, other.k) * .5
                if k.dies:                       # 터져서 스스로 죽는다. 돈은 안 된다
                    f.hp = 0
            # 병사들이 때린다. 가까운 것부터 저마다 고른다
            close = sorted((f for f in foes if f.far <= 8), key=lambda f: f.far)
            low = [f for f in close if not f.k.fly]
            for u in mine:
                k = u.k
                near = (close if k.guns[False] else [f for f in close if f.k.fly]) if k.guns[True] else low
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
                    if f.hp <= 0 and f.k not in big:
                        gold[u.owner] += f.k.gold
                if k.dies:
                    u.hp = 0
            if any(f.hp <= 0 for f in foes):
                foes = [f for f in foes if f.hp > 0]
            if any(u.hp <= 0 for u in mine):
                mine = [u for u in mine if u.hp > 0]
            if boss and not steps and not any(f.k in big for f in foes) and now > after:
                break
            if boss and steps and big and not any(f.k in big for f in foes):
                after, big = now + ready, []
        left = [[u.k for u in mine if u.owner == p] for p in range(len(armies))]
        alive = [f for f in foes if f.k in big]
        won = bool(mine) and not (boss and (alive or steps) or not boss and self.d.goal(n) == "clear" and (foes or due))
        total = sum((k.hp + k.shield) * many[k] for k in self.bosses) if boss else 1
        rest = (sum(max(0, f.hp) for f in alive) + sum((k.hp + k.shield) * many[k] for s in steps for k in s)) / total if boss else 0
        came -= sum(f.k.gold for f in foes if f.far > 8 and f.k not in big)       # 아직 못 온 것은 놓친 것으로 치지 않는다
        share = 1.0 if boss else min(1.0, sum(gold) / max(1, came))
        if d.rules["share"] == "even":
            gold = [sum(gold) / len(gold)] * len(gold)
        return {"left": left, "gold": gold, "time": now, "share": share, "won": won, "most": most,
                "health": sum(u.hp for u in mine) / max(1, sum(k.hp + k.shield for a in armies for k in a)), "rest": rest}

    # --- 힘의 어림 ---

    def power(self, army, goal):
        """그 상대에게 군대가 얼마나 센가: 초마다 깎는 양 × 버티는 양. goal 은 (종류, 한 사람 몫으로 1초에 들어오는 체력)."""
        foe, flow = goal
        hurt = stand = 0.0
        for k in army:
            s, whole = self.shot(k, foe), foe.hp + foe.shield
            if s:
                hurt += min(whole, whole / math.ceil(whole / s)) / k.cool * (1 + k.splash * .8)
            stand += (k.hp + k.shield) / (self.shot(foe, k) or .5)
        return hurt * stand * (min(1.0, hurt / flow) ** 2 if flow else 1.0)      # 들어오는 만큼 못 잡으면 쌓여서 무너진다

    def flow(self, n):
        """n 번째 상대: [((종류, 1초에 들어오는 체력), 무게)]. 섞여 나오면 들어오는 체력에 따라 무게를 나눈다."""
        rows = [((k, c * (k.hp + k.shield) / (gap if times > 1 else 10) / self.party), c * times * (k.hp + k.shield)) for _at, gap, times, c, k in self.waves[n]]
        total = sum(w for _g, w in rows)
        return [(g, w / total) for g, w in rows]

    def goals(self, n, open_=None):
        """돈을 쓸 때 보는 상대와 무게. 가까운 상대 셋을 보고, 뒤로 갈수록 보스를 더 본다. n 은 이긴 상대의 수."""
        heavy = .15 + 1.2 * (n / self.last) ** 2 + (2 if n >= self.d.needs() else 0)
        near = [k for k in (range(n, min(n + 3, self.last)) if open_ is None else open_[:3])]
        out = [(g, w) for k in near for g, w in self.flow(k)] + [((b, 0), heavy / len(self.bosses)) for b in self.bosses]
        return out or [(g, w) for g, w in self.flow(self.last - 1)]

    def moves(self, army, build, merge):
        """할 수 있는 일: (값, 새 군대, 이름). 돈이 모자란 것도 돌려준다."""
        out, done = [], set()
        if len(army) < self.d.rules["cap"]:
            out += [(price, army + [k], "병사" if k is self.base else k.name) for price, k in self.hired]
        for k in army:
            if k.name in done:
                continue
            done.add(k.name)
            rest = list(army)
            rest.remove(k)
            for c in build:
                steps, chain = [self.base, *self.line[c]], [self.line[c][-1], *self.chain[c]]
                price = 0
                for new in steps[steps.index(k) + 1:] if k in steps else ():      # 한 단계로는 티가 안 나도 이어서 올리면 세지는 것을 사람은 안다
                    price += new.row["price"]
                    out.append((price, rest + [new], new.name))
                if k in chain[:-1] and k in rest and merge != "never":
                    two, one = list(rest), chain[chain.index(k) + 1]
                    two.remove(k)
                    out.append((one.row.get("price", 0), two + [one], one.name))
        return out

    def spend(self, army, money, goals, build, merge="good", book=None):
        """돈을 쓴다. 힘이 값에 견주어 가장 많이 느는 일을 고른다. 그것이 조금 비싸면 다음 판까지 모은다."""
        total = sum(w for _f, w in goals)
        worth = lambda a: sum(w * math.log(max(1e-9, self.power(a, f))) for f, w in goals) / total
        fused = {k.name for row in self.chain for k in row}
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

    def play(self, heads=None, build=(0,), merge="good", pick="good", seed=0, patience=1.0):
        d, r, last = self.d, self.d.rules, self.last
        heads = heads or self.party
        rng = random.Random(seed * 77 + heads)
        armies, money, lives = [[self.base] * r["start_soldiers"] for _ in range(heads)], [r["start_minerals"]] * heads, [r["revives"]] * heads
        tries, endless, until = d.tries() or 10 ** 6, d.tries() is None, statistics.mean(r["minutes"]) * 60 * patience
        seen, again, retries, log, book, clock, paid = [0] * last, 10 ** 6 if r["repeats"] is None else r["repeats"], r["retries"], [], {}, 0.0, False
        def out(won, boss=None):
            return {"won": won, "round": len(log), "cleared": sum(s > 0 for s in seen), "boss": boss, "log": log, "book": book, "minutes": clock / 60, "armies": armies, "money": money,
                    "boss_time": boss["time"] if boss else 0, "again": again, "retries": r["retries"] - retries}
        while True:
            open_ = [n for n, s in enumerate(seen) if s == 0]
            done = last - len(open_)
            if done >= d.needs():
                if not d.bosses:
                    return out(True)
                if not paid:
                    money, paid = [m + r["boss_bonus"] for m in money], True
            repeat = [n for n, s in enumerate(seen) if 0 < s < tries] if again and not (endless and clock >= until) else []
            for p in range(heads):
                armies[p], money[p] = self.spend(armies[p], money[p], self.goals(done, open_), build, merge, book)
            clock += PREP_SECONDS
            n = self.choose(armies, open_, repeat, pick, rng, done >= d.needs(), endless)
            fight = self.fight(armies, last if n is None else n, rng.random())
            clock += fight["time"] + 2
            if n is None and fight["won"]:
                return out(True, fight)
            if n is not None:
                turn = min(seen[n] + 1, d.turns())
                log.append((n, turn, fight["health"], [len(a) for a in armies], fight["most"]))
                again -= turn > 1
                for p in range(heads):
                    money[p] += fight["gold"][p] * self.gold[n][turn - 1] + (d.foes[n]["bonus"] if turn == 1 and fight["won"] else 0)
                    money[p] -= min(money[p], r["heal_price"] * (1 if r["heal"] == "all" else len(fight["left"][p])))
                if fight["won"]:
                    seen[n] += 1
            armies = fight["left"]
            if not fight["won"]:
                if not retries:
                    return out(False, fight if n is None else None)
                retries -= 1                     # 모두 졌으면 준비실로 돌아가 첫 병사를 다시 받는다
                armies = [a or [self.base] * r["start_soldiers"] for a in armies]
            for p in range(heads):
                if not armies[p] and lives[p]:
                    lives[p] -= 1
                    armies[p] = [self.base]

    def choose(self, armies, open_, repeat, pick, rng, ready, endless=False):
        """다음 상대. None 이면 보스. ready 는 보스가 열렸는지."""
        if pick == "low":                       # 쉬운 것부터, 재도전도 가장 쉬운 것에 다 쓴다
            return repeat[0] if repeat else open_[0] if open_ and not (ready and self.bosses) else None if ready and self.bosses else open_[0]
        if pick == "blind":
            some = open_ + (repeat if rng.random() < .3 else [])
            return None if ready and self.bosses and (not some or rng.random() < .3) else rng.choice(some)
        some = armies[:2]
        worth = lambda group: sum(k.worth for a in group for k in a)
        before = max(1, worth(some))

        def test(n):
            """(남는 장사인가, 너끈한가). 사람이 상대의 설명과 앞판의 여유를 보고 하는 어림을 대신한다."""
            f, turn, runs = self.d.foes[n], 1 if n in open_ else 2, [self.fight(armies, n, rng.random()) for _ in range(2)]
            lost = sum(before - worth(r["left"][:2]) for r in runs) / 2
            gain = sum(sum(r["gold"][:2]) for r in runs) / 2 * self.gold[n][turn - 1] + (f["bonus"] * len(some) if turn == 1 else 0)
            return gain - lost, all(r["won"] for r in runs) and lost <= .3 * before
        if ready and self.bosses and endless and not repeat:
            return None                          # 벌 만큼 벌었다. 안 이긴 상대가 남았어도 보스로 간다
        for group in (open_[:3], repeat[-4:]):
            seen = {n: test(n) for n in group}
            safe = [n for n, (net, ok) in seen.items() if ok and (n in open_ or net > 0)]
            if safe:
                return max(safe, key=lambda n: seen[n][0])
        return None if ready and self.bosses else open_[0] if open_ else None
