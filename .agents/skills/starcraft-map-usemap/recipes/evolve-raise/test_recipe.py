#!/usr/bin/env python3
"""evolve-raise 레시피 검사. 원본 맵 없이 돈다.

    export SPLASH_CLI=... SC_INSTALL=...
    python3 test_recipe.py                    # 전부 (맵을 세 번 만든다. 5분쯤)
    python3 test_recipe.py Rules Designs     # 맵을 만들지 않는 빠른 것만
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import re
import tempfile
import unittest

import quality
import recipe
import scmap
import spec

ME = "Current Player"
STATS = recipe.unit_stats()
EXAMPLES = os.path.join(recipe.HERE, "examples")
NAMES = sorted(d for d in os.listdir(EXAMPLES) if os.path.exists(os.path.join(EXAMPLES, d, "design.json")))
EGGS = {recipe.SPLITTING}
BUILDINGS = {recipe.HIVE, "Protoss Pylon", *recipe.LAB_PLAN}


def load(name="swamp"):
    return recipe.load_json(os.path.join(EXAMPLES, name, "design.json"))


class World:
    """트리거 글을 그대로 읽어 돌리는 작은 해석기. 유닛은 (주인, 종류, 로케이션) 이고 스스로 싸우지 않는다."""

    def __init__(self, text, folk, humans):
        self.folk, self.humans = folk, [f"Player {i}" for i in range(1, humans + 1)]
        self.units, self.dead, self.ore, self.score = [], {}, {}, {}
        self.switch, self.clock, self.time, self.said, self.over, self.orders = set(), 0, 0.0, [], {}, []
        self.kills, self.inv, self.hp, self.roamed = {}, set(), [], set()
        self.trigs = []
        for block in re.findall(r"Trigger\((.*?)\)\{\nConditions:\n(.*?)\nActions:\n(.*?)\}", text, re.S):
            split = lambda t: [(m[1], self.args(m[2])) for m in re.finditer(r"\t([A-Z][\w ]*)\((.*)\);\n", t)]
            # 유닛을 세는 조건은 느리므로 맨 뒤에 묻는다
            ask, do = sorted(split(block[1]), key=lambda c: c[0] in ("Bring", "Command")), split(block[2])
            self.trigs.append([set(re.findall(r'"([^"]*)"', block[0])), ask, do, set(),
                               any(n == "Preserve Trigger" for n, _ in do)])

    @staticmethod
    def args(text):
        return [a[1:-1] if a.startswith('"') else int(a) if a.isdigit() else a
                for a in re.findall(r'"(?:[^"\\]|\\.)*"|[^,\s][^,]*', text)]

    @staticmethod
    def around(where):
        """굴과 태어나는 자리는 그 구역 안에 있다."""
        return [where, re.sub(r" (den|birth) \d+$", "", where)]

    def who(self, name, me):
        return [me] if name == ME else self.humans if name == self.folk else [name]

    def has(self, how, have, want):
        return {"At least": have >= want, "At most": have <= want, "Exactly": have == want}[how]

    def match(self, u, who, kind, where):
        return u[0] in who and (kind in ("Any unit", u[1]) or kind == "Men" and u[1] not in BUILDINGS) \
            and where in ("Anywhere", *u[2])

    def ask(self, name, a, me):
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return self.has(a[0], int(self.time), a[1])
        if name == "Countdown Timer":
            return self.has(a[0], int(self.clock), a[1])
        if name == "Switch":
            return (a[0] in self.switch) == (a[1] == "set")
        if name == "Deaths":
            return self.has(a[2], self.dead.get((*self.who(a[0], me), a[1]), 0), a[3])
        if name == "Kill":
            return self.has(a[2], self.kills.get((*self.who(a[0], me), a[1]), 0), a[3])
        if name == "Accumulate":
            return self.has(a[1], self.ore.get(me, 0), a[2])
        if name == "Score":
            return self.has(a[2], self.score.get((me, a[1]), 0), a[3])
        if name in ("Bring", "Command"):
            where = a[2] if name == "Bring" else "Anywhere"
            # 게임은 At least 와 Exactly 에서 다 만들어진 유닛만 세고, At most 에서만 알처럼 변하는 중인 것까지 센다
            seen = [u for u in self.units if a[-2] == "At most" or u[1] not in EGGS]
            return self.has(a[-2], sum(self.match(u, self.who(a[0], me), a[1], where) for u in seen), a[-1])
        raise AssertionError(name)

    def change(self, table, key, how, n):
        table[key] = {"Set To": n, "Add": table.get(key, 0) + n, "Subtract": max(0, table.get(key, 0) - n)}[how]

    def act(self, name, a, me):
        if name == "Set Deaths":
            self.change(self.dead, (*self.who(a[0], me), a[1]), a[2], a[3])
        elif name == "Set Resources":
            self.change(self.ore, me, a[1], a[2])
        elif name == "Set Score":
            self.change(self.score, (me, a[3]), a[1], a[2])
        elif name == "Create Unit":
            self.units += [[self.who(a[0], me)[0], a[1], self.around(a[3])] for _ in range(a[2])]
        elif name == "Remove Unit At Location":
            hit = [u for u in self.units if self.match(u, self.who(a[0], me), a[1], a[3])][:len(self.units) if a[2] == "All" else a[2]]
            self.units = [u for u in self.units if not any(u is h for h in hit)]
        elif name == "Move Location":
            for u in self.units:
                u[2] = [w for w in u[2] if w != a[3]]
            hit = next((u for u in self.units if self.match(u, self.who(a[0], me), a[1], a[2])), None)
            if hit:
                hit[2] = hit[2] + [a[3]]
        elif name == "Give Units to Player":
            for u in [u for u in self.units if self.match(u, self.who(a[0], me), a[2], a[4])]:
                u[0] = self.who(a[1], me)[0]
        elif name == "Move Unit":
            for u in [u for u in self.units if self.match(u, self.who(a[0], me), a[1], a[3])]:
                u[2] = self.around(a[4])
        elif name == "Run AI Script At Location":
            self.roamed.add(a[1])
        elif name == "Order":
            self.orders.append(tuple(a))
        elif name == "Modify Unit Hit Points":
            self.hp.append(tuple(a))
        elif name == "Set Switch":
            self.switch.add(a[0])
        elif name == "Set Countdown Timer":
            self.clock = a[1]
        elif name == "Set Invincibility":
            (self.inv.add if a[3] == "enable" else self.inv.discard)(a[1])
        elif name == "Display Text Message":
            self.said.append((me, a[1]))
        elif name in ("Victory", "Defeat"):
            self.over[me] = name
        elif name not in ("Center View", "Minimap Ping", "Set Alliance Status", "Set Mission Objectives", "Wait",
                          "Leaderboard Computer Players", "Leader Board Points", "Modify Unit Hanger Count"):
            raise AssertionError(name)

    def loop(self, times=1):
        for _ in range(times):
            for me in [*self.humans, "Player 7", "Player 8"]:
                for t in self.trigs:
                    if me not in t[0] or me in t[3]:
                        continue
                    if all(self.ask(n, a, me) for n, a in t[1]):
                        for n, a in t[2]:
                            if n != "Preserve Trigger":
                                self.act(n, a, me)
                        if not t[4]:
                            t[3].add(me)
            tick = 1 / recipe.LOOPS / scmap.GAME_TIME_UNIT
            self.time, self.clock = self.time + tick, max(0, self.clock - tick)

    def count(self, who, kind, where="Anywhere"):
        return sum(self.match(u, [who], kind, where) for u in self.units)

    def heard(self, who, text):
        return sum(w == who and text in t for w, t in self.said)

    def kill(self, killer, kind):
        """누가 한 마리를 잡았다. 게임이 저절로 적는 킬 점수와 킬 수를 흉내 낸다."""
        u = next(u for u in self.units if u[1] == kind and u[0] in ("Player 7", "Player 8"))
        self.units = [v for v in self.units if v is not u]
        self.dead[(u[0], kind)] = self.dead.get((u[0], kind), 0) + 1
        if killer:
            row = recipe.find_unit(STATS, kind)
            self.change(self.score, (killer, "Kills"), "Add", row["destroy_score"])
            self.change(self.kills, (killer, kind), "Add", 1)


def world(humans=1, design=None, extra=(), pick=True):
    design = design or load()
    recipe.check_design(design, STATS)
    slots = recipe.Slots()
    text = recipe.triggers(design, STATS, slots)
    text = scmap.TRIGGER_SEP.join([text, *recipe.extra_triggers(list(extra), design, STATS)])
    w = World(text, design["theme"]["forces"]["people"], humans)
    w.slots, w.design, w.lines = slots.names, design, design["lines"]
    w.unit = {k: recipe.body(STATS, f) for k, f in recipe.forms(design).items()}
    w.unit |= {"boss": recipe.body(STATS, design["boss"]), "plankton": recipe.body(STATS, design["plankton"])}
    w.units = [["Player 8", w.unit["boss"], ["island"]]]
    for i in range(1, design["seats"] + 1):
        w.units += [["Player 7", u, [f"lab {i}"]] for u, _, _, own in recipe.lab_units(design, STATS) if not own]
        if i <= humans:
            w.units.append([f"Player {i}", recipe.MESSENGER, []])
    w.loop(3)
    if pick:
        for i in range(1, humans + 1):
            go(w, i, recipe.MESSENGER, f"choose {(i - 1) % len(recipe.births(design)) + 1}")
        w.loop(2)
    return w


def go(w, i, kind, where):
    for u in w.units:
        if u[0] == f"Player {i}" and u[1] == kind:
            u[2] = [where]


def hurry(w):
    """야생이 나오는 간격을 기다리지 않는다. 시계가 다 찬 것으로 만들고 몇 번 돌린다."""
    for _ in range(max(max(r["count"]) for r in w.design["wild"])):
        for r in w.design["wild"]:
            w.dead[("Player 8", w.slots[recipe.wild_id(r) + " clock"])] = 9999
        w.loop(1)


def grow(w, i=1, line=1):
    """세포를 정한 만큼 갈라 그 갈래의 새끼로 만든다."""
    me = f"Player {i}"
    w.dead[(me, w.slots["line"])] = line
    for _ in range(w.design["cell"]["clones"]):
        next(u for u in w.units if u[0] == me and u[1] == recipe.CELL)[1] = recipe.SPLIT
        w.loop(1)
    w.loop(1)


class Rules(unittest.TestCase):
    """두 예시의 트리거를 해석기로 돌려 본다."""

    def each(self):
        for name in NAMES:
            with self.subTest(name):
                yield load(name)

    def test_choose_where_to_be_born(self):
        for d in self.each():
            for n in (1, d["seats"]):
                w = world(n, d, pick=False)
                self.assertEqual(w.count("Player 1", recipe.CELL), 0)
                for k, z in enumerate(recipe.births(d), 1):
                    v = copy.deepcopy(w)
                    go(v, 1, recipe.MESSENGER, f"choose {k}")
                    v.loop(3)
                    self.assertEqual(v.count("Player 1", recipe.CELL, z["id"]), 1)
                    self.assertEqual(v.ore["Player 1"], d["cell"]["start_food"])
                    self.assertEqual(v.count("Player 1", recipe.MESSENGER, "messenger 1"), 1)

    def test_no_choice_falls_to_the_first(self):
        w = world(2, pick=False)
        w.loop((recipe.CHOOSE_SECONDS + 3) * recipe.LOOPS)
        self.assertEqual([w.count(f"Player {i}", recipe.CELL) for i in (1, 2)], [1, 1])
        self.assertFalse(w.over)

    def test_food_goes_to_the_killer(self):
        for d in self.each():
            foods = {f["form"]: recipe.forms(d)[f["form"]]["food"] for f in d["wild"]} | {"plankton": d["plankton"]["food"]}
            for kind, food in foods.items():
                w = world(2, d)
                w.units.append(["Player 8", w.unit[kind], []])
                before = [w.ore[p] for p in w.humans]
                w.kill("Player 2", w.unit[kind])
                w.loop(2)
                self.assertEqual([w.ore[p] - b for p, b in zip(w.humans, before)], [0, food], kind)

    def test_two_kills_at_once(self):
        w = world(2)
        a, b = w.lines[0]["stages"][0]["id"], w.lines[1]["stages"][1]["id"]
        w.units += [["Player 8", w.unit[a], []], ["Player 8", w.unit[b], []]]
        before = [w.ore[p] for p in w.humans]
        w.kill("Player 1", w.unit[a]), w.kill("Player 2", w.unit[b])
        w.loop(2)
        known = recipe.forms(w.design)
        self.assertEqual([w.ore[p] - x for p, x in zip(w.humans, before)], [known[a]["food"], known[b]["food"]])

    def test_leftover_score_is_cleared(self):
        """섬의 경비를 잡은 점수로 동료의 먹이를 가로채지 않는다."""
        w = world(2)
        guard = recipe.body(STATS, w.design["boss"]["guards"])
        w.units.append(["Player 8", guard, []])
        w.kill("Player 1", guard)
        w.loop(recipe.BEAT + 2)
        before = [w.ore[p] for p in w.humans]
        w.units.append(["Player 8", w.unit["plankton"], []])
        w.kill("Player 2", w.unit["plankton"])
        w.loop(2)
        self.assertEqual([w.ore[p] - b for p, b in zip(w.humans, before)], [0, w.design["plankton"]["food"]])

    def test_morphing_is_not_dying(self):
        """하나뿐인 세포가 나뉘는 동안에도 살아 있는 것이다. 알이 깨지면 그때 진다."""
        for d in self.each():
            for humans in (1, 2):
                w = world(humans, d)
                me = next(u for u in w.units if u[:2] == ["Player 1", recipe.CELL])
                me[1] = recipe.SPLITTING
                w.loop(round((d["cell"]["clone_seconds"] + 10) * recipe.LOOPS))
                self.assertFalse(w.over)
                self.assertFalse(w.dead.get(("Player 1", w.slots["dead"]), 0))
                hatched = copy.deepcopy(w)
                next(u for u in hatched.units if u[:2] == ["Player 1", recipe.SPLITTING])[1] = recipe.SPLIT
                hatched.loop(2)
                self.assertEqual(hatched.count("Player 1", recipe.CELL), 2)
                w.units = [u for u in w.units if u[1] != recipe.SPLITTING]
                w.loop(10 * recipe.LOOPS)
                self.assertEqual(bool(w.over), humans == 1)
                self.assertEqual(w.dead[("Player 1", w.slots["dead"])], 1)

    def test_last_meal_decides_the_line(self):
        for d in self.each():
            for k, line in enumerate(d["lines"], 1):
                w, pup = world(1, d), line["stages"][0]["id"]
                w.units.append(["Player 8", w.unit[pup], []])
                w.kill("Player 1", w.unit[pup])
                w.loop(1)
                for _ in range(d["cell"]["clones"]):
                    self.assertEqual(w.count("Player 1", w.unit[pup]), 0)
                    next(u for u in w.units if u[:2] == ["Player 1", recipe.CELL])[1] = recipe.SPLIT
                    w.loop(1)
                w.loop(1)
                self.assertEqual((w.count("Player 1", w.unit[pup]), w.count("Player 1", recipe.CELL)), (1, 0))
                self.assertEqual(w.count("Player 1", "Protoss Stargate"), 1)
                shops = [b for b in set(recipe.FAMILIES.values()) if w.count("Player 1", b)]
                self.assertEqual(shops, [recipe.FAMILIES[recipe.family(STATS, line["stages"][0])]])

    def test_grown_ones_keep_their_line(self):
        w = world()
        grow(w)
        other = w.lines[1]["stages"][0]["id"]
        w.units.append(["Player 8", w.unit[other], []])
        w.kill("Player 1", w.unit[other])
        w.loop(2)
        w.units.append(["Player 1", recipe.BUTTONS["breed"][0], []])
        w.loop(1)
        self.assertEqual(w.count("Player 1", w.unit[w.lines[0]["stages"][0]["id"]]), 2)

    def test_every_button(self):
        for d in self.each():
            for k, line in enumerate(d["lines"], 1):
                w = world(1, d)
                grow(w, 1, k)
                ids, me = [s["id"] for s in line["stages"]], "Player 1"
                self.assertEqual(w.count(me, w.unit[ids[0]]), 1)
                w.ore[me] = 0
                for s, price in enumerate(d["prices"]["evolve"]):
                    w.units.append([me, recipe.BUTTONS["evolve"][s], []])
                    w.loop(1)
                    self.assertEqual((w.count(me, w.unit[ids[s]]), w.count(me, w.unit[ids[s + 1]])), (0, 1))
                    w.units.append([me, recipe.BUTTONS["evolve"][s], []])      # 진화할 것이 없으면 돌려준다
                    w.loop(1)
                    self.assertEqual((w.ore[me], w.count(me, recipe.BUTTONS["evolve"][s])), (price, 0))
                    w.ore[me] = 0
                if not line.get("fuse"):
                    continue
                button, hero = recipe.BUTTONS["fuse"][0], w.unit[line["fuse"]["id"]]
                w.units = [u for u in w.units if u[0] != me or u[1] in BUILDINGS]
                w.units += [[me, w.unit[ids[-1]], []], [me, button, []]]
                w.loop(1)
                self.assertEqual((w.ore[me], w.count(me, hero)), (d["prices"]["fuse"], 0))
                for i, n in zip(ids, line["fuse"]["needs"]):
                    w.units += [[me, w.unit[i], []] for _ in range(n)]
                w.units.append([me, button, []])
                w.loop(1)
                self.assertEqual((w.count(me, hero), w.count(me, button)), (1, 0))
                self.assertEqual(sum(w.count(me, w.unit[i]) for i in ids), 1)    # 처음에 넣어 둔 한 마리만 남는다

    def test_friend_revives(self):
        for d in self.each():
            ask = recipe.esc(recipe.fill(d["theme"]["dead_ask"], **recipe.text_values(d), seat=1))
            for grown in (False, True):
                w = world(2, d)
                if grown:
                    grow(w, 1, 2)
                w.units = [u for u in w.units if u[0] != "Player 1" or u[1] in (*BUILDINGS, recipe.MESSENGER)]
                w.loop(3 * recipe.LOOPS)
                self.assertEqual(w.heard("Player 2", ask), 1)
                self.assertFalse(w.over)
                price = d["prices"]["revive"]
                w.ore["Player 2"] = price - 1
                go(w, 2, recipe.MESSENGER, "revive 1")
                w.loop(3)
                body = w.unit[d["lines"][1]["stages"][0]["id"]] if grown else recipe.CELL
                self.assertEqual(w.count("Player 1", body), 0)
                w.ore["Player 2"] = price + 2
                w.loop(3)
                self.assertEqual((w.count("Player 1", body), w.ore["Player 2"]), (1, 2))
                self.assertEqual(w.count("Player 2", recipe.MESSENGER, "messenger 2"), 1)

    def test_endings(self):
        for d in self.each():
            w = world(2, d)
            v = copy.deepcopy(w)
            v.kill("Player 2", v.unit["boss"])
            v.loop(recipe.ENDING + 5)
            self.assertEqual(v.over, {"Player 1": "Victory", "Player 2": "Victory"})
            w.time = 60
            w.units = [u for u in w.units if u[1] != recipe.CELL]
            w.loop(recipe.ENDING + 3 * recipe.LOOPS)
            self.assertEqual(w.over, {"Player 1": "Defeat", "Player 2": "Defeat"})

    def test_wild_comes_and_yields(self):
        for d in self.each():
            for n in (1, d["seats"]):
                w = world(n, d)
                w.loop(60 * recipe.LOOPS)
                self.assertEqual(w.count("Player 8", w.unit["plankton"]), d["plankton"]["count"][n - 1])
                now = lambda: {recipe.wild_id(r): w.count("Player 8", w.unit[r["form"]], r["zone"]) for r in d["wild"]}
                want = lambda *on: {recipe.wild_id(r): r["count"][n - 1] if r.get("from", "start") == "start" or
                                    next(iter(r["from"])) in on else 0 for r in d["wild"]}
                self.assertEqual(now(), want())
                self.assertEqual(w.roamed, {z["id"] for z in d["zones"]})
                for s in range(1, recipe.stage_count(d) + 1):
                    w.dead[("Player 8", w.slots[f"stage {s}"])] = 1
                hurry(w)
                w.loop(8 * recipe.LOOPS)
                self.assertEqual(now(), want("stage"))
                w.time = 9999
                hurry(w)
                w.loop(8 * recipe.LOOPS)
                self.assertEqual(now(), want("stage", "seconds"))
            row = next(r for r in d["wild"] if r.get("yields"))
            w = world(1, d)
            w.units = [u for u in w.units if u[0] != "Player 8"] + [["Player 1", w.unit[row["form"]], []]]
            w.loop(60 * recipe.LOOPS)
            self.assertEqual(w.count("Player 8", w.unit[row["form"]]), 0)

    def test_blocked_den_uses_the_other(self):
        w = world()
        row = w.design["wild"][0]
        w.units = [u for u in w.units if u[1] != w.unit[row["form"]]]
        go(w, 1, recipe.CELL, f"{row['zone']} den 1")
        w.loop(30 * recipe.LOOPS)
        self.assertEqual(w.count("Player 8", w.unit[row["form"]], f"{row['zone']} den 1"), 0)
        self.assertGreater(w.count("Player 8", w.unit[row["form"]], f"{row['zone']} den 2"), 0)

    def test_gate_and_spring(self):
        w = world()
        go(w, 1, recipe.CELL, "gate in")
        w.loop(1)
        self.assertEqual(w.count("Player 1", recipe.CELL, "island"), 1)
        go(w, 1, recipe.CELL, "gate out")
        w.loop(recipe.BEAT)
        self.assertEqual(w.count("Player 1", recipe.CELL, "gate back"), 1)
        self.assertTrue(any(h[-1] == "spring" for h in w.hp))

    def test_more_on_top(self):
        """갈래를 한 줄 더하고 잔치 트리거를 얹어도 원래 규칙은 그대로다."""
        d = recipe.merge(load(), recipe.load_json(f"{EXAMPLES}/more/otter.json"))
        w = world(2, d, extra=[f"{EXAMPLES}/more/feast.txt"])
        grow(w, 1, 5)
        self.assertEqual(w.count("Player 1", w.unit["snail"]), 1)
        self.assertEqual(w.count("Player 8", w.unit["plankton"], "feast"), 0)
        w.time = 501
        w.loop(3)
        self.assertEqual(w.count("Player 8", w.unit["plankton"], "feast"), 12)
        self.assertEqual(w.heard("Player 2", "북쪽 샘에"), 1)
        grow(w, 2, 1)
        self.assertEqual(w.count("Player 2", w.unit["weasel"]), 1)

    def test_notes_name_the_right_slots(self):
        with open(os.path.join(recipe.HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        for d in self.each():
            slots = recipe.Slots()
            recipe.triggers(d, STATS, slots)
            for name in ("state", "grown", "line"):
                self.assertIn(f"`{name}`", notes)
            self.assertLessEqual(len(slots.names), len(recipe.SLOTS) - 3)     # 얹을 자리를 남긴다
            used = {recipe.body(STATS, f) for f in [*recipe.forms(d).values(), d["boss"], d["plankton"]]}
            self.assertFalse(used & set(recipe.SLOTS))

    def test_josa(self):
        self.assertEqual(recipe.fill("{a|이} {b|이} {a|을} {b|로} {c|로}", a="늑대", b="왕", c="알"), "늑대가 왕이 늑대를 왕으로 알로")


class Designs(unittest.TestCase):
    """기준에 못 미치는 설계는 까닭을 알려 주고 거절한다."""

    def refuse(self, words, change=None, land=None, play=False, units=()):
        d = recipe.apply_units(load(), list(units))
        if change:
            change(d)
        spec.check_format(d)
        ground = recipe.load_land(d, os.path.join(EXAMPLES, "swamp"))
        if land:
            old = ground.land
            ground.land = lambda x, y: land(x, y, old)
        with self.assertRaises(ValueError) as c:
            quality.inspect(d, "", STATS, play, ground)
        self.assertRegex(str(c.exception), words)
        return str(c.exception)

    def test_format(self):
        """빠진 칸, 모르는 칸, 틀린 종류를 한 번에 알려 준다."""
        d = load()
        d["wild"][0]["hp"] = 99
        d["cell"]["clones"] = "5"
        del d["lines"][0]["stages"][1]["damage"]
        with self.assertRaises(spec.Faults) as c:
            spec.check_format(d)
        for words in ("wild[0].hp: 야생에는 능력치를 따로", "cell.clones: 1~50", "lines[0].stages[1].damage: 빠졌습니다"):
            self.assertIn(words, str(c.exception))

    def test_notes_have_the_format(self):
        with open(os.path.join(recipe.HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        self.assertIn(spec.table(), notes, "python3 spec.py 로 표를 다시 뽑아 NOTES.md 에 넣으세요")
        for void, rims, build, walk in recipe.terrain.FLOORS.values():
            for name in (void, *rims, *build, *walk):
                self.assertIn(name, notes)

    def test_every_fault_at_once(self):
        """규칙, 유닛, 글, 지형이 함께 틀려도 하나가 다른 것을 가리지 않는다."""
        def broken(d):
            d["prices"]["breed"], d["theme"]["win"], d["spring"] = 90, "", [50, 45]
            d["boss"]["unit"] = "Zerg Ultralisk"
        text = self.refuse("고칠 것이", broken)
        for words in ("[규칙]", "[유닛]", "[글]", "[지형]", "prices:", "boss.unit", "theme.win", "spring:"):
            self.assertIn(words, text)

    def test_one_body_for_one_unit(self):
        """유닛 능력치는 종류마다, 피해는 무기마다 맵에 하나뿐이다."""
        self.refuse(r"boss\.unit.*이미 씁니다.*hp 260/11000", lambda d: d["boss"].update(unit="Zerg Ultralisk"))
        self.refuse(r"boss\.guards.*이미 씁니다", lambda d: d["boss"]["guards"].update(unit="Zerg Zergling"))
        self.refuse("같은 무기", lambda d: (d["boss"].update(unit="Tassadar (Templar)"),
                                       d["boss"]["guards"].update(unit="Aldaris (Templar)")))
        self.refuse("게임 기본 피해", lambda d: d["plankton"].update(unit="Hunter Killer (Hydralisk)"))
        self.refuse("죽음 수에 값을", lambda d: d["boss"]["guards"].update(unit="Protoss Photon Cannon"))

    def test_uneven_pace(self):
        self.refuse(r"prices\.evolve\[1\].*걸립니다", lambda d: (d["prices"].update(evolve=[22, 400], fuse=401),
                                                          d["boss"].update(hp=6000)), play=True)

    def test_nothing_without_a_design(self):
        self.assertEqual(recipe.main(["x.scx"]), 2)
        self.assertFalse(os.path.exists("x.scx"))

    def test_examples_pass(self):
        for name in NAMES:
            d, where = load(name), os.path.join(EXAMPLES, name)
            recipe.check_design(d, STATS)
            land = recipe.load_land(d, where)
            quality.check_ground(d, land)
            quality.check_play(d, land, STATS)

    def test_rules_of_the_original_are_kept(self):
        self.refuse("갈래가 3개", lambda d: d["lines"].pop())
        self.refuse("태어날 곳", lambda d: [z.pop("births") for z in d["zones"][1:]])
        self.refuse("복제는 3번", lambda d: d["cell"].update(clones=1))
        self.refuse("나중에 나오는", lambda d: d.update(wild=[r for r in d["wild"] if "from" not in r]))
        self.refuse("고를 수 없는 갈래", lambda d: d.update(wild=[r for r in d["wild"] if r["form"] != "stinger"]))
        self.refuse("갈래에 없는 동물", lambda d: d["wild"][0].update(form="wolf"))
        self.refuse("단계 수", lambda d: d["lines"][0]["stages"].pop())
        self.refuse("값은 복제", lambda d: d["prices"].update(breed=99))

    def test_bad_ground(self):
        self.refuse("끊겼습니다", land=lambda x, y, old: old(x, y) and not 34 < y < 38)
        self.refuse("끊긴 땅이어야", land=lambda x, y, old: old(x, y) or (60 < y < 66 and x < 102))
        self.refuse("벌판|끊긴 땅", land=lambda x, y, old: True)
        self.refuse("곧습니다", land=lambda x, y, old: old(x, y) and not (x < 100 and y > 121))
        self.refuse("설 수 없는 자리", lambda d: d.update(spring=[50, 45]))
        self.refuse("첫 먹이 자리", lambda d: d["plankton"].update(spots=d["plankton"]["spots"][:8]))

    def test_bad_balance(self):
        def easy(d):
            d["boss"].update(armor=0, hp=900)
        self.refuse("이깁니다|너무 쉽|분입니다", easy, play=True)
        self.refuse("깨기 어렵습니다", lambda d: d["boss"].update(armor=250, hp=60000), play=True)

        def soft(d):
            d["wild"] = [{**r, "count": [1] * 4} if not r.get("yields") else r for r in d["wild"]]
            for f in recipe.forms(d).values():
                f["damage"] = max(1, f["damage"] // 3) if f["stage"] == 1 else f["damage"]
            d["boss"].update(armor=36, damage=20, hp=30000)
        self.refuse("너무 쉽|이깁니다", soft, play=True)
        self.refuse("나보다 센 동물이 없", lambda d: d.update(
            wild=[r for r in d["wild"] if r.get("yields") or "from" in r]))

    def test_bad_units(self):
        for pair, why in (("weasel=Zerg Mutalisk", "지상만"), ("weasel=Zerg Ultralisk", "이미"),
                          ("mantis=Protoss Dark Templar", "때리지 못"), ("rhino=Zerg Hatchery", "움직이지"),
                          ("boss=Warbringer (Reaver)", "스캐럽"), ("weasel=Terran Ghost", "업그레이드가 다릅"),
                          ("weasel=Zerg Drone", "업그레이드를 둘 다"), ("boss=Protoss Scout", "다른 일에")):
            self.refuse(why, units=[pair])

    def test_bad_words(self):
        self.refuse("theme.win: 빈 글", lambda d: d["theme"].update(win=""))
        self.refuse("모르는 칸", lambda d: d["theme"].update(win="{bosss|을} 잡았습니다"))
        self.refuse("너무 깁니다", lambda d: d["theme"].update(win="가" * 300))
        self.refuse("괄호", lambda d: d["theme"].update(win="왕을(를) 잡았습니다"))


def marked(value, tag="◆"):
    if isinstance(value, str):
        return re.sub(r"\{[^}]*\}|[가-힣]+", lambda m: m[0] if m[0][0] == "{" else tag + tag.join(m[0]), value)
    if isinstance(value, dict):
        return {k: marked(v) for k, v in value.items()}
    return [marked(v) for v in value]


class Maps(unittest.TestCase):
    """맵을 실제로 만들어 본다. 모의는 Designs 가 하므로 여기서는 건너뛴다."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def make(self, design, name="swamp", **kw):
        path = os.path.join(self.dir.name, "m.scx")
        recipe.build(path, design, os.path.join(EXAMPLES, name), STATS, play=False, **kw)
        return scmap.Cli(path)

    def test_every_word_comes_from_the_design(self):
        for name in NAMES:
            design = load(name)
            quality_limit, recipe.TEXT_LIMIT = recipe.TEXT_LIMIT, 10 ** 6
            try:
                cli = self.make({**design, "theme": marked(design["theme"])}, name)
            finally:
                recipe.TEXT_LIMIT = quality_limit
            text = cli.run("string", "list", cli.path) + cli.trigger_text()
            body = "\n".join(line for line in text.splitlines() if not re.match(r"\s*문자열 \d+개", line))
            loose = {m[0] for m in re.finditer(r"(?<!◆)[가-힣]", body)}
            # 받침에 맞춰 붙는 조사는 코드가 고르므로 표시가 없다
            self.assertLessEqual(loose, set("이가을를은는과와으로"))
            self.assertTrue(cli.roundtrip())

    def test_swapped_and_added(self):
        d = recipe.merge(load(), recipe.load_json(f"{EXAMPLES}/more/otter.json"))
        d = recipe.apply_units(d, ["crayfish=Fenix (Zealot)", "plankton=Rhynadon (Badlands)"])
        recipe.check_design(d, STATS)
        cli = self.make(d, more_triggers=[f"{EXAMPLES}/more/feast.txt"], more_objects=[f"{EXAMPLES}/more/feast.json"])
        text = cli.trigger_text()
        for word in ('"feast"', "Fenix (Zealot)", "Samir Duran", "Rhynadon"):
            self.assertIn(word, text)
        self.assertNotIn("Protoss Dragoon", text)
        self.assertTrue(cli.roundtrip())
        # 저장한 맵의 수치가 설계와 다르면 알아챈다
        self.assertGreater(recipe.check_saved(cli, d, STATS), 100)
        cli.edit("unitdef", "set", cli.path, str(STATS["Fenix (Zealot)"]["id"]), "--hp", "999")
        with self.assertRaisesRegex(ValueError, r"lines\[1\]\.stages\[1\]\.hp: 설계는"):
            recipe.check_saved(cli, d, STATS)
        cli.edit("unitdef", "set", cli.path, str(STATS[recipe.MESSENGER]["id"]), "--default", "on")
        with self.assertRaisesRegex(ValueError, "15번 유닛의 이름이 게임에 안 나옴"):
            recipe.check_saved(cli, d, STATS)

    def test_look_at_a_refused_design(self):
        """거절된 설계도 지형은 볼 수 있다. 진짜 맵은 안 나온다."""
        path, out = os.path.join(self.dir.name, "d.json"), os.path.join(self.dir.name, "m.scx")
        d = load()
        d["terrain"], d["boss"]["unit"] = os.path.join(EXAMPLES, "swamp", "land.py"), "Zerg Ultralisk"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f)
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(recipe.main(["--design", path, out, "--look", out]), 1)
        self.assertFalse(os.path.exists(out))
        cli = scmap.Cli(out[:-4] + ".DO-NOT-USE.scx")
        self.assertIn("DO-NOT-USE", said.getvalue())
        self.assertGreater(len(cli.units()), 50)
        self.assertNotIn("Set Deaths", cli.trigger_text())


if __name__ == "__main__":
    unittest.main()
