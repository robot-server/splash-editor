#!/usr/bin/env python3
"""골격 검사. 원본 맵 없이 돈다: python3 test_recipe.py [클래스 이름]

SPLASH_CLI 와 SC_INSTALL 이 있어야 한다. Flow 는 트리거 모의, Refuse 는 망친 설계 거절, Words 는 사용자가 할 법한 말, Map 은 실제로 만든 맵을 본다.
"""
import collections
import copy
import json
import os
import re
import tempfile
import unittest
import unittest.mock

import recipe
import bracket
import engine
import fight
import kinds
import layout
import quality
import unit_facts
from layout import scmap

MARK = "※"
HANGUL = re.compile("[가-힣]")
DOCK, EIGHT, LADDER, LEAGUE, PEOPLE = "dock-seven.json", "lagoon-eight.json", "ring-seven.json", "oasis-league.json", "lagoon-people.json"
NEW_CARD = {"left": {"Zerg Hydralisk": 8}, "right": {"Protoss Zealot": 5, "Protoss Dragoon": 1}}
# 얹어 보는 예: 새 대회가 시작될 때 빈 땅에 구경거리를 놓는다 (NOTES.md 의 예 2)
EXTRA = {"locations": [{"name": "덤 자리", "box": [62, 91, 66, 94]}], "units": [{"unit": "Protoss Scout", "x": 64, "y": 94}]}
EXTRA_TRIGGER = f'''Trigger("Player 8"){{
Conditions:
	Deaths("Player 8", "{engine.VAR_UNITS[0]}", Exactly, {engine.CUP});

Actions:
	Create Unit("Player 8", "Protoss Scout", 1, "덤 자리");
	Give Units to Player("Player 8", "Player 12", "Protoss Scout", All, "덤 자리");
	Preserve Trigger();
}}'''


def example(name: str) -> tuple[dict, dict]:
    return recipe.load(os.path.join(recipe.HERE, "examples", name))


def marked(v):
    """보이는 글의 모든 줄 앞에 표시를 붙인다."""
    if isinstance(v, str):
        return "\n".join(MARK + line for line in v.split("\n"))
    return [marked(x) for x in v] if isinstance(v, list) else {k: marked(x) for k, x in v.items()}


def change(d: dict, *parts: dict) -> dict:
    """설계의 칸 몇 개를 바꾼 것. 안쪽 칸은 바꾼 것만 덮는다."""
    d = copy.deepcopy(d)
    for part in parts:
        for k, v in part.items():
            d[k] = d[k] | v if isinstance(v, dict) and isinstance(d.get(k), dict) else v
    return d


LIMITED = {"rules": {"overtime": "drain"}, "seconds": {"fight": 90, "overtime": 1.5}}
SAID = {"set_win": "\x07한 판 땄습니다", "set_lose": "\x06한 판 내줬습니다", "hold_mine": "\x07반 채웠습니다", "hold_foe": "\x06상대가 반 채웠습니다",
        "lose_next": "\x06졌습니다", "overtime": "\x06연장전", "draw_out": "\x06{draws}번 비겨서 탈락"}


def saying(d: dict) -> dict:
    """규칙을 바꾸면 더 나오는 글을 채운다."""
    d["theme"]["messages"] |= {k: SAID[k] for k in quality.messages(d) if k in SAID}
    return d


class Flow(unittest.TestCase):
    """대진이 멈추지 않고, 설계가 고른 규칙대로 돈다."""

    @classmethod
    def setUpClass(cls):
        cls.designs = {f: example(f) for f in (DOCK, EIGHT, LADDER, LEAGUE)}
        cls.rules = {f: bracket.Rules(*x) for f, x in cls.designs.items()}

    def finish(self, rules, case, people, g=0, **kw):
        game = bracket.play(rules, case, people, g, **kw)
        self.assertLessEqual(game.present, set(game.result), f"{case} {people}명이 끝나지 않았다")
        self.assertEqual(game.problems, [])
        return game

    def test_every_headcount_ends(self):
        for name, rules in self.rules.items():
            for case in ("보통", "이탈", "동시 전멸"):
                for people in range(1, rules.b.people + 1) if case == "보통" else (rules.b.people,):
                    with self.subTest(name=name, case=case, people=people):
                        self.finish(rules, case, people)

    def test_tables(self):
        """대진표가 이어진다: 모두 뛰고, 이긴 사람과 진 사람이 갈 곳이 맞다."""
        b = lambda kind, seats: layout.Bracket({"seats": seats, "arenas": [{}] * layout.MOST_GAMES, "rules": layout.ORIGINAL | {"bracket": kind}})
        for seats in range(2, 9):
            x = b("knockout", seats)
            self.assertEqual((x.count, x.final, x.ends), (seats - 1, seats - 1, [seats - 1]))
            self.assertTrue(all(x.start))
        x = b("double", 4)
        self.assertEqual((x.place(x.down[x.code(1, 0)]), x.place(x.down[x.code(3, 1)]), x.final), ((4, 0), (5, 1), 6))
        for seats in (3, 4, 5):
            x = b("league", seats)
            self.assertEqual({frozenset(g) for g in x.table}, {frozenset((i, j)) for i in range(1, seats + 1) for j in range(1, i)})
            self.assertEqual((x.up, x.final), (x.down, 0))
            for k in set(x.level.values()):              # 한 단계에 같은 사람이 두 번 나오지 않는다
                men = [s for n in x.games if x.level[n] == k for s in x.table[n - 1]]
                self.assertEqual(len(men), len(set(men)))
        self.assertEqual([x for x in b("ladder", 5).table], [(1, 2), ("W1", 3), ("W2", 4), ("W3", 5)])

    def test_solo_can_win_and_lose(self):
        for name, rules in self.rules.items():
            for cpu, want in ((.05, "Victory"), (40, "Defeat")):
                with self.subTest(name=name, want=want):
                    self.assertEqual(bracket.Game(rules, [2], cpu=[cpu] * 9).run().result, {2: want})

    def test_same_for_any_headcount(self):
        """컴퓨터 부대의 크기와 목표 점수는 사람 수를 보지 않는다."""
        for rules in self.rules.values():
            for row in rules.rows:
                if any(c == "Create Unit" and a[0] == "Player 8" for c, a in row["do"]):
                    self.assertFalse({a[1] for c, a in row["when"] if c == "Deaths"} & {rules.vars[v][1] for v in ("humans", "solo", "lone")})

    def test_score_is_only_wins(self):
        """이긴 경기마다 적힌 점수, 부전승은 0점, 목표를 채우면 바로 끝난다."""
        design = self.designs[EIGHT][0]
        game = self.finish(self.rules[EIGHT], "보통", 3, 2)
        wins = sum(bool(re.search(r"\+\d", text)) for _, _, text in game.said)
        self.assertEqual(sum(game.score.values()), wins * design["win_points"])
        self.assertGreater(sum("그냥 올라갑니다" in t for _, _, t in game.said), 0)
        self.assertEqual(max(game.score.values()), design["goal"])

    def test_original_way_is_the_default(self):
        """규칙을 안 적으면 배운 맵처럼 논다: 시간 제한 없음, 비기면 이길 때까지 다시, 목표 점수까지 계속, 받자마자 경기장으로."""
        for name in (EIGHT, DOCK):
            raw = recipe.load_json(os.path.join(recipe.HERE, "examples", name))
            self.assertFalse({"rules", "draw_limit", "max_cups"} & set(raw) | {"ready", "fight", "overtime"} & set(raw["seconds"]))
            d, rules = self.designs[name][0], self.rules[name]
            self.assertEqual(d["rules"], layout.ORIGINAL)
            # 싸우는 동안 유닛을 죽이는 것은 경기장 밖 띠뿐이고, 둘 다 떨어지는 상태로 가는 길이 없다
            go = {rules.vars[f"go{n}"][1] for n in rules.b.games}
            for row in rules.rows:
                for call, a in row["do"]:
                    self.assertFalse(call == "Kill Unit At Location" and not a[3].startswith("out"), row)
                    self.assertFalse(call == "Set Deaths" and a[0] == "Player 8" and a[1] in go and a[3] == str(engine.VOID), row)
            game = bracket.Game(rules, [1, 2], fight="hide").run(3000)          # 안 싸우면 아무도 안 죽고 기다린다
            self.assertEqual((game.result, game.host("cup"), len({k[0] for k in game.army})), ({}, 1, 2))
            game = bracket.play(rules, "동시 전멸", 2, 1)
            self.assertEqual((game.draws, len(game.result)), (5, 2))

    def test_champion_is_told_once(self):
        """우승자를 뺀 모두에게 한 대회에 한 번만 알린다. 번호가 앞이든 뒤든 같다."""
        for rules, people in ((self.rules[EIGHT], 7), (bracket.Rules(*example(PEOPLE)), 8)):
            game = self.finish(rules, "보통", people, 1)
            cups = sum("결승 승리" in t for *_, t in game.said)
            told = [sum(m == p and re.search("우승!", t) is not None for _, m, t in game.said) + sum(m == p and "결승 승리" in t for _, m, t in game.said)
                    for p in range(1, people + 1)]
            self.assertLessEqual(set(told), {cups, cups - 1})                   # 마지막 대회는 우승과 함께 게임이 끝난다

    def test_eight_people_without_a_computer(self):
        """컴퓨터가 없는 판은 여덟이 모두 뛰고, 어느 자리가 비어도 되고, 동시 전멸을 진행하는 사람의 패배로 치지 않는다."""
        d, units = example(PEOPLE)
        self.assertNotIn(PEOPLE, recipe.examples())                              # 몇 칸만 바꾼 것은 새 설계를 견줄 예시가 아니다
        self.assertEqual(recipe.refusals(quality.shape(d) + quality.cards(d, units) + quality.texts(d) + quality.plan(d)), [])
        rules = bracket.Rules(d, units)
        self.assertEqual(rules.b.people, 8)
        for seats in ([1, 2, 3, 4, 5, 6, 7, 8], [2, 7], [3, 4], [8, 1], [2, 4, 6, 8], [5, 6, 7]):
            with self.subTest(seats=seats):
                game = bracket.Game(rules, seats, seed=1).run()
                self.assertEqual((set(game.result), game.problems, list(game.result.values()).count("Victory")), (set(seats), [], 1))
        game = self.finish(rules, "동시 전멸", 2, 1)
        self.assertEqual(game.draws, 5)
        self.assertEqual(bracket.Game(rules, [4]).run().result, {4: "Defeat"})      # 혼자면 알리고 끝낸다

    def test_anyone_may_leave_at_any_moment(self):
        """진행하던 사람이 어느 바퀴에 나가도 다음 사람이 이어받는다. 점수나 부대가 두 번 나오지 않는다."""
        d, units = example(PEOPLE)
        rules = bracket.Rules(d, units)
        most = max(sum(c[s].values()) for c in d["cards"] for s in layout.SIDES)
        shared = [u for _, u in rules.vars.values() if u not in (rules.vars["lead"][1], rules.vars["pulse"][1])]
        seen = set()

        class Watched(bracket.Game):
            def battle(self):
                now = collections.Counter(k[0] for k, n in self.army.items() for _ in range(n))
                assert max(now.values(), default=0) <= most, now
                super().battle()

        for first in range(200):                        # 첫 대회의 시작부터 둘째 대회까지, 한 바퀴씩 밀어 가며
            when = 8 + first * .25
            game = Watched(rules, [1, 2, 3, 4, 5, 6, 7, 8], seed=5, leave={1: when, 2: when + 20.25, 3: when + 31}).run(when + 260)
            told = sum("이겼습니다!" in t or "결승 승리" in t for *_, t in game.said)
            self.assertEqual((told, game.problems), (sum(game.score.values()), []), when)
            self.assertGreaterEqual(game.host("cup"), 2, when)
            for unit in shared:                         # 남은 사람의 칸은 모두 같다
                self.assertEqual(len({game.deaths.get((p, unit), 0) for p in (4, 5, 6, 7, 8)}), 1, unit)
            seen.add(tuple(sorted(game.present)))
        self.assertEqual(seen, {(4, 5, 6, 7, 8)})

    def test_everyone_meets_everyone(self):
        """일곱이 하는 리그는 한 번에 21경기다. 한 경기장에서 잇달아 하는 경기들이 값을 나눠 써도 섞이지 않는다."""
        d, _ = self.designs[LEAGUE]
        rules = self.rules[LEAGUE]
        shared = self.rules[LADDER].vars
        self.assertLess(len(set(shared.values())), len(shared))
        for people, each in ((7, 21), (5, 20)):     # 빈자리는 컴퓨터가 채운다. 컴퓨터끼리는 안 붙는다
            game = self.finish(rules, "보통", people, 2)
            self.assertEqual(game.matches - game.draws, each * d["max_cups"])

    def test_one_referee_for_each_arena_plays_the_same(self):
        """경기가 아주 많으면 심판 트리거를 경기장마다 한 벌만 둔다. 누가 어떤 부대로 누구와 붙고 몇 점을 받는지는 그대로다."""
        design = self.designs[LEAGUE]

        class Logged(bracket.Game):
            def watch(self, before):
                now = self.state()
                for i, t in enumerate(self.r.tables, 1):
                    if now[i] == engine.FIGHT and before[i] == engine.ENTER:
                        self.log.append((self.host("cup"), sorted((p, u, n) for (p, u, a), n in self.army.items() if a == self.b.arena(t))))
                super().watch(before)

        def play(rules, seats, **kw):
            game = Logged(rules, seats, seed=7, **kw)
            game.log = []
            game.run()
            return sorted(game.log), game.score, game.result, [t for _, p, t in sorted(game.said, key=lambda x: (x[1], x[0]))]

        with unittest.mock.patch.object(engine, "packed", lambda *_: False):
            plain = bracket.Rules(*design)
        self.assertLess(len(self.rules[LEAGUE].rows), .55 * len(plain.rows))
        for seats, kw in ((range(1, 8), {}), ([2, 3, 5], {}), ([6], {}), (range(1, 8), {"leave": {1: 60.1, 4: 200.1}})):
            # 숨기만 하면 시간이 다 되어 많이 남은 쪽이 이긴다. 주사위가 안 들어가 둘이 똑같이 흘러야 한다
            one, two = (play(r, seats, fight="hide", **kw) for r in (plain, self.rules[LEAGUE]))
            self.assertTrue(one[0])
            for a, b in zip(one, two):
                self.assertEqual(a, b)

    def test_points_and_sets_per_round(self):
        d, units = self.designs[DOCK]
        d = change(d, {"rules": {"best_of": [1, 1, 3]}, "win_points": [1, 1, 3], "goal": 9})
        d["theme"]["messages"] |= {"set_win": "한 판 이김", "set_lose": "한 판 짐"}
        game = self.finish(bracket.Rules(d, units), "보통", 7)
        self.assertGreater(sum("한 판 이김" in t for *_, t in game.said), 0)
        finals = sum("결승까지 이겼습니다" in t for *_, t in game.said)
        before = sum("이번 경기 통과" in t for *_, t in game.said)
        self.assertEqual(sum(game.score.values()), 3 * finals + before)

    def test_order_of_cards(self):
        """좌우 바꾸기, 랜덤, 앞의 몇 개만 차례로, 되풀이."""
        d, units = self.designs[EIGHT]
        script = engine.Script(d, units)
        self.assertEqual(script.sets[1][0], script.sets[0][0][::-1])
        self.assertEqual(len(script.sets), 2 * len(d["cards"]) - 1)                 # 마지막은 같은 부대끼리라 한 번
        longer = saying(change(d, LIMITED, {"max_cups": 30, "goal": 900, "draw_limit": 2}))
        game = bracket.Game(bracket.Rules(longer, units), [1, 2], fight="hide").run()
        self.assertEqual((game.host("cup"), game.host("set")), (30, len(script.sets)))        # 다 나온 뒤에는 마지막 것을 되풀이한다
        for order, after, front in (("random", "loop", 0), (3, "loop", 5), ("random", "last", 0)):
            decks = engine.Script(change(d, {"rules": {"order": order, "after_last": after}}), units).decks
            self.assertEqual(len(decks), 16)
            self.assertGreater(len({tuple(x) for x in decks}), 10)
            for deck in decks:
                self.assertEqual(sorted(deck), list(range(1, len(script.sets) + 1)))
                self.assertEqual(deck[:front], list(range(1, front + 1)))
                self.assertTrue(after == "loop" or deck[-1] == len(script.sets))
        self.assertEqual(len(engine.Script(change(d, {"rules": {"swap": False}}), units).sets), len(d["cards"]))

    def test_random_seats_and_cards_differ_by_game(self):
        rules = self.rules[LADDER]
        seen = set()
        for seed in range(6):
            game = bracket.Game(rules, [1, 2, 3, 4, 5], seed=seed).run(400)
            seen.add((game.host("deck"), game.host("mix"), game.host("card")))
        self.assertGreater(len(seen), 4)

    def test_more_cards(self):
        design, units = copy.deepcopy(self.designs[DOCK])
        design["cards"].insert(-1, NEW_CARD)
        self.assertEqual(recipe.refusals(quality.cards(design, units)), [])
        self.finish(bracket.Rules(design, units), "보통", 4)

    def test_extra_trigger_keeps_flow(self):
        text = re.sub(r"Create Unit.*|Give Units.*", 'Set Deaths("Player 8", "Protoss Scout", Add, 1);', EXTRA_TRIGGER, count=1)
        text = "\n".join(x for x in text.split("\n") if "Give Units" not in x)
        more = bracket.Rules(*self.designs[EIGHT], text)
        a, b = (bracket.play(r, "보통", 3, 1) for r in (self.rules[EIGHT], more))
        self.assertEqual((a.time, a.result, a.score), (b.time, b.result, b.score))
        self.assertEqual(b.deaths[8, "Protoss Scout"], b.host("cup"))

    def test_variables_do_not_clash(self):
        """변수 자리가 겹치지 않고, 정말 죽어서 값이 오를 수 있는 유닛은 쓰지 않는다."""
        for (design, units), rules in zip(self.designs.values(), self.rules.values()):
            slots = set(rules.vars.values())
            shared = {v for v in engine.node_vars(design) if v not in ("st", "go")}
            for slot in slots:                          # 같은 경기장에서 차례로 하는 경기들만 한 칸을 나눠 쓴다
                names = [x for x, at in rules.vars.items() if at == slot]
                if len(names) > 1:
                    self.assertEqual(len({(v, rules.b.arena(n)) for v in shared for n in rules.b.games if f"{v}{n}" in names}), 1, names)
            self.assertEqual(rules.vars["main"], ("Player 8", engine.VAR_UNITS[0]))
            alive = set(recipe.seen_units(design)) | {b for f in units["fighters"].values() for b in f.get("becomes", [])}
            alive |= set(design["markers"].values()) | {"Dark Swarm", "Disruption Web", "Spider Mine", "Scanner Sweep", "Zerg Broodling",
                                                        "Start Location", "Map Revealer", "Lurker Egg", "Protoss Dark Archon"}
            self.assertFalse(alive & ({u for _, u in slots} | set(engine.MINE_VARS.values())))

    def test_variables_live_where_the_game_keeps_them(self):
        """죽음 수는 P1~P8 칸에만, 사람 칸은 그 사람의 트리거만 고친다. 남의 at 은 아직 있는지와 함께 본다."""
        for rules in self.rules.values():
            for row in rules.rows:
                for call, a in row["do"]:
                    if call == "Set Deaths":
                        self.assertTrue(a[0] == "Player 8" or a[0] == engine.ME and 8 not in row["owners"], row)
                seen = {(a[0], a[1]) for call, a in row["when"] if call == "Deaths" and a[2:] != ["Exactly", "0"]}
                for who, unit in seen:
                    if unit == engine.MINE_VARS["at"] and who not in (engine.ME, "Player 8"):
                        self.assertIn(rules.vars[f"beat{who.split()[1]}"], seen)

    def test_old_slots_stop_the_flow(self):
        """모의가 게임처럼 P9~P12 에 적은 것을 버린다. 변수를 거기로 옮기면 멈춘다."""
        real = engine.variables
        moved = lambda *a: {k: ("Player 9" if k.startswith("st") else who, unit) for k, (who, unit) in real(*a).items()}
        with unittest.mock.patch.object(engine, "variables", moved):
            game = bracket.Game(bracket.Rules(*self.designs[DOCK]), [1, 2]).run(1500)
        self.assertFalse(game.result)
        self.assertFalse(any(who > 8 for who, _ in game.deaths))

    def test_nothing_without_a_design(self):
        self.assertEqual(recipe.main(["out.scx"]), 2)


class Refuse(unittest.TestCase):
    """일부러 망친 설계는 까닭과 함께 거절된다."""

    def setUp(self):
        self.d, self.units = example(DOCK)

    def refused(self, why, look):
        self.assertTrue(any(re.search(why, x) for x in recipe.refusals(look)), look)

    def noted(self, why, look):
        """거절하지는 않고 알려 주기만 한다."""
        self.assertTrue(any(re.search(why, x) for x in look if x.startswith(quality.NOTE)), look)

    def test_examples_pass(self):
        for name in (DOCK, EIGHT, LADDER, LEAGUE):
            d, units = example(name)
            self.assertEqual(recipe.refusals(quality.shape(d) + quality.cards(d, units) + quality.texts(d) + quality.looks(d) + quality.plan(d)), [])
            self.assertEqual(quality.copied(d, recipe.examples()), [])

    def test_shape(self):
        for part, why in (({"seats": 9}, "2~8"), ({"rooms": self.d["rooms"][:3]}, "rooms 는 사람 수만큼 7개"), ({"champion_bonus": 5}, "없는 규칙"), ({"seats": 4}, "4명까지입니다. 7명까지 됩니다"), ({"goal": None, "solo_goal": 20}, "끝나지 않습니다"),
                          ({"rules": {"host": "player", "fill": True}}, "컴퓨터가 없어"), ({"rules": {"overtime": "drain"}}, "seconds.fight"),
                          ({"cpu_size": [2, 1]}, "단계 수만큼 3개"), ({"choices": []}, "고민"), ({"goal": None}, "solo_goal"),
                          ({"seconds": {"fight": 900}}, "seconds.fight"), ({"solo_goal": 900}, "못 채웁니다"), ({"aim": {"difficulty": "보통"}}, "aim 은"),
                          ({"rules": {"seeding": "rank"}}, "rules.seeding.*shuffle"), ({"rules": {"win": {"hold": 1}}}, "rules.win"),
                          ({"rules": {"overtime": "shrink"}}, "seconds.shrink"), ({"rules": {"watch": "all"}}, "bend.watch_all"),
                          ({"rules": {"bracket": "league"}}, "이 대진은 28경기"), ({"rules": {"bracket": [[1, 2], [3, 4], ["W1", "W3"]]}}, "'W3' 는 안 됩니다"),
                          ({"rules": {"bracket": [[1, 2], [3, 4], ["W1", "W1"]]}}, "두 번 썼습니다"), ({"rules": {"bracket": [[1, 2], ["W1", 3]]}}, "4번 자리가")):
            with self.subTest(why=why):
                self.refused(why, quality.shape(change(self.d, part)))
        del self.d["terrain"]
        self.refused("terrain", quality.shape(self.d))

    def test_every_rule_has_an_original(self):
        self.assertEqual(set(layout.ORIGINAL), set(quality.RULES))

    def test_magic_is_told_not_refused(self):
        """모의가 못 재는 마법은 막지 않고 알린다. 둘만 남으면 안 끝나는 짝도 알린다."""
        d = change(self.d, {"rules": {"swap": False}})
        d["cards"] = [{"left": {"Protoss Dragoon": 2, "Protoss Corsair": 2}, "right": {"Terran Goliath": 9}},
                      {"left": {"Protoss High Templar": 2, "Protoss Dark Archon": 1}, "right": {"Zerg Mutalisk": 5}, "cpu": {"left": {"Protoss Archon": 1}}},
                      {"left": {"Protoss Corsair": 2, "Protoss Dragoon": 2}, "right": {"Zerg Hydralisk": 3, "Protoss Zealot": 2}}]
        d["theme"]["names"] |= {"Protoss Dark Archon": "다칸", "Protoss Archon": "아콘"}
        look = quality.cards(d, self.units)
        self.assertEqual(recipe.refusals(look), [])
        self.noted("3번 조합: Protoss Corsair 와 Protoss Zealot 만 남으면", look)
        self.assertEqual([x for x in quality.balance(d, self.units, 4)[0] if "조합은" in x and not x.startswith(quality.NOTE)], [])

    def test_unknown_and_missing_cells(self):
        """유닛 능력치를 조합마다 다르게 적는 것을 포함해, 말없이 무시되는 칸이 없다."""
        for edit, why in ((lambda d: d["cards"][1].update(hp={"Terran Marine": 80}), r"cards\[2\].hp: .*종류마다 하나뿐"),
                            (lambda d: d.update(units={"fighters": {"Terran Marine": {"damage": 9}}}), "Terran Marine.damage: .*종류마다 하나뿐"),
                            (lambda d: d["arenas"][2]["look"]["marks"][0].pop("size"), r"arenas\[3\].look.marks\[1\].size"),
                            (lambda d: d["rooms"][0].update(floot="Dirt"), r"rooms\[1\].floot: 모르는"),
                            (lambda d: d["terrain"].pop("pad"), "terrain.pad")):
            d = copy.deepcopy(self.d)
            edit(d)
            with self.subTest(why=why):
                self.refused(why, quality.shape(d))

    def test_same_cell_twice(self):
        """JSON 은 같은 칸을 두 번 적으면 마지막 값만 남긴다."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "d.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"cards": [{"left": {"Terran Marine": 4, "Terran Marine": 9}}]}')
            with self.assertRaisesRegex(recipe.Refused, "Terran Marine 를 두 번"):
                recipe.load(path)

    def test_all_kinds_at_once_and_kept_ground(self):
        """여러 종류가 함께 어긋나면 한꺼번에 알리고, 달라고 하면 지형만 깐 맵을 남긴다."""
        self.d["cards"][0]["left"] = {"Terran SCV": 8}
        self.d["theme"]["messages"]["go"] = ""
        self.d["cards"][1]["left"] = {"Zerg Ultralisk": 60}
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "x.scx")
            with self.assertRaises(recipe.Refused) as got:
                recipe.build(out, self.d, self.units, keep_refused=True)
            self.assertEqual(set(got.exception.groups), {recipe.CARDS, recipe.TEXTS, recipe.GROUND})
            self.assertEqual(os.listdir(tmp), ["x-거절됨.scx"])

    def test_cards(self):
        for left, right, why in (({"Protoss Scarab": 2}, {"Zerg Hydralisk": 8}, "트리거로 만들 수 없"), ({"Terran Barracks": 1}, {"Zerg Zergling": 8}, "건물은"),
                                 ({"Terran Marin": 8}, {"Zerg Zergling": 8}, "그런 유닛이 없"), ({"Flag": 1}, {"Zerg Zergling": 8}, "싸우는 유닛이 아니"),
                                 ({"Terran Medic": 3}, {"Zerg Zergling": 3}, "잡을 수 있는"),
                                 ({"Protoss Dark Templar": 2}, {"Terran Marine": 8}, "볼 유닛"), ({"Zerg Mutalisk": 5}, {"Protoss Zealot": 5}, "공중 유닛을 때릴"),
                                 ({"Protoss Carrier": 2}, {"Protoss Reaver": 3}, "공중 유닛을 때릴"), ({"Zeratul (Dark Templar)": 2}, {"Terran Marine": 8}, "볼 유닛"),
                                 ({"Protoss High Templar": 3}, {"Zerg Lurker": 3, "Zerg Overlord": 1}, "컴퓨터가 쓸 수 있는")):
            self.d["cards"][0] = {"left": left, "right": right}
            with self.subTest(why=why):
                self.refused(why, quality.cards(self.d, kinds.gather(self.d)))
        self.d["cards"][0] = {"left": {"Zerg Lurker": 3}, "right": {"Terran Marine": 8, "Protoss Observer": 1}}
        self.noted("상대편 부대로 대신", quality.cards(self.d, self.units))
        self.assertEqual(layout.cpu_army(self.d["cards"][0], "left", self.units), {"Terran Marine": 8, "Protoss Observer": 1})
        self.d["cards"] = [{"left": {"Terran Marine": 30}, "right": {"Zerg Zergling": 50}}]
        self.assertEqual(recipe.refusals(quality.cards(self.d, self.units)), [])
        for why in ("1개뿐", "30마리"):
            self.noted(why, quality.cards(self.d, self.units))
        d = change(self.d, {"rules": {"win": "leader"}})
        d["cards"][0]["leader"] = {"left": "Terran Marine", "right": "Zerg Zergling"}
        self.refused("꼭 1기", quality.cards(d, self.units))

    def test_texts(self):
        m = self.d["theme"]["messages"]
        for text, why in (("", "빈 글"), ("{color}이(가) 우승", "조사"), ("{nobody} 우승", "채워 넣을 수 없는"), ("가" * 50, "45자")):
            m["champion_other"] = text
            self.refused(why, quality.texts(self.d))
        del m["champion_other"]
        self.refused("champion_other", quality.texts(self.d))

    def test_colors(self):
        said = self.d["theme"]["messages"]
        for edit, why, tell in ((lambda t: t.update(objectives=re.sub(r"[\x02-\x07]", "", t["objectives"])), "objectives: 노랑", self.noted),
                            (lambda t: t["messages"].update(win="이겼습니다"), "messages.win: 초록", self.noted),
                            (lambda t: t["messages"].update(lose="\x07졌습니다"), "messages.lose: 빨강", self.noted),
                            (lambda t: t["messages"].update(go="\x11시작"), "messages.go: 색 코드는", self.refused),
                            (lambda t: t.update(messages={k: "\x02" + re.sub(r"[\x02-\x07]", "", v) for k, v in said.items()}), "강조한 글이 0개", self.noted)):
            d = copy.deepcopy(self.d)
            edit(d["theme"])
            with self.subTest(why=why):
                tell(why, quality.texts(d))

    def test_any_unit_gets_its_facts(self):
        """목록에 없던 유닛도 이름만 적으면 속도, 무기, 기술이 채워진다. 우리 표에 있던 유닛의 값은 그대로다."""
        facts = {n: kinds.derive(n) for n in unit_facts.table() if not kinds.trouble(n)}
        self.assertGreater(len(facts), 75)
        self.assertEqual((facts["Protoss Reaver"]["hangar"], facts["Gantrithor (Carrier)"]["hangar"]), (10, 8))
        self.assertEqual((facts["Jim Raynor (Vulture)"]["tech"], facts["Edmund Duke (Tank Mode)"]["becomes"]), ([3], ["Edmund Duke (Siege Mode)"]))
        self.assertTrue(facts["Zeratul (Dark Templar)"]["stealth"] and facts["Zerg Queen"]["spell"])
        for units in (example(x)[1] for x in (DOCK, EIGHT, LEAGUE)):
            self.assertLessEqual(set(units["fighters"]), set(kinds.own_table()))
        for name in ("Protoss Carrier", "Zerg Guardian", "Terran SCV", "Zerg Scourge"):
            d = change(self.d, {})
            d["cards"] = [{"left": {name: 4}, "right": {"Terran Goliath": 4}}] if name != "Zerg Scourge" else [{"left": {name: 9, "Zerg Zergling": 4}, "right": {"Terran Wraith": 4}}]
            units = kinds.gather(d)
            even, seconds = fight.measure(d, units, 6)[0]["even"], fight.measure(d, units, 6)[0]["seconds"]
            self.assertTrue(0 <= even <= 1 and seconds < 180, name)

    def test_any_standing_unit_can_mark(self):
        """저글링과 일꾼도 표시로 세운다. 버로우가 열렸거나 경기에 끼어드는 것만 막는다."""
        look = lambda d, name: [x for x in quality.plan(change(d, {"markers": {"won": name}})) if "markers" in x]
        for name in ("Terran SCV", "Protoss Probe"):
            self.assertEqual(recipe.refusals(look(self.d, name)), [])
            self.noted("아무것도 못 짓습니다", look(self.d, name))
        self.refused("땅에 숨으면", look(self.d, "Zerg Drone"))
        d = copy.deepcopy(self.d)
        d["cards"] = [{"left": {"Terran Marine": 8}, "right": {"Protoss Zealot": 5}}]
        for name in ("Zerg Zergling", "Zerg Drone", "Protoss Forge"):
            self.assertEqual(recipe.refusals(look(d, name)), [])
        for name, why in (("Zerg Spire", "크립"), ("Protoss Nexus", "pad_size"), ("Terran Refinery", "가스"), ("Zerg Larva", "트리거로"), ("Zerg Overlord", "날아다닐"), ("Map Revealer", "안 보입니다")):
            self.refused(why, look(d, name))

    def test_plan(self):
        for edit, why in ((lambda d: d["arenas"][1].update(box=[30, 20, 62, 48]), "겹칩니다"),
                            (lambda d: d["arenas"][0].update(box=[-4, 2, 34, 30]), "맵 밖"),
                            (lambda d: d["arenas"][0].update(box=[30, 2, 41, 11]), "작습니다"),
                            (lambda d: d["board"][0].update(left=[25, 8]), "바로 옆"),
                            (lambda d: d["markers"].update(won="Jim Raynor (Marine)"), "끼어듭니다"),
                            (lambda d: d["markers"].update(won="Protoss Zealot"), "조합에도"),
                            (lambda d: d["markers"].update(won="Terran Barracks"), "날아다닐"),
                            (lambda d: d["markers"].update(won="Terran Civilian"), "이름도 같아야"),
                            (lambda d: d["markers"].update(lost="Ursadon (Ice World Critter)"), "Ursadon .*혼자 돌아다녀"),
                            (lambda d: d["markers"].update(lost="Edmund Duke (Tank Mode)"), "끼어듭니다"),
                            (lambda d: d["markers"].update(lost="Zerg Broodling"), "저절로 죽"),
                            (lambda d: d["markers"].update(lost="Devouring One (Zergling)"), "땅에 숨으면"),
                            (lambda d: d["arenas"][0]["look"].update(floor="Grass"), "Grass 지형이 없습니다"),
                            (lambda d: d["arenas"][0]["look"].update(shape="star"), r"arenas\[1\].look.shape")):
            d = copy.deepcopy(self.d)
            edit(d)
            with self.subTest(why=why):
                self.refused(why, quality.looks(d) + quality.plan(d))

    def test_difficulty(self):
        """취향은 알려 주기만 하고, 이길 길이 아예 없거나 늘 지는 쪽이 생기는 것만 거절한다."""
        look = lambda *part: quality.balance(change(self.d, *part), self.units, 4)[0]
        self.d["cards"] = self.d["cards"][:3]
        self.noted("치고 쉽습니다", look({"cpu_size": .3, "aim": {"difficulty": "brutal"}}))
        self.refused("아무리 써도", look({"cpu_size": 4}))
        self.d["cards"][0] = {"left": {"Zerg Zergling": 24}, "right": {"Protoss Zealot": 2}}
        self.noted("1번 조합은 left", look())
        self.refused("늘 지는 쪽", look({"rules": {"swap": False}}))
        self.noted("1번 조합은 left", look({"rules": {"swap": False}, "bend": {"one_sided": "일방적으로 이기는 판도 넣어 줘"}}))

    def test_copy_of_example(self):
        self.d["goal"] = 90
        self.refused("글이 .*같습니다", quality.copied(self.d, recipe.examples()))

    def test_ground(self):
        def cut(d):                                     # 가운데를 바탕 지형으로 끊는다
            d["arenas"][0]["look"]["marks"] = [{"type": "Space", "at": [0, 0], "size": [2, 14], "shape": "box"}]

        def bare(d):
            for a in d["arenas"]:
                a["look"] = {"shape": "box", "floor": "Platform"}

        def bridge(d):                                  # 방과 경기장을 잇는다
            d["terrain"]["links"] = [[9, 24, 40, 24, 3]]

        def tilted(d):                                  # 왼쪽에만 땅이 더 붙는다
            d["terrain"]["shapes"] = [{"type": "Platform", "outline": "box", "box": [38, 54, 51, 74]}]

        def crowded(d):                                 # 대기실에 다 못 서는 부대
            d["cards"][0]["left"] = {"Zerg Ultralisk": 40}

        for edit, whys in ((cut, ["걸어갈 수 없습니다"]), (bare, ["빈 벌판"]), (bridge, ["걸어서 이어집니다"]), (tilted, ["먼저 닿는 땅"]), (crowded, ["다 못 섭니다"])):
            d = copy.deepcopy(self.d)
            edit(d)
            with self.subTest(edit=edit.__name__), tempfile.TemporaryDirectory() as tmp:
                bad = recipe.lay(os.path.join(tmp, "x.scx"), d)
                for why in whys:
                    self.refused(why, bad)


class Words(unittest.TestCase):
    """사용자가 할 법한 말이 코드를 안 고치고 설계만으로 된다. NOTES.md 의 '사용자가 이렇게 말하면' 표와 짝이다."""

    def sayings(self):
        d, _ = example(DOCK)
        three = [a | {"games": list(range(i, 22, 3))} for i, a in enumerate(d["arenas"][:3], 1)]
        box = [a | {"look": {"shape": "box", "floor": "Platform", "marks": [{"type": "없음", "at": [0, 0], "size": [3, 3]}]}} for a in d["arenas"]]
        chief = [c | {"leader": {"left": "Protoss Archon", "right": "Zerg Ultralisk"}} for c in
                 [{"left": {"Protoss Archon": 1, "Protoss Zealot": 5}, "right": {"Zerg Ultralisk": 1, "Zerg Zergling": 10}}]]
        return {
            "이긴 자리에는 깃발 세우고 진 자리는 비워 줘": {"markers": {"won": "Terran Flag Beacon", "lost": ""}},
            "조합이 랜덤으로 나오게, 좌우 바꾸기 없이": {"rules": {"order": "random", "swap": False}},
            "상대를 대회마다 섞고 빈자리는 컴퓨터로 채워 줘": {"rules": {"seeding": "shuffle", "fill": True}},
            "앞의 세 조합만 차례로 하고 뒤는 섞어서 끝없이": {"rules": {"order": 3, "after_last": "loop"}},
            "시간 제한 두고 끝나면 하나씩 죽게": LIMITED,
            "세 번 비기면 둘 다 탈락": {"draw_limit": 3},
            "대회 열 번만 하고 끝내 줘": {"max_cups": 10},
            "싸우기 전에 부대 지정할 시간 좀 줘": {"seconds": {"ready": 8}},
            "다 한 번씩 붙는 리그로": {"seats": 7, "rules": {"bracket": "league"}, "arenas": three, "board": [], "cpu_size": 1},
            "결승만 3판 2선승에 3점": {"rules": {"best_of": [1, 1, 3]}, "win_points": [1, 1, 3], "goal": 12},
            "상대 대장만 잡으면 이기게": {"rules": {"win": "leader", "order": "listed"}, "cards": chief},
            "가운데 오래 차지한 쪽이 이기게": {"rules": {"win": {"hold": 20, "size": [6, 4], "marker": "Zerg Beacon"}}},
            "시간 끝나면 많이 남은 쪽이 이기게": {"rules": {"overtime": "count"}, "seconds": {"fight": 60}},
            "연장전에는 경기장이 좁아지게": {"rules": {"overtime": "shrink"}, "seconds": {"fight": 60, "overtime": 1, "shrink": 8}},
            "우주 기지로 네모나게": {"map": {"paint": "rect"}, "arenas": box},
            "둘이서만 하는 결투로": {"seats": 2, "bend": {"fewer": "둘이서만 하는 결투로 만들어 줘"}, "arenas": d["arenas"][6:], "board": d["board"][6:], "rooms": d["rooms"][:2], "cpu_size": 1.2, "goal": 80, "solo_cups": 10,
                                    "aim": {"people": 2, "minutes": [6, 14]}},
            "체력 두 배에 풀업으로": {"units": {"stats": {"Protoss Zealot": {"hp": 200}, "Zerg Zergling": {"hp": 70, "damage": 7}}, "levels": {"attack": 3, "armor": 3}}},
            "아주 어렵게": {"cpu_size": [1.3, 1.4, 1.6], "aim": {"difficulty": "brutal"}},
            "저글링 피하는 마린만 계속": {"rules": {"order": "listed"}, "cards": [{"left": {"Terran Marine": 12, "Terran Medic": 2}, "right": {"Zerg Zergling": 24}}]},
            "딱 한 번만 하고 우승자가 승리": {"goal": None, "max_cups": 1, "solo_cups": 1, "solo_goal": 40, "win_points": [10, 10, 30], "aim": {"minutes": [1, 4]}},
            "리버랑 캐리어도 넣어 줘": {"cards": [{"left": {"Protoss Reaver": 2, "Protoss Zealot": 3}, "right": {"Zerg Hydralisk": 9}},
                                                 {"left": {"Protoss Carrier": 2}, "right": {"Terran Goliath": 7}}]},
            "자기 경기만 보이게": {"rules": {"watch": "own"}}}

    def test_design_alone_is_enough(self):
        base, _ = example(DOCK)
        for words, part in self.sayings().items():
            with self.subTest(words=words):
                d = change(base, part)
                saying(d)
                d["theme"]["names"] |= {"Protoss Reaver": "리버", "Protoss Carrier": "캐리어"}
                if not d["goal"]:
                    d["theme"] = change(d["theme"], {"objectives": "\x03대회 {max_cups}번", "briefing": ["한 번만 합니다."], "board": "점수"})
                    d["theme"]["messages"]["solo_fail"] = "\x06{solo_goal}점이 안 됐습니다"
                with tempfile.TemporaryDirectory() as tmp:
                    path = os.path.join(tmp, "d.json")
                    with open(path, "w", encoding="utf-8") as f:
                        json.dump(d, f)
                    d, units = recipe.load(path)
                self.assertEqual(recipe.refusals(quality.shape(d) + quality.cards(d, units) + quality.texts(d) + quality.looks(d) + quality.plan(d)), [])
                rules = bracket.Rules(d, units)
                hide = [("모두 숨기", min(2, rules.b.people))] if bracket.settles(d) else []
                for case, people in (("보통", 1), ("보통", rules.b.people), ("이탈", rules.b.people), ("동시 전멸", 2), *hide):
                    game = bracket.play(rules, case, people, 1)
                    self.assertLessEqual(game.present, set(game.result), f"{case} {people}명")
                    self.assertEqual(game.problems, [])


class Map(unittest.TestCase):
    """표시한 글 + 새 조합 + 얹은 로케이션·유닛·트리거를 한 맵에 모두 넣어 본다."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.dir.cleanup)
        cls.d, cls.units = example(DOCK)
        cls.d["theme"] = marked(cls.d["theme"])
        cls.d["cards"].insert(-1, NEW_CARD)
        cls.path = os.path.join(cls.dir.name, "all.scx")
        recipe.build(cls.path, cls.d, cls.units, extra=EXTRA, extra_triggers=EXTRA_TRIGGER, checked=True)
        cls.cli = scmap.Cli(cls.path)

    def test_every_visible_text_comes_from_theme(self):
        found = 0
        for row in self.cli.run("string", "list", self.path).splitlines():
            number, _, text = row.strip().partition(" ")
            if number.isdigit() and HANGUL.search(text) and text.strip() != "덤 자리":
                found += 1
                self.assertIn(MARK, text)
        self.assertGreater(found, 80)

    def test_saved_map_matches_design(self):
        """맵을 다시 읽어 견주는 검사가, 맵과 다른 설계를 알아챈다."""
        def look(d):
            script = engine.Script(self.d, self.units)
            script.text()
            return quality.readback(self.cli, d, self.units, recipe.tool_tables(d, self.units), script.out,
                                    recipe.unit_names(d, self.units))

        self.assertEqual(look(self.d), [])
        for edit, why in ((lambda d: d["cards"][0]["left"].update({"Zerg Zergling": 23}), "P1 가 받는 부대"),
                            (lambda d: d.update(cpu_size=[1, 1.1, 1.5]), "경기장 7 의 컴퓨터 부대"), (lambda d: d.update(goal=90), "goal"),
                            (lambda d: d.update(win_points=5), "win_points"), (lambda d: d["rooms"][0].update(box=[1, 2, 16, 14]), "room 1"),
                            (lambda d: d["markers"].update(won="Protoss Dark Archon"), "대진표에 서는"),
                            (lambda d: d["theme"]["names"].update({"Zerg Zergling": "링"}), "'링' 이 아닙니다"),
                            (lambda d: d["cards"][0].update(left={"Terran Ghost": 5}), "PTEx")):
            d = copy.deepcopy(self.d)
            d["theme"]["names"]["Terran Ghost"] = "고스트"
            edit(d)
            with self.subTest(why=why):
                self.assertTrue(any(why in x for x in look(d)), look(d))

    def test_names_show_in_game(self):
        """이름만 적고 기본값 사용을 켜 두거나, 끄면서 능력치나 무기 피해를 빠뜨린 맵을 알아챈다."""
        names = recipe.unit_names(self.d, self.units)
        raw = quality.sections(self.cli)[b"UNIx"]
        self.assertEqual(quality.named(self.cli, raw, names), [])
        ling, claw = 37, 35                              # 저글링과 그 무기
        for at, value, why in ((ling, 1, "Zerg Zergling: 기본값 사용이 켜져"), (0x5E, 0, "이름을 안 지었는데"),
                               (228 + ling * 4 + 1, 0, "Zerg Zergling: 능력치"), (228 * 16 + claw * 2, 0, "무기 35 의 피해가 0")):
            broken = bytearray(raw)
            broken[at] = value
            with self.subTest(why=why):
                self.assertTrue(any(why in x for x in quality.named(self.cli, bytes(broken), names)))

    def test_dead_slots_in_extra_triggers(self):
        """얹은 트리거가 게임이 무시하는 칸에 변수를 두면 알아챈다."""
        path = os.path.join(self.dir.name, "slots.scx")
        with self.assertRaisesRegex(RuntimeError, "P9~P12 로 유닛을"):
            recipe.build(path, self.d, self.units, checked=True, extra_triggers=(
                'Trigger("Player 8"){\nConditions:\n\tAlways();\n\nActions:\n\tCreate Unit("Player 12", "Protoss Scout", 1, "room 1");\n}'))
        with self.assertRaisesRegex(RuntimeError, "P9~P12"):
            recipe.build(path, self.d, self.units, checked=True, extra_triggers=(
                'Trigger("Player 8"){\nConditions:\n\tAlways();\n\nActions:\n\tSet Deaths("Player 12", "Protoss Scout", Set To, 1);\n}'))

    def test_no_wandering_unit_for_people(self):
        """얹은 트리거가 사람에게 크리터를 주어도 알아챈다."""
        path = os.path.join(self.dir.name, "critter.scx")
        with self.assertRaisesRegex(RuntimeError, "Ursadon.* 저 혼자"):
            recipe.build(path, self.d, self.units, checked=True, extra_triggers=(
                'Trigger("Player 1"){\nConditions:\n\tAlways();\n\nActions:\n'
                '\tCreate Unit("Player 1", "Ursadon (Ice World Critter)", 1, "room 1");\n}'))
        self.assertFalse(os.path.exists(path))

    def test_changed_abilities_are_saved(self):
        """체력, 피해, 공업·방업을 바꾼 설계가 저장본에 그대로 들어가고, 빼먹으면 알아챈다."""
        d = change(self.d, {"units": {"stats": {"Protoss Zealot": {"hp": 200, "damage": 12}, "Terran Goliath": {"damage": 20}}, "levels": {"attack": 2, "armor": 1}}})
        units = copy.deepcopy(self.units) | {"stats": d["units"]["stats"], "levels": d["units"]["levels"]}
        path = os.path.join(self.dir.name, "strong.scx")
        recipe.build(path, d, units, checked=True)                  # 다시 읽어 견주는 것까지 통과해야 한다
        raw = quality.sections(scmap.Cli(path))
        self.assertTrue(quality.named(scmap.Cli(path), raw[b"UNIx"], recipe.unit_names(d, units)))
        start = raw[b"PUPx"][61 * 12:]
        self.assertEqual((start[0], start[7], start[13]), (1, 2, 2))

    def test_freed_units_reach_the_map(self):
        """예전에 거절하던 유닛을 사람, 컴퓨터, 대진표 표시에 모두 넣은 맵. 저장본을 다시 읽어 그 유닛이 나오고 탄을 채우는지 본다."""
        d = change(self.d, {"markers": {"won": "Protoss Probe", "lost": "Terran SCV"}})
        d["cards"][:3] = [{"left": {"Protoss Carrier": 2, "Protoss Zealot": 2}, "right": {"Terran Goliath": 8}},
                          {"left": {"Protoss Reaver": 2, "Protoss Dragoon": 2}, "right": {"Zerg Hydralisk": 9}},
                          {"left": {"Zerg Scourge": 10, "Zerg Hydralisk": 3, "Zerg Overlord": 1}, "right": {"Jim Raynor (Vulture)": 2, "Protoss Scout": 2, "Protoss Observer": 1}}]
        d["theme"]["names"] |= {u: MARK + n for u, n in {"Protoss Carrier": "캐리어", "Protoss Reaver": "리버", "Zerg Scourge": "스커지", "Jim Raynor (Vulture)": "레이너",
                                                       "Protoss Observer": "옵저버", "Zerg Overlord": "오버로드"}.items()}
        units = kinds.gather(d)
        self.assertEqual(recipe.refusals(quality.cards(d, units) + quality.plan(d, units)), [])
        path = os.path.join(self.dir.name, "freed.scx")
        recipe.build(path, d, units, checked=True)                  # 다시 읽어 견주는 것까지 통과해야 한다
        rows = bracket.parse(scmap.Cli(path).trigger_text())
        for who, place in ((3, "room"), (8, "arena")):
            made = {a[1] for r in rows if who in r["owners"] for name, a in r["do"] if name == "Create Unit" and a[3].startswith(place)}
            self.assertLessEqual({"Protoss Carrier", "Protoss Reaver", "Zerg Scourge", "Jim Raynor (Vulture)"}, made)
        text = scmap.Cli(path).trigger_text()
        for who, unit, n in (("Current Player", "Protoss Carrier", 8), ("Player 8", "Protoss Reaver", 10)):
            self.assertGreater(len(re.findall(rf'Modify Unit Hanger Count\("{who}", "{unit}", {n}, 0,', text)), 1)
        for case, people in (("보통", 7), ("보통", 1)):
            game = bracket.play(bracket.Rules(d, units), case, people, 1)
            self.assertLessEqual(game.present, set(game.result))

    def test_eight_people_map(self):
        """컴퓨터 없는 8인판이 만들어지고, 여덟 자리가 모두 사람이다. 웹과 리스토어가 열려 있다."""
        d, units = example(PEOPLE)
        path = os.path.join(self.dir.name, "eight.scx")
        recipe.build(path, d, units, checked=True)
        cli = scmap.Cli(path)
        raw = quality.sections(cli)
        self.assertEqual(raw[b"OWNR"][:8], bytes([6] * 8))
        self.assertTrue(all(raw[b"PTEx"][n] for n in (24, 25, 30)))
        self.assertNotIn('"Player 9', cli.trigger_text())
        self.assertEqual(cli.run("unit", "list", path).count("Start Location"), 8)

    def test_only_needed_ground_is_lit(self):
        """맵 전체를 밝히지 않는다. 경기장에는 시야 유닛이 있고 대기실에는 없다. 지우는 네모 안에 두지 않는다."""
        spots = layout.lookouts(self.d)
        within = lambda box: [s for s in spots if box[0] <= s[0] <= box[2] and box[1] <= s[1] <= box[3]]
        for name, box in layout.boxes(self.d).items():
            if re.fullmatch(r"arena \d+", name):
                self.assertTrue(within(box))
            elif name.startswith(("room", "mark")):
                self.assertFalse(within(box), name)
        self.assertEqual(set(quality.sections(self.cli)[b"MASK"]), {0xFF})
        self.assertLess(len(layout.lookouts(change(self.d, {"rules": {"watch": "own"}}))), len(spots))

    def test_roundtrip(self):
        self.assertTrue(self.cli.roundtrip())

    def test_triggers_survive(self):
        text = self.cli.trigger_text()
        self.assertIn("Protoss Scout", text)
        self.assertEqual(text.count("Trigger("), engine.Script(self.d, self.units).text(EXTRA_TRIGGER).count("Trigger("))

    def test_only_used_tools_are_open(self):
        chk = os.path.join(self.dir.name, "all.chk")
        self.cli.run("chk", self.path, chk)
        with open(chk, "rb") as f:
            raw = f.read()
        tech, make = (raw[raw.index(k) + 8:] for k in (b"PTEx", b"PUNI"))
        used = {n for u in recipe.seen_units(self.d) for n in self.units["fighters"][u]["tech"]}
        for p in range(12):
            for table in (0, 44 * 12):                  # 쓸 수 있는지, 연구가 끝났는지
                self.assertEqual({n for n in range(44) if tech[table + 44 * p + n]}, used)
        self.assertFalse(any(make[:228 * 13]))


if __name__ == "__main__":
    unittest.main()
