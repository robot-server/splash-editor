#!/usr/bin/env python3
"""난이도 모의 — data/ 의 수치로 한 판을 끝까지 굴려 이기는 비율을 잰다.

    python3 simulate.py [--games 12] [--people 1,4] [--ways 익숙,서툼] [recipe.py 의 옵션]
    python3 simulate.py --ways 안나감,가까운곳만,혼자만,다써버림     # 한 가지 방법만 되풀이하기

게임 엔진이 아니다. 유닛의 체력·피해·사거리·속도와 도시의 길, 미네랄, 감염,
예비 대장까지는 규칙 그대로 굴리지만, 사람의 조작은 정해 둔 버릇으로 흉내 낸다.
그러니 숫자는 "이 설정이 저 설정보다 어려운가" 를 보는 데 쓴다.

    서툼      : 해가 져야 돌아오고, 다쳐도 물러서지 않고, 가까운 것부터 쏜다.
    익숙      : 마린 몇을 데리고 나가고, 해 지기 전에 돌아오고, 다치면 치료소에서 쉬고,
                자폭하는 것부터 쏜다.
    안나감    : 한 번도 안 뒤지고 무전기 앞에만 있는다. 나머지는 익숙한 사람과 같다.
    가까운곳만: 대피소에서 가까운 다섯 곳만 뒤진다.
    혼자만    : 마린을 안 뽑고 뒤지기만 한다.
    다써버림  : 발전기 몫을 안 남기고 마린을 뽑는다.
"""
from __future__ import annotations

import argparse
import collections
import math
import random

import recipe

DT = 0.21                    # 한 걸음 (5프레임)
FPS = 1 / recipe.FRAME
# (피해, 재사용 프레임, 사거리 타일, 초당 타일, 작은 유닛에게, 건물에게) — units.dat·weapons.dat 와 flingy.dat 의 값
COMBAT = {
    "survivor": (18, 15, 5.0, 4.0, 1.0, 1.0), "ally": (6, 15, 4.0, 4.0, 1.0, 1.0),
    "officer": (24, 22, 1.0, 4.0, 1.0, 0.25),
    "walker": (5, 8, 0.5, 5.5, 1.0, 1.0), "spitter": (10, 15, 4.0, 3.7, 0.5, 1.0),
    "runner": (500, 1, 0.3, 5.8, 0.5, 1.0), "giant": (20, 15, 0.8, 5.1, 1.0, 1.0),
}
BLOCK = {"#", "~"}
BUILDINGS = {"radio", "clinic", "workshop", "barricade", "bunker"}
WAYS = ("서툼", "익숙", "안나감", "가까운곳만", "혼자만", "다써버림")


class City:
    def __init__(self):
        rows = recipe.load_city()
        self.open = [[rows[y // 2][x // 2] not in BLOCK for x in range(96)] for y in range(96)]
        self.fields = {}

    def field(self, target):
        """target 까지의 걸음 수를 칸마다 적는다."""
        key = (int(target[0]), int(target[1]))
        if key not in self.fields:
            far = [[9999.0] * 96 for _ in range(96)]
            far[key[1]][key[0]] = 0
            queue = collections.deque([key])
            while queue:
                x, y = queue.popleft()
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    a, b = x + dx, y + dy
                    if 0 <= a < 96 and 0 <= b < 96 and self.open[b][a] and far[b][a] > 9000:
                        far[b][a] = far[y][x] + 1
                        queue.append((a, b))
            self.fields[key] = far
        return self.fields[key]

    def step(self, pos, target, dist):
        """길을 따라 dist 만큼 간다."""
        x, y = pos
        gap = math.hypot(target[0] - x, target[1] - y)
        if gap <= dist:
            return target
        far = self.field(target)
        cx, cy = min(95, max(0, int(x))), min(95, max(0, int(y)))
        best, bx, by = far[cy][cx], None, None
        for dx in (-2, -1, 0, 1, 2):
            for dy in (-2, -1, 0, 1, 2):
                a, b = cx + dx, cy + dy
                if (0 <= a < 96 and 0 <= b < 96 and far[b][a] < best
                        and self.open[(cy + b) // 2][(cx + a) // 2]):
                    best, bx, by = far[b][a], a + .5, b + .5
        if bx is None or gap < 3:
            bx, by = target
        d = math.hypot(bx - x, by - y) or 1
        return (x + (bx - x) / d * dist, y + (by - y) / d * dist)


class Unit:
    __slots__ = ("role", "pos", "hp", "armor", "cool", "owner", "goal", "sleep", "building")

    def __init__(self, role, pos, stats, owner, sleep=False):
        self.role, self.pos, self.owner, self.sleep = role, pos, owner, sleep
        self.hp, self.armor = stats[role]["hp"], stats[role]["armor"]
        self.cool, self.goal, self.building = 0.0, None, role in BUILDINGS


def gap(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


class Game:
    def __init__(self, city, rules, places, people, way, seed):
        self.city, self.r, self.p, self.way, self.skilled = city, rules, places, way, way != "서툼"
        self.rng, self.n, self.sec = random.Random(seed), people, rules["seconds"]
        self.radio = Unit("radio", tuple(places["radio"]), rules["stats"], None)
        self.foes, self.ours = [], [self.radio]
        self.scrap = [rules["start"]["scrap"]] * people
        self.medicine, self.reserve = rules["start"]["medicine"], rules["start"]["reserve"]
        self.heroes, self.sick, self.bite = [None] * people, [0.0] * people, [0.0] * people
        self.down, self.train = [0.0] * people, [0.0] * people
        self.goal, self.digging = [None] * people, [0.0] * people
        self.boarded = [False] * people
        self.rest = [0.0] * people
        for i in range(people):
            self.join(i)
            self.ours.append(Unit("barricade", tuple(places["barricades"][i]), rules["stats"], i))
        self.empty = [set() for _ in range(people)]      # 건물마다 사람마다 한 번
        near = sorted(range(len(places["search"])), key=lambda k: self.travel(places["search"][k]["pad"], tuple(places["rally"])))
        self.near, self.fuel, self.dark = set(near[:5]), 0, 0
        self.facing = tuple(places["rally"])
        self.log = collections.Counter()

    def join(self, i):
        self.heroes[i] = Unit("survivor", tuple(self.p["rally"]), self.r["stats"], i)
        self.ours.append(self.heroes[i])
        self.sick[i] = self.bite[i] = self.down[i] = 0

    # -- 사람의 판단 -------------------------------------------------
    def travel(self, a, b):
        return self.city.field(b)[min(95, int(a[1]))][min(95, int(a[0]))] * 0.85 / 4.0

    def choose(self, i, left):
        """남은 시간 안에 다녀올 수 있는 곳 가운데 품값이 좋은 곳."""
        hero, best = self.heroes[i], None
        if self.way == "안나감":
            return None
        worth = {"pharmacy": 45 if self.medicine < 2 else 15, "police": 80, "house": 45}
        for k, s in enumerate(self.p["search"]):
            if k in self.empty[i] or (self.way == "가까운곳만" and k not in self.near):
                continue
            pad = tuple(s["pad"])
            go, back = self.travel(hero.pos, pad), self.travel(pad, tuple(self.p["rally"]))
            spare = 8 if self.skilled else 0
            if go + self.sec["search"] + back + spare > left:
                continue
            value = worth.get(s["kind"]) or self.r["loot"][s["kind"]][0].get("scrap", 45)
            score = value / (go + self.sec["search"] + 3) * self.rng.uniform(.7, 1.3)
            if best is None or score > best[0]:
                best = (score, k)
        return best and best[1]

    def dig(self, i, k):
        spot = self.p["search"][k]
        pad = tuple(spot["pad"])
        self.empty[i].add(k)
        self.log["searched"] += 1
        roll = self.rng.random()
        gift = self.r["loot"][spot["kind"]][0 if roll < .5 else 1 if roll < .75 else 2 if roll < .875 else 3]
        self.scrap[i] += gift.get("scrap", 0)
        self.medicine += gift.get("medicine", 0)
        for role in ("ally", "officer"):
            for _ in range(gift.get(role, 0)):
                self.ours.append(Unit(role, pad, self.r["stats"], i))
        for role in self.r["foes"]:
            for _ in range(gift.get(role, 0)):
                self.foes.append(Unit(role, (pad[0] + self.rng.uniform(-1, 1), pad[1] + 1), self.r["stats"], None))

    def spend(self, i):
        """물자로 사람을 모은다. 자리가 모자라면 방벽을 짓는다."""
        self.train[i] = max(0, self.train[i] - DT)
        mine = [u for u in self.ours if u.owner == i]
        room = 8 * sum(u.role == "barricade" for u in mine)
        men = sum(u.role in ("ally", "officer") for u in mine)
        st = self.r["stats"]
        keep = 0 if self.way == "다써버림" else self.fuel
        if self.train[i] <= 0 and self.way != "혼자만":
            if men < room and self.scrap[i] >= st["ally"]["cost"] + keep:
                self.scrap[i] -= st["ally"]["cost"]
                self.train[i] = st["ally"]["build"]
                self.ours.append(Unit("ally", tuple(self.p["rally"]), st, i))
            elif men >= room and self.scrap[i] >= st["barricade"]["cost"] + keep:
                self.scrap[i] -= st["barricade"]["cost"]
                self.train[i] = st["barricade"]["build"]
                self.ours.append(Unit("barricade", self.rng.choice([tuple(b) for b in self.p["barricades"]]), st, i))

    # -- 한 걸음 -----------------------------------------------------
    def fight(self, unit, others, reach):
        """가까운 적을 고른다. 살아 있는 것을 건물보다 먼저 본다."""
        best, best_d = None, 1e9
        for o in others:
            dx, dy = o.pos[0] - unit.pos[0], o.pos[1] - unit.pos[1]
            if abs(dx) > reach or abs(dy) > reach:
                continue
            d = math.hypot(dx, dy) - (1.3 if o.building else 0)
            if self.skilled and o.role == "runner" and d <= reach:
                return o, d                      # 터지는 것부터 쏜다
            if d <= reach and d + (3 if o.building else 0) < best_d:
                best, best_d = o, d + (3 if o.building else 0)
        return best, (best_d - (3 if best and best.building else 0))

    def strike(self, unit, target):
        dmg, cool, _r, _s, small, big = COMBAT[unit.role]
        if unit.role == "runner":
            for o in self.ours:
                d = gap(o.pos, unit.pos) - (1.3 if o.building else 0)
                if d < 1.8:
                    o.hp -= dmg * (big if o.building else small) * (1 if d < .7 else .5 if d < 1.2 else .25)
            unit.hp = 0
            return
        hits = 0
        unit.cool -= DT * FPS
        while unit.cool <= 0:
            unit.cool += cool
            hits += 1
        target.hp -= hits * max(.5, dmg * (big if target.building or target.role == "giant" else small) - target.armor)

    def move_foe(self, f, target):
        reach = COMBAT[f.role][2]
        t, d = self.fight(f, self.ours, 5.5)
        if t and d <= reach and reach < 1:
            crowd = 10 if t.building else 6      # 한 표적 둘레에 설 수 있는 수
            if self.press[id(t)] >= crowd:
                return
            self.press[id(t)] += 1
        if t and d <= reach:
            self.strike(f, t)
        elif t:
            f.sleep = False
            f.pos = self.city.step(f.pos, t.pos, COMBAT[f.role][3] * DT)
        elif not f.sleep:
            f.pos = self.city.step(f.pos, target, COMBAT[f.role][3] * DT)

    def move_ours(self, u, goal, hold=True):
        if u.building:
            return
        reach = COMBAT[u.role][2]
        # 대피소 안에서는 보이는 적에게 다가가고, 밖에서는 사거리에 든 것만 쏜다.
        home = gap(u.pos, self.radio.pos) < 14 and hold
        t, d = self.fight(u, self.foes, max(9 if home else 0, reach + (2 if u.role == "officer" else 0)))
        if t and hold:
            if d <= reach:
                self.strike(u, t)
            else:
                u.pos = self.city.step(u.pos, t.pos, COMBAT[u.role][3] * DT)
        elif goal and gap(u.pos, goal) > .6:
            u.pos = self.city.step(u.pos, goal, COMBAT[u.role][3] * DT)

    def tick(self, target, goals, run=False):
        self.press = collections.Counter()
        for f in self.foes:
            self.move_foe(f, target)
        for u in self.ours:
            if not u.building:
                self.move_ours(u, goals(u), hold=not (run and u.role == "survivor"))
        self.foes = [f for f in self.foes if f.hp > 0]
        self.ours = [u for u in self.ours if u.hp > 0]
        for i, h in enumerate(self.heroes):
            if h is None or self.boarded[i]:
                continue
            if h.hp <= 0:
                self.heroes[i] = None
                self.log["killed"] += 1
                continue
            hurt = h.hp < self.r["stats"]["survivor"]["hp"] and self.sick[i] <= 0
            resting = hurt and gap(h.pos, self.p["clinic"]["pad"]) < 1.5
            self.rest[i] = self.rest[i] + DT if resting else 0
            if self.rest[i] >= self.sec["rest"]:
                self.rest[i], h.hp = 0, self.r["stats"]["survivor"]["hp"]
                self.log["rested"] += 1
            touch = any(self.r["foes"][f.role].get("bites") and gap(f.pos, h.pos) < 1.3 for f in self.foes)
            if self.sick[i] > 0:
                self.sick[i] -= DT
                if gap(h.pos, self.p["clinic"]["pad"]) < 1.5 and self.medicine:
                    self.medicine -= 1
                    self.sick[i], h.hp = 0, self.r["stats"]["survivor"]["hp"]
                    self.log["cured"] += 1
                elif self.sick[i] <= 0:
                    self.ours.remove(h)
                    self.heroes[i] = None
                    self.foes += [Unit("walker", h.pos, self.r["stats"], None) for _ in range(2)]
                    self.log["turned"] += 1
            else:
                self.bite[i] = self.bite[i] + DT if touch else max(0, self.bite[i] - DT)
                if self.bite[i] >= self.sec["bite"]:
                    self.bite[i], self.sick[i] = 0, self.sec["infection"]
                    self.log["bitten"] += 1

    def refill(self):
        for i in range(self.n):
            if self.heroes[i] is None:
                self.down[i] += DT
                if self.down[i] >= self.sec["revive"] and self.reserve:
                    self.reserve -= 1
                    self.join(i)

    def lost(self):
        return self.radio.hp <= 0 or (not self.reserve and all(h is None for h in self.heroes))

    # -- 낮·밤·탈출 ---------------------------------------------------
    def day(self, n, night):
        self.goal, self.fuel, self.dark = [None] * self.n, night.get("fuel", 0), 0
        self.blackout = night.get("blackout", {})
        spots = {s["name"]: tuple(s["nap"]) for s in self.p["search"]}
        for spot, role, count in night["sleepers"]:
            for _ in range(count):
                x, y = spots[spot]
                self.foes.append(Unit(role, (x + self.rng.uniform(-1, 1), y + self.rng.uniform(-1, 1)),
                                      self.r["stats"], None, sleep=True))
        if n:
            for u in self.ours:
                if not u.building:
                    u.hp = self.r["stats"][u.role]["hp"]
            for i in range(self.n):
                if self.heroes[i] is None:
                    self.join(i)
        rally, clinic = tuple(self.p["rally"]), tuple(self.p["clinic"]["pad"])
        escort = set()
        if self.skilled and n:       # 둘째 날부터 여섯까지, 절반만 데리고 나선다
            for i in range(self.n):
                men = [u for u in self.ours if u.owner == i and u.role in ("ally", "officer")]
                escort |= {id(u) for u in men[:min(6, len(men) // 2)]}
        t = 0.0
        while t < self.sec["day"]:
            left = self.sec["day"] - t
            for i, h in enumerate(self.heroes):
                if h is None:
                    self.goal[i] = None
                    continue
                if self.goal[i] in self.empty[i] or self.goal[i] is None:
                    self.goal[i] = self.choose(i, left)
                k = self.goal[i]
                if k is not None and gap(h.pos, self.p["search"][k]["pad"]) < 1:
                    self.digging[i] += DT
                    if self.digging[i] >= self.sec["search"]:
                        self.digging[i], self.goal[i] = 0, None
                        self.dig(i, k)
                else:
                    self.digging[i] = 0

            def goals(u):
                i = u.owner
                h, k = self.heroes[i], self.goal[i]
                if h is None:
                    return rally
                if u is h:
                    if (self.sick[i] > 0 and self.medicine) or (self.skilled and h.hp < 75):
                        return clinic
                    if self.rest[i]:
                        return h.pos
                    return tuple(self.p["search"][k]["pad"]) if k is not None else rally
                return h.pos if id(u) in escort else rally
            self.tick(self.radio.pos, goals)
            self.refill()
            for i in range(self.n):
                self.spend(i)
            if self.lost():
                return False
            t += DT
        return True

    def wave(self, w, where):
        at = tuple(self.p["entries"][where])
        for role in self.r["foes"]:
            count = w.get(role, 0) + (self.n - 1) * w.get("more", {}).get(role, 0)
            for _ in range(count):
                self.foes.append(Unit(role, (min(95, max(0, at[0] + self.rng.uniform(-2, 2))),
                                             min(95, max(0, at[1] + self.rng.uniform(-2, 2)))), self.r["stats"], None))

    def pay(self):
        """밤이 되면 발전기 몫을 걷고, 못 낸 사람 수를 적는다."""
        for i in range(self.n):
            if self.scrap[i] >= self.fuel:
                self.scrap[i] -= self.fuel
            else:
                self.dark += 1
                self.log["dark"] += 1
        self.fuel = 0

    def night(self, waves, length, target, escape=False):
        rally, clinic, radio = tuple(self.p["rally"]), tuple(self.p["clinic"]["pad"]), self.radio.pos
        for f in self.foes:
            f.sleep = False
        plan = [(w, self.rng.choice(list(self.p["entries"]))) for w in waves]
        t, warned, sent = 0.0, 0, 0
        post = rally
        while t < length:
            if warned < len(plan) and t >= plan[warned][0]["at"] - self.sec["warning"]:
                gate = self.p["gates"][plan[warned][1]]
                post = (radio[0] + (gate[0] - radio[0]) * .4, radio[1] + (gate[1] - radio[1]) * .4)
                warned += 1
            if sent < len(plan) and t >= plan[sent][0]["at"]:
                self.wave(*plan[sent])
                if not sent and not escape:
                    for _ in range(self.dark):
                        self.wave(self.blackout, plan[sent][1])
                sent += 1

            def goals(u):
                i = u.owner
                if escape:
                    h = self.heroes[i]
                    return target if u is h or h is None or self.boarded[i] else h.pos
                h = self.heroes[i]
                if u is h and ((self.sick[i] > 0 and self.medicine) or (self.skilled and h.hp < 60) or self.rest[i]):
                    return clinic
                return post
            self.tick(target if escape else radio, goals, run=escape)
            if escape:
                for i, h in enumerate(self.heroes):
                    if h and not self.boarded[i] and gap(h.pos, target) < 2.5:
                        self.boarded[i] = True
                        self.ours.remove(h)
                        self.log["escape_time"] = int(t)
                if all(h is None or self.boarded[i] for i, h in enumerate(self.heroes)):
                    break
            else:
                self.refill()
                for i in range(self.n):
                    self.spend(i)
                if self.lost():
                    return False
            t += DT
        return True

    def play(self):
        for n, night in enumerate(self.r["nights"]):
            if not self.day(n, night):
                return f"{n + 1}번째 낮"
            self.log[f"men{n + 1}"] = sum(u.role in ("ally", "officer") for u in self.ours)
            self.pay()
            if not self.night(night["waves"], self.sec["night"], self.radio.pos):
                return f"{n + 1}번째 밤"
            self.log[f"radio{n + 1}"] = int(self.radio.hp)
        spot = tuple(self.rng.choice(self.p["pickups"])["at"])
        self.night(self.r["escape_waves"], self.sec["escape"], spot, escape=True)
        return "탈출" if any(self.boarded) else "탈출 실패"


def measure(rules, places, games=12, crowd=(1, 2, 3, 4), ways=("서툼", "익숙")):
    city, rows = City(), []
    for n in crowd:
        for way in ways:
            total, ends, boarded = collections.Counter(), collections.Counter(), 0
            for seed in range(games):
                game = Game(city, rules, places, n, way, seed)
                ends[game.play()] += 1
                total.update(game.log)
                boarded += sum(game.boarded)
            rows.append({"people": n, "way": way, "win": ends["탈출"] / games, "ends": dict(ends),
                         "boarded": boarded / games, **{key: v / games for key, v in total.items()}})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=12)
    ap.add_argument("--people", default="1,2,3,4")
    ap.add_argument("--ways", default="서툼,익숙")
    a, rest = ap.parse_known_args()
    rules, places, _theme = recipe.configure(recipe.parser().parse_args(["x", *rest]))
    ways = a.ways.split(",")
    if set(ways) - set(WAYS):
        raise SystemExit(f"--ways 는 {', '.join(WAYS)} 가운데서 고릅니다.")
    nights = range(1, len(rules["nights"]) + 1)
    print("인원 방법  탈출률 | 밤마다 마린·파뱃 수 | 밤 뒤 무전기 체력 | 뒤진곳 정전 감염 치료 전사 변함 | 진 곳")
    for r in measure(rules, places, a.games, [int(n) for n in a.people.split(",")], ways):
        men = "/".join(f"{r.get(f'men{n}', 0):.1f}" for n in nights)
        radio = "/".join(f"{r.get(f'radio{n}', 0):.0f}" for n in nights)
        ends = ", ".join(f"{k} {v}" for k, v in sorted(r["ends"].items()) if k != "탈출")
        print(f"{r['people']}인 {r['way']} {r['win']:.0%} | {men} | {radio} | "
              + " ".join(f"{r.get(k, 0):.1f}" for k in ("searched", "dark", "bitten", "cured", "killed", "turned"))
              + f" | {ends}", flush=True)


if __name__ == "__main__":
    main()
