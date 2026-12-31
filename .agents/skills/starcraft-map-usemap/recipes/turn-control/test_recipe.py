#!/usr/bin/env python3
"""골격 검사. 원본 맵 없이 돈다: python3 test_recipe.py [클래스 이름]

SPLASH_CLI 와 SC_INSTALL 이 있어야 한다. Turns 는 차례 모의, Refuse 는 망친 설계 거절, Map 은 실제로 만든 맵을 본다.
"""
import copy
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

import recipe
import engine
import fight
import quality
import turns
from layout import scmap

sys.path.insert(0, os.path.join(recipe.HERE, "..", "..", "scripts"))
import check_map  # noqa: E402

MARK = "※"
HANGUL = re.compile("[가-힣]")
RIVER, FROST = "river-court.json", "frost-relay.json"
# 얹어 보는 예: 3판을 깨면 기회를 하나 돌려준다 (NOTES.md 의 예 2)
BONUS = f'''Trigger("Player 7"){{
Conditions:
	{engine.var("st", engine.WON)};
	{engine.var("stage", 3)};

Actions:
	{engine.put("left", 1, "Add")};
	Preserve Trigger();
}}'''


def rows_of(needs, seconds=10.):
    """필요한 손놀림이 needs 인 판들의 어림 결과. 앞뒤 0.1 사이에서 0% 가 100% 로 바뀐다."""
    return [{"stage": i, "need": n, "seconds": seconds, "wins": [(h, min(1., max(0., .5 + (h - n) * 5))) for h in fight.LEVELS]}
            for i, n in enumerate(needs, 1)]


def example(name):
    return recipe.load(os.path.join(recipe.HERE, "examples", name))


def marked(v):
    """보이는 글의 모든 줄 앞에 표시를 붙인다."""
    if isinstance(v, str):
        return "\n".join(MARK + line for line in v.split("\n"))
    return [marked(x) for x in v] if isinstance(v, list) else {k: marked(x) for k, x in v.items()}


class Turns(unittest.TestCase):
    """차례가 막히지 않고, 원본의 규칙대로 돈다."""

    @classmethod
    def setUpClass(cls):
        cls.design = {f: example(f) for f in (RIVER, FROST)}
        cls.rows = {f: turns.parse(engine.Script(*x).text()) for f, x in cls.design.items()}

    def game(self, name, seats, odds=1.0, extra="", chances=None, **kw):
        design, units = self.design[name]
        if chances or extra:
            design = design | {"chances": chances or design["chances"]}
            rows = turns.parse(engine.Script(design, units).text(extra))
        else:
            rows = self.rows[name]
        n = len(design["stages"])
        g = turns.Game(rows, design, seats, odds if isinstance(odds, list) else [odds] * n, [15] * n, **kw).run()
        self.assertLessEqual(g.present, set(g.result), "끝나지 않았다")
        self.assertEqual(g.problems, [])
        return g

    def test_every_headcount_ends(self):
        for name, (design, _) in self.design.items():
            n = len(design["stages"])
            for case in turns.CASES:
                for people in range(1, design["people"] + 1):
                    for g in range(3):
                        with self.subTest(name=name, case=case, people=people, game=g):
                            played = turns.play(self.rows[name], design, case, people, g, [.7] * n, [15] * n)
                            self.assertLessEqual(played.present, set(played.result))
                            self.assertEqual(played.problems, [])

    def test_everyone_plays_in_order(self):
        """비콘에 먼저 올라간 차례대로 돌고, 한 바퀴 안에 같은 사람이 두 번 하지 않는다."""
        for people in range(2, 7):
            design, _ = self.design[RIVER]
            n = len(design["stages"])
            g = turns.Game(self.rows[RIVER], design, range(1, people + 1), [1] * n, [15] * n)
            order = [people, *range(1, people)]
            g.walk = {p: 2 + 1.5 * i for i, p in enumerate(order)}
            who = [t["who"] for t in g.run().turns]
            self.assertEqual(who, [order[i % people] for i in range(n)])

    def test_clear_moves_on_and_fail_hands_over(self):
        """깨면 다음 판, 못 깨면 다음 사람이 같은 판. 기회는 모두가 함께 쓴다."""
        design = self.design[RIVER][0]
        g = self.game(RIVER, [1, 3, 5], odds=.7, seed=4)
        for a, b in zip(g.turns, g.turns[1:]):
            self.assertEqual(b["stage"], a["stage"] + (a["how"] == "WON"))
            self.assertNotEqual(a["who"], b["who"])
        lost = sum(t["how"] == "LOST" for t in g.turns)
        self.assertGreater(lost, 0)
        end = set(g.result.values())
        self.assertEqual(end, {"Defeat"} if lost == design["chances"] else {"Victory"})
        self.assertEqual(sum(g.score.values()), sum(t["how"] == "WON" for t in g.turns))

    def test_one_chance_is_the_original(self):
        """기회가 1이면 원본처럼 누구든 한 번 못 깨는 순간 모두 진다."""
        g = self.game(RIVER, [1, 2, 3], odds=[1, 1, 0] + [1] * 13, chances=1)
        self.assertEqual([t["how"] for t in g.turns], ["WON", "WON", "LOST"])
        self.assertEqual(set(g.result.values()), {"Defeat"})

    def test_alone_to_the_end(self):
        for seat in range(1, 7):
            g = self.game(RIVER, [seat])
            self.assertEqual(g.result, {seat: "Victory"})
            self.assertLess(max(g.waits()), 10)
        self.assertEqual(self.game(RIVER, [2], odds=0.).result, {2: "Defeat"})
        said = [t for _, _, t in self.game(FROST, [1], odds=.6, seed=2).said]
        self.assertFalse([t for t in said if "뒷사람" in t], "혼자인데 다음 사람 이야기를 한다")

    def test_leaving_in_the_middle_of_a_turn(self):
        """싸우다 나가면 기회를 안 깎고 다음 사람이 같은 판을 처음부터 한다."""
        for people in (2, 4, 6):
            g = self.game(RIVER, range(1, people + 1), quit=[1])
            gone = next(i for i, t in enumerate(g.turns) if t["who"] == 1)
            self.assertEqual(g.turns[gone]["how"], "GONE")
            self.assertEqual(g.turns[gone + 1]["stage"], g.turns[gone]["stage"])
            self.assertLess(g.turns[gone + 1]["from"] - g.turns[gone]["to"], 10)
            self.assertNotIn(1, [t["who"] for t in g.turns[gone + 1:]])
            self.assertEqual({p: r for p, r in g.result.items()}, {p: "Victory" for p in range(2, people + 1)})
            self.assertFalse([t for t in g.turns if t.get("how") == "LOST"])

    def test_empty_seats_and_leavers(self):
        """게임은 빈자리와 나간 사람 칸의 죽음 수, 중립 유닛 지우기를 무시한다. 그래도 P1 이 비든, 누가 언제 나가든 끝까지 간다."""
        for name, (design, _) in self.design.items():
            people, n = design["people"], len(design["stages"])
            everyone = range(1, people + 1)
            for clears in (False, True):
                go = lambda seats, **kw: self.game(name, seats, clears_neutral=clears, **kw)
                for seat in everyone:                                   # 혼자 아무 자리에나 앉는다
                    self.assertEqual(go([seat]).result, {seat: "Victory"})
                for seats in ([2, people], [3, 4], [*everyone][1:]):    # P1 이 비었다
                    g = go(seats)
                    self.assertEqual({t["who"] for t in g.turns}, set(seats))
                    self.assertEqual(g.ignored, set(), "빈자리에 적는 값이 있다")
                for p in everyone:
                    g = go(everyone, quit=[p])                          # 싸우다 나간다. 남은 사람은 기회를 잃지 않는다
                    self.assertEqual([t["how"] for t in g.turns].count("GONE"), 1)
                    self.assertEqual(g.result, {q: "Victory" for q in everyone if q != p})
                    self.assertEqual(sum(t["how"] == "WON" for t in g.turns), n)
                    g = go(everyone, leave={p: 60.})                    # 아무 때나 나간다
                    self.assertEqual(g.result, {q: "Victory" for q in everyone if q != p})
                    self.assertFalse([t for t in g.turns if t.get("how") == "LOST"])
                    who = [t["who"] for t in g.turns if t["from"] > 75]
                    self.assertEqual(who, [who[i % (people - 1)] for i in range(len(who))], "남은 사람끼리 차례가 안 돈다")
                    g = go(everyone, leave={p: 3.}, late=[p])           # 줄 서기도 전에 나간다
                    self.assertNotIn(p, {t["who"] for t in g.turns})
                g = go(everyone, leave={p: 40. + 9 * p for p in everyone if p != 3})     # 한 명만 남는다
                self.assertEqual(g.result, {3: "Victory"})

    def test_waiting_player_leaves(self):
        """기다리던 사람이 나가도 지금 판은 그대로 이어지고, 그 사람 차례는 건너뛴다."""
        design, _ = self.design[RIVER]
        g = turns.Game(self.rows[RIVER], design, [2, 4, 5], [1] * 14, [15] * 14, leave={4: 25.})
        g.walk = {2: 2., 4: 4., 5: 6.}
        g.run()
        self.assertEqual([t["who"] for t in g.turns], [2, 5] * 7)
        self.assertNotIn("GONE", [t["how"] for t in g.turns])

    def test_nobody_lines_up(self):
        """아무도 비콘에 안 올라가도 시간이 되면 시작한다."""
        g = self.game(FROST, [1, 2, 4], late=[1, 2, 4])
        self.assertEqual([t["who"] for t in g.turns[:3]], [1, 2, 4])
        self.assertLess(g.turns[0]["from"], 30)

    def test_hiding_ends_the_turn(self):
        g = self.game(FROST, [1, 2], hide=True)
        self.assertEqual({t["how"] for t in g.turns}, {"LOST"})
        cap = self.design[FROST][0]["seconds"]
        most = (cap["ready"] + cap["fight"]) * turns.SECOND + 4
        self.assertLess(max(t["to"] - t["from"] for t in g.turns), most)

    def test_dying_together_is_a_clear(self):
        self.assertEqual({t["how"] for t in self.game(FROST, [1, 2], odds=0., both=True).turns}, {"WON"})

    def test_bonus_trigger(self):
        fails = [1, 1, 1] + [0] * 13
        plain, more = self.game(RIVER, [1, 2], odds=fails), self.game(RIVER, [1, 2], odds=fails, extra=BONUS)
        self.assertEqual(len(more.turns), len(plain.turns) + 1)


class Refuse(unittest.TestCase):
    """망친 설계는 이유와 함께 거절한다."""

    @classmethod
    def setUpClass(cls):
        cls.base, cls.units = example(FROST)

    def bad(self, change, check, want):
        d = copy.deepcopy(self.base)
        change(d)
        found = check(d)
        found = found[0] if isinstance(found, tuple) else found
        self.assertTrue(any(want in x for x in found), f"{want!r} 이(가) 없다: {found}")

    def test_examples_pass(self):
        for f in (RIVER, FROST):
            design, units = example(f)
            for found in (quality.shape(design), quality.stages(design, units), quality.texts(design), quality.looks(design), quality.plan(design)):
                self.assertEqual(found, [])
        self.assertEqual(quality.copied(self.base, recipe.examples()), [])

    def test_shape(self):
        for change, want in (
                (lambda d: d.pop("chances"), "chances"),
                (lambda d: d.update(gravity=1), "gravity"),
                (lambda d: d["stages"][0].update(hp=100), "모르는 칸" if "hp" not in quality.STATS else "능력치"),
                (lambda d: d.update(people=6), "사람 수만큼"),
                (lambda d: d.update(people=7), "1~6"),
                (lambda d: d["seconds"].update(fight=300), "seconds.fight"),
                (lambda d: d.update(stages=d["stages"][:5]), "8~40")):
            self.bad(change, quality.shape, want)

    def test_stages(self):
        s = lambda i, side, army: lambda d: d["stages"][i - 1].update({side: army})
        for change, want in (
                (s(2, "mine", {"Terran SCV": 8}), "일꾼"),
                (s(2, "mine", {"Zerg Infested Terran": 8}), "혹시 Infested Terran"),
                (s(2, "foes", {"Protoss High Templar": 3}), "컴퓨터가 제대로 못 쓰는"),
                (s(2, "foes", {"Zerg Mutalisk": 3, "Zerg Zergling": 40}), "30마리"),
                (s(3, "foes", {"Zerg Mutalisk": 3}), "공중"),
                (s(3, "foes", {"Protoss Dark Templar": 3}), "숨는 유닛"),
                (s(2, "mine", {"Terran Marine": 20, "Terran Medic": 1}), "같은 유닛을 줍니다"),
                (s(3, "mine", {"Terran Medic": 3}), "잡을 수 있는 유닛이 없습니다"),
                (lambda d: (d["theme"]["names"].pop("Protoss Archon"), d.update(stages=d["stages"][4:5])), "합쳐지면"),
                (lambda d: d["stages"].append(copy.deepcopy(d["stages"][0])), "하나만 두세요")):
            self.bad(change, lambda d: quality.stages(d, self.units), want)

    def test_difficulty(self):
        """못 깨는 판, 너무 쉬운 설계, 기회가 너무 많은 설계."""
        measure = lambda d: quality.balance(d, self.units, 8)
        few = lambda d, a, b: d.update(stages=d["stages"][a:b])                  # 재는 판만 남긴다
        self.bad(lambda d: (d["stages"][8].update(foes={"Protoss Dragoon": 24}), few(d, 8, 9)), measure, "너무 어렵습니다")
        self.bad(lambda d: (d["stages"][8].update(foes={"Protoss Dragoon": 4}), few(d, 8, 9)), measure, "너무 쉽습니다")
        needs = [.2 + .03 * i for i in range(13)]
        for change, chances, want in (({}, 3, None), ({}, 1, "chances 를 늘리"), ({}, 15, "chances 를 줄이"), ({5: .58}, 3, "뜁니다"),
                                      ({0: .45}, 3, "첫 판들은"), ({i: .56 - .03 * i for i in range(13)}, 3, "앞쪽보다 쉽습니다")):
            rows = rows_of([change.get(i, n) for i, n in enumerate(needs)])
            with mock.patch.object(fight, "measure", lambda d, units, games, only=None: [copy.deepcopy(r) for r in rows if not only or r["stage"] in only]):
                found = measure(self.base | {"chances": chances})[0]
            self.assertTrue(any(want in x for x in found) if want else found == [], (want, found))

    def test_waiting(self):
        design, units = example(RIVER)
        slow = design | {"seconds": design["seconds"] | {"ready": 15}}
        rows = rows_of([.3] * len(design["stages"]), 45.)
        found, _ = quality.flow(slow, units, rows, games=1)
        self.assertTrue(any("평균" in x and "기다립니다" in x for x in found), found)

    def test_time_limit_is_roomy(self):
        """제한 시간이 모의에서 걸린 시간의 3배가 안 되면 거절한다."""
        rows = rows_of([.3] * 13, 30.)
        with mock.patch.object(fight, "measure", lambda d, units, games, only=None: copy.deepcopy(rows)):
            self.bad(lambda d: d["seconds"].update(fight=120), lambda d: quality.balance(d, self.units), "seconds.fight")
        self.bad(lambda d: d["seconds"].update(fight=60), quality.shape, "90~240")

    def test_texts(self):
        t = lambda key, text: lambda d: d["theme"]["messages"].update({key: text})
        for change, want in ((t("win", "을(를) 깼습니다"), "을(를)"), (t("win", "{color} 성공"), "{color}"), (t("go", "가" * 60), "45자"),
                             (t("go", "\x1b적이 옵니다"), "색 코드"), (lambda d: d["theme"].update(objectives="{total}판을 깨세요"), "이기는 조건은 초록"), (lambda d: d["theme"]["messages"].pop("gone"), "gone"),
                             (lambda d: d["stages"][0].update(tip="가" * 50), "45자")):
            self.bad(change, quality.texts, want)

    def test_plan(self):
        for change, want in (
                (lambda d: d["arena"].update(foe=[22, 44]), "떨어져"),
                (lambda d: d.update(line=[[12, 14]] + d["line"][1:]), "겹칩니다"),
                (lambda d: d["lobby"].update(spots=[[78, 28]] + d["lobby"]["spots"][1:]), "비콘"),
                (lambda d: d.update(marker="Rhynadon (Badlands Critter)"), "돌아다니"),
                (lambda d: d["lobby"].update(beacon_unit="Terran Barracks"), "beacon_unit"),
                (lambda d: d.update(marker="Zerg Scourge"), "marker")):
            self.bad(change, quality.plan, want)

    def test_cut_ground(self):
        """길을 끊은 경기장과 막힌 자리."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "g.scx")
            wall = [{"type": "Water", "at": [0, 0], "size": [5, 30], "shape": "box", "once": True}]
            self.bad(lambda d: d["arena"]["look"].update(marks=wall), lambda d: recipe.lay(path, d, self.units), "걸어갈 수 없습니다")
            block = [{"type": "High Dirt", "at": [-13, 8], "size": [4, 3], "once": True}]
            self.bad(lambda d: d["arena"]["look"].update(marks=block), lambda d: recipe.lay(path, d, self.units), "arena.mine")

    def test_copy(self):
        d = copy.deepcopy(self.base)
        d["chances"] = 4
        self.assertTrue(quality.copied(d, recipe.examples()))

    def test_refused_map_is_not_written(self):
        d = copy.deepcopy(self.base)
        d["stages"][0]["foes"] = {"Zerg Ultralisk": 20}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(recipe.Refused):
                recipe.build(os.path.join(tmp, "x.scx"), d, self.units)
            self.assertEqual(os.listdir(tmp), [])


class Fight(unittest.TestCase):
    """모의가 게임의 셈을 따르는지."""

    @classmethod
    def setUpClass(cls):
        cls.units = example(RIVER)[1]

    def test_damage_type_and_size(self):
        """방어를 뺀 뒤 피해 종류와 크기의 배율을 곱한다. 실드에는 다 들어간다."""
        import random
        stats = fight.table(self.units)
        one = lambda name: fight.One(name, stats[name], 0, False, random.Random(1))
        for name, damage, kind, lost in (("Zerg Zergling", 20, 1, 10), ("Zerg Hydralisk", 20, 2, 10), ("Zerg Ultralisk", 20, 1, 19), ("Terran Marine", 20, 3, 20)):
            u = one(name)
            was = u.hp
            fight.hurt(u, damage, fight.FACTOR[kind])
            self.assertAlmostEqual(was - u.hp, lost, msg=name)
        z = one("Protoss Zealot")
        fight.hurt(z, 20, fight.FACTOR[1])
        self.assertEqual((z.sh, z.hp), (40, 100))

    def test_only_people_are_upgraded(self):
        mine, foes = fight.tables(self.units)
        self.assertGreater(mine["Zerg Zergling"]["speed"], foes["Zerg Zergling"]["speed"])
        self.assertGreater(mine["Terran Marine"]["guns"][0][4], foes["Terran Marine"]["guns"][0][4])

    def test_crowd_and_medics(self):
        """근접 유닛은 겹쳐 서지 못하고, 메딕은 손을 안 써도 치료한다."""
        stats, way = fight.tables(self.units), {"limit": 60., "apart": 30., "room": (600, 400)}
        ling = [fight.One("Zerg Zergling", stats[0]["Zerg Zergling"], 0, False, mock.Mock(uniform=lambda a, b: 1.)) for _ in range(2)]
        ling[0].x += 1
        fight.crowd(ling, way["room"])
        self.assertGreater(fight.gap(*ling), 10)
        rate = lambda mine: fight.rate(mine, {"Protoss Dragoon": 3}, stats, 0, 12, way)[0]
        self.assertGreater(rate({"Terran Marine": 5, "Terran Medic": 2}), rate({"Terran Marine": 5}))

    def test_more_hand_wins_more(self):
        for f in (RIVER, FROST):
            design, units = example(f)
            for r in fight.measure(design, units, 6, [2, 10]):
                self.assertGreater(r["wins"][-1][1], r["wins"][0][1] + .4)

    def test_chance(self):
        rows = [{"wins": [(0, 0.), (1, .5)]}] * 2
        self.assertAlmostEqual(fight.chance(rows, 1, 1), .25)
        self.assertAlmostEqual(fight.chance(rows, 2, 1), .5)


class Map(unittest.TestCase):
    """실제로 만든 맵."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def make(self, name, design, units, check=True, **kw):
        path = os.path.join(self.tmp.name, name + ".scx")
        recipe.build(path, design, units, checked=True, **kw)       # 다시 읽어 견주는 검사는 build 안에 있다
        if check:
            self.assertEqual(check_map.check(path)[0], [])
        return scmap.Cli(path)

    def test_examples(self):
        for f in (RIVER, FROST):
            cli = self.make(f[:5], *example(f))
            self.assertNotIn("Wait(", cli.trigger_text())
            self.assertTrue(cli.run("eud", "list", cli.path))

    def test_all_text_comes_from_the_design(self):
        design, units = example(FROST)
        design["theme"] = marked(design["theme"])
        for s in design["stages"]:
            s["title"], s["tip"] = marked(s["title"]), marked(s["tip"])
        cli = self.make("marked", design, units, check=False)
        shown = re.findall(r'"((?:[^"\\]|\\.)*)"', cli.trigger_text())
        for text in shown:
            for line in text.split("\\r\\n"):
                if HANGUL.search(line):
                    self.assertIn(MARK, line)

    def test_other_units_and_extras(self):
        """유닛을 모두 넣어 바꾸고, 자리와 유닛과 트리거를 더 얹는다."""
        design, units = example(FROST)
        every = [u for u, k in units["fighters"].items() if not k.get("support") and u != "Zerg Overlord"]
        design["stages"] = [{"title": "시험", "tip": "시험", "mine": {u: 2}, "foes": {"Zerg Hydralisk": 2}} for u in every]
        design["lobby"]["beacon_unit"] = "Protoss Beacon"
        design["stages"][0]["mine"] |= {u: 1 for u, k in units["fighters"].items() if k.get("support")}
        design["theme"]["names"] |= {u: f"유닛 {i}" for i, u in enumerate(units["fighters"])}
        extra = {"locations": [{"name": "덤 자리", "box": [70, 2, 76, 6]}], "units": [{"unit": "Protoss Scout", "x": 80, "y": 5}]}
        cli = self.make("every", design, units, extra=extra, extra_triggers=BONUS)
        self.assertIn('Remove Unit("Player 12", "Protoss Beacon")', cli.trigger_text())
        self.assertIn("덤 자리", cli.run("location", "list", cli.path))


if __name__ == "__main__":
    unittest.main()
