#!/usr/bin/env python3
"""evolve-raise 레시피 검사. 원본 맵 없이 돈다.

    export SPLASH_CLI=... SC_INSTALL=...
    python3 test_recipe.py                    # 전부. 나눠서 함께 돌려도 된다: Rules / Designs / Maps
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import math
import os
import re
import tempfile
import unittest

import checks
import moves
import quality
import recipe
import rules
import scmap
import simulate
import spec

ME = "Current Player"
STATS = recipe.unit_stats()
EXAMPLES = os.path.join(recipe.HERE, "examples")
NAMES = sorted(d for d in os.listdir(EXAMPLES) if os.path.exists(os.path.join(EXAMPLES, d, "design.json")))
EGGS = {recipe.SPLITTING}
BUILDINGS = {recipe.HIVE, "Protoss Pylon", *recipe.LAB_PLAN}
KEEP = (*BUILDINGS, recipe.MESSENGER)


def load(name="swamp"):
    d = recipe.load_json(os.path.join(EXAMPLES, name, "design.json"))
    d.setdefault("seats", spec.SEATS)
    return d


def moving(change=None):
    """선택 항목 eud_forms 를 켠 화산 설계."""
    d = recipe.merge(load("volcano"), recipe.load_json(f"{EXAMPLES}/more/volcano_moves.json"))
    if change:
        change({r["id"]: r for r in d["options"]["eud_forms"]["forms"]}, d)
    return d


def scouts():
    """빙하의 나는 갈래를 스카웃 셋으로 바꾼 설계. 버튼으로 쓰던 유닛이다."""
    return recipe.apply_units(load("glacier"), ["owlet=Protoss Scout", "owl=Mojo (Scout)", "snowowl=Artanis (Scout)"])


def seats_of(humans):
    return list(humans) if isinstance(humans, (list, tuple)) else list(range(1, humans + 1))


class World:
    """트리거 글을 그대로 읽어 돌리는 작은 해석기. 유닛은 (주인, 종류, 로케이션) 이고 스스로 싸우지 않는다.

    humans 는 사람 수이거나 사람이 앉은 자리 번호의 목록이다. 빈자리, 나간 사람, P9~P12 의 죽음 수는 게임처럼 못 바꾼다
    (OpenBW 의 trigger_players_pred, player_slot_active). 읽으면 0 이거나 나가기 전 값이다."""

    def __init__(self, text, folk, humans):
        self.folk, self.humans = folk, [f"Player {i}" for i in seats_of(humans)]
        self.ignored = []                      # 게임이 무시한 Set Deaths 와 Create Unit
        self.units, self.dead, self.ore, self.score = [], {}, {}, {}
        self.switch, self.clock, self.time, self.said, self.over, self.orders = set(), 0, 0.0, [], {}, []
        self.kills, self.inv, self.hp, self.roamed = {}, set(), [], set()
        self.memory, self.born = [], []        # EUD 로 적은 것 (EPD, 값, 마스크) 와, 유닛이 생길 때까지 적힌 수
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
        return [me] if name == ME else self.humans if name == self.folk else \
            [p for p in (*self.humans, "Player 8") if p != me] if name == "Foes" else [name]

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
            return self.has(a[2], sum(self.dead.get((p, a[1]), 0) for p in self.who(a[0], me)), a[3])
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

    def there(self, who):
        """게임이 살아 있는 자리로 치는가."""
        return who in (*self.humans, "Player 8")

    def leave(self, i, units=True):
        """i 번 사람이 나간다. 트리거가 멈추고 값은 그대로 굳는다. units 가 참이면 유닛도 사라진다."""
        me = f"Player {i}"
        self.humans = [p for p in self.humans if p != me]
        if units:
            self.units = [u for u in self.units if u[0] != me]

    def act(self, name, a, me):
        if name in ("Set Deaths", "Create Unit") and not all(map(self.there, self.who(a[0], me))):
            self.ignored.append((me, name, *a))
        elif name == "Set Deaths":
            for p in self.who(a[0], me):
                self.change(self.dead, (p, a[1]), a[2], a[3])
        elif name == "Set Resources":
            self.change(self.ore, me, a[1], a[2])
        elif name == "Set Score":
            self.change(self.score, (me, a[3]), a[1], a[2])
        elif name == "Set Memory Masked":
            self.memory.append((a[0], a[2], a[3]))
        elif name == "Create Unit":
            self.born.append((a[1], len(self.memory)))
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
                          "Leaderboard Computer Players", "Leader Board Points", "Leader Board Resources", "Modify Unit Hanger Count", "Run AI Script"):
            raise AssertionError(name)

    def loop(self, times=1):
        for _ in range(times):
            for me in [*self.humans, "Player 8"]:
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

    def at(self, who, name, value=None):
        """이름으로 부르는 칸의 값. value 를 주면 적는다."""
        key = (f"Player {who}" if isinstance(who, int) else who, self.slots.at("Player 8" if who == 8 else "Player 1", name))
        if value is not None:
            self.dead[key] = value
        return self.dead.get(key, 0)

    def count(self, who, kind, where="Anywhere"):
        return sum(self.match(u, [who], kind, where) for u in self.units)

    def heard(self, who, text):
        return sum(w == who and text in t for w, t in self.said)

    def kill(self, killer, kind):
        """누가 한 마리를 잡았다. 게임이 저절로 적는 킬 점수와 킬 수를 흉내 낸다."""
        u = next(u for u in self.units if u[1] == kind and u[0] != killer)
        self.units = [v for v in self.units if v is not u]
        self.dead[(u[0], kind)] = self.dead.get((u[0], kind), 0) + 1
        if killer:
            row = recipe.find_unit(STATS, kind)
            self.change(self.score, (killer, "Kills"), "Add", row["destroy_score"])
            self.change(self.kills, (killer, kind), "Add", 1)


def world(humans=1, design=None, extra=(), pick=True):
    design = design or load()
    checks.check_design(design, STATS)
    slots = recipe.Slots()
    text = rules.triggers(design, STATS, slots)
    text = scmap.TRIGGER_SEP.join([text, *recipe.extra_triggers(list(extra), design, STATS)])
    w = World(text, design["theme"]["forces"]["people"], humans)
    w.slots, w.design, w.lines = slots, design, design["lines"]
    w.unit = {form["id"]: recipe.body(STATS, form) for _path, form in recipe.roles(design)}
    w.cell = w.unit["cell"]
    w.units = [["Player 8", w.unit[b["id"]], ["island"]] for b in design.get("bosses", [])]
    for i in range(1, design["seats"] + 1):
        w.units += [["Player 8", u, [f"lab {i}"]] for u, _, _, own in recipe.lab_units(design, STATS) if not own]
        if i in seats_of(humans):
            w.units.append([f"Player {i}", recipe.MESSENGER, []])
    w.loop(3)
    if pick and len(recipe.births(design)) > 1:
        for i in seats_of(humans):
            go(w, i, recipe.MESSENGER, f"choose {(i - 1) % len(recipe.births(design)) + 1}")
        w.loop(10)
    return w


def go(w, i, kind, where):
    for u in w.units:
        if u[0] == f"Player {i}" and u[1] == kind:
            u[2] = [where]


def hurry(w):
    """야생이 나오는 간격을 기다리지 않는다. 시계가 다 찬 것으로 만들고 몇 번 돌린다."""
    for _ in range(max(recipe.row_count(w.design, r, 7) for r in w.design["wild"])):
        for r in w.design["wild"]:
            w.at(8, recipe.wild_id(r) + " clock", 9999)
        w.loop(1)


def grow(w, i=1, line=1):
    """정한 만큼 늘려 그 갈래의 새끼로 만든다."""
    me, c = f"Player {i}", w.design["cell"]
    w.at(i, "line", line)
    if c["clone_how"] == "morph":
        for _ in range(c["clones"]):
            u = next(u for u in w.units if u[0] == me and u[1] == w.cell)
            u[1] = recipe.SPLIT
            w.loop(1)
    else:
        w.ore[me] = c["clones"] * c["clone_food"]
        for _ in range(c["clones"]):
            if c["clone_how"] == "beacon":
                go(w, i, w.cell, "grow clone")
            w.at(i, "wait", 0)
            w.loop(1)
    w.at(i, "line", line)
    w.loop(1)
    w.at(i, "wait", 0)


def only(w, i, *units):
    """i 번 사람의 동물을 이것만 남긴다."""
    me = f"Player {i}"
    w.units = [u for u in w.units if u[0] != me or u[1] in KEEP] + [[me, u, []] for u in units]
    if not units:                              # 새끼 칠 먹이가 남아 있으면 전멸이 아니다
        w.ore[me] = 0


def versus(d, goal):
    """서로 적인 판으로 바꾼다."""
    d = copy.deepcopy(d)
    d["sides"], d["goal"] = "versus", goal
    d["backstage"].pop("revives", None)
    d["revive"] = {"lives": 1, "where": "home"}
    for key in ("dead", "dead_ask"):
        d["theme"].pop(key, None)
    d["theme"].pop("gift", None)
    d["theme"]["revived"], d["theme"]["beaten"] = "다시", "졌습니다"
    if goal["kind"] == "food":
        d["theme"]["half"] = "절반"
    return d


class Rules(unittest.TestCase):
    """규칙을 트리거 해석기로 돌려 본다. 게임이 아니라서 유닛의 이동과 싸움은 손으로 옮긴다."""

    def each(self, *names):
        for name in names or NAMES:
            with self.subTest(design=name):
                yield load(name)

    def test_choosing_home(self):
        """모두 고를 때까지 기다렸다가 함께 태어난다(원본). choose_seconds 를 적은 설계만 안 고르면 첫 곳으로 간다."""
        for d in self.each("swamp", "volcano", "glacier"):
            homes = recipe.births(d)
            for k, z in enumerate(homes, 1):
                w = world([1, 3], d, pick=False)
                go(w, 1, recipe.MESSENGER, f"choose {k}")
                w.loop(15)
                self.assertEqual(w.count("Player 1", w.cell), 0)
                go(w, 3, recipe.MESSENGER, "choose 1")
                w.loop(6)
                self.assertEqual((w.count("Player 1", w.cell, f"{z['id']} birth 1"), w.at(1, "line"), w.ore["Player 1"]), (1, z["line"], d["cell"]["start_food"]))
                self.assertEqual((w.count("Player 3", w.cell), w.count("Player 1", recipe.MESSENGER, "messenger 1")), (1, 1))
            w = world(1, d, pick=False)
            w.time = scmap.game_ticks(d.get("choose_seconds", 600)) + 1
            w.loop(15)
            self.assertEqual(w.count("Player 1", w.cell), int("choose_seconds" in d))
            w = world([1, 3], d, pick=False)     # 고르지 않고 나간 사람은 기다리지 않는다
            go(w, 1, recipe.MESSENGER, "choose 1")
            w.leave(3)
            w.loop(15)
            self.assertEqual(w.count("Player 1", w.cell), 1)

    def test_one_home_starts_at_once(self):
        d = load("station")
        d["cell"]["start_food"] = 0
        w = world([2, 4], d)
        self.assertEqual([w.count(f"Player {i}", w.cell) for i in (1, 2, 3, 4)], [0, 1, 0, 1])

    def test_food_goes_to_the_hunter(self):
        for d in self.each():
            w = world(2, d)
            for f in [*d["prey"], *recipe.creatures(d).values()]:
                if not any(r["form"] == f["id"] for r in d["wild"]) and f not in d["prey"]:
                    continue
                w.units.append(["Player 8", w.unit[f["id"]], []])
                before, all_ = [w.ore[p] for p in w.humans], w.at(8, "eaten")
                w.at(1, "wait", 99), w.at(2, "wait", 99)
                w.kill("Player 2", w.unit[f["id"]])
                w.loop(1)
                self.assertEqual([w.ore[p] - b for p, b in zip(w.humans, before)], [0, f["food"]], f["id"])
                self.assertEqual(w.at(8, "eaten") - all_, f["food"])

    def test_same_moment(self):
        w = world(2)
        d, a, b = w.design, w.design["lines"][0]["stages"][0], w.design["lines"][1]["stages"][0]
        w.units += [["Player 8", w.unit[a["id"]], []], ["Player 8", w.unit[b["id"]], []]]
        before = [w.ore[p] for p in w.humans]
        w.kill("Player 1", w.unit[a["id"]])
        w.kill("Player 2", w.unit[b["id"]])
        w.loop(1)
        self.assertEqual([w.ore[p] - x for p, x in zip(w.humans, before)], [a["food"], b["food"]])
        self.assertEqual((w.at(1, "line"), w.at(2, "line")), (1, 2))

    def test_last_meal_picks_the_line(self):
        """갈래의 새끼만 갈래를 바꾼다. 다 자란 것, 작은 먹이, beasts 는 안 바꾼다(원본)."""
        d = load("station")
        w = world(1, d)
        for f, line in (("shell", 2), ("roller", 3), ("bug", 3), ("failure", 3), ("tusk", 3), ("quill", 1)):
            w.units.append(["Player 8", w.unit[f], []])
            w.kill("Player 1", w.unit[f])
            w.loop(1)
            self.assertEqual(w.at(1, "line"), line, f)

    def test_first_growth(self):
        for d in self.each():
            for k, line in enumerate(d["lines"], 1):
                w, pup = world(1, d), line["stages"][0]["id"]
                grow(w, 1, k)
                self.assertEqual((w.count("Player 1", w.unit[pup]), w.count("Player 1", w.cell), w.at(8, "stage 1")), (1, 0, 1), pup)
                gifts = {u[1] for u in w.units if u[0] == "Player 1" and u[1] in BUILDINGS}
                want = {u for u, *_ in recipe.lab_units(d, STATS)}
                self.assertEqual("Protoss Stargate" in gifts, d["grow"]["how"] == "button")
                self.assertTrue(gifts <= want)
                if d.get("upgrades"):
                    self.assertIn(recipe.FAMILIES[recipe.family(STATS, line["stages"][0])], gifts)

    def test_cloning_ways(self):
        """저절로 늘기는 먹이와 쉬는 시간을 지키고, 정한 횟수에서 멈춘다. 발판은 올라가야만 된다."""
        d = load("station")
        d["cell"]["start_food"] = 0
        w = world(1, d)
        c, me = d["cell"], "Player 1"
        w.ore[me] = c["clone_food"] - 1
        w.loop(5)
        self.assertEqual(w.count(me, w.cell), 1)
        w.ore[me] = 3 * c["clone_food"]
        w.loop(2)
        self.assertEqual((w.count(me, w.cell), w.ore[me]), (2, 2 * c["clone_food"]))
        w.loop(round(c["clone_seconds"] * recipe.LOOPS))
        self.assertEqual(w.count(me, w.cell), 3)
        w = world(1, load("glacier"))
        w.ore[me] = 50
        w.loop(5)
        self.assertEqual(w.count(me, w.cell), 1)
        go(w, 1, w.cell, "grow clone")
        w.loop(1)
        self.assertEqual((w.count(me, w.cell), w.ore[me]), (2, 50 - w.design["cell"]["clone_food"]))

    def test_morphing_is_not_dying(self):
        """하나뿐인 처음 모습이 알이 된 동안 전멸로 세지 않는다. 게임에서 처음 복제하자마자 지던 버그다."""
        for d in self.each("swamp", "volcano"):
            w = world(1, d)
            only(w, 1, recipe.SPLITTING)
            w.time = 60
            w.loop(d["cell"]["clone_seconds"] * recipe.LOOPS + recipe.ENDING)
            self.assertFalse(w.over)
            only(w, 1)
            w.loop(recipe.ENDING + 3 * recipe.LOOPS)
            self.assertEqual(w.over, {"Player 1": "Defeat"})

    def test_every_button(self):
        for d in self.each("swamp", "volcano", "glacier"):
            for k, line in enumerate(d["lines"], 1):
                w = world(1, d)
                grow(w, 1, k)
                ids, me = [s["id"] for s in line["stages"]], "Player 1"
                w.ore[me] = 0
                for s in range(len(ids) - 1):
                    button = recipe.evolve_button(d, s)
                    w.units.append([me, button, []])
                    w.loop(1)
                    self.assertEqual((w.count(me, w.unit[ids[s]]), w.count(me, w.unit[ids[s + 1]]), w.count(me, button)), (0, 1, 0))
                    self.assertEqual(w.at(8, f"stage {s + 2}"), 1)
                button = recipe.evolve_button(d, len(ids) - 2)      # 다 자랐으면 돌려준다
                w.units.append([me, button, []])
                w.loop(1)
                self.assertEqual((w.ore[me], w.count(me, button)), (recipe.evolve_price(d, len(ids) - 2), 0))
                w.units.append([me, recipe.BUTTONS["breed"], []])
                w.loop(1)
                self.assertEqual(w.count(me, w.unit[ids[0]]), 1)
                only(w, 1, recipe.BUTTONS["breed"])      # 동물이 하나도 없어도 새끼는 칠 수 있다(원본)
                w.loop(1)
                self.assertEqual((w.count(me, w.unit[ids[0]]), w.count(me, recipe.BUTTONS["breed"])), (1, 0))
                if not line.get("fuse"):
                    continue
                button, hero = recipe.BUTTONS["fuse"], w.unit[line["fuse"]["id"]]
                only(w, 1, w.unit[ids[-1]], button)
                w.ore[me] = 0
                w.units += [[me, u, [f"lab 1"]] for u in ()]
                w.loop(1)
                self.assertEqual((w.ore[me], w.count(me, hero)), (d["prices"]["fuse"], 0))
                for i, n in zip(ids, line["fuse"]["needs"]):
                    w.units += [[me, w.unit[i], []] for _ in range(n)]
                w.units.append([me, button, []])
                w.loop(1)
                self.assertEqual((w.count(me, hero), w.count(me, button)), (1, 0))
                self.assertEqual(sum(w.count(me, w.unit[i]) for i in ids), 1)    # 처음에 넣어 둔 한 마리만 남는다

    def test_every_altar(self):
        """발판: 값이 모자라면 안 되고, 자라고, 새끼 치고, 합치고, 합치기가 없는 갈래에는 까닭을 말한다."""
        d, me = load("station"), "Player 1"
        prices = d["prices"]
        for k, line in enumerate(d["lines"], 1):
            w = world(1, d)
            grow(w, 1, k)
            ids = [s["id"] for s in line["stages"]]
            for s in range(len(ids) - 1):
                only(w, 1, w.unit[ids[s]])
                go(w, 1, w.unit[ids[s]], f"grow evolve {s + 1}")
                w.ore[me] = recipe.evolve_price(d, s) - 1
                w.at(1, "wait", 0)
                w.loop(1)
                self.assertEqual(w.count(me, w.unit[ids[s]]), 1)
                w.ore[me] += 1
                w.loop(1)
                self.assertEqual((w.count(me, w.unit[ids[s + 1]], f"grow evolve {s + 1}"), w.count(me, w.unit[ids[s]]), w.ore[me]), (1, 0, 0))
            only(w, 1, w.unit[ids[-1]])
            go(w, 1, w.unit[ids[-1]], "grow breed")
            w.ore[me] = prices["breed"]
            w.at(1, "wait", 0)
            w.loop(1)
            self.assertEqual((w.count(me, w.unit[ids[0]]), w.ore[me]), (1, 0))
            only(w, 1, w.unit[ids[-1]])
            go(w, 1, w.unit[ids[-1]], "grow fuse")
            w.ore[me] = prices["fuse"]
            w.at(1, "wait", 0)
            w.loop(1)
            if not line.get("fuse"):
                self.assertEqual((w.heard(me, recipe.esc(d["theme"]["cannot_fuse"])), w.ore[me]), (1, prices["fuse"]))
                continue
            only(w, 1, *(w.unit[i] for i, n in zip(ids, line["fuse"]["needs"]) for _ in range(n)))
            go(w, 1, w.unit[ids[-1]], "grow fuse")
            w.at(1, "wait", 0)
            w.loop(1)
            self.assertEqual((w.count(me, w.unit[line["fuse"]["id"]]), sum(w.count(me, w.unit[i]) for i in ids), w.ore[me]), (1, 0, 0))

    def test_five_stages_and_one_stage(self):
        """갈래마다 단계 수가 달라도 된다. 다섯 단계도, 자라지 않는 갈래도."""
        d = load("glacier")
        d["lines"][0]["stages"].append({**d["lines"][0]["stages"][-1], "id": "giant", "unit": "Zerg Broodling", "hp": 2000, "damage": 200})
        d["lines"][0]["stages"][-1]["unit"] = "Infested Kerrigan (Infested Terran)"
        d["bosses"][2]["guards"]["unit"] = "Fenix (Zealot)"
        d["theme"]["names"]["giant"] = "거인"
        d["lines"][4]["stages"] = d["lines"][4]["stages"][:1]
        d["wild"] = [r for r in d["wild"] if r["form"] not in ("seal", "walrus")]
        for k in ("seal", "walrus"):
            d["theme"]["names"].pop(k)
        w = world(1, d)
        grow(w, 1, 1)
        for _ in range(4):
            w.units.append(["Player 1", recipe.BUTTONS["evolve1"], []])
            w.loop(1)
        self.assertEqual((w.count("Player 1", w.unit["giant"]), w.at(8, "stage 5")), (1, 1))
        grow(v := world(1, d), 1, 5)
        v.ore["Player 1"] = 0
        v.units.append(["Player 1", recipe.BUTTONS["evolve1"], []])
        v.loop(1)
        self.assertEqual(v.ore["Player 1"], d["prices"]["evolve"][0])

    def test_goals(self):
        """이기는 길 넷과 시간 제한. 이기면 모두 한 바퀴에 이긴다."""
        both = lambda end: {"Player 1": end, "Player 2": end}
        d = load("glacier")                      # 주인 셋을 모두 잡아야 한다
        w = world(2, d)
        for k, b in enumerate(d["bosses"]):
            self.assertFalse(w.over)
            w.kill("Player 1", w.unit[b["id"]])
            w.loop(recipe.ENDING + 5 if k == 2 else 5)
        self.assertEqual(w.over, both("Victory"))
        d = load("station")                      # 한 사람이 끝까지 자란 동물을 갖춘다
        w = world(2, d)
        for k in (1, 2):
            grow(w, k, k)
        only(w, 1, w.unit["quillking"])
        only(w, 2, w.unit["glowking"])
        w.loop(recipe.ENDING + 5)
        self.assertFalse(w.over)
        only(w, 2, *[w.unit["glowking"]] * d["goal"]["apex"])
        w.loop(recipe.ENDING + 5)
        self.assertEqual(w.over, both("Victory"))
        w = world(2, d)                          # 시간이 다 되면 진다
        w.loop(recipe.LOOPS * 8)
        self.assertGreater(w.clock, 0)
        w.clock = 0
        w.loop(recipe.ENDING + 5)
        self.assertEqual(w.over, both("Defeat"))
        d = json.loads(json.dumps(load("station")).replace("{goal_apex}", "2"))
        d.pop("limit")
        d["goal"] = {"kind": "survive", "seconds": 600}
        w = world(2, d)
        w.loop(recipe.LOOPS * 8)
        w.clock = scmap.game_ticks(600) // 2 - 1
        w.loop(2)
        self.assertEqual(w.heard("Player 2", "절반"), 1)
        w.clock = 0
        w.loop(recipe.ENDING + 5)
        self.assertEqual(w.over, both("Victory"))
        d["goal"] = {"kind": "food", "food": 40}
        w = world(2, d)
        w.at(8, "eaten", 38)
        w.loop(recipe.ENDING + 5)
        self.assertFalse(w.over)
        w.units.append(["Player 8", w.unit["whiterat"], []])
        w.kill("Player 2", w.unit["whiterat"])
        w.loop(recipe.ENDING + 5)
        self.assertEqual(w.over, both("Victory"))

    def test_only_the_last_hitter_wins(self):
        """rivals(원본): 서로 싸우지 않지만 마지막 주인을 잡은 사람만 이긴다. 나머지는 같은 바퀴에 진다."""
        for d in self.each("swamp", "volcano"):
            text = rules.triggers(d, STATS, recipe.Slots())
            self.assertNotIn("Allied Victory", text)
            self.assertNotIn('Set Alliance Status("Player 2", Enemy)', text)
            w = world(3, d)
            w.kill("Player 2", w.unit["boss"])
            w.loop(recipe.ENDING - 2)
            self.assertFalse(w.over)
            w.loop(10)
            self.assertEqual(w.over, {"Player 1": "Defeat", "Player 2": "Victory", "Player 3": "Defeat"})
            self.assertEqual(w.heard("Player 3", recipe.esc(recipe.fill(d["theme"]["beaten"], **recipe.text_values(d), seat=2))), 1)
            self.assertEqual(w.heard("Player 2", recipe.esc(recipe.fill(d["theme"]["win"], **recipe.text_values(d)))), 1)
        d = load("glacier")                      # 주인이 여럿이면 맨 마지막 주인을 잡은 사람
        d["sides"], d["theme"]["beaten"] = "rivals", "졌습니다"
        w = world(2, d)
        for who, b in ((1, "gale"), (1, "iceking"), (2, "frost")):
            self.assertFalse(w.over)
            w.kill(f"Player {who}", w.unit[b])
            w.loop(5)
        w.loop(recipe.ENDING)
        self.assertEqual(w.over, {"Player 1": "Defeat", "Player 2": "Victory"})
        w = world(2, d)                          # 잡은 사람이 그 순간 나가도 판이 멈추지 않는다
        for b in ("gale", "iceking", "frost"):
            w.kill("Player 1", w.unit[b])
        w.leave(1)
        w.loop(2 * recipe.LOOPS + recipe.ENDING + 10)
        self.assertEqual(w.over, {"Player 2": "Victory"})

    def test_healer_moves_and_bosses_roam(self):
        """회복하는 자리와 주인의 자리가 바퀴마다 그 유닛을 따라간다. 둘 다 원본처럼 돌아다니라는 명령을 받는다."""
        for d in self.each("swamp", "volcano"):
            w = world(2, d)
            moth = w.unit[d["healer"]["id"]] = recipe.trigger_name(d["healer"]["unit"])
            w.units.append(["Player 8", moth, []])
            w.hp = []
            w.loop(1)
            self.assertEqual(w.count("Player 8", moth, "healer"), 1)
            self.assertEqual(w.count("Player 8", w.unit["boss"], "boss spot"), 1)
            self.assertEqual([h for h in w.hp if h[-1] == "healer"], [(ME, "Men", 100, 0, "healer")] * 2)
            w.loop(31 * recipe.LOOPS)
            self.assertTrue({"healer", "boss spot"} <= w.roamed)
        w = world(1, load("glacier"))            # stays 를 적은 주인은 제자리에 있다
        w.loop(31 * recipe.LOOPS)
        self.assertFalse({s for s in w.roamed if s.endswith(" spot")})

    def test_food_is_a_second_life(self):
        """다 자란 사람은 새끼 칠 먹이나 만들고 있는 새끼가 있으면 아직 안 졌다."""
        d = load()
        w = world(1, d)
        grow(w, 1, 1)
        only(w, 1)
        w.ore["Player 1"], w.time = d["prices"]["breed"], 60
        w.loop(5 * recipe.LOOPS)
        self.assertEqual((w.at(1, "dead"), bool(w.over)), (0, False))
        w.ore["Player 1"] = 0
        w.loop(recipe.ENDING + 3 * recipe.LOOPS)
        self.assertEqual(w.over, {"Player 1": "Defeat"})

    def test_reavers_and_hidden_forms(self):
        """리버에게는 스캐럽을 채워 주고, 숨는 동물이 있으면 시야를 나눠 서로 때릴 수 있게 한다(원본)."""
        d = recipe.apply_units(load(), ["crayfish=Protoss Dark Templar", "bigcray=Warbringer (Reaver)"])
        checks.check_design(d, STATS)
        text = rules.triggers(d, STATS, recipe.Slots())
        self.assertIn('Modify Unit Hanger Count("Current Player", "Warbringer (Reaver)", 8, 0, "Anywhere")', text)
        self.assertEqual(sorted(set(re.findall(r'"\+Vi(\d)"', text))), [str(i) for i in range(8)])
        self.assertNotIn("+Vi", rules.triggers(load(), STATS, recipe.Slots()))

    def test_all_dead(self):
        for d in self.each():
            w = world(2, d)
            w.time = 60
            for i in (1, 2):
                only(w, i)
                w.at(i, "used", 99)
            w.loop(recipe.ENDING + 3 * recipe.LOOPS)
            self.assertEqual(w.over, {"Player 1": "Defeat", "Player 2": "Defeat"})

    def test_versus(self):
        """서로 적이면 남의 동물도 먹이고, 먼저 이룬 사람만 이긴다. 혼자 남아도 이긴다."""
        for goal, win in (({"kind": "food", "food": 60}, lambda w: w.score.update({("Player 2", "Custom"): 60})),
                          ({"kind": "boss"}, lambda w: w.kill("Player 2", w.unit["boss"]))):
            d = versus(load("swamp"), goal)
            if goal["kind"] == "food":
                d.pop("bosses"), d.pop("gate")
                for k in ("gate_in", "gate_out"):
                    d["theme"].pop(k)
                for k in ("boss", "guard"):
                    d["theme"]["names"].pop(k)
                for text in d["theme"]["hints"]:
                    text["text"] = "말"
                    text.pop("ping", None)
                d["theme"].update(objectives="\x03\x07\x06말", win="말", briefing=["말"])
            w = world(3, d)
            w.units.append(["Player 1", w.unit["weasel"], []])
            food = w.ore["Player 3"]
            w.kill("Player 3", w.unit["weasel"])
            w.loop(1)
            self.assertEqual(w.ore["Player 3"] - food, d["lines"][0]["stages"][0]["food"])
            v = copy.deepcopy(w)
            win(w)
            w.loop(recipe.ENDING + 5)
            self.assertEqual(w.over, {"Player 1": "Defeat", "Player 2": "Victory", "Player 3": "Defeat"})
            v.time = 60
            for i in (1, 3):
                only(v, i)
                v.at(i, "used", 9)
            v.loop(recipe.ENDING + 3 * recipe.LOOPS)
            self.assertEqual(v.over, {"Player 1": "Defeat", "Player 2": "Victory", "Player 3": "Defeat"})
            solo = world(1, d)                   # 혼자 앉아도 바로 끝나지 않는다
            solo.loop(12 * recipe.LOOPS)
            self.assertFalse(solo.over)

    def test_any_seat(self):
        """P1 이 비어도, 가운데 자리가 비어도, 일곱이 다 차도 처음부터 끝까지 된다. 야생의 수는 지금 있는 사람 수를 따른다."""
        for d in self.each():
            last = d["seats"]
            for seats in ([last], [1, 3, last], list(range(1, last + 1))):
                with self.subTest(seats=seats):
                    w = world(seats, d)
                    w.loop(30 * recipe.LOOPS)
                    self.assertFalse(w.over)
                    start = {recipe.wild_id(r): recipe.row_count(d, r, len(seats)) // r.get("pack", 1) * r.get("pack", 1) for r in d["wild"] if r.get("from", "start") == "start"}
                    self.assertEqual({k: w.count("Player 8", w.unit[k.split(" in ")[0]], k.split(" in ")[1]) for k in start}, start)
                    grow(w, last, 1)
                    self.assertEqual(w.count(f"Player {last}", w.unit[d["lines"][0]["stages"][0]["id"]]), 1)
                    for i in seats:
                        only(w, i)
                        w.at(i, "used", 99)
                    w.time = max(w.time, 60)
                    w.loop(recipe.ENDING + 3 * recipe.LOOPS)
                    self.assertEqual(w.over, {f"Player {i}": "Defeat" for i in seats})
                    self.assertEqual(w.ignored, [])

    def test_friend_revives(self):
        for d in self.each("swamp", "volcano"):
            price, last = d["revive"]["price"], d["seats"]
            for payer, out, grown in ((2, last, False), (last, 2, True)):
                w = world([2, last], d)
                if grown:
                    grow(w, out, 2)
                only(w, out)
                w.loop(3 * recipe.LOOPS)
                ask = recipe.esc(recipe.fill(d["theme"]["dead_ask"], **recipe.text_values(d), seat=out))
                self.assertEqual(w.heard(f"Player {payer}", ask), 1)
                w.ore[f"Player {payer}"] = price - 1
                go(w, payer, recipe.MESSENGER, f"revive {out}")
                w.loop(3)
                first = recipe.births(d)[0]["id"]
                self.assertEqual((w.count(f"Player {out}", w.cell), w.ore[f"Player {out}"]), (0, 0))
                w.ore[f"Player {payer}"] = price + 2
                w.loop(3)
                self.assertEqual((w.ore[f"Player {payer}"], w.ignored), (2, []))
                self.assertEqual(w.count(f"Player {payer}", recipe.MESSENGER, f"messenger {payer}"), 1)
                if grown:                        # 다 자란 사람에게는 먹이를 건네준다. 새끼 치기를 누르면 첫 구역에서 다시 시작한다
                    self.assertEqual((w.ore[f"Player {out}"], w.at(out, "dead")), (price, 0))
                    w.ore[f"Player {out}"] = 0
                    w.units.append([f"Player {out}", recipe.BUTTONS["breed"], []])
                    w.loop(1)
                body = w.unit[d["lines"][1]["stages"][0]["id"]] if grown else w.cell
                self.assertEqual(w.count(f"Player {out}", body, f"{first} birth 1"), 1)

    def test_own_lives(self):
        for d in self.each("station", "glacier"):
            w = world(1, d)
            grow(w, 1, 1)
            for n in range(d["revive"]["lives"]):
                only(w, 1)
                w.loop(6 * recipe.LOOPS + 5)
                self.assertEqual((w.count("Player 1", w.unit[d["lines"][0]["stages"][0]["id"]]), w.at(1, "used")), (1, n + 1))
                self.assertFalse(w.over)
            only(w, 1)
            w.time = 60
            w.loop(recipe.ENDING + 3 * recipe.LOOPS)
            self.assertEqual(w.over, {"Player 1": "Defeat"})

    def test_someone_leaves(self):
        for d in self.each("swamp", "glacier"):
            for units in (True, False):
                w = world(3, d)
                w.leave(1, units)
                w.loop(8 * recipe.LOOPS)
                self.assertFalse(w.over)
                v = copy.deepcopy(w)
                for b in d["bosses"]:
                    v.kill("Player 2", v.unit[b["id"]])
                v.loop(recipe.ENDING + 5)
                self.assertEqual(v.over, {"Player 2": "Victory", "Player 3": "Victory" if d["sides"] == "together" else "Defeat"})
                w.time = 60
                for i in (2, 3):
                    only(w, i)
                    w.at(i, "used", 99)
                w.loop(recipe.ENDING + 3 * recipe.LOOPS)
                self.assertEqual((w.over, w.ignored), ({"Player 2": "Defeat", "Player 3": "Defeat"}, []))
        # 전멸한 채 나간 사람을 살리려고 먹이를 내지 않는다
        d = load()
        w = world(2, d)
        only(w, 1)
        w.loop(3 * recipe.LOOPS)
        w.leave(1)
        w.loop(2)
        w.ore["Player 2"] = 50
        go(w, 2, recipe.MESSENGER, "revive 1")
        w.loop(3 * recipe.LOOPS)
        self.assertEqual((w.ore["Player 2"], w.ignored), (50, []))

    def test_wild_comes_and_yields(self):
        for d in self.each():
            w = world(1, d)
            w.loop(30 * recipe.LOOPS)
            for p in d["prey"]:
                hurried = [w.at(8, f"{p['id']} clock", 9999) and w.loop(2) for _ in range(p["count"])]
                self.assertEqual(w.count("Player 8", w.unit[p["id"]]), p["count"], hurried)
            zones = {z["id"]: z for z in d["zones"]}
            size = lambda r: r.get("pack", 1) * (len(zones[r["zone"]]["dens"]) if r.get("all_dens") else 1)
            now = lambda: {recipe.wild_id(r): w.count("Player 8", w.unit[r["form"]], r["zone"]) for r in d["wild"]}
            want = lambda *on: {recipe.wild_id(r): recipe.row_count(d, r, 1) // size(r) * size(r) if r.get("from", "start") == "start" or
                                next(iter(r["from"])) in on else 0 for r in d["wild"]}
            self.assertEqual(now(), want())
            self.assertTrue({z["id"] for z in d["zones"]} <= w.roamed)
            for s in range(1, 7):
                w.at(8, f"stage {s}", 1)
            hurry(w)
            w.loop(5)
            self.assertEqual(now(), want("stage"))
            w.time = 9999
            hurry(w)
            w.loop(5)
            self.assertEqual(now(), want("stage", "seconds"))
            row = next((r for r in d["wild"] if r.get("yields")), None)
            if row:
                w = world(1, d)
                w.units = [u for u in w.units if u[0] != "Player 8"]
                w.units.append(["Player 1", w.unit[row["form"]], []])
                hurry(w)
                self.assertEqual(w.count("Player 8", w.unit[row["form"]]), 0)

    def test_blocked_den_uses_the_other(self):
        w = world()
        row = w.design["wild"][0]
        w.units = [u for u in w.units if u[1] != w.unit[row["form"]]]
        go(w, 1, w.cell, f"{row['zone']} den 1")
        hurry(w)
        self.assertEqual(w.count("Player 8", w.unit[row["form"]], f"{row['zone']} den 1"), 0)
        self.assertGreater(w.count("Player 8", w.unit[row["form"]], f"{row['zone']} den 2"), 0)

    def test_bosses_wake_and_walk(self):
        """때가 되면 알리고, 정한 구역을 차례로 돌며 친다."""
        d = load("glacier")
        w = world(2, d)
        w.loop(5)
        self.assertEqual(w.orders and [o for o in w.orders if o[0] == "Player 8"], [])
        for b in d["bosses"]:
            w.time, w.orders = scmap.game_ticks(b["wakes"]["from"]["seconds"]), []
            w.loop(len(b["wakes"]["route"]) * b["wakes"]["every"] * recipe.LOOPS + 5)
            walked = [o[3] for o in w.orders if o[:2] == ("Player 8", w.unit[b["id"]])]
            self.assertEqual(walked[:len(b["wakes"]["route"])], b["wakes"]["route"])
            self.assertEqual(w.heard("Player 2", recipe.esc(recipe.fill(d["theme"]["events"][b["wakes"]["say"]], **recipe.text_values(d)))), 1)
        d = load("swamp")                        # 섬에 살던 주인이 일어나면 놀이터로 나온다
        d["bosses"][0]["wakes"] = {"from": {"stage": 2}, "route": ["east", "north"], "every": 20, "say": "bigger"}
        w = world(1, d)
        w.at(8, "stage 2", 1)
        w.loop(2)
        self.assertEqual(w.count("Player 8", w.unit["boss"], "gate back"), 1)

    def test_gate_and_springs(self):
        w = world()
        go(w, 1, w.cell, "gate in")
        w.loop(1)
        self.assertEqual(w.count("Player 1", w.cell, "island"), 1)
        go(w, 1, w.cell, "gate out")
        w.loop(recipe.BEAT)
        self.assertEqual(w.count("Player 1", w.cell, "gate back"), 1)
        w = world(1, load("glacier"))
        w.loop(recipe.BEAT)
        self.assertTrue(any(h[-1] == "spring 1" for h in w.hp))
        w = world(1, load("station"))            # 값을 받는 샘
        grow(w, 1, 1)
        w.ore["Player 1"] = 9
        go(w, 1, w.unit["quill"], "spring 2")
        w.loop(20)
        self.assertEqual((w.ore["Player 1"], [h[-1] for h in w.hp]), (9 - w.design["spring_price"], ["spring 2"]))

    def test_headcount(self):
        """사람이 늘면 야생의 수만 는다. 체력, 돈, 목숨을 건드리는 트리거는 없다. 나가면 그만큼 덜 나온다. 끄면 늘 가득 찼을 때의 수다."""
        for d in self.each():
            self.assertNotIn('Modify Unit Hit Points("Player 8"', rules.triggers(d, STATS, recipe.Slots()))
            for n in (1, 4, 7):
                w = world(n, d)
                self.assertEqual(w.at(1, "line") > 0, True)
                self.assertEqual({w.ore[p] for p in w.humans}, {d["cell"]["start_food"]} if d["cell"]["clone_how"] != "auto" else {w.ore["Player 1"]})
        d = load()
        row = next(r for r in d["wild"] if r.get("from", "start") == "start")
        full = lambda w: w.count("Player 8", w.unit[row["form"]], row["zone"])
        for n in (1, 4, 7):
            w = world(n, d)
            hurry(w)
            self.assertEqual(full(w), recipe.row_count(d, row, n))
        self.assertGreater(recipe.row_count(d, row, 7), row["count"])
        for i in range(2, 8):                    # 여섯이 나가면 새로 나오는 수는 혼자일 때로 준다
            w.leave(i)
        w.units = [u for u in w.units if u[1] != w.unit[row["form"]]]
        w.loop(2)
        hurry(w)
        self.assertEqual(full(w), row["count"])
        d["headcount"] = "off"
        w = world(1, d)
        hurry(w)
        self.assertEqual(full(w), recipe.row_count(d, row, 7))
        d = load("station")                      # more 를 적은 줄은 한 명에 그만큼씩 는다
        row = next(r for r in d["wild"] if "more" in r)
        self.assertEqual([recipe.row_count(d, row, n) for n in (1, 2, 7)], [row["count"] + row["more"] * k for k in (0, 1, 6)])

    def test_guards_follow_the_crowd(self):
        """주인의 체력은 그대로 두고 부하의 수를 사람 수에 맞춘다."""
        for d in self.each("swamp", "volcano", "glacier"):
            for n in (1, 2, 4, 7):
                w = world(n, d)
                for b in d["bosses"]:
                    g = b["guards"]
                    w.units += [["Player 8", w.unit[g["id"]], [f"{g['id']} {k}"]] for k in range(1, len(g["at"]) + 1)]
                w.time = 3
                w.loop(3)
                for b in d["bosses"]:
                    left = [u[2][0] for u in w.units if u[1] == w.unit[b["guards"]["id"]]]
                    self.assertEqual(left, [f"{b['guards']['id']} {k}" for k in range(1, recipe.guard_count(d, b["guards"], n) + 1)], n)

    def test_more_on_top(self):
        """갈래를 한 줄 더하고 잔치 트리거를 얹어도 원래 규칙은 그대로다."""
        d = recipe.merge(load(), recipe.load_json(f"{EXAMPLES}/more/otter.json"))
        w = world(2, d, extra=[f"{EXAMPLES}/more/feast.txt"])
        grow(w, 1, 5)
        self.assertEqual(w.count("Player 1", w.unit["snail"]), 1)
        w.time = 501
        w.loop(3)
        self.assertEqual((w.count("Player 8", w.unit["plankton"], "feast"), w.heard("Player 2", "북쪽 바위밭에")), (12, 1))

    def test_moves_are_written_before_anything_is_born(self):
        """속도는 유닛이 생길 때 베껴 가므로 동물이 하나라도 나오기 전에, 한 번만 적어야 한다."""
        d = moving()
        w = world(2, d)
        w.loop(48 * recipe.LOOPS)
        want = moves.memory(d, STATS)
        self.assertEqual(sorted(w.memory), want)
        self.assertGreater(len(w.born), 20)
        self.assertEqual({n for _, n in w.born}, {len(want)})
        opt = d["options"]["eud_forms"]
        self.assertEqual(w.heard("Player 1", recipe.esc(recipe.fill(opt["how"], **recipe.text_values(d)))), 1)
        grow(w, 1, 1)
        self.assertEqual(w.heard("Player 1", opt["forms"][0]["say"]), 1)

    def test_moves_touch_only_their_own_cells(self):
        """적은 자리를 바이트로 풀어, 적은 모습의 칸에만 뜻한 값이 들어가는지 본다."""
        d, got = moving(), {}
        for epd, value, mask in moves.memory(d, STATS):
            for b in range(4):
                if mask >> 8 * b & 255:
                    self.assertEqual(mask >> 8 * b & 255, 255)
                    got[moves.DEATHS + 4 * epd + b] = value >> 8 * b & 255
        read = lambda table, i: int.from_bytes(bytes(got.pop(moves.TABLES[table][0] + moves.TABLES[table][1] * i + b)
                                                     for b in range(moves.TABLES[table][1])), "little")
        flingy = lambda name: STATS[name]["flingy"]
        for name, top, turn in (("Devouring One (Zergling)", 1996, 54), ("Protoss Zealot", 1239, 80), ("Terran Firebat", 895, 80),
                                ("Terran Goliath", 826, 34), ("Jim Raynor (Marine)", 1514, 80),
                                ("Infested Kerrigan (Infested Terran)", 1583, 80)):
            f = flingy(name)                   # 피닉스 질럿은 질럿과 같은 칸이고 게임이 1.5 를 곱한다
            self.assertEqual([read(t, f) for t in ("topSpeed", "acceleration", "turnSpeed", "movementControl", "haltDistance")],
                             [top, top, turn, 0, 0], name)
        for name, far in (("Terran Vulture", 6), ("Jim Raynor (Marine)", 4), ("Alan Schezar (Goliath)", 7), ("Fenix (Dragoon)", 8)):
            row = STATS[name]
            self.assertEqual(read("maxRange", recipe.gun_of(STATS, row)), 32 * far - moves.FAR.get(name, 0))
            for u in {row["id"], row["subunit1"]} - {228}:
                self.assertEqual(read("seekRange", u), far)
        self.assertEqual(got, {})

    def test_moves_of_a_vulture_keep_its_glide(self):
        """원래 표의 속도로 움직이는 유닛은 가속을 두고 멈출 거리만 속도에 맞춘다. 원래 속도를 넣으면 원래 값이 나온다."""
        d = moving(lambda f, d: f["ostrich"].update(speed=1707 / 256 * moves.FRAME))
        cells = {e: v for e, v, _ in moves.memory(d, STATS)}
        f = STATS["Terran Vulture"]["flingy"]
        self.assertEqual(cells[moves.cell("topSpeed", f, 0)[0]], 1707)
        self.assertAlmostEqual(cells[moves.cell("haltDistance", f, 0)[0]], 14569, delta=2)
        self.assertEqual(cells.get(moves.cell("movementControl", f, 0)[0], 0) & moves.cell("movementControl", f, 255)[2], 0)

    def test_off_means_off(self):
        for d in self.each():
            text = rules.triggers(d, STATS, recipe.Slots())
            self.assertNotIn("Memory", text)
            on = copy.deepcopy(d)              # 빈 options 도 꺼진 것이다
            on["options"] = {}
            self.assertEqual(rules.triggers(on, STATS, recipe.Slots()), text)

    def test_slots_do_not_collide(self):
        for d in self.each():
            slots = recipe.Slots()
            rules.triggers(d, STATS, slots)
            used = {recipe.body(STATS, f) for _p, f in recipe.roles(d)}
            self.assertFalse(used & set(recipe.SLOTS))
            for names in (slots.people, slots.world):
                self.assertEqual(len(set(names.values())), len(names))

    def test_josa(self):
        self.assertEqual(recipe.fill("{a|이} {b|이} {a|을} {b|로} {c|로}", a="늑대", b="왕", c="알"), "늑대가 왕이 늑대를 왕으로 알로")


class Designs(unittest.TestCase):
    """놀 수 없는 설계만 까닭을 알려 주고 거절한다."""

    def refuse(self, words, change=None, land=None, play=False, units=(), name="swamp"):
        d = recipe.apply_units(load(name), list(units))
        if change:
            change(d)
        ground = recipe.load_land(d, os.path.join(EXAMPLES, name))
        if land:
            old = ground.land
            ground.land = lambda x, y: land(x, y, old)
        with self.assertRaises(ValueError) as c:
            quality.inspect(d, os.path.join(EXAMPLES, name), STATS, play, ground)
        self.assertRegex(str(c.exception), words)
        return str(c.exception)

    def accept(self, change, name="swamp", play=False):
        d = load(name)
        d["bend"] = {"copy": "시험이라 예시를 고쳐 쓴다"}
        change(d)
        return quality.inspect(d, os.path.join(EXAMPLES, name), STATS, play)

    def test_format(self):
        """빠진 칸, 모르는 칸, 틀린 종류를 한 번에 알려 준다."""
        d = load()
        d["wild"][0]["hp"] = 99
        d["cell"]["clones"] = "5"
        d["goal"]["kind"] = "win"
        d["bend"] = {"difficulty": "그냥"}
        del d["lines"][0]["stages"][1]["damage"]
        with self.assertRaises(spec.Faults) as c:
            spec.check_format(d)
        for words in ("wild[0].hp: 야생에는 능력치를 따로", "cell.clones: 1~50", "lines[0].stages[1].damage: 빠졌습니다", "goal.kind: boss, food", "bend: 풀 수 있는 것은"):
            self.assertIn(words, str(c.exception))

    def test_notes_have_the_format(self):
        with open(os.path.join(recipe.HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        self.assertIn(spec.table(), notes, "python3 spec.py 로 표를 다시 뽑아 NOTES.md 에 넣으세요")
        for void, rims, build, walk in recipe.terrain.FLOORS.values():
            for name in (void, *rims, *build, *walk):
                self.assertIn(name, notes)
        for key in spec.BEND:
            self.assertIn(f"`{key}`", notes)
        for d in map(load, NAMES):
            for key in checks.needed(d):
                self.assertIn(f"`{key.split('.')[0]}`", notes)

    def test_every_fault_at_once(self):
        """규칙, 유닛, 글, 지형이 함께 틀려도 하나가 다른 것을 가리지 않는다."""
        def broken(d):
            d["seats"], d["theme"]["win"], d["prey"][0]["spots"][0] = 4, "", [50, 45]
            d["bosses"][0]["unit"] = "Zerg Ultralisk"
        text = self.refuse("고칠 것이", broken)
        for words in ("[규칙]", "[유닛]", "[글]", "[지형]", "seats: 빈자리가 3개", "lines[0].stages[2].unit", "theme.win", "prey[0].spots[0]:"):
            self.assertIn(words, text)

    def test_one_body_for_one_unit(self):
        """유닛 능력치는 종류마다, 피해는 무기마다 맵에 하나뿐이다."""
        boss = lambda **k: lambda d: d["bosses"][0].update(k)
        guard = lambda **k: lambda d: d["bosses"][0]["guards"].update(k)
        self.refuse(r"(lines\[0\]\.stages\[2\]|bosses\[0\])\.unit.*이미 씁니다.*hp ", boss(unit="Zerg Ultralisk"))
        self.refuse("이미 씁니다", guard(unit="Zerg Zergling"))
        self.refuse("같은 무기", lambda d: (boss(unit="Tassadar (Templar)")(d), guard(unit="Aldaris (Templar)")(d)))
        self.refuse("게임 기본 피해", lambda d: d["prey"][0].update(unit="Hunter Killer (Hydralisk)"))

    def test_nothing_without_a_design(self):
        self.assertEqual(recipe.main(["x.scx"]), 2)
        self.assertFalse(os.path.exists("x.scx"))

    def test_examples_pass(self):
        for name in NAMES:
            with self.subTest(design=name):
                quality.inspect(load(name), os.path.join(EXAMPLES, name), STATS)

    def test_things_people_say(self):
        """사용자가 할 법한 말. 코드를 안 고치고 설계만 바꿔서 받아들여져야 한다."""
        def no_boss(d):
            d.pop("bosses"), d.pop("gate")
            d["goal"] = {"kind": "food", "food": 900}
            t = d["theme"]
            for k in ("gate_in", "gate_out"):
                t.pop(k)
            for k in ("boss", "guard"):
                t["names"].pop(k)
            t["half"], t["beaten"] = "절반 모았습니다.", "졌습니다."
            t.update(objectives="\x03먹이 모으기\x02 \x07{goal}\x02 \x06전멸하면 짐\x02", win="이겼습니다", briefing=["시작"])
            for h in t["hints"]:
                h.pop("ping", None)
                h["text"] = h["text"].replace("{boss|이}", "적이")
        two = {**load()["bosses"][0], "id": "boss2", "unit": "Infested Kerrigan (Infested Terran)", "at": [46, 66]}
        two.pop("guards")
        no_birth = lambda d: [z.pop("births") and z.pop("line") for z in d["zones"][1:]] and (d["backstage"].pop("choices"), d["theme"].pop("choose"))
        said = {
            "보스 없이 먹이 모으기로": no_boss,
            "보스를 둘로": lambda d: (d["bosses"].append(two), d["theme"]["names"].update(boss2="둘째 주인")),
            "보스가 우리 쪽으로 쳐들어오게": lambda d: d["bosses"][0].update(wakes={"from": {"seconds": 900}, "route": ["north", "east"], "every": 40, "say": "bigger"}),
            "두 굴에서 떼로 나오게": lambda d: d["wild"][8].update(pack=2, all_dens=True, count=4),
            "못 이기는 공룡이 지나가게": lambda d: (d.update(beasts=[{"id": "dino", "unit": "Infested Kerrigan (Infested Terran)", "hp": 9000, "armor": 20, "damage": 200, "food": 500}]),
                                       d["wild"].append({"form": "dino", "zone": "east", "count": 1, "every": 300, "from": {"seconds": 300}}), d["theme"]["names"].update(dino="공룡")),
            "30분 안에 못 잡으면 지게": lambda d: (d.update(limit=1800), d["theme"].update(half="절반 남았습니다.")),
            "저글링으로 시작해서 저절로 늘게": lambda d: (d["cell"].update(unit="Infested Kerrigan (Infested Terran)", clone_how="auto"),
                                            d["theme"]["names"].pop("split"), d["theme"]["names"].pop("splitting")),
            "처음엔 위험한 게 없게, 시작 자리는 하나로": lambda d: (d.update(wild=[r for r in d["wild"] if "from" in r or recipe.forms(d)[r["form"]]["stage"] == 0]), no_birth(d)),
            "업그레이드는 빼고 값도 다 같게": lambda d: (d.pop("upgrades"), d["backstage"].pop("yard"), d["prices"].update(evolve=[40]), d["theme"]["names"].pop("evolve2"),
                                          [h.update(text=h["text"]) for h in d["theme"]["hints"]]),
            "샘은 한자리에 두 군데, 돈 받고, 동료 부활은 없이": lambda d: (d.pop("healer"), d["theme"]["names"].pop("moth"), d["theme"]["names"].update(well="샘"),
                                                     d["theme"].update(spring="샘입니다", gate_out="나왔습니다"),
                                                     d.update(springs=[[50, 21], [84, 76]], spring_price=5), d.update(revive={"lives": 2, "where": "spring"}),
                                                     d["backstage"].pop("revives"), [d["theme"].pop(k) for k in ("dead", "dead_ask", "gift")]),
            "업글은 20까지만": lambda d: (d["upgrades"].update(levels=20), d.setdefault("bend", {}).update(upgrades="업글은 20까지만")),
            "몇 명이 하든 똑같이": lambda d: d.update(headcount="off"),
            "잡으면 다 같이 이기게": lambda d: (d.update(sides="together"), d["theme"].pop("beaten")),
        }
        for words, change in said.items():
            with self.subTest(said=words):
                self.accept(change)
                d = load()
                change(d)
                rules.triggers(d, STATS, recipe.Slots())
        self.accept(lambda d: d.update(sides="versus", revive={"lives": 2, "where": "home"}) or (d["backstage"].pop("revives"), [d["theme"].pop(k) for k in ("dead", "dead_ask", "gift")]))

    def test_copies_are_refused(self):
        """글과 숫자만 고치거나, 뒤집어 놓은 설계를 거른다. 사용자가 바라면 푼다."""
        d = load("glacier")
        where = os.path.join(EXAMPLES, "swamp")          # 다른 폴더에서 온 새 설계인 척한다
        with self.assertRaisesRegex(ValueError, "examples/glacier 과 100%"):
            checks.check_copy(d, where, (128, 128))
        flip = lambda s: [128 - s[0], *s[1:]]
        for z in d["zones"]:
            z["box"][0] = 128 - z["box"][0] - z["box"][2]
            z["dens"] = [flip(x) for x in z["dens"]]
            z["births"] = [flip(x) for x in z.get("births", [])]
        for p in d["prey"]:
            p["spots"] = [flip(x) for x in p["spots"]]
        with self.assertRaisesRegex(ValueError, "짜임: examples/glacier"):
            checks.check_copy(d, where, (128, 128))
        d["bend"] = {"copy": "D 를 뒤집은 맵으로 해 줘"}
        checks.check_copy(d, where, (128, 128))

    def test_rules_that_cannot_be_played(self):
        self.refuse("잡을 주인이 없습니다", lambda d: d.pop("bosses"))
        self.refuse("goal.food: goal.kind 가 food 면", lambda d: d.update(goal={"kind": "food"}))
        self.refuse("태어날 구역이 하나는", lambda d: [z.pop("births") for z in d["zones"]])
        self.refuse("고를 수 없는 갈래", lambda d: (d.update(wild=[r for r in d["wild"] if r["form"] != "stinger"]), d["zones"][3].update(line=1)))
        self.refuse("lines 와 beasts 에 없는 동물", lambda d: d["wild"][0].update(form="wolf"))
        self.refuse("값을 2개 적거나", lambda d: d["prices"].update(evolve=[1, 2, 3]))
        self.refuse("진화 버튼은 둘뿐", lambda d: (d["prices"].update(evolve=[5, 6, 7]), d["lines"][0].pop("fuse"),
                                           d["lines"][0]["stages"].append({**d["lines"][0]["stages"][2], "id": "x", "unit": "Torrasque (Ultralisk)", "hp": 999})))
        self.refuse("돈을 내고 약해집니다", lambda d: d["lines"][0]["stages"][1].update(hp=5, damage=1))
        self.refuse("morph 는 러커로", lambda d: d["cell"].update(unit="Terran Medic"))
        self.refuse("grow.spots: 적을 것: breed, evolve, fuse", lambda d: d["grow"].update(how="beacon"))
        self.refuse("살려 줄 동료가 없습니다", lambda d: d.update(sides="versus"))
        self.refuse("255단계까지 여세요", lambda d: d["upgrades"].update(levels=18))
        self.refuse("255단계까지 여세요", lambda d: d["upgrades"].update(start=3))
        self.refuse("65535", lambda d: d["upgrades"].update(step=300))
        self.refuse("scale: 1~7명일 때의", lambda d: d.update(scale=[100, 130, 120, 130, 140, 150, 160]))
        self.refuse("받아도 새끼를 못 칩니다", lambda d: d["revive"].update(price=3))
        self.refuse("무기가 있어 사람을 때립니다", lambda d: d["healer"].update(unit="Zerg Mutalisk"))
        self.refuse("한 번에 나오는 수", lambda d: d["wild"][0].update(pack=9))
        self.refuse("너무 가깝습니다", lambda d: d["gate"].update(back=[79, 62]))
        self.refuse("one_line", lambda d: d.update(lines=d["lines"][:1]))

    def test_bad_ground(self):
        self.refuse("끊겼습니다", land=lambda x, y, old: old(x, y) and not 34 < y < 38)
        self.refuse("끊긴 땅이어야", land=lambda x, y, old: old(x, y) or (60 < y < 66 and x < 102))
        self.refuse("벌판|끊긴 땅", land=lambda x, y, old: True)
        self.refuse("설 수 없는 자리", lambda d: d["prey"][0]["spots"].append([50, 45]))
        self.refuse("healer.at: 큰 유닛이 설 수 없는", lambda d: d["healer"].update(at=[52, 15]))
        self.refuse("시작하자마자 굶는", lambda d: d["prey"][0].update(spots=[[34, 20]]))
        self.refuse("벽 그림은", land=None, name="station", change=lambda d: self.wall(True))
        self.wall(False)

    def wall(self, on):
        """우주 정거장 지형에 벽을 켰다 끈다. 그 타일셋에는 벽 그림이 없다."""
        old = recipe.load_land if not on else getattr(self, "loaded", recipe.load_land)
        if on:
            self.loaded = old

            def load_land(d, where):
                mod = old(d, where)
                mod.wall = lambda x, y: x == 34 and 28 <= y < 34
                return mod
            recipe.load_land = load_land
        else:
            recipe.load_land = self.loaded

    def test_straight_walls_are_only_noted(self):
        """곧은 가장자리와 네모난 방은 거절하지 않는다."""
        d = load()
        ground = recipe.load_land(d, os.path.join(EXAMPLES, "swamp"))
        old = ground.land
        ground.land = lambda x, y: old(x, y) and not (x < 100 and y > 121)
        self.assertRegex(" ".join(quality.check_ground(d, ground)), "곧습니다")
        self.assertNotRegex(" ".join(quality.check_ground(load("station"), recipe.load_land(load("station"), os.path.join(EXAMPLES, "station")))), "곧습니다")

    def test_bad_balance(self):
        self.refuse("이깁니다", lambda d: (d["bosses"][0].update(armor=0, hp=300), d.update(difficulty="어려움")), play=True)
        self.refuse("갈래면 승률이|이깁니다", lambda d: d["bosses"][0].update(armor=250, hp=60000), play=True)
        self.refuse("바란 길이는", lambda d: d.update(minutes=[3, 6]), play=True)
        self.refuse("막 해도 한 번도 안 집니다|이깁니다", lambda d: (d.update(difficulty="보통", wild=[{**r, "count": 1} for r in d["wild"] if r.get("yields")]),
                                                    d["bosses"][0].update(damage=1, hp=500, armor=0)), play=True)

    def test_bad_units(self):
        """게임이 막거나 그 자리에서는 놀이가 안 되는 것만 까닭과 함께 막는다."""
        for pair, why in (("weasel=Zerg Mutalisk", "하늘을 나는 모습|업그레이드가 다릅"), ("weasel=Zerg Ultralisk", "이미"),
                          ("rhino=Zerg Hatchery", "움직이지"), ("plankton=Zerg Creep Colony", "킬 점수"), 
                          ("boss=Infested Terran", "가만히 있어도 이깁니다"), ("rhino=Zerg Broodling", "75초쯤.*남는 동물이"), ("weasel=Infested Terran", "남는 동물이 없습니다"), ("weasel=Terran Medic", "아무것도 못 잡습니다"),
                          ("boss=Cantina", "없는 이름|못|안|튕"), ("guard=Zerg Queen", "이 맵이 다른 일에"), ("weasel=Terran Ghost", "업그레이드가 다릅"),
                          ("weasel=Zerg Drone", "업그레이드를 둘 다"), ("boss=Protoss Scout", "버튼이 4개 필요한데 3개만"), ("boss=Zerg Guardian", "공중을 때리는 모습이 하나도")):
            with self.subTest(pair=pair):
                self.refuse(why, units=[pair])
        self.refuse("처음 모습.Zerg Zergling.이 못 때립니다", units=["bug=Kakaru (Twilight)"], name="station")
        self.accept(lambda d: d["prey"][0].update(unit="Kakaru (Twilight)"))      # 히드라는 공중을 때린다
        picker = lambda unit: lambda d: d["backstage"].update(messenger=unit)
        for unit, why in (("Zerg Zergling", "발판에 올라가면 섞입니다"), ("Terran Wraith", "대기실을 나가"), ("Zerg Creep Colony", "움직이지 못해"),
                          ("Scantid (Desert)", "섞입니다"), ("Rhynadon (Badlands)", "저 혼자"), ("Terran SCV", "미네랄을 캐"), ("없는 것", "없는 이름")):
            with self.subTest(picker=unit):
                self.refuse("backstage.messenger.*" + why, picker(unit))
        # 공중을 때리는 야생과 주인이 있으면 나는 갈래도 된다. 없으면 까닭을 말한다
        self.accept(lambda d: None, "glacier")
        self.refuse("못 때리는 것: gale", lambda d: d["bosses"][1].update(unit="Torrasque (Ultralisk)") or d["lines"].pop(0) and None, name="glacier")

    def test_units_are_free(self):
        """예전에 목록으로 막던 유닛: 값을 적던 드랍십 따위, 스타게이트 버튼, 리버와 캐리어, 숨는 것, 자폭하는 것, 건물 주인."""
        drop = lambda form: form.pop("damage", None)
        guard = lambda d: d["bosses"][0]["guards"]
        for unit, change in (("Terran Dropship", lambda d: d["healer"].update(unit="Terran Dropship")), ("Protoss Observer", lambda d: d["healer"].update(unit="Protoss Observer")),
                             ("Warbringer (Reaver)", lambda d: guard(d).update(unit="Warbringer (Reaver)")), ("Protoss Photon Cannon", lambda d: guard(d).update(unit="Protoss Photon Cannon")),
                             ("Infested Terran", lambda d: guard(d).update(unit="Infested Terran")), ("Zerg Infested Terran", lambda d: None),
                             ("Protoss Dark Templar", lambda d: d["bosses"][0].update(unit="Protoss Dark Templar")), ("Protoss Carrier", lambda d: None),
                             ("Terran Medic", lambda d: (guard(d).update(unit="Terran Medic"), drop(guard(d))))):
            with self.subTest(unit=unit):
                d = load()
                change(d)
                checks.check_design(d, STATS)
                slots = recipe.Slots()
                rules.triggers(d, STATS, slots)
                self.assertFalse(recipe.spoken(d) & (set(slots.people.values()) | set(slots.world.values())))
        notes = self.accept(lambda d: (guard(d).update(unit="Warbringer (Reaver)"), d["bosses"][0].update(unit="Protoss Dark Templar")))[2]
        self.assertRegex(" ".join(notes), "bosses\\[0\\] Protoss Dark Templar: 숨어 있어서.*Warbringer \\(Reaver\\): 탄을 쏩니다")

    def test_buttons_give_way(self):
        """스타게이트 유닛을 동물로 쓰면 버튼은 남는 유닛으로 옮겨 간다. 그 버튼을 눌러도 규칙대로 된다."""
        d = scouts()
        self.assertEqual(recipe.button_units(d), {"breed": "Protoss Corsair", "evolve1": "Protoss Carrier"})
        self.assertIn("Protoss Fleet Beacon", [u for u, *_ in recipe.lab_units(d, STATS)])
        w = world(1, d)
        grow(w, 1, 2)
        w.units.append(["Player 1", "Protoss Carrier", []])
        w.loop(1)
        self.assertEqual((w.count("Player 1", "Protoss Scout"), w.count("Player 1", "Protoss Carrier"), w.count("Player 1", w.unit["owl"])), (0, 0, 1))

    def test_any_picker(self):
        d = load()
        d["backstage"]["messenger"] = "Terran Firebat" if not any(f["unit"] == "Terran Firebat" for _p, f in recipe.roles(d)) else "Terran Medic"
        unit = d["backstage"]["messenger"]
        w = world([1, 3], d, pick=False)
        for u in w.units:
            u[1] = unit if u[1] == recipe.MESSENGER else u[1]
        for i in (1, 3):
            go(w, i, unit, "choose 2")
        w.loop(10)
        self.assertEqual([w.count(f"Player {i}", w.cell) for i in (1, 3)], [1, 1])
        self.assertEqual(w.count("Player 3", unit, "messenger 3"), 1)

    def test_flyers_in_the_simulation(self):
        d = load("glacier")
        bird, wolf, fox = (simulate.Kind(STATS, recipe.forms(d)[k]) for k in ("owlet", "wolf", "fox"))
        self.assertEqual((wolf.dps(bird), fox.dps(bird) > 0, bird.dps(wolf) > 0), (0, True, True))

    def test_bad_moves(self):
        """eud_forms: 함께 바뀌는 것, 있으나 마나 한 것, 놀이를 깨는 것을 거절한다."""
        def no(words, change):
            d = moving(change)
            with self.assertRaises(ValueError) as c:
                spec.check_format(d)
                checks.check_design(d, STATS)
            self.assertRegex(str(c.exception), words)
        checks.check_design(moving(), STATS)
        add = lambda d, **row: d["options"]["eud_forms"]["forms"].append({"say": "말", **row})
        opt = lambda d: d["options"]["eud_forms"]
        no(r"bosses\[0\] 의 Zerg Ultralisk 도 함께", lambda f, d: add(d, id="boar", speed=5))
        no(r"emberling .*함께 바뀝니다.*5\.40", lambda f, d: f["emberling"].update(speed=3.6))
        no("stormscorpion .*함께 바뀝니다", lambda f, d: add(d, id="scorpion", speed=2.5))
        no("보다 느려지지 않습니다", lambda f, d: (f["emberling"].update(speed=2.1), f["beetle"].update(speed=2.0)))
        no("붙어서 때리는", lambda f, d: f["gecko"].update(range=3))
        no("시야가", lambda f, d: f["stormscorpion"].update(range=9))
        no("0.5~2타일", lambda f, d: f["lynx"].update(range=2.5))
        no("원래 3.0 입니다", lambda f, d: f["firefly"].update(speed=3.1))
        no("세포가 도망칠 수 없게", lambda f, d: add(d, id="scorpion", range=5.5))
        no("제일 빠르고 제일 멀리", lambda f, d: f["ostrich"].update(speed=6.4))
        no("모습 3개, 갈래 2개", lambda f, d: opt(d).update(forms=opt(d)["forms"][:1]))
        no("로 비슷합니다", lambda f, d: opt(d).update(forms=[
            {"id": k, "speed": v, "say": "말"} for k, v in (("firefly", 3.6), ("lynx", 3.5), ("flamelord", 3.7), ("gecko", 4.5))]))
        no("두 번 적었습니다", lambda f, d: add(d, id="lynx", speed=4.4))
        no("없는 모습", lambda f, d: add(d, id="wolf", speed=4))
        no("바뀌는 것이 없습니다", lambda f, d: f["gecko"].pop("speed"))
        no("EUD 를 쓴다고", lambda f, d: opt(d).update(description="동물마다 다릅니다"))
        no("모르는 칸", lambda f, d: opt(d).update(how="{wolf|이} 빠릅니다"))
        no("더해 .*자입니다", lambda f, d: f["gecko"].update(say="가" * 250))
        no(r"speed: 2~6.5", lambda f, d: f["gecko"].update(speed=9))
        no(r"options\.eud_forms\.color: 모르는 칸", lambda f, d: opt(d).update(color=1))
        no(r"options\.fast: 모르는 칸", lambda f, d: d["options"].update(fast={}))

    def test_moves_are_playable(self):
        """켠 채로 다른 설계와 똑같은 기준을 통과한다. 사거리와 쫓기는 시간도 센다."""
        d = moving()
        quality.check_play(d, recipe.load_land(d, os.path.join(EXAMPLES, "volcano")), STATS)

    def test_fuse_button_shows_what_it_takes(self):
        self.refuse(r"theme\.names\.fuse: 합치는 데 몇 마리.*need_weasel", lambda d: d["theme"]["names"].update(fuse="합치기"))
        self.refuse("모르는 칸.*need_wolf", lambda d: d["theme"]["names"].update(fuse="{need_weasel}+{need_wildcat}+{need_wolf}"))
        self.assertEqual(recipe.names_of(load("volcano"))["fuse"], "모여서 전설 되기 (새끼 2+어른 2, 도깨비는 1+3)")

    def test_bad_words(self):
        words = lambda **k: lambda d: d["theme"].update(k)
        self.refuse("theme.win: 빈 글", words(win=""))
        self.refuse("모르는 칸", words(win="{bosss|을} 잡았습니다"))
        self.refuse("너무 깁니다", words(win="가" * 300))
        self.refuse("괄호", words(win="왕을(를) 잡았습니다"))
        self.refuse("theme.cannot_fuse: 이 설계에서는 화면에 안 나오는", words(cannot_fuse="못 합칩니다"))
        self.refuse("첫 진화 뒤", words(hints=load()["theme"]["hints"][:2]))
        self.refuse("theme.objectives: 색이 모자랍니다: 제목은 노랑, 이기는 조건은 초록, 지는 조건은 빨강",
                    words(objectives="{boss|을} 잡으면 이깁니다. 모두 죽으면 집니다."))
        self.refuse("theme.spring: 샘의 값을 글로", lambda d: d["theme"].update(spring="{well}입니다"), name="station")
        self.refuse("0x11.*쓰는 것은", words(win="\x11이겼습니다\x02"))
        self.assertNotRegex(recipe.briefing(load()), r"\\x0[1-7]")       # 브리핑 화면은 색이 다르다


def marked(value, tag="◆", key=""):
    if key in ("when", "ping") or not isinstance(value, (str, dict, list)):
        return value
    if isinstance(value, str):
        return re.sub(r"\{[^}]*\}|[가-힣]+", lambda m: m[0] if m[0][0] == "{" else tag + tag.join(m[0]), value)
    if isinstance(value, dict):
        return {k: marked(v, key=k) for k, v in value.items()}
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
            limit, checks.TEXT_LIMIT = checks.TEXT_LIMIT, 10 ** 6
            try:
                cli = self.make({**design, "theme": marked(design["theme"])}, name)
            finally:
                checks.TEXT_LIMIT = limit
            text = cli.run("string", "list", cli.path) + cli.trigger_text()
            body = "\n".join(line for line in text.splitlines() if not re.match(r"\s*문자열 \d+개", line))
            loose = {m[0] for m in re.finditer(r"(?<!◆)[가-힣]", body)}
            # 받침에 맞춰 붙는 조사는 코드가 고르므로 표시가 없다
            self.assertLessEqual(loose, set("이가을를은는과와으로"))
            self.assertTrue(cli.roundtrip())

    def test_seats_and_levels(self):
        """인원을 안 적은 설계는 일곱 자리가 모두 사람이고, 업그레이드는 0~255단계다. 적으면 적은 대로 나온다."""
        d = load()
        d.pop("seats")
        cli = self.make(d)
        players = cli.run("player", "list", cli.path)
        self.assertEqual(len(re.findall(r"P [1-7] .*열림", players)), 7, players)
        self.assertRegex(players, r"P 8 .*컴퓨터")
        for up in recipe.used_upgrades(d, STATS):
            self.assertIn("시작 0, 최대 255", cli.run("upgrade", "get", cli.path, str(up)))
        d["upgrades"]["levels"], d["bend"] = 20, {"upgrades": "업글은 20까지만"}
        cli = self.make(d)
        self.assertIn("시작 0, 최대 20", cli.run("upgrade", "get", cli.path, str(min(recipe.used_upgrades(d, STATS)))))

    def test_free_units_in_the_map(self):
        """심부름꾼, 회복하는 것, 주인, 부하, 야생, 진화 갈래를 예전에 막던 유닛으로 바꿔 만들고 저장본을 다시 읽는다."""
        d = recipe.apply_units(load(), ["guard=Protoss Photon Cannon", "boss=Protoss Dark Templar"])
        d["backstage"]["messenger"], d["healer"]["unit"] = "Terran Medic", "Protoss Shuttle"
        cli = self.make(d)
        units, text = cli.units(), cli.trigger_text()
        here = lambda unit, owner: [(u["x"], u["y"]) for u in units if u["type"] == STATS[unit]["id"] and u["owner"] == owner]
        self.assertEqual([len(here("Terran Medic", i)) for i in range(1, 8)], [1] * 7)
        self.assertEqual((len(here("Protoss Shuttle", 8)), len(here("Protoss Dark Templar", 8)), len(here("Terran Civilian", 1))), (1, 1, 0))
        cannons = here("Protoss Photon Cannon", 8)
        self.assertEqual(len(cannons), len(d["bosses"][0]["guards"]["at"]))
        self.assertTrue(set(cannons) <= set(here("Protoss Pylon", 8)))
        for words in ('"Terran Medic", "choose 1"', 'Move Location("Player 8", "Protoss Shuttle"', '"+Vi7"'):
            self.assertIn(words, text)
        for unit in ("Protoss Shuttle", "Protoss Photon Cannon"):
            self.assertNotIn(f'Set Deaths("Player 8", "{unit}"', text)
        d = scouts()
        d["beasts"] = [{"id": "boat", "unit": "Terran Dropship", "hp": 300, "food": 30}]
        d["wild"].append({"form": "boat", "zone": "north", "count": 1, "every": 90})
        d["theme"]["names"]["boat"] = "떠도는 배"
        cli = self.make(d, "glacier")
        self.assertIn('Create Unit("Player 8", "Terran Dropship", 1, "north den 1")', cli.trigger_text())
        recipe.check_saved(cli, d, STATS)

    def test_swapped_and_added(self):
        d = recipe.merge(load(), recipe.load_json(f"{EXAMPLES}/more/otter.json"))
        d = recipe.apply_units(d, ["crayfish=Fenix (Zealot)", "plankton=Rhynadon (Badlands)"])
        checks.check_design(d, STATS)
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

    def test_moves_in_the_map(self):
        """끈 맵에는 EUD 가 하나도 없고, 켠 맵에는 적기로 한 것만 있다."""
        off = self.make(load("volcano"), "volcano")
        self.assertRegex(off.run("eud", "list", off.path), "조건·동작이 없습니다")
        same = lambda cli: ([(u["type"], u["owner"], u["x"], u["y"]) for u in cli.units()], cli.run("location", "list", cli.path))
        before, d = same(off), moving()
        cli = self.make(d, "volcano")
        self.assertEqual(moves.written(cli.trigger_text()), moves.memory(d, STATS))
        self.assertIn(f"EUD {len(moves.memory(d, STATS))}군데", cli.run("eud", "list", cli.path))
        self.assertIn("flingy.dat · topSpeed", cli.run("eud", "list", cli.path))
        self.assertEqual(same(cli), before)
        self.assertIn("EUD", cli.run("info", cli.path) + cli.run("string", "list", cli.path))
        self.assertTrue(cli.roundtrip())
        more = copy.deepcopy(d)
        next(r for r in more["options"]["eud_forms"]["forms"] if r["id"] == "gecko")["speed"] = 6
        with self.assertRaisesRegex(ValueError, "안 들어간 EUD"):
            moves.check_map(cli, more, STATS)
        with self.assertRaisesRegex(ValueError, "함께 속도나 사거리가"):
            moves.check_extra(d, STATS, "Zerg Zergling")
        moves.check_extra(d, STATS, "Jim Raynor (Vulture)")      # 타조는 사거리만 바꾸고 레이너 벌처의 무기는 다르다

    def test_no_unit_touches_a_wall(self):
        """몸이 벽에 닿는 땅 유닛을 놓으면 저장하지 않는다. 게임에서는 시작하자마자 글이 뜨고 안 나온다."""
        path = os.path.join(self.dir.name, "wall.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"units": [{"unit": "Zerg Drone", "at": [50, 45]}]}, f)
        with self.assertRaisesRegex(ValueError, r"--extra-objects: Zerg Drone 이 타일 \(50, 45\)"):
            self.make(load(), more_objects=[path])
        self.assertEqual(os.listdir(self.dir.name), ["wall.json"])

    def test_prices_are_seen_before_paying(self):
        """부활 발판마다 남은 양이 값과 같은 미네랄이 있고, 고르는 발판은 처음부터 보인다. 값을 바꾸면 따라 바뀐다."""
        d = load()
        d["revive"]["price"] = 13
        cli = self.make(d)
        tags = [u for u in cli.units() if u["type"] == STATS[recipe.PRICE_TAG]["id"]]
        self.assertEqual(sorted((u["x"], u["y"]) for u in tags), sorted((32 * x, 32 * (y - 3) + 16) for x, y in d["backstage"]["revives"]))
        recipe.check_prices(cli)
        eyes = [u for u in cli.units() if u["type"] == STATS["Map Revealer"]["id"]]
        for x, y in d["backstage"]["choices"]:
            for i in range(1, d["seats"] + 1):
                self.assertTrue(any(u["owner"] == i and math.dist((u["x"] / 32, u["y"] / 32), (x, y)) <= 8 for u in eyes), (i, x, y))
        for u in tags:                         # 옆 발판의 표시도 가까워서 모두 틀려야 걸린다
            cli.edit("unit", "set", cli.path, str(u["index"]), "--resource", "12")
        with self.assertRaisesRegex(ValueError, "값이 안 보이는 상점.*revive 1 먹이 13"):
            recipe.check_prices(cli)

    def test_look_at_a_refused_design(self):
        """거절된 설계도 지형은 볼 수 있다. 진짜 맵은 안 나온다."""
        path, out = os.path.join(self.dir.name, "d.json"), os.path.join(self.dir.name, "m.scx")
        d = load()
        d["terrain"], d["bosses"][0]["unit"] = os.path.join(EXAMPLES, "swamp", "land.py"), "Zerg Ultralisk"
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
