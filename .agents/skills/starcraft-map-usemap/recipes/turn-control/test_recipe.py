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
import plan
import quality
import turns
from layout import scmap

sys.path.insert(0, os.path.join(recipe.HERE, "..", "..", "scripts"))
import check_map  # noqa: E402

MARK = "※"
HANGUL = re.compile("[가-힣]")
RIVER, FROST, ROOMS, SIDES = "river-court.json", "frost-relay.json", "station-rooms.json", "four-sides.json"
# 얹어 보는 예: 3판을 깨면 기회를 하나 돌려준다 (NOTES.md 의 예 2)
BONUS = f'''Trigger("{engine.HOST}"){{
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
    raw, units = recipe.load(os.path.join(recipe.HERE, "examples", name))
    return raw, units


def spread(raw):
    """편 설계. 원래 것은 안 건드린다."""
    return plan.norm(copy.deepcopy(raw))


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
            design = copy.deepcopy(design)
            design["rules"]["chances"] = chances or design["rules"]["chances"]
            self.words(design)
            rows = turns.parse(engine.Script(design, units).text(extra))
        else:
            rows = self.rows[name]
        n = len(design["stages"])
        g = turns.Game(rows, design, seats, odds if isinstance(odds, list) else [odds] * n, [15] * n, **kw).run()
        self.assertLessEqual(g.present, set(g.result), "끝나지 않았다")
        self.assertEqual(g.problems, [])
        return g

    @staticmethod
    def words(design):
        """예시가 안 쓰는 글도 채운다. 규칙을 바꿔 보려는 것이다."""
        design["theme"]["messages"] = {k: k for k in quality.MESSAGES} | design["theme"]["messages"]

    def test_every_headcount_ends(self):
        for name, (design, _) in self.design.items():
            n = len(design["stages"])
            for case in turns.CASES:
                if case == "시간만 끔":                                 # 제한 시간이 없는 맵이다. 제한이 있는 맵은 아래 hiding 과 Rules 가 본다
                    continue
                for people in range(1, design["people"] + 1):
                    for g in range(3):
                        with self.subTest(name=name, case=case, people=people, game=g):
                            played = turns.play(self.rows[name], design, case, people, g, [.7] * n, [15] * n)
                            self.assertLessEqual(played.present, set(played.result))
                            self.assertEqual(played.problems, [])

    def test_everyone_plays_in_order(self):
        """비콘에 먼저 올라간 차례대로 돌고, 한 바퀴 안에 같은 사람이 두 번 하지 않는다."""
        for people in range(2, 8):
            design, _ = self.design[RIVER]
            n = len(design["stages"])
            g = turns.Game(self.rows[RIVER], design, range(1, people + 1), [1] * n, [15] * n)
            order = [people, *range(1, people)]
            g.walk = {p: 2 + 1.5 * i for i, p in enumerate(order)}
            who = [t["who"] for t in g.run().turns]
            self.assertEqual(who, [order[i % people] for i in range(n)])

    def test_clear_moves_on_and_fail_hands_over(self):
        """깨면 다음 판, 못 깨면 다음 사람이 같은 판. 기회는 모두가 함께 쓴다."""
        g = self.game(RIVER, [1, 3, 5], odds=.7, seed=4, chances=4)
        for a, b in zip(g.turns, g.turns[1:]):
            self.assertEqual(b["stage"], a["stage"] + (a["how"] == "WON"))
            self.assertNotEqual(a["who"], b["who"])
        lost = sum(t["how"] == "LOST" for t in g.turns)
        self.assertGreater(lost, 0)
        end = set(g.result.values())
        self.assertEqual(end, {"Defeat"} if lost == 4 else {"Victory"})
        self.assertEqual(sum(g.score.values()), sum(t["how"] == "WON" for t in g.turns))

    def test_one_chance_is_the_original(self):
        """배운 맵처럼 누구든 한 번 못 깨는 순간 모두 진다. 첫 두 예시와 아무것도 안 적은 설계가 그렇다."""
        for name in (RIVER, FROST):
            g = self.game(name, [1, 2, 3], odds=[1, 1, 0] + [1] * 13)
            self.assertEqual([t["how"] for t in g.turns], ["WON", "WON", "LOST"])
            self.assertEqual(set(g.result.values()), {"Defeat"})
            self.assertFalse([t for _, _, t in g.said if "다음 사람 차례" in t or "뒷사람" in t][4:], "끝났는데 넘긴다고 한다")

    def test_end_does_not_wait(self):
        """마지막 결과가 나고 두세 바퀴 안에 승패가 난다. 승패 트리거는 시계를 안 본다."""
        for name, odds, chances in ((RIVER, 1., None), (RIVER, 0., None), (FROST, 1., None), (FROST, 0., 3)):
            for seats in ([1], [2, 3], [1, 2, 3, 4]):
                g = self.game(name, seats, odds=odds, chances=chances)
                self.assertLess(g.time - g.turns[-1]["to"], 4 * engine.CYCLE)
        raw, units = example(SIDES)
        n = len(raw["stages"])
        for odds in (1, 0):                                             # 마지막 판만 이기거나 진다
            g = turns.Game(turns.parse(engine.Script(raw, units).text()), raw, [1], [1] * (n - 1) + [odds], [15] * n).run()
            self.assertEqual(g.result, {1: "Victory"})
            self.assertLess(g.time - g.turns[-1]["to"], 5 * engine.CYCLE)
        for f in recipe.examples():
            ends = [r for r in turns.parse(engine.Script(*example(f)).text()) if {"Victory", "Defeat"} & {n for n, _ in r["do"]}]
            self.assertGreaterEqual(len(ends), 2, f)
            for r in ends:
                self.assertEqual({n for n, _ in r["when"]}, {"Deaths"}, f)
                self.assertFalse(r["keep"])

    def test_leftovers_do_not_hold_a_stage(self):
        """경기장 밖에 남은 지난 판의 유닛 때문에 판이 안 끝나는 일이 없다."""
        design, units = self.design[RIVER]
        rows, n = self.rows[RIVER], len(design["stages"])
        g = turns.Game(rows, design, [1], [1] * (n - 1) + [0], [15] * n)
        g.units += [[1, u, "start", 2, False] for u in ("Terran Vulture", "Terran Marine")]
        g.run()
        self.assertEqual((g.turns[-1]["how"], g.result), ("LOST", {1: "Defeat"}))

    def test_alone_to_the_end(self):
        for seat in range(1, 8):
            g = self.game(RIVER, [seat])
            self.assertEqual(g.result, {seat: "Victory"})
            self.assertLess(max(g.waits()), 10)
        self.assertEqual(self.game(RIVER, [2], odds=0.).result, {2: "Defeat"})
        said = [t for _, _, t in self.game(FROST, [1], odds=.6, seed=2, chances=3).said]
        self.assertFalse([t for t in said if "뒷사람" in t], "혼자인데 다음 사람 이야기를 한다")

    def test_leaving_in_the_middle_of_a_turn(self):
        """싸우다 나가면 기회를 안 깎고 다음 사람이 같은 판을 처음부터 한다."""
        for people in (2, 4, 7):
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
        g = turns.Game(self.rows[RIVER], design, [2, 4, 5], [1] * 16, [15] * 16, leave={4: 25.})
        g.walk = {2: 2., 4: 4., 5: 6.}
        g.run()
        self.assertEqual([t["who"] for t in g.turns], [2, 5] * 8)
        self.assertNotIn("GONE", [t["how"] for t in g.turns])

    def test_nobody_lines_up(self):
        """아무도 비콘에 안 올라가도 시간이 되면 시작한다."""
        g = self.game(FROST, [1, 2, 4], late=[1, 2, 4])
        self.assertEqual([t["who"] for t in g.turns[:3]], [1, 2, 4])
        self.assertLess(g.turns[0]["from"], 30)

    def test_hiding_ends_the_turn(self):
        design, units = copy.deepcopy(self.design[FROST])
        design["seconds"]["fight"] = 180
        self.words(design)
        g = turns.Game(turns.parse(engine.Script(design, units).text()), design, [1, 2], [1] * 15, [15] * 15, hide=True).run()
        self.assertEqual({t["how"] for t in g.turns}, {"LOST"})
        cap = design["seconds"]
        most = (cap["ready"] + cap["fight"]) * turns.SECOND + 4
        self.assertLess(max(t["to"] - t["from"] for t in g.turns), most)

    def test_dying_together_is_a_clear(self):
        self.assertEqual({t["how"] for t in self.game(FROST, [1, 2], odds=0., both=True).turns}, {"WON"})

    def test_bonus_trigger(self):
        fails = [1, 1, 1] + [0] * 13
        plain, more = self.game(RIVER, [1, 2], odds=fails, chances=2), self.game(RIVER, [1, 2], odds=fails, chances=2, extra=BONUS)
        self.assertEqual(len(more.turns), len(plain.turns) + 1)


class Rules(unittest.TestCase):
    """설계가 고르는 규칙마다 트리거가 정말 그렇게 도는지."""

    def game(self, change, seats, odds=1., base=FROST, seconds=15, **kw):
        raw, units = example(base)
        change(raw)
        n = len(raw["stages"])
        g = turns.Game(turns.parse(engine.Script(raw, units).text()), raw, seats, odds if isinstance(odds, list) else [odds] * n, [seconds] * n, **kw).run()
        self.assertLessEqual(g.present, set(g.result), "끝나지 않았다")
        self.assertEqual(g.problems, [])
        return g

    @staticmethod
    def rule(**kw):
        return lambda d: (d["rules"].update(kw), d["theme"]["messages"].update({k: k for k in quality.MESSAGES if k not in d["theme"]["messages"]}))

    def test_stay_while_winning(self):
        """이기면 두 판까지 이어서, 0 이면 질 때까지."""
        who = [t["who"] for t in self.game(self.rule(wins=2), [1, 2, 3], late=[1, 2, 3]).turns]
        self.assertEqual(who, [[1, 1, 2, 2, 3, 3][i % 6] for i in range(15)])
        g = self.game(self.rule(wins=0, chances=20), [1, 2], odds=.7, seed=3)
        for a, b in zip(g.turns, g.turns[1:]):
            self.assertEqual(a["who"] == b["who"], a["how"] == "WON")

    def test_tries(self):
        """두 번 못 깨야 넘긴다."""
        who = [t["who"] for t in self.game(self.rule(tries=2, chances=8), [1, 2], odds=0., late=[1, 2]).turns]
        self.assertEqual(who, [1, 1, 2, 2, 1, 1, 2, 2])

    def test_own_lives(self):
        """저마다 목숨. 다 쓴 사람은 줄에서 빠지고, 모두 다 쓰면 진다. 남은 사람이 끝까지 가면 함께 이긴다."""
        g = self.game(self.rule(chances=None, lives=2), [1, 3, 4], odds=0., late=[1, 3, 4])
        self.assertEqual([t["who"] for t in g.turns], [1, 3, 4, 1, 3, 4])
        self.assertEqual(set(g.result.values()), {"Defeat"})

    def test_out_players_share_the_win(self):
        raw, units = example(FROST)
        self.rule(chances=None, lives=1)(raw)
        g = turns.Game(turns.parse(engine.Script(raw, units).text()), raw, [1, 2, 4], [1] * 15, [15] * 15, late=[1, 2, 4])
        begin, times = g.begin, []

        def first_fails():
            begin()
            times.append(1)
            g.win = len(times) > 1
        g.begin = first_fails
        g.run()
        self.assertNotIn(1, [t["who"] for t in g.turns[1:]])
        self.assertEqual(set(g.result.values()), {"Victory"})

    def test_last_living_player_leaves(self):
        g = self.game(self.rule(chances=None, lives=1), [1, 2], odds=0., late=[1, 2], leave={2: 40.})
        self.assertEqual(g.result, {1: "Defeat"})

    def test_skip_and_most(self):
        """못 깨도 넘어가고, 가장 많이 깬 사람만 이긴다. 같으면 함께 이긴다."""
        n = 15
        g = self.game(lambda d: None, [1, 2, 3], base=SIDES, odds=[1, 0, 1] * 5)
        self.assertEqual([t["stage"] for t in g.turns], list(range(1, n + 1)))
        self.assertEqual(g.result, {1: "Victory", 2: "Defeat", 3: "Victory"})
        last = lambda g: {p: t for _, p, t in g.said}                       # 사람마다 마지막으로 본 글
        self.assertIn("더 많이 깬 사람", last(g)[2])
        for seats in ([1], [2, 5], [1, 2, 3, 4, 5]):                        # 아무도 못 깼다. 더 깬 사람이 있다고 하면 틀린 말이다
            g = self.game(lambda d: None, seats, base=SIDES, odds=0.)
            self.assertEqual(g.result, dict.fromkeys(seats, "Defeat"))
            for p in seats:
                self.assertIn("한 판도 못 깼습니다", last(g)[p])
                self.assertFalse([t for _, q, t in g.said if q == p and "더 많이 깬 사람" in t])
        g = self.game(lambda d: None, [1, 2, 3], base=SIDES, odds=1., leave={1: 200.})
        self.assertIn("Victory", g.result.values())

    def test_bonus(self):
        plain = self.game(self.rule(chances=2), [1], odds=[1, 1, 1, 0] + [0] * 11)
        more = self.game(self.rule(chances=2, bonus=3), [1], odds=[1, 1, 1, 0] + [0] * 11)
        self.assertEqual((len(plain.turns), len(more.turns)), (5, 6))

    def test_order(self):
        who = [t["who"] for t in self.game(self.rule(order="seat"), [4, 2, 3]).turns[:3]]
        self.assertEqual(who, [2, 3, 4])
        firsts = {self.game(self.rule(order="random"), [1, 2, 3, 4], seed=k).turns[0]["who"] for k in range(24)}
        self.assertEqual(firsts, {1, 2, 3, 4})
        self.assertLess(self.game(self.rule(order="random"), [3], seed=1).turns[0]["from"], 20)

    def test_no_time_limit(self):
        def change(d):
            d["seconds"]["fight"] = None
        g = self.game(change, [1, 2], seconds=400)
        self.assertGreater(g.turns[0]["to"] - g.turns[0]["from"], 300)
        self.assertEqual(set(g.result.values()), {"Victory"})

    def test_every_goal_in_the_rooms(self):
        """버티기·부수기·닿기·호위와 뒤에 오는 무리가 든 맵이 어느 인원으로도, 누가 나가도 끝난다."""
        raw, units = example(ROOMS)
        rows, n = turns.parse(engine.Script(raw, units).text()), len(raw["stages"])
        for case in turns.CASES:
            for people in (1, 2, 4, 7):
                for g in range(2):
                    with self.subTest(case=case, people=people, game=g):
                        played = turns.play(rows, raw, case, people, g, [.8] * n, [20] * n)
                        self.assertLessEqual(played.present, set(played.result))
                        self.assertEqual(played.problems, [])
        won = turns.Game(rows, raw, [1], [1] * n, [20] * n).run()
        self.assertEqual({t["how"] for t in won.turns}, {"WON"})
        survive = [i for i, s in enumerate(raw["stages"], 1) if isinstance(s.get("goal"), dict) and s["goal"]["kind"] == "survive"]
        for t in won.turns:
            if t["stage"] in survive:                                   # 시계가 다 돼야 깬다
                self.assertGreater(t["to"] - t["from"], raw["stages"][t["stage"] - 1]["goal"]["seconds"] * turns.SECOND)

    def test_waves_come_in_time(self):
        """after.seconds 는 그때, after.left 는 그만큼 남았을 때 나온다. 다 나오기 전에는 깬 것이 아니다."""
        def change(d):
            d["stages"] = d["stages"][:2]
            d["stages"][0]["foes"] = [{"units": {"Zerg Zergling": 5}}, {"units": {"Zerg Hydralisk": 3}, "after": {"seconds": 30}}]
            d["stages"][1]["foes"] = [{"units": {"Zerg Zergling": 5}}, {"units": {"Zerg Hydralisk": 3}, "after": {"left": 0}}]
            d["theme"]["messages"]["wave"] = "더 온다"
        g = self.game(change, [1], seconds=3)
        self.assertEqual([t["how"] for t in g.turns], ["WON", "WON"])
        self.assertGreater(g.turns[0]["to"] - g.turns[0]["from"], 30 * turns.SECOND)
        self.assertEqual(sum("더 온다" in t for _, _, t in g.said), 2)

    def test_defaults_are_told(self):
        raw, _ = example(FROST)
        for key in ("rules", "difficulty", "levels"):
            raw.pop(key)
        raw["seconds"].pop("ready")
        d = spread(raw)
        for word in ("rules.order", "rules.win", "rules.chances", "difficulty", "levels.mine", "levels.foes", "seconds.fight", "seconds.ready"):
            self.assertIn(word, "\n".join(d["_notes"]))
        self.assertEqual((d["rules"]["chances"], d["seconds"]["fight"], d["seconds"]["ready"]), (1, None, 0), "안 적으면 배운 맵의 방식이다")
        self.assertEqual(set(self.game(lambda d: d["seconds"].pop("ready"), [1, 2]).result.values()), {"Victory"})

    def test_stolen_units_keep_the_stage(self):
        """다크 아콘이 죽어도 빼앗은 유닛이 살아 있으면 계속한다. 다른 판은 싸울 유닛이 다 죽으면 끝난다."""
        raw, units = example(RIVER)
        script = engine.Script(raw, units)
        for s in script.stages:
            self.assertEqual(script.fallen(s) == ["Men"], bool({"Protoss Dark Archon", "Zerg Queen"} & set(s["mine"])), s["title"])


class Requests(unittest.TestCase):
    """사용자가 할 법한 말을 설계만 고쳐서 들어줄 수 있는지. 코드는 그대로 두고, 못 노는 것으로 거절되지 않고 끝까지 도는지 본다.

    마릿수는 안 맞췄으므로 난이도는 여기서 안 본다. NOTES.md 의 '이렇게 말하면' 표와 같은 말이다.
    """

    def can(self, base, change):
        raw, units = example(base)
        change(raw)
        self.assertEqual(quality.shape(raw), [])
        d = plan.norm(raw)
        for check in (lambda x: quality.stages(x, units), quality.texts, quality.looks, quality.layout_plan):
            self.assertEqual(check(d), [])
        found, _ = quality.flow(d, units, rows_of([.4] * len(d["stages"])), games=1)
        self.assertEqual(found, [])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(recipe.lay(os.path.join(tmp, "g.scx"), d, units), [])
        return d

    @staticmethod
    def says(d, *keys):
        d["theme"]["messages"].update({k: k for k in keys})

    def test_last_stage_from_two_sides_and_a_boss(self):
        """마지막 판은 양쪽에서 나눠 나오게, 체력 3000 보스로"""
        def change(d):
            d["arena"]["foe"] = {"위": [47, 28], "아래": [32, 54]}
            d["stages"][-1]["foes"] = [{"units": {"Zerg Hydralisk": 6}, "at": ["위", "아래"]}, {"units": {"Protoss Archon": 1}, "at": "위", "after": {"left": 4}}]
            d["stats"] = {"Protoss Archon": {"hp": 3000, "shields": 0}}
            self.says(d, "wave")
        self.can(FROST, change)

    def test_survive_in_the_middle_and_smash_one_building(self):
        """중간에 1분 버티기, 저 건물만 부수면 깨는 판도 넣어 줘"""
        def change(d):
            d["stages"][4] |= {"goal": {"kind": "survive", "seconds": 90}}
            d["stages"][7] |= {"goal": {"kind": "target", "unit": "Terran Bunker"}, "foes": {"Terran Bunker": 1, "Zerg Hydralisk": 4}}
            d["theme"]["names"]["Terran Bunker"] = "벙커"
        self.can(FROST, change)

    def test_short_game_without_lobby(self):
        """다섯 판짜리로 짧게, 1번 자리부터 바로 시작하게"""
        def change(d):
            d["stages"] = d["stages"][:5]
            d["rules"]["order"] = "seat"
            d.pop("lobby")
        self.can(FROST, change)

    def test_winner_stays(self):
        """이기면 계속 하고 지면 넘기게, 세 판 연속으로 깨면 기회 하나 돌려줘"""
        self.can(RIVER, lambda d: (d["rules"].update(wins=0, bonus=3, chances=4), self.says(d, "bonus", "left", "last")))

    def test_own_lives_and_very_hard(self):
        """사람마다 목숨 3개씩, 아주 어렵게"""
        self.can(RIVER, lambda d: (d.update(difficulty="아주 어려움"), d["rules"].update(chances=None, lives=3), self.says(d, "out", "left", "last")))

    def test_only_vultures(self):
        """처음부터 끝까지 벌처만, 적만 바뀌게"""
        def change(d):
            for i, s in enumerate(d["stages"]):
                s["mine"] = {"Terran Vulture": 3 + i}
                s["foes"] = {"Zerg Zergling": 6 + i} if i % 2 else {"Protoss Zealot": 2 + i}
            d["bend"] = {"repeat": "처음부터 끝까지 벌처만"}
        self.assertEqual([x for x in self.can(FROST, change)["_notes"] if "같은 유닛" in x], [])

    def test_square_space_station(self):
        """우주 기지로 네모나게, 대기실까지"""
        def change(d):
            d["map"]["tileset"] = 1
            d["terrain"] |= {"base": "void", "path": "Platform", "pad": "Plating", "order": [], "rect": True, "shapes": []}
            d["terrain"]["pad_size"] = [6, 4]
            d["decor"] = []
            d["arena"]["look"] = {"shape": "box", "floor": "Platform", "marks": [{"type": "Plating", "at": [0, 0], "size": [20, 14], "shape": "box"}]}
            d["lobby"] |= {"shape": "box", "floor": "Platform", "marks": []}
        self.can(FROST, change)

    def test_no_time_limit_and_bonus_stage(self):
        """시간 제한 없애 줘, 중간에 울트라로 쓸어버리는 보너스 판"""
        def change(d):
            d["seconds"]["fight"] = None
            d["stages"] = [{k: v for k, v in s.items() if k != "fight"} for s in d["stages"]]
            d["stages"][5] |= {"mine": {"Zerg Ultralisk": 4}, "foes": {"Terran Marine": 10}, "role": "쉬는 판"}
            d["theme"]["names"]["Zerg Ultralisk"] = "울트라"
        self.can(RIVER, change)

    def test_contest_and_speed(self):
        """협동 말고 누가 많이 깨나 겨루게, 30초 안에 깨는 스피드 판"""
        def change(d):
            d["rules"] |= {"chances": None, "on_fail": "skip", "win": "most"}
            d["stages"][2]["fight"] = 45
            self.says(d, "timeout", "nobody")
        self.can(RIVER, change)

    def test_upgraded_foes_and_other_marker(self):
        """적도 발업 저글링으로, 우리는 3/3업, 줄은 질럿이 서게"""
        def change(d):
            d["levels"] = {"mine": {"speed": True, "weapon": 3, "armor": 3}, "foes": {"speed": True, "weapon": 1}}
            d["marker"] = "Protoss Zealot"
            for s in d["stages"]:
                s["foes"] = {"Zerg Zergling": 12, "Zerg Hydralisk": 3}
                s["mine"].pop("Protoss Zealot", None)
        self.can(FROST, change)


class Refuse(unittest.TestCase):
    """못 노는 설계는 이유와 함께 거절하고, 취향은 알려 주기만 한다."""

    @classmethod
    def setUpClass(cls):
        cls.base, cls.units = example(FROST)

    def bad(self, change, check, want, base=None):
        d = copy.deepcopy(base or self.base)
        change(d)
        if check is not quality.shape:
            self.assertEqual(quality.shape(d), [])
            d = plan.norm(d)
        found = check(d)
        found = found[0] if isinstance(found, tuple) else found
        self.assertTrue(any(want in x for x in found), f"{want!r} 이(가) 없다: {found}")

    def told(self, change, check, want, bend=None):
        """거절하지 않고 알려 주며, bend 에 까닭을 적으면 조용하다."""
        d = copy.deepcopy(self.base)
        change(d)
        e = plan.norm(d)
        self.assertEqual(check(e), [])
        self.assertTrue(any(want in x for x in e["_notes"]), (want, e["_notes"]))
        if bend:
            e = plan.norm(d | {"bend": {bend: "그렇게 해 달라고 했다"}})
            check(e)
            self.assertFalse(any(want in x for x in e["_notes"]), e["_notes"])

    def test_examples_pass(self):
        for f in recipe.examples():
            raw, units = example(f)
            self.assertEqual(quality.shape(raw), [], f)
            d = spread(raw)
            for check in (lambda x: quality.stages(x, units), quality.texts, quality.looks, quality.layout_plan):
                self.assertEqual(check(d), [], f)
            self.assertEqual(quality.copied(d, {k: spread(v) for k, v in recipe.examples().items()}), [], f)

    def test_shape(self):
        stage = lambda **kw: lambda d: d["stages"][0].update(kw)
        for change, want in (
                (lambda d: d.pop("stages"), "stages"), (lambda d: d.update(gravity=1), "gravity"), (stage(hp=100), "모르는 칸"),
                (lambda d: d["line"].pop(), "사람 수만큼"), (lambda d: d.update(people=8), "1~7"), (lambda d: d.update(people=4), "빈자리가 남습니다"),
                (lambda d: d["seconds"].update(fight=3), "제한 없음"), (lambda d: d["rules"].update(order="dice"), "rules.order"),
                (lambda d: d.update(difficulty="불지옥"), "difficulty"), (lambda d: d.pop("lobby"), "lobby"),
                (stage(goal="dance"), "goal.kind"), (stage(goal={"kind": "survive"}), "seconds"), (stage(role="보너스"), "role"),
                (stage(arena="달"), "arenas 에 없습니다"), (stage(foes=[{"units": {"Zerg Zergling": 3}, "at": "뒤"}]), "foe 에 없습니다"),
                (stage(foes=[{"units": {"Zerg Zergling": 3}, "how": "fly"}]), "how"),
                (stage(foes=[{"units": {"Zerg Zergling": 3}, "after": {"seconds": 5}}]), "첫 무리"),
                (stage(foes=[{"units": {"Zerg Zergling": 3}}, {"units": {"Zerg Zergling": 3}, "after": 5}]), "after")):
            self.bad(change, quality.shape, want)

    def test_every_seat_is_used(self):
        """인원을 안 적으면 최대다. 줄이려면 까닭을 적어야 한다."""
        d = copy.deepcopy(self.base)
        d.pop("people")
        self.assertEqual(quality.shape(d), [])
        self.assertEqual(plan.norm(d)["people"], 7)
        d |= {"people": 2, "line": d["line"][:2], "bend": {"people": "둘이서만 할 거라고 했다"}}
        d["lobby"]["spots"] = d["lobby"]["spots"][:2]
        self.assertEqual(quality.shape(d), [])
        for f in recipe.examples():
            self.assertEqual(spread(example(f)[0])["people"], 7, f)

    def test_rules_must_end(self):
        r = lambda **kw: lambda d: d["rules"].update(kw)
        check = quality.rules
        for kw in ({}, {"win": "most"}, {"on_fail": "skip"}):           # 질 길을 안 적으면 한 번에 끝난다
            d = copy.deepcopy(self.base)
            r(chances=None, **kw)(d)
            self.assertEqual(plan.norm(d)["rules"]["chances"], 1)
        self.bad(r(lives=2), check, "하나만")
        self.bad(r(wins=0, tries=0), check, "첫 사람만")
        self.bad(r(chances=None, lives=3, bonus=2), check, "bonus")

    def test_stages(self):
        s = lambda i, side, army, **kw: lambda d: d["stages"][i - 1].update({side: army} | kw)
        for change, want in (
                (s(2, "mine", {"Protoss Interceptor": 2}), "트리거로 만들 수 없습니다"), (s(2, "mine", {"Terran Bunker": 1}), "사람 부대로 못"), (s(2, "mine", {"Kakaru (Twilight Critter)": 1}), "저 혼자 돌아다녀"), (s(2, "foes", {"Terran Comsat Station": 1}), "임자 없는"),
                (s(2, "foes", {"Mineral Field (Type 1)": 1}), "자원이나 표시"), (s(2, "mine", {"Zerg Infested Terran": 8}), "혹시 Infested Terran"),
                (s(2, "foes", {"Protoss High Templar": 3}), "맞지 않고 이깁니다"), (s(2, "foes", {"Zerg Mutalisk": 3, "Zerg Zergling": 40}), "30마리"),
                (s(3, "foes", {"Zerg Mutalisk": 3}), "공중"), (s(3, "foes", {"Protoss Dark Templar": 3}), "숨는 유닛"),
                (s(3, "mine", {"Terran Medic": 3}), "잡을 수 있는 유닛이 없습니다"), (s(1, "mine", {"Terran Wraith": 3}), "맞지 않고 이깁니다"),
                (s(1, "foes", [{"units": {"Zerg Zergling": 3}}, {"units": {"Zerg Sunken Colony": 1}, "after": {"seconds": 9}}]), "싸우는 중에 안 섭니다"),
                (s(1, "foes", {"Zerg Zergling": 3}, goal={"kind": "target", "unit": "Protoss Pylon"}), "foes 에 없습니다"),
                (s(1, "foes", {"Zerg Zergling": 3}, goal="reach"), "goal 자리가 없습니다"), (s(1, "foes", {"Zerg Zergling": 3}, keep="Terran Ghost"), "keep"),
                (s(1, "foes", [{"units": {"Zerg Zergling": 3}}, {"units": {"Zerg Zergling": 3}, "how": "hold"}]), "지키기도 하고"),
                (lambda d: d.update(stats={"Terran Marine": {"damage": 9}, "Zerg Drone": {"hp": 5}}), "맵에 나오지 않는"),
                (lambda d: (d["theme"]["names"].pop("Protoss Archon"), d.update(stages=d["stages"][5:7])), "합쳐지면")):
            self.bad(change, lambda d: quality.stages(d, self.units), want)

    def test_taste_is_only_told(self):
        stages = lambda d: quality.stages(d, self.units)
        self.told(lambda d: d["stages"].append(copy.deepcopy(d["stages"][0])), stages, "판이 2번", "repeat")
        self.told(lambda d: d.update(stages=d["stages"][:5]), stages, "두 번씩 못", "length")
        self.told(lambda d: d["seconds"].update(fight=None), stages, "제한 시간이 없는")
        self.told(lambda d: d["arena"].update(foe=[29, 42]), quality.layout_plan, "떨어져", "field")

    def test_difficulty(self):
        """고른 난이도에 맞는지만 본다. 쉬는 판과 고비는 폭이 다르다. 못 깨는 판은 언제나 거절한다."""
        measure = lambda d: quality.balance(d, self.units, 8)
        one = lambda n, **kw: lambda d: (d["stages"][11].update(foes={"Protoss Dragoon": n}, **kw), d.update(stages=d["stages"][11:12] * 2, difficulty=[.35, .35]))
        self.bad(one(28), measure, "못 깨는 판")
        self.bad(one(28, role="고비"), measure, "못 깨는 판")
        self.bad(one(4), measure, "쉽습니다")
        d = copy.deepcopy(self.base)
        one(4, role="쉬는 판")(d)
        self.assertEqual(measure(plan.norm(d))[0], [])
        needs = [.2 + .025 * i for i in range(15)]
        for change, extra, want in (({}, {}, None), ({5: .58}, {}, "어렵습니다"), ({9: .1}, {}, "쉽습니다"), ({}, {"difficulty": "아주 어려움"}, "쉽습니다"),
                                    ({i: .55 + .02 * i for i in range(15)}, {"difficulty": "아주 어려움"}, None)):
            rows = rows_of([change.get(i, n) for i, n in enumerate(needs)])
            with mock.patch.object(fight, "measure", lambda d, units, games, only=None: [copy.deepcopy(r) for r in rows if not only or r["stage"] in only]):
                found = measure(plan.norm(copy.deepcopy(self.base) | {"difficulty": "보통"} | extra))[0]
            self.assertTrue(any(want in x for x in found) if want else found == [], (want, found))

    def test_unmeasured_is_only_told(self):
        """마법, 캐리어, 마인, 클로킹은 못 쟀다고 알리기만 한다. 막지 않는다."""
        for mine, foes, tech in (({"Protoss Dark Archon": 2}, {"Terran Goliath": 3}, None), ({"Terran Goliath": 9}, {"Protoss Carrier": 2}, None),
                                 ({"Terran Vulture": 3}, {"Protoss Zealot": 5}, 3), ({"Terran Wraith": 3}, {"Terran Goliath": 5}, 9)):
            d, units = copy.deepcopy(self.base), copy.deepcopy(self.units)
            d["stages"] = [d["stages"][0], {"title": "시험", "tip": "시험", "mine": mine, "foes": foes}]
            d["theme"]["names"] |= {u: "이름" for u in [*mine, *foes]}
            if tech:
                units["fighters"][next(iter(mine))]["tech"] = [tech]
            d = plan.norm(d)
            self.assertEqual(quality.stages(d, units), [])
            bad, report = quality.balance(d, units, 8)
            self.assertFalse([x for x in bad if "stages[2]" in x], bad)
            self.assertTrue(report["stages"][1]["blind"])
            self.assertIn("stages[2] 의 난이도를 못 쟀습니다", "\n".join(d["_notes"]))

    def test_time_limit_is_roomy(self):
        """제한 시간이 모의에서 걸린 시간의 3배가 안 되면 거절한다."""
        rows = rows_of([.35] * 15, 30.)
        with mock.patch.object(fight, "measure", lambda d, units, games, only=None: [copy.deepcopy(r) for r in rows]):
            self.bad(lambda d: d["seconds"].update(fight=120), lambda d: quality.balance(d, self.units), "seconds.fight")

    def test_texts(self):
        t = lambda key, text: lambda d: d["theme"]["messages"].update({key: text})
        for change, want in ((t("win", "을(를) 깼습니다"), "을(를)"), (t("win", "{color} 성공"), "{color}"), (t("go", "가" * 60), "45자"),
                             (t("go", "\x1b적이 옵니다"), "색 코드"), (lambda d: d["theme"].update(objectives="{total}판을 깨세요"), "이기는 조건은 초록"),
                             (lambda d: d["theme"]["messages"].pop("gone"), "gone"), (lambda d: d["rules"].update(chances=None, lives=2), "messages.out"),
                             (lambda d: d["rules"].update(bonus=3), "messages.bonus"), (lambda d: d["stages"][0].update(tip="가" * 50), "45자")):
            self.bad(change, quality.texts, want)

    def test_plan(self):
        for change, want in (
                (lambda d: d["arena"].update(foe=[22, 44]), "떨어져"), (lambda d: d.update(line=[[12, 14]] + d["line"][1:]), "겹칩니다"),
                (lambda d: d["lobby"].update(spots=[[78, 28]] + d["lobby"]["spots"][1:]), "비콘"),
                (lambda d: d.update(marker="Rhynadon (Badlands Critter)"), "돌아다니"), (lambda d: d.update(marker="Terran Ghost"), "marker"),
                (lambda d: d["lobby"].update(beacon_unit="Terran Barracks"), "beacon_unit")):
            self.bad(change, quality.layout_plan, want)
        self.assertEqual(quality.unfit(fight.row_of("Zerg Zergling")), [])
        self.bad(lambda d: d["terrain"].update(base="building", rect=True) or d["map"].update(tileset=1), quality.looks, "building")

    def test_cut_ground(self):
        """길을 끊은 경기장과 막힌 자리, 못 짓는 땅에 세우는 건물."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "g.scx")
            wall = [{"type": "Water", "at": [0, 0], "size": [5, 30], "shape": "box"}]
            self.bad(lambda d: d["arena"]["look"].update(marks=wall), lambda d: recipe.lay(path, d, self.units), "걸어갈 수 없습니다")
            block = [{"type": "High Dirt", "at": [-13, 8], "size": [4, 3]}]
            self.bad(lambda d: d["arena"]["look"].update(marks=block), lambda d: recipe.lay(path, d, self.units), "arena.mine")
            rooms, units = example(ROOMS)
            solar = lambda d: d["arenas"]["발전실"]["look"].update(floor="Solar Array", marks=[])
            self.bad(solar, lambda d: recipe.lay(path, d, units), "건물을 못 지어서", rooms)
            leak = lambda d: d["arenas"]["복도"]["look"]["marks"].append({"type": "Platform", "at": [-20, -8], "size": [2, 6], "shape": "box"})
            self.bad(leak, lambda d: recipe.lay(path, d, units), "이어집니다", rooms)

    def test_copy(self):
        d = copy.deepcopy(self.base)
        d["rules"]["chances"] = 4
        self.assertTrue(quality.copied(plan.norm(d), {k: spread(v) for k, v in recipe.examples().items()}))

    def test_refused_map_is_not_written(self):
        d = copy.deepcopy(self.base)
        d["stages"] = d["stages"][:2]
        d["stages"][0]["foes"] = {"Zerg Hydralisk": 30}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(recipe.Refused):
                recipe.build(os.path.join(tmp, "x.scx"), d, self.units)
            self.assertEqual(os.listdir(tmp), [])


class Fight(unittest.TestCase):
    """모의가 게임의 셈을 따르는지."""

    @classmethod
    def setUpClass(cls):
        cls.base, cls.units = example(FROST)

    def one(self, mine, foes, **kw):
        """판 하나짜리 설계의 (편 설계, 장면, 능력치)."""
        d = copy.deepcopy(self.base)
        d["stages"] = [{"title": "", "tip": "", "mine": mine, "foes": foes} | kw.pop("stage", {})]
        d = plan.norm(d | kw)
        return d, fight.scene(d, self.units, d["stages"][0]), fight.tables(d, self.units)

    def test_damage_type_and_size(self):
        """방어를 뺀 뒤 피해 종류와 크기의 배율을 곱한다. 실드에는 다 들어간다."""
        import random
        kinds = ("Zerg Zergling", "Zerg Hydralisk", "Zerg Ultralisk", "Terran Marine", "Protoss Zealot")
        stats = self.one(dict.fromkeys(kinds, 1), {"Zerg Zergling": 1})[2][0]
        one = lambda name: fight.One(name, stats[name], (0, 0), False, random.Random(1))
        for name, damage, kind, lost in (("Zerg Zergling", 20, 1, 10), ("Zerg Hydralisk", 20, 2, 10), ("Zerg Ultralisk", 20, 1, 19), ("Terran Marine", 20, 3, 20)):
            u = one(name)
            was = u.hp
            fight.hurt(u, damage, fight.FACTOR[kind])
            self.assertAlmostEqual(was - u.hp, lost, msg=name)
        z = one("Protoss Zealot")
        fight.hurt(z, 20, fight.FACTOR[1])
        self.assertEqual((z.sh, z.hp), (40, 100))

    def test_levels_and_stats(self):
        both = {"Terran Marine": 1, "Zerg Zergling": 1}
        _, _, (mine, foes) = self.one(both, both)
        self.assertGreater(mine["Zerg Zergling"]["speed"], foes["Zerg Zergling"]["speed"])
        self.assertGreater(mine["Terran Marine"]["guns"][0][4], foes["Terran Marine"]["guns"][0][4])
        _, _, (mine, foes) = self.one(both, both, levels={"mine": {}, "foes": {"speed": True, "weapon": 2, "armor": 1}}, stats={"Terran Marine": {"hp": 80, "damage": 10}})
        self.assertLess(mine["Zerg Zergling"]["speed"], foes["Zerg Zergling"]["speed"])
        self.assertEqual((foes["Terran Marine"]["guns"][0][0], mine["Terran Marine"]["guns"][0][0]), (12, 10))
        self.assertEqual((foes["Terran Marine"]["armor"], foes["Terran Marine"]["hp"]), (1, 80))

    def test_crowd_and_medics(self):
        """근접 유닛은 겹쳐 서지 못하고, 메딕은 손을 안 써도 치료한다."""
        stats = self.one({"Zerg Zergling": 1}, {"Zerg Zergling": 1})[2][0]
        ling = [fight.One("Zerg Zergling", stats["Zerg Zergling"], (0, 0), False, mock.Mock(uniform=lambda a, b: 1.)) for _ in range(2)]
        ling[0].x += 1
        fight.crowd(ling, (600, 400))
        self.assertGreater(fight.gap(*ling), 10)

        def rate(mine):
            _, sc, st = self.one(mine, {"Protoss Dragoon": 3})
            return fight.rate(sc, st, 0, 12)[0]
        self.assertGreater(rate({"Terran Marine": 5, "Terran Medic": 2}), rate({"Terran Marine": 5}))

    def test_goals_waves_and_hold(self):
        ways = lambda mine, foes, **stage: (lambda d, sc, st: fight.rate(sc, st, .6, 8))(*self.one(mine, foes, stage=stage))
        army, few = {"Terran Marine": 10}, {"Zerg Zergling": 4}
        win, took = ways(army, few, goal={"kind": "survive", "seconds": 60})
        self.assertEqual(win, 1)
        self.assertAlmostEqual(took, 60 * turns.SECOND, delta=1)
        late = [{"units": few}, {"units": few, "after": {"seconds": 40}}]
        self.assertGreater(ways(army, late)[1], 40 * turns.SECOND)
        self.assertLess(ways(army, late, goal={"kind": "target", "unit": "Zerg Zergling"})[0], 1.01)
        rush, stand = ways({"Zerg Hydralisk": 4}, [{"units": {"Zerg Hydralisk": 5}}])[1], ways({"Zerg Hydralisk": 4}, [{"units": {"Zerg Hydralisk": 5}, "how": "hold"}])[1]
        self.assertNotEqual(rush, stand)
        self.assertEqual(ways({"Terran Marine": 10, "Terran Medic": 1}, {"Zerg Ultralisk": 6}, keep="Terran Medic")[0], 0)

    def test_more_hand_wins_more(self):
        for f in (RIVER, FROST):
            design, units = example(f)
            for r in fight.measure(design, units, 12, [1, 14]):
                self.assertGreater(r["wins"][-1][1], r["wins"][0][1] + .4)

    def test_chance(self):
        rows = [{"wins": [(0, 0.), (1, .5)]}] * 2
        self.assertAlmostEqual(fight.chance(rows, 1, 1), .25)
        self.assertAlmostEqual(fight.chance(rows, 2, 1), .5)
        self.assertAlmostEqual(fight.chance(rows, 2, 1, skip=True), .75)


class AnyUnit(unittest.TestCase):
    """어떤 유닛을 말해도 맵이 나온다. 표에 없던 유닛, 변수로 쓰던 건물, 파일런과 크립이 있어야 서는 건물."""

    def design(self, stages, base=SIDES):
        raw, units = example(base)
        raw["stages"] = [{"title": f"시험 {i}", "tip": "시험"} | s for i, s in enumerate(stages, 1)]
        raw["stats"], raw["arena"]["look"]["marks"] = {}, []
        raw["theme"]["names"] |= {u: f"유닛 {i}" for i, u in enumerate([*units["fighters"], *(r["name"] for r in fight.raw_table().values())])}
        raw["theme"]["messages"] = {k: k for k in quality.MESSAGES} | raw["theme"]["messages"]
        return raw, units

    def target(self, unit, at="북", **more):
        return {"mine": {"Terran Marine": 12}, "foes": [{"units": {unit: 1}, "at": at}, {"units": {"Zerg Zergling": 4}, "at": "남"}],
                "goal": {"kind": "target", "unit": unit}} | more

    def build(self, name, raw, units):
        """재고(난이도는 안 본다) 끝까지 돌리고 만들어 다시 읽는다."""
        d = plan.norm(raw)
        self.assertEqual(quality.stages(d, units), [])
        found, _ = quality.flow(d, units, rows_of([.4] * len(d["stages"])), games=1)
        self.assertEqual(found, [])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, name + ".scx")
            recipe.build(path, d, units, checked=True)
            self.assertEqual(check_map.check(path)[0], [])
            return d, scmap.Cli(path).trigger_text().replace("\r", "")

    def test_any_building_can_be_the_target(self):
        """레시피가 변수로 쓰던 건물을 부수는 판. 변수는 다른 칸으로 옮겨 간다."""
        goals = ("Zerg Hatchery", "Zerg Spire", "Terran Engineering Bay", "Protoss Gateway", "Protoss Photon Cannon", "Zerg Sunken Colony")
        raw, units = self.design([self.target(u) for u in goals])
        d, text = self.build("target", raw, units)
        moved = engine.moved(d)
        self.assertEqual(set(moved), {"Zerg Hatchery", "Zerg Spire", "Terran Engineering Bay"})
        for u, new in moved.items():
            self.assertNotIn(f'", "{u}", Set To', text)
            self.assertNotRegex(text, rf'Deaths\("[^"]+", "{u}"')
            self.assertIn(f'"{new}"', text)
            self.assertNotIn(new, goals)
        for i, u in enumerate(goals, 1):
            self.assertRegex(text, rf'Create Unit\("Player 8", "{u}", 1, "foe"\)')
        self.assertEqual([w["units"] for w in d["stages"][3]["waves"]][0], {"Protoss Pylon": 1}, "파일런을 스스로 놓는다")
        self.assertEqual(d["seconds"]["rest"], 7)

    def test_power_comes_before_the_building(self):
        """파일런은 부대와 함께, 힘이 있어야 서는 건물은 다음 바퀴에 나온다. 그동안 깬 것으로 치지 않는다."""
        raw, units = self.design([self.target("Protoss Gateway"), self.target("Protoss Cybernetics Core")])
        rows = turns.parse(engine.Script(raw, units).text())
        g = turns.Game(rows, raw, [1, 2], [1, 0], [9, 9])
        seen = []
        act = g.act

        def spy(me, name, a):
            if name == "Create Unit" and a[1].startswith("Protoss "):
                seen.append((round(g.time / engine.CYCLE), a[1]))
            act(me, name, a)
        g.act = spy
        g.run()
        self.assertEqual([u for _, u in seen], ["Protoss Pylon", "Protoss Gateway", "Protoss Pylon", "Protoss Cybernetics Core"])
        self.assertEqual((seen[1][0] - seen[0][0], seen[3][0] - seen[2][0]), (1, 1))
        self.assertEqual([t["how"] for t in g.turns], ["WON", "LOST"])
        raw["arena"] = raw["arena"] | {"box": [40, 16, 56, 82], "foe": {"북": [44, 26], "남": [48, 72]}}
        raw["arena"]["foe"]["북"] = [43, 19]
        self.assertTrue(plan.powered(plan.norm(raw)["arenas"][0], plan.norm(raw)["stages"][0], "북"))

    def test_units_outside_the_table(self):
        """영웅, 가디언, 태우는 유닛을 사람이 받고, 컴퓨터는 마법 유닛과 영웅을 섞어 온다."""
        raw, units = self.design([
            {"mine": {"Jim Raynor (Marine)": 3, "Zerg Guardian": 2}, "foes": {"Hunter Killer (Hydralisk)": 3, "Terran Medic": 1}},
            {"mine": {"Protoss Shuttle": 1, "Protoss Reaver": 2}, "foes": {"Zerg Hydralisk": 6, "Protoss High Templar": 2}},
            {"mine": {"Fenix (Dragoon)": 2, "Edmund Duke (Tank Mode)": 1}, "foes": {"Devouring One (Zergling)": 6, "Rhynadon (Badlands Critter)": 1}}])
        raw["marker"] = "Zerg Zergling"
        d, text = self.build("heroes", raw, units)
        for u in ("Jim Raynor (Marine)", "Zerg Guardian", "Protoss Shuttle", "Fenix (Dragoon)", "Edmund Duke (Siege Tank)"):
            self.assertIn(f'Create Unit("Current Player", "{u}"', text)
        self.assertIn('Create Unit("Player 8", "Rhynadon (Badlands)", 1, "foe")', text)
        self.assertIn('Create Unit("Player 8", "Hunter Killer (Hydralisk)", 3, "foe")', text)
        notes = "\n".join(d["_notes"])
        self.assertIn("stages[1].foes 의 Terran Medic: 컴퓨터는", notes)
        # 셔틀에 탄 리버는 경기장 안에서 안 세어진다. 그 판만 맵 전체를 센다
        self.assertIn('Command("Current Player", "Protoss Reaver", At most, 0)', text)
        self.assertIn('Bring("Current Player", "Zerg Guardian", "arena", At most, 0)', text)
        rows = fight.measure(d, units, 4)
        self.assertEqual([bool(r.get("blind")) for r in rows], [False, True, False])

    def test_listed_units_keep_their_facts(self):
        """공용 표는 없는 유닛만 채운다. 손으로 맞춘 값은 그대로다."""
        listed = recipe.load_json(os.path.join(recipe.HERE, "units.json"))["fighters"]
        _, units = example(FROST)
        for u, facts in listed.items():
            self.assertEqual(units["fighters"][u], facts)
        for f in recipe.examples():
            self.assertEqual(engine.moved(example(f)[0]), {}, "겹치지 않으면 변수 칸을 안 옮긴다")

    def test_too_many_buildings(self):
        """모든 건물을 다 세워도 칸이 모자라면 말하고, 모자라지 않으면 옮긴다."""
        raw, _ = self.design([])
        many = [u for u in (*engine.HOST_VARS.values(), *engine.MINE_VARS.values()) if u != "Terran Comsat Station"]
        raw["stages"] = [self.target(u) | {"title": u, "tip": ""} for u in many]
        self.assertEqual(len(set(engine.moved(raw).values())), 31)
        raw["stages"] += [self.target(u) | {"title": u, "tip": ""} for u in engine.SPARE[:9]]
        with self.assertRaises(ValueError):
            engine.moved(raw)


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

    FILES = (RIVER, FROST)

    def test_examples(self):
        for f in self.FILES:
            cli = self.make(f[:5], *example(f))
            self.assertNotIn("Wait(", cli.trigger_text())
            self.assertEqual(set(quality.sections(cli)[b"MASK"]), {0x7F}, "사람에게만 검다. 컴퓨터에게도 검으면 건물이 안 설 수 있다")
            self.assertEqual(quality.sections(cli)[b"OWNR"][:8], bytes([6] * 7 + [5]), "사람 일곱과 컴퓨터 하나")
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
        listed = recipe.load_json(os.path.join(recipe.HERE, "units.json"))["fighters"]
        every = [u for u, k in listed.items() if not k.get("support") and u != "Zerg Overlord"]
        design["stages"] = [{"title": "시험", "tip": "시험", "mine": {u: 2}, "foes": {"Zerg Hydralisk": 2}} for u in every]
        design["stats"] = {"Zerg Hydralisk": {"hp": 90, "armor": 3, "damage": 7}, "Terran Goliath": {"damage": 20, "bonus": 2}}
        design["levels"] = {"mine": {"speed": True, "weapon": 3, "armor": 2}, "foes": {"speed": True, "weapon": 1}}
        design["lobby"]["beacon_unit"] = "Protoss Beacon"
        design["stages"][0]["mine"] |= {u: 1 for u, k in listed.items() if k.get("support")}
        design["theme"]["names"] |= {u: f"유닛 {i}" for i, u in enumerate(units["fighters"])}
        units["fighters"]["Terran Vulture"]["tech"] = [3]
        extra = {"locations": [{"name": "덤 자리", "box": [70, 2, 76, 6]}], "units": [{"unit": "Protoss Scout", "x": 80, "y": 5}]}
        cli = self.make("every", design, units, extra=extra, extra_triggers=BONUS)
        self.assertIn('Remove Unit("Player 12", "Protoss Beacon")', cli.trigger_text())
        self.assertIn('Remove Unit("Current Player", "Vulture Spider Mine")', cli.trigger_text())
        self.assertIn("덤 자리", cli.run("location", "list", cli.path))


class MapNew(Map):
    """네모 지형, 방 셋, 사방에서 오는 적, 점수 내기."""
    FILES = (ROOMS, SIDES)
    test_all_text_comes_from_the_design = test_other_units_and_extras = None

    def test_two_ways_of_ground_in_one_map(self):
        """붓과 네모를 섞고, 건물 벽으로 두른 방을 만든다."""
        design, units = example(FROST)
        design["terrain"]["rect"] = ["Flagstones"]
        design["decor"] = []                                            # 장식도 이름 없는 타일이라 빼고 본다
        design["terrain"]["shapes"] = [{"type": "building", "outline": "box", "box": [68, 47, 94, 62]}, {"type": "Flagstones", "outline": "box", "box": [70, 49, 92, 60]}]
        cli = self.make("mixed", design, units, check=False)
        kinds = scmap.group_terrain_name(7)
        tiles = cli.tiles(0, 0, 96, 64)
        self.assertEqual({kinds.get(tiles[y][x] >> 4) for x in range(70, 92) for y in range(49, 60)}, {"Flagstones"})


if __name__ == "__main__":
    unittest.main()
