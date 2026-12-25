#!/usr/bin/env python3
"""python3 test_recipe.py — SPLASH_CLI 와 SC_INSTALL 이 있으면 맵도 만들어 본다."""
import contextlib
import copy
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import course
import recipe
from design import ACTIONS, LOCATIONS, Design, Refused
from sketch import Sketch, turn

EXAMPLES = Path(__file__).resolve().parent / "examples"
SPIRAL, CLIMB = (Design.load(str(EXAMPLES / f"{name}.json")) for name in ("spiral", "climb"))
CHASER, PRIZE = ((EXAMPLES / f"{name}.txt").read_text(encoding="utf-8") for name in ("chaser", "prize"))
MORE = json.loads((EXAMPLES / "prize.json").read_text(encoding="utf-8"))
BEAT = [("1", 500), ("2", 500)]


def blocks(text):
    return [b.strip() for b in text.split("//" + "-" * 65 + "//") if b.strip()]


def marked(value):
    if isinstance(value, list):
        return [marked(v) for v in value]
    return "@" + value if value else value


def redraw(d, change):
    """맵 그림을 고친다. change 는 {(x, y): 글자}."""
    rows = [list(row) for row in d.rows]
    for (x, y), c in change.items():
        rows[y][x] = c
    return ["".join(row) for row in rows]


def played_back(d, n, spare=0):
    """트리거 글에서 폭탄 순서를 되읽는다. [(칸들, Wait)]. 칸은 로케이션 네모에서 되짚는다."""
    body = next(b for b in blocks(recipe.triggers(d, spare)) if f'Comment("bombs {n}")' in b)
    box = {name: [(tx, ty) for tx in range(x, x + w) for ty in range(y, y + h)]
           for name, x, y, w, h in recipe.locations(d, spare)}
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


def strip(rows, steps, runner="Zerg Zergling"):
    """안전지대 사이에 그림 하나를 놓고 잰다."""
    width, height = len(rows[0]), len(rows)
    floor = {(x, y) for x in range(-4, width + 4) for y in range(height)}
    waves = [([(x, y) for y, row in enumerate(rows) for x, c in enumerate(row) if c in groups], wait)
             for groups, wait in steps]
    return course.measure(floor, {p for p in floor if p[0] < 0}, {p for p in floor if p[0] >= width}, waves, runner)


class Meter(unittest.TestCase):
    """재는 자가 맞는지 답을 아는 그림으로 본다."""

    def test_empty_field_is_free(self):
        m = strip(["........"] * 4, [("1", 1000)])
        self.assertEqual(m["dash"], 1)
        self.assertLess(m["ratio"], 1.1)

    def test_wall_that_never_stops_cannot_be_crossed(self):
        self.assertEqual(strip(["...11..."] * 4, [("1", 84)])["slack"], -1)

    def test_one_line_going_off_at_once_is_no_obstacle(self):
        self.assertGreater(strip(["...1...."] * 4, [("1", 1500)])["dash"], .6)

    def test_two_lines_in_turn_are_an_obstacle(self):
        m = strip([".11..22."] * 4, BEAT)
        self.assertGreaterEqual(m["slack"], 1)
        self.assertLess(m["dash"], .25)

    def test_clear_counts_bodies(self):
        self.assertAlmostEqual(course.clear([.5], [0], 0, 1, True), .5)
        self.assertAlmostEqual(course.clear([.5], [0], 1, 1, True), .75)
        self.assertAlmostEqual(course.clear([.5], [0], 0, 2, False), .75)
        self.assertAlmostEqual(course.clear([.5, .5], [0, 2], 0, 1, False), .5 * .75)
        self.assertAlmostEqual(course.clear([.5, .5], [0, 1], 0, 2, False), .75 * .75)    # 비콘에서 모두 되살아난다


class Examples(unittest.TestCase):
    def test_both_pass_and_can_be_lost(self):
        for d in (SPIRAL, CLIMB):
            odds = d.check()["odds"]
            self.assertEqual(sorted(odds), [1, 2, 3, 4, 5, 6])
            for people, row in odds.items():
                with self.subTest(title=d.text["title"], people=people):
                    self.assertLess(row["blind"], .01)
                    self.assertGreater(row["in_turn"][100], .8)
                    self.assertLess(row["in_turn"][300], .97)

    def test_they_are_different_maps(self):
        a, b = SPIRAL, CLIMB
        self.assertNotEqual((a.width, a.height, a.raw["tileset"]), (b.width, b.height, b.raw["tileset"]))
        self.assertLess(len(a.path_tiles & b.path_tiles) / len(a.path_tiles | b.path_tiles), .3)
        self.assertFalse(set(a.names.values()) & set(b.names.values()))
        self.assertFalse({v for v in a.text.values() if isinstance(v, str)} & set(map(str, b.text.values())))

    def test_climb_is_what_its_sketch_draws(self):
        before = (EXAMPLES / "climb.json").read_bytes()
        subprocess.run([sys.executable, str(EXAMPLES / "climb.py")], check=True)
        self.assertEqual((EXAMPLES / "climb.json").read_bytes(), before)


class Refusing(unittest.TestCase):
    """일부러 망친 설계는 까닭과 함께 거절한다."""

    def refused(self, why, base=CLIMB, **values):
        with self.assertRaises(Refused) as caught:
            base.changed(**values).check()
        self.assertTrue(any(why in fault for fault in caught.exception.faults), caught.exception.faults)

    def steps(self, d, change):
        """모든 걸음의 기다리는 시간을 바꾼다."""
        rows = copy.deepcopy(d.raw["stages"])
        for row in rows:
            row["steps"] = [f"{s.rsplit(' ', 1)[0]} {change(int(s.rsplit(' ', 1)[1]))}" for s in row["steps"]]
        return rows

    def test_no_design_means_no_map(self):
        done = subprocess.run([sys.executable, str(EXAMPLES.parent / "recipe.py"), "x.scx"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("설계 파일이 필요합니다", done.stderr)
        self.assertFalse(Path("x.scx").exists())

    def test_cut_path(self):
        x, y, w, _ = SPIRAL.pad(2)
        self.refused("끊겼", SPIRAL, map=redraw(SPIRAL, {(x + w, y + j): " " for j in range(4)}))

    def test_shortcut_and_side_door(self):
        x, y, w, h = SPIRAL.pad(1)
        # 출발점에서 아래로 K 앞까지 내려가는 지름길
        self.refused("건너뛰는 길", SPIRAL, map=redraw(SPIRAL, {(x, j): "." for j in range(y + h, SPIRAL.pad(12)[1])}))

    def test_too_easy(self):
        self.refused("박자를 안 보고 달려도", stages=self.steps(CLIMB, lambda w: round(w * 1.45)))
        self.refused("너무 쉽습니다", lives=[30] * 6)

    def test_cannot_be_cleared(self):
        self.refused("건널 수 없습니다", stages=self.steps(CLIMB, lambda w: 84))
        self.refused("너무 어렵습니다", SPIRAL, lives=[0] * 6)

    def test_fork_with_a_dead_side(self):
        rows = copy.deepcopy(CLIMB.raw["stages"])
        rows[3]["steps"][3] = "snow 1 620"      # 위쪽 길의 세 줄짜리 무리가 두 배로 자주 터진다
        self.refused("갈림길 가운데 (18, 56)", stages=rows)

    def test_waiting_too_long(self):
        self.refused("구경만", beacons={"H": 2})

    def test_unreadable_floor(self):
        self.refused("색이 비슷합니다", floor={**CLIMB.raw["floor"], "2": "High Dirt", "3": "Dirt"})

    def test_bare_or_leaking_ground(self):
        self.refused("장식 지형이 두 종류", scenery={}, map=[re.sub("[a-z]", " ", row) for row in CLIMB.rows])
        self.refused("너무 가깝습니다", map=redraw(CLIMB, {(27, 84): "a"}))
        self.refused("걸을 수 있거나", void="Snow")

    def test_bomb_next_to_a_pad(self):
        x, y, w, _ = CLIMB.pad(4)
        self.refused("안전지대에 붙었습니다", map=redraw(CLIMB, {(x + w, y): "1"}))

    def test_text(self):
        text = CLIMB.text
        for why, change in (("비었습니다", {"win": " "}), ("줄이세요", {"lose": "가" * 41}), ("조사", {"out": "폭탄을(를) 피하세요"}),
                            ("넣을 값", {"stage": "{n}"}), ("못 적는 글자", {"win": "🎉"}), ("모르는 칸", {"shop": "상점"}),
                            ("그대로 있습니다", {"welcome": SPIRAL.text["welcome"]})):
            with self.subTest(why=why):
                self.refused(why, text={**text, **change})

    def test_copied_example(self):
        with self.assertRaises(Refused) as caught:
            Design({**copy.deepcopy(CLIMB.raw), "players": 6}, "내설계.json").check()
        self.assertTrue(all("예시 climb" in fault for fault in caught.exception.faults))
        self.assertGreaterEqual(len(caught.exception.faults), 3)

    def test_units(self):
        for units in ({"runner": "Protoss Dragoon"}, {"runner": "Fenix (Zealot)"}, {"rock": "Terran Bunker"},
                      {"rock": "Terran Marine"}):
            with self.subTest(units=units), self.assertRaises(Refused):
                CLIMB.changed(units={**CLIMB.units, **units}).check()


class Drawing(unittest.TestCase):
    def test_turn(self):
        self.assertEqual(turn(["12.", "34."], "left"), [".21", ".43"])
        self.assertEqual(turn(["12.", "34."], "down"), ["13", "24", ".."])
        self.assertEqual(turn(["12.", "34."], "up"), ["..", "24", "13"])

    def test_no_drawing_over_the_path(self):
        s = Sketch(64, 64, "jungle", {"a": "Dirt"})
        s.pad("A", 10, 10, 6, 6)
        with self.assertRaises(ValueError):
            s.stage("x", 15, 10, ["..11.."], [])
        s.land("a", 13, 13, 30, 30)
        self.assertEqual(s.at[10, 10], "A")
        self.assertNotIn((17, 13), s.at)
        self.assertEqual(s.at[30, 13], "a")


class Script(unittest.TestCase):
    def test_triggers_play_the_pictures(self):
        for d in (SPIRAL, CLIMB):
            for spare in (0, 60):
                places = recipe.locations(d, spare)
                self.assertLessEqual(len(places) + spare, LOCATIONS)
                self.assertEqual(len({p[0] for p in places}), len(places))
                for n in d.steps:
                    self.assertEqual(played_back(d, n, spare), [(sorted(cells), wait) for cells, wait in d.waves(n)])

    def test_triggers_fit_and_name_real_places(self):
        for d in (SPIRAL, CLIMB):
            text = recipe.triggers(d)
            names = {p[0] for p in recipe.locations(d)}
            self.assertEqual(set(re.findall(r'"((?:entry|bomb) [\d-]+|goal)"', re.sub(r"Comment\(.*", "", text))) - names, set())
            for b in blocks(text):
                self.assertLessEqual(b.split("Actions:")[1].count(";\n"), ACTIONS)

    def test_stage_switch_moves_one_step(self):
        text = recipe.triggers(CLIMB)
        for n in range(2, len(CLIMB.steps) + 1):
            [hit] = [b for b in blocks(text) if f'Comment("go to {n}")' in b]
            self.assertIn(f'Set Switch("Switch{n - 1}", clear)', hit)
            self.assertIn(f'Set Switch("Switch{n}", set)', hit)

    def test_beacons_bring_everyone_back(self):
        text = recipe.triggers(CLIMB)
        found = re.findall(r'Command\("Current Player", "Terran Marine", Exactly, (\d)\);\s*Actions:\s*'
                           r'Create Unit\("Current Player", "Terran Marine", (\d), "entry (\d+)"\)', text)
        self.assertEqual(found, [("0", "1", "4"), ("0", "2", "8"), ("1", "1", "8")])

    def test_only_the_bomber_and_the_clock_wait(self):
        for b in blocks(recipe.triggers(SPIRAL)):
            if "Wait(" in b:
                self.assertRegex(b, r'^Trigger\("Player [78]"\)')

    def test_code_holds_no_player_facing_text(self):
        d = copy.deepcopy(CLIMB)
        d.text = {k: ["X"] * len(v) if isinstance(v, list) else "X" for k, v in d.text.items()}
        self.assertIsNone(re.search("[가-힣]", recipe.triggers(d) + recipe.briefing(d)))

    def test_extra_triggers_come_after_and_change_nothing(self):
        plain, both = recipe.triggers(SPIRAL), recipe.triggers(SPIRAL, 0, CHASER + "\n" + PRIZE)
        self.assertTrue(both.startswith(plain.rstrip()))
        self.assertNotIn("{", both[len(plain):].replace("){", ""))


class Options(unittest.TestCase):
    def change(self, d, *args):
        a = {"unit": [], "beat": [], "lives": None, "players": None}
        for key, value in zip(args[::2], args[1::2]):
            a[key] = [value] if isinstance(a[key], list) else value
        return recipe.change(d, type("Args", (), a))

    def test_units_beats_people(self):
        d = self.change(SPIRAL, "unit", "runner=Terran Marine", "beat", "3=x1.5", "lives", "3", "players", 2)
        self.assertNotIn("Zerg Zergling", recipe.triggers(d) + recipe.briefing(d))
        self.assertEqual([w for *_, w in d.steps[3]], [round(w * 1.5) for *_, w in SPIRAL.steps[3]])
        self.assertEqual((d.lives, d.players), ([3, 3], 2))
        self.assertNotIn('"Player 3"', recipe.triggers(d))

    def test_slower_beat_lets_a_marine_through(self):
        self.change(SPIRAL, "unit", "runner=Terran Marine", "beat", "all=x1.4").check()
        with self.assertRaises(Refused):
            self.change(SPIRAL, "unit", "runner=Terran Marine").check()

    def test_bad_choices_are_refused(self):
        for key, bad in (("unit", "boss=Zerg Drone"), ("beat", "99=x2"), ("beat", "1=100"), ("beat", "1"), ("beat", "1=x")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.change(SPIRAL, key, bad)


@unittest.skipUnless(os.environ.get("SPLASH_CLI") and os.environ.get("SC_INSTALL"),
                     "SPLASH_CLI 와 SC_INSTALL 이 있어야 맵을 만든다")
class Build(unittest.TestCase):
    def make(self, d, **kw):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        out = os.path.join(folder.name, "a.scx")
        with contextlib.redirect_stdout(io.StringIO()):
            recipe.build(d, out, **kw)
        made = recipe.scmap.Cli(out)
        self.assertTrue(made.roundtrip())
        return made

    def same_triggers(self, made, text):
        clean = lambda t: [re.sub(r"\s+", " ", b) for b in re.findall(r"(?ms)^Trigger\(.*?^\}", t)]
        self.assertEqual(clean(made.trigger_text()), clean(text))

    def sections(self, made):
        part = made.path + ".chk"
        made.run("chk", made.path, part)
        raw, at, found = Path(part).read_bytes(), 0, {}
        while at + 8 <= len(raw):
            size = int.from_bytes(raw[at + 4:at + 8], "little")
            found[raw[at:at + 4].decode("latin1")] = raw[at + 8:at + 8 + size]
            at += 8 + size
        return found

    def same_places(self, made, places):
        """location list 는 255번째를 빼고 보여 준다. 그래서 저장된 바이트를 본다."""
        raw = self.sections(made)["MRGN"]
        saved = {struct.unpack_from("<4I", raw, at) for at in range(0, len(raw), 20)}
        listed = made.run("location", "list", made.path)
        for name, x, y, w, h in places:
            self.assertIn((x * 32, y * 32, (x + w) * 32, (y + h) * 32), saved, name)
            if name != "prize":
                self.assertRegex(listed, re.escape(name) + r"\s*\n")

    def nothing_open(self, made):
        found = self.sections(made)
        units, tech, up = found["PUNI"], found["PTEx"], found["PUPx"]
        self.assertFalse(any(units[:228 * 12]) or any(units[2964:2964 + 228 * 12]))
        self.assertFalse(any(tech[:44 * 24]) or any(tech[1144:1144 + 44 * 12]))
        self.assertFalse(any(up[1464:1464 + 122]))          # 맵 기본값: 최대 0, 시작 0
        self.assertTrue(all(up[1586:1586 + 61 * 12]))       # 모두 맵 기본값을 따른다

    def test_saved_map_reads_back_and_holds_only_design_text(self):
        d = copy.deepcopy(CLIMB)
        d.text = {key: marked(value) for key, value in d.text.items()}
        d.names = {n: marked(name) for n, name in d.names.items()}
        made = self.make(d)
        self.same_triggers(made, recipe.triggers(d))
        self.same_places(made, recipe.locations(d))
        lines = made.run("string", "list", made.path, "--limit", "9999").splitlines()
        korean = [line for line in lines if re.match(r"\s*\*?\s*\d+\s.*[가-힣]", line)]
        self.assertGreater(len(korean), 25)
        self.assertEqual([line for line in korean if "@" not in line], [])
        self.nothing_open(made)

    def test_map_with_more_on_top_reads_back(self):
        extra = CHASER + "\n" + PRIZE
        made = self.make(SPIRAL, extra=extra, more=MORE)
        self.same_triggers(made, recipe.triggers(SPIRAL, 1, extra))
        self.same_places(made, recipe.locations(SPIRAL, 1) + [("prize", 31, 49, 2, 2)])
        self.assertEqual(sum(u["type_name"] == "Protoss Beacon" for u in made.units()), 1)
        self.nothing_open(made)

    def test_ground_that_leaks_is_refused(self):
        d = copy.deepcopy(CLIMB)
        d.at.update({(x, 84): "a" for x in range(20, 27)})     # 재기 검사를 건너뛰고 길 옆에 땅을 붙인다
        with self.assertRaises(Refused) as caught:
            self.make(d)
        self.assertIn("빠져나갈 수 있습니다", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
