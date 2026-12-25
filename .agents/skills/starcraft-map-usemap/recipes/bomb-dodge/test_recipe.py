#!/usr/bin/env python3
"""python3 test_recipe.py — SPLASH_CLI 와 SC_INSTALL 이 있으면 맵도 만들어 본다."""
import contextlib
import copy
import io
import os
import re
import tempfile
import unittest

import course
import recipe

STAGES = recipe.load("stages.json")
UNITS = recipe.load("units.json")
THEME = recipe.load_theme(None)


def script(stages=STAGES, theme=THEME, units=UNITS, over=None):
    return recipe.triggers(stages, theme, units, over or {}, 5, 2)


def blocks(text):
    return [b.strip() for b in text.split("//" + "-" * 65 + "//") if b.strip()]


def played_back(text, number):
    """트리거 글에서 폭탄 순서를 되읽는다. [(칸들, Wait)]"""
    body = next(b for b in blocks(text) if f'Comment("bombs {number}")' in b)
    steps, made, killed = [], [], []
    for line in body.splitlines():
        cell = re.search(r'"bomb \d+-(\d)-(\d)"', line)
        if "Create Unit(" in line:
            assert not killed, "만들기가 끝난 뒤에 죽여야 한다"
            made.append((int(cell[1]), int(cell[2])))
        elif "Kill Unit At Location(" in line:
            killed.append((int(cell[1]), int(cell[2])))
        elif "Wait(" in line:
            assert made == killed
            steps.append((made, int(re.search(r"Wait\((\d+)\)", line)[1])))
            made, killed = [], []
    return steps


class Meter(unittest.TestCase):
    """재는 자가 맞는지 답을 아는 그림으로 본다."""

    def test_empty_field_is_free(self):
        m = course.measure([{"wait": 1000, "cells": ["." * 8] * 4}], "Zerg Zergling")
        self.assertEqual(m["dash"], 1)
        self.assertLess(m["ratio"], 1.1)

    def test_wall_that_never_stops_cannot_be_crossed(self):
        wall = {"wait": 84, "cells": ["...##..."] * 4}
        self.assertEqual(course.measure([wall], "Zerg Zergling")["slack"], -1)

    def test_one_line_going_off_at_once_is_no_obstacle(self):
        line = {"wait": 1500, "cells": ["...#...."] * 4}
        self.assertGreater(course.measure([line], "Zerg Zergling")["dash"], .6)


class Course(unittest.TestCase):
    def test_every_stage_can_be_crossed_and_punishes_running(self):
        for n, steps in STAGES.items():
            with self.subTest(stage=n):
                m = course.measure(steps, UNITS["runner"])
                self.assertGreaterEqual(m["slack_ms"], 84)
                self.assertLessEqual(m["dash"], .45 if int(n) <= 2 else .20)

    def test_field_edges_are_safe(self):
        for steps in STAGES.values():
            self.assertFalse({c for _, c in recipe.hot_cells(steps)} & {0, 7})

    def test_path_is_connected_and_reaches_the_goal(self):
        grid = recipe.terrain(STAGES)
        seen, todo = {recipe.ENTRIES[0]}, [recipe.ENTRIES[0]]
        while todo:
            x, y = todo.pop()
            for p in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if p not in seen and grid[p[1]][p[0]] != recipe.VOID:
                    seen.add(p)
                    todo.append(p)
        self.assertIn(recipe.GOAL[:2], seen)
        self.assertEqual(len(seen), 12 * 16 + 12 * 32 + 144)    # 겹치거나 끊긴 곳이 없다


class Script(unittest.TestCase):
    def test_triggers_play_the_pictures(self):
        text = script()
        for n, steps in STAGES.items():
            self.assertEqual(played_back(text, n),
                             [(course.cells(s["cells"]), s["wait"]) for s in steps])

    def test_every_name_a_trigger_uses_is_a_location(self):
        names = {p[0] for p in recipe.locations(STAGES)}
        used = set(re.findall(r'"((?:entry|bomb) [\d-]+|goal)"', script()))
        self.assertEqual({u for u in used if u != "goal"} - names, set())
        self.assertIn("goal", names)

    def test_stage_switch_moves_one_step(self):
        for n in range(2, 13):
            hit = [b for b in blocks(script()) if f'Comment("go to {n}")' in b]
            self.assertEqual(len(hit), 1)
            self.assertIn(f'Set Switch("Switch{n - 1}", clear)', hit[0])
            self.assertIn(f'Set Switch("Switch{n}", set)', hit[0])

    def test_only_the_bomber_and_the_clock_wait(self):
        for b in blocks(script()):
            if "Wait(" in b:
                self.assertRegex(b, r'^Trigger\("Player [78]"\)')


class Options(unittest.TestCase):
    def test_changing_a_unit_leaves_no_old_name(self):
        units = dict(UNITS)
        recipe.set_units(units, ["runner=Terran Marine", "wall=Zerg Hydralisk"])
        text = script(units=units) + recipe.briefing(THEME, units, 2)
        self.assertNotIn("Zerg Zergling", text)
        self.assertNotIn("Terran Firebat", text)

    def test_code_holds_no_player_facing_text(self):
        blank = {k: ["X"] * len(v) if isinstance(v, list) else "X" for k, v in THEME.items()}
        text = script(theme=blank) + recipe.briefing(blank, UNITS, 2)
        self.assertIsNone(re.search("[가-힣]", text))

    def test_bad_choices_are_refused(self):
        for bad in ("runner=Protoss Dragoon", "wall=Terran Bunker", "wall=Zerg Zergling", "boss=Zerg Drone"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                recipe.set_units(dict(UNITS), [bad])
        for bad in ("13=x2", "1=100", "1=x0", "1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                recipe.set_beat(copy.deepcopy(STAGES), bad)


@unittest.skipUnless(os.environ.get("SPLASH_CLI") and os.environ.get("SC_INSTALL"),
                     "SPLASH_CLI 와 SC_INSTALL 이 있어야 맵을 만든다")
class Build(unittest.TestCase):
    def test_saved_map_reads_back(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            out = os.path.join(folder, "a.scx")
            recipe.build(out, STAGES, THEME, UNITS, {}, 5, 2)
            made = recipe.scmap.Cli(out)
            self.assertTrue(made.roundtrip())
            clean = lambda t: [re.sub(r"\s+", " ", b) for b in blocks(t)]
            self.assertEqual(clean(made.trigger_text()), clean(script()))
            listed = made.run("location", "list", out)
            for name, x, y, w, h in recipe.locations(STAGES):
                box = f"({x * 32}, {y * 32}) - ({(x + w) * 32}, {(y + h) * 32})"
                self.assertRegex(listed, re.escape(box) + r"\s+\S+\s+" + re.escape(name) + r"\s*\n")


if __name__ == "__main__":
    unittest.main()
