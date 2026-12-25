#!/usr/bin/env python3
"""자체 검사. SPLASH_CLI 와 SC_INSTALL 이 있어야 한다. 맵 두 개를 만들어 2~3분 걸린다.

    python3 test_recipe.py Flow Tasks Settings   # 맵을 만들지 않는 것만. 40초쯤
"""
from __future__ import annotations

import collections
import copy
import os
import re
import subprocess
import sys
import tempfile
import unittest

import recipe
import balance
import rules
import simulate
import terrain
from recipe import scmap

GAME = recipe.load(os.path.join(recipe.DATA, "stages.json"))
UNITS = recipe.load(os.path.join(recipe.DATA, "units.json"))
THEME = recipe.load(os.path.join(recipe.DATA, "theme.json"))
EX = os.path.join(recipe.HERE, "examples")
STATS = recipe.unit_stats()
IDS = [s["id"] for s in GAME["stages"]]


def read(name):
    with open(os.path.join(EX, name), encoding="utf-8") as f:
        return f.read()


def game(edit=None):
    out = copy.deepcopy(GAME)
    if edit:
        edit(out)
    recipe.check_game(out, UNITS)
    return out


def only(*ids):
    return game(lambda g: g.update(stages=[s for s in g["stages"] if s["id"] in ids]))


def logic(g, extra="", theme=THEME):
    return rules.Rules(g, recipe.Theme(theme, g, UNITS)).build(extra)


def fights(w):
    """섬마다 들어간 횟수"""
    return collections.Counter(n for _t, n, phase in w.trail if phase == rules.FIGHT)


def heard(w, key):
    """그 칸의 글이 화면에 나온 횟수. 섬마다 달라지는 부분은 빼고 견준다."""
    text = re.sub(r"\{(lost|title|tip|left|number)\}", "\n", THEME[key]).split("\n")[0]
    text = rules.esc(recipe.Theme(THEME, w.g, UNITS).fill(text, key))
    return sum(said.startswith(text) for _p, said in w.said)


class Flow(unittest.TestCase):
    """트리거를 바퀴마다 돌려 진행과 승패를 본다."""
    text = logic(GAME)

    def test_every_party_reaches_the_end(self):
        for present in ((1,), (3,), (2, 4), (1, 2, 3), (1, 2, 3, 4)):
            w = simulate.play(self.text, GAME, present, seed=sum(present))
            self.assertEqual(set(w.ended.values()), {"Victory"}, present)
            self.assertEqual(len(w.ended), len(present))
            self.assertEqual(fights(w), {n: 1 for n in range(1, 9)})
            self.assertEqual((w.var("supply"), w.var("party")), (GAME["supplies"], len(present)))

    def test_idle_player_loses_after_the_last_supply(self):
        w = simulate.play(self.text, GAME, clumsy=lambda w, n: True)
        self.assertEqual(w.ended, {"Player 1": "Defeat"})
        self.assertEqual(fights(w), {1: GAME["supplies"] + 1})
        self.assertEqual(heard(w, "timeout"), GAME["supplies"] + 1)

    def test_retry_keeps_the_stage_and_clears_the_field(self):
        """섬마다 첫 판은 시간을 넘기고 둘째 판에 깬다. 다시 들어갈 때 앞 판의 것이 남지 않아야 한다."""
        for s in GAME["stages"]:
            g = only(s["id"])
            counts = []

            def hook(w):
                if w.var("phase") == rules.START - 1:
                    counts.append(sorted((u[0], u[1]) for u in w.units))
            w = simulate.play(logic(g), g, (1, 2), clumsy=lambda w, n: len(fights(w)) and fights(w)[1] < 2, hook=hook)
            self.assertEqual((set(w.ended.values()), fights(w)[1]), ({"Victory"}, 2), s["id"])
            self.assertEqual(w.var("supply"), GAME["supplies"] - 1)
            self.assertEqual(counts[0], counts[1], s["id"])

    def test_roster_follows_the_party(self):
        for size in (1, 2, 3, 4):
            seen = {}

            def hook(w):
                if w.var("phase") == rules.START - 1:
                    seen[w.var("stage")] = w
                    s = GAME["stages"][w.var("stage") - 1]
                    for role, counts in s["roster"].items():
                        for p in w.present:
                            self.assertEqual(len(w.find(p, w.unit[role])), counts[size - 1], (s["id"], role))
            simulate.play(self.text, GAME, range(1, size + 1), hook=hook)
            self.assertEqual(len(seen), len(GAME["stages"]))

    def radio(self, pad, when, supplies=2, **kw):
        """무전병을 한 번 발판에 올린다."""
        g = only("kite")
        g["supplies"] = supplies
        did = []

        def hook(w):
            if when(w) and not did:
                did.append((w.clock, len(w.find("Player 1", w.unit["kiter"]))))
                w.find("Player 1", w.unit["radio"])[0][2] = pad
        w = simulate.play(logic(g), g, hook=hook, **kw)
        return w, did

    def test_radio_buys_units_and_time(self):
        w, _ = self.radio("time", lambda w: w.var("phase") == rules.FIGHT and w.var("beat") == 30)
        self.assertEqual((w.var("supply"), heard(w, "time")), (1, 1))
        g = only("kite")
        clocks = []

        def lose_one(w):
            if w.var("phase") == rules.FIGHT and w.var("beat") == 30:
                w.drop("Player 1", w.unit["kiter"], n=1)
                w.find("Player 1", w.unit["radio"])[0][2] = "refill"
            if w.var("phase") == rules.FIGHT and w.var("beat") == 50:
                clocks.append(len(w.find("Player 1", w.unit["kiter"])))
        w = simulate.play(logic(g), g, hook=lose_one)
        self.assertEqual((clocks, w.var("supply"), heard(w, "refill")), ([2], 1, 1))

    def test_radio_refuses_when_broke_or_early(self):
        w, _ = self.radio("refill", lambda w: w.var("phase") == rules.FIGHT and w.var("beat") == 30, supplies=0)
        self.assertEqual((w.var("supply"), heard(w, "no_supply"), heard(w, "refill")), (0, 1, 0))
        w, _ = self.radio("time", lambda w: w.var("phase") == 5)
        self.assertEqual((w.var("supply"), heard(w, "not_now")), (2, 1))

    def test_crate_pays_once_even_after_a_retry(self):
        g = only("kite")

        def hook(w):
            if w.var("phase") == rules.FIGHT and w.var("beat") in (30, 40):
                w.find("Player 1", w.unit["kiter"])[0][2] = "s1 crate"
        w = simulate.play(logic(g), g, clumsy=lambda w, n: fights(w)[1] < 2, hook=hook)
        self.assertEqual((heard(w, "crate"), w.var("supply")), (1, GAME["supplies"] + 1 - 1))

    def test_wiped_out(self):
        for s in GAME["stages"]:
            g = only(s["id"])
            g["supplies"] = 0

            def hook(w):
                if w.var("phase") == rules.FIGHT and w.var("beat") > 30:
                    w.drop("Player 1", w.unit[s["key"]])
            w = simulate.play(logic(g), g, clumsy=lambda w, n: True, hook=hook)
            self.assertEqual((w.ended["Player 1"], heard(w, "wiped"), heard(w, "timeout")), ("Defeat", 1, 0), s["id"])

    def test_supply_is_capped(self):
        g = only("bombs", "kite")
        g["supplies"] = g["supplies_max"]

        def hook(w):
            if w.var("phase") == rules.FIGHT and w.var("beat") == 5:
                w.find("Player 1", "Any unit", f"s{w.var('stage')} start")[0][2] = f"s{w.var('stage')} crate"
        w = simulate.play(logic(g), g, hook=hook)
        self.assertEqual((w.var("supply"), w.stock["Player 1", "ore"]), (g["supplies_max"],) * 2)


class Tasks(unittest.TestCase):
    """과제마다 다른 규칙."""

    def test_bombs_hit_only_marked_cells(self):
        s = next(s for s in GAME["stages"] if s["kind"] == "bombs")
        g = only("bombs")
        vol = ["".join(v) for v in s["volleys"]]
        for cell in (1, 12, 27):
            died = []

            def hook(w):
                if w.var("phase") == rules.FIGHT:
                    for u in w.find("Player 1", w.unit["runner"]):
                        u[2] = f"s1 k{cell}"
                elif w.var("phase") == rules.FAILED and not died:
                    died.append(w.var("beat"))
            simulate.play(logic(g), g, clumsy=lambda w, n: True, hook=hook)
            first = next(i for i, v in enumerate(vol) if v[cell - 1] == "x")
            self.assertAlmostEqual(died[0], first * s["period"] + s["warn"] + 1, delta=2)

    def test_bombs_pattern_is_fair_and_not_skippable(self):
        s = next(s for s in GAME["stages"] if s["kind"] == "bombs")
        cells = rules.bomb_cells(s)
        cols, rows, size = len(s["volleys"][0][0]), len(s["volleys"][0]), s["cell"]
        for v in s["volleys"]:
            for r in range(rows):
                for c in range(cols):
                    near = [v[r + a][c + b] for a, b in ((0, 1), (1, 0), (0, -1), (-1, 0)) if 0 <= r + a < rows and 0 <= c + b < cols]
                    self.assertTrue(v[r][c] == "." or "." in near, "피할 옆 칸이 없다")
        speed, turn = balance.SPEED[GAME["roles"]["runner"]["unit"]], s["period"] * len(s["volleys"])
        for r in range(rows):
            for wait in range(turn):         # 아무 때나 한 줄로 곧장 달려서는 못 지난다
                hit = False
                for t in range(int(cols * size / speed) + 1):
                    k = t + wait
                    if k % s["period"] == s["warn"] and s["volleys"][k // s["period"] % len(s["volleys"])][r][min(cols - 1, int(t * speed / size))] == "x":
                        hit = True
                self.assertTrue(hit, (r, wait))
        self.assertEqual(len(cells), cols * rows)

    def test_memory_punishes_only_wrong_pads(self):
        g = only("memory")
        done = []

        def hook(w):
            if w.var("mode") == 3 and w.var("sub") > 40 and w.var("want") and not done:
                done.append(len(w.find("Player 1", w.unit["crew"])))
                w.find("Player 1", w.unit["crew"])[0][2] = f"s1 pad{w.var('want') % 4 + 1}"
        w = simulate.play(logic(g), g, seed=2, hook=hook, clumsy=lambda w, n: not done and w.var("mode") == 3)
        self.assertEqual((w.ended["Player 1"], heard(w, "wrong"), fights(w)[1]), ("Victory", 1, 1))
        self.assertEqual(len(w.find("Player 1", w.unit["crew"])), done[0] - 1)

    def test_memory_never_repeats_a_pad(self):
        g = only("memory")
        for seed in range(12):
            seen = set()

            def hook(w):
                if w.var("mode") == 2:
                    seen.add(tuple(w.var(m) for m in rules.MEMO))
            simulate.play(logic(g), g, seed=seed, hook=hook)
            self.assertEqual(len(seen), 3)
            for order in seen:
                self.assertTrue(all(1 <= v <= 4 for v in order), order)
                self.assertTrue(all(a != b for a, b in zip(order, order[1:])), order)

    def test_lure_trap_kills_the_bait_too(self):
        g = only("lure")
        left = []

        def hook(w):
            if w.var("phase") == rules.FIGHT and w.var(rules.MEMO[0]) > 120 and w.find(rules.SYSTEM, w.unit["beast"]) and not left:
                w.find("Player 1", w.unit["bait"])[0][2] = "s1 trap1"
                w.find(rules.SYSTEM, w.unit["beast"])[0][2] = "s1 trap1"
                left.append(1)
            elif left and w.var("round") == 1 and len(left) == 1 and not w.var("want"):
                left.append(len(w.find("Player 1", w.unit["bait"])))
        simulate.play(logic(g), g, hook=hook, clumsy=lambda w, n: bool(left))
        self.assertEqual(left, [1, 1])

    def test_hold_needs_every_pad(self):
        g = only("hold")

        def hook(w):
            if w.var("phase") == rules.FIGHT:
                for u in w.find("Player 1", w.unit["holder"]):
                    u[2] = "s1 pad1" if u[2] != "s1 pad2" else u[2]
                w.drop(rules.SYSTEM, w.unit["swarm"])
        w = simulate.play(logic(g), g, hook=hook, clumsy=lambda w, n: True)
        self.assertEqual((w.ended["Player 1"], w.var("round")), ("Defeat", 0))

    def test_ferry_sinks_in_four_orders(self):
        g = only("ferry")
        g["supplies"] = 0
        orders = set()
        for seed in range(24):
            gone = []

            def hook(w):
                if w.var("phase") == rules.FIGHT and w.var("beat") > 1:
                    for i in range(1, 6):
                        if i not in gone and not w.find("Player 1", w.unit["crew"], f"s1 islet{i}"):
                            gone.append(i)
            w = simulate.play(logic(g), g, seed=seed, hook=hook, clumsy=lambda w, n: True)
            self.assertEqual(w.ended["Player 1"], "Defeat")
            orders.add(tuple(gone))
        self.assertEqual(orders, {tuple(i + 1 for i in o) for o in rules.ferry_orders(g["stages"][0])})


class Settings(unittest.TestCase):
    def test_bad_settings_are_explained(self):
        def swap(role, unit):
            return lambda g: g["roles"][role].update(unit=unit)
        for edit, word in ((swap("runner", "Zerg Drone"), "쓸 수 없습니다"), (swap("sneak", "Terran Marine"), "클로킹"),
                           (swap("swarm", "Protoss Zealot"), "능력치"), (lambda g: g.update(retry_cost=0), "보급 값"),
                           (lambda g: g["stages"].append(g["stages"][0]), "같은 id"),
                           (lambda g: g["stages"][0].update(kind="race"), "모르는 과제"),
                           (lambda g: g["stages"][7].update(need=[99] * 4), "need"),
                           (lambda g: g.update(players=5), "1~4")):
            with self.assertRaisesRegex(ValueError, word):
                game(edit)

    def test_cells_do_not_clash(self):
        used = [*rules.VARS.values(), rules.CHARGED, *rules.SPARE]
        self.assertEqual(len(set(used)), len(used))
        roles = {u for row in UNITS["allowed"].values() for u in row} | set(recipe.PADS.values()) | {recipe.WRECK, "Protoss Pylon"}
        self.assertFalse(roles & set(used), "맵에 나오는 유닛의 죽음 수를 값으로 쓴다")

    def test_every_allowed_unit_has_a_speed_or_default(self):
        self.assertEqual(set(UNITS["allowed"]), set(GAME["roles"]))
        self.assertEqual(set(UNITS["why"]), set(GAME["roles"]))
        for row in UNITS["allowed"].values():
            for unit in row:
                self.assertIn(unit, {r["name"] for r in STATS.values()})

    def test_josa(self):
        self.assertEqual([w + recipe.josa(w, "이") for w in ("벌처", "성큰")], ["벌처가", "성큰이"])
        self.assertEqual([w + recipe.josa(w, "으로") for w in ("셔틀", "성큰", "벌처")], ["셔틀로", "성큰으로", "벌처로"])
        self.assertNotRegex(str(THEME), r"을\(를\)|이\(가\)|은\(는\)")

    def test_theme_typo_is_caught(self):
        with self.assertRaisesRegex(ValueError, "모르는 칸"):
            recipe.merge(THEME, {"tilte": "x"})
        with self.assertRaisesRegex(ValueError, "모르는 자리표"):
            logic(GAME, theme=recipe.merge(THEME, {"cleared": "{who} 통과"}))

    def test_added_stage_adds_one_step(self):
        g = game(lambda g: g["stages"].append(recipe.load(os.path.join(EX, "ninth-stage.json"))))
        w = simulate.play(logic(g), g)
        self.assertEqual((w.ended["Player 1"], fights(w)), ("Victory", {n: 1 for n in range(1, 10)}))
        base = simulate.play(logic(GAME), GAME)
        self.assertEqual([x[1:] for x in w.trail[:15]], [x[1:] for x in base.trail[:15]])

    def test_extra_triggers_keep_the_flow(self):
        base = simulate.play(logic(GAME), GAME)
        w = simulate.play(logic(GAME, read("halfway-bonus.triggers")), GAME)
        self.assertEqual((w.trail, w.var("supply")), (base.trail, base.var("supply") + 1))

        def visit(w):
            if w.var("phase") == rules.FIGHT and w.var("beat") in (10, 14):
                w.find("Player 1", w.unit["radio"])[0][2] = "cache"
        w = simulate.play(logic(GAME, read("hidden-cache.triggers")), GAME, hook=visit)
        self.assertEqual((w.trail, w.var("supply")), (base.trail, base.var("supply") + 2))
        with self.assertRaisesRegex(ValueError, "모르는 이름표"):
            logic(GAME, "{{fase}}")

    def test_no_single_trick_wins(self):
        for s in GAME["stages"]:
            name, how = balance.NAIVE[s["kind"]]
            for party in (1, 4):
                res = balance.table({**GAME, "stages": [s]}, STATS, party, "능숙", 8, naive=how, helps=(0,), crates=(False,))
                rate = sum(r[0] for r in res[0][False, 0]) / 8
                # 배 섬은 가라앉는 차례가 넷이라 번호대로 돌아도 가끔 맞는다
                self.assertLessEqual(rate, .8 if s["kind"] == "ferry" else .15, (s["id"], name, party))


class Maps(unittest.TestCase):
    """실제 맵. 만들기가 느려 확인할 것을 두 맵에 나눠 담았다."""

    @staticmethod
    def show(path, *cmd):
        return subprocess.run([scmap.find_cli(), *cmd[:2], path, *cmd[2:]], capture_output=True, text=True, check=True).stdout

    def make(self, tmp, name, g, theme=THEME, extra="", objects=None):
        out = os.path.join(tmp, name)
        recipe.build(out, g, theme, STATS, UNITS, extra, objects)
        return out

    def test_all_text_comes_from_the_theme(self):
        mark = "@@"

        def brand(v):
            if isinstance(v, dict):
                return {k: brand(x) for k, x in v.items()}
            if isinstance(v, list):
                return [brand(x) for x in v]
            return "\n".join(mark + line if line else line for line in v.split("\n"))
        theme = {**brand(THEME), "unit_names": {r: mark + (THEME["unit_names"].get(r) or UNITS["allowed"][r][s["unit"]])
                                                for r, s in GAME["roles"].items()}}
        with tempfile.TemporaryDirectory() as tmp:
            path = self.make(tmp, "marked.scx", GAME, theme)
            text = self.show(path, "string", "list")
            info = self.show(path, "info")
        self.assertIn(mark, text)
        rows = [part for line in text.splitlines() if not line.strip().startswith("문자열 ")
                for part in re.split(r"\s{2,}", line) if re.search("[가-힣]", part)]
        self.assertGreater(len(rows), 60)
        plain = [r for r in rows if mark not in r]
        self.assertEqual(plain, [])
        self.assertIn(mark, info.split("이름")[1].split("\n")[0])

    def test_changed_map_builds(self):
        """섬을 하나 더하고, 유닛을 바꾸고, 트리거와 자리를 얹는다."""
        def edit(g):
            g["stages"].append(recipe.load(os.path.join(EX, "ninth-stage.json")))
            for role, unit in (("kiter", "Protoss Dragoon"), ("ferry", "Terran Dropship"), ("crew", "Terran Medic"),
                               ("guide", "Terran Wraith"), ("beast", "Torrasque (Ultralisk)")):
                g["roles"][role]["unit"] = unit
        g = game(edit)
        with tempfile.TemporaryDirectory() as tmp:
            path = self.make(tmp, "more.scx", g, extra=read("halfway-bonus.triggers") + read("hidden-cache.triggers"),
                             objects=recipe.load(os.path.join(EX, "hidden-cache.json")))
            self.assertIn("128 x 128", self.show(path, "info"))
            text = self.show(path, "location", "list")
        self.assertIn("cache", text)
        self.assertIn("s9 den", text)


if __name__ == "__main__":
    sys.exit(unittest.main())
