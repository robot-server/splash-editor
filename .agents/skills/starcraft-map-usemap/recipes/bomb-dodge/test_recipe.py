#!/usr/bin/env python3
"""python3 test_recipe.py — SPLASH_CLI 와 SC_INSTALL 이 있으면 맵도 만들어 본다."""
import contextlib
import copy
import io
import itertools
import json
import math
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
import clock
import course
import design
import kinds
import lane
import pace
import pen
import play
import recipe
from design import ACTIONS, LOCATIONS, Design, Refused, plain
from sketch import Sketch, turn

EXAMPLES = Path(__file__).resolve().parent / "examples"
SPIRAL, CLIMB, RACE, SQUAD = (Design.load(str(EXAMPLES / f"{name}.json")) for name in ("spiral", "climb", "race", "squad"))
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

    def test_a_big_body_still_finds_its_narrow_spot(self):
        """몸집이 크면 한 칸 안에서 비킬 틈이 몇 픽셀뿐이다. 격자가 성기면 그 틈을 놓쳐 못 건넌다고 한다."""
        kinds.learn("Protoss Dark Templar")
        floor, start, goal, steps = SPIRAL.course(10)
        slow = course.Beat((tiles, wait * 1.3) for tiles, wait in steps)
        self.assertGreaterEqual(course.measure(floor, start, goal, slow, "Protoss Dark Templar")["slack"], 1)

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


    def test_a_walker_keeps_its_timetable(self):
        """되돌아오는 길은 양쪽 끝에서 꺾고, 한 바퀴 동안 한 틱에 가는 거리를 넘지 않는다."""
        where, orders = course.patrol([(0, 0), (4, 0), (4, 2)], 4.0)
        self.assertEqual([to for _, to in orders], [1, 2, 1, 0])
        self.assertEqual((where[0], where[-1]), ((16, 16), (16, 16)))
        self.assertTrue(all(abs(a - x) + abs(b - y) <= 4.0 * course.TICK + 1e-9 for (a, b), (x, y) in zip(where, where[1:])))
        self.assertEqual([to for _, to in course.patrol([(0, 0), (2, 0), (2, 2), (0, 2), (0, 0)], 4.0)[1]], [1, 2, 3, 4])

    def test_a_walker_blocks_a_lane_but_not_a_wide_room(self):
        def room(rows, path):
            floor = {(x, y) for x in range(-3, len(rows[0]) + 3) for y in range(len(rows)) if not 0 <= x < len(rows[0]) or rows[y][x] != " "}
            beat = course.Beat()
            where, _ = course.patrol(path, 4.0)
            beat.clocked, beat.loop, beat.spots = True, len(where), [[p] for p in where]
            return course.measure(floor, {p for p in floor if p[0] < 0}, {p for p in floor if p[0] >= len(rows[0])}, beat, "Zerg Zergling")
        self.assertEqual(room(["........"], [(0, 0), (7, 0)])["slack"], -1)     # 비킬 데가 없다
        self.assertGreater(room(["  .  .  ", "........"], [(0, 1), (7, 1)])["slack"], 0)
        self.assertGreater(room(["........"] * 4, [(0, 0), (7, 0)])["dash"], .5)

    def test_many_games_agree_with_the_sum(self):
        """한 명만 닿으면 되는 규칙을 굴려 보면 셈으로 낸 값과 맞는다."""
        rule = {"need": lambda people: 1, "short": "go"}
        for chance in (.3, .6):
            self.assertAlmostEqual(course.play([chance] * 2, [(0, 1000)] * 2, [0, 0], 0, 1, rule)["win"], course.clear([chance] * 2, [0, 0], 0, 1, True), delta=.03)
        all_, half = ({"need": need, "short": "lose"} for need in (lambda p: p, lambda p: (p + 1) // 2))
        self.assertAlmostEqual(course.play([.8], [(0, 1000)], [0], 0, 4, all_)["win"], .8 ** 4, delta=.03)
        self.assertGreater(course.play([.8], [(0, 1000)], [0], 0, 4, half)["win"], .9)
        far, near = (course.play([.5] * 6, [(0, 1000)] * 6, beacons, -1, 1, {"race": True, "back": "beacon"}) for beacons in ([0] * 6, [1] * 6))
        self.assertGreater(far["deaths"], near["deaths"] * 3)
        self.assertEqual(far["win"], 1)


class Examples(unittest.TestCase):
    def test_all_pass_as_they_are(self):
        for d in (RACE, SQUAD):
            found = d.check()
            self.assertEqual(sorted(found["odds"]), [1, 4])
        self.assertGreater(SQUAD.check()["odds"][4]["play"][200]["win"], SQUAD.check()["odds"][4]["play"][300]["win"])

    def test_both_pass_and_can_be_lost(self):
        for d in (SPIRAL, CLIMB):
            odds = d.check()["odds"]
            self.assertEqual(sorted(odds), [1, 2, 3, 4, 5, 6])
            for people, row in odds.items():
                with self.subTest(title=d.text["title"], people=people):
                    self.assertLess(row["blind"], .01)
                    self.assertGreater(row["in_turn"][100], .35 if people == 1 else .8)       # 혼자라고 더 주지 않는다
                    self.assertLess(row["in_turn"][300], .97)

    def test_they_are_different_maps(self):
        for a, b in itertools.combinations((SPIRAL, CLIMB, RACE, SQUAD), 2):
            self.assertNotEqual((a.width, a.height, a.raw["tileset"]), (b.width, b.height, b.raw["tileset"]))
            self.assertLess(len(a.path_tiles & b.path_tiles) / len(a.path_tiles | b.path_tiles), .3)
            self.assertFalse(set(a.names.values()) & set(b.names.values()))
            self.assertFalse({v for v in a.text.values() if v and isinstance(v, str)} & set(map(str, b.text.values())))
            self.assertNotEqual(a.raw["beacons"], b.raw["beacons"])

    def test_they_are_what_their_sketches_draw(self):
        for name in ("spiral", "climb", "race", "squad"):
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
            CLIMB.changed(text=text, lives=30, floor={"pad": "Snow", "bomb": "Ice"}, sounds={"boom": "x"}).check()
        for kind in ("[글과 소리: text", "[난이도: level"):
            self.assertIn(kind, str(caught.exception))

    def test_shortcut(self):
        x, y, _, h = SPIRAL.pad(1)
        below = next(j for j in range(y + h, SPIRAL.height) if SPIRAL.at.get((x, j), " ").isupper())
        self.refused("건너뛰는 길", SPIRAL, map=redraw(SPIRAL, {(x, j): "." for j in range(y + h, below)}))

    def test_difficulty_is_what_the_design_chose(self):
        """같은 맵도 고른 난이도에 따라 통과하거나 거절된다. 기준은 정한 인원으로만 본다."""
        self.refused("보다 쉽습니다", lives=30)
        self.refused("보다 어렵습니다", SPIRAL, party=1, lives=0)
        self.refused("보다 어렵습니다", level="easy")
        self.refused("보다 쉽습니다", level="brutal")
        CLIMB.changed(lives=30, level="easy").check()
        CLIMB.changed(level="hard", party=3, lives=0).check()
        slow = self.steps(CLIMB, lambda w: round(w * 1.1))
        self.refused("보다 쉽습니다", stages=slow, party=6)
        CLIMB.changed(stages=slow, party=3, lives=0).check()

    def test_lives_make_up_for_few_people(self):
        """인원 보정: 사람이 적을수록 목숨을 더 준다. 몇 명이 하든 고른 난이도에 들고, 끄면 혼자는 어렵다고 알린다."""
        low, high = play.LEVELS["normal"]
        for d in (SPIRAL, CLIMB):
            self.assertGreater(d.lives[0], d.lives[-1])
            for people, row in d.check()["odds"].items():
                with self.subTest(design=d.text["title"], people=people):
                    self.assertTrue(low <= row["together"][200] and row["in_turn"][200] <= high, row)
        alone = SQUAD.check()["odds"][1]["play"][200]["win"]
        self.assertTrue(low <= alone <= high, alone)
        off = CLIMB.changed(lives=0)
        off.check()
        self.assertTrue([n for n in off.notes if "인원 보정이 꺼졌습니다" in n])
        self.assertTrue([n for n in off.notes if n.startswith("혼자 200ms")])

    def test_cannot_be_cleared(self):
        self.refused("건널 수 없습니다", stages=self.steps(CLIMB, lambda w: 84))

    def test_running_blind_must_not_win(self):
        one = {(x, y): "1" for n in CLIMB.steps for (x, y), _ in CLIMB.cells(n)}
        easy = [{"name": f"길 {i}", "steps": ["rock 1 5040"]} for i in CLIMB.steps]
        base = CLIMB.changed(map=redraw(CLIMB, one), stages=easy, level="easy", lives=9)
        self.refused("박자를 안 보고 달리기만", base)
        base.changed(bend={"blind": "아이들이랑 할 거라 그냥 달려도 되게"}).check()

    def test_taste_is_told_not_refused(self):
        """원본과 다른 것은 막지 않고 알려 준다."""
        x, y = min(p for p, _ in CLIMB.cells(1))
        wide = redraw(CLIMB, {(x + i, y + 1): CLIMB.at[x + i, y] for i in range(7)})
        for why, change in (("두 칸 너비", {"map": wide}), ("비콘 없이", {"beacons": {"I": 1, "M": 3, "P": 2}}), ("rules 를 안 적었습니다", {}),
                            ("빈 곳입니다", {"scenery": {}, "map": [re.sub("[a-z]", " ", row) for row in CLIMB.rows]})):
            with self.subTest(why=why):
                raw = {k: v for k, v in {**copy.deepcopy(CLIMB.raw), **change}.items() if why[:5] != "rules" or k != "rules"}
                d = Design(raw, CLIMB.path)
                try:
                    d.check()
                except Refused as e:        # 넓힌 길은 쉬워질 수 있다. 너비 때문에 거절하지만 않으면 된다
                    self.assertFalse([f for f in e.faults if why in f])
                self.assertTrue([n for n in d.notes if why in n], d.notes)

    def test_bad_choices_of_rules(self):
        for why, change in (("rules 에 적을 수", {"rules": {"gate": 1}}), ("rules.advance", {"rules": {"advance": "some"}}), ("rules.advance", {"rules": {"advance": 7}}),
                            ("경주", {"rules": {"win": "first", "advance": "all"}}), ("rules.back", {"rules": {"back": "pad"}}), ("rules.minutes", {"rules": {"minutes": 90}}),
                            ("질 일이 없습니다", {"lives": "endless"}), ("더 많습니다", {"lives": [0, 0, 1, 1, 2, 2]}), ("1명일 때부터", {"lives": [4, 2]}), ("1명일 때부터", {"lives": [4, 2, 1, 0, 0, "x"]}),
                            ("서로 겨루", {"rules": {"win": "first"}, "lives": [4, 2, 1, 0, 0, 0]}), ("bend 에는", {"bend": {"slack": "그냥"}}),
                            ("bend 에는", {"bend": {"headcount": " "}}), ("level 은", {"level": "insane"}), ("party 는", {"party": 9}),
                            ("facts", {"facts": {"Zerg Zergling": [9, 8]}}), ("모르는 항목", {"asked": ["easy"]})):
            with self.subTest(why=why, change=change):
                self.refused(why, **change)
        self.refused("text.wait", rules={"advance": "all"})
        self.refused("text.first", rules={"win": "first"}, lives="endless")
        self.refused("sounds 는", sounds={"win": "환호"})
        self.refused("reveal 은", reveal={"how": "all"})
        self.refused("floor 는", floor=[{"from": "C", "pad": "Snow", "bomb": "Ice"}])
        self.refused("rect 에는", rect="z")

    def test_walkers_and_warnings(self):
        rows = copy.deepcopy(RACE.raw["stages"])
        for why, n, change in (("곧게 갈 수 없습니다", 3, {"movers": [{"unit": "guard", "path": [[53, 5], [54, 6]]}]}), ("곧게 갈 수 없습니다", 3, {"movers": [{"unit": "guard", "path": [[53, 5], [80, 5]]}]}),
                               ("모르는 칸", 3, {"speed": 3}), ("warn 은", 1, {"warn": 20}), ("movers 1번째", 3, {"movers": [{"unit": "tank", "path": []}]})):
            with self.subTest(why=why):
                self.refused(why, RACE, stages=[{**row, **change} if i == n else row for i, row in enumerate(rows, 1)])
        self.refused("units.warn", RACE, units={k: v for k, v in RACE.units.items() if k != "warn"})
        self.refused("함께 사라집니다", RACE, units={**RACE.units, "guard": "Terran Firebat"})
        self.refused("가려낼 수 없습니다", RACE, units={**RACE.units, "guard": "Zerg Zergling"})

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
        d = CLIMB.changed(map=s.rows(), stages=s.stages, bend={"similar": "원래 폭탄피하기처럼 익숙한 모양으로"})
        d.faults = []
        d.check_copy()
        self.assertEqual(d.faults, [])

    def test_against_an_earlier_map(self):
        """예시가 아니어도 먼저 만든 맵의 설계를 주면 견준다."""
        with tempfile.TemporaryDirectory() as folder:
            before = Path(folder, "먼저.json")
            before.write_text(json.dumps(RACE.raw), encoding="utf-8")
            d = RACE.changed()
            d.against = [str(before)]
            with self.assertRaises(Refused) as caught:
                d.check()
        self.assertTrue(all("먼저" in fault for fault in caught.exception.faults), caught.exception.faults)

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
        for d in (SPIRAL, RACE, SQUAD, with_boss(), with_speed()):
            said = re.findall(r'Display Text Message\(Always Display, "(.*?)"\);', recipe.triggers(d, extra=CHASER + "\n\n" + PRIZE))
            self.assertGreater(len(said), 20)
            for line in said:
                colors = set(re.findall(r"\\x(\d\d)", line))
                self.assertTrue(colors - {"02"}, line)
                self.assertLessEqual(colors, {"02", "03", "04", "06", "07"}, line)
                self.assertLessEqual(len(colors - {"02"}), 3, line)
            self.assertNotIn("\\x", recipe.briefing(d))
            for key in ("title", "description", "force_players", "force_bombs", "runner_name"):
                self.assertEqual(d.text.get(key, ""), plain(d.text.get(key, "")))

    def test_copied_example(self):
        with self.assertRaises(Refused) as caught:
            Design({**copy.deepcopy(CLIMB.raw), "players": 6}, "내설계.json").check()
        self.assertTrue(all("예시 climb" in fault for fault in caught.exception.faults))
        self.assertGreaterEqual(len(caught.exception.faults), 3)

    def test_units(self):
        """놀이가 안 되는 유닛만 까닭과 함께 거절한다."""
        for why, units in (("들어가지 않습니다", {"runner": "Protoss Dragoon"}), ("날아다녀서", {"runner": "Mojo (Scout)"}), ("터져도 안 죽고", {"runner": "Zerg Beacon"}),
                           ("들어가지 않습니다", {"rock": "Terran Bunker"}), ("들어가지 않습니다", {"rock": "Zerg Ultralisk"}), ("트리거로 만들 수 없습니다", {"rock": "Zerg Egg"}),
                           ("안 보이는", {"rock": "Map Revealer"}), ("가려낼 수 없습니다", {"rock": "Zerg Zergling"}), ("모르는 유닛", {"runner": "없는 유닛"}),
                           ("facts 에", {"runner": "Spider Mine"})):
            with self.subTest(units=units):
                self.refused(why, units={**CLIMB.units, **units})
        # 표에 없는 유닛은 빠르기를 적으면 쓸 수 있고, 잰 값이 아니라고 알린다
        d = CLIMB.changed(units={**CLIMB.units, "runner": "Infested Terran"}, facts={"Infested Terran": [5.49, 18]})
        d.check()
        self.assertTrue([n for n in d.notes if "Infested Terran" in n])
        self.assertEqual(course.RUNNERS["Infested Terran"], (5.49, 18))
        CLIMB.changed(units={**CLIMB.units, "runner": "Infested Terran"})       # 안 적으면 공용 표의 값으로 돌아온다
        self.assertEqual(course.RUNNERS["Infested Terran"], (5.82, 20))

    def test_any_unit_that_can_play_is_welcome(self):
        """전에는 이름 목록에 없어 거절하던 유닛. 폭탄, 예고, 장애물, 조종 유닛 자리마다 본다."""
        def faults(**roles):
            d = CLIMB.changed(units={**CLIMB.units, **roles})
            d.faults = []
            d.check_plain()
            return d.faults, d.notes
        for unit in ("Terran Ghost", "Terran Civilian", "Protoss Dark Templar", "Infested Terran", "Zerg Defiler", "Spider Mine", "Zerg Overlord"):
            bad, notes = faults(rock=unit)
            self.assertEqual(bad, [], unit)
            self.assertTrue([n for n in notes if unit in n])
        self.assertTrue([n for n in faults(rock="Terran Battlecruiser")[1] if "한 칸보다 큽니다" in n])
        for unit in ("Terran Civilian", "Protoss Dark Templar", "Fenix (Zealot)", "Hunter Killer (Hydralisk)", "Terran SCV", "Unclean One (Defiler)"):
            self.assertEqual(faults(runner=unit)[0], [], unit)
        self.assertTrue([n for n in faults(runner="Terran SCV")[1] if "미끄러지듯" in n])
        self.assertEqual((course.RUNNERS["Fenix (Zealot)"], course.RUNNERS["Hunter Killer (Hydralisk)"]), ((6.0, 23), (5.49, 23)))
        for unit, why in (("Protoss Observer", ""), ("Zerg Overlord", ""), ("Terran Battlecruiser", ""), ("Terran Marine", "길을 막습니다"), ("Kakaru (Twilight Critter)", "혼자 돌아다녀")):
            self.assertEqual(" ".join(kinds.warning(unit)[0]).count(why) if why else len(kinds.warning(unit)[0]), 1 if why else 0, unit)
        for unit, why in (("Protoss Dark Templar", ""), ("Infested Terran", ""), ("Zerg Mutalisk", ""), ("Protoss Dragoon", "들어가지"), ("Spider Mine", "빠르기를")):
            self.assertEqual(" ".join(kinds.walker(unit)[0]).count(why) if why else len(kinds.walker(unit)[0]), 1 if why else 0, unit)

    def test_a_body_that_sticks_out_of_its_cell(self):
        """다크 템플러는 가운데에서 아래로 19픽셀이다. 아래가 막힌 칸에 만들면 벽에 걸려 안 나온다."""
        self.assertEqual(kinds.spills("Protoss Dark Templar"), ((0, 1),))
        for unit in (*course.RUNNERS, *boss.BODIES, "Terran SCV", "Protoss Probe", "Zerg Drone", "Zerg Broodling"):
            if unit not in kinds.KNOWN and "Dark Templar" in unit:
                continue
            left, up, right, down = kinds.row(unit)["body"]
            self.assertTrue(left <= 16 and up <= 16 and right <= 15 and down <= 15, unit)
        self.refused("벽에 걸려 안 나오니", units={**CLIMB.units, "rock": "Protoss Dark Templar"})
        self.refused("벽에 걸려 안 나오니", RACE, units={**RACE.units, "guard": "Protoss Dark Templar"})

    def test_shared_table_agrees_with_ours(self):
        """오래 써 온 유닛은 손으로 적은 값을 쓴다. 공용 표에서 읽어도 같아야, 표에 없는 유닛도 같은 자로 잰 것이다."""
        for unit in boss.BODIES:
            self.assertEqual(tuple(kinds.row(unit)["body"]), boss.BODIES[unit])
            with unittest.mock.patch.dict(boss.GUNS, clear=True):
                found = boss.gun(unit)
            self.assertEqual(found, boss.GUNS[unit])
        for unit in boss.ARMS:
            self.assertEqual(boss.arms(unit, "Infested Duran"), (*boss.ARMS[unit], boss.ARMS[unit][0]))
            with unittest.mock.patch.dict(boss.TOUGH, clear=True):
                found = boss.tough(unit)
            self.assertEqual(found, boss.TOUGH[unit])
        for unit, (number, turn, others) in pace.WALK.items():
            with unittest.mock.patch.dict(pace.WALK, clear=True):
                found = pace.walk(unit)
            self.assertEqual((found[:2], set(found[2])), ((number, turn), set(others)))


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

    def test_rooms_and_walkers_are_drawn_where_they_should(self):
        s = Sketch(64, 64, "space", {"a": "Platform"})
        s.start(4, 4, (6, 4))
        s.go("down", "길", ["....", " .  "], [], (6, 4), movers=[("guard", [(0, 0), (3, 0)])])
        [walker] = s.stages[0]["movers"]
        (x, y), (u, v) = walker["path"]
        self.assertEqual((x, u, v - y), (u, x, 3))
        self.assertTrue(all(s.at[x, k] == "." for k in range(y, v + 1)))
        s.room("a", 2, 2, 20, 20)
        self.assertEqual(s.square, "a")
        self.assertFalse([p for p, c in s.at.items() if c == "a" and any(s.at.get(q, "a") != "a" for q in design.near4(*p))])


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
        for d in (SPIRAL, CLIMB, RACE, SQUAD):
            text = recipe.triggers(d)
            self.assertLessEqual(len(recipe.locations(d)), LOCATIONS)
            names = {p[0] for p in recipe.locations(d)}
            self.assertEqual(set(re.findall(r'"((?:entry|bomb|eye|mover|way|boss) [\d-]+|goal)"', re.sub(r"Comment\(.*", "", text))) - names, set())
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

    def test_clock_plays_the_same_timetable_as_the_meter(self):
        """박자를 세는 트리거에서 되읽은 폭발과 예고, 순찰이 course.py 가 잰 시간표와 같다."""
        for d in (RACE, SQUAD):
            found = blocks(recipe.triggers(d))
            box = {name: {(a, b) for a in range(x, x + w) for b in range(y, y + h)} for name, x, y, w, h in recipe.locations(d)}
            for n in d.steps:
                beat, count = d.waves(n), clock.COUNTS[n - 1]
                boom, marks, orders = {}, {}, set()
                for b in found:
                    at = re.search(rf'Deaths\("Player 7", "{count}", Exactly, (\d+)\)', b.split("Actions:")[0])
                    if not at:
                        continue
                    tick = int(at[1]) - 1
                    kill = {p for name in re.findall(r'Kill Unit At Location\(.*?"(bomb .*?)"\)', b) for p in box[name]}
                    made = {p for name in re.findall(r'Create Unit\("Player 8", .*?"(bomb .*?)"\)', b) for p in box[name]}
                    if kill:
                        self.assertEqual(kill, made)
                        boom[tick] = kill
                    elif made:
                        marks[tick] = made
                    orders |= {(tick, name, int(to)) for name, to in re.findall(r'Order\("Player 8", ".*?", "(mover .*?)", "way .*?-(\d+)", move\)', b)}
                self.assertEqual(boom, {tick: set(cells) for tick, cells in beat.bursts()}, (d.text["title"], n))
                if beat.late:
                    self.assertEqual(marks, {(tick - beat.late) % beat.loop: set(cells) for tick, cells in beat.bursts()})
                self.assertEqual(orders, {(tick, f"mover {n}-{i}", to) for i, rows in enumerate(beat.orders, 1) for tick, to in rows})
                self.assertIn(f'Deaths("Player 7", "{count}", At least, {beat.loop})', "".join(found))

    def test_everyone_starts_over_at_a_beacon(self):
        """원본대로 비콘에서는 살아 있던 사람까지 모두 죽고, 정한 마리 수로 새로 시작한다. 남은 몸이 더 많아도 그 수만 받는다."""
        for rule, left in (("all", 3), ("missing", 5)):
            d = CLIMB.changed(rules={"revive": rule})
            n, game = 17, Play(d, recipe.triggers(d), ["Player 1", "Player 2", "Player 4"])
            for _ in range(recipe.OPEN_AFTER + 2):
                game.turn()
            for k in range(2, n):
                game.go("Player 1", f"entry {k}")
            old = [["Player 1", f"entry {n - 1}", None, True, "Zerg Zergling"] for _ in range(5)]
            game.units = [*old, ["Player 2", f"entry {n - 1}", None, True, "Zerg Zergling"]]       # 한 명은 다섯, 한 명은 하나, 한 명은 죽었다
            game.go("Player 1", f"entry {n}")
            game.turn()
            self.assertEqual({p: len(game.mine(p)) for p in game.people}, {"Player 1": left, "Player 2": 3, "Player 4": 3}, rule)
            self.assertEqual({u[1] for u in game.units}, {f"entry {n}"})
            self.assertEqual(any(u is v for u in old for v in game.units), rule == "missing")
            self.assertEqual(game.over, {})
        with self.assertRaisesRegex(Refused, "rules.revive"):
            CLIMB.changed(rules={"revive": "some"})

    def test_beacons_can_fill_only_what_is_missing(self):
        text = recipe.triggers(CLIMB.changed(rules={"revive": "missing"}))
        found = re.findall(r'Command\("Current Player", "Zerg Zergling", Exactly, (\d)\);\s*Actions:\s*'
                           r'Create Unit\("Current Player", "Zerg Zergling", (\d), "entry (\d+)"\)', text)
        self.assertEqual(found, [("0", "1", "5"), ("0", "1", "9"), ("0", "2", "13"), ("1", "1", "13"), ("0", "3", "17"), ("1", "2", "17"), ("2", "1", "17")])

    def test_only_the_bomber_and_the_clock_wait(self):
        for d, owner in ((SPIRAL, "[78]"), (RACE, "7"), (SQUAD, "7")):
            for b in blocks(recipe.triggers(d)):
                if "\tWait(" in b:
                    self.assertRegex(b, rf'^Trigger\("Player {owner}"\)')

    def test_only_the_stage_being_played_is_lit(self):
        """리빌러를 미리 깔지 않는다. 구간마다 폭탄이 터지는 칸이 모두 보인다."""
        table = {name: 1 for name in ("Start Location", "Map Revealer", *("Terran Beacon", "Zerg Beacon", "Protoss Beacon"))}
        for d in (SPIRAL, CLIMB, RACE, SQUAD):
            self.assertEqual(recipe.eyes(d), [])
            for n in d.steps:
                self.assertFalse([p for p in d.shape(n) if min(math.dist(p, e) for e in d.eyes(n)) > design.SIGHT])
            made = re.findall(r'Create Unit\("Current Player", "Map Revealer", 1, "(.*?)"\)', recipe.triggers(d))
            self.assertLessEqual({f"entry {n}" for n in d.steps} | {"goal"}, set(made))
        shown = CLIMB.changed(reveal={"how": "all", "why": "산 전체를 보며 올라가는 맛"})
        self.assertNotIn("Map Revealer", recipe.triggers(shown))
        self.assertGreater(recipe.objects(shown, recipe.locations(shown), table).count("unit "), recipe.objects(CLIMB, recipe.locations(CLIMB), table).count("unit "))

    def test_code_holds_no_player_facing_text(self):
        d = copy.deepcopy(CLIMB)
        d.text = {k: ["X"] * len(v) if isinstance(v, list) else "X" for k, v in d.text.items()}
        for d in (d, copy.deepcopy(RACE), copy.deepcopy(SQUAD)):
            d.text = {k: ["X"] * len(v) if isinstance(v, list) else "X" for k, v in d.text.items()}
            d.names = dict.fromkeys(d.names, "X")
            for one in d.bosses.values():
                one["text"] = dict.fromkeys(one["text"], "X")
            self.assertIsNone(re.search("[가-힣]", recipe.triggers(d) + recipe.briefing(d)))

    def test_extra_triggers_come_after_and_change_nothing(self):
        plain, both = recipe.triggers(SPIRAL), recipe.triggers(SPIRAL, 0, CHASER + "\n" + PRIZE)
        self.assertTrue(both.startswith(plain.rstrip()))
        self.assertNotIn("{", both[len(plain):].replace("){", ""))


class Options(unittest.TestCase):
    def change(self, d, *args):
        a = {"unit": [], "beat": [], "rule": [], "against": [], "level": None, "party": None, "lives": None, "players": None}
        for key, value in zip(args[::2], args[1::2]):
            a[key] = [value] if isinstance(a[key], list) else value
        return recipe.change(d, type("Args", (), a))

    def test_units_beats_people(self):
        d = self.change(SPIRAL, "unit", "runner=Terran Marine", "beat", "3=x1.5", "lives", "3", "players", 2)
        self.assertNotIn("Zerg Zergling", recipe.triggers(d) + recipe.briefing(d))
        self.assertEqual([w for *_, w in d.steps[3]], [round(w * 1.5) for *_, w in SPIRAL.steps[3]])
        self.assertEqual((d.lives, d.players, d.party), ([3, 3], 2, 2))
        self.assertNotIn('"Player 3"', recipe.triggers(d))

    def test_lives_for_each_headcount(self):
        d = self.change(SPIRAL, "lives", "8,2,1,0,0,0")
        self.assertEqual(d.lives, [8, 2, 1, 0, 0, 0])
        self.assertEqual(self.change(SPIRAL, "players", 2).lives, SPIRAL.lives[:2])

    def test_slower_beat_lets_a_marine_through(self):
        self.change(SPIRAL, "unit", "runner=Terran Marine", "beat", "fit").check()
        with self.assertRaises(Refused):
            self.change(SPIRAL, "unit", "runner=Terran Marine").check()

    def test_bad_choices_are_refused(self):
        self.assertEqual(self.change(SPIRAL, "rule", "advance=2", "level", "hard").rule_line()[:3], "2명이")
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
        """서서 때리기만 하면 못 잡고, 치고 빠지면 잡고, 욕심내면 위험하다. 반격하는 보스는 나눠 맞을 사람이 있어야 잡는다."""
        plain, found = CLIMB.check()["odds"], with_boss().check()
        fight = found["fights"][BOSS["stage"]]
        self.assertFalse(fight["endless"])
        self.assertEqual({row["hp"] for row in fight["people"].values()}, {BOSS["hp"]})        # 몇 명이 하든 같다
        self.assertLessEqual(fight["people"][4]["stand"], boss.LIMITS["stand"])
        self.assertGreater(sum(fight["people"][4]["after"][200].values()), .9)
        self.assertGreaterEqual(boss.worth(fight["best"][200], 200, fight["body"]), 2 * fight["stand"])
        self.assertGreaterEqual(fight["one"], boss.LIMITS["one"])                                  # 인원 보정으로 받은 목숨 덕분이다
        none = with_boss(CLIMB.changed(lives=0)).check()["fights"][BOSS["stage"]]
        self.assertLess(none["one"], boss.LIMITS["one"])
        quiet = with_boss(fights=False, blows=None, hp=620).check()["fights"][BOSS["stage"]]
        self.assertGreaterEqual(quiet["one"], boss.LIMITS["one"])
        self.assertEqual(quiet["body"], 0)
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
        back = found[f"boss {n} first"]
        self.assertIn(f'All, "entry {n + 1}", "entry {n}")', back)
        self.assertIn(f'Switch("{recipe.SLAIN}", not set)', back)
        # 마지막 스테이지에 두면 한 명만 끝에 닿아서는 이기지 못한다
        last = with_boss()
        last.bosses = {len(last.steps): {**last.bosses[n], "stage": len(last.steps)}}
        found = self.script(last)
        self.assertIn(slain, found["win"])
        self.assertIn('All, "goal", ', found[f"boss {len(last.steps)} first"])

    def test_boss_comes_once_and_never_heals(self):
        n, found = BOSS["stage"], self.script(with_boss())
        order = list(found)
        self.assertLess(order.index(f"boss {n} is dead"), order.index(f"boss {n} comes"))
        come = found[f"boss {n} comes"]
        self.assertNotIn("Preserve Trigger", come)
        self.assertIn(f'Set Switch("{recipe.OUT}", set)', come)
        self.assertIn(f'Set Alliance Status("{CLIMB.text["force_players"]}", Enemy)', come)        # 원본대로 반격한다
        quiet = self.script(with_boss(fights=False, blows=None))[f"boss {n} comes"]
        self.assertEqual(come.replace("Enemy)", "Ally)"), quiet)
        self.assertNotIn("Modify Unit Hit Points", "".join(found.values()))
        # 사람 수마다 다른 체력은 사용자가 바랄 때만
        hps = [400, 520, 600, 620, 720, 850]
        self.refused("사람 수마다", hp=hps)
        d = CLIMB.changed(options={"boss": {**BOSS, "hp": hps}}, bend={"headcount": "여럿이면 보스도 세게"})
        found = self.script(d)
        percents = [int(re.search(r"Modify Unit Hit Points\(.*?, (\d+), 0, \"boss \d+\"\)", found[f"boss {n} for {people}"])[1]) for people in range(1, 7)]
        self.assertEqual(percents, [boss.shown(hps, people)[0] for people in range(1, 7)])

    def test_two_bosses(self):
        """목록으로 적으면 보스가 여럿이다. 스위치와 로케이션이 따로고, 같은 유닛은 못 쓴다."""
        x, y = min(p for p, c in CLIMB.at.items() if c == "." or c.isdigit())
        lane9 = CLIMB.shape(9)
        spots = [(a, b) for a, b in {q for p in lane9 for q in design.near4(*p)} - set(CLIMB.at) if len(set(design.near4(a, b)) & lane9) >= 2
                 and not (set(design.near4(a, b)) & CLIMB.path_tiles - lane9)]
        second = {**copy.deepcopy(BOSS), "stage": 9, "at": list(min(spots)), "unit": "Jim Raynor (Marine)"}
        del second["steps"]
        d = CLIMB.changed(options={"boss": [second, BOSS]})
        self.assertEqual(sorted(d.bosses), [9, 13])
        text = recipe.triggers(d)
        for trace in ('"boss 9"', '"boss 13"', "Switch113", "Switch114"):
            self.assertIn(trace, text)
        with self.assertRaisesRegex(Refused, "다른 데서도 쓰는"):
            CLIMB.changed(options={"boss": [{**second, "unit": BOSS["unit"]}, BOSS]})

    def test_broken_options_are_refused(self):
        text = BOSS["text"]
        for why, values in (
                ("를 모두 적고", {"hp": None}), ("를 모두 적고", {"armor": 3}), ("쓸 수 없습니다", {"unit": "Hunter Killer"}),
                ("쓸 수 없습니다", {"unit": "없는 유닛"}), ("비콘이 있는 스테이지", {"stage": 14}), ("비콘이 있는 스테이지", {"stage": "13"}),
                ("보스 체력(", {"hp": "500"}), ("보스 체력(", {"hp": [500] * 5}), ("보스 체력(", {"hp": 10}), ("steps 의 걸음", {"steps": ["snow a 840"]}),
                ("빈칸이어야", {"at": [30, 46]}), ("두 군데 이상", {"at": [29, 44]}), ("보스가 설 칸", {"at": "29,46"}),
                ("같은 꼴", {"steps": ["snow 1 840"]}), ("steps 의 걸음", {"steps": 840}), ("를 모두 적습니다", {"text": {"name": "보스"}}),
                ("options.boss.text", {"text": {**text, "name": "이름이 열두 글자를 넘는 보스"}}), ("options.boss.text", {"text": {**text, "down": ""}})):
            with self.subTest(why=why, values=values):
                self.refused(why, **values)
        with self.assertRaisesRegex(Refused, "options 에 적을 수 있는 것"):
            CLIMB.changed(options={"bos": BOSS})
        self.refused("때리는 무기가 없습니다", CLIMB.changed(units={**CLIMB.units, "runner": "Terran Medic"}))

    def test_dull_fights_are_refused(self):
        self.refused("서서 때리기만 하다", hp=200)
        self.refused("보다 어렵습니다", hp=4000)
        fast = {"steps": ["snow 1 504", "rock 2 504", "snow 3 504"], "hp": 620}
        self.refused("빠질 까닭이 적으니", fights=False, blows=None, **fast)
        d = with_boss(blows=8)                      # 반격하는 보스는 놀 수는 있으니 알리기만 한다
        d.check()
        self.assertTrue(any("빠질 까닭이 적으니" in line for line in d.notes), d.notes)

    def test_how_many_blows_a_runner_takes(self):
        """원본의 저글링(체력 15, 방어력 3)은 보스의 피해 5 를 여덟 대 맞으면 죽는다. 그 대수가 blows 의 기본값이다."""
        with unittest.mock.patch.dict(boss.TOUGH, {"원본": (15, 0, 3, 1)}):
            self.assertEqual(boss.endures(5, "원본", BOSS["unit"]), boss.BLOWS)
        self.assertEqual(boss.endures(20, "Zerg Zergling", "Fenix (Zealot)"), 1)        # 한 번에 두 발
        self.assertEqual(boss.endures(20, "Protoss Zealot", BOSS["unit"]), 3 + 6)       # 방패 60, 그다음 방어력 1
        self.assertEqual(boss.endures(20, "Zerg Hydralisk", "Sarah Kerrigan (Ghost)"), 8)       # 진동형은 중형에게 반
        for runner in boss.TOUGH:
            for unit in boss.GUNS:
                for blows in (1, 8, 20):
                    damage, body = boss.strength({"unit": unit, "blows": blows}, runner)
                    self.assertEqual(body, boss.endures(damage, runner, unit))
                    self.assertTrue(damage == 1 or body >= blows, (runner, unit, blows))
                    self.assertFalse(any(body > boss.endures(v, runner, unit) >= blows for v in range(1, 256)), (runner, unit, blows))
        self.refused("blows 는", fights=False)
        self.refused("blows 는", blows=0)
        self.refused("blows 는", fights="yes")

    def test_a_boss_that_reaches_the_safe_ground_is_refused(self):
        self.refused("쉬는 사람까지 맞으니", unit="Sarah Kerrigan (Ghost)")
        d = with_boss(unit="Sarah Kerrigan (Ghost)", fights=False, blows=None, hp=620)
        d.check_boss()
        self.assertFalse(any("쉬는 사람까지" in fault for fault in d.faults), d.faults)

    def test_bosses_outside_our_table(self):
        """표에 없는 보스도 같은 자로 잰다. 숨은 보스는 사람에게 보이고, 숨은 사람은 보스에게 보인다."""
        d = with_boss(unit="Zeratul (Dark Templar)")
        fight = d.check()["fights"][BOSS["stage"]]
        self.assertEqual(d.bosses[BOSS["stage"]]["body"], 12)
        self.assertGreater(sum(fight["people"][4]["after"][200].values()), .9)
        self.assertIn('Run AI Script("+Vi6")', self.script(d)["see what is hidden"])
        self.assertNotIn("see what is hidden", self.script(with_boss()))
        d = with_boss(CLIMB.changed(units={**CLIMB.units, "runner": "Protoss Dark Templar"}), hp=4000)
        self.assertEqual(re.findall(r"\+Vi(\d)", self.script(d)["the boss sees everyone"]), list("012345"))
        # 못 때리는 보스는 막지 않고 맞기만 하게 한다. 때리면 죽는 보스는 저절로 잡히니 막는다
        d = with_boss(unit="Zerg Defiler")
        self.assertEqual((d.bosses[BOSS["stage"]]["damage"], d.bosses[BOSS["stage"]]["body"]), (0, 0))
        self.assertTrue([n for n in d.notes if "맞기만 합니다" in n])
        self.assertIn("Ally)", self.script(d)[f"boss {BOSS['stage']} comes"])
        self.refused("저절로 잡힙니다", unit="Infested Terran")
        with_boss(unit="Infested Terran", fights=False, blows=None, hp=620)
        self.refused("들어가지 않습니다", unit="Protoss Dragoon")
        self.refused("하늘을 때리는 무기가 없습니다", unit="Zerg Mutalisk")
        with_boss(CLIMB.changed(units={**CLIMB.units, "runner": "Terran Ghost"}), unit="Zerg Mutalisk")

    def test_zerg_bosses_heal(self):
        """저그 보스는 체력이 저절로 찬다. 그만큼 덜 깎이고, 오래 걸릴수록 더 그렇다."""
        visit = {"hits": 10, "ms": 4200, "blows": 0, "lived": {200: 1.0}}
        self.assertEqual(boss.net(5, visit, 0), 5)
        self.assertAlmostEqual(boss.net(5, visit, boss.HEAL), 5 - 4 / 256 * 100 * 2 / 10)
        self.assertGreater(boss.net(5, visit, boss.HEAL, 4), boss.net(5, visit, boss.HEAL))
        self.assertEqual(boss.finish(500, 2, 0, visit, 200), ({}, 0.0))
        self.assertEqual(with_boss(unit="Zerg Defiler").bosses[BOSS["stage"]]["heal"], boss.HEAL)
        self.assertEqual(with_boss().bosses[BOSS["stage"]]["heal"], 0)

    def test_damage_follows_size_and_kind(self):
        self.assertEqual(boss.arms("Zerg Hydralisk", "Zerg Defiler")[0], 7)             # 폭발형은 중형에게 3/4
        self.assertEqual(boss.arms("Terran Firebat", "Zerg Zergling")[::5], (8, 24))    # 불은 적게 들어가는 셈과 많이 들어가는 셈을 따로 둔다
        self.assertEqual(boss.arms("Devouring One (Zergling)", "Zerg Zergling")[:2], (10, 4))
        self.assertEqual(boss.arms("Terran Ghost", "Zerg Mutalisk")[3], 7)

    def test_sharing_the_blows_helps(self):
        visit = {"hits": 10, "blows": 5, "lived": {200: 1.0}}
        self.assertEqual(boss.finish(500, 2, 5, visit, 200), ({2: 1.0}, 10.0))             # 안 맞으면 안 죽는다
        self.assertEqual(boss.finish(500, 2, 5, visit, 200, 10)[0], {})                     # 한 몸이 15대, 두 몸이면 30대
        self.assertEqual(boss.finish(500, 2, 5, visit, 200, 51)[0], {2: 1.0})

    def test_other_choices_still_work(self):
        """--beat 는 보스가 정한 걸음을 바꾼다."""
        n, change = BOSS["stage"], Options.change
        same = change(self, with_boss())
        self.assertEqual((same.steps, recipe.triggers(same)), (with_boss().steps, recipe.triggers(with_boss())))
        slower = change(self, with_boss(), "beat", f"{n}=x1.1", "players", 2)
        self.assertEqual([w for *_, w in slower.steps[n]], [924] * 3)
        self.assertEqual(slower.bosses[n]["hp"], [BOSS["hp"]] * 2)
        change(self, with_boss(), "beat", f"{n}=x1.1").check()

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
        x, y = s.bosses[0]["at"]
        self.assertEqual((s.bosses[0]["stage"], x), (1, 2 + 6 + 2))
        self.assertNotIn((x, y), s.at)
        self.assertEqual((s.at[x - 1, y], s.at[x + 1, y]), ("1", "2"))
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, "options 의 boss"):
                s.save(os.path.join(folder, "a.json"))
            s.save(os.path.join(folder, "a.json"), options={"boss": {"hp": [100]}})
            self.assertEqual(json.loads(Path(folder, "a.json").read_text(encoding="utf-8"))["options"]["boss"], {**s.bosses[0], "hp": [100]})


def with_speed(base=CLIMB, more=None, **values):
    """예시 설계에 빠르기를 얹는다. 예시와 같은 폴더에 있는 것으로 쳐서 글이 겹친다고 하지 않는다."""
    return base.changed(options={"eud_speed": {**SPEED, **values}, **(more or {})})


class Play:
    """사람과 컴퓨터의 트리거를 한 판정씩 돌려 본다. 유닛은 만들어진 때의 topSpeed 를 지니고 다닌다.

    지우거나 죽은 유닛은 그 판정이 끝날 때까지 Command 셈에 남는다. OpenBW 의 kill_unit 이 죽는 명령만 걸고 다음 프레임에 치우기 때문이다.
    아무도 없는 자리에 Set Deaths 와 Create Unit 을 하면 게임이 무시한다. 여기서도 버리고 lost 에 적는다. 없는 자리는
    안 들어온 사람, 나갔거나 진 사람, P9~P12 다. Wait 가 든 트리거(하이퍼 트리거, 보통 폭탄)는 돌리지 않는다. 거기서 죽이는 것은 시험이 한다.
    박자를 세는 폭탄(clock.py)은 그대로 돈다. 자리는 로케이션 이름으로만 안다. 순찰하는 유닛의 자리는 "mover 번호" 하나로 친다."""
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
        self.lit, self.score, self.timer = {}, {}, 0    # 사람마다 밝힌 자리, 점수, 남은 시간

    @staticmethod
    def place(name):
        return re.sub(r"^way (\d+-\d+)-\d+$", r"mover \1", name)

    @staticmethod
    def like(unit, kind):
        return unit[4] == kind or kind == "Men"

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
        found = [u for u in self.units if u[0] in names and self.like(u, kind) and (where is None or u[3] and u[1] == self.place(where))]
        return self.NUMBER[how](len(found), int(want))

    def holds(self, me, name, a):
        if name == "Always":
            return True
        if name == "Countdown Timer":
            return self.NUMBER[a[0]](self.timer, int(a[1]))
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
        elif name == "Set Score":
            add(self.score, me, a[1], int(a[2]))
        elif name == "Set Countdown Timer":
            self.timer = int(a[1])
        elif a[1:2] == ["Map Revealer"]:
            self.lit[me] = [] if name == "Remove Unit" else [*self.lit.get(me, []), a[3]]
        elif name == "Create Unit":
            self.units += [[*self.who(a[0], me), self.place(a[3]), self.memory.get(TOP), True, a[1]] for _ in range(int(a[2]))]
        elif name in ("Remove Unit", "Move Unit", "Kill Unit", "Kill Unit At Location", "Remove Unit At Location"):
            where = a[3] if name != "Remove Unit" and name != "Kill Unit" else "Anywhere"
            for u in self.units:
                if u[0] in self.who(a[0], me) and self.like(u, a[1]) and u[3] and self.place(where) in ("Anywhere", u[1]):
                    u[3], u[1] = (True, self.place(a[4])) if name == "Move Unit" else (False, u[1])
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
        self.time, self.timer = self.time + 1, max(0, self.timer - 1)

    def go(self, who, where):
        """이 사람의 유닛 하나가 거기 닿는다."""
        self.mine(who)[0][1] = where
        self.turn()

    def die(self, who):
        self.units = [u for u in self.units if u[0] != who]
        self.turn()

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
            if n in d.bosses:
                for _ in range(recipe.SETTLED + 2):
                    game.turn()
                self.assertEqual(sum(u[4] == d.bosses[n]["unit"] for u in game.units), 1)
                game.mine()[0][1] = f"entry {n + 1}"        # 보스가 살아 있으면 못 넘어간다
                game.turn()
                self.assertEqual((f"Switch{n}" in game.switch, game.mine()[0][1]), (True, f"entry {n}"))
                game.units = [u for u in game.units if u[4] != d.bosses[n]["unit"]]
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
                    self.assertEqual(game.hurt, [])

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

    SOME = [(n,) for n in range(1, 7)] + [(1, 2), (3, 6), (2, 4, 5), (1, 2, 3, 4, 5, 6)]
    WAIT = {"text": {**SPIRAL.text, "wait": "\x07도착", "timeup": "\x06끝", "lives": "\x07목숨 {lives}개"}}

    def gather(self, rules, seats, leaving=None, **values):
        """모여야 넘어가는 규칙으로 끝까지. 모자란 동안은 안 넘어가고, 먼저 온 사람은 붙들려 있다."""
        d = SPIRAL.changed(rules=rules, **{**self.WAIT, **values})
        game, gone = self.start(d, seats), []
        for n in d.steps:
            left = [p for p in game.people if p not in game.over]
            if leaving and leaving[0] == n:
                game.leave(gone.append(left[leaving[1]]) or gone[-1])
                left.remove(gone[-1])
                game.turn()
            there = "goal" if n == len(d.steps) else f"entry {n + 1}"
            need = d.need(len(left))
            for i, who in enumerate(left[:need], 1):
                self.assertIn(f"Switch{n}", game.switch, (n, i))
                game.go(who, there)
                if i < need:
                    game.go(who, "너머")         # 다음 구간으로 새어 나가면 도로 데려온다
                    self.assertEqual({u[1] for u in game.mine(who)}, {there})
            game.turn()
            game.turn()
        self.assertEqual(game.over, {p: "left" if p in gone else "Victory" for p in game.people})
        self.assertEqual(game.lost, [])

    def test_everyone_or_some_must_arrive(self):
        for rules in ({"advance": "all"}, {"advance": "all", "short": "lose"}, {"advance": "half"}, {"advance": 3, "short": "lose"}):
            for seats in self.SOME:
                with self.subTest(rules=rules, seats=seats):
                    self.gather(rules, seats)
            for seats, leaving in (((1, 4), (3, 0)), ((2, 3, 6), (7, 1)), ((1, 2, 3, 4, 5, 6), (18, 5))):
                with self.subTest(rules=rules, seats=seats, leaving=leaving):
                    self.gather(rules, seats, leaving)

    def test_short_of_people(self):
        """모자라면 지는 규칙과, 남은 사람이 다 오면 넘어가는 규칙."""
        for short, end in (("lose", "Defeat"), ("go", None)):
            d = SPIRAL.changed(rules={"advance": "all", "short": short}, lives=0, **self.WAIT)
            game = self.start(d, (1, 3, 5))
            game.die("Player 3")
            game.turn()
            self.assertEqual(set(game.over.values()), {end} if end else set())
            if not end:
                game.go("Player 1", "entry 2")
                self.assertIn("Switch1", game.switch)
                game.go("Player 5", "entry 2")
                self.assertIn("Switch2", game.switch)
        # 여분 목숨이 남은 사람은 곧 다시 나오니 모자란 것이 아니다
        game = self.start(SPIRAL.changed(rules={"advance": "all", "short": "lose"}, lives=1, **self.WAIT), (2, 4))
        game.die("Player 4")
        self.assertEqual((game.over, len(game.mine("Player 4")), game.bank["Player 4", "ore"]), ({}, 1, 0))
        game.die("Player 4")
        game.turn()
        self.assertEqual(set(game.over.values()), {"Defeat"})

    def test_more_lives_for_more_people_are_still_waited_for(self):
        """혼자일 때 목숨이 0 이어도, 여럿일 때 받은 목숨으로 곧 나올 사람을 모자란 사람으로 세지 않는다."""
        d = SPIRAL.changed(rules={"advance": "all", "short": "lose"}, lives=[0, 2, 2, 2, 2, 2], bend={"headcount": "여럿이면 넉넉하게"}, **self.WAIT)
        game = self.start(d, (2, 4, 5))
        game.die("Player 4")
        game.turn()
        self.assertEqual((game.over, len(game.mine("Player 4")), game.bank["Player 4", "ore"]), ({}, 1, 1))

    def test_a_time_limit_with_endless_lives(self):
        d = SPIRAL.changed(rules={"minutes": 5}, lives="endless", **self.WAIT)
        game = self.start(d, (2, 6))
        for _ in range(5):
            game.die("Player 6")
            self.assertEqual(len(game.mine("Player 6")), 1)
        game.timer = 1
        game.turn()
        self.assertEqual(game.over, {})
        game.turn()
        self.assertEqual(game.over, {"Player 2": "Defeat", "Player 6": "Defeat"})

    def test_race(self):
        """저마다 따로 가고, 죽으면 자기 비콘으로 돌아가고, 먼저 닿은 사람만 이긴다. 함께 닿으면 함께 이긴다."""
        d, last = RACE, len(RACE.steps)
        for seats in self.SOME:
            for tie in (False, True) if len(seats) > 1 else (False,):
                with self.subTest(seats=seats, tie=tie):
                    game = self.start(d, seats)
                    first, *rest = game.people[::-1]        # 뒷번호가 앞서간다
                    home = 1
                    for n in range(2, last + 1):
                        game.go(first, f"entry {n}")
                        game.turn()
                        home = n if d.beacon(n) else home
                        self.assertEqual((game.bank[first, "gas"], game.score[first], len(game.mine(first))), (n, n, max(1, d.beacon(n))))
                        self.assertIn(f"entry {n + 1}" if n < last else "goal", game.lit[first])
                        for p in rest:
                            self.assertEqual((game.bank[p, "gas"], len(game.mine(p))), (1, 1))
                    game.die(first)
                    self.assertEqual({(u[1]) for u in game.mine(first)}, {f"entry {home}"})
                    self.assertEqual(game.bank[first, "gas"], home)
                    for n in range(home + 1, last + 1):
                        game.go(first, f"entry {n}")
                    if tie:
                        for n in range(2, last + 1):
                            game.go(rest[0], f"entry {n}")
                        game.mine(rest[0])[0][1] = "goal"
                    game.go(first, "goal")
                    for _ in range(45):
                        game.turn()
                    winners = {first, rest[0]} if tie else {first}
                    self.assertEqual(game.over, {p: "Victory" if p in winners else "Defeat" for p in game.people})
                    self.assertEqual(game.lost, [])

    def test_race_goes_on_when_the_leader_leaves(self):
        game = self.start(RACE, (1, 3, 4))
        for n in range(2, 6):
            game.go("Player 3", f"entry {n}")
        game.leave("Player 3")
        for n in range(2, len(RACE.steps) + 1):
            game.go("Player 1", f"entry {n}")
        game.go("Player 1", "goal")
        for _ in range(45):
            game.turn()
        self.assertEqual(game.over, {"Player 1": "Victory", "Player 3": "left", "Player 4": "Defeat"})

    def test_bombs_and_walkers_kill_on_the_clock(self):
        """터지는 틱에 그 칸에 선 사람만 죽고, 순찰에 닿으면 언제든 죽는다. 구간이 끝나면 순찰과 예고가 사라진다."""
        d = SQUAD.changed(lives=0, rules={"advance": "one"})
        game = self.start(d, (1, 2))
        spot = next(name for name, *_ in recipe.locations(d) if name.startswith("bomb 1-"))
        for _ in range(d.waves(1).loop + 1):
            game.mine("Player 1")[0][1] = spot if game.mine("Player 1") else None
            game.turn()
            if not game.mine("Player 1"):
                break
        self.assertEqual((len(game.mine("Player 1")), len(game.mine("Player 2"))), (0, 1))
        for n in (2, 3):
            game.go("Player 2", f"entry {n}")
        for _ in range(3):
            game.turn()
        walkers = lambda: [u for u in game.units if u[4] == d.units["tiger"]]
        self.assertEqual(len(walkers()), 1)
        for _ in range(2 * d.waves(3).loop):        # 몇 바퀴를 돌아도 하나뿐이다
            game.turn()
        self.assertEqual(len(walkers()), 1)
        game.go("Player 2", "entry 4")              # 비콘이라 1번도 되살아난다
        for _ in range(3):
            game.turn()
        self.assertEqual((len(walkers()), len(game.mine("Player 1"))), (0, 1))
        self.assertEqual(game.lost, [])

    def test_runner_changes_at_the_beacon(self):
        """절반이 와야 하고, 가운데 비콘에서 유닛이 바뀌고, 마지막 보스를 잡아야 이긴다."""
        for seats in ((3,), (2, 5), (1, 2, 3, 4, 5, 6)):
            with self.subTest(seats=seats):
                d = SQUAD
                game = self.start(d, seats)
                for n in d.steps:
                    self.assertEqual({u[4] for u in game.mine()}, {d.runner(n)}, n)
                    self.assertEqual({len(game.mine(p)) for p in game.people}, {max([d.beacon(k) for k in d.steps if k <= n and d.beacon(k)][-1:] or [1])})
                    if n in d.bosses:
                        for _ in range(recipe.SETTLED + 2):
                            game.turn()
                        game.go(game.people[0], "goal")
                        self.assertEqual({u[1] for u in game.mine(game.people[0])}, {f"entry {n}"})
                        game.units = [u for u in game.units if u[4] != d.bosses[n]["unit"]]
                        game.turn()
                    for who in game.people[:d.need(len(seats))]:
                        game.go(who, "goal" if n == len(d.steps) else f"entry {n + 1}")
                    for _ in range(3):
                        game.turn()
                self.assertEqual(set(game.over.values()), {"Victory"})
                self.assertEqual(game.lost, [])

    def test_only_present_seats_are_written(self):
        """맵에서 값을 적거나 유닛을 만드는 자리는 트리거를 돌리는 사람 자신이거나 컴퓨터 P7, P8 뿐이다."""
        kinds = {**self.KINDS, "경주": lambda: RACE, "분대": lambda: SQUAD}
        for kind, make in kinds.items():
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
            self.assertNotRegex(text, "Memory|Remove Unit\\(\"Current Player\", \"Zerg|" + recipe.SWAP)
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
        self.assertEqual(len(order), 8)     # 빠르기 5줄, 유닛, 리빌러 둘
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
        self.refused("보다 쉽습니다", speeds=[100, 100, *[150] * 15, 130])
        limit = pace.LIMITS["habit"]
        with unittest.mock.patch.dict(pace.LIMITS, habit=.01):
            self.refused("원래 박자대로 가도")
        self.assertEqual(pace.LIMITS["habit"], limit)

    def test_any_runner_can_change_speed(self):
        """표에 없던 유닛. 속업을 타고난 영웅은 게임이 1.5배 하므로 그만큼 나눠 적고, 미끄러지는 유닛의 회전은 그대로 둔다."""
        top = lambda runner: int(re.search(r"Set To, (\d+)", pace.writes(runner, 100, True)[0])[1])
        for runner in ("Infested Terran", "Terran SCV", "Hunter Killer (Hydralisk)", "Devouring One (Zergling)"):
            kinds.learn(runner)
            self.assertEqual(len(pace.writes(runner, 130, True)), 3 if runner == "Terran SCV" else 5)
        self.assertEqual(top("Hunter Killer (Hydralisk)"), round(3.66 * 256))
        self.assertEqual(top("Terran SCV"), 1280)
        with_speed(CLIMB.changed(units={**CLIMB.units, "runner": "Infested Terran"})).check()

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
        self.assertEqual((sorted(same.bosses), same.players), ([13], 3))
        way = d.course(13)
        self.assertEqual(boss.Fight(*way, "Zerg Zergling", d.bosses[13]["at"], d.bosses[13]["unit"], 0, d.pace(13)).field.speed, 5.49 * .75)
        d.check()
        text = recipe.triggers(d)
        self.assertLess(text.index("Set Memory Masked"), text.index("Remove Unit(\"Current Player\", \"Zerg"))


class Asked(unittest.TestCase):
    """사용자가 할 법한 말이 코드를 안 고치고 설계만으로 되는가. NOTES.md 의 "이렇게 말하면" 표와 같은 것들이다."""
    ROWS = {
        "먼저 도착한 사람이 이기는 경주로": (CLIMB, {"rules": {"win": "first"}, "lives": "endless", "level": "hard"}),
        "모두 도착해야 다음으로": (CLIMB, {"rules": {"advance": "all"}, "lives": 1}),
        "절반은 살아서 와야 이김": (CLIMB, {"rules": {"advance": "half", "short": "lose"}, "lives": 1}),
        "15분 안에 못 깨면 지게, 목숨은 무한": (CLIMB, {"rules": {"minutes": 15}, "lives": "endless", "level": "easy"}),
        "아주 어렵게": (CLIMB, {"level": "brutal", "party": 2, "lives": 0}),
        "쉽게, 여섯이 할 거야": (CLIMB, {"level": "easy", "party": 6, "lives": 1}),
        "앞은 눈밭, 뒤는 진흙 느낌으로": (CLIMB, {"floor": [{"from": "A", "pad": "Snow", "bomb": "Ice"}, {"from": "J", "pad": "Snow", "bomb": "Dirt"}]}),
        "중간 비콘부터 레이너로": (CLIMB, {"beacons": {"E": 1, "I": 1, "M": 2, "P": {"bodies": 2, "runner": "Jim Raynor (Marine)"}},
                              "beat": {16: 1.5, 17: 1.5, 18: 1.5}}),
        "비콘 밟으면 소리, 죽은 횟수 점수판": (CLIMB, {"sounds": {"checkpoint": "sound\\Misc\\Button.wav"}, "board": "deaths"}),
        "여섯이 할 때도 목숨 넉넉하게, 혼자는 하드코어로": (CLIMB, {"lives": [0, 0, 1, 1, 2, 2], "bend": {"headcount": "여섯이 할 때도 목숨 넉넉하게"}, "level": "easy"}),
        "터지기 전에 살짝 표시해 줘": (CLIMB, {"warn": 252, "units": {**CLIMB.units, "warn": "Zerg Scourge"}}),
        "처음부터 다 보이게": (CLIMB, {"reveal": {"how": "all", "why": "산 전체를 보면서 올라가고 싶다"}}),
        "까만 우주에 길만": (RACE, {"scenery": {}, "rect": "", "bare": True}),
    }

    def test_ten_things_people_say(self):
        said = {"wait": "\x07도착!", "first": "\x03누가 도착!", "timeup": "\x06시간 끝", "board": "죽은 횟수", "swap": "\x03유닛이 바뀝니다",
                "lives": "\x07목숨 {lives}개", "respawn": "\x06다시 나왔습니다"}
        for words, (base, change) in self.ROWS.items():
            with self.subTest(words=words):
                change = copy.deepcopy(change)
                stages = copy.deepcopy(base.raw["stages"])
                for n, by in change.pop("beat", {}).items():
                    stages[n - 1]["steps"] = [f"{s.rsplit(' ', 1)[0]} {round(int(s.rsplit(' ', 1)[1]) * by)}" for s in stages[n - 1]["steps"]]
                if warn := change.pop("warn", 0):
                    stages = [{**row, "warn": warn} for row in stages]
                if change.pop("bare", False):
                    change["map"] = [re.sub("[a-z]", " ", row) for row in base.rows]
                d = base.changed(stages=stages, text={**said, **base.text}, **change)
                d.check()
                for b in blocks(recipe.triggers(d)):
                    self.assertLessEqual(b.split("Actions:")[1].count(";\n"), ACTIONS)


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
        for want in (rf"표시 이름: {BOSS['text']['name']} ", r"기본값 +: 아니오", rf"체력 +: {BOSS['hp']} "):
            self.assertRegex(saved, want)
        self.assertRegex(made.run("unitdef", "get", made.path, d.units["runner"]), r"기본값 +: 예")   # 때리는 쪽은 그대로다
        damage = struct.unpack_from("<130H", self.sections(made)["UNIx"], 228 * 16)
        self.assertEqual(damage[0], 6)      # 기본값을 끄면 맵의 피해 표를 쓴다. 비어 있으면 안 된다
        quiet = self.make(with_boss(fights=False, blows=None, hp=620))
        usual = struct.unpack_from("<130H", self.sections(quiet)["UNIx"], 228 * 16)
        self.assertEqual({i: v for i, (v, was) in enumerate(zip(damage, usual)) if v != was}, {boss.GUNS[BOSS["unit"]][0]: d.bosses[BOSS["stage"]]["damage"]})
        stats = {v["name"]: v for v in json.loads(made.run("unit-stats", made.install, "--json")).values()}
        for unit, (gun, shots, cool, reach, kind) in boss.GUNS.items():
            row = stats[unit]
            self.assertEqual([row[f"ground_{k}"] for k in ("weapon", "hits", "cooldown", "range", "dmg_factor", "dmg_type")], [gun, shots, cool, reach, 1, kind], unit)
        for unit, (hp, shields, armor, size) in boss.TOUGH.items():
            row = stats[unit]
            self.assertEqual((row["hp"], row["shields"], row["armor"], row["size"]), (hp, shields, armor, size), unit)

    def test_new_ways_to_play_read_back(self):
        """경주, 순찰, 예고, 네모 지형, 유닛 바꾸기, 소리, 점수판이 든 맵."""
        for d in (RACE, SQUAD):
            made = self.make(d)
            self.same_triggers(made, recipe.triggers(d))
            self.same_places(made, recipe.locations(d))
            self.nothing_open(made)
        with self.assertRaisesRegex(Refused, "설치본에 없습니다"):
            self.make(RACE.changed(sounds={"win": "sound\\Misc\\Nothing.wav"}))

    def test_new_bomb_and_boss_read_back(self):
        """전에는 거절하던 유닛을 폭탄과 보스로 쓴 맵. 저장본에 그 유닛이 있고, 보스의 이름, 체력, 무기 피해가 맞다."""
        unit = "Zeratul (Dark Templar)"
        d = with_boss(CLIMB.changed(units={**CLIMB.units, "rock": "Terran Ghost", "snow": "Infested Terran"}), unit=unit)
        made = self.make(d)
        self.same_triggers(made, text := recipe.triggers(d))
        for kind in ("Terran Ghost", "Infested Terran", unit):
            self.assertIn(f'"{kind}"', made.trigger_text())
        self.assertIn("+Vi6", text)
        self.nothing_open(made)
        self.assertRegex(made.run("unitdef", "get", made.path, unit), rf"(?s)기본값 +: 아니오.*체력 +: {BOSS['hp']} ")
        damage = struct.unpack_from("<130H", self.sections(made)["UNIx"], 228 * 16)
        self.assertEqual((damage[85], damage[86]), (d.bosses[BOSS["stage"]]["damage"], 45))       # 다른 다크 템플러의 무기는 그대로다

    def test_new_runner_with_speeds_reads_back(self):
        d = with_speed(CLIMB.changed(units={**CLIMB.units, "runner": "Infested Terran"}))
        made = self.make(d)
        self.same_triggers(made, recipe.triggers(d))
        self.assertIn('Create Unit("Current Player", "Infested Terran"', made.trigger_text())
        self.assertRegex(made.run("eud", "check", made.path), rf"모두 +: {5 + 3 * sum(bool(d.shifted(n)) for n in d.steps)}군데")

    def test_new_warning_and_walker_read_back(self):
        d = RACE.changed(units={**RACE.units, "warn": "Protoss Observer", "guard": "Infested Kerrigan (Infested Terran)"})
        made = self.make(d)
        self.same_triggers(made, recipe.triggers(d))
        self.same_places(made, recipe.locations(d))
        self.assertIn("+Vi7", made.trigger_text())          # 옵저버는 늘 숨어 있어 시야를 나눠 보여 준다
        for kind in ("Protoss Observer", "Infested Kerrigan (Infested Terran)"):
            self.assertIn(f'"{kind}"', made.trigger_text())

    def test_runner_name_shows_in_the_game(self):
        """이름만 적으면 게임에 원래 이름이 나온다. 기본값을 끄고 능력치를 그대로 적는다."""
        made = self.make(CLIMB.changed(text={**CLIMB.text, "runner_name": "등산객"}))
        saved = made.run("unitdef", "get", made.path, "Zerg Zergling")
        for want in (r"표시 이름: 등산객 ", r"기본값 +: 아니오", r"체력 +: 35 "):
            self.assertRegex(saved, want)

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
