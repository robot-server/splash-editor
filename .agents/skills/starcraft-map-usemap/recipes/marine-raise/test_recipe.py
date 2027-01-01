"""마린 키우기 골격 검사: python3 test_recipe.py   (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)

트리거는 이 파일의 작은 해석기로 돌린다. 싸움은 정해진 비율로 잡고 정해진 때에 건물을 부수는 것으로
대신하므로, 진행이 멈추지 않는지와 승패가 맞게 나는지만 본다. 난이도는 balance.py 가 본다.
"""
import copy
import glob
import itertools
import os
import re
import subprocess
import sys
import tempfile
import unittest

import balance
import recipe
import scmap

STATS = recipe.unit_table()
CYCLE, FOE = recipe.CYCLE, recipe.FOE
EXAMPLES = os.path.join(recipe.HERE, "examples")
DESERT, HARBOR, JUNGLE = (os.path.join(EXAMPLES, n + ".json") for n in ("desert-burrows", "frozen-harbor", "jungle-base"))
EXTRAS = os.path.join(EXAMPLES, "options", "jungle-extras.json")
SECOND = {path: os.path.join(EXAMPLES, "options", n + ".json") for path, n in ((DESERT, "second-desert"), (HARBOR, "second-harbor"))}
MARK = "※"
QUIET = {"Set Alliance Status", "Run AI Script", "Center View", "Set Mission Objectives", "Leaderboard Computer Players",
         "Leader Board Points", "Minimap Ping", "Preserve Trigger", "Play WAV", "Order"}


def parse(text):
    out = []
    for block in text.split(scmap.TRIGGER_SEP):
        owners = [int(n) for n in re.findall(r"Player (\d+)", block[:block.index("{")])]
        head, body = block.split("Actions:")
        rows = [[(name, [a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,]+', args)])
                 for name, args in re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M)] for part in (head, body)]
        out.append({"owners": owners, "when": rows[0], "do": rows[1], "done": set()})
    return out


class Game:
    """트리거 해석기. smash 는 [(건물, 초)], kill 은 한 바퀴에 잡는 적의 비율이다."""

    def __init__(self, plan, seats, smash=(), kill=.5, leave=None):
        self.rows, self.plan, self.kill = parse(plan.triggers()), plan, kill
        self.present, self.smash, self.leave = set(seats), list(smash), leave or {}
        self.deaths, self.score, self.ore, self.switch, self.result = {}, {}, {}, set(), {}
        self.time, self.said, self.foes, self.made = 0.0, [], [], []    # foes: [유닛, 로케이션, 남은 바퀴], made: (초, 유닛, 수, 로케이션)
        self.standing = {f"nest-{n['id']}": n["unit"] for n in plan.nests}
        self.hero, self.elite, self.healer = (plan.name(plan.hero[k]) for k in ("id", "elite", "healer"))
        self.boss = plan.foes[plan.boss["foe"]]["unit"]
        self.army = {p: {self.hero: plan.hero["start"], self.elite: 0, self.healer: 0} for p in range(1, 9)}
        if plan.second:
            self.second, self.second_elite = (plan.name(plan.second[k]) for k in ("id", "elite"))
            for mine in self.army.values():
                mine.update({self.second: 0, self.second_elite: 0})
        if plan.ranks:
            self.apex = plan.name(plan.hero["apex"])
            for mine in self.army.values():
                mine[self.apex] = 0
        self.stands, self.courier = {}, {}      # 자리 → 부대가 서 있는 로케이션 / 심부름꾼이 서 있는 로케이션
        self.healed, self.moves, self.removed = [], [], []

    def who(self, word, me):
        return me if word == "Current Player" else int(word.split()[-1])

    def seated(self, who):
        """게임이 죽음 수를 바꿔 주는 자리인가. 빈 사람 자리, 나가거나 진 사람 자리, 맵에서 안 쓰는 자리의 Set Deaths 는 조용히 무시된다."""
        return who == FOE or who in self.present and who not in self.result

    @staticmethod
    def compare(value, how, number):
        return {"At least": value >= int(number), "At most": value <= int(number), "Exactly": value == int(number)}[how]

    def count(self, owner, unit, place=None):
        if owner == FOE:
            men = sum(unit in ("Men", f[0]) and place in (None, f[1]) for f in self.foes)
            return men + sum(u == unit and place in (None, at) for at, u in self.standing.items())
        if unit == recipe.COURIER:
            return int(self.courier.get(owner) == place)
        if unit == self.healer:                 # 뽑히는 곳은 본진이나 따로 떨어진 생산 구역이다
            return self.army[owner][unit] if place in (None, "base" if self.plan.d["base"] else "home") else 0
        total = sum(self.army[owner].values()) if unit == "Men" else self.army[owner].get(unit, 0)
        return total if place is None or self.stands.get(owner) == place else 0

    def holds(self, me, name, a):
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return self.compare(self.time / .672, *a)
        if name == "Deaths":
            return self.compare(self.deaths.get((self.who(a[0], me), a[1]), 0), a[2], a[3])
        if name == "Score":
            return self.compare(self.score.get(self.who(a[0], me), 0), a[2], a[3])
        if name == "Accumulate":
            return self.compare(self.ore.get(self.who(a[0], me), 0), a[1], a[2])
        if name == "Bring":
            if a[0] == "Force 1":
                return self.compare(sum(self.count(p, a[1], a[2]) for p in self.present), a[3], a[4])
            return self.compare(self.count(self.who(a[0], me), a[1], a[2]), a[3], a[4])
        if name == "Command":
            return self.compare(self.count(self.who(a[0], me), a[1]), a[2], a[3])
        if name == "Switch":
            return (a[0] in self.switch) == (a[1] == "set")
        raise AssertionError(f"모르는 조건 {name}")

    @staticmethod
    def change(table, key, how, number):
        old = table.get(key, 0)
        table[key] = max(0, {"Set To": int(number), "Add": old + int(number), "Subtract": old - int(number)}[how])

    def act(self, me, name, a):
        if name == "Set Deaths":
            if self.seated(self.who(a[0], me)):
                self.change(self.deaths, (self.who(a[0], me), a[1]), a[2], a[3])
        elif name == "Set Score":
            self.change(self.score, self.who(a[0], me), a[1], a[2])
        elif name == "Set Resources":
            self.change(self.ore, self.who(a[0], me), a[1], a[2])
        elif name == "Set Switch":
            self.switch.add(a[0])
        elif name == "Create Unit":
            owner, n = self.who(a[0], me), int(a[2])
            if owner == FOE:
                self.foes += [[a[1], a[3], 25] for _ in range(n)]
                self.made.append((self.time, a[1], n, a[3]))
            else:
                self.army[owner][a[1]] += n
        elif name in ("Modify Unit Hit Points", "Modify Unit Shield Points"):
            if name.endswith("Hit Points"):
                self.healed.append((me, a[-1]))
        elif name == "Remove Unit":
            owner = self.who(a[0], me)
            if a[1] == "Any unit":
                self.removed.append(owner)
            else:
                self.army[owner][a[1]] = 0
        elif name == "Remove Unit At Location" and a[1] == recipe.COURIER:
            self.courier.pop(self.who(a[0], me), None)
        elif name == "Remove Unit At Location":
            self.army[self.who(a[0], me)][a[1]] -= int(a[2])
        elif name == "Move Unit":
            if a[1] == recipe.COURIER:
                self.courier[me] = a[4]
            else:
                self.moves.append((me, a[3], a[4]))
                self.stands[me] = a[4]
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.append((round(self.time), me, a[1]))
        elif name not in QUIET:
            raise AssertionError(f"모르는 액션 {name}")

    def fight(self):
        for f in self.foes:
            f[2] -= 1
            if f[2] <= 0 and f[0] != self.boss:
                f[1] = "heal"
        dead = self.foes[:round(len(self.foes) * self.kill + .49)] if self.kill else []
        self.foes = self.foes[len(dead):]
        for i, f in enumerate(dead):
            seat = sorted(self.present)[i % len(self.present)]
            self.change(self.score, seat, "Add", STATS[str(self.plan.number(f[0]))]["destroy_score"])

    def cycle(self):
        for seat, when in self.leave.items():
            if self.time >= when:
                self.present.discard(seat)
        while self.smash and self.time >= self.smash[0][1]:
            self.standing.pop("nest-" + self.smash.pop(0)[0], None)
        for me in sorted(self.present) + [FOE]:
            for row in self.rows:
                if me in row["owners"] and me not in row["done"] and me not in self.result and all(self.holds(me, *c) for c in row["when"]):
                    if not any(n == "Preserve Trigger" for n, _a in row["do"]):
                        row["done"].add(me)
                    for call in row["do"]:
                        self.act(me, *call)
        self.fight()
        self.time += CYCLE

    def until(self, seconds):
        while self.time < seconds:
            self.cycle()
        return self

    def run(self, limit=3000):
        while self.time < limit and len(self.result) < len(self.present):
            self.cycle()
        return self

    def came(self, place, unit=None):
        return sum(n for _t, u, n, at in self.made if at == place and unit in (None, u))


def schedule(plan, every=70, order=None):
    final = plan.d["final"]
    order = order or sorted((n["id"] for n in plan.nests), key=lambda k: k == final)
    return [(k, every * (i + 1)) for i, k in enumerate(order)]


def total(groups):
    return sum(sum(g.values()) for g in groups)


class Flow(unittest.TestCase):
    """두 설계로 처음부터 끝까지."""

    @classmethod
    def setUpClass(cls):
        cls.plans = [recipe.Plan(STATS, p) for p in (DESERT, HARBOR)]

    def test_every_party_wins(self):
        """누가 앉든 이기고, 쏟아지는 적은 몇 명이 앉든 정한 인원(party)만큼 나온다."""
        for plan in self.plans:
            for n in plan.seats:
                for seats in itertools.combinations(plan.seats, n):
                    with self.subTest(design=plan.d["concept"][:10], seats=seats):
                        g = Game(plan, seats, schedule(plan)).run()
                        self.assertEqual(g.result, dict.fromkeys(seats, "Victory"))
                        self.assertEqual(set(g.removed), set(plan.seats) - set(seats))
                        for nest in plan.nests:
                            if not nest.get("stream"):
                                self.assertEqual(g.came(f"nest-{nest['id']}"), total(nest["bursts"]) * plan.party, nest["id"])

    def test_someone_always_sends(self):
        """보스를 잡을 때까지 돈벌이가 되는 적이 30초 넘게 끊기지 않는다."""
        for plan in self.plans:
            g = Game(plan, [1], schedule(plan)).run()
            times = [0] + sorted(t for t, u, _n, _at in g.made if u != g.boss) + [g.time]
            self.assertLess(max(b - a for a, b in zip(times, times[1:])), 30)

    def test_wiped_out_loses(self):
        """부대도 돈도 없으면 진다. 한 사람이라도 버티면 지지 않는다."""
        for plan in self.plans:
            g = Game(plan, [1, 2], kill=0).until(30)
            for p in (1, 2):
                g.army[p], g.ore[p] = dict.fromkeys(g.army[p], 0), 0
            g.ore[2] = plan.hero["price"]
            g.until(90)
            self.assertEqual(g.result, {})
            self.assertTrue(any(p == 1 and plan.say("wiped")[4:12] in text for _t, p, text in g.said))
            g.ore[2] = 0
            self.assertEqual(g.run(200).result, {1: "Defeat", 2: "Defeat"})

    def test_mail_saves_a_friend(self):
        plan = self.plans[0]
        g = Game(plan, [1, 2], kill=0).until(30)
        g.army[1], g.ore[1], g.ore[2] = dict.fromkeys(g.army[1], 0), 0, 5000
        g.courier[2] = "mail1"
        g.until(33)
        self.assertEqual((g.ore[1], g.ore[2], g.courier[2]), (plan.d["mail"]["amount"], 5000 - plan.d["mail"]["amount"], "mailroom"))
        g.courier[2] = "mail3"          # 빈 자리에는 보내지지 않는다
        g.until(36)
        self.assertEqual((g.ore[2], g.courier[2]), (5000 - plan.d["mail"]["amount"], "mailroom"))

    def test_score_needs_the_pad(self):
        """점수는 환전 비콘에 올라가야 돈이 된다."""
        plan = self.plans[0]
        g = Game(plan, [1], kill=0).until(3)
        g.score[1], before = 1234, g.ore[1]
        g.until(6)
        self.assertEqual(g.ore[1], before)
        g.stands[1] = "exchange"
        g.until(10)
        self.assertEqual((g.ore[1] - before, g.score[1]), (plan.d["exchange"][0][1], 234))

    def test_elite_costs_one_and_ore(self):
        plan = self.plans[0]
        price = plan.d["elite"]["price"]
        g = Game(plan, [1], kill=0).until(3)
        g.stands[1], g.ore[1] = "elite", price * 2 + 10
        g.until(10)
        self.assertEqual((g.army[1][g.hero], g.army[1][g.elite], g.ore[1]), (plan.hero["start"] - 2, 2, 10))

    def test_healing(self):
        """회복 자리에서는 그 자리만, 치료 유닛을 뽑으면 어디에 있든 모두 낫는다."""
        g = Game(self.plans[0], [1], kill=0).until(3)
        self.assertEqual(g.healed, [])
        g.stands[1] = "heal"
        g.cycle()
        self.assertEqual(g.healed, [(1, "heal")])
        g.stands[1], g.army[1][g.healer] = "burst-den1", 1
        g.cycle()
        self.assertEqual((g.healed[1:], g.army[1][g.healer]), ([(1, "Anywhere")], 0))

    def test_locked_roads(self):
        for plan in self.plans:
            for room in (r for r in plan.d["rooms"] if r.get("lock")):
                area, back = f"lock-{room['id']}", f"back-{room['id']}"
                g = Game(plan, [1], [(k, 10) for k in room["lock"][:-1]], kill=0).until(30)
                g.stands[1] = area
                g.cycle()
                self.assertEqual(g.stands[1], back)
                g.standing.pop("nest-" + room["lock"][-1])
                g.until(40)
                g.stands[1] = area
                g.until(45)
                self.assertEqual(g.stands[1], area)

    def test_warp_opens_later(self):
        for plan in self.plans:
            g = Game(plan, [1], [(plan.d["warp"]["after"], 40)], kill=0)
            g.stands[1] = "warp"
            self.assertEqual(g.until(38).stands[1], "warp")
            self.assertEqual(g.until(50).stands[1], "warp-out")

    def test_traps_spring_once(self):
        plan = self.plans[1]
        g = Game(plan, [1, 2], kill=1).until(5)
        g.stands[1] = "trap1"
        g.until(20)
        self.assertEqual(g.came("trap1"), total([plan.d["traps"][0]["foes"]]) * 2)

    def test_boss_must_die(self):
        for plan in self.plans:
            g = Game(plan, [1], schedule(plan, 5), kill=0).until(200)
            self.assertEqual((g.count(FOE, g.boss), g.result), (plan.boss["count"], {}))
            g.kill = 1
            self.assertEqual(g.run(260).result, {1: "Victory"})

    def test_player_leaves(self):
        """나가도 적은 줄지 않고, 남은 사람은 끝까지 한다."""
        plan = self.plans[0]
        g = Game(plan, [1, 3], schedule(plan), leave={3: 200}).run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertNotIn(3, g.removed)
        self.assertEqual(g.came("nest-attic3"), total(plan.nests[plan.order["attic3"]]["bursts"]) * plan.party)

    def test_scale_follows_who_is_here(self):
        """scale 을 켠 설계는 나간 사람 몫이 끊긴다."""
        plan = recipe.Plan(STATS, {**recipe.load(DESERT), "scale": 1})
        g = Game(plan, [1, 3], schedule(plan), leave={3: 200}).run()
        self.assertEqual(g.came("nest-attic3"), total(plan.nests[plan.order["attic3"]]["bursts"]))

    def test_anyone_may_leave(self):
        """누가 언제 나가도 남은 사람은 끝까지 한다. 적은 그대로 나온다."""
        for plan in self.plans + [paired(p) for p in (DESERT, HARBOR)]:
            everyone = list(plan.seats)
            for gone in everyone:
                for when in (5, 300):
                    with self.subTest(design=plan.d["concept"][:10], second=bool(plan.second), gone=gone, when=when):
                        g = Game(plan, everyone, schedule(plan), leave={gone: when}).run()
                        self.assertEqual(g.result, dict.fromkeys([p for p in everyone if p != gone], "Victory"))
                        for nest, at in schedule(plan):
                            if at > when + 10 and not plan.nests[plan.order[nest]].get("stream"):
                                self.assertEqual(g.came("nest-" + nest), total(plan.nests[plan.order[nest]]["bursts"]) * plan.party, nest)

    def test_variables_live_where_the_game_keeps_them(self):
        """죽음 수를 바꾸는 자리는 늘 있는 적(Player 8)과 자기 자신뿐이다. 변수끼리도, 맵에 놓은 유닛과도 겹치지 않는다."""
        for plan in self.plans + [paired(p) for p in (DESERT, HARBOR)]:
            text = plan.triggers()
            self.assertEqual(set(re.findall(r'Set Deaths\("([^"]+)", "([^"]+)"', text)) - {("Player 8", u) for u in (recipe.ALIVE, recipe.DONE, *plan.hold().values())},
                             {("Current Player", recipe.IDLE)})
            self.assertEqual(set(re.findall(r'\tDeaths\("([^"]+)"', text)), {"Player 8", "Current Player"})
            used = [recipe.IDLE, recipe.ALIVE, recipe.DONE, *plan.hold().values()]
            self.assertEqual(len(used), len(set(used)))
            self.assertFalse(set(used) & ({plan.name(n) for n, *_ in plan.units()} | {f["unit"] for f in plan.foes.values()}))
        shy = recipe.Plan(STATS, DESERT, extra={"units": [["Dark Swarm", 40, 100, 12]], "triggers": ['Deaths("Player 8", "Cave (Unused)", Exactly, 0)']})
        self.assertFalse({"Dark Swarm", "Cave (Unused)"} & set(shy.hold().values()))
        self.assertGreaterEqual(len(recipe.SPARE), 5 + 32 + 1)      # 가장 큰 설계도 담는다

    def test_any_order_in_a_room(self):
        plan = self.plans[1]
        order = [n["id"] for n in plan.nests]
        order[:7], order[7:13] = order[6::-1], order[12:6:-1]
        self.assertEqual(Game(plan, [2], schedule(plan, 60, order)).run().result, {2: "Victory"})

    def test_no_eud(self):
        for plan in self.plans:
            text = plan.triggers()
            self.assertNotRegex(text, r"Memory|Masked")
            self.assertTrue(all(1 <= int(n) <= 8 for n in re.findall(r'"Player (\d+)"', text)))
            self.assertEqual(set(re.findall(r'Play WAV\("([^"]+)"', text)), {recipe.DING})


class Base(unittest.TestCase):
    """기본 설계: 작은 시작 구역, 따로 떨어진 생산 구역, 깔린 떼, 정신체를 다 잡으면 공짜 영웅."""

    @classmethod
    def setUpClass(cls):
        cls.plan = recipe.Plan(STATS, JUNGLE)
        cls.brains = cls.plan.d["elite"]["after"]

    def test_every_party_wins(self):
        """누가 앉아도, 누가 나가도 끝까지 간다."""
        for n in self.plan.seats:
            for seats in itertools.combinations(self.plan.seats, n):
                with self.subTest(seats=seats):
                    self.assertEqual(Game(self.plan, seats, schedule(self.plan)).run().result, dict.fromkeys(seats, "Victory"))
        for gone in self.plan.seats:
            g = Game(self.plan, list(self.plan.seats), schedule(self.plan), leave={gone: 200}).run()
            self.assertEqual(g.result, {p: "Victory" for p in self.plan.seats if p != gone})

    def test_start_has_no_beacons(self):
        """시작 구역에는 메딕과 고스트만 서 있고, 생산과 업글은 그 밖에 있다. 돈은 0원이다."""
        kinds = {self.plan.name(n) for n, *_ in self.plan.units()}
        self.assertFalse(kinds & set(recipe.PADS.values()))
        x0, y0, x1, y1 = self.plan.locations()["home"]
        inside = [self.plan.name(n) for n, x, y, owner, _s in self.plan.units() if x0 <= x < x1 and y0 <= y < y1 and n not in (101, 214)]
        self.assertEqual(set(inside), {"Terran Marine", *recipe.KEEPERS.values()})
        self.assertEqual((Game(self.plan, [1]).until(5).ore[1], self.plan.hero["start"]), (0, 1))

    def test_upgrades_start_at_zero(self):
        """공·방업은 0단계부터다. 2단계부터 요구하는 연구소가 사람마다 하나씩 있다."""
        self.assertEqual(recipe.START_LEVEL, 0)
        labs = [owner for n, _x, _y, owner, _s in self.plan.units() if self.plan.name(n) == "Terran Science Facility"]
        self.assertEqual(labs, list(self.plan.seats))

    def test_foes_do_not_follow_the_party(self):
        """몇 명이 앉든 적은 같은 수가 나온다. 혼자라고 봐주지 않고, 여럿이라고 늘리지 않는다."""
        came = [sorted((u, n, at) for _t, u, n, at in Game(self.plan, seats, schedule(self.plan), kill=0).until(1000).made if not at.startswith("nest") or at.endswith("brain1"))
                for seats in ([3], [1, 2], [1, 2, 3, 4])]
        self.assertEqual(came[0], came[1])
        self.assertEqual(came[0], came[2])
        laid = sum(n for _u, n, at in came[0] if at.startswith("horde"))
        self.assertEqual(laid, sum(self.plan.laid(n) for h in self.plan.d["hordes"] for n in h["foes"].values()))

    def test_scale_is_there_when_asked(self):
        """scale 을 켜면 앉은 사람 수에 따라 적이 는다."""
        plan = recipe.Plan(STATS, {**recipe.load(JUNGLE), "scale": 1})
        solo, four = (sum(n for t, _u, n, at in Game(plan, seats, kill=0).until(6).made if at.startswith("horde")) for seats in ([2], [1, 2, 3, 4]))
        self.assertEqual(solo, total([h["foes"] for h in plan.d["hordes"]]))
        self.assertTrue(2 * solo <= four <= 2.6 * solo)

    def test_recruits_walk_out_of_the_base(self):
        g = Game(self.plan, [1], kill=0).until(5)
        g.stands[1] = "base"
        g.cycle()
        self.assertEqual(g.stands[1], "arrive")

    def test_heroes_come_after_the_brains(self):
        """정신체를 다 잡기 전에는 고스트 앞에 서도 그대로고, 다 잡으면 공짜로 바뀐다."""
        g = Game(self.plan, [1], [(b, 10) for b in self.brains[:-1]], kill=0).until(30)
        g.stands[1], g.army[1][g.hero] = "exchange", 2
        self.assertEqual(g.until(35).army[1][g.elite], 0)
        g.standing.pop("nest-" + self.brains[-1])
        g.stands[1] = "exchange"
        ore = g.ore[1]
        g.until(45)
        self.assertEqual((g.army[1][g.hero], g.army[1][g.elite], g.ore[1] >= ore), (0, 2, True))

    def test_field_medic_takes_points(self):
        g = Game(self.plan, [1], kill=0).until(5)
        g.stands[1], g.score[1] = "aid1", 50
        g.cycle()
        self.assertNotIn((1, "aid1"), g.healed)
        g.score[1] = 150
        g.cycle()
        self.assertEqual(((1, "aid1") in g.healed, g.score[1]), (True, 50))


class Extras(unittest.TestCase):
    """기본 설계에 얹는 선택 항목: 사람 수 환전, 영웅 단계, 난이도 고르기, 돈 주기."""

    @classmethod
    def setUpClass(cls):
        cls.all = recipe.load(EXTRAS)["options"]
        cls.base = recipe.Plan(STATS, JUNGLE)
        cls.plan = recipe.Plan(STATS, recipe.with_options(JUNGLE, EXTRAS))
        cls.ore = cls.base.d["exchange"][0][1]

    def only(self, *keys):
        return recipe.Plan(STATS, {**recipe.load(JUNGLE), "options": {k: copy.deepcopy(self.all[k]) for k in ("courier", *keys)}})

    def test_off_changes_nothing(self):
        off = recipe.Plan(STATS, {**recipe.load(JUNGLE), "options": dict.fromkeys(("ranks", "crowd", "levels", "gift"))})
        for part in ("triggers", "units", "locations", "names", "definitions", "briefing"):
            self.assertEqual(getattr(off, part)(), getattr(self.base, part)())

    def test_every_party_wins(self):
        for seats in ([1], [3], [2, 4], [1, 2, 3, 4]):
            self.assertEqual(Game(self.plan, seats, schedule(self.plan)).run().result, dict.fromkeys(seats, "Victory"))

    def paid(self, plan, seats, before=lambda g: None):
        g = Game(plan, seats, kill=0).until(3)
        before(g)
        g.until(45)
        me = seats[0]
        g.stands[me], g.score[me], g.ore[me] = "exchange", 1000, 0
        g.cycle()
        return g.ore[me]

    def test_crowd(self):
        """앉은 사람이 많을수록 같은 점수에 덜 받는다. 나간 사람이 있어도 시작한 수 그대로다."""
        plan = self.only("crowd")
        for seats, percent in zip(([2], [1, 4], [1, 2, 3], [1, 2, 3, 4]), self.all["crowd"]["percent"]):
            self.assertEqual(self.paid(plan, seats), round(self.ore * percent / 100))
        self.assertEqual(self.paid(plan, [1, 2, 3, 4], lambda g: g.leave.update({3: 20})), round(self.ore * self.all["crowd"]["percent"][3] / 100))

    def test_levels(self):
        """심부름꾼을 세운 난이도가 되고, 안 고르면 보통이다. 어려우면 떼가 늘고 돈이 준다."""
        plan, rows = self.only("levels"), self.all["levels"]["rows"]
        crowd = lambda g: sum(n for _t, _u, n, at in g.made if at.startswith("horde"))
        plain = crowd(Game(self.base, [1], kill=0).until(45))
        for i, row in enumerate(rows, 1):
            self.assertEqual(self.paid(plan, [1], lambda g: g.courier.update({1: f"level{i}"})), round(self.ore * row["percent"] / 100))
            g = Game(plan, [1], kill=0).until(3)
            g.courier[1] = f"level{i}"
            more = crowd(g.until(45)) / plain - 1
            self.assertAlmostEqual(more, row.get("hordes", 0) / 100, delta=.08)
            self.assertNotIn(1, g.courier)
        self.assertEqual(self.paid(plan, [1]), self.ore)

    def test_first_choice_stays(self):
        g = Game(self.only("levels"), [1, 2], kill=0).until(3)
        g.courier[2] = "level3"
        g.until(8)
        g.courier[1] = "level1"
        g.until(12)
        self.assertEqual([k for k, n in g.deaths.items() if k[1] == g.plan.hold()["#levels"] and n == 3], [(FOE, g.plan.hold()["#levels"])])

    def test_ranks(self):
        """마린은 영웅으로, 영웅은 더 센 영웅으로. 돈이 모자라거나 섞여 서 있으면 그대로다."""
        plan, want = self.only("ranks"), self.all["ranks"]
        g = Game(plan, [1], kill=0).until(5)
        g.stands[1], g.ore[1] = "rank", want["first"] - 1
        self.assertEqual(g.until(8).army[1][g.hero], 1)
        g.ore[1] = want["first"]
        g.cycle()
        self.assertEqual((g.army[1][g.hero], g.army[1][g.elite], g.ore[1]), (0, 1, 0))
        g.army[1][g.hero], g.ore[1] = 1, 99999
        self.assertEqual((g.until(15).army[1][g.elite], g.ore[1]), (1, 99999))
        g.army[1][g.hero], g.ore[1] = 0, want["price"]
        g.until(18)
        self.assertEqual((g.army[1][g.elite], g.army[1][g.apex], g.ore[1]), (0, 1, 0))
        g.ore[1] = 0
        self.assertEqual(g.until(200).result, {})                    # 더 센 영웅만 남아도 지지 않는다
        for p in plan.seats:                                          # 숨는 영웅이라 적이 사람의 시야를 받는다
            self.assertRegex(plan.triggers(), r'Trigger\("Player 8"\)\{[^}]*Run AI Script\("\+Vi%d"\)' % (p - 1))

    def test_ranks_without_a_better_hero(self):
        with self.assertRaisesRegex(recipe.RecipeError, "더 센 영웅이 없어"):
            recipe.Plan(STATS, {**recipe.load(JUNGLE), "options": {"ranks": self.all["ranks"]}}, "히드라")

    def test_gift(self):
        """남의 마당에 잠깐 세워 두면 돈이 간다. 지나가기만 하면 안 가고, 모자라거나 빈 자리면 돌아온다."""
        plan, amount = self.only("gift"), self.all["gift"]["amount"]
        g = Game(plan, [1, 3], kill=0).until(5)
        g.ore.update({1: amount + 7, 3: 0})
        g.courier[1] = "yard3"
        g.until(8)
        g.courier[1] = "yard1"
        g.until(12)
        self.assertEqual(g.ore[3], 0)
        for to, left, got in (("yard3", 7, amount), ("yard3", 7, amount), ("yard2", 7, amount)):
            g.courier[1] = to
            g.until(g.time + 10)
            self.assertEqual((g.ore[1], g.ore[3], g.courier[1]), (left, got, "yard1"))

    def test_refused(self):
        def bad(why, key, **change):
            piece = {"courier": "심부름꾼", key: {**copy.deepcopy(self.all[key]), **change}}
            with self.assertRaisesRegex(recipe.RecipeError, why):
                recipe.Plan(STATS, {**recipe.load(JUNGLE), "options": piece})
        bad("많을수록 작아야", "crowd", percent=[70, 80, 90, 100])
        bad("사람 수", "crowd", percent=[100, 90])
        bad("띄우세요", "ranks", at=self.base.d["home"]["exchange"])
        bad("1.3배", "ranks", hp=5, hit=5)
        bad("usual 은", "levels", usual="아주 쉬움")
        bad("한 기 값", "gift", amount=99999)


class Ramps(unittest.TestCase):
    """램프는 비스듬한 벼랑에 이음매 없이 맞물리는 것만 쓰고, 위아래가 걸어서 이어진다."""

    def test_ramps_fit(self):
        d = recipe.load(JUNGLE)
        with tempfile.TemporaryDirectory() as temp:
            cli = scmap.new_map(os.path.join(temp, "r.scx"), *d["size"], 4, d["land"]["wall"], melee=False, install=recipe.install())
            recipe.terrain.draw(cli, d)
            before = cli.tiles(0, 0, *d["size"])
            recipe.terrain.ramps(cli, d)
            placed = cli.doodads()
            self.assertEqual(len(placed), sum(bool(r.get("ramp")) for r in d["rooms"]))
            blank = scmap.new_map(os.path.join(temp, "b.scx"), *d["size"], 4, d["land"]["wall"], melee=False, install=recipe.install())
            blank.paste_tiles(0, 0, before)
            for ramp in placed:
                self.assertTrue(blank.doodad_fits(ramp["id"], ramp["x"], ramp["y"]))


class More(unittest.TestCase):
    """더 얹기: 기본 진행이 그대로 남는지 본다."""

    def test_one_more_nest(self):
        base, plan = recipe.Plan(STATS, DESERT), recipe.Plan(STATS, DESERT, extra=os.path.join(EXAMPLES, "extra-nest.json"))
        self.assertEqual({k: plan.order[k] for k in base.order}, base.order)
        places = plan.locations()
        self.assertEqual({k: places[k] for k in base.locations()}, base.locations())
        for order in (None, [n["id"] for n in base.nests]):          # 부수고 가도, 두고 가도 이긴다
            g = Game(plan, [1], schedule(plan, order=order)).run()
            self.assertEqual(g.result, {1: "Victory"})
            self.assertEqual(g.came("nest-bend2"), 0 if order else 20 * plan.party)
        balance.gate(plan, balance.rough(plan))

    def test_shop_and_event(self):
        base = recipe.Plan(STATS, DESERT)
        plan = recipe.Plan(STATS, DESERT, extra=os.path.join(EXAMPLES, "extra-shop.json"), extra_triggers=os.path.join(EXAMPLES, "extra-event.trig"))
        self.assertTrue(plan.triggers().startswith(base.triggers() + scmap.TRIGGER_SEP))
        self.assertEqual(plan.units()[:len(base.units())], base.units())
        self.assertEqual(len(parse(plan.triggers())), len(parse(base.triggers())) + 2)
        one, two = (Game(p, [1, 2], schedule(p)).run() for p in (base, plan))
        self.assertEqual((one.result, one.made), (two.result, two.made))
        self.assertEqual((one.army[1][one.elite], two.army[1][two.elite]), (0, 1))
        g = Game(plan, [1], kill=0).until(3)
        g.stands[1], g.ore[1] = "shop", 15500
        g.cycle()
        self.assertEqual((g.ore[1], g.army[1][g.elite], g.stands[1]), (500, 1, "arrive"))


def spoiled(path, change):
    design = copy.deepcopy(recipe.load(path))
    change(design)
    return design


def late(design):
    """첫 적 말고 나머지."""
    return lambda k: k not in design["nests"][0]["stream"]["foes"]


def every(design, key, value, only=lambda k: True):
    for name, foe in design["foes"].items():
        if only(name):
            foe[key] = value(foe[key])


class Refused(unittest.TestCase):
    """일부러 망친 설계는 까닭을 말하고 거절한다."""

    def refuse(self, why, change, path=DESERT):
        with self.subTest(why=why), self.assertRaisesRegex(recipe.RecipeError, why):
            recipe.Plan(STATS, spoiled(path, change))

    def test_research_is_instant(self):
        """연구는 누르면 바로 끝난다. 시간을 두려면 까닭을 적어야 한다."""
        self.refuse("upgrade.why 에 까닭", lambda d: d["special"].update(seconds=15))
        self.refuse("upgrade.why 에 까닭", lambda d: d["upgrade"].update(seconds=5))
        for path in (DESERT, HARBOR, JUNGLE):
            d = recipe.load(path)
            self.assertEqual((d["upgrade"].get("seconds", 0), d["special"].get("seconds", 0)), (0, 0))

    def test_shape(self):
        """원본의 핵심에서 벗어나거나 끝까지 갈 수 없는 짜임."""
        def flat(d):
            for r in d["rooms"]:
                r.pop("lock", None)
        self.refuse("막아 둔 길이 하나는", flat)
        self.refuse("영영 안 열립니다", lambda d: d["rooms"][-1].update(lock=["throne1"]))
        self.refuse("from 이 앞에 나온 방이 아닙니다", lambda d: d["rooms"][2].update({"from": "nowhere"}))
        self.refuse("곳 이상 있어야", lambda d: d.update(rooms=d["rooms"][:4]))
        self.refuse("돈벌이가 끊깁니다", lambda d: d["nests"][8 - 1].pop("stream") and d["nests"][9].update(stream={**d["nests"][9]["stream"], "after": "mouth2"}))
        self.refuse("첫 건물이 처음부터", lambda d: d["nests"][0].pop("stream"))
        self.refuse("보상과 위험이 함께", lambda d: d["nests"][3].update(bursts=[]))
        self.refuse("최종 보스", lambda d: d["raids"].append({"seconds": 300, "foes": {"boss": 1}}))
        self.refuse("약한 몇 기로", lambda d: d["hero"].update(start=20))
        self.refuse("끝없이 오릅니다", lambda d: d["upgrade"].update(first=10, step=400))
        self.refuse("모르는 항목", lambda d: d.update(income=50))
        self.refuse("항목이 없습니다", lambda d: d.pop("healer"))
        self.refuse("방 belly 이 너무 넓습니다", lambda d: d["rooms"][4].update(points=[[30, 34], [65, 34], [65, 56], [30, 56]]))
        self.refuse("mouth 로 가는 길이 너무 넓습니다", lambda d: d["rooms"][1].update(width=14))
        self.refuse("돈 보내는 곳", lambda d: d.pop("mail"))
        self.refuse("같은 유닛을 씁니다", lambda d: d["foes"]["fast"].update(unit="Zerg Zergling"))

    def test_one_body_per_unit(self):
        """능력치는 유닛 종류마다 하나뿐이다. 다르게 적으면 한쪽이 조용히 사라지므로 거절한다."""
        self.refuse("mouth1 과 건물 bend1 이 같은", lambda d: d["nests"][5].update(unit="Zerg Nydus Canal"))
        self.refuse("mouth1 과 건물 bend1 이 같은", lambda d: d["nests"][5].update(unit="Zerg Nydus Canal", hp=1500))
        self.refuse("같은 무기를 쓰는데", lambda d: d["foes"].update(a={**d["foes"]["ling"], "unit": "Tassadar (Templar)"}, b={**d["foes"]["ultra"], "unit": "Aldaris (Templar)"}))
        self.refuse("원래 무적", lambda d: d["nests"][5].update(unit="Khaydarin Crystal Formation") or d["names"].update({"Khaydarin Crystal Formation": "수정"}))

    def test_sturdy(self):
        """키우는 유닛이 싸고 약하면 거절한다. 키우는 맵이 아니라 계속 채워 넣는 맵이 된다."""
        self.refuse("너무 쌉니다", lambda d: d["hero"].update(price=200))
        self.refuse("너무 약합니다", lambda d: d["hero"].update(hp=100))
        self.refuse("공격력이 너무 셉니다", lambda d: d["hero"].update(hit=80))
        self.refuse("한 기 값.*보다 적어야", lambda d: d.update(start_ore=6000))

    def test_form(self):
        """형식이 틀리면 고칠 칸을 가리킨다."""
        self.refuse(r"nests\[3\]\(den2\)\.hp 이 없습니다", lambda d: d["nests"][3].pop("hp"))
        self.refuse(r"traps\[0\]\.sice 은 모르는 칸", lambda d: d["traps"][0].update(sice=3))
        self.refuse(r"nests\[0\]\(mouth1\)\.stream\.every 은 수 꼴", lambda d: d["nests"][0]["stream"].update(every="10"))
        self.refuse(r"posts\[0\] 은 ", lambda d: d["posts"].__setitem__(0, [92, 105, "sunken"]))

    def test_notes_list_every_field(self):
        """NOTES 의 형식 표에 칸이 빠지지 않는다."""
        with open(os.path.join(recipe.HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        for line in recipe.form.table():
            self.assertTrue("`" + line.split("\t")[0] + "`" in notes, line)

    def test_pace(self):
        """한 곳에서 오래 막히거나 여러 채가 한꺼번에 무너지면 알린다."""
        import balance
        plan = recipe.Plan(STATS, DESERT)
        ids = [n["id"] for n in plan.nests]

        class Fake:
            result, p = "승", 1

            def __init__(self, steps, bought=15):
                self.t, self.broken, self.bought = 0, {}, bought
                for key, minutes in zip(ids, steps):
                    self.t += minutes * 60
                    self.broken[key] = self.t
                self.t += 60
        even = [1.2] * 16
        self.assertEqual(balance.pace(plan, [Fake(even)] * 3), [])
        self.assertRegex(balance.pace(plan, [Fake(even, 60)] * 3)[0], "60번이나 새로")
        self.assertRegex(balance.pace(plan, [Fake(even[:7] + [11] + even[8:])] * 3)[0], f"{ids[6]} 다음 {ids[7]} 까지 11.0분")
        self.assertRegex(balance.pace(plan, [Fake(even[:5] + [.5] * 7 + even[12:])] * 3)[0], "6채.*2.5분 만에")

    def test_words(self):
        self.refuse("글이 비었습니다", lambda d: d["texts"].update(start=""))
        self.refuse("조사는", lambda d: d["texts"].update(victory="${boss}을(를) 잡았습니다"))
        self.refuse("괄호 안에 적어야", lambda d: d["texts"].update(locked="${nest}를 먼저 부수세요"))
        self.refuse("하는 일로 적으세요", lambda d: d["names"].update(elite_pad="레이너 부르기"))
        self.refuse("그대로 있습니다", lambda d: d["texts"].update(start="질럿을 막으세요"))
        self.refuse("그대로 있습니다", lambda d: d["texts"].update(start="마린으로 막으세요"))
        self.refuse("너무 깁니다", lambda d: d["texts"].update(victory="승리 " * 40))
        self.refuse("이야기가 없습니다", lambda d: d["texts"].update(objectives=d["texts"]["objectives"].replace("${heal_pad}", "저기")))

    def test_colors(self):
        """임무 목표와 알림에 색이 없거나, 안 쓰는 색이 있으면 거절한다. 브리핑에는 색이 없다."""
        plain = lambda s: recipe.COLOR.sub("", s)
        self.refuse("objectives 에 색이 없습니다", lambda d: d["texts"].update(objectives=plain(d["texts"]["objectives"])))
        self.refuse("objectives 에 빨강 이 없습니다", lambda d: d["texts"].update(objectives=d["texts"]["objectives"].replace("\\x06", "\\x04")))
        self.refuse("locked 에 색이 없습니다", lambda d: d["texts"].update(locked=plain(d["texts"]["locked"])))
        self.refuse("안 쓰는 색 코드가 있습니다: 11", lambda d: d["texts"].update(victory="\\x11승리!"))
        self.refuse("briefing 에는 색을 넣지 않습니다", lambda d: d["texts"]["briefing"].append("\\x03이기세요."))
        self.refuse("괄호 안에 적어야", lambda d: d["texts"].update(locked="\\x04${nest}\\x02를 먼저 부수세요"))
        with self.assertRaisesRegex(recipe.RecipeError, "guide 에 색이 없습니다"):
            paired(DESERT, None, lambda s: s["texts"].update(guide=plain(s["texts"]["guide"])))
        for path in (DESERT, HARBOR):
            self.assertIsNone(recipe.COLOR.search(paired(path).briefing()))

    def gate(self, why, change, path=DESERT):
        plan = recipe.Plan(STATS, spoiled(path, change))
        with self.subTest(why=why), self.assertRaisesRegex(recipe.RecipeError, why):
            balance.gate(plan, balance.rough(plan))

    def test_too_hard(self):
        for path in (DESERT, HARBOR):
            self.gate("끝까지 깨지 못합니다", lambda d: every(d, "hit", lambda v: min(v * 15, 60000), late(d)), path)

    def test_too_easy(self):
        for path in (DESERT, HARBOR):
            self.gate("진행이 고르지 않습니다|너무 빨리 끝납니다|밀기만 해도|뽑기만 해도|업글만 해도", lambda d: (every(d, "hit", lambda v: 1), every(d, "hp", lambda v: max(1, v // 5), late(d))), path)

    def test_useless_choice(self):
        self.gate("영웅 없이도|오래 걸립니다|영웅", lambda d: d["elite"].update(price=60000, hp=1, hit=1), HARBOR)

    def test_roads(self):
        """길이 끊긴 땅, 옆으로 새는 땅, 벽 위의 건물. 거절된 설계는 맵도 남기지 않는다."""
        cases = (("길이 끊겼습니다", lambda d: d["land"].update(paint=[["High Dirt", {"at": [71, 82], "r": [3, 14], "corner": 6}]])),
                 ("돌아서 들어갈 수|순서를 건너뛸 수", lambda d: d["land"].update(paint=[["Dirt", {"at": [16, 59], "r": [6, 14], "corner": 6}]])),
                 ("놓을 수 없는 자리", lambda d: d["posts"].append(["sunken", 48, 62])))
        with tempfile.TemporaryDirectory() as temp:
            for why, change in cases:
                with self.subTest(why=why):
                    out = os.path.join(temp, "bad.scx")
                    with self.assertRaisesRegex(recipe.RecipeError, why):
                        recipe.build(recipe.Plan(STATS, spoiled(DESERT, change)), out)
                    self.assertEqual(os.listdir(temp), [])

    def test_no_design_no_map(self):
        with tempfile.TemporaryDirectory() as temp:
            out = os.path.join(temp, "a.scx")
            run = subprocess.run([sys.executable, os.path.join(recipe.HERE, "recipe.py"), out], capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("새로 짭니다", run.stderr)
            self.assertFalse(os.path.exists(out))


class Units(unittest.TestCase):
    def test_every_unit(self):
        """고를 수 있는 유닛은 두 설계에서 모두 되고, 양쪽 능력치와 무기가 섞이지 않는다."""
        for path in (DESERT, HARBOR):
            for row in recipe.roster()["heroes"]:
                with self.subTest(unit=row["label"], design=os.path.basename(path)):
                    plan, guns = recipe.Plan(STATS, path, row["label"]), {}
                    ours = {row["id"], row["elite"], row["healer"]}
                    self.assertFalse(ours & {f["id"] for f in plan.foes.values()})
                    for number, d in plan.definitions().items():
                        for g, (hit, more) in d["weapons"].items():
                            self.assertEqual(guns.setdefault(g, number in ours), number in ours, f"무기 {g}")
                            self.assertTrue(0 < hit < 65536 and more >= 0)
                    self.assertEqual(Game(plan, [1], schedule(plan)).run().result, {1: "Victory"})
                    if row["id"]:
                        self.assertNotIn("마린", plan.briefing() + plan.triggers())

    def test_same_race(self):
        """적과 건물이 모두 테란인 설계도 테란 유닛으로 바꿀 수 있다. 짝이 겹치면 남는 유닛으로 간다."""
        def terran(d):
            for key, unit in zip(("ling", "hydra", "fast", "hunter", "ultra", "sunken"),
                                 ("Terran Firebat", "Terran Ghost", "Terran Vulture", "Jim Raynor (Vulture)", "Alan Schezar (Goliath)", "Terran Goliath")):
                d["foes"][key]["unit"] = unit
            d["nests"][0].update(unit="Terran Factory")
            d["names"]["Terran Factory"] = "팩토리"
        for word in ("마린", "벌처", "골리앗"):
            with self.subTest(unit=word):
                plan = recipe.Plan(STATS, spoiled(DESERT, terran), word)
                self.assertEqual(len({f["unit"] for f in plan.foes.values()}), len(plan.foes))

    def test_refused(self):
        for word in ("시즈 탱크", "럴커", "다크 템플러", "레이스", "SCV", "없는유닛"):
            with self.subTest(word=word), self.assertRaises(recipe.RecipeError):
                recipe.Plan(STATS, DESERT, word)


def marked(path, unit, piece=None):
    """맵에 나올 수 있는 글마다 표시를 붙인 설계."""
    def mark(v):
        if isinstance(v, str):
            return "\n".join(MARK + line if line else line for line in v.split("\n"))
        return [mark(x) for x in v] if isinstance(v, list) else {k: x if k == "seconds" else mark(x) for k, x in v.items()}
    design, row = copy.deepcopy(recipe.with_options(path, piece)), recipe.Plan(STATS, path, unit).hero
    design["unit"] = unit
    design["names"].update(hero=row["label"], elite=row["elite_label"], healer=row["healer_label"])
    for key in ("names", "texts"):
        design[key] = mark(design[key])
    for foe in design["foes"].values():
        foe["name"] = mark(foe["name"])
    if piece and "second" not in design["options"]:
        o = design["options"]
        o["courier"] = mark(o["courier"])
        o["ranks"].update({k: mark(o["ranks"][k]) for k in ("keeper", "name")})
        for row in o["levels"]["rows"]:
            row["name"] = mark(row["name"])
        o["levels"]["usual"] = mark(o["levels"]["usual"])
        for k in ("ranks", "crowd", "levels", "gift"):
            o[k]["texts"] = mark(o[k]["texts"])
    elif piece:
        second = design["options"]["second"]
        second["elite"]["name"] = mark(second["elite"]["name"])
        second.update({k: mark(second.get(k) or "여럿을 때립니다") for k in ("name", "role", "texts")})
    return design


def paired(path, unit=None, change=None):
    """둘째 병종을 켠 설계."""
    design = copy.deepcopy(recipe.with_options(path, SECOND[path]))
    if change:
        change(design["options"]["second"])
    return recipe.Plan(STATS, design, unit)


class Supply(unittest.TestCase):
    def test_room_is_what_the_game_gives(self):
        """모의가 세는 한도는 놓인 인구 건물이 실제로 주는 만큼이다. 설계의 cap 보다 적지 않다."""
        for path in (DESERT, HARBOR):
            for row in recipe.roster()["heroes"]:
                with self.subTest(unit=row["label"], design=os.path.basename(path)):
                    plan = recipe.Plan(STATS, path, row["label"])
                    of = lambda number, what: STATS[str(number)][what]
                    given = sum(of(n, "supply_provided") for n, _x, _y, owner, *_ in plan.units() if owner == plan.seats[0])
                    spare = given - plan.hero["cap"] * of(plan.hero["id"], "supply") - of(plan.hero["healer"], "supply")
                    self.assertTrue(0 <= spare < of(plan.hero["id"], "supply"))
                    self.assertGreaterEqual(plan.hero["cap"], round(recipe.load(path)["hero"]["cap"] / row["size"]))


class Second(unittest.TestCase):
    """선택 항목: 둘째 병종. 꺼져 있으면 아무것도 달라지지 않는다."""

    @classmethod
    def setUpClass(cls):
        cls.plans = [paired(p) for p in (DESERT, HARBOR)]

    def test_off_changes_nothing(self):
        for path in (DESERT, HARBOR):
            base = recipe.Plan(STATS, path)
            for off in ({}, {"second": None}):
                plan = recipe.Plan(STATS, {**recipe.load(path), "options": off})
                self.assertEqual((plan.triggers(), plan.units(), plan.locations(), plan.names(), plan.definitions()),
                                 (base.triggers(), base.units(), base.locations(), base.names(), base.definitions()))
            self.assertNotIn("파이어뱃", base.triggers() + base.briefing() + str(base.names()))

    def test_on_adds_only_its_own(self):
        """로케이션과 스위치와 놓인 유닛은 그대로다. 두 병종과 두 영웅은 능력치도 무기도 서로 다르다."""
        for path, plan in zip((DESERT, HARBOR), self.plans):
            base = recipe.Plan(STATS, path)
            self.assertEqual((plan.locations(), plan.units(), plan.order), (base.locations(), base.units(), base.order))
            switches = lambda p: set(re.findall(r'"Switch (\d+)"', p.triggers()))
            self.assertEqual(switches(plan), switches(base))
            ids = [u[k] for u in plan.squads for k in ("id", "elite")]
            guns = [g for i in ids for g in set(plan.guns(i))]
            self.assertEqual((len(set(ids)), len(set(guns))), (4, len(guns)))
            self.assertFalse(set(ids) & {f["id"] for f in plan.foes.values()})
            self.assertNotRegex(plan.triggers(), r"Memory|Masked|Wait\(")

    def test_each_becomes_its_own_elite(self):
        plan = self.plans[0]
        one, two = plan.d["elite"]["price"], plan.d["options"]["second"]["elite"]["price"]
        g = Game(plan, [1], kill=0).until(3)
        g.army[1].update({g.hero: 0, g.second: 2})
        g.stands[1], g.ore[1] = "elite", two - 1
        self.assertEqual(g.until(8).army[1][g.second], 2)       # 돈이 모자라면 그대로다
        g.ore[1] = two * 2 + 5
        g.until(14)
        self.assertEqual((g.army[1][g.second], g.army[1][g.second_elite], g.army[1][g.elite], g.ore[1]), (0, 2, 0, 5))
        g.army[1][g.hero], g.ore[1] = 1, one
        g.until(20)
        self.assertEqual((g.army[1][g.hero], g.army[1][g.elite], g.army[1][g.second_elite], g.ore[1]), (0, 1, 2, 0))

    def test_mixed_on_the_pad(self):
        """두 병종이 함께 올라가면 아무도 바뀌지 않고, 까닭을 알려 준다."""
        for plan in self.plans:
            g = Game(plan, [1], kill=0).until(3)
            g.army[1][g.second], g.ore[1], g.stands[1] = 1, 50000, "elite"
            g.until(8)
            self.assertEqual((g.army[1][g.elite], g.army[1][g.second_elite], g.ore[1]), (0, 0, 50000))
            self.assertIn(plan.line(plan.second_texts()["both"]), [text for _t, _p, text in g.said])
            g.army[1][g.second] = 0
            self.assertGreater(g.until(12).army[1][g.elite], 0)

    def test_second_keeps_you_alive(self):
        """둘째 병종이나 그 영웅만 남아도, 그것을 뽑을 돈만 남아도 지지 않는다."""
        for plan in self.plans:
            for left in ("second", "second_elite", "ore"):
                with self.subTest(left=left):
                    g = Game(plan, [1], kill=0).until(30)
                    g.army[1], g.ore[1] = dict.fromkeys(g.army[1], 0), 0
                    if left == "ore":
                        g.ore[1] = min(plan.hero["price"], plan.second["price"])
                    else:
                        g.army[1][getattr(g, left)] = 1
                    self.assertEqual(g.until(120).result, {})
                    g.army[1], g.ore[1] = dict.fromkeys(g.army[1], 0), 0
                    self.assertEqual(g.run(240).result, {1: "Defeat"})

    def test_every_unit_wins(self):
        """--unit 으로 부대를 바꾸면 둘째도 같은 건물에서 나오는 짝으로 바뀌고, 끝까지 간다."""
        for path in (DESERT, HARBOR):
            for row in recipe.roster()["heroes"]:
                with self.subTest(unit=row["label"], design=os.path.basename(path)):
                    plan = paired(path, row["label"])
                    self.assertEqual((plan.second["producer"], plan.second["forge"]), (plan.hero["producer"], plan.hero["forge"]))
                    self.assertGreaterEqual(len(plan.differs(plan.hero["id"], plan.second["id"])), recipe.DISTINCT)
                    self.assertEqual(len({u[k] for u in plan.squads for k in ("label", "elite_label")}), 4)
                    self.assertFalse({u[k] for u in plan.squads for k in ("id", "elite", "healer")} & {f["id"] for f in plan.foes.values()})
                    if row["id"]:           # 적이 마린이나 파이어뱃으로 바뀐 판에서는 적 이름으로 나올 수 있다
                        text, foes = plan.briefing() + plan.triggers(), {f["name"].split()[-1] for f in plan.foes.values()}
                        self.assertEqual([w for w in ("마린", "파이어뱃", "몬태그") if w in text and w not in foes], [])
                    self.assertEqual(Game(plan, [1], schedule(plan)).run().result, {1: "Victory"})

    def test_short_name(self):
        """앞부분만 적어도 찾는다. 키우는 유닛을 찾는 것과 같다."""
        for word in ("파이어", "fire", "32"):
            self.assertEqual(paired(DESERT, None, lambda s: s.update(unit=word)).second["id"], 32)

    def refuse(self, why, change, path=DESERT, unit=None):
        with self.subTest(why=why), self.assertRaisesRegex(recipe.RecipeError, why):
            paired(path, unit, change)

    def test_refused(self):
        self.refuse("하는 일이 겹칩니다", lambda s: s.update(unit="고스트"))
        self.refuse("다른 건물에서", lambda s: s.update(unit="벌처"))
        self.refuse("키우는 유닛.*과 같습니다", lambda s: s.update(unit="마린"))
        self.refuse("모르겠습니다", lambda s: s.update(unit="없는유닛"))
        self.refuse(r"options\.second\.prize 은 모르는 칸", lambda s: s.update(prize=3))
        self.refuse(r"options\.second\.price 이 없습니다", lambda s: s.pop("price"))
        self.refuse(r"options\.second\.hp 은 수 꼴", lambda s: s.update(hp="900"))
        self.refuse("options.second", lambda s: s.update(price=300))
        self.refuse("options.second", lambda s: s.update(hp=100))
        self.refuse("options.second", lambda s: s.update(price=20000))
        self.refuse("공격력이 너무 셉니다", lambda s: s.update(hit=100))
        self.refuse("options.second", lambda s: s.update(hit=-5))
        self.refuse("options.second", lambda s: s.update(bonus=60))
        self.refuse("options.second", lambda s: s["elite"].update(price=1000))
        self.refuse("그대로 있습니다", lambda s: s["texts"].update(guide=s["texts"]["guide"] + "\n파이어뱃을 뽑으세요"))
        self.refuse("이야기가 없습니다", lambda s: s["texts"]["tip"].update(text="많이 뽑으세요"))
        self.refuse("조사는", lambda s: s["texts"].update(made="${second_elite}이 나왔습니다"))
        with self.assertRaisesRegex(recipe.RecipeError, "모르는"):
            recipe.Plan(STATS, {**recipe.load(DESERT), "options": {"third": {}}})
        with self.assertRaisesRegex(recipe.RecipeError, "options 만"):
            recipe.with_options(DESERT, HARBOR)

    def test_worth_choosing(self):
        """쓸 데가 없는 둘째 병종과, 첫 병종을 쓸모없게 만드는 둘째 병종은 모의가 거절한다."""
        for change in (lambda s: (s.update(hit=20, bonus=2), s["elite"].update(hit=1.1, hp=1.1)), lambda s: s.update(hp=60000, hit=37, bonus=9)):
            plan = paired(HARBOR, None, change)
            with self.assertRaisesRegex(recipe.RecipeError, "options.second|둘째|섞"):
                balance.gate(plan, balance.rough(plan))

    def test_rush_is_refused_for_any_unit(self):
        """섞어서 밀기만 해도 이기는 판은 --unit 으로 부대를 바꿨을 때도 거절한다."""
        lines, plan = [], paired(HARBOR, "벌처")

        def need(ok, why):
            if not ok:
                raise recipe.RecipeError(why)
        test = lambda style, players=1: (0 if "뽑기만" in style else 1, 25)
        with self.assertRaisesRegex(recipe.RecipeError, "섞어 돌격 해도 이깁니다"):
            balance.gate_second(plan, {}, test, need, lambda ok, why, note=None: lines.append(why), 25, (15, 60))


class Built(unittest.TestCase):
    """두 설계를 맵으로 만들어 연다. 글에는 모두 표시를 붙인다. 난이도는 다른 데서 보므로 건너뛴다."""

    @classmethod
    def setUpClass(cls):
        cls.dir, cls.paths, cls.plans = tempfile.TemporaryDirectory(), [], []
        for i, (path, unit, piece) in enumerate(((DESERT, "질럿", None), (HARBOR, "히드라", None), (DESERT, "마린", SECOND[DESERT]), (JUNGLE, "마린", None), (JUNGLE, "마린", EXTRAS))):
            out = os.path.join(cls.dir.name, f"{i}.scx")
            plan = recipe.Plan(STATS, marked(path, unit, piece))
            recipe.build(plan, out, gate=False)
            cls.paths.append(out)
            cls.plans.append(plan)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_land_only(self):
        """거절되는 설계도 --land 로는 지형을 볼 수 있고, 걸리는 것을 함께 알려 준다."""
        plan = recipe.Plan(STATS, spoiled(DESERT, lambda d: d["nests"][5].update(unit="Zerg Nydus Canal")), loose=True)
        out = os.path.join(self.dir.name, "land.scx")
        found, doodads = recipe.sketch(plan, out)
        self.assertRegex(" ".join(found), "값이 다릅니다")
        self.assertEqual(doodads, plan.d["land"]["doodads"])
        self.assertTrue(os.path.exists(out))

    def test_saved_values(self):
        """저장한 맵의 체력·방어·피해·값·배치가 설계와 같다. 하나만 달라도 찾아낸다."""
        for path, plan in zip(self.paths, self.plans):
            self.assertEqual(recipe.reread(plan, path), [])
            for change in (lambda p: p.nests[0].update(hp=p.nests[0]["hp"] + 1), lambda p: p.nests[-1].update(armor=1),
                           lambda p: next(iter(p.foes.values())).update(raw=999), lambda p: p.hero.update(hit=p.hero["hit"] * 2)):
                other = copy.deepcopy(plan)
                change(other)
                self.assertTrue(recipe.reread(other, path))

    def test_switch_numbers(self):
        """스위치를 보는 번호와 켜는 번호가 저장한 맵에서도 그대로인지, 선택 항목이 꺼진 맵도 견준다."""
        for path, plan in zip(self.paths, self.plans):
            other = copy.deepcopy(plan)
            other.order[next(iter(other.order))] = 79
            found = " ".join(recipe.reread(other, path))
            self.assertIn("스위치를 보는 번호", found)
            self.assertIn("스위치를 켜는 번호", found)

    def test_lost_variables(self):
        """맵에 없는 자리의 죽음 수를 바꾸는 동작과, 적은 것과 다른 유닛에 들어간 변수를 찾아낸다."""
        path, plan = self.paths[1], self.plans[1]
        other = copy.deepcopy(plan)
        other.hold = lambda: {k: recipe.SPARE[-1 - i] for i, k in enumerate(plan.hold())}
        self.assertIn("변수로 쓰는 유닛", " ".join(recipe.reread(other, path)))
        lost = 'Trigger("Player 8"){\nConditions:\n\tAlways();\n\nActions:\n\tSet Deaths("Player 7", "Zerg Egg", Set To, 1);\n}'
        with self.assertRaisesRegex(recipe.RecipeError, "맵에 없는 자리의 죽음 수"):
            recipe.build(recipe.Plan(STATS, HARBOR, extra={"triggers": [lost]}), os.path.join(self.dir.name, "lost.scx"), gate=False)

    def test_second_values(self):
        """둘째 병종과 그 영웅의 값, 스위치 번호도 저장한 맵에서 다시 읽어 견준다."""
        path, plan = self.paths[2], self.plans[2]
        for change in (lambda p: p.second.update(hp=p.second["hp"] + 1), lambda p: p.second.update(price=1), lambda p: p.second.update(hit=p.second["hit"] * 2),
                       lambda p: p.second["elite_values"].update(armor=77), lambda p: p.order.update(mouth1=40)):
            other = copy.deepcopy(plan)
            change(other)
            self.assertTrue(recipe.reread(other, path))

    def test_roundtrip(self):
        for path in self.paths:
            out = subprocess.run([scmap.find_cli(), "roundtrip", path], capture_output=True, text=True, check=True).stdout
            self.assertIn("CHK 바이트 일치 : 예", out)

    def test_all_text_comes_from_the_design(self):
        """표시가 없는 한글이 맵에 하나도 없다."""
        for path in self.paths:
            cli, chk = scmap.Cli(path, recipe.install()), path + ".chk"
            cli.run("chk", path, chk)
            with open(chk, "rb") as f:
                tables = [bytes(body) for name, body in recipe.read_sections(f.read()) if name in ("STR ", "STRx")]
            lines = [line for t in tables for s in t.split(b"\0") for line in re.split(r"[\r\n]+", s.decode("utf-8", "replace"))]
            korean = [line for line in lines if re.search("[가-힣]", line)]
            self.assertGreater(len(korean), 40)
            self.assertEqual([line for line in korean if MARK not in line], [])


class Examples(unittest.TestCase):
    def test_examples_differ(self):
        """예시 설계끼리 좌표와 글이 겹치지 않는다."""
        one, two = recipe.load(DESERT), recipe.load(HARBOR)
        for pick in (lambda d: {tuple(n["at"]) for n in d["nests"]} | {recipe.terrain.middle(r) for r in d["rooms"]},
                     lambda d: {v for v in d["texts"].values() if isinstance(v, str)} | set(d["texts"]["briefing"]) | {t["text"] for t in d["texts"]["tips"]}):
            self.assertEqual(pick(one) & pick(two), set())
        self.assertEqual(len(glob.glob(os.path.join(EXAMPLES, "*.json"))), 5)


if __name__ == "__main__":
    unittest.main()
