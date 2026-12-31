"""키우기 골격 검사: python3 test_recipe.py [Rules Flow Parts Extras Refused War Built]   (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)

트리거는 이 파일의 작은 해석기로 돌린다. 게임처럼 빈 자리와 나간 사람 자리의 죽음 수는 바뀌지 않는다. 싸움은 정해진 비율로
잡고 정해진 때 건물을 부수는 것으로 대신하므로 진행과 승패만 본다. 난이도는 war.py 가 본다.
"""
import copy
import glob
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest

import design
import plan as planner
import recipe
import rules
import triggers
import war
from common import CYCLE, FOE, HERE, SIDE, RecipeError, install, scmap, unit_table

EXAMPLES = {os.path.basename(p)[:-5]: p for p in sorted(glob.glob(os.path.join(HERE, "examples", "*.json")))}
MINE, STATION, SNOW, SWARM = (EXAMPLES[k] for k in ("mine-town", "space-station", "snow-mountain", "desert-swarm"))
QUIET = {"Set Alliance Status", "Run AI Script", "Center View", "Set Mission Objectives", "Leaderboard Computer Players", "Leader Board Points", "Minimap Ping", "Preserve Trigger", "Play WAV", "Order"}
HOME = {"arrive", "exchange", "heal", "hero", "draw", "merge"}
MARK = "※"


def plan_of(path, change=None, **more):
    """배치를 어림으로 채운 설계. 땅을 그리지 않고 트리거를 볼 때 쓴다."""
    d = design.load(path)
    if change:
        change(d)
    d.update(more)
    p = planner.Plan(d)
    for r in p.d["rooms"]:
        p.hordes += [{"at": list(planner.land.middle(r)), "room": r["id"], "foes": g["foes"]} for g in r["laid"] for _ in range(g["groups"])]
    return p


def parse(text):
    out = []
    for block in text.split(scmap.TRIGGER_SEP):
        head, body = block.split("Actions:")
        rows = [[(name, [a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,]+', args)]) for name, args in re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M)] for part in (head, body)]
        out.append({"owners": [int(n) for n in re.findall(r"Player (\d+)", block[:block.index("{")])], "when": rows[0], "do": rows[1], "done": set()})
    return out


class Game:
    """smash 는 [(건물 id, 초)], kill 은 한 바퀴에 잡는 적의 비율이다."""

    def __init__(self, plan, seats, smash=(), kill=.5, leave=None, seed=1):
        self.plan, self.rows, self.kill, self.rng = plan, parse(triggers.Script(plan).text()), kill, random.Random(seed)
        self.present, self.smash, self.leave = set(seats), list(smash), leave or {}
        self.deaths, self.score, self.ore, self.switch, self.result, self.time = {}, {}, {}, set(), {}, 0.0
        self.units = {p: {} for p in range(1, 9)}           # {사람: {(유닛, 자리): 수}}
        self.foes, self.made, self.said, self.healed, self.moved, self.removed = [], [], [], [], [], []
        self.killed = {}
        self.standing = {"site-" + s["id"]: s["unit"] for s in plan.sites}
        zones, fighters = plan.places(), {u["id"] for u in plan.ours.values()} | {plan.ids[planner.RUNNER], plan.ids.get(plan.ticket)}
        for n, x, y, owner, _s in plan.units():
            if owner <= 6 and n in fighters:
                at = next((z for z in ("hall", "desk", "arrive") if z in zones and zones[z][0] <= x <= zones[z][2] and zones[z][1] <= y <= zones[z][3]), "arrive")
                self.give(owner, plan.stats[n]["name"], 1, at)

    def give(self, p, unit, n, at):
        self.units[p][unit, at] = self.units[p].get((unit, at), 0) + n

    def own(self, p, key, n, at="arrive"):
        self.give(p, self.plan.ours[key]["unit"], n, at)

    def has(self, p, key, at=None):
        return self.count(p, self.plan.ours[key]["unit"], at)

    def go(self, p, at, unit=None):
        """그 사람의 유닛(모두, 또는 한 종류)을 옮긴다. 심부름꾼은 이름을 대야 옮긴다."""
        for (u, was), n in list(self.units[p].items()):
            if u == unit or unit is None and u != planner.RUNNER:
                del self.units[p][u, was]
                self.give(p, u, n, at)

    @staticmethod
    def inside(at, place):
        return place in (None, "Anywhere", at) or place == "home" and at in HOME or place == "hall" and at.startswith("pick") or place == "desk" and at.startswith(("level", "gift"))

    def who(self, word, me):
        return me if word == "Current Player" else int(word.split()[-1])

    def seated(self, who):
        return who == FOE or who == SIDE and bool(self.plan.trapped()) or who in self.present and who not in self.result

    @staticmethod
    def compare(value, how, n):
        return {"At least": value >= int(n), "At most": value <= int(n), "Exactly": value == int(n)}[how]

    def count(self, owner, unit, place=None):
        if owner in (FOE, SIDE):
            men = sum(unit in ("Men", "Any unit", f[0]) and place in (None, f[1]) and f[3] == owner for f in self.foes)
            return men + sum(unit in ("Any unit", u) and place in (None, at) for at, u in self.standing.items() if owner == FOE)
        return sum(n for (u, at), n in self.units[owner].items() if unit in ("Men", u) and self.inside(at, place))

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
            return self.compare(sum(self.count(p, a[1], a[2]) for p in (self.present if a[0] == "Force 1" else [self.who(a[0], me)])), a[3], a[4])
        if name == "Command":
            return self.compare(self.count(self.who(a[0], me), a[1]), a[2], a[3])
        if name == "Kill":
            return self.compare(self.killed.get((me, a[1]), 0), a[2], a[3])
        if name == "Switch":
            return (a[0] in self.switch) == (a[1] == "set")
        raise AssertionError(f"모르는 조건 {name}")

    @staticmethod
    def change(table, key, how, n):
        old = table.get(key, 0)
        table[key] = max(0, {"Set To": int(n), "Add": old + int(n), "Subtract": old - int(n)}[how])

    def take(self, p, unit, n, place):
        for (u, at), have in list(self.units[p].items()):
            if u == unit and self.inside(at, place):
                gone = have if n == "All" else min(have, int(n))
                self.units[p][u, at] -= gone
                if not self.units[p][u, at]:
                    del self.units[p][u, at]
                if n != "All":
                    n = int(n) - gone

    def act(self, me, name, a):
        if name == "Set Deaths":
            if self.seated(self.who(a[0], me)):
                self.change(self.deaths, (self.who(a[0], me), a[1]), a[2], a[3])
        elif name == "Set Score":
            self.change(self.score, self.who(a[0], me), a[1], a[2])
        elif name == "Set Resources":
            self.change(self.ore, self.who(a[0], me), a[1], a[2])
        elif name == "Set Switch":
            on = {"set": True, "clear": False, "randomize": self.rng.random() < .5}[a[1]]
            (self.switch.add if on else self.switch.discard)(a[0])
        elif name == "Create Unit":
            owner, n = self.who(a[0], me), int(a[2])
            assert 1 <= n <= 255, a
            if owner in (FOE, SIDE):
                self.foes += [[a[1], a[3], 25, owner] for _ in range(n)]
                self.made.append((self.time, a[1], n, a[3]))
            else:
                self.give(owner, a[1], n, a[3])
        elif name in ("Modify Unit Hit Points", "Modify Unit Shield Points", "Modify Unit Energy"):
            self.healed.append((me, name.split()[2], a[1], a[-1]))
        elif name == "Remove Unit":
            owner = self.who(a[0], me)
            if a[1] == "Any unit":
                self.removed.append(owner)
            self.units[owner] = {} if a[1] == "Any unit" else {k: n for k, n in self.units[owner].items() if k[0] != a[1]}
        elif name == "Remove Unit At Location":
            self.take(self.who(a[0], me), a[1], a[2], a[3])
        elif name == "Move Unit":
            self.moved.append((me, a[3], a[4]))
            for (u, at), n in list(self.units[me].items()):
                if a[1] in ("Men", u) and self.inside(at, a[3]):
                    del self.units[me][u, at]
                    self.give(me, u, n, a[4])
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.append((round(self.time), me, a[1]))
        elif name not in QUIET | {"Move Location"}:
            raise AssertionError(f"모르는 동작 {name}")

    def cycle(self, n=1):
        for _ in range(n):
            for seat, when in self.leave.items():
                if self.time >= when:
                    self.present.discard(seat)
            while self.smash and self.time >= self.smash[0][1]:
                self.standing.pop("site-" + self.smash.pop(0)[0], None)
            for me in sorted(self.present) + ([SIDE] if self.plan.trapped() else []) + [FOE]:
                for row in self.rows:
                    if me in row["owners"] and me not in row["done"] and me not in self.result and all(self.holds(me, *c) for c in row["when"]):
                        if not any(k == "Preserve Trigger" for k, _a in row["do"]):
                            row["done"].add(me)
                        for call in row["do"]:
                            self.act(me, *call)
            for f in self.foes:
                f[2] -= 1
                f[1] = "heal" if f[2] <= 0 and f[1] != "boss" else f[1]
            dead = self.foes[:round(len(self.foes) * self.kill + .49)] if self.kill else []
            self.foes = self.foes[len(dead):]
            for i, f in enumerate(dead):
                who = sorted(self.present)[i % len(self.present)]
                self.killed[who, f[0]] = self.killed.get((who, f[0]), 0) + 1
                self.change(self.score, who, "Add", self.plan.stat(f[0])["destroy_score"])
            self.time += CYCLE
        return self

    def until(self, seconds):
        while self.time < seconds:
            self.cycle()
        return self

    def run(self, limit=3000):
        while self.time < limit and len(self.result) < len(self.present):
            self.cycle()
        return self

    def came(self, place):
        return sum(n for _t, _u, n, at in self.made if at == place)

    def heard(self, key, **more):
        """그 글이 나온 적이 있는가. 채워지는 말 앞뒤만 견준다."""
        bits = [b for b in re.split(r"\$\{[^}]+\}", self.plan.d["texts"][key]) if len(b) > 3]
        return any(all(b.replace("\n", "\\r\\n") in text for b in bits) for _t, _p, text in self.said)


def schedule(plan, every=60):
    last = (plan.boss or {}).get("after")
    order = sorted((s["id"] for s in plan.sites), key=lambda k: k == last)
    return [(k, every * (i + 1)) for i, k in enumerate(order)]


def began(plan, seats, **more):
    """시작 유닛까지 받은 판."""
    g = Game(plan, seats, **more).until(3)
    for p in seats:
        if plan.d["start"]["how"] == "pick":
            g.go(p, "pick1", planner.RUNNER) if not plan.d["desk"] else g.take(p, planner.RUNNER, 1, "hall") or g.give(p, planner.RUNNER, 1, "pick1")
        if plan.d["start"]["how"] == "draw":
            g.go(p, "draw", plan.ticket)
    return g.cycle(12)


class Flow(unittest.TestCase):
    """네 설계로 처음부터 끝까지."""

    @classmethod
    def setUpClass(cls):
        cls.plans = {k: plan_of(p) for k, p in EXAMPLES.items()}

    def test_every_party_wins(self):
        """누가 앉든 끝까지 가고, 함께 이긴다."""
        for name, plan in self.plans.items():
            for seats in ([1], [plan.d["players"]], [2, 3], list(plan.seats)):
                with self.subTest(design=name, seats=seats):
                    g = began(plan, seats, smash=schedule(plan)).run()
                    self.assertEqual(g.result, dict.fromkeys(seats, "Victory"))
                    self.assertEqual(set(g.removed), set(plan.seats) - set(seats))

    def test_anyone_may_leave(self):
        for name, plan in self.plans.items():
            for gone in (1, plan.d["players"]):
                with self.subTest(design=name, gone=gone):
                    g = began(plan, list(plan.seats), smash=schedule(plan), leave={gone: 200}).run()
                    self.assertEqual(g.result, {p: "Victory" for p in plan.seats if p != gone})

    def test_foes_do_not_follow_the_party(self):
        """몇 명이 앉든 같은 수의 적이 나온다. scale 을 켠 설계만 사람 수를 따른다."""
        came = lambda plan, seats: sorted((u, n, at) for _t, u, n, at in began(plan, seats, smash=schedule(plan), kill=0).until(300).made if not any(w["how"] == "inside" for s in plan.sites for w in s["spawn"] if at == "site-" + s["id"]))
        for name, plan in self.plans.items():
            with self.subTest(design=name):
                self.assertEqual(came(plan, [2]), came(plan, list(plan.seats)))
        scaled = plan_of(MINE, scale=1)
        lots = [sum(n for _u, n, _at in came(scaled, seats)) for seats in ([1], [1, 2, 3, 4])]
        self.assertGreater(lots[1], 2 * lots[0])

    def test_wiped_out_loses(self):
        """싸울 유닛도 뽑을 돈도 없으면 진다. 한 사람이라도 버티거나 돈이 있으면 지지 않는다."""
        for name, path in EXAMPLES.items():
            plan = plan_of(path, lambda d: d["start"].update(revive=0))
            with self.subTest(design=name):
                price = min([plan.ours[k]["price"] for k in (plan.train or {}).get("units", [])] or [10 ** 6])
                for keep in (None, "unit", "ore") if plan.train else (None, "unit"):
                    g = began(plan, [1, 2], kill=0)
                    for p in (1, 2):
                        g.units[p], g.ore[p] = {}, 0
                    if keep == "unit":
                        g.own(2, next(iter(plan.ours)), 1)
                    if keep == "ore":
                        g.ore[2] = price
                    g.until(200)
                    self.assertEqual(g.result, {} if keep else {1: "Defeat", 2: "Defeat"})

    def test_variables_live_where_the_game_keeps_them(self):
        for name, plan in self.plans.items():
            script = triggers.Script(plan)
            text = script.text()
            self.assertEqual({int(n) for n in re.findall(r'Set Deaths\("Player (\d+)"', text)}, {FOE}, name)
            self.assertEqual(len(set(script.vars.values())), len(script.vars))
            self.assertFalse(set(script.vars.values()) & {plan.stats[n]["name"] for n, *_ in plan.units()})
            self.assertNotRegex(text, r"Memory|Masked|Wait\(")


class Parts(unittest.TestCase):
    """조각마다 하는 일."""

    @classmethod
    def setUpClass(cls):
        cls.mine, cls.station, cls.snow, cls.swarm = (plan_of(p) for p in (MINE, STATION, SNOW, SWARM))

    def test_given(self):
        g = Game(self.mine, [1], kill=0).until(3)
        self.assertEqual((g.has(1, "marine"), g.ore[1]), (1, 0))

    def test_pick_once(self):
        for i, row in enumerate(self.station.d["start"]["picks"], 1):
            g = Game(self.station, [1], kill=0).until(3)
            g.go(1, f"pick{i}", planner.RUNNER)
            g.cycle(5)
            self.assertEqual((g.has(1, row["unit"]), g.count(1, planner.RUNNER)), (row["count"], 0))
        self.assertTrue(g.heard("picked"))

    def test_tickets_become_units(self):
        """뽑기권은 하나씩 사라지고, 나온 것은 모두 설계의 주머니에 있다. 꽝도 나온다."""
        seen = {}
        for seed in range(40):
            g = Game(self.snow, [1], kill=0, seed=seed).until(3)
            g.go(1, "draw", self.snow.ticket)
            g.cycle(20)
            for k in self.snow.ours:
                seen[k] = seen.get(k, 0) + g.has(1, k)
            seen["none"] = seen.get("none", 0) + g.heard("blank")
            self.assertEqual(g.count(1, self.snow.ticket, "draw"), 0)
        self.assertTrue(all(seen.get(k) for k in ("gunner", "blade", "rider", "torch", "walker", "none")), seen)
        self.assertFalse(seen["legend1"])

    def test_draw_for_ore(self):
        """돈을 내고 뽑는다. 모자라면 안 뽑히고, 서 있어도 한꺼번에 다 쓰지 않는다."""
        g, price = began(self.swarm, [1], kill=0), self.swarm.draw["price"]
        g.go(1, "draw")
        g.ore[1] = price - 1
        g.cycle(6)
        self.assertEqual(g.ore[1], price - 1)
        g.ore[1] = price * 3
        g.cycle(3)
        self.assertEqual(g.ore[1], price * 2)
        self.assertEqual(g.cycle(14).ore[1], 0)

    def test_merge_named(self):
        """정한 유닛을 정한 수만큼 거두고 꼭 하나가 나온다. 모자라면 그대로다."""
        g = began(self.swarm, [1], kill=0)
        g.units[1] = {}
        g.own(1, "hydra", 2, "merge")
        g.cycle(6)
        self.assertEqual((g.has(1, "hydra"), g.has(1, "hunter")), (2, 0))
        g.own(1, "hydra", 3, "merge")
        g.cycle(8)
        self.assertEqual((g.has(1, "hydra"), g.has(1, "hunter")), (2, 1))

    def test_merge_by_stars(self):
        """별이 같으면 종류가 달라도 합쳐진다. 두 기가 사라지고 값을 한 번 낸다. 별이 다르면 안 합쳐진다."""
        out, price = {}, self.snow.merge["price"]
        for seed in range(30):
            g = Game(self.snow, [1], kill=0, seed=seed).until(3)
            g.units[1] = {}
            g.own(1, "gunner", 1, "merge")
            g.own(1, "walker", 1, "merge")
            g.ore[1] = 1000
            g.cycle(5)
            self.assertEqual((g.has(1, "gunner"), g.has(1, "walker"), g.ore[1]), (1, 1, 1000))
            g.own(1, "blade", 1, "merge")
            g.cycle(8)
            self.assertEqual((g.has(1, "gunner"), g.has(1, "blade"), g.ore[1]), (0, 0, 1000 - price))
            for k in self.snow.ours:
                out[k] = out.get(k, 0) + g.has(1, k) - (k == "walker")
        self.assertGreater(out["walker"] + out["strider"] + out["eye"], 12)

    def test_three_of_a_kind(self):
        """같은 유닛 셋이 한꺼번에 서 있어도 둘만 거둔다."""
        g = Game(self.snow, [1], kill=0).until(3)
        g.units[1], g.ore[1] = {}, 1000
        g.own(1, "gunner", 3, "merge")
        g.cycle(5)
        self.assertEqual(g.has(1, "gunner"), 1)

    def test_hero_for_ore(self):
        plan, h = self.station, self.station.d["heroes"][0]
        g = began(plan, [1], kill=0)
        g.units[1] = {}
        g.own(1, h["from"], 2, "hero")
        g.ore[1] = h["price"] - 1
        self.assertEqual(g.cycle(4).has(1, h["unit"]), 0)
        g.ore[1] = h["price"] * 2
        g.cycle(4)
        self.assertEqual((g.has(1, h["unit"]), g.has(1, h["from"]), g.ore[1]), (1, 1, h["price"]))      # 한 번에 한 명
        g.units[1] = {}
        g.own(1, "rifle", 1, "hero")
        g.own(1, "mech", 1, "hero")
        g.cycle(3)
        self.assertEqual((g.has(1, "rifle"), g.has(1, "mech")), (1, 1))
        self.assertTrue(g.heard("mixed"))

    def test_hero_for_goal(self):
        plan = self.mine
        towers = plan.d["heroes"][0]["after"]
        g = Game(plan, [1], [(t, 10) for t in towers[:-1]], kill=0).until(20)
        g.go(1, "exchange")
        self.assertEqual(g.cycle(3).has(1, "ace"), 0)
        g.standing.pop("site-" + towers[-1])
        g.go(1, "exchange")
        self.assertEqual(g.cycle(4).has(1, "ace"), 1)

    def test_recruits_walk_out(self):
        g = Game(self.mine, [1], kill=0).until(3)
        g.own(1, "marine", 2, "base")
        g.cycle(2)
        self.assertEqual((g.has(1, "marine", "base"), g.has(1, "marine", "arrive")), (0, 3))

    def test_money_and_healing(self):
        plan = self.mine
        g, (points, ore) = Game(plan, [1], kill=0).until(3), plan.d["exchange"][0]
        g.score[1] = points * 2 + 5
        g.go(1, "exchange")
        g.cycle(3)
        self.assertEqual((g.score[1], g.ore[1]), (5, ore * 2))
        g.go(1, "heal")
        g.cycle()
        self.assertIn((1, "Hit", "Men", "heal"), g.healed)
        g.go(1, "field1")
        g.cycle()
        self.assertNotIn((1, "Hit", "Men", "field1"), g.healed)
        g.score[1] = 130
        g.cycle()
        self.assertEqual((g.score[1], (1, "Hit", "Men", "field1") in g.healed), (30, True))
        g.give(1, "Terran Medic", 1, "base")
        g.cycle()
        self.assertEqual((g.count(1, "Terran Medic"), (1, "Hit", "Men", "Anywhere") in g.healed), (0, True))

    def test_inside_only_while_we_are_there(self):
        """우리가 방에 있을 때만 나오고, 나가면 멈추고, 쌓이면 쉰다."""
        plan = self.station
        g = began(plan, [1], kill=0)
        self.assertEqual(g.came("site-g_dock"), 0)
        g.go(1, "room-dock")
        g.until(g.time + 60)
        first = g.came("site-g_dock")
        self.assertGreater(first, 10)
        g.go(1, "arrive")
        g.until(g.time + 60)
        self.assertEqual(g.came("site-g_dock"), first)

    def test_march_never_waits(self):
        g = Game(self.mine, [1], kill=.5).until(100)
        self.assertAlmostEqual(g.came("site-mine1"), 100 / 8 * 2 * self.mine.party, delta=16)
        self.assertEqual(g.came("site-mine2"), 0)          # 앞 건물이 부서져야 시작한다

    def test_trap_pays_after_the_fight(self):
        """부수자마자는 안 주고, 쏟아진 적을 다 잡아야 준다. 안 부숴도 이긴다."""
        plan = self.swarm
        g = began(plan, [1], kill=0)
        g.go(1, "room-vault")
        g.ore[1] = 0
        g.cycle(2)
        self.assertTrue(g.heard("trap"))
        g.standing.pop("site-silo")
        g.cycle(12)
        self.assertEqual((g.ore[1], any(f[3] == SIDE for f in g.foes)), (0, True))
        g.foes = [f for f in g.foes if f[3] != SIDE]
        g.cycle(6)
        self.assertEqual((g.ore[1], g.has(1, "ultra")), (9000, 1))
        rest = [(k, t) for k, t in schedule(plan) if k != "silo"]
        self.assertEqual(began(plan, [1], smash=rest).run().result, {1: "Victory"})

    def test_locks(self):
        g = Game(self.mine, [1], kill=0).until(3)
        g.go(1, "lock-lair")
        g.cycle()
        self.assertEqual(g.has(1, "marine", "back-lair"), 1)
        self.assertTrue(g.heard("locked"))
        for t in self.mine.rooms["lair"]["lock"]:
            g.standing.pop("site-" + t)
        g.until(12)
        g.go(1, "lock-lair")
        g.cycle(2)
        self.assertEqual(g.has(1, "marine", "lock-lair"), 1)

    def test_ends(self):
        """보스는 정한 건물 뒤에 나오고 잡아야 이긴다. wipe 는 하나라도 남으면 안 이긴다."""
        g = Game(self.mine, [1], schedule(self.mine, 10), kill=0).until(300)
        self.assertEqual((g.result, g.came("boss") >= 1), ({}, True))
        g.foes = []
        self.assertEqual(g.cycle(4).result, {1: "Victory"})
        g = began(self.station, [1], smash=schedule(self.station, 10), kill=0).until(200)
        self.assertEqual(g.result, {})
        g.foes = g.foes[:1]
        self.assertEqual(g.cycle(4).result, {})
        g.foes = []
        self.assertEqual(g.cycle(4).result, {1: "Victory"})

    def test_raids_and_ambush(self):
        g = Game(self.snow, [1], kill=0).until(430)
        self.assertGreater(g.came("raid1"), 0)
        g = Game(self.mine, [1], kill=0).until(5)
        g.go(1, "trap1")
        g.cycle(20)
        self.assertEqual(g.came("trap1"), 8 * self.mine.party)

    def test_skills(self):
        """능력은 시작 구역 밖에서만 돈다."""
        g = began(self.swarm, [1], kill=0)
        g.units[1] = {}
        g.own(1, "torr", 1, "arrive")
        g.until(g.time + 60)
        self.assertFalse([h for h in g.healed if h[3] == "near-torr"])
        g.go(1, "room-canyon")
        g.until(g.time + 60)
        self.assertTrue([h for h in g.healed if h[3] == "near-torr"])
        g = Game(self.snow, [1], kill=0).until(3)
        g.own(1, "storm", 1)
        g.until(40)
        self.assertIn((1, "Shield", "Protoss Archon", "Anywhere"), g.healed)


class Extras(unittest.TestCase):
    """선택 항목과 지름길."""

    def test_levels(self):
        plan, rows = plan_of(SWARM), design.load(SWARM)["options"]["levels"]["rows"]
        points, ore = plan.d["exchange"][0]
        laid = lambda g: sum(n for _t, _u, n, at in g.made if at.startswith("horde"))
        plain = laid(began(plan, [1], kill=0).until(60))
        for i, row in enumerate(rows, 1):
            g = began(plan, [1], kill=0)
            g.take(1, planner.RUNNER, 1, "desk")
            g.give(1, planner.RUNNER, 1, f"level{i}")
            g.until(60)
            g.score[1], g.ore[1] = points, 0
            g.go(1, "exchange")
            self.assertEqual(g.cycle(2).ore[1], round(ore * row["percent"] / 100))
            self.assertAlmostEqual(laid(g) / plain - 1, row.get("laid", 0) / 100, delta=.1)

    def test_gift(self):
        plan, amount = plan_of(SWARM), 500
        g = began(plan, [1, 3], kill=0)
        g.ore.update({1: amount + 7, 3: 0})
        g.go(1, "gift3", planner.RUNNER)
        self.assertEqual(g.cycle(1).ore[3], 0)             # 지나가기만 하면 안 간다
        g.cycle(6)
        self.assertEqual((g.ore[1], g.ore[3]), (7, amount))
        g.ore[1] = amount * 2
        g.go(1, "gift2", planner.RUNNER)
        self.assertEqual(g.cycle(8).ore[1], amount * 2)    # 빈 자리에는 안 보낸다

    def test_crowd(self):
        def on(d):
            d["options"] = {"crowd": {"percent": [100, 90, 80, 70]}}
            d["texts"]["crowd"] = "${count}명입니다. ${points}점에 ${ore}원."
        plan = plan_of(MINE, on)
        points, ore = plan.d["exchange"][0]
        for seats, percent in (([2], 100), ([1, 2, 4], 80)):
            g = Game(plan, seats, kill=0).until(20)
            g.score[seats[0]], g.ore[seats[0]] = points, 0
            g.go(seats[0], "exchange")
            self.assertEqual(g.cycle(2).ore[seats[0]], round(ore * percent / 100))

    def test_warp(self):
        def on(d):
            d["warps"] = [{"at": [90, 12], "to": [52, 36], "name": "갱도 승강기", "after": "vat"}]
            d["texts"]["opened"] = "${warp} 이용 가능!"
        plan = plan_of(MINE, on)
        g = Game(plan, [1], kill=0).until(6)
        g.go(1, "warp1")
        self.assertEqual(g.cycle(2).has(1, "marine", "warp1"), 1)
        g.standing.pop("site-vat")
        self.assertEqual(g.cycle(4).has(1, "marine", "exit1"), 1)

    def test_revive(self):
        """정한 횟수만큼 시작할 때처럼 다시 일으켜 준다. 그다음에는 진다."""
        for path, back in ((MINE, lambda g: g.has(1, "marine")), (SNOW, lambda g: g.count(1, g.plan.ticket)), (STATION, lambda g: g.count(1, planner.RUNNER, "hall"))):
            def on(d):
                d["start"]["revive"] = 1
                d["texts"]["revive"] = "\\x03다시 한 번!"
            g = began(plan_of(path, on), [1], kill=0)
            g.units[1], g.ore[1] = {}, 0
            g.cycle(9)
            self.assertEqual(back(g), 1, path)
            g.units[1], g.ore[1] = {}, 0
            self.assertEqual(g.cycle(60).result, {1: "Defeat"})

    def test_feats(self):
        def on(d):
            d["feats"] = [{"foe": "dog", "kills": 5, "reward": {"ore": 700}}]
            d["texts"]["feat"] = "\\x07${foe} ${kills}마리!\\x02 ${prize}"
        g = Game(plan_of(MINE, on), [1], kill=0).until(3)
        g.killed[1, "Zerg Zergling"] = 4
        self.assertEqual(g.cycle(2).ore[1], 0)
        g.killed[1, "Zerg Zergling"] = 9
        self.assertEqual(g.cycle(4).ore[1], 700)

    def test_piece(self):
        """조각을 얹으면 목록은 이어지고 표는 덮인다."""
        d = design.load(MINE, {"units": {"marine": {"hp": 5000}}, "traps": [{"at": [60, 30], "foes": {"dog": 3}}]})
        self.assertEqual((d["units"]["marine"]["hp"], d["units"]["marine"]["hit"], len(d["traps"])), (5000, design.load(MINE)["units"]["marine"]["hit"], len(design.load(MINE)["traps"]) + 1))


class Refused(unittest.TestCase):
    """못 노는 설계는 까닭과 함께 거절하고, 취향은 막지 않는다."""

    def refuse(self, why, change, path=MINE):
        with self.subTest(why=why), self.assertRaisesRegex(RecipeError, why):
            plan_of(path, change)

    def test_shape(self):
        self.refuse("concept 이 없습니다", lambda d: d.pop("concept"))
        self.refuse("모르는 칸", lambda d: d["upgrade"].update(stp=3))
        self.refuse("수 꼴", lambda d: d["units"]["marine"].update(hp="많이"))
        self.refuse("글이 비었습니다: texts.arrived", lambda d: d["texts"].pop("arrived"))
        self.refuse("모르는 자리표시", lambda d: d["texts"].update(start="${없는말}"))
        self.refuse("조사는", lambda d: d["texts"].update(victory="${boss}을 잡았습니다"))
        self.refuse("너무 깁니다", lambda d: d["texts"].update(victory="승리 " * 40))
        self.refuse("색을 넣지 않습니다", lambda d: d["texts"].update(title="\\x03마린"))

    def test_cannot_be_played(self):
        self.refuse("같은 .* 입니다", lambda d: d["sites"][0].update(unit="Zerg Hive"))
        self.refuse("우리 유닛이라 적으로", lambda d: d["foes"]["dog"].update(unit="Terran Marine"))
        self.refuse("영영 안 열립니다", lambda d: d["rooms"][-1].update(lock=["hive"]))
        self.refuse("시작하자마자 잡을 적이 없습니다", lambda d: ([r.update(laid=[]) for r in d["rooms"]], d["sites"][0].pop("spawn")))
        self.refuse("보스는 다른 데서", lambda d: d["sites"][0]["spawn"][0]["foes"].update(queen=1))
        self.refuse("건물에서 뽑을 수 없습니다", lambda d: (d["units"]["marine"].update(unit="Jim Raynor (Vulture)")))
        self.refuse("원래 무적", lambda d: d["sites"][1].update(unit="Khaydarin Crystal Formation"))
        self.refuse("하늘을 못 때립니다", lambda d: (d["units"].update(blade={"unit": "Terran Firebat", "name": "화염병", "hp": 1, "hit": 1, "bonus": 1}), d["units"].pop("marine"), d["units"].pop("ace"), d.update(heroes=[]),
                                               d["foes"]["dog"].update(unit="Zerg Mutalisk"), d["start"].update(give={"blade": 1}), d["recruit"]["train"].update(units=["blade"])))
        self.refuse("wipe 면 모든 건물", lambda d: d["end"].update(win="wipe"), SWARM)
        self.refuse("recruit.draw 가 있어야", lambda d: d["sites"][0]["reward"].update(tickets=1))
        self.refuse("심부름꾼이 서 있는 곳", lambda d: d["options"]["gift"]["at"].__setitem__(2, [16, 92]), SWARM)
        self.refuse("생산 구역.*좁아", lambda d: d["base"].update(r=[8, 4]))

    def test_copy_is_refused(self):
        self.refuse("너무 닮았습니다", lambda d: d.update(concept="다른 이야기"))
        plan_of(MINE, lambda d: d.update(concept="다른 이야기", bend={"same": "지난번 맵과 비슷하게 해 줘"}))

    def test_taste_is_free(self):
        """영웅 없이, 싸고 약한 마린 떼로, 문 없이, 건물 셋으로, 마린과 고스트를 함께. 막지 않는다."""
        def change(d):
            d.update(heroes=[], concept="마린 떼로 밀기", supply=60, bend={"same": "예시에서 바꿔 본 것"})
            d["units"].pop("ace")
            d["units"]["marine"].update(hp=60, armor=0, hit=8, price=100)
            d["units"]["ghost"] = {"unit": "Terran Ghost", "name": "저격수", "hp": 80, "hit": 14, "bonus": 1, "price": 180}
            d["recruit"]["train"]["units"] = ["marine", "ghost"]
            d["start"].update(give={"marine": 6}, ore=500)
            d["sites"] = [s for s in d["sites"] if s["id"] in ("mine1", "vat", "tower1")]
            d["end"] = {"win": "sites", "sites": ["tower1"]}
            d["rooms"] = d["rooms"][:3]
            d["heal"].pop("field")
            d["traps"] = []
            for k in ("hero", "locked", "ambush", "boss"):
                d["texts"].pop(k)
            d["texts"].update(victory="\\x07승리!", objectives="\\x03감염된 광산\\x02을 부수세요.\n\\x07승리\\x02: 정신체 부수기\n\\x06패배\\x02: 전멸")
        plan = plan_of(MINE, change)
        self.assertEqual(began(plan, [1], smash=schedule(plan)).run().result, {1: "Victory"})

    def test_notes_list_every_field(self):
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        lost = [line.split(" | ")[0] for line in design.table() if line.split(" | ")[0] not in notes]
        self.assertEqual(lost, [])

    def test_every_field_is_read(self):
        """칸만 있고 하는 일이 없는 것이 없다."""
        code = ""
        for name in ("plan", "triggers", "land", "recipe", "rules", "war"):
            with open(os.path.join(HERE, name + ".py"), encoding="utf-8") as f:
                code += f.read()
        lost = [f"{s}.{n}" for s, n, *_ in design.FIELDS if f'"{n}"' not in code and n not in ("dilemmas",)]
        self.assertEqual(lost, [])


class Sim(unittest.TestCase):
    """난이도 모의가 쓸모 있게 갈리는가."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.plan = planner.Plan(MINE)
        cls.far = recipe.ground(cls.plan, cls.dir.name + "/m.scx")[0]

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_skill_and_choices_matter(self):
        rate = lambda **k: war.play(self.plan, self.far, 3, tries=2, **k)[0]
        self.assertEqual((rate(), rate(style="무조건 돌격"), rate(style="업글 없이")), (1, 0, 0))

    def test_too_hard_and_too_easy(self):
        for change, why in ((lambda p: [f.update(hit=f["hit"] * 6) for f in p.foes.values()], "끝까지 깨지 못합니다"), (lambda p: p.d["difficulty"].update(minutes=[80, 100]), "너무 빨리 끝납니다")):
            p = copy.deepcopy(self.plan)
            change(p)
            with self.assertRaisesRegex(RecipeError, why):
                war.gate(p, self.far, tries=2)


def marked(path):
    """맵에 나올 수 있는 글마다 표시를 붙인 설계."""
    def mark(v):
        return "\n".join(MARK + x if x else x for x in v.split("\n")) if isinstance(v, str) else [mark(x) for x in v] if isinstance(v, list) else {k: x if k == "seconds" else mark(x) for k, x in v.items()} if isinstance(v, dict) else v
    d = design.load(path)
    d["names"], d["texts"] = {k: mark(v) for k, v in d["names"].items()}, mark(d["texts"])
    levels = (d.get("options") or {}).get("levels")
    for one in [*d["units"].values(), *d["foes"].values(), *d["sites"], *((levels or {}).get("rows", []))]:
        one["name"] = mark(one["name"])
        if one.get("note"):
            one["note"] = mark(one["note"])
    if levels:
        levels["usual"] = mark(levels["usual"])
    for r in d.get("raids", []):
        r["say"] = mark(r["say"])
    d["bend"] = {"same": "시험"}
    return d


class Built(unittest.TestCase):
    """네 설계를 맵으로 만들어 다시 연다. 난이도는 다른 데서 본다."""

    @classmethod
    def setUpClass(cls):
        cls.dir, cls.maps = tempfile.TemporaryDirectory(), {}
        for name, path in EXAMPLES.items():
            p, out = planner.Plan(marked(path)), os.path.join(cls.dir.name, name + ".scx")
            recipe.build(p, out, gate=False)
            cls.maps[name] = (p, out)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_saved_values(self):
        for name, (p, out) in self.maps.items():
            self.assertEqual(recipe.reread(p, out), [], name)
            other = copy.deepcopy(p)
            next(iter(other.foes.values()))["hp"] += 1
            self.assertTrue(recipe.reread(other, out))
            other = copy.deepcopy(p)
            one, two = list(other.order)[:2]                   # 두 건물의 스위치를 바꿔 견준다
            other.order[one], other.order[two] = other.order[two], other.order[one]
            self.assertIn("스위치를 보는 번호", " ".join(recipe.reread(other, out)))

    def test_roundtrip(self):
        for _p, out in self.maps.values():
            said = subprocess.run([scmap.find_cli(), "roundtrip", out], capture_output=True, text=True, check=True).stdout
            self.assertIn("CHK 바이트 일치 : 예", said)

    def test_all_text_comes_from_the_design(self):
        """표시가 없는 한글이 맵에 하나도 없다. 값을 붙이는 말은 표시가 있는 이름 뒤에 온다."""
        for name, (_p, out) in self.maps.items():
            chk = out + ".chk"
            scmap.Cli(out, install()).run("chk", out, chk)
            with open(chk, "rb") as f:
                tables = [bytes(body) for n, body in recipe.read_sections(f.read()) if n in ("STR ", "STRx")]
            lines = [x for t in tables for s in t.split(b"\0") for x in re.split(r"[\r\n]+", s.decode("utf-8", "replace")) if re.search("[가-힣]", x)]
            self.assertGreater(len(lines), 30)
            self.assertEqual([x for x in lines if MARK not in x], [], name)

    def test_places(self):
        """깔린 떼와 건물이 모두 놓였고, 저마다 걸어갈 수 있는 땅에 있다."""
        for name, (p, _out) in self.maps.items():
            self.assertEqual(len(p.hordes), sum(g["groups"] for r in p.d["rooms"] for g in r["laid"]), name)
            self.assertGreaterEqual(len(p.posts), sum(sum((r["guards"] or {}).values()) for r in p.d["rooms"]) * .6)


if __name__ == "__main__":
    unittest.main(verbosity=1)
