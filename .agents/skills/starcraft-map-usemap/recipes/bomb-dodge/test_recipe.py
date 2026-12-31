#!/usr/bin/env python3
"""python3 test_recipe.py — SPLASH_CLI 와 SC_INSTALL 이 있으면 맵도 만들어 본다."""
import contextlib
import copy
import io
import json
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import boss
import course
import design
import lane
import pace
import recipe
from design import ACTIONS, LOCATIONS, Design, Refused, plain
from sketch import Sketch, turn

EXAMPLES = Path(__file__).resolve().parent / "examples"
SPIRAL, CLIMB = (Design.load(str(EXAMPLES / f"{name}.json")) for name in ("spiral", "climb"))
CHASER, PRIZE = ((EXAMPLES / f"{name}.txt").read_text(encoding="utf-8") for name in ("chaser", "prize"))
BOSS = json.loads((EXAMPLES / "boss.json").read_text(encoding="utf-8"))["options"]["boss"]
SPEED = json.loads((EXAMPLES / "speed.json").read_text(encoding="utf-8"))["options"]["eud_speed"]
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

    def test_colors(self):
        """임무 목표는 이기고 지는 법이 색으로 갈리고, 색만 지워 예시를 베낀 글도 걸린다. 색 코드는 길이에 안 센다."""
        text = CLIMB.text
        for why, change in (("색을 넣으세요", {"objectives": plain(text["objectives"])}), ("지는 조건 빨강", {"objectives": text["objectives"].replace("\x06", "\x02")}),
                            ("0x11", {"win": "\x11도착!"}), ("그대로 있습니다", {"welcome": plain(SPIRAL.text["welcome"])})):
            with self.subTest(why=why):
                self.refused(why, text={**text, **change})
        long = CLIMB.changed(text={**text, "lose": "\x06" + "가" * 20 + "\x02" + "나" * 20})
        long.faults = []
        long.check_text()
        self.assertEqual(long.faults, [])

    def test_every_message_has_a_color_and_the_briefing_none(self):
        """게임 안 글은 예시마다 색이 있고, 세 가지를 넘지 않는다. 브리핑과 대기실 글에는 없다."""
        for d in (SPIRAL, with_boss(), with_speed()):
            said = re.findall(r'Display Text Message\(Always Display, "(.*?)"\);', recipe.triggers(d, extra=CHASER + "\n\n" + PRIZE))
            self.assertGreater(len(said), 28)
            for line in said:
                colors = set(re.findall(r"\\x(\d\d)", line))
                self.assertTrue(colors - {"02"}, line)
                self.assertLessEqual(colors, {"02", "03", "04", "06", "07"}, line)
                self.assertLessEqual(len(colors - {"02"}), 3, line)
            self.assertNotIn("\\x", recipe.briefing(d))
            for key in ("title", "description", "force_players", "force_bombs", "runner_name"):
                self.assertEqual(d.text[key], plain(d.text[key]))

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


def with_boss(base=CLIMB, **values):
    """예시 보스를 얹은 설계. 값이 None 이면 그 칸을 뺀다."""
    spec = {k: v for k, v in {**copy.deepcopy(BOSS), **values}.items() if v is not None}
    return base.changed(options={"boss": spec})


class Boss(unittest.TestCase):
    """선택 항목 boss."""

    def refused(self, why, base=CLIMB, **values):
        with self.assertRaises(Refused) as caught:
            with_boss(base, **values).check()
        self.assertTrue(any(why in fault for fault in caught.exception.faults), caught.exception.faults)

    def script(self, d):
        found = {}
        for b in blocks(recipe.triggers(d)):
            if name := re.search(r'Comment\("(.*?)"\)', b):
                found.setdefault(name[1], b)
        return found

    def test_off_leaves_nothing_behind(self):
        for d in (SPIRAL, CLIMB):
            text = recipe.triggers(d)
            for trace in (recipe.OUT, recipe.SLAIN, '"boss', "Modify Unit Hit Points", f'Deaths("{recipe.CLOCK}"'):
                self.assertNotIn(trace, text)
            self.assertNotIn("boss", {p[0] for p in recipe.locations(d)})
            other = d.changed(options={})
            self.assertEqual((recipe.triggers(other), recipe.locations(other), recipe.briefing(other), other.at, other.steps),
                             (text, recipe.locations(d), recipe.briefing(d), d.at, d.steps))

    def test_example_is_worth_hitting_and_leaving(self):
        """서서 때리기만 하면 못 잡고, 치고 빠지면 혼자서도 잡고, 욕심내면 위험하다."""
        plain, found = CLIMB.check()["odds"], with_boss().check()
        fight = found["boss"]
        self.assertFalse(fight["endless"])
        for people, row in fight["people"].items():
            self.assertLessEqual(row["stand"], boss.LIMITS["stand"])
            self.assertGreater(sum(row["after"][200].values()), .9, people)
        self.assertGreaterEqual(boss.worth(fight["best"][200], 200), 2 * fight["stand"])
        self.assertGreaterEqual(fight["one"], boss.LIMITS["one"])
        safe, greedy = fight["visits"][0]["lived"][200], fight["visits"][-1]["lived"][200]
        self.assertGreater(safe, greedy + .1)
        self.assertEqual(plain.keys(), found["odds"].keys())

    def test_bombs_never_reach_the_boss(self):
        d = with_boss()
        x, y = BOSS["at"]
        for name, bx, by, w, h in recipe.locations(d):
            if name.startswith("bomb"):
                self.assertFalse(bx <= x < bx + w and by <= y < by + h, name)
        bombs = {name: b for name, b in self.script(d).items() if name.startswith("bombs")}
        here = bombs[f"bombs {BOSS['stage']}"]
        self.assertIn(f'Switch("{recipe.SLAIN}", not set)', here)
        self.assertNotIn('Kill Unit At Location("All players"', here)
        self.assertEqual(sum(recipe.SLAIN in b for b in bombs.values()), 1)
        self.assertEqual(played_back(d, BOSS["stage"]), [(sorted(cells), wait) for cells, wait in d.waves(BOSS["stage"])])
        for b in blocks(recipe.triggers(d)):
            self.assertLessEqual(b.split("Actions:")[1].count(";\n"), ACTIONS)

    def test_boss_and_bombs_are_allies(self):
        found = self.script(with_boss())
        for one, other in ((recipe.CLOCK, recipe.BOMBER), (recipe.BOMBER, recipe.CLOCK)):
            b = found[f"{other} is an ally"]
            self.assertTrue(b.startswith(f'Trigger("{one}")'))
            self.assertIn("Always()", b)
            self.assertIn(f'Set Alliance Status("{other}", Ally)', b)
        for name in found:      # P7 과 P8 에 Wait 를 더하면 폭탄 박자가 틀어진다
            if "boss" in name or "is an ally" in name:
                self.assertNotIn("Wait(", found[name])

    def test_no_free_hits_from_a_dead_lane(self):
        """앞 스테이지의 폭탄은 꺼져 있다. 거기서 때릴 수 있는 자리면 거절한다."""
        d = with_boss()
        x, y = BOSS["at"]
        shape = d.shape
        d.shape = lambda n: {(x + 2, y - 1)} if n == 12 else shape(n)
        d.faults = []
        d.check_boss()
        self.assertTrue(any("폭탄이 꺼진 스테이지 12" in fault for fault in d.faults), d.faults)

    def test_nobody_passes_before_the_boss_falls(self):
        d, n = with_boss(), BOSS["stage"]
        found, slain = self.script(d), f'Switch("{recipe.SLAIN}", set)'
        self.assertEqual([name for name in found if name.startswith("go to") and slain in found[name]], [f"go to {n + 1}"])
        self.assertNotIn(slain, found["win"])
        back = found["boss first"]
        self.assertIn(f'All, "entry {n + 1}", "entry {n}")', back)
        self.assertIn(f'Switch("{recipe.SLAIN}", not set)', back)
        # 마지막 스테이지에 두면 한 명만 끝에 닿아서는 이기지 못한다
        last = with_boss()
        last.boss = {**last.boss, "stage": len(last.steps)}
        found = self.script(last)
        self.assertIn(slain, found["win"])
        self.assertIn('All, "goal", ', found["boss first"])

    def test_boss_comes_once_and_never_heals(self):
        d = with_boss()
        found = self.script(d)
        order = list(found)
        self.assertLess(order.index("boss is dead"), order.index("boss for 1"))
        percents = []
        for people in range(1, d.players + 1):
            b = found[f"boss for {people}"]
            self.assertNotIn("Preserve Trigger", b)
            self.assertIn(f'Set Switch("{recipe.OUT}", set)', b)
            self.assertIn("Ally)", b)
            percents.append(int(re.search(r"Modify Unit Hit Points\(.*?, (\d+), 0, \"boss\"\)", b)[1]))
        self.assertEqual(percents, [boss.shown(BOSS["hp"], people)[0] for people in range(1, d.players + 1)])
        self.assertEqual(percents[-1], 100)
        self.assertEqual(recipe.triggers(d).count("Modify Unit Hit Points"), d.players)

    def test_broken_options_are_refused(self):
        text = BOSS["text"]
        for why, values in (
                ("를 모두 적고", {"hp": None}), ("를 모두 적고", {"armor": 3}), ("쓸 수 없습니다", {"unit": "Hunter Killer"}),
                ("쓸 수 없습니다", {"unit": "없는 유닛"}), ("비콘이 있는 스테이지", {"stage": 14}), ("비콘이 있는 스테이지", {"stage": "13"}),
                ("차례로 적은 목록", {"hp": 500}), ("차례로 적은 목록", {"hp": [500] * 5}), ("차례로 적은 목록", {"hp": [10] * 6}),
                ("빈칸이어야", {"at": [30, 46]}), ("두 군데 이상", {"at": [29, 44]}), ("보스가 설 칸", {"at": "29,46"}),
                ("같은 꼴", {"steps": ["snow 1 840"]}), ("같은 꼴", {"steps": 840}), ("를 모두 적습니다", {"text": {"name": "보스"}}),
                ("options.boss.text", {"text": {**text, "name": "이름이 열두 글자를 넘는 보스"}}), ("options.boss.text", {"text": {**text, "down": ""}})):
            with self.subTest(why=why, values=values):
                self.refused(why, **values)
        with self.assertRaisesRegex(Refused, "options 에 적을 수 있는 것"):
            CLIMB.changed(options={"bos": BOSS})
        self.refused("때릴 수 없거나", CLIMB.changed(units={**CLIMB.units, "runner": "Terran Medic"}))

    def test_dull_fights_are_refused(self):
        self.refused("서서 때리기만 하다", hp=[200] * 6)
        self.refused("혼자 한 마리로", hp=[2000] * 6)
        self.refused("빠질 까닭이 없으니", steps=["snow 1 504", "rock 2 504", "snow 3 504"])

    def test_other_choices_still_work(self):
        """--beat 는 보스가 정한 걸음을 바꾸고, --players 는 hp 를 앞에서부터 쓴다."""
        n, change = BOSS["stage"], Options.change
        same = change(self, with_boss())
        self.assertEqual((same.steps, recipe.triggers(same)), (with_boss().steps, recipe.triggers(with_boss())))
        slower = change(self, with_boss(), "beat", f"{n}=x1.1", "players", 2)
        self.assertEqual([w for *_, w in slower.steps[n]], [924] * 3)
        self.assertEqual(slower.boss["hp"], BOSS["hp"][:2])
        slower.check()

    def test_distance_is_between_bodies(self):
        near = lambda x, y: boss.distance(x, y, "Zerg Zergling", "Tassadar (Templar)")
        self.assertEqual((near(0, 0), near(32, 0), near(-32, 0), near(0, 32)), (0, 32 - 8 - 11, 32 - 7 - 12, 32 - 4 - 13))
        self.assertLess(near(32, 0), boss.ARMS["Zerg Zergling"][2])
        self.assertGreater(near(64, 0), boss.ARMS["Zerg Zergling"][2])

    def test_copied_boss_text(self):
        self.refused("options 에 그대로", Design(copy.deepcopy(CLIMB.raw), "내설계.json"))

    def test_boss_can_be_drawn(self):
        done = subprocess.run([sys.executable, str(EXAMPLES.parent / "lane.py"), "3123123/ @  3  ", "1 2 3"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("보스까지", done.stdout)
        s = Sketch(64, 64, "jungle", {})
        s.start(2, 20, (6, 4))
        s.go("right", "길", ["12 12", "11@22", " 1 2 "], ["rock 1 840", "rock 2 840"], (6, 4))
        x, y = s.boss["at"]
        self.assertEqual((s.boss["stage"], x), (1, 2 + 6 + 2))
        self.assertNotIn((x, y), s.at)
        self.assertEqual((s.at[x - 1, y], s.at[x + 1, y]), ("1", "2"))
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, "options 의 boss"):
                s.save(os.path.join(folder, "a.json"))
            s.save(os.path.join(folder, "a.json"), options={"boss": {"hp": [100]}})
            self.assertEqual(json.loads(Path(folder, "a.json").read_text(encoding="utf-8"))["options"]["boss"], {**s.boss, "hp": [100]})


def with_speed(base=CLIMB, more=None, **values):
    """예시 설계에 빠르기를 얹는다. 예시와 같은 폴더에 있는 것으로 쳐서 글이 겹친다고 하지 않는다."""
    return base.changed(options={"eud_speed": {**SPEED, **values}, **(more or {})})


class Play:
    """사람과 컴퓨터의 트리거를 한 판정씩 돌려 본다. 유닛은 만들어진 때의 topSpeed 를 지니고 다닌다.

    지우거나 죽은 유닛은 그 판정이 끝날 때까지 Command 셈에 남는다. OpenBW 의 kill_unit 이 죽는 명령만 걸고 다음 프레임에 치우기 때문이다.
    아무도 없는 자리에 Set Deaths 와 Create Unit 을 하면 게임이 무시한다. 여기서도 버리고 lost 에 적는다. 없는 자리는
    안 들어온 사람, 나갔거나 진 사람, P9~P12 다. Wait 가 든 트리거(하이퍼 트리거, 폭탄)는 돌리지 않는다. 죽이는 것은 시험이 한다."""
    NUMBER = {"At least": int.__ge__, "At most": int.__le__, "Exactly": int.__eq__}

    def __init__(self, d, text, people):
        self.d, self.people = d, sorted(people)
        self.rows, self.done = [], set()
        for b in blocks(text):
            owners, conditions, actions = re.match(r"(?s)Trigger\((.*?)\)\{\nConditions:\n(.*?)\nActions:\n(.*)\}", b).groups()
            lines = lambda part: [re.match(r"(?s)\t([\w ]+)\((.*)\)$", v).groups() for v in part.split(";\n") if v.strip()]
            split = lambda rows: [(name, [v.strip().strip('"') for v in re.findall(r'"[^"]*"|[^,"]+', args) if v.strip()]) for name, args in rows]
            if "\tWait(" not in actions:
                self.rows.append((re.findall(r'"([^"]+)"', owners), split(lines(conditions)), split(lines(actions))))
        self.switch, self.deaths, self.bank, self.memory = set(), {}, {}, {}
        self.units, self.time = [], 0       # [주인, 자리, 빠르기, 살아 있나, 종류]
        self.lost, self.over, self.hurt = [], {}, []    # 무시된 액션, 사람마다 이겼나 졌나, 맞춘 체력(%)

    def there(self):
        """게임이 트리거를 돌리고 값을 받아 주는 자리."""
        return [*(p for p in self.people if p not in self.over), recipe.CLOCK, recipe.BOMBER]

    def leave(self, who):
        """나간 사람의 유닛은 그 사람 것이 아니게 된다. 스위치와 남의 값은 그대로다."""
        self.over[who] = "left"
        self.units = [u for u in self.units if u[0] != who]

    def who(self, name, me):
        return self.people if name == self.d.text["force_players"] else [me if name == "Current Player" else name]

    def count(self, names, kind, how, want, where=None):
        found = [u for u in self.units if u[0] in names and u[4] == kind and (where is None or u[3] and u[1] == where)]
        return self.NUMBER[how](len(found), int(want))

    def holds(self, me, name, a):
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return self.NUMBER[a[0]](self.time, int(a[1]))
        if name == "Switch":
            return (a[0] in self.switch) == (a[1] == "set")
        if name == "Deaths":
            return self.NUMBER[a[2]](self.deaths.get((*self.who(a[0], me), a[1]), 0), int(a[3]))
        if name == "Accumulate":
            return self.NUMBER[a[1]](self.bank.get((me, a[3]), 0), int(a[2]))
        if name == "Command":
            return self.count(self.who(a[0], me), a[1], a[2], a[3])
        if name == "Bring":
            return self.count(self.who(a[0], me), a[1], a[3], a[4], a[2])
        raise AssertionError(name)

    def act(self, me, name, a):
        add = lambda box, key, how, value: box.update({key: value if how == "Set To" else max(0, box.get(key, 0) + (value if how == "Add" else -value))})
        if name in ("Set Deaths", "Create Unit") and (gone := [p for p in self.who(a[0], me) if p not in self.there()]):
            self.lost.append((name, gone, a))
        elif name == "Set Memory Masked":
            mask = int(a[3], 0)
            self.memory[int(a[0])] = self.memory.get(int(a[0]), 0) & ~mask | int(a[2]) & mask
        elif name == "Set Switch":
            (self.switch.add if a[1] == "set" else self.switch.discard)(a[0])
        elif name == "Set Deaths":
            add(self.deaths, (*self.who(a[0], me), a[1]), a[2], int(a[3]))
        elif name == "Set Resources":
            add(self.bank, (me, a[3]), a[1], int(a[2]))
        elif name == "Create Unit":
            self.units += [[*self.who(a[0], me), a[3], self.memory.get(TOP), True, a[1]] for _ in range(int(a[2]))]
        elif name in ("Remove Unit", "Move Unit"):
            for u in self.units:
                if u[0] in self.who(a[0], me) and u[4] == a[1] and u[3] and (name == "Remove Unit" or a[3] in ("Anywhere", u[1])):
                    u[3], u[1] = (False, u[1]) if name == "Remove Unit" else (True, a[4])
        elif name == "Modify Unit Hit Points":
            self.hurt.append(int(a[2]))
        elif name in ("Victory", "Defeat"):
            self.over[me] = name

    def turn(self):
        for me in self.there():
            for i, (owners, conditions, actions) in enumerate(self.rows):
                if me in owners and me not in self.over and (me, i) not in self.done and all(self.holds(me, *c) for c in conditions):
                    if not any(name == "Preserve Trigger" for name, _ in actions):
                        self.done.add((me, i))
                    for action in actions:
                        self.act(me, *action)
        self.units = [u for u in self.units if u[3]]
        self.time += 1

    def mine(self, who=None):
        """사람이 가진 조종 유닛."""
        return [u for u in self.units if u[0] in ([who] if who else self.people)]


TOP = (pace.DAT["topSpeed"][0] + 4 * pace.WALK["Zerg Zergling"][0] - pace.DEATHS) // 4


def play_through(d, text, seed, people=6):
    """아무나 죽고 아무나 먼저 닿는 한 판. 스테이지마다 (번호, 넘어가기 전 사람마다 몇 마리, 넘어간 뒤 유닛들)."""
    rng, seen = random.Random(seed), []
    game = Play(d, text, [f"Player {n}" for n in rng.sample(range(1, 7), people)])
    for _ in range(recipe.OPEN_AFTER + 2):
        game.turn()
    for n in d.steps:
        for _ in range(rng.randrange(4)):   # 폭탄에 죽고, 목숨이 남았으면 다시 나온다
            for u in game.units:
                u[3] = u[3] and (rng.random() < .7 or u is game.units[0])
            game.units = [u for u in game.units if u[3]]
            game.turn()
            assert all(u[2] == speed_of(d, n) for u in game.units), (n, game.units)
        before = {p: sum(u[0] == p for u in game.units) for p in game.people}
        if n < len(d.steps):
            rng.choice(game.units)[1] = f"entry {n + 1}"
            game.turn()
            seen.append((n + 1, before, [list(u) for u in game.units]))
    return seen


def speed_of(d, n):
    return round(course.RUNNERS[d.units["runner"]][0] * d.pace(n) * 256)


class Seats(unittest.TestCase):
    """혼자, 몇 자리 비움, 도중에 나감. 비거나 나간 자리에 적은 값은 게임이 버린다."""
    KINDS = {"뼈대": lambda: CLIMB, "보스": lambda: with_boss(), "빠르기": lambda: with_speed(), "둘 다": lambda: with_speed(more={"boss": BOSS})}

    def start(self, d, seats):
        game = Play(d, recipe.triggers(d), [f"Player {n}" for n in seats])
        for _ in range(recipe.OPEN_AFTER + 2):
            game.turn()
        self.assertEqual({p: len(game.mine(p)) for p in game.people}, dict.fromkeys(game.people, 1))
        self.assertEqual({game.bank[p, "ore"] for p in game.people}, {d.lives[len(seats) - 1]})
        return game

    def finish(self, game, leaving=None):
        """한 명씩 다음 안전지대에 닿으며 끝까지 간다. leaving 은 {스테이지: 거기서 나가는 사람}."""
        d = game.d
        for n in d.steps:
            self.assertIn(f"Switch{n}", game.switch)
            if n in (leaving or {}):
                game.leave(leaving[n])
                game.turn()
            if d.boss and d.boss["stage"] == n:
                for _ in range(recipe.SETTLED + 2):
                    game.turn()
                self.assertEqual(sum(u[4] == d.boss["unit"] for u in game.units), 1)
                game.mine()[0][1] = f"entry {n + 1}"        # 보스가 살아 있으면 못 넘어간다
                game.turn()
                self.assertEqual((f"Switch{n}" in game.switch, game.mine()[0][1]), (True, f"entry {n}"))
                game.units = [u for u in game.units if u[4] != d.boss["unit"]]
                game.turn()
            game.mine()[-1][1] = "goal" if n == len(d.steps) else f"entry {n + 1}"
            game.turn()
            game.turn()
        left = set((leaving or {}).values())
        self.assertEqual(game.over, {p: "left" if p in left else "Victory" for p in game.people})
        self.assertEqual(game.lost, [])

    def test_any_seats_can_win(self):
        some = [(n,) for n in range(1, 7)] + [(1, 2), (3, 6), (2, 4, 5), (1, 3, 5, 6), (2, 3, 4, 5, 6), (1, 2, 3, 4, 5, 6)]
        for kind, make in self.KINDS.items():
            for seats in some:
                with self.subTest(kind=kind, seats=seats):
                    game = self.start(make(), seats)
                    self.finish(game)
                    self.assertEqual(game.hurt, [boss.shown(BOSS["hp"], len(seats))[0]] if game.d.boss else [])

    def test_the_rest_go_on_when_someone_leaves(self):
        for kind, make in self.KINDS.items():
            for seats, leaving in (((1, 4), {3: 1}), ((1, 4), {9: 4}), ((2, 3, 6), {5: 2, 13: 3}), ((1, 2, 3, 4, 5, 6), {2: 1, 12: 6, 13: 2, 14: 3, 18: 4})):
                with self.subTest(kind=kind, seats=seats, leaving=leaving):
                    self.finish(self.start(make(), seats), {n: f"Player {p}" for n, p in leaving.items()})

    def test_the_rest_can_still_lose(self):
        """목숨을 다 쓰고 모두 죽으면 남은 사람은 진다. 산 사람이 나가서 아무도 안 남아도 진다."""
        for seats, gone in (((5,), None), ((1, 2), None), ((1, 6), 1), ((2, 3, 4, 5), 3)):
            with self.subTest(seats=seats, gone=gone):
                game = self.start(CLIMB, seats)
                if gone:
                    game.leave(f"Player {gone}")
                for _ in range(CLIMB.lives[len(seats) - 1] + 1):
                    self.assertNotIn("Defeat", game.over.values())
                    game.units = []
                    game.turn()
                for _ in range(recipe.LOSE_AFTER + 1):
                    game.turn()
                self.assertEqual(game.over, {p: "left" if p == f"Player {gone}" else "Defeat" for p in game.people})
                self.assertEqual(game.lost, [])

    def test_the_tool_ignores_empty_seats(self):
        """위의 시험이 헛돌지 않는지 본다. 판 전체의 값을 빈자리나 P9~P12 에 두면 걸려야 한다."""
        d = with_boss()
        text = recipe.triggers(d)
        for seat in ("Player 1", "Player 9", "Player 12"):
            with self.subTest(seat=seat):
                broken = text.replace(f'Deaths("{recipe.CLOCK}"', f'Deaths("{seat}"')
                self.assertNotEqual(broken, text)
                game = Play(d, broken, ["Player 2", "Player 5"])
                for _ in range(recipe.OPEN_AFTER + 2):
                    game.turn()
                with self.assertRaises(AssertionError):
                    self.finish(game)
                self.assertTrue(game.lost)

    def test_only_present_seats_are_written(self):
        """맵에서 값을 적거나 유닛을 만드는 자리는 트리거를 돌리는 사람 자신이거나 컴퓨터 P7, P8 뿐이다."""
        for kind, make in self.KINDS.items():
            seats = set(re.findall(r'(?:Set Deaths|Create Unit)\("(.*?)"', recipe.triggers(make())))
            self.assertLessEqual(seats, {"Current Player", recipe.CLOCK, recipe.BOMBER}, kind)


class Speed(unittest.TestCase):
    """선택 항목 eud_speed: 스테이지마다 조종 유닛의 빠르기를 EUD 로 바꾼다."""

    def refused(self, why, d=None, **values):
        with self.assertRaises(Refused) as caught:
            (d or with_speed(**values)).check()
        self.assertIn(why, str(caught.exception))

    def test_off_leaves_nothing_behind(self):
        for d in (SPIRAL, CLIMB, with_boss()):
            text = recipe.triggers(d)
            self.assertNotRegex(text, "Memory|Remove Unit|" + recipe.SWAP)
            self.assertEqual((d.pace(1), d.shifted(5), d.eud_speed, d.habits), (1, 0, None, {}))

    def test_example_passes_and_asks_for_a_new_beat(self):
        d = with_speed()
        found = d.check()
        for n, m in found["stages"].items():
            self.assertGreaterEqual(m["slack"], 1, n)
        self.assertEqual(sorted(d.habits), [n for n, v in enumerate(SPEED["speeds"], 1) if v != 100])
        self.assertLess(max(d.habits.values()), .5)
        plain = CLIMB.check()
        self.assertNotEqual(found["stages"][5], plain["stages"][5])
        self.assertEqual(found["stages"][1], plain["stages"][1])

    def test_habit_is_safe_at_the_old_speed(self):
        for n in (1, 7, 13, 18):
            self.assertEqual(pace.habit(CLIMB.course(n), "Zerg Zergling", 1.0), 1)

    def test_faster_is_never_harder_to_cross(self):
        """빨라지면 격자가 성겨져 숨을 자리를 놓치던 것을 막는다. 빠른 유닛은 느린 유닛이 건너는 길을 다 건넌다."""
        for d, stages in ((SPIRAL, (1, 9, 13)), (CLIMB, (5, 9, 17))):
            for n in stages:
                slack = [course.measure(*d.course(n), "Zerg Zergling", v / 100)["slack"] for v in (75, 100, 120, 130, 145)]
                self.assertEqual(slack, sorted(slack), (d.text["title"], n))

    def test_nobody_walks_at_an_old_speed(self):
        """트리거를 돌려 본다. 스테이지가 바뀐 판정이 끝나면 모두가 새 빠르기이고, 마리 수는 그대로거나 비콘이 주는 만큼이다."""
        d = with_speed()
        text = recipe.triggers(d)
        for seed in range(60):
            people = seed % 6 + 1
            for n, before, units in play_through(d, text, seed, people):
                with self.subTest(seed=seed, stage=n):
                    self.assertEqual({u[2] for u in units}, {speed_of(d, n)})
                    after = {p: sum(u[0] == p for u in units) for p in before}
                    if d.beacon(n):
                        self.assertEqual(set(after.values()), {d.beacon(n)})
                    else:
                        self.assertEqual({p: v for p, v in after.items() if before[p]}, {p: v for p, v in before.items() if v})
                    if d.shifted(n):
                        self.assertEqual({u[1] for u in units}, {f"entry {n}"})

    def test_the_play_test_notices_a_mix(self):
        """위의 시험이 헛돌지 않는지 본다. 지우기를 빼거나 표를 늦게 고치면 걸려야 한다."""
        d = with_speed()
        text = recipe.triggers(d)
        late = re.sub(r"\tSet Memory Masked\([^\n]*\n", "", text)
        for broken in (re.sub(r"\tRemove Unit\([^\n]*\n", "", text), late):
            bad = 0
            for seed in range(5):
                try:
                    bad += any({u[2] for u in units} != {speed_of(d, n)} for n, _, units in play_through(d, broken, seed))
                except AssertionError:
                    bad += 1
            self.assertEqual(bad, 5)

    def test_table_is_written_before_any_unit(self):
        d = with_speed()
        found = {re.search(r'Comment\("(.*?)"\)', b)[1]: b for b in blocks(recipe.triggers(d)) if "Comment(" in b}
        order = [i for i, line in enumerate(found["start"].splitlines()) if "Memory" in line or "Create Unit" in line]
        self.assertEqual(len(order), 6)
        self.assertLess(found["start"].rindex("Memory"), found["start"].index("Create Unit"))
        for n in d.steps:
            if n > 1:
                self.assertEqual(found[f"go to {n}"].count("Memory"), 3 if d.shifted(n) else 0)
        for b in found.values():
            self.assertLessEqual(len(re.findall(r"(?m)^\t.*;$", b)), 16 + ACTIONS)

    def test_only_the_runner_changes(self):
        """한 주소에 여러 유닛의 값이 있다. 마스크 밖은 건드리지 않고, 되읽으면 적은 값이 나온다."""
        for runner, (number, turn, _) in pace.WALK.items():
            memory, top = {}, round(course.RUNNERS[runner][0] * 1.3 * 256)
            for line in pace.writes(runner, 130, True):
                epd, value, mask = (int(v, 0) for v in re.search(r"\((\d+), Set To, (\d+), (\w+)\)", line).groups())
                self.assertEqual(value & ~mask, 0)
                old = memory.setdefault(epd, 0xA5A5A5A5)
                memory[epd] = old & ~mask | value
            raw = lambda key: int.from_bytes(b"".join(
                memory[(a - pace.DEATHS) // 4].to_bytes(4, "little")[a % 4:a % 4 + 1]
                for a in range(pace.DAT[key][0] + pace.DAT[key][1] * number, pace.DAT[key][0] + pace.DAT[key][1] * (number + 1))), "little")
            self.assertEqual([raw(k) for k in ("topSpeed", "acceleration", "haltDistance", "turnSpeed", "movementControl")], [top, top, top // 2, turn * 2, 0])
            left = sum(4 - bin(int(re.search(r"0x(\w+)", line)[1], 16)).count("1") // 8 for line in pace.writes(runner, 130, True))
            self.assertEqual(sum(v.to_bytes(4, "little").count(0xA5) for v in memory.values()), left)

    def test_broken_options_are_refused(self):
        s, text = SPEED["speeds"], SPEED["text"]
        for why, values in (
                ("하나씩 18개", {"speeds": s[:-1]}), ("목록입니다", {"speeds": 130}), ("목록입니다", {"speeds": [100, 200, *s[2:]]}),
                ("목록입니다", {"speeds": [100, 60, *s[2:]]}), ("목록입니다", {"speeds": [100, "75", *s[2:]]}), ("첫 값은 100", {"speeds": [130, *s[1:]]}),
                ("이상 달라야", {"speeds": [100, 110, *s[2:]]}), ("번은 바뀌어야", {"speeds": [100] * 17 + [130]}), ("번은 바뀌어야", {"speeds": [100] * 18}),
                ("를 모두 적습니다", {"text": {"faster": "빠름"}}), ("를 모두 적습니다", {"turn": 40}),
                ("EUD 를 쓴다고", {"text": {**text, "description": "빠르기가 바뀝니다."}}), ("options.eud_speed.text.slower", {"text": {**text, "slower": " "}})):
            with self.subTest(why=why, values=values):
                self.refused(why, **values)

    def test_speeds_that_break_a_stage_are_refused(self):
        slow = [100, 100, 75, 75, *[75] * 4, *SPEED["speeds"][8:]]
        self.refused("스테이지 8", speeds=slow)
        self.refused("너무 쉽습니다", speeds=[100, 100, *[150] * 15, 130])
        limit = pace.LIMITS["habit"]
        with unittest.mock.patch.dict(pace.LIMITS, habit=.01):
            self.refused("원래 박자대로 가도")
        self.assertEqual(pace.LIMITS["habit"], limit)

    def test_same_table_row_is_refused(self):
        boss_spec = {**BOSS, "unit": "Fenix (Zealot)"}
        with self.assertRaisesRegex(Refused, "flingy"):
            CLIMB.changed(units={**CLIMB.units, "runner": "Protoss Zealot"}, options={"eud_speed": SPEED, "boss": boss_spec})
        with_speed(more={"boss": boss_spec})        # 저글링과는 자리가 다르다

    def test_with_a_boss_and_other_options(self):
        """보스와 함께 켠다. 보스 스테이지는 그 빠르기로 재고, --beat 와 --players 를 줘도 빠르기가 남는다."""
        d = with_speed(more={"boss": BOSS})
        same = Options.change(self, d, "players", 3)
        self.assertEqual(same.eud_speed["speeds"], SPEED["speeds"])
        self.assertEqual((same.boss["stage"], same.players), (13, 3))
        way = d.course(13)
        self.assertEqual(boss.Fight(*way, "Zerg Zergling", d.boss["at"], d.boss["unit"], 0, d.pace(13)).field.speed, 5.49 * .75)
        d.check()
        text = recipe.triggers(d)
        self.assertLess(text.index("Set Memory Masked"), text.index("Remove Unit"))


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

    def test_map_with_a_boss_reads_back(self):
        d = with_boss()
        made = self.make(d)
        self.same_triggers(made, recipe.triggers(d))
        self.same_places(made, recipe.locations(d))
        self.nothing_open(made)
        saved = made.run("unitdef", "get", made.path, BOSS["unit"])
        for want in (rf"표시 이름: {BOSS['text']['name']} ", r"기본값 +: 아니오", rf"체력 +: {max(BOSS['hp'])} "):
            self.assertRegex(saved, want)
        self.assertRegex(made.run("unitdef", "get", made.path, d.units["runner"]), r"기본값 +: 예")   # 때리는 쪽은 그대로다
        damage = struct.unpack_from("<130H", self.sections(made)["UNIx"], 228 * 16)
        self.assertEqual(damage[0], 6)      # 기본값을 끄면 맵의 피해 표를 쓴다. 비어 있으면 안 된다

    def test_map_with_speeds_reads_back(self):
        d = with_speed()
        made = self.make(d)
        self.same_triggers(made, recipe.triggers(d))
        self.nothing_open(made)
        self.assertIn("EUD", made.run("info", made.path))
        said = made.run("eud", "check", made.path)
        self.assertRegex(said, rf"모두 +: {5 + 3 * sum(bool(d.shifted(n)) for n in d.steps)}군데")
        self.assertEqual(set(re.findall(r"flingy\.dat · (\w+)", made.run("eud", "list", made.path))), set(pace.DAT))
        self.assertIn("EUD 로 쓰이는 조건·동작이 없습니다", (plain := self.make(CLIMB)).run("eud", "list", plain.path))

    def test_speed_table_matches_the_install(self):
        """pace.py 의 표가 설치본과 같고, 자리를 나눠 쓰는 유닛을 얹으면 거절한다."""
        with tempfile.TemporaryDirectory() as folder:
            m = recipe.Map(os.path.join(folder, "a.scx"), CLIMB, None)
            stats = json.loads(m.cli.run("unit-stats", m.cli.install, "--json"))
            table = {name.strip(): int(number) for number, name in re.findall(r"(?m)^\s*(\d+)\s+(.+)$", m.cli.run("unit", "types"))}
            for runner, (number, _, others) in pace.WALK.items():
                mine = {name for name, i in table.items() if str(i) in stats and stats[str(i)]["flingy"] == number}
                self.assertEqual(mine, {runner, *others})
            d = with_speed()
            recipe.check_speed_table(m, d, table, [("Protoss Beacon", 1, 1, 12)], CHASER)
            for units, extra in (([("Devouring One (Zergling)", 1, 1, 8)], ""), ([], 'Create Unit("Player 7", "Devouring One (Zergling)", 1, "goal");')):
                with self.assertRaisesRegex(Refused, "Devouring One"):
                    recipe.check_speed_table(m, d, table, units, extra)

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
