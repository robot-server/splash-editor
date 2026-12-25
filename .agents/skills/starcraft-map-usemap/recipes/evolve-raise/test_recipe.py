#!/usr/bin/env python3
"""evolve-raise 레시피 검사. 원본 맵 없이 돈다.

    export SPLASH_CLI=... SC_INSTALL=...
    python3 test_recipe.py            # 전부
    python3 test_recipe.py Rules      # 맵을 만들지 않는 빠른 것만
"""
from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

import recipe
import scmap
import terrain

ME = "Current Player"
STATS = recipe.unit_stats()


def parts():
    return (recipe.give_pads(recipe.data("tree.json")), recipe.data("creatures.json"),
            recipe.data("rules.json"), recipe.data("theme.json"))


class World:
    """트리거 글을 그대로 읽어 돌리는 작은 해석기. 유닛은 (주인, 종류, 로케이션) 이고 스스로 싸우지 않는다."""

    def __init__(self, text, folk, humans):
        self.folk, self.humans = folk, [f"Player {i}" for i in range(1, humans + 1)]
        self.units, self.dead, self.ore, self.score = [], {}, {}, {}
        self.switch, self.clock, self.time, self.said, self.over, self.orders = set(), 0, 0.0, [], {}, []
        self.kills, self.inv, self.hp = {}, set(), []
        self.trigs = []
        for block in re.findall(r"Trigger\((.*?)\)\{\nConditions:\n(.*?)\nActions:\n(.*?)\}", text, re.S):
            split = lambda t: [(m[1], self.args(m[2])) for m in re.finditer(r"\t([A-Z][\w ]*)\((.*)\);\n", t)]
            self.trigs.append([re.findall(r'"([^"]*)"', block[0]), split(block[1]), split(block[2]), set()])

    @staticmethod
    def args(text):
        return [a[1:-1] if a.startswith('"') else int(a) if a.isdigit() else a
                for a in re.findall(r'"(?:[^"\\]|\\.)*"|[^,\s][^,]*', text)]

    def who(self, name, me):
        return [me] if name == ME else self.humans if name == self.folk else [name]

    def has(self, how, have, want):
        return {"At least": have >= want, "At most": have <= want, "Exactly": have == want}[how]

    def match(self, u, who, kind, where):
        return u[0] in who and (kind in ("Any unit", u[1]) or kind == "Men" and u[1] != recipe.NEST_UNIT) \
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
            return self.has(a[-2], sum(self.match(u, self.who(a[0], me), a[1], where) for u in self.units), a[-1])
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
            self.units += [[self.who(a[0], me)[0], a[1], [a[3]]] for _ in range(a[2])]
        elif name == "Remove Unit At Location":
            hit = [u for u in self.units if self.match(u, self.who(a[0], me), a[1], a[3])][:a[2]]
            self.units = [u for u in self.units if not any(u is h for h in hit)]
        elif name == "Move Location":
            for u in self.units:
                u[2] = [w for w in u[2] if w != a[3]]
            hit = next((u for u in self.units if self.match(u, self.who(a[0], me), a[1], a[2])), None)
            if hit:
                hit[2].append(a[3])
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
                    if me in t[0] and me not in t[3] and all(self.ask(n, a, me) for n, a in t[1]):
                        for n, a in t[2]:
                            if n != "Preserve Trigger":
                                self.act(n, a, me)
                        if not any(n == "Preserve Trigger" for n, _ in t[2]):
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


def world(humans=1, setup=None, extra=()):
    tree, wild, rules, theme = parts()
    if setup:
        setup(tree, wild, rules, theme)
        tree = recipe.give_pads(tree)
    recipe.check(tree, wild, rules, theme, STATS)
    text = recipe.triggers(tree, wild, rules, theme, STATS, recipe.Slots())
    text = scmap.TRIGGER_SEP.join([text, *recipe.extra_triggers(list(extra), tree, wild, theme, STATS)])
    w = World(text, theme["forces"]["people"], humans)
    w.units = [["Player 7", recipe.NEST_UNIT, []], ["Player 8", wild["boss"]["unit"], ["den"]]]
    w.unit = {k: recipe.trigger_name(recipe.find_unit(STATS, r["unit"])["name"])
              for k, r in recipe.roles(tree, wild).items()}
    w.tree = {n["id"]: n for n in tree}
    w.loop(3)
    return w


def feed(w, me, node_id, two=None):
    """그 갈래에 필요한 것을 진화 자리에 놓고 돌린다."""
    node = w.tree[node_id]
    needs = node.get("needs") or two
    w.units = [u for u in w.units if u[0] != me or u[1] == recipe.EYE_UNIT]
    for k, n in needs.items():
        w.units += [[me, w.unit[k], [f"pad {node_id}"]] for _ in range(n)]
    w.ore[me] = node["food"]
    w.loop(1)


class Rules(unittest.TestCase):
    def test_start(self):
        for n in range(1, 5):
            w = world(n)
            w.loop(5)
            for i in range(1, n + 1):
                self.assertEqual(w.count(f"Player {i}", w.unit["cell"]), 1)
                self.assertEqual(w.ore[f"Player {i}"], recipe.data("rules.json")["start_food"])
            self.assertFalse(w.over)

    def test_food_matches_kill_score(self):
        w = world()
        for kind in ("plankton", "pincer", "viper", "bat", "centipede", "grub"):
            if not w.count("Player 8", w.unit[kind]):
                w.units.append(["Player 8", w.unit[kind], []])
            w.ore["Player 1"] = 0
            w.kill("Player 1", w.unit[kind])
            w.loop(8)
            self.assertEqual(w.ore["Player 1"], recipe.food_of(recipe.find_unit(STATS, w.unit[kind])), kind)

    def test_clone_doubles(self):
        w = world()
        w.units.append(["Player 1", recipe.SPLIT, []])
        w.loop(1)
        self.assertEqual(w.count("Player 1", recipe.SPLIT), 0)
        self.assertEqual(w.count("Player 1", w.unit["cell"]), 3)

    def test_every_branch(self):
        for nid, node in list(world().tree.items())[1:]:
            pool = list(node.get("needs_two", {}).items())
            for two in [dict((a, b)) for i, a in enumerate(pool) for b in pool[i + 1:]] or [None]:
                w = world()
                feed(w, "Player 1", nid, two)
                self.assertEqual(w.count("Player 1", w.unit[nid]), node["gives"], nid)
                self.assertEqual(w.ore["Player 1"], 0)
                for k in node.get("needs") or two:
                    self.assertEqual(w.count("Player 1", w.unit[k]), 0)

    def test_not_enough_shows_hint_once(self):
        w = world()
        w.units.append(["Player 1", w.unit["cell"], ["pad lizard"]])
        w.ore["Player 1"] = 99
        w.loop(20)
        self.assertEqual(w.count("Player 1", w.unit["lizard"]), 0)
        self.assertEqual(w.ore["Player 1"], 99)
        name = recipe.data("theme.json")["names"]["lizard"]
        self.assertEqual(sum(t.startswith("\\x11" + name) for _, t in w.said), 1)

    def test_limit(self):
        w = world()
        node = w.tree["spider"]
        for _ in range(node["limit"] + 2):
            w.units += [["Player 1", w.unit["cell"], ["pad spider"]] for _ in range(4)]
            w.ore["Player 1"] = 50
            w.loop(1)
        self.assertEqual(w.count("Player 1", w.unit["spider"]), node["limit"])
        self.assertEqual(w.ore["Player 1"], 50)

    def test_rebirth(self):
        w = world()
        w.units = [u for u in w.units if u[1] != w.unit["cell"]]
        secs = recipe.data("rules.json")["rebirth_seconds"]
        w.loop((secs - 1) * recipe.LOOPS)
        self.assertEqual(w.count("Player 1", w.unit["cell"]), 0)
        w.loop(2 * recipe.LOOPS)
        self.assertEqual(w.count("Player 1", w.unit["cell"]), 1)

    def test_wild_fills_and_stops(self):
        for n in (1, 4):
            w = world(n)
            w.loop(200 * recipe.LOOPS)
            wild = recipe.data("creatures.json")
            for g in [*wild["prey"], *wild["hunters"]]:
                self.assertEqual(w.count("Player 8", w.unit[g["id"]]), max(g["count"][n - 1], len(g.get("spots", []))),
                                 g["id"])

    def test_bush(self):
        order = lambda w: [o for o in w.orders if o[2] == "bush 1 out"]
        for small, big, flees in (("cell", None, True), ("lizard", None, True), ("cell", "spider", False),
                                  ("spider", None, False), (None, None, False)):
            w = world()
            w.units.append(["Player 8", w.unit["pincer"], ["bush 1 out"]])
            for k in filter(None, (small, big)):
                w.units.append(["Player 1", w.unit[k], ["bush 1 in", "bush 1 out"]])
            w.loop(12)
            self.assertEqual(bool(order(w)), flees, (small, big))

    def test_king_and_endings(self):
        rules = recipe.data("rules.json")
        w = world()
        self.assertNotIn(recipe.AWAKE, w.switch)
        w.clock = 0
        w.loop(5 * recipe.LOOPS)
        w.clock = 0
        w.loop(5)
        self.assertIn(recipe.AWAKE, w.switch)
        self.assertTrue(any(o[1] == w.unit["king"] and o[3] == "king 1" for o in w.orders))
        for kill, end in (("king", "Victory"), (None, "Defeat")):
            v = copy.deepcopy(w)
            v.kill("Player 1", v.unit["king"]) if kill else v.kill(None, recipe.NEST_UNIT)
            v.loop(recipe.ENDING + 5)
            self.assertEqual(v.over.get("Player 1"), end)
        self.assertGreater(rules["wake_clock"], rules["warn_clock"])

    def test_early_king_kill_wins(self):
        w = world(2)
        w.kill("Player 2", w.unit["king"])
        w.loop(recipe.ENDING + 5)
        self.assertEqual(w.over, {"Player 1": "Victory", "Player 2": "Victory"})

    def test_new_branch_is_one_row(self):
        here = os.path.join(recipe.HERE, "examples")

        def more(tree, wild, rules, theme):
            tree[:] = recipe.add_forms(tree, recipe.load_json(f"{here}/crab.json"))
            theme.update(recipe.merge(theme, recipe.load_json(f"{here}/crab-theme.json")))
        w = world(1, more)
        feed(w, "Player 1", "crab")
        self.assertEqual(w.count("Player 1", w.unit["crab"]), 1)
        feed(w, "Player 1", "mammoth", {"crab": 1, "jelly": 1})
        self.assertEqual(w.count("Player 1", w.unit["mammoth"]), 1)
        feed(w, "Player 1", "wolf")                 # 있던 갈래도 그대로다
        self.assertEqual(w.count("Player 1", w.unit["wolf"]), 3)

    def test_feast_on_top(self):
        """시계 600 에 한 번만 일어나고, 복제와 진화는 그대로다."""
        w = world(2, extra=[os.path.join(recipe.HERE, "examples", "feast.txt")])
        w.time = 10
        w.loop(5)
        grub = w.count("Player 8", w.unit["grub"], "feast")
        self.assertEqual(grub, 0)
        w.clock = 600
        w.loop(20)
        self.assertEqual(w.count("Player 8", w.unit["grub"], "feast"), 3)
        self.assertEqual(w.heard("Player 2", "풀밭 가운데"), 1)
        feed(w, "Player 1", "lizard")
        self.assertEqual(w.count("Player 1", w.unit["lizard"]), 3)

    def test_notes_name_the_right_slots(self):
        slots = recipe.Slots()
        recipe.triggers(*parts(), STATS, slots)
        with open(os.path.join(recipe.HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        self.assertIn(f"앞에서부터 {len(slots.names)}칸", notes)
        self.assertIn(f'"{slots["state"]}", Exactly, 1', notes)
        self.assertIn(recipe.SLOTS[-1], notes)

    def test_bad_units_are_refused(self):
        for pair in ("cell=Zerg Zergling", "wolf=Zerg Mutalisk", "king=Warbringer (Reaver)", "bat=Zerg Queen",
                     "wolf=Zerg Zergling", "viper=Protoss Dark Templar", "rhino=Zerg Hatchery"):
            tree, wild, rules, theme = parts()
            tree, wild = recipe.apply_units(tree, wild, [pair])
            with self.assertRaises(ValueError, msg=pair):
                recipe.check(tree, wild, rules, theme, STATS)

    def test_josa(self):
        self.assertEqual(recipe.fill("{a|이} {b|이} {a|을} {b|로} {c|로}", a="늑대", b="왕", c="알"), "늑대가 왕이 늑대를 왕으로 알로")


def marked(value, tag="◆"):
    if isinstance(value, str):
        return re.sub(r"[가-힣]+", lambda m: tag + tag.join(m[0]), value)
    if isinstance(value, dict):
        return {k: marked(v) for k, v in value.items()}
    return [marked(v) for v in value]


class Maps(unittest.TestCase):
    """맵을 실제로 만들어 본다."""

    def make(self, *args):
        path = os.path.join(self.dir.name, "m.scx")
        self.assertEqual(recipe.main([path, *args]), 0)
        return scmap.Cli(path)

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def test_theme_and_ground(self):
        """표시를 붙인 테마로 만들면 표시 없는 한글이 없고, 자리마다 걸어서 갈 수 있다."""
        theme = os.path.join(self.dir.name, "t.json")
        with open(theme, "w", encoding="utf-8") as f:
            json.dump(marked(recipe.data("theme.json")), f, ensure_ascii=False)
        cli = self.make("--theme", theme)
        text = cli.run("string", "list", cli.path) + cli.trigger_text()
        body = "\n".join(line for line in text.splitlines() if not re.match(r"\s*문자열 \d+개", line))
        loose = [m[0] for m in re.finditer(r"(?<!◆)[가-힣]", body)
                 if body[m.start() - 1:m.start()] != "◆"]
        # 받침에 맞춰 붙는 조사는 코드가 고르므로 표시가 없다
        self.assertLessEqual(set(loose), set("이가을를은는과와으로"), loose[:20])
        self.assertTrue(cli.roundtrip())
        grid = scmap.walk_grid(cli, terrain.TILESET, 0, 0, terrain.SIZE, terrain.SIZE)
        tree, wild, _, _ = parts()
        spots = [recipe.NEST, *recipe.BUSHES, *recipe.SPARE_PADS, wild["boss"]["den"], *wild["boss"]["route"],
                 *(n["pad"] for n in tree[1:]), *(s for g in wild["prey"] for s in g["spots"]),
                 *(s for h in wild["hunters"] if h["id"] != "bat" for s in h["route"]),
                 *((recipe.SPAWN[0] - 9 + 6 * i, recipe.SPAWN[1]) for i in range(4))]
        home = scmap._components(grid, [(x * 4 + 2, y * 4 + 2) for x, y in [recipe.SPAWN, *spots]])
        self.assertEqual([s for s, c in zip(spots, home[1:]) if c != home[0] or c < 0], [])

    def test_added_on_top(self):
        """갈래를 하나 더하고 추가 트리거를 얹어도 앞부분 트리거는 그대로다."""
        here = os.path.join(recipe.HERE, "examples")
        tree, wild, rules, theme = parts()
        plain = recipe.triggers(tree, wild, rules, theme, STATS, recipe.Slots())
        more = recipe.triggers(recipe.give_pads(recipe.add_forms(tree, recipe.load_json(f"{here}/crab.json"))), wild,
                               rules, recipe.merge(theme, recipe.load_json(f"{here}/crab-theme.json")), STATS,
                               recipe.Slots())
        # 달라지는 것은 매머드 재료 안내와 다음 자리를 미니맵에 찍는 줄뿐이다
        cut = lambda s: {re.sub(r"\tMinimap Ping.*\n", "", b) for b in s.split(scmap.TRIGGER_SEP)}
        gone = [b for b in cut(plain) - cut(more) if "pad mammoth" not in b]
        self.assertEqual(gone, [])
        cli = self.make("--add-form", f"{here}/crab.json", "--theme", f"{here}/crab-theme.json",
                        "--extra-triggers", f"{here}/feast.txt", "--extra-objects", f"{here}/feast.json")
        text = cli.trigger_text()
        self.assertIn('"feast"', text)
        self.assertIn('"pad crab"', text)
        count = lambda t: len(re.findall(r"^Trigger\(", t, re.M))
        self.assertGreater(count(text), count(plain))
        self.assertTrue(cli.roundtrip())


if __name__ == "__main__":
    unittest.main()
