#!/usr/bin/env python3
"""python3 test_recipe.py — SPLASH_CLI 와 SC_INSTALL 이 있으면 맵도 만들어 본다."""
import contextlib
import copy
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path

import course
import recipe

UNITS = recipe.load("units.json")
STAGES = recipe.load_stages(None, UNITS)
THEME = recipe.load_theme(None)
EXAMPLES = Path(recipe.HERE) / "examples"
CHASER, PRIZE = ((EXAMPLES / f"{name}.txt").read_text(encoding="utf-8") for name in ("chaser", "prize"))
MORE = json.loads((EXAMPLES / "prize.json").read_text(encoding="utf-8"))


def script(stages=STAGES, theme=THEME, units=UNITS, over=None, spare=0, extra=""):
    return recipe.triggers(stages, theme, units, over or {}, 5, 2, spare, extra)


def one_more(count=1):
    """9스테이지와 같은 줄을 뒤에 더한 목록."""
    rows = [*STAGES.values(), *[STAGES["9"]] * count]
    return ({str(n): row for n, row in enumerate(rows, 1)},
            dict(THEME, stage_names=THEME["stage_names"] + ["하나 더"] * count))


def marked(value):
    if isinstance(value, list):
        return [marked(v) for v in value]
    return "@" + value if value else value


def blocks(text):
    return [b.strip() for b in text.split("//" + "-" * 65 + "//") if b.strip()]


def played_back(stages, number, spare=0):
    """트리거 글에서 폭탄 순서를 되읽는다. [(칸들, Wait)]. 칸은 로케이션 네모에서 되짚는다."""
    text = script(stages, dict(THEME, stage_names=["x"] * len(stages)), spare=spare)
    body = next(b for b in blocks(text) if f'Comment("bombs {number}")' in b)
    where = {recipe.tile_of(number, r, c): (r, c) for r in range(4) for c in range(8)}
    box = {name: [where[tx, ty] for tx in range(x, x + w) for ty in range(y, y + h)]
           for name, x, y, w, h in recipe.locations(stages, spare) if name.startswith(f"bomb {number}-")}
    steps, made, killed = [], [], []
    for line in body.splitlines():
        name = re.search(r'"(bomb [\d-]+)"', line)
        if "Create Unit(" in line:
            assert not killed, "만들기가 끝난 뒤에 죽여야 한다"
            assert f", {len(box[name[1]])}, " in line
            made += box[name[1]]
        elif "Kill Unit At Location(" in line:
            killed += box[name[1]]
        elif "Wait(" in line:
            assert made == killed
            steps.append((sorted(made), int(re.search(r"Wait\((\d+)\)", line)[1])))
            made, killed = [], []
    return steps


def pictures(row):
    return [(course.cells(s["cells"]), s["wait"]) for s in row["steps"]]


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
        for n, row in STAGES.items():
            with self.subTest(stage=n):
                m = course.measure(row["steps"], UNITS["runner"])
                self.assertGreaterEqual(m["slack_ms"], 84)
                self.assertLessEqual(m["dash"], .45 if int(n) <= 2 else .20)

    def test_running_blind_never_wins(self):
        dash = [course.measure(row["steps"], UNITS["runner"])["dash"] for row in STAGES.values()]
        for people in (1, 6):
            self.assertEqual(course.clear(dash, [True] * 12, 5, 2, people), 0)

    def test_clear_counts_lives(self):
        self.assertAlmostEqual(course.clear([.5], [False], 0, 0, 1), .5)
        self.assertAlmostEqual(course.clear([.5], [False], 1, 0, 1), .75)
        self.assertAlmostEqual(course.clear([.5, .5], [False, True], 0, 1, 1), .5 * .75)

    def test_path_is_connected_and_reaches_the_goal(self):
        for count in range(1, 16):
            rows = [*STAGES.values(), *STAGES.values()][:count]
            stages = {str(n): row for n, row in enumerate(rows, 1)}
            grid = recipe.terrain(stages)
            seen, todo = {recipe.ENTRIES[0]}, [recipe.ENTRIES[0]]
            while todo:
                x, y = todo.pop()
                for p in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if p not in seen and grid[p[1]][p[0]] != recipe.VOID:
                        seen.add(p)
                        todo.append(p)
            gx, gy, gw, gh = recipe.goal_of(stages)
            self.assertIn((gx, gy), seen)
            self.assertEqual(len(seen), count * 48 + gw * gh)    # 겹치거나 끊긴 곳이 없다

    def test_same_floor_goes_off_together(self):
        grid = recipe.terrain(STAGES)
        for n, row in STAGES.items():
            kind, floor = recipe.kinds(row["steps"]), {}
            for (r, c), when in kind.items():
                x, y = recipe.tile_of(n, r, c)
                floor.setdefault(grid[y][x], set()).add(when)
            self.assertTrue(all(len(v) == 1 for v in floor.values()))
            self.assertEqual(len(floor), len(set(kind.values())))


class Script(unittest.TestCase):
    def test_triggers_play_the_pictures(self):
        for n, row in STAGES.items():
            self.assertEqual(played_back(STAGES, n), pictures(row))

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


class Adding(unittest.TestCase):
    def test_one_more_row_is_one_more_stage(self):
        for count in (1, 3):
            stages, theme = one_more(count)
            for spare in (0, 5):
                self.assertLessEqual(len(recipe.locations(stages, spare)) + spare, recipe.LOCATIONS)
                for n, row in stages.items():
                    self.assertEqual(played_back(stages, n, spare), pictures(row))
            text = script(stages, theme)
            self.assertIn(f'Set Switch("Switch{12 + count}", set)', text)
            self.assertIn("하나 더", text)

    def test_extra_triggers_come_after_and_change_nothing(self):
        plain, both = script(), script(spare=1, extra=CHASER + "\n" + PRIZE)
        self.assertTrue(both.startswith(plain.rstrip()))
        self.assertNotIn("{", both[len(plain):].replace("){", ""))
        self.assertIn('Bring("Current Player", "Terran Marine", "prize"',
                      script(units=dict(UNITS, runner="Terran Marine"), extra=PRIZE))

    def test_bad_lists_are_refused(self):
        def stage(**kw):
            return [{"steps": [{"bomb": "wall", "wait": 400, "cells": [".#......"] * 4, **kw}]}]
        bad = [stage(bomb="runner"), stage(wait=0), stage(cells=["#......."] * 4), stage(cells=[".#......"]),
               [], stage() * 16]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "s.json")
            for rows in bad:
                Path(path).write_text(json.dumps(rows))
                with self.subTest(rows=rows), self.assertRaises(ValueError):
                    recipe.load_stages(path, UNITS)
        with self.assertRaises(ValueError):
            recipe.load_theme(None, 13)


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
        for bad in ("runner=Protoss Dragoon", "runner=Hunter Killer (Hydralisk)", "runner=Fenix (Zealot)",
                    "wall=Terran Bunker", "wall=Zerg Zergling", "boss=Zerg Drone"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                recipe.set_units(dict(UNITS), [bad])
        for bad in ("13=x2", "1=100", "1=x0", "1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                recipe.set_beat(copy.deepcopy(STAGES), bad)


@unittest.skipUnless(os.environ.get("SPLASH_CLI") and os.environ.get("SC_INSTALL"),
                     "SPLASH_CLI 와 SC_INSTALL 이 있어야 맵을 만든다")
class Build(unittest.TestCase):
    def make(self, *args, **kw):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        out = os.path.join(folder.name, "a.scx")
        with contextlib.redirect_stdout(io.StringIO()):
            recipe.build(out, *args, {}, 5, 2, **kw)
        made = recipe.scmap.Cli(out)
        self.assertTrue(made.roundtrip())
        return made

    def same_triggers(self, made, text):
        clean = lambda t: [re.sub(r"\s+", " ", b) for b in re.findall(r"(?ms)^Trigger\(.*?^\}", t)]
        self.assertEqual(clean(made.trigger_text()), clean(text))

    def same_places(self, made, places):
        listed = made.run("location", "list", made.path)
        for name, x, y, w, h in places:
            box = f"({x * 32}, {y * 32}) - ({(x + w) * 32}, {(y + h) * 32})"
            self.assertRegex(listed, re.escape(box) + r"\s+\S+\s+" + re.escape(name) + r"\s*\n")

    def test_saved_map_reads_back_and_holds_only_theme_text(self):
        theme = {key: marked(value) for key, value in THEME.items()}
        made = self.make(STAGES, theme, UNITS)
        self.same_triggers(made, script(theme=theme))
        self.same_places(made, recipe.locations(STAGES))
        lines = made.run("string", "list", made.path, "--limit", "9999").splitlines()
        korean = [line for line in lines if re.match(r"\s*\*?\s*\d+\s.*[가-힣]", line)]
        self.assertGreater(len(korean), 25)
        self.assertEqual([line for line in korean if "@" not in line], [])
        self.nothing_open(made)

    def nothing_open(self, made):
        part = made.path + ".chk"
        made.run("chk", made.path, part)
        raw, at, found = Path(part).read_bytes(), 0, {}
        while at + 8 <= len(raw):
            size = int.from_bytes(raw[at + 4:at + 8], "little")
            found[raw[at:at + 4].decode("latin1")] = raw[at + 8:at + 8 + size]
            at += 8 + size
        units, tech, up = found["PUNI"], found["PTEx"], found["PUPx"]
        self.assertFalse(any(units[:228 * 12]) or any(units[2964:2964 + 228 * 12]))
        self.assertFalse(any(tech[:44 * 24]) or any(tech[1144:1144 + 44 * 12]))
        self.assertFalse(any(up[1464:1464 + 122]))          # 맵 기본값: 최대 0, 시작 0
        self.assertTrue(all(up[1586:1586 + 61 * 12]))       # 모두 맵 기본값을 따른다

    def test_map_with_more_on_top_reads_back(self):
        stages, theme = one_more()
        extra = CHASER + "\n" + PRIZE
        made = self.make(stages, theme, UNITS, extra=extra, more=MORE)
        self.same_triggers(made, script(stages, theme, spare=1, extra=extra))
        self.same_places(made, recipe.locations(stages, 1) + [("prize", 31, 49, 2, 2)])
        self.assertEqual(sum(u["type_name"] == "Protoss Beacon" for u in made.units()), 1)
        self.nothing_open(made)


if __name__ == "__main__":
    unittest.main()
