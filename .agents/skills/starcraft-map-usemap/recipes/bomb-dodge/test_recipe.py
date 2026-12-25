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
import design
import lane
import recipe
from design import ACTIONS, LOCATIONS, Design, Refused
from sketch import Sketch, turn

EXAMPLES = Path(__file__).resolve().parent / "examples"
SPIRAL, CLIMB = (Design.load(str(EXAMPLES / f"{name}.json")) for name in ("spiral", "climb"))
CHASER, PRIZE = ((EXAMPLES / f"{name}.txt").read_text(encoding="utf-8") for name in ("chaser", "prize"))
MORE = json.loads((EXAMPLES / "prize.json").read_text(encoding="utf-8"))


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
    floor = {(x, y) for x in range(-4, width + 4) for y in range(height)
             if not 0 <= x < width or rows[y][x] != " "}
    waves = [([(x, y) for y, row in enumerate(rows) for x, c in enumerate(row) if c in groups], wait)
             for groups, wait in steps]
    return course.measure(floor, {p for p in floor if p[0] < 0}, {p for p in floor if p[0] >= width}, waves, runner)


class Meter(unittest.TestCase):
    """재는 자가 맞는지 답을 아는 그림으로 본다."""

    def test_empty_field_is_free(self):
        m = strip(["........"], [("1", 1000)])
        self.assertEqual(m["dash"], 1)
        self.assertLess(m["ratio"], 1.1)

    def test_wall_that_never_stops_cannot_be_crossed(self):
        self.assertEqual(strip(["...11..."], [("1", 84)])["slack"], -1)

    def test_one_cell_going_off_at_once_is_no_obstacle(self):
        self.assertGreater(strip(["...1...."], [("1", 1500)])["dash"], .6)

    def test_pockets_are_an_obstacle(self):
        m = strip(["2 2 2", "11111"], [("1", 670), ("2", 670)])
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
        self.assertFalse({v for v in a.text.values() if v and isinstance(v, str)} & set(map(str, b.text.values())))

    def test_they_are_what_their_sketches_draw(self):
        for name in ("spiral", "climb"):
            before = (EXAMPLES / f"{name}.json").read_bytes()
            subprocess.run([sys.executable, str(EXAMPLES / f"{name}.py")], check=True)
            self.assertEqual((EXAMPLES / f"{name}.json").read_bytes(), before)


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
        x, y = min(p for p, _ in SPIRAL.cells(2))
        self.refused("끊겼", SPIRAL, map=redraw(SPIRAL, {(x + 3, y): " "}))

    def test_every_kind_of_fault_is_told_at_once(self):
        """글이 틀렸다고 난이도 문제를 숨기지 않는다. 종류마다 고칠 칸을 적는다."""
        text = {**CLIMB.text, "win": ""}
        with self.assertRaises(Refused) as caught:
            CLIMB.changed(text=text, lives=[30] * 6, beacons={"I": 1, "M": 2, "P": 2}).check()
        for kind in ("[글: text", "[원본의 핵심: map", "[난이도: stages"):
            self.assertIn(kind, str(caught.exception))

    def test_shortcut(self):
        x, y, _, h = SPIRAL.pad(1)
        below = next(j for j in range(y + h, SPIRAL.height) if SPIRAL.at.get((x, j), " ").isupper())
        self.refused("건너뛰는 길", SPIRAL, map=redraw(SPIRAL, {(x, j): "." for j in range(y + h, below)}))

    def test_too_easy(self):
        self.refused("박자를 안 보고 달려도", SPIRAL, stages=self.steps(SPIRAL, lambda w: round(w * 1.2)))
        self.refused("너무 쉽습니다", lives=[30] * 6)

    def test_cannot_be_cleared(self):
        self.refused("건널 수 없습니다", stages=self.steps(CLIMB, lambda w: 84))
        self.refused("너무 어렵습니다", SPIRAL, lives=[0] * 6)
        SPIRAL.changed(lives=[0] * 6, asked=["hard"]).check()

    def test_core_of_the_original(self):
        """원본의 핵심을 벗어나면 거절하고, 사용자가 바꿔 달라고 한 것(asked)만 푼다."""
        x, y = min(p for p, _ in CLIMB.cells(1))
        wide = redraw(CLIMB, {(x + i, y + 1): CLIMB.at[x + i, y] for i in range(7)})
        self.refused("두 칸 너비", map=wide)
        self.refused("비콘이 없습니다", beacons={"I": 1, "M": 2, "P": 2})
        self.refused("마리 수가", beacons={"E": 2, "I": 1, "M": 1, "P": 1})
        self.refused("asked 에 적을 수", asked=["boss"])
        for name, why, change in (("lane", "두 칸 너비", {"map": wide}),
                                  ("beacons", "비콘이 없습니다", {"beacons": {"I": 1, "M": 2, "P": 2}})):
            try:
                CLIMB.changed(asked=[name], **change).check()
            except Refused as e:
                self.assertFalse([f for f in e.faults if why in f])

    def test_unreadable_floor(self):
        self.refused("색이 비슷합니다", floor={"pad": "Dirt", "bomb": "High Dirt"})
        for tileset, void, pad, bomb in (("space", "Space", "High Plating", "Low Platform"), ("badlands", "Water", "Structure", "Asphalt")):
            self.refused("묻힙니다", tileset=tileset, void=void, floor={"pad": pad, "bomb": bomb}, scenery={c: pad for c in CLIMB.raw["scenery"]})

    def test_floor_pairs_in_the_notes_pass(self):
        notes = (EXAMPLES.parent / "NOTES.md").read_text(encoding="utf-8")
        table = notes.split("`void` 에 묻혀서")[1].split("색 차이는")[0]
        for name in design.TILESETS:
            row = re.search(rf"(?m)^  \| {name} \| (.*?) \|", table)[1]
            pairs = re.findall(r"([A-Z][A-Za-z ]+) / ([A-Z][A-Za-z ]+) \(\d+, \d+\)", row)
            self.assertGreaterEqual(len(pairs), 2, name)
            for pad, bomb in pairs:
                d = CLIMB.changed(tileset=name, void=design.VOIDS[name][0], floor={"pad": pad, "bomb": bomb}, scenery={"a": pad})
                d.faults = []
                d.check_floor()
                self.assertEqual(d.faults, [], (name, pad, bomb))

    def test_same_lanes_over_and_over(self):
        """흔한 모양을 뒤집고 돌려 놓아도, 예시의 길을 가져와도 센다."""
        square = {(0, 0), (1, 0), (2, 0), (2, 1)}
        for way in lane.WAYS:
            self.assertEqual(lane.differ(square, {way(x + 5, y - 3) for x, y in square}), 0)
        self.assertEqual(lane.differ({(0, 0), (1, 0), (2, 0)}, {(0, y) for y in range(7)}), 0)
        s = Sketch(64, 96, "ice", CLIMB.raw["scenery"])
        s.start(4, 4, (6, 4))
        common = [rows.split("/") for rows in list(lane.COMMON.values())[:5]]
        for i, way in enumerate(["right"] * 4 + ["down"] + ["left"] * 4 + ["down"] + ["right"] * 4 + ["down"] + ["left"] * 3):
            s.go(way, f"길 {i}", common[i % 5], [f"rock {c} 590" for c in sorted(set("".join(common[i % 5])) - {" "})], (6, 4))
        self.refused("폭탄 길 18개가 이미 있는 모양", map=s.rows(), stages=s.stages)
        self.refused("한 맵 안에서 폭탄 길 14개", map=s.rows(), stages=s.stages)

    def test_too_easy_for_a_crowd(self):
        """혼자는 알맞아도 여럿이면 너무 쉬운 설계를 거절하고, 그래도 잰 표는 준다."""
        with self.assertRaises(Refused) as caught:
            CLIMB.changed(stages=self.steps(CLIMB, lambda w: round(w * 1.1))).check()
        self.assertTrue(any(f.startswith("4명") and "너무 쉽습니다" in f for f in caught.exception.faults))
        self.assertEqual(sorted(caught.exception.found["odds"]), [1, 2, 3, 4, 5, 6])
        CLIMB.changed(stages=self.steps(CLIMB, lambda w: round(w * 1.1)), asked=["easy"]).check()

    def test_unwalkable_ground(self):
        """못 걷는 지형을 바닥이나 장식에 적으면 그 칸과 쓸 수 있는 지형을 알려 준다."""
        self.refused("floor.bomb 의 'Water'", floor={"pad": "Snow", "bomb": "Water"})
        self.refused("floor.pad 의 'High Water'", floor={"pad": "High Water", "bomb": "Ice"})
        first = min(CLIMB.raw["scenery"])
        self.refused(f"scenery.{first} 의 'Water'", scenery={**CLIMB.raw["scenery"], first: "Water"})

    def test_notes_list_every_usable_ground(self):
        notes = (EXAMPLES.parent / "NOTES.md").read_text(encoding="utf-8")
        for i, name in enumerate(design.TILESETS):
            row = next(line for line in notes.splitlines() if line.startswith(f"  | {name} | `{design.VOIDS[name][0]}`"))
            for ground in recipe.scmap.terrain_types_table(i):
                if ground not in design.VOIDS[name]:
                    self.assertRegex(row, rf"(?:[|/,] ){re.escape(ground)}(?:,| \*\*)")

    def test_bare_or_leaking_ground(self):
        self.refused("장식 지형이 두 종류", scenery={}, map=[re.sub("[a-z]", " ", row) for row in CLIMB.rows])
        x, y, _, h = CLIMB.pad(1)
        self.refused("너무 가깝습니다", map=redraw(CLIMB, {(x, y + h): "a"}))
        self.refused("걸을 수 있거나", void="Snow")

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
                      {"rock": "Zerg Zergling"}):
            with self.subTest(units=units), self.assertRaises(Refused):
                CLIMB.changed(units={**CLIMB.units, **units}).check()


class Drawing(unittest.TestCase):
    def test_lane_tool_tells_shape_and_beat(self):
        def run(*args):
            return subprocess.run([sys.executable, str(EXAMPLES.parent / "lane.py"), *args], capture_output=True, text=True).stdout
        self.assertIn("흔한 모양입니다: 주머니 건너뛰기", run("2 2 2/11111", "1 2"))
        self.assertIn("두 칸 너비", run("111/222", "1 2"))
        self.assertRegex(run("1111  / 2 1  /   122", "1 2"), r"756 +84 +9%")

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

    def test_bombs_are_allies_before_the_first_one(self):
        """마린이 폭탄을 보고 멈추지 않도록 양쪽이 동맹이 된 다음에 첫 폭탄이 나온다."""
        found = blocks(recipe.triggers(SPIRAL))
        always = [b for b in found if re.search(r"Conditions:\s*Always\(\);\s*Actions", b)]
        self.assertTrue(any(b.startswith('Trigger("Player 8")') and "Ally" in b for b in always))
        self.assertTrue(any('"Player 6"' in b.split(")")[0] and 'Set Alliance Status("Player 8", Ally)' in b for b in always))
        [opens] = [b for b in found if 'Set Switch("Switch1", set)' in b]
        self.assertGreaterEqual(int(re.search(r"Elapsed Time\(At least, (\d+)\)", opens)[1]), 3)
        for b in found:
            if 'Create Unit("Current Player", "Zerg Scourge"' in b or 'Create Unit("Player 8"' in b:
                self.assertIn("Switch(", b)

    def test_prize_sits_at_a_dead_end(self):
        spot = MORE["locations"][0]
        x, y = spot["x"], spot["y"]
        cells = {p for p, _ in SPIRAL.cells(13)}
        self.assertIn((x, y), cells)
        self.assertEqual(sum(p in cells or p in SPIRAL.path_tiles for p in design.near4(x, y)), 1)

    def test_beacons_bring_everyone_back(self):
        text = recipe.triggers(CLIMB)
        found = re.findall(r'Command\("Current Player", "Zerg Zergling", Exactly, (\d)\);\s*Actions:\s*'
                           r'Create Unit\("Current Player", "Zerg Zergling", (\d), "entry (\d+)"\)', text)
        self.assertEqual(found, [("0", "1", "5"), ("0", "1", "9"), ("0", "2", "13"), ("1", "1", "13"), ("0", "2", "16"), ("1", "1", "16")])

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
        a = {"unit": [], "beat": [], "asked": [], "lives": None, "players": None}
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
        self.change(SPIRAL, "unit", "runner=Terran Marine", "beat", "fit").check()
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
        x, y, w, h = SPIRAL.pad(1)
        more = MORE | {"units": [{"unit": "Protoss Beacon", "x": x + w / 2, "y": y + h / 2, "owner": 12}]}
        made = self.make(SPIRAL, extra=extra, more=more)
        self.same_triggers(made, recipe.triggers(SPIRAL, 1, extra))
        self.same_places(made, recipe.locations(SPIRAL, 1) + [("prize", MORE["locations"][0]["x"], MORE["locations"][0]["y"], 1, 1)])
        self.assertEqual(sum(u["type_name"] == "Protoss Beacon" for u in made.units()), 1)
        self.nothing_open(made)

    def test_refused_design_can_still_be_looked_at(self):
        """끊긴 길도 눈으로 볼 수 있게 지형만 남긴다. 놀 수 있는 맵으로 남기지는 않는다."""
        raw = {**SPIRAL.raw, "map": redraw(SPIRAL, {min(p for p, _ in SPIRAL.cells(2)): " "})}
        with tempfile.TemporaryDirectory() as folder:
            design, out = Path(folder) / "a.json", Path(folder) / "a.scx"
            design.write_text(json.dumps(raw), encoding="utf-8")
            done = subprocess.run([sys.executable, str(EXAMPLES.parent / "recipe.py"), "--design", str(design), str(out),
                                   "--draft"], capture_output=True, text=True)
            self.assertEqual(done.returncode, 1)
            self.assertIn("끊겼", done.stderr)
            self.assertFalse(out.exists())
            left = recipe.scmap.Cli(str(out.with_name("a-쓰지마세요.scx")))
            self.assertEqual([u for u in left.units() if u["type_name"] != "Start Location"], [])

    def test_saved_map_that_differs_from_the_design_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "a.scx")
            recipe.build(CLIMB, out)
            m = recipe.Map.__new__(recipe.Map)
            m.cli = recipe.scmap.Cli(out)
            recipe.reread(m, CLIMB, 0, recipe.locations(CLIMB))
            slower = CLIMB.changed(stages=Refusing.steps(self, CLIMB, lambda w: w + 84))
            with self.assertRaisesRegex(ValueError, "설계와 다릅니다"):
                recipe.reread(m, slower, 0, recipe.locations(slower))
            with self.assertRaisesRegex(ValueError, "자리가 설계와"):
                recipe.reread(m, CLIMB, 0, [("없는 곳", 1, 2, 3, 5)])

    def test_ground_that_leaks_is_refused(self):
        d = copy.deepcopy(CLIMB)
        x, y, _, h = d.pad(1)
        d.at.update({(x + i, y + h + j): "a" for i in range(-3, 7) for j in range(3)})    # 검사를 건너뛰고 길 옆에 땅을 붙인다
        with self.assertRaises(Refused) as caught:
            self.make(d)
        self.assertIn("빠져나갈 수 있습니다", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
