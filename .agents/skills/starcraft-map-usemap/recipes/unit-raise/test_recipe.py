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
import unittest.mock

import bw
import design
import plan as planner
import recipe
import rules
import triggers
import war
from common import CYCLE, FOE, HERE, SIDE, RecipeError, install, scmap, unit_table

EXAMPLES = {os.path.basename(p)[:-5]: p for p in sorted(glob.glob(os.path.join(HERE, "examples", "*.json")))}
MINE, STATION, SNOW, SWARM = (EXAMPLES[k] for k in ("mine-town", "space-station", "snow-mountain", "desert-swarm"))
QUIET = {"Set Alliance Status", "Run AI Script", "Center View", "Set Mission Objectives", "Leaderboard Computer Players", "Leader Board Points", "Minimap Ping", "Preserve Trigger", "Play WAV", "Order", "Set Invincibility", "Run AI Script At Location", "Modify Unit Hanger Count"}
HOME = {"arrive", "exchange", "heal", "hero", "draw", "merge", "jump"}
MARK = "※"
HUTS = ("Terran Supply Depot", "Terran Missile Turret", "Terran Bunker")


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
        self.foes, self.made, self.said, self.healed, self.moved, self.removed, self.sounds = [], [], [], [], [], [], []
        self.killed = {}
        self.standing = {"site-" + s["id"]: s["unit"] for s in plan.sites}
        self.bases = {t["seat"] for t in plan.towns}        # 적 기지는 건물을 다 부순 뒤에 무너진 것으로 친다
        zones, fighters = plan.places(), {u["id"] for u in plan.ours.values()} | {plan.ids[planner.RUNNER], plan.ids.get(plan.ticket), plan.ids.get(plan.rare)}
        for n, x, y, owner, _s in plan.units():
            if owner in plan.seats and n in fighters:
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

    def group(self, word, me):
        return self.present if word == "Force 1" else self.plan.computers() if word == "Foes" else [self.who(word, me)]

    def seated(self, who):
        return who == FOE or who in self.plan.computers() or who in self.present and who not in self.result

    @staticmethod
    def compare(value, how, n):
        return {"At least": value >= int(n), "At most": value <= int(n), "Exactly": value == int(n)}[how]

    def count(self, owner, unit, place=None):
        if owner in self.plan.computers():
            men = sum(unit in ("Men", "Any unit", f[0]) and place in (None, f[1]) and f[3] == owner for f in self.foes)
            return men + sum(unit in ("Any unit", u) and place in (None, at) for at, u in self.standing.items() if owner == FOE) + (unit == "Any unit" and place is None and owner in self.bases)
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
            return self.compare(sum(self.count(p, a[1], a[2]) for p in self.group(a[0], me)), a[3], a[4])
        if name == "Command":
            return self.compare(sum(self.count(p, a[1]) for p in self.group(a[0], me)), a[2], a[3])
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
            if owner in self.plan.computers():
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
            if a[0] == "Foes":
                self.foes = [f for f in self.foes if (f[0], f[1]) != (a[1], a[3])]
            else:
                self.take(self.who(a[0], me), a[1], a[2], a[3])
        elif name == "Move Unit":
            self.moved.append((me, a[3], a[4]))
            left = 10 ** 6 if a[2] == "All" else int(a[2])
            for (u, at), n in list(self.units[me].items()):
                if a[1] in ("Men", u) and self.inside(at, a[3]) and left:
                    go, left = min(n, left), left - min(n, left)
                    self.take(me, u, go, at)
                    self.give(me, u, go, a[4])
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.append((round(self.time), me, a[1]))
        elif name == "Play WAV":
            self.sounds.append(a[0])
        elif name not in QUIET | {"Move Location"}:
            raise AssertionError(f"모르는 동작 {name}")

    def cycle(self, n=1):
        for _ in range(n):
            for seat, when in self.leave.items():
                if self.time >= when:
                    self.present.discard(seat)
            while self.smash and self.time >= self.smash[0][1]:
                self.standing.pop("site-" + self.smash.pop(0)[0], None)
                self.bases = self.bases if self.smash else set()
            for me in sorted(self.present) + sorted(self.plan.computers()):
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

    def test_more_people_more_foes(self):
        """혼자면 설계에 적은 수, 사람이 늘면 plan.many 만큼. 끄면 몇 명이 하든 가득 찼을 때의 수다. 어느 자리에 앉든 같다."""
        for path, off in ((MINE, 0), (SNOW, 0), (MINE, 1)):
            plan = plan_of(path, scale=0) if off else plan_of(path)
            s = plan.sites[0]
            w, every = s["spawn"][0], max(1, round(s["spawn"][0]["every"] / CYCLE)) + 1
            for seats in ([1], [len(plan.seats)], list(plan.seats)[:plan.half], list(plan.seats)):
                with self.subTest(path=path, off=off, seats=seats):
                    people, g = len(plan.seats) if off else len(seats), began(plan, seats, kill=0).until(90)
                    made = {}
                    for _t, unit, n, at in g.made:
                        made.setdefault((at, unit), []).append(n)
                    for k, n in w["foes"].items():
                        got = made["site-" + s["id"], plan.foes[k]["unit"]]
                        self.assertEqual(sum(got) % plan.many(n, people), 0)
                        self.assertAlmostEqual(sum(got) / plan.many(n, people), 90 / (every * CYCLE), delta=3)
                    for i, h in enumerate(plan.hordes, 1):
                        for k, n in h["foes"].items():
                            self.assertEqual(sum(made[f"horde{i}", plan.foes[k]["unit"]]), plan.laid(n, people))

    def test_leaving_brings_fewer(self):
        """나간 사람은 그다음에 나오는 적부터 안 센다. 모두 잃고 기다리는 사람은 센다."""
        plan = self.plans["mine-town"]
        s, k = plan.sites[0], "dog"
        def wave(g, until):
            start = len(g.made)
            g.until(until)
            return {t: sum(n for when, u, n, at in g.made[start:] if when == t and at == "site-mine1") for t, *_x in g.made[start:]}
        g = began(plan, [1, 2, 3], kill=0, leave={3: 60})
        g.units[2] = {}                                     # 2번은 모두 잃었지만 남아 있다
        self.assertEqual(max(wave(g, 55).values()), plan.many(s["spawn"][0]["foes"][k], 3))
        g.until(75)
        self.assertEqual(max(wave(g, 120).values()), plan.many(s["spawn"][0]["foes"][k], 2))

    def test_wiped_out_loses(self):
        """유닛도 그것을 얻을 길도 없으면 진다. 한 사람이라도 버티면 안 진다. 돈은 건물에서 뽑을 수 있을 때만 친다."""
        for name, path in EXAMPLES.items():
            plan = plan_of(path, lambda d: d["start"].update(revive=0))
            with self.subTest(design=name):
                price = min([plan.ours[k]["price"] for k in (plan.train or {}).get("units", [])] or [60000])
                self.assertEqual("ore" in plan.lasting(), bool(plan.train))
                for keep in (None, "unit", "ore", *(plan.lasting() - {"ore"})):
                    g = began(plan, [1, 2], kill=0)
                    for p in (1, 2):
                        g.units[p], g.ore[p] = {}, 0
                    if keep == "unit":
                        g.own(2, next(iter(plan.ours)), 1)
                    if keep == "ore":
                        g.ore[2] = price
                    if keep in ("ticket", "rare"):
                        g.give(2, getattr(plan, keep), 1, "arrive")
                    g.until(200)
                    self.assertEqual(g.result, {} if keep == "unit" or keep in plan.lasting() else {1: "Defeat", 2: "Defeat"}, keep)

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
        """뽑기권은 하나씩 사라지고, 나온 것은 모두 설계의 주머니에 있다. 빈손은 없다."""
        seen = {}
        for seed in range(40):
            g = Game(self.snow, [1], kill=0, seed=seed).until(3)
            g.go(1, "draw", self.snow.ticket)
            g.cycle(20)
            for k in self.snow.ours:
                seen[k] = seen.get(k, 0) + g.has(1, k)
            self.assertEqual(g.count(1, self.snow.ticket, "draw"), 0)
            self.assertGreater(sum(g.units[1].values()), 2)
            seen["rare"] = seen.get("rare", 0) + g.count(1, self.snow.rare)
        self.assertTrue(all(seen.get(k) for k in ("gunner", "blade", "rider", "torch", "walker", "rare")), seen)
        self.assertFalse(seen["legend1"])

    def test_draw_for_ore(self):
        """돈을 내고 뽑는다. 모자라면 그대로 서 있고, 모이면 하나 뽑고 원위치한다."""
        g, price = began(self.swarm, [1], kill=0), self.swarm.draw["price"]
        g.go(1, "draw")
        g.ore[1] = price - 1
        g.cycle(6)
        self.assertEqual(g.ore[1], price - 1)
        g.ore[1] = price * 3
        self.assertEqual((g.cycle(1).ore[1], g.cycle(20).ore[1]), (price * 2, price * 2))      # 한 번 세우면 하나만
        g.go(1, "draw")
        self.assertEqual(g.cycle(20).ore[1], price)         # 다시 세우면 또 하나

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

    def test_merge_by_sum(self):
        """원본 방식. 하나 넣으면 별이 쌓이고, 별이 달라도 둘이 되면 그 합계의 주머니에서 꼭 무엇이 나온다."""
        got = {}
        for seed in range(40):
            g = Game(self.snow, [1], kill=0, seed=seed).until(3)
            g.units[1] = {}
            g.own(1, "gunner", 1, "merge")
            g.cycle(4)
            self.assertEqual((sum(g.units[1].values()), g.heard("banked")), (0, True))
            g.own(1, "walker", 3, "merge")               # 여럿이 서 있어도 하나만 더 거둔다
            g.cycle(1)
            self.assertEqual((g.has(1, "walker", "merge"), sum(g.units[1].values())), (2, 3))
            for k, u in self.snow.ours.items():
                got[u["stars"]] = got.get(u["stars"], 0) + g.has(1, k) - 2 * (k == "walker")
        self.assertEqual(set(k for k, n in got.items() if n), {1, 2, 3}, got)
        self.assertEqual(sum(got.values()), 40)
        self.assertGreater(got[3], got[1] * .6)

    def test_only_one_of_the_best(self):
        """센 유닛은 고급 뽑기권과 큰 합치기에서 팀에 하나뿐이다. 누가 가졌으면 다른 것이 나온다."""
        for seed in range(25):
            g = Game(self.snow, [1, 2], kill=0, seed=seed).until(3)
            g.units[1], g.units[2] = {}, {}
            for k in self.snow.ours:
                if self.snow.ours[k]["stars"] >= 3 and k != "storm":
                    g.own(2, k, 1)
            g.give(1, self.snow.rare, 3, "draw")
            g.cycle(60)
            self.assertEqual(g.count(1, self.snow.rare, "draw"), 0)
            mine = {k: g.has(1, k) for k, u in self.snow.ours.items() if u["stars"] >= 3}
            self.assertLessEqual(mine.pop("storm"), 1)
            self.assertFalse(any(mine.values()), mine)
        loose = plan_of(SNOW, lambda d: d["recruit"].update(unique=0))
        self.assertNotIn("Force 1\", \"Protoss Archon", triggers.Script(loose).text())

    def test_jump(self):
        """돈을 내면 서 있는 것 가운데 하나만 정한 곳들 중 아무 데로 간다. 모자라면 안 간다."""
        seen, price = set(), self.snow.jump["price"]
        for seed in range(30):
            g = Game(self.snow, [1], kill=0, seed=seed).until(3)
            g.units[1], g.ore[1] = {}, price - 1
            g.own(1, "gunner", 3, "jump")
            g.cycle(3)
            self.assertEqual(g.has(1, "gunner", "jump"), 3)
            g.ore[1] = price
            g.cycle(3)
            self.assertEqual((g.has(1, "gunner", "jump"), g.ore[1]), (2, 0))
            seen |= {at for (_u, at) in g.units[1] if at != "jump"}
        self.assertEqual(seen, {f"jump{i}" for i in range(1, len(self.snow.jump["to"]) + 1)})

    def test_living_base(self):
        """적 기지: 제 자리의 컴퓨터가 돈을 받고 그 종족의 스크립트를 부른다. 기지까지 없애야 이긴다."""
        t = self.station.towns[0]
        rows = [r for r in parse(triggers.Script(self.station).text()) if r["owners"] == [t["seat"]]]
        calls = [(r, c) for r in rows for c in r["do"] if c[0] == "Run AI Script At Location"]
        self.assertEqual(calls[0][1][1], ["PSUP", "town1"])
        self.assertIn(("Preserve Trigger", []), calls[0][0]["do"])
        self.assertTrue(any(c == ("Set Resources", ["Current Player", "Set To", "8888888", "ore and gas"]) for r in rows for c in r["do"]))
        once = plan_of(STATION, lambda d: d["towns"][0].update(again=0))
        self.assertNotIn(("Preserve Trigger", []), next(r["do"] for r in parse(triggers.Script(once).text()) if any(c[0] == "Run AI Script At Location" for c in r["do"])))
        g = began(self.station, [1, 2], smash=schedule(self.station))
        g.smash, g.standing = [], {}
        self.assertEqual(g.cycle(20).result, {})
        g.bases = set()
        self.assertEqual(g.cycle(3).result, {1: "Victory", 2: "Victory"})

    def test_merge_by_stars(self):
        """선택 항목. 별이 같은 것끼리만 합친다. 두 기가 사라지고 값을 한 번 낸다. 별이 다르면 안 합쳐진다."""
        def same(d):
            d["recruit"]["merge"] = {"at": [72, 57], "price": 100, "rules": [{"stars": 1, "count": 2, "give": {"walker": 5, "strider": 5, "eye": 5, "none": 1}}]}
            d["texts"]["blank"] = "꽝! 아무것도 안 나왔습니다."
        plan = plan_of(SNOW, same)
        out, price = {}, plan.merge["price"]
        for seed in range(30):
            g = Game(plan, [1], kill=0, seed=seed).until(3)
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
        g.cycle(1)
        self.assertEqual(g.has(1, "gunner", "merge"), 1)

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
        g.ore[1] = h["price"]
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

    def test_money_and_healing_are_felt(self):
        """회복되거나 환전될 때마다 글과 소리가 함께 나온다. 되풀이된다고 막지 않는다. 점수가 모자라면 조용하다."""
        for plan in (self.mine, self.station, self.snow, self.swarm):
            g, (points, ore) = Game(plan, [1], kill=0).until(3), plan.d["exchange"][0]
            g.until((plan.levels or {}).get("wait", 0) + 5)     # 난이도를 정한 뒤부터 환전이 된다
            g.units[1] = {}
            g.own(1, next(iter(plan.ours)), 1, "arrive")
            heard = lambda text, sound: (sum(text in t for _s, _p, t in g.said), sum(sound in s for s in g.sounds))
            g.go(1, "heal")
            self.assertEqual((g.cycle(8), heard(plan.say("healed"), "PBaAct00"))[1], (8, 8))
            g.go(1, "exchange")
            g.cycle(8)
            self.assertEqual(heard("미네랄 +", "scorefillend"), (0, 0))
            g.score[1], g.ore[1] = points * 3, 0
            g.cycle(5)
            self.assertEqual((g.ore[1], *heard(plan.say("traded", gain=ore), "scorefillend")), (ore * 3, 3, 3))
        g = Game(self.snow, [1], kill=0).until(3)
        g.units[1], g.score[1] = {}, 450
        g.own(1, "gunner", 1, "field1")
        g.cycle(6)
        self.assertEqual((sum(self.snow.say("aided") in t for *_x, t in g.said), g.score[1]), (2, 50))

    def test_shops_just_sell(self):
        """돈이 모자라면 글도 소리도 없이 그대로 두고, 돈이 생기면 바로 판다. 팔면 선 유닛을 모두 나오는 자리로 돌려보낸다."""
        p = self.snow
        price, key = p.draw["price"], next(iter(p.ours))
        g = Game(p, [1], kill=0).until(3)
        g.units[1] = {}
        g.own(1, key, 3, "draw")
        g.ore[1] = price - 1
        said, sounds = len(g.said), len(g.sounds)
        g.cycle(20)
        self.assertEqual((len(g.said), len(g.sounds), g.has(1, key, "draw"), g.ore[1]), (said, sounds, 3, price - 1))
        g.ore[1] = price * 3
        g.cycle(12)
        self.assertEqual((g.ore[1], g.has(1, key, "draw")), (price * 2, 0))
        self.assertGreaterEqual(g.has(1, key, "arrive"), 3)

    def test_no_price_in_texts(self):
        """값은 선 유닛의 이름에만 있다. 글에 적으면 거절한다."""
        for path in EXAMPLES.values():
            p = plan_of(path)
            for key, unit in p.keeper.items():
                self.assertRegex(p.names()[unit], r"\((.*\d+(원|점)|.*공짜|.* 1장).*\)", key)
        for key, text in (("aided", "체력이 찼습니다. 점수 ${field_score}점"), ("objectives", "환전: ${points}점에 ${ore}원"), ("traded", "미네랄 ${ore를} 받았습니다"), ("start", "${marine_price}원을 모으세요")):
            with self.assertRaisesRegex(RecipeError, "값을 적었습니다"):
                plan_of(MINE, lambda d: d["texts"].update({key: text}))

    def test_worker_builds(self):
        """SCV 는 시작 구역으로 나오고, 지을 수 있는 것은 적은 건물뿐이다. 요구 건물은 처음부터 있다."""
        p = self.mine
        g = Game(p, [1], kill=0).until(3)
        g.give(1, "Terran SCV", 1, "base")
        g.cycle(2)
        self.assertEqual(g.count(1, "Terran SCV", "arrive"), 1)
        self.assertEqual(sum("SCV 도착" in t for *_x, t in g.said), 1)
        made = {p.stats[n]["name"] for n in recipe.buttons(p)[0]}
        self.assertEqual(made, {"Terran Marine", "Terran Firebat", "Terran Ghost", "Terran Medic", "Terran SCV", *HUTS})
        self.assertLessEqual({106, 111, 122}, set(p.kit))
        self.assertNotIn(1, recipe.buttons(p)[3] | recipe.buttons(p)[4])     # 저그뿐이라 락다운은 안 연다
        self.assertEqual([n for n in recipe.buttons(self.station)[0] if p.stats[n]["name"] in ("Terran SCV", *HUTS)], [])
        for why, change in (("은 Protoss Gateway 을 못 짓습니다", lambda d: d["build"]["list"][0].update(unit="Protoss Gateway")), ("Terran Bunker 을 units·foes·sites·names.clutter 에서도", lambda d: d["names"]["clutter"].update({"Terran Bunker": "빈 벙커"}))):
            with self.assertRaisesRegex(RecipeError, why):
                plan_of(MINE, change)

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
        self.assertGreater(first, 5)
        g.go(1, "arrive")
        g.until(g.time + 60)
        self.assertEqual(g.came("site-g_dock"), first)

    def test_march_never_waits(self):
        g = Game(self.mine, [1], kill=.5).until(100)
        self.assertAlmostEqual(g.came("site-mine1"), 100 / 8 * 2, delta=6)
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
        self.assertEqual(g.came("trap1"), 8)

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

    def test_each_has_its_own_skill(self):
        """유닛마다 다른 능력: 도우미가 때리고 사라지기, 함정, 병사가 자라기, 적 지우기, 환전 덤."""
        def out(key, *foes, until=60, plan=self.snow):
            g = Game(plan, [1], kill=0).until(3)
            g.units[1] = {}
            g.own(1, key, 1, "room-cave")
            g.foes, seen = [[u, f"near-{key}", 10 ** 6, FOE] for u in foes], {}
            while g.time < until:
                g.cycle()
                for (u, _at), n in g.units[1].items():
                    seen.setdefault(u, []).append(n)
            return g, seen
        _g, seen = out("legend3", "Zerg Hydralisk")
        self.assertEqual(max(seen["Protoss Scout"]), 3)                  # 쌓이지 않고 그때마다 사라진다
        self.assertLess(len(seen["Protoss Scout"]), 12)
        self.assertNotIn("Protoss Scout", out("legend3")[1])             # 적이 없으면 안 나온다
        _g, seen = out("hero2", "Zerg Hydralisk")
        self.assertEqual(max(seen["Spider Mine"]), 4)
        _g, seen = out("legend4", until=900)
        self.assertLessEqual(max(seen["Zerg Broodling"]), 5)
        self.assertEqual(max(seen["Infested Kerrigan (Infested Terran)"]), 4)
        wipe = plan_of(SNOW, lambda d: d["units"]["storm"].update(skill={"type": "erase", "foes": ["bat"]}))
        g, _seen = out("storm", "Zerg Mutalisk", "Zerg Hydralisk", plan=wipe, until=10)
        self.assertEqual([f[0] for f in g.foes if f[1] == "near-storm"], ["Zerg Hydralisk"])
        paid = {}
        for key in ("legend1", "legend2"):
            g = Game(self.snow, [1], kill=0).until(3)
            g.units[1], g.score[1] = {}, self.snow.d["exchange"][0][0]
            g.own(1, key, 1, "exchange")
            paid[key] = g.cycle(3).ore[1]
        self.assertEqual(paid["legend2"], paid["legend1"] * 1.5)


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
        g.ore[1] += amount * 2
        g.cycle(8)
        self.assertEqual((g.ore[1], g.ore[3], g.count(1, planner.RUNNER, "gift3")), (7 + amount * 2, amount, 0))      # 보내면 원위치해서 한 번만 간다
        g.ore[1] = amount * 2
        g.go(1, "gift2", planner.RUNNER)
        self.assertEqual(g.cycle(8).ore[1], amount * 2)    # 빈 자리에는 안 보낸다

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

    def test_upgrades_finish_at_once(self):
        """연구는 누르면 바로 끝난다. 시간을 두려면 까닭을 적어야 한다."""
        for path in EXAMPLES.values():
            self.assertEqual(plan_of(path).d["upgrade"]["seconds"], 0)
        self.refuse("upgrade.why 에 까닭", lambda d: d["upgrade"].update(seconds=5))
        self.assertEqual(plan_of(MINE, lambda d: d["upgrade"].update(seconds=5, why="연구를 지키는 맵")).d["upgrade"]["seconds"], 5)

    def test_every_seat_is_used(self):
        """인원을 안 적으면 앉을 수 있는 만큼 앉는다. 적게 하려면 까닭을 적는다."""
        for path, seats in ((MINE, 7), (STATION, 6), (SNOW, 7), (SWARM, 6)):
            p = plan_of(path)
            self.assertEqual((len(p.seats), len(p.seats) + len(p.computers()), p.half), (seats, 8, (seats + 1) // 2))
            self.assertIn(f"1~{seats}인", p.say("description"))
            places, mine = p.places(), [(x, y, who) for n, x, y, who, _s in p.units() if who in p.seats and n in {u["id"] for u in p.ours.values()} | {p.ids.get(p.ticket), p.ids[planner.RUNNER]}]
            self.assertEqual({who for *_xy, who in mine}, set(p.seats))
            for x, y, who in mine:                       # 시작부터 회복·환전·뽑기 자리에 서 있지 않는다
                self.assertFalse([k for k in ("heal", "exchange", "draw", "merge", "jump") if k in places and places[k][0] <= x <= places[k][2] and places[k][1] <= y <= places[k][3]], (path, who))
        self.refuse("7명까지 앉을 수 있는데 4명", lambda d: d.update(players=4))
        self.refuse("players 는 1~6 입니다", lambda d: d.update(players=7), STATION)
        self.assertEqual(len(plan_of(MINE, lambda d: d.update(players=4, few="사용자가 넷이서만 한다고 했다")).seats), 4)

    def test_levels_go_to_255(self):
        """공·방업은 0에서 255까지가 기본이다. 까닭을 적으면 적은 값대로 된다."""
        for path in EXAMPLES.values():
            p = plan_of(path)
            self.assertEqual((p.d["upgrade"]["start"], p.d["upgrade"]["max"]), (0, 255))
            self.assertEqual(set(recipe.buttons(p)[1].values()), {255}, path)
        self.refuse("막지 말고 뒤쪽 적을 더 세게", lambda d: d["upgrade"].update(max=20))
        self.refuse("upgrade.cap 에 까닭", lambda d: d["upgrade"].update(start=3), SNOW)
        p = plan_of(MINE, lambda d: d["upgrade"].update(max=20, start=2, cap="업글은 20까지만"))
        self.assertEqual((set(recipe.buttons(p)[1].values()), war.War(p, {}, 1).power), ({20}, {7: 2}))

    def test_cannot_be_played(self):
        self.refuse("같은 .* 입니다", lambda d: d["sites"][0].update(unit="Zerg Hive"))
        self.refuse("우리 유닛이라 적으로", lambda d: d["foes"]["dog"].update(unit="Terran Marine"))
        self.refuse("영영 안 열립니다", lambda d: d["rooms"][-1].update(lock=["hive"]))
        self.refuse("시작하자마자 잡을 적이 없습니다", lambda d: ([r.update(laid=[]) for r in d["rooms"]], d["sites"][0].pop("spawn")))
        self.refuse("보스는 다른 데서", lambda d: d["sites"][0]["spawn"][0]["foes"].update(queen=1))
        self.refuse("건물에서 뽑을 수 없습니다", lambda d: (d["units"]["marine"].update(unit="Jim Raynor (Vulture)")))
        self.refuse("원래 무적", lambda d: d["sites"][1].update(unit="Khaydarin Crystal Formation"))
        self.refuse("하늘을 못 때립니다", lambda d: (d["units"].update(blade={"unit": "Terran Firebat", "name": "화염병", "hp": 1, "hit": 1, "bonus": 1}), [d["units"].pop(k) for k in ("marine", "flame", "ghost", "ace")], d["foes"].pop("muta"), [w["foes"].pop("muta", 0) for s in d["sites"] for w in s.get("spawn", [])], [b.pop("muta", 0) for s in d["sites"] for b in s.get("burst", [])], d.update(heroes=[]),
                                               d["foes"]["dog"].update(unit="Zerg Mutalisk"), d["start"].update(give={"blade": 1}), d["recruit"]["train"].update(units=["blade"])))
        self.refuse("wipe 면 모든 건물", lambda d: d["end"].update(win="wipe"), SWARM)
        self.refuse("recruit.draw 가 있어야", lambda d: d["sites"][0]["reward"].update(tickets=1))
        self.refuse("심부름꾼이 서 있는 곳", lambda d: d["options"]["gift"]["at"].__setitem__(2, [16, 92]), SWARM)
        self.refuse("나올 수 있는 별 합계를 모두", lambda d: d["recruit"]["merge"]["sums"].pop("5"), SNOW)
        self.refuse("끝없이 다시 굴립니다", lambda d: d["recruit"]["merge"]["sums"].update({"8": {"legend1": 1, "legend2": 1}}), SNOW)
        self.refuse("같이 못 씁니다", lambda d: d["recruit"]["merge"].update(rules=[{"stars": 1, "count": 2, "give": {"walker": 1}}]), SNOW)
        self.refuse("섞이니 다른 유닛", lambda d: d["units"]["hero2"]["skill"].update(unit="Zerg Hydralisk"), SNOW)
        self.refuse("컴퓨터도 짓는 건물", lambda d: d["sites"][0].update(unit="Protoss Gateway"), STATION)
        self.refuse("컴퓨터 자리가 모자랍니다", lambda d: d["towns"].extend([dict(d["towns"][0], name=n) for n in "가나"]), STATION)
        self.refuse("지나가다 날아갑니다", lambda d: d["jump"].update(at=[64, 54]), SNOW)
        self.refuse("생산 구역.*좁아", lambda d: d["base"].update(r=[8, 4]))

    def test_power_reaches_every_building(self):
        """마당의 파일런은 그 사람의 건물을 모두 켠다. 켤 수 없는 모양이면 거절한다."""
        self.assertTrue(bw.lit((0, 0), [(6 * 32, 2 * 32)]) and bw.lit((0, 0), [(7 * 32, 32)]) and bw.lit((0, 0), [(2 * 32, 4 * 32)]))
        self.assertFalse(bw.lit((0, 0), [(7 * 32, 2 * 32)]) or bw.lit((0, 0), [(0, 5 * 32)]) or bw.lit((0, 0), [(8 * 32, 0)]) or bw.lit((0, 0), []))
        for r in ([22.5, 13], [24, 14], [40, 9], [14, 28]):
            with self.subTest(r=r):
                p = plan_of(SNOW, lambda d: d["base"].update(r=r))
                mid = {b: ((x + p.stats[b]["place_w"] / 2) * 32, (y + p.stats[b]["place_h"] / 2) * 32) for b, x, y in p.plot}
                self.assertEqual([b for b in mid if b in bw.POWERED and not bw.lit(mid[b], [mid[bw.PYLON]])], [])
        with unittest.mock.patch.object(bw, "lit", return_value=False), self.assertRaisesRegex(RecipeError, "파일런의 힘이 안 닿는"):
            plan_of(SNOW)

    def test_losing_line_matches(self):
        """임무 창의 패배 줄이 지는 조건과 다르면 거절한다."""
        def line(text):
            return lambda d: d["texts"].update(objectives="\\x03할 일\\x02: 부수기\n\\x07승리\\x02: 다 부수면 승리\n\\x06패배\\x02: " + text)
        for path in (SNOW, SWARM):
            self.refuse("패배 줄에 돈이 나오지만", line("모두 유닛도 ${ticket}도 뽑을 돈도 없으면 패배"), path)
            self.refuse("패배 줄에 .*이 없습니다", line("모두 유닛이 없으면 패배"), path)
            plan_of(path, line("모두 유닛도 ${ticket}도 없으면 패배"))
        for path in (MINE, STATION):
            self.refuse("패배 줄에 돈이 없습니다", line("모두 유닛이 없으면 패배"), path)
            plan_of(path, line("모두 유닛도 뽑을 돈도 없으면 패배"))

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
            d["texts"].update(victory="\\x07승리!", objectives="\\x03감염된 광산\\x02을 부수세요.\n\\x07승리\\x02: 정신체 부수기\n\\x06패배\\x02: 모두 마린도 뽑을 돈도 없으면 패배")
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
    helpers = [c for u in d["units"].values() for c in ((u.get("skill") or {}).get("chain") or [u.get("skill") or {}]) if c.get("name")]
    for one in [*helpers, *((d.get("jump") or {}).get("to", [])), *([d["build"]["worker"], *d["build"]["list"]] if d.get("build") else [])]:
        one["name"] = mark(one["name"])
    if levels:
        levels["usual"] = mark(levels["usual"])
    for r in d.get("raids", []):
        r["say"] = mark(r["say"])
    d["bend"] = {"same": "시험"}
    return d


def protoss(d):
    """마린 키우기를 프로토스로: 프로브가 파일런과 캐논을 짓고, 리버를 뽑고, 서 있는 유닛도 바꾼다."""
    d.update(players=4, few="시험")
    d["build"] = {"worker": {"unit": "Protoss Probe", "name": "프로브", "hp": 1600, "price": 500}, "floor": "Rocky Ground",
                  "list": [{"unit": "Protoss Pylon", "name": "파일런", "hp": 9000, "price": 1500}, {"unit": "Protoss Photon Cannon", "name": "포토 캐논", "hp": 9000, "shield": 3000, "price": 3000, "hit": 160},
                           {"unit": "Protoss Shield Battery", "name": "배터리", "hp": 6000, "price": 1500}]}
    d["staff"] = {"exchange": "Protoss Scout", "heal": "Mojo (Scout)"}
    units = d["units"]
    d["units"] = {"marine": {**units["marine"], "unit": "Protoss Dragoon", "name": "드라군"}, "flame": {**units["flame"], "unit": "Protoss Reaver", "name": "리버"}, "ace": {**units["ace"], "unit": "Fenix (Dragoon)"}}
    d["recruit"]["train"]["units"], d["heal"]["healer"] = ["marine", "flame"], None


def zerg(d):
    """드론이 해처리와 스포어를 짓고, 환전은 건물이 해 주고, 적은 캐리어와 다크 템플러다."""
    d.update(players=3, few="시험")
    d["build"] = {"worker": {"unit": "Zerg Drone", "name": "드론", "hp": 1200, "price": 500}, "floor": "Rocky Ground",
                  "list": [{"unit": u, "name": n, "hp": 9000, "price": 2000} for u, n in (("Zerg Hatchery", "해처리"), ("Zerg Creep Colony", "콜로니"), ("Zerg Spore Colony", "스포어"))]}
    d["staff"] = {"exchange": "Terran Command Center", "heal": "Zerg Queen"}
    next(s for s in d["sites"] if s["id"] == "mine3")["unit"] = "Zerg Spawning Pool"
    for k in ("Zerg Creep Colony", "Zerg Spore Colony"):
        d["names"]["clutter"].pop(k)
    d["foes"]["spit"]["unit"], d["foes"]["ultra"]["unit"] = "Protoss Carrier", "Protoss Dark Templar"


def cards(d):
    """심부름꾼, 뽑기권, 뽑아 주는 것, 합쳐 주는 것을 바꾼다."""
    d["staff"] = {"runner": "Protoss High Templar", "ticket": "Zerg Overlord", "draw": "Zerg Defiler", "merge": "Protoss Archon", "heal": "Terran Science Vessel"}


class Units(unittest.TestCase):
    """전에는 못 쓰던 유닛으로 바꾼 설계가 맵으로 나오고, 게임이 막는 것만 거절된다."""

    def read(self, change, path):
        """그 설계로 맵을 만들어 다시 읽는다. (설계, {주인: 놓인 유닛들}, 사람이 뽑을 수 있는 번호들, 트리거 글)"""
        d = design.load(path)
        change(d)
        d["bend"] = {"same": "시험"}
        p = planner.Plan(d)
        with tempfile.TemporaryDirectory() as temp:
            out = os.path.join(temp, "new.scx")
            recipe.build(p, out, gate=False)                 # 저장본을 다시 읽어 견주는 것까지 들어 있다
            scmap.Cli(out, install()).run("chk", out, out + ".chk")
            with open(out + ".chk", "rb") as f:
                table = {n: bytes(b) for n, b in recipe.read_sections(f.read())}
        put, body = {}, table["UNIT"]
        for i in range(0, len(body), 36):
            put.setdefault(body[i + 16] + 1, []).append(p.stats[int.from_bytes(body[i + 8:i + 10], "little")]["name"])
        return p, put, {p.stats[n]["name"] for n in range(228) if table["PUNI"][n]}, triggers.Script(p).text()

    def test_protoss(self):
        p, put, made, text = self.read(protoss, MINE)
        self.assertLessEqual({"Protoss Scout", "Mojo (Scout)"}, set(put[12]))
        self.assertEqual(made, {"Protoss Dragoon", "Protoss Reaver", "Protoss Scarab", "Protoss Probe", "Protoss Pylon", "Protoss Photon Cannon", "Protoss Shield Battery"})
        self.assertLessEqual({"Protoss Nexus", "Protoss Forge", "Protoss Gateway", "Protoss Robotics Support Bay", "Protoss Pylon"}, set(put[1]))      # 뽑고 짓는 데 있어야 하는 건물
        self.assertIn('Modify Unit Hanger Count("Current Player", "Protoss Reaver", 5, 0, "Anywhere")', text)
        self.assertTrue(p.ours["flame"]["ground"])
        g = Game(p, [1], kill=0).until(3)
        g.give(1, "Protoss Probe", 1, "base")
        self.assertEqual(g.cycle(2).count(1, "Protoss Probe", "arrive"), 1)

    def test_zerg(self):
        p, put, made, text = self.read(zerg, MINE)
        self.assertLessEqual({"Terran Command Center", "Zerg Queen"}, set(put[12]))
        self.assertLessEqual({"Zerg Drone", "Zerg Hatchery", "Zerg Creep Colony", "Zerg Spore Colony"}, made)
        self.assertLessEqual({"Zerg Hive", "Zerg Evolution Chamber"}, set(put[1]))
        self.assertIn('"Player 8"){\nConditions:\n\tAlways();\n\nActions:\n\tModify Unit Hanger Count("Current Player", "Protoss Carrier", 4', text)
        x0, y0, x1, y1 = p.places()["exchange"]
        self.assertGreaterEqual(((x1 - x0) // 32, (y1 - y0) // 32), (7, 6))      # 건물 앞에도 설 자리가 있다

    def test_cards(self):
        p, put, _made, text = self.read(cards, SWARM)
        self.assertLessEqual({"Zerg Defiler", "Protoss Archon", "Terran Science Vessel", "Terran Ghost"}, set(put[12]))
        self.assertTrue(all(put[s].count("Protoss High Templar") == 2 and "Terran Civilian" not in put[s] for s in p.seats))
        self.assertIn('Bring("Current Player", "Zerg Overlord", "draw", At least, 1)', text)
        self.assertNotIn("Terran Civilian", text)

    def test_only_what_cannot_work_is_refused(self):
        """게임이 막거나 그 일을 못 하는 것만, 고칠 것과 함께."""
        for why, change, path in (
                ("트리거로 만들 수 없습니다", lambda d: d["foes"]["dog"].update(unit="Arcturus Mengsk (Battlecruiser)"), MINE),
                ("놓으면 게임이 튕기거나", lambda d: d.update(staff={"exchange": "Goliath Turret"}), MINE),
                ("저 혼자 돌아다녀", lambda d: d.update(staff={"runner": "Rhynadon (Badlands Critter)"}), SWARM),
                ("못 움직입니다", lambda d: d.update(staff={"ticket": "Terran Bunker"}), SWARM),
                ("날아서 갇힌 구역을", lambda d: d.update(staff={"runner": "Zerg Overlord"}), SWARM),
                ("늘 숨어 있어", lambda d: d.update(staff={"heal": "Protoss Observer"}), MINE),
                ("foes.dog 에서도 씁니다", lambda d: d.update(staff={"heal": "Zerg Zergling"}), MINE),
                ("같은 Zerg Queen 입니다", lambda d: d.update(staff={"heal": "Zerg Queen", "exchange": "Zerg Queen"}), MINE),
                ("볼 수 있는 것이 없어", lambda d: (d["foes"]["ultra"].update(unit="Protoss Dark Templar"), d["build"]["list"].pop(1)), MINE),
                ("Protoss Pylon 도 적으세요", lambda d: (protoss(d), d["build"]["list"].pop(0)), MINE),
                ("Zerg Hatchery 도", lambda d: (zerg(d), d["build"]["list"].pop(0)), MINE),
                ("Zerg Creep Colony 도 적으세요", lambda d: (zerg(d), d["build"]["list"].pop(1)), MINE),
                ("가스 간헐천", lambda d: d["build"]["list"].append({"unit": "Terran Refinery", "name": "가스", "hp": 100, "price": 100}), MINE),
                ("건물을 짓는 유닛은 이 셋뿐", lambda d: d["build"]["worker"].update(unit="Terran Marine"), MINE)):
            with self.subTest(why=why), self.assertRaisesRegex(RecipeError, why):
                plan_of(path, change)
        plan_of(MINE, lambda d: (d["units"].update(scv={"unit": "Terran SCV", "name": "일꾼 부대", "hp": 900, "hit": 30, "bonus": 3, "price": 900}), d["recruit"]["train"]["units"].append("scv"), d.pop("build"), d["texts"].update(tips=[{"seconds": 9, "text": "싸우세요."}], objectives="\\x06패배\\x02: 모두 유닛도 뽑을 돈도 없으면 패배")))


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
            self.assertEqual(recipe.study_times(p, out), {0}, name)
            self.assertEqual(recipe.study_steps(p, out), {(0, 255)}, name)
            other = copy.deepcopy(p)
            next(iter(other.foes.values()))["hp"] += 1
            self.assertTrue(recipe.reread(other, out))
            other = copy.deepcopy(p)
            one, two = list(other.order)[:2]                   # 두 건물의 스위치를 바꿔 견준다
            other.order[one], other.order[two] = other.order[two], other.order[one]
            self.assertIn("스위치를 보는 번호", " ".join(recipe.reread(other, out)))

    def test_no_slot_is_left(self):
        """저장된 맵에서 여덟 자리가 모두 사람이나 컴퓨터다. 사람마다 시작 자리와 시작할 것이 있다."""
        for name, (p, out) in self.maps.items():
            chk = out + ".slot.chk"
            scmap.Cli(out, install()).run("chk", out, chk)
            with open(chk, "rb") as f:
                table = {n: bytes(b) for n, b in recipe.read_sections(f.read())}
            self.assertEqual(list(table["OWNR"][:8]), [6] * len(p.seats) + [5] * len(p.computers()), name)
            self.assertEqual(list(table["FORC"][:8]), [0] * len(p.seats) + [1] * len(p.computers()), name)
            start = {table["UNIT"][i + 16] + 1 for i in range(0, len(table["UNIT"]), 36) if int.from_bytes(table["UNIT"][i + 8:i + 10], "little") == 214}
            self.assertEqual(start, set(range(1, 9)), name)

    def test_nothing_useful_is_dark(self):
        """저장된 맵에서 파일런을 치우면 포지와 적 기지의 게이트웨이, 포토 캐논이 꺼졌다고 잡는다."""
        for name, want in (("snow-mountain", {166}), ("space-station", {160, 162})):
            p, out = self.maps[name]
            chk = out + ".dark.chk"
            scmap.Cli(out, install()).run("chk", out, chk)
            with open(chk, "rb") as f:
                body = next(bytes(b) for n, b in recipe.read_sections(f.read()) if n == "UNIT")
            self.assertEqual(recipe.dark(p, body), [], name)
            rows = [body[i:i + 36] for i in range(0, len(body), 36)]
            off = recipe.dark(p, b"".join(u for u in rows if int.from_bytes(u[8:10], "little") != bw.PYLON))
            self.assertLessEqual(want, {n for n, *_ in off}, name)

    def test_no_building_where_it_heals(self):
        """저장된 맵의 회복·환전 구역에는 터렛 하나 지을 자리도 없다. 그 밖에는 지을 수 있다."""
        import land
        p, out = self.maps["mine-town"]
        g = land.Ground(scmap.Cli(out, install()), p, set())
        self.assertEqual(g.room_to_build(), [])
        for at in (p.d["home"]["heal"], p.d["home"]["exchange"], *p.field["at"]):
            self.assertTrue(g.shut((int(at[0]), int(at[1]))), at)
        for room, most in (("home", 60), ("yard", 200)):
            self.assertGreater(sum(c in g.build for c in g.far if g.where[c] == room), most)
        with self.assertRaisesRegex(RecipeError, "지을 수 있는 바닥"):
            recipe.ground(plan_of(MINE, lambda d: d["build"].update(floor="Mud")), os.path.join(self.dir.name, "mud.scx"))

    def test_living_base_has_ore(self):
        """적 기지의 미네랄은 남은 양이 게임에 보이게 적힌다(자원 유효 비트 0x10)."""
        p, out = self.maps["space-station"]
        chk = out + ".ore.chk"
        scmap.Cli(out, install()).run("chk", out, chk)
        with open(chk, "rb") as f:
            body = next(bytes(b) for n, b in recipe.read_sections(f.read()) if n == "UNIT")
        ore = [body[i:i + 36] for i in range(0, len(body), 36) if int.from_bytes(body[i + 8:i + 10], "little") in (176, 177, 178, 188)]
        self.assertEqual(len(ore), p.towns[0]["minerals"] + 1)
        self.assertTrue(all(u[14] & 16 and int.from_bytes(u[20:24], "little") == 50000 for u in ore))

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
