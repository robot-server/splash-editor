#!/usr/bin/env python3
"""골격 검사. 원본 맵 없이 돈다: python3 test_recipe.py [클래스 이름]

SPLASH_CLI 와 SC_INSTALL 이 있어야 한다. Flow 는 트리거 모의, Refuse 는 망친 설계 거절, Words 는 사용자가 할 법한 말, Map 은 실제로 만든 맵을 본다.
"""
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
import layout
import quality
from layout import scmap

MARK = "※"
HANGUL = re.compile("[가-힣]")
FOUR, EIGHT, LADDER, LEAGUE = "dock-four.json", "lagoon-eight.json", "ring-five.json", "oasis-league.json"
NEW_CARD = {"left": {"Zerg Hydralisk": 8}, "right": {"Protoss Zealot": 5, "Protoss Dragoon": 1}}
# 얹어 보는 예: 새 대회가 시작될 때 빈 땅에 구경거리를 놓는다 (NOTES.md 의 예 2)
EXTRA = {"locations": [{"name": "덤 자리", "box": [78, 2, 82, 5]}], "units": [{"unit": "Protoss Scout", "x": 80, "y": 60}]}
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


class Flow(unittest.TestCase):
    """대진이 멈추지 않고, 설계가 고른 규칙대로 돈다."""

    @classmethod
    def setUpClass(cls):
        cls.designs = {f: example(f) for f in (FOUR, EIGHT, LADDER, LEAGUE)}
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
        b = lambda kind, seats: layout.Bracket({"seats": seats, "arenas": [{}] * layout.MOST_GAMES, "rules": {"bracket": kind, "seeding": "fixed"}})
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

    def test_points_and_sets_per_round(self):
        d, units = self.designs[FOUR]
        d = change(d, {"rules": {"best_of": [1, 3]}, "win_points": [1, 3], "goal": 9})
        d["theme"]["messages"] |= {"set_win": "한 판 이김", "set_lose": "한 판 짐"}
        game = self.finish(bracket.Rules(d, units), "보통", 4)
        self.assertGreater(sum("한 판 이김" in t for *_, t in game.said), 0)
        finals = sum("결승까지 이겼습니다" in t for *_, t in game.said)
        semis = sum("4강 통과" in t for *_, t in game.said)
        self.assertEqual(sum(game.score.values()), 3 * finals + semis)

    def test_order_of_cards(self):
        """좌우 바꾸기, 랜덤, 앞의 몇 개만 차례로, 되풀이."""
        d, units = self.designs[EIGHT]
        script = engine.Script(d, units)
        self.assertEqual(script.sets[1][0], script.sets[0][0][::-1])
        self.assertEqual(len(script.sets), 2 * len(d["cards"]) - 1)                 # 마지막은 같은 부대끼리라 한 번
        game = bracket.Game(self.rules[EIGHT], [1, 2], fight="hide").run()
        self.assertEqual(game.host("set"), min(d["max_cups"], len(script.sets)))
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
        design, units = copy.deepcopy(self.designs[FOUR])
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
            slots = list(rules.vars.values())
            self.assertEqual(len(slots), len(set(slots)))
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
            game = bracket.Game(bracket.Rules(*self.designs[FOUR]), [1, 2]).run(1500)
        self.assertFalse(game.result)
        self.assertFalse(any(who > 8 for who, _ in game.deaths))

    def test_nothing_without_a_design(self):
        self.assertEqual(recipe.main(["out.scx"]), 2)


class Refuse(unittest.TestCase):
    """일부러 망친 설계는 까닭과 함께 거절된다."""

    def setUp(self):
        self.d, self.units = example(FOUR)

    def refused(self, why, look):
        self.assertTrue(any(re.search(why, x) for x in recipe.refusals(look)), look)

    def noted(self, why, look):
        """거절하지는 않고 알려 주기만 한다."""
        self.assertTrue(any(re.search(why, x) for x in look if x.startswith(quality.NOTE)), look)

    def test_examples_pass(self):
        for name in (FOUR, EIGHT, LADDER, LEAGUE):
            d, units = example(name)
            self.assertEqual(recipe.refusals(quality.shape(d) + quality.cards(d, units) + quality.texts(d) + quality.looks(d) + quality.plan(d)), [])
            self.assertEqual(quality.copied(d, recipe.examples()), [])

    def test_shape(self):
        for part, why in (({"seats": 9}, "2~8"), ({"rooms": self.d["rooms"][:3]}, "rooms 는 사람 수만큼 4개"), ({"champion_bonus": 5}, "없는 규칙"),
                          ({"cpu_size": [2, 1, 1]}, "단계 수만큼 2개"), ({"choices": []}, "고민"), ({"goal": None}, "solo_goal"),
                          ({"seconds": {"fight": 900}}, "seconds.fight"), ({"solo_goal": 900}, "못 채웁니다"), ({"aim": {"difficulty": "보통"}}, "aim 은"),
                          ({"rules": {"seeding": "rank"}}, "rules.seeding.*shuffle"), ({"rules": {"win": {"hold": 1}}}, "rules.win"),
                          ({"rules": {"overtime": "shrink"}}, "seconds.shrink"), ({"rules": {"watch": "all"}}, "bend.watch_all"),
                          ({"rules": {"bracket": "league"}}, "이 대진은 6경기"), ({"rules": {"bracket": [[1, 2], [3, 4], ["W1", "W3"]]}}, "'W3' 는 안 됩니다"),
                          ({"rules": {"bracket": [[1, 2], [3, 4], ["W1", "W1"]]}}, "두 번 썼습니다"), ({"rules": {"bracket": [[1, 2], ["W1", 3]]}}, "4번 자리가")):
            with self.subTest(why=why):
                self.refused(why, quality.shape(change(self.d, part)))
        del self.d["terrain"]
        self.refused("terrain", quality.shape(self.d))

    def test_missing_rules_say_what_to_choose(self):
        """규칙을 안 적으면 조용히 기본값을 넣지 않고 무엇을 고를지 알려 준다."""
        for k in quality.RULES:
            d = copy.deepcopy(self.d)
            del d["rules"][k]
            self.refused(re.escape(quality.RULES[k]), quality.shape(d))
        del self.d["rules"]
        self.assertEqual(len(quality.shape(self.d)), 1 + len(quality.RULES))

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
        for left, right, why in (({"Protoss Reaver": 2}, {"Zerg Hydralisk": 8}, "스캐럽"), ({"Terran SCV": 8}, {"Zerg Zergling": 8}, "일꾼"),
                                 ({"Terran Medic": 3}, {"Zerg Zergling": 3}, "잡을 수 있는"),
                                 ({"Protoss Dark Templar": 2}, {"Terran Marine": 8}, "볼 유닛"), ({"Zerg Mutalisk": 5}, {"Protoss Zealot": 5}, "공중 유닛을 때릴"),
                                 ({"Zerg Lurker": 3}, {"Terran Marine": 8, "Protoss Observer": 1}, "컴퓨터가 쓸 수 있는")):
            self.d["cards"][0] = {"left": left, "right": right}
            with self.subTest(why=why):
                self.refused(why, quality.cards(self.d, self.units))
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

    def test_plan(self):
        for edit, why in ((lambda d: d["arenas"][1].update(box=[30, 20, 62, 48]), "겹칩니다"),
                            (lambda d: d["arenas"][0].update(box=[-4, 2, 34, 30]), "맵 밖"),
                            (lambda d: d["arenas"][0].update(box=[30, 2, 41, 11]), "작습니다"),
                            (lambda d: d["board"][0].update(left=[25, 8]), "바로 옆"),
                            (lambda d: d["markers"].update(won="Jim Raynor (Marine)"), "끼어듭니다"),
                            (lambda d: d["markers"].update(won="Protoss Zealot"), "조합에도"),
                            (lambda d: d["markers"].update(won="Terran Barracks"), "못 쓰는 버튼"),
                            (lambda d: d["markers"].update(won="Terran Civilian"), "이름도 같아야"),
                            (lambda d: d["markers"].update(lost="Ursadon (Ice World Critter)"), "Ursadon .*혼자 돌아다녀"),
                            (lambda d: d["markers"].update(lost="Edmund Duke (Tank Mode)"), "끼어듭니다"),
                            (lambda d: d["markers"].update(lost="Zerg Broodling"), "저절로 죽"),
                            (lambda d: d["markers"].update(lost="Devouring One (Zergling)"), "땅에 숨어"),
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
            d["terrain"]["shapes"] = [{"type": "Platform", "outline": "box", "box": [72, 22, 90, 42]}]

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

    MORE = {"set_win": "\x07한 판 땄습니다", "set_lose": "\x06한 판 내줬습니다", "hold_mine": "\x07반 채웠습니다", "hold_foe": "\x06상대가 반 채웠습니다",
            "lose_next": "\x06졌습니다"}

    def sayings(self):
        d, _ = example(FOUR)
        two = [a | {"games": [i, i + 2, i + 4]} for i, a in enumerate(d["arenas"][:2], 1)]
        box = [a | {"look": {"shape": "box", "floor": "Platform", "marks": [{"type": "없음", "at": [0, 0], "size": [3, 3]}]}} for a in d["arenas"]]
        chief = [c | {"leader": {"left": "Protoss Archon", "right": "Zerg Ultralisk"}} for c in
                 [{"left": {"Protoss Archon": 1, "Protoss Zealot": 5}, "right": {"Zerg Ultralisk": 1, "Zerg Zergling": 10}}]]
        return {
            "이긴 자리에는 깃발 세우고 진 자리는 비워 줘": {"markers": {"won": "Terran Flag Beacon", "lost": ""}},
            "조합이 랜덤으로 나오게, 좌우 바꾸기 없이": {"rules": {"order": "random", "swap": False}},
            "매번 같은 상대랑 붙게, 빈자리는 부전승으로": {"rules": {"seeding": "fixed", "fill": False}},
            "다 한 번씩 붙는 리그로": {"rules": {"bracket": "league"}, "arenas": two, "board": [], "cpu_size": 1},
            "결승만 3판 2선승에 3점": {"rules": {"best_of": [1, 3]}, "win_points": [1, 3], "goal": 12},
            "상대 대장만 잡으면 이기게": {"rules": {"win": "leader", "order": "listed"}, "cards": chief},
            "가운데 오래 차지한 쪽이 이기게": {"rules": {"win": {"hold": 20, "size": [6, 4], "marker": "Zerg Beacon"}}},
            "시간 끝나면 많이 남은 쪽이 이기게": {"rules": {"overtime": "count"}},
            "연장전에는 경기장이 좁아지게": {"rules": {"overtime": "shrink"}, "seconds": {"shrink": 8}},
            "우주 기지로 네모나게": {"map": {"paint": "rect"}, "arenas": box},
            "둘이서만 하는 결투로": {"seats": 2, "arenas": d["arenas"][2:], "board": d["board"][2:], "rooms": d["rooms"][:2], "cpu_size": 1.2, "goal": 80,
                                    "aim": {"people": 2, "minutes": [6, 14]}},
            "체력 두 배에 풀업으로": {"units": {"stats": {"Protoss Zealot": {"hp": 200}, "Zerg Zergling": {"hp": 70, "damage": 7}}, "levels": {"attack": 3, "armor": 3}}},
            "아주 어렵게": {"cpu_size": [1.3, 1.6], "aim": {"difficulty": "brutal"}},
            "저글링 피하는 마린만 계속": {"rules": {"order": "listed"}, "cards": [{"left": {"Terran Marine": 12, "Terran Medic": 2}, "right": {"Zerg Zergling": 24}}]},
            "딱 한 번만 하고 우승자가 승리": {"goal": None, "max_cups": 1, "solo_cups": 1, "solo_goal": 40, "win_points": [10, 30], "aim": {"minutes": [1, 4]}},
            "자기 경기만 보이게": {"rules": {"watch": "own"}}}

    def test_design_alone_is_enough(self):
        base, _ = example(FOUR)
        for words, part in self.sayings().items():
            with self.subTest(words=words):
                d = change(base, part)
                d["theme"]["messages"] |= self.MORE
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
                for case, people in (("보통", 1), ("보통", rules.b.people), ("이탈", rules.b.people), ("모두 숨기", min(2, rules.b.people))):
                    game = bracket.play(rules, case, people, 1)
                    self.assertLessEqual(game.present, set(game.result), f"{case} {people}명")
                    self.assertEqual(game.problems, [])


class Map(unittest.TestCase):
    """표시한 글 + 새 조합 + 얹은 로케이션·유닛·트리거를 한 맵에 모두 넣어 본다."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.dir.cleanup)
        cls.d, cls.units = example(FOUR)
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
                            (lambda d: d.update(cpu_size=[1, 1.5]), "경기장 3 의 컴퓨터 부대"), (lambda d: d.update(goal=90), "goal"),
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
