#!/usr/bin/env python3
"""골격 검사. 원본 맵 없이 돈다: python3 test_recipe.py [클래스 이름]

SPLASH_CLI 와 SC_INSTALL 이 있어야 한다. Flow 는 트리거 모의, Refuse 는 망친 설계 거절, Map 은 실제로 만든 맵을 본다.
"""
import copy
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
FOUR, EIGHT = "dock-four.json", "lagoon-eight.json"
NEW_CARD = {"left": {"Zerg Hydralisk": 8}, "right": {"Protoss Zealot": 5, "Protoss Dragoon": 1}}
# 얹어 보는 예: 새 대회가 시작될 때 빈 땅에 구경거리를 놓는다 (NOTES.md 의 예 2)
EXTRA = {"locations": [{"name": "덤 자리", "box": [78, 2, 82, 5]}], "units": [{"unit": "Protoss Scout", "x": 80, "y": 60}]}
EXTRA_TRIGGER = f'''Trigger("Player 8"){{
Conditions:
	{engine.var("main", engine.CUP)};

Actions:
	Create Unit("Player 12", "Protoss Scout", 1, "덤 자리");
	Preserve Trigger();
}}'''


def example(name: str) -> tuple[dict, dict]:
    return recipe.load(os.path.join(recipe.HERE, "examples", name))


def marked(v):
    """보이는 글의 모든 줄 앞에 표시를 붙인다."""
    if isinstance(v, str):
        return "\n".join(MARK + line for line in v.split("\n"))
    return [marked(x) for x in v] if isinstance(v, list) else {k: marked(x) for k, x in v.items()}


class Flow(unittest.TestCase):
    """대진이 멈추지 않고, 원본의 규칙대로 돈다."""

    @classmethod
    def setUpClass(cls):
        cls.designs = {f: example(f) for f in (FOUR, EIGHT)}
        cls.rules = {f: bracket.Rules(*x) for f, x in cls.designs.items()}

    def finish(self, rules, case, people, g=0, **kw):
        game = bracket.play(rules, case, people, g, **kw)
        self.assertLessEqual(game.present, set(game.result), f"{case} {people}명이 끝나지 않았다")
        self.assertEqual(game.problems, [])
        return game

    def test_every_headcount_ends(self):
        for name, cases in ((FOUR, ("보통", "이탈", "혼자 남음", "동시 전멸")), (EIGHT, ("보통", "이탈"))):
            for case in cases:
                for people in range(1, self.rules[name].b.people + 1):
                    with self.subTest(name=name, case=case, people=people):
                        self.finish(self.rules[name], case, people)

    def test_solo_can_win_and_lose(self):
        for name in (FOUR, EIGHT):
            for cpu, want in ((.05, "Victory"), (40, "Defeat")):
                game = bracket.Game(self.rules[name], [2], cpu=[cpu] * 3).run()
                self.assertEqual(game.result, {2: want})

    def test_score_is_only_wins(self):
        """이긴 경기마다 같은 점수, 부전승은 0점, 목표를 채우면 바로 끝난다."""
        design = self.designs[EIGHT][0]
        game = self.finish(self.rules[EIGHT], "보통", 3, 2)
        wins = sum(bool(re.search(r"\+\d", text)) for _, _, text in game.said)
        self.assertEqual(sum(game.score.values()), wins * design["win_points"])
        self.assertGreater(sum("그냥 올라갑니다" in t for _, _, t in game.said), 0)
        self.assertEqual(max(game.score.values()), design["goal"])

    def test_sides_swap_and_last_repeats(self):
        design, units = self.designs[EIGHT]
        script = engine.Script(design, units)
        self.assertEqual(script.sets[1][0], script.sets[0][0][::-1])
        self.assertEqual(len(script.sets), 2 * len(design["cards"]) - 1)            # 마지막은 같은 부대끼리라 한 번
        game = bracket.Game(self.rules[EIGHT], [1, 2], fight="hide").run()
        self.assertEqual(game.host("set"), min(design["max_cups"], len(script.sets)))

    def test_more_cards(self):
        design, units = copy.deepcopy(self.designs[FOUR])
        design["cards"].insert(-1, NEW_CARD)
        self.assertEqual(quality.cards(design, units), [])
        self.finish(bracket.Rules(design, units), "보통", 4)

    def test_extra_trigger_keeps_flow(self):
        text = EXTRA_TRIGGER.replace("Create Unit", "Set Deaths").replace(
            '"Player 12", "Protoss Scout", 1, "덤 자리"', '"Player 8", "Protoss Scout", Add, 1')
        more = bracket.Rules(*self.designs[FOUR], text)
        for people in (1, 3):
            a, b = (bracket.play(r, "보통", people, 1) for r in (self.rules[FOUR], more))
            self.assertEqual((a.time, a.result, a.score), (b.time, b.result, b.score))
            self.assertEqual(b.deaths[8, "Protoss Scout"], b.host("cup"))

    def test_variables_do_not_clash(self):
        slots = list(engine.HOST_VARS.values())
        self.assertEqual(len(slots), len(set(slots)))
        names = engine.MAIN_VARS + engine.MAN_VARS + tuple(f"{v}{n}" for n in range(1, 8) for v in engine.NODE_VARS)
        self.assertEqual(set(engine.HOST_VARS), set(names))
        self.assertEqual(len(engine.MINE_VARS), len(set(engine.MINE_VARS.values())))
        # 정말 죽어서 값이 오를 수 있는 유닛은 변수로 쓰지 않는다: 나오는 유닛, 변한 유닛, 표시 유닛, 유닛이 만들어 내는 것
        for design, units in self.designs.values():
            alive = set(units["fighters"]) | {b for f in units["fighters"].values() for b in f.get("becomes", [])}
            alive |= set(design["markers"].values()) | {"Dark Swarm", "Disruption Web", "Spider Mine", "Scanner Sweep", "Zerg Broodling",
                                                        "Start Location", "Map Revealer", "Lurker Egg", "Protoss Dark Archon"}
            self.assertFalse(alive & (set(engine.VAR_UNITS) | set(engine.MINE_VARS.values())))

    def test_variables_live_where_the_game_keeps_them(self):
        """죽음 수는 P1~P8 칸에만, 사람 칸은 그 사람의 트리거만 고친다. 남의 stage 는 아직 있는지와 함께 본다."""
        for name in (FOUR, EIGHT):
            for row in self.rules[name].rows:
                for call, a in row["do"]:
                    if call == "Set Deaths":
                        self.assertTrue(a[0] == "Player 8" or a[0] == engine.ME and 8 not in row["owners"], row)
                seen = {(a[0], a[1]) for call, a in row["when"] if call == "Deaths" and a[2:] != ["Exactly", "0"]}
                for who, unit in seen:
                    if unit == engine.MINE_VARS["stage"] and who not in (engine.ME, "Player 8"):
                        self.assertIn(engine.HOST_VARS[f"beat{who.split()[1]}"], seen)

    def test_old_slots_stop_the_flow(self):
        """모의가 게임처럼 P9~P12 에 적은 것을 버린다. 변수를 거기로 옮기면 멈춘다."""
        design, units = self.designs[FOUR]
        moved = {k: ("Player 9" if k.startswith("st") else who, unit) for k, (who, unit) in engine.HOST_VARS.items()}
        with unittest.mock.patch.object(engine, "HOST_VARS", moved):
            rules = bracket.Rules(design, units)
            game = bracket.Game(rules, [1, 2]).run(1500)
        self.assertFalse(game.result)
        self.assertFalse(any(who > 8 for who, _ in game.deaths))

    def test_nothing_without_a_design(self):
        self.assertEqual(recipe.main(["out.scx"]), 2)


class Refuse(unittest.TestCase):
    """일부러 망친 설계는 까닭과 함께 거절된다."""

    def setUp(self):
        self.d, self.units = example(FOUR)

    def refused(self, why, look):
        self.assertTrue(any(re.search(why, x) for x in look), look)

    def test_examples_pass(self):
        for name in (FOUR, EIGHT):
            d, units = example(name)
            self.assertEqual(quality.shape(d) + quality.cards(d, units) + quality.texts(d) + quality.looks(d) + quality.plan(d), [])
            self.assertEqual(quality.copied(d, recipe.examples()), [])

    def test_shape(self):
        for change, why in (({"seats": 6}, "4 나 8"), ({"rooms": self.d["rooms"][:3]}, "rooms 는 4개"), ({"champion_bonus": 5}, "규칙에 없는"),
                            ({"goal": 105}, "나누어"), ({"cpu_size": [2, 1]}, "작아지면"), ({"choices": []}, "고민"),
                            ({"seconds": self.d["seconds"] | {"fight": 900}}, "seconds.fight")):
            self.refused(why, quality.shape(self.d | change))
        del self.d["terrain"]
        self.refused("terrain", quality.shape(self.d))

    def test_unknown_and_missing_cells(self):
        """유닛 능력치를 조합마다 다르게 적는 것을 포함해, 말없이 무시되는 칸이 없다."""
        for change, why in ((lambda d: d["cards"][1].update(hp={"Terran Marine": 80}), r"cards\[2\].hp: .*종류마다 하나뿐"),
                            (lambda d: d.update(units={"fighters": {"Terran Marine": {"damage": 9}}}), "Terran Marine.damage: .*종류마다 하나뿐"),
                            (lambda d: d["arenas"][2]["look"]["marks"][0].pop("size"), r"arenas\[3\].look.marks\[1\].size"),
                            (lambda d: d["rooms"][0].update(floot="Dirt"), r"rooms\[1\].floot: 모르는"),
                            (lambda d: d["terrain"].pop("pad"), "terrain.pad")):
            d = copy.deepcopy(self.d)
            change(d)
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
        self.d["arenas"][0]["look"] = {"shape": "box", "floor": "Platform"}
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "x.scx")
            with self.assertRaises(recipe.Refused) as got:
                recipe.build(out, self.d, self.units, keep_refused=True)
            self.assertEqual(set(got.exception.groups), {recipe.CARDS, recipe.TEXTS, recipe.GROUND})
            self.assertEqual(os.listdir(tmp), ["x-거절됨.scx"])

    def test_cards(self):
        for left, right, why in (({"Protoss Reaver": 2}, {"Zerg Hydralisk": 8}, "스캐럽"), ({"Terran SCV": 8}, {"Zerg Zergling": 8}, "일꾼"),
                                 ({"Terran Medic": 3}, {"Zerg Zergling": 3}, "잡을 수 있는"), ({"Terran Marine": 25}, {"Zerg Hydralisk": 9}, "24마리"),
                                 ({"Protoss Dark Templar": 2}, {"Terran Marine": 8}, "볼 유닛"), ({"Zerg Mutalisk": 5}, {"Protoss Zealot": 5}, "공중 유닛을 때릴"),
                                 ({"Zerg Lurker": 3}, {"Terran Marine": 8, "Protoss Observer": 1}, "컴퓨터가 쓸 수 있는")):
            self.d["cards"][0] = {"left": left, "right": right}
            with self.subTest(why=why):
                self.refused(why, quality.cards(self.d, self.units))

    def test_texts(self):
        m = self.d["theme"]["messages"]
        for text, why in (("", "빈 글"), ("{color}이(가) 우승", "조사"), ("{nobody} 우승", "채워 넣을 수 없는"), ("가" * 50, "45자")):
            m["champion_other"] = text
            self.refused(why, quality.texts(self.d))
        del m["champion_other"]
        self.refused("champion_other", quality.texts(self.d))

    def test_colors(self):
        said = self.d["theme"]["messages"]
        for change, why in ((lambda t: t.update(objectives=re.sub(r"[\x02-\x07]", "", t["objectives"])), "objectives: 노랑"),
                            (lambda t: t["messages"].update(win="이겼습니다"), "messages.win: 초록"),
                            (lambda t: t["messages"].update(lose="\x07졌습니다"), "messages.lose: 빨강"),
                            (lambda t: t["messages"].update(go="\x11시작"), "messages.go: 색 코드는"),
                            (lambda t: t.update(messages={k: "\x02" + re.sub(r"[\x02-\x07]", "", v) for k, v in said.items()}), "강조한 글이 0개")):
            d = copy.deepcopy(self.d)
            change(d["theme"])
            with self.subTest(why=why):
                self.refused(why, quality.texts(d))

    def test_plan(self):
        for change, why in ((lambda d: d["arenas"][1].update(box=[28, 20, 66, 48]), "겹칩니다"),
                            (lambda d: d["arenas"][0].update(box=[-4, 2, 34, 30]), "맵 밖"),
                            (lambda d: d["arenas"][0].update(box=[28, 2, 46, 14]), "작습니다"),
                            (lambda d: d["board"][0].update(left=[25, 8]), "바로 옆"),
                            (lambda d: d["markers"].update(won="Jim Raynor (Marine)"), "끼어듭니다"),
                            (lambda d: d["markers"].update(won="Protoss Zealot"), "조합에도"),
                            (lambda d: d["markers"].update(lost="Ursadon (Ice World Critter)"), "Ursadon .*혼자 돌아다녀"),
                            (lambda d: d["markers"].update(lost="Edmund Duke (Tank Mode)"), "끼어듭니다"),
                            (lambda d: d["markers"].update(lost="Zerg Broodling"), "저절로 죽"),
                            (lambda d: d["markers"].update(lost="Devouring One (Zergling)"), "땅에 숨어"),
                            (lambda d: d["arenas"][0]["look"].update(floor="Grass"), "Grass 지형이 없습니다"),
                            (lambda d: d["arenas"][0]["look"].update(shape="star"), r"arenas\[1\].look.shape")):
            d = copy.deepcopy(self.d)
            change(d)
            with self.subTest(why=why):
                self.refused(why, quality.looks(d) + quality.plan(d))

    def test_difficulty(self):
        for change, why in (({"cpu_size": [.2, .2], "goal": 60}, "어택땅만 해도"), ({"cpu_size": [3, 3]}, "손을 써도")):
            self.refused(why, quality.balance(self.d | change, self.units, 4)[0])
        self.d["cards"][0] = {"left": {"Zerg Zergling": 24}, "right": {"Protoss Zealot": 2}}
        self.refused("1번 조합은 left", quality.balance(self.d, self.units, 4)[0])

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

        for change, whys in ((cut, ["걸어갈 수 없습니다"]), (bare, ["한 가지입니다", "장애물 없는 네모"]), (bridge, ["걸어서 이어집니다"]), (tilted, ["먼저 닿는 땅"])):
            d = copy.deepcopy(self.d)
            change(d)
            with self.subTest(change=change.__name__), tempfile.TemporaryDirectory() as tmp:
                bad = recipe.lay(os.path.join(tmp, "x.scx"), d)
                for why in whys:
                    self.refused(why, bad)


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
        for change, why in ((lambda d: d["cards"][0]["left"].update({"Zerg Zergling": 23}), "P1 가 받는 부대"),
                            (lambda d: d.update(cpu_size=[1, 1.5]), "경기 3 의 컴퓨터 부대"), (lambda d: d.update(goal=90), "goal"),
                            (lambda d: d.update(win_points=5), "win_points"), (lambda d: d["rooms"][0].update(box=[1, 2, 16, 14]), "room 1"),
                            (lambda d: d["markers"].update(won="Protoss Dark Archon"), "대진표에 서는"),
                            (lambda d: d["theme"]["names"].update({"Zerg Zergling": "링"}), "'링' 이 아닙니다"),
                            (lambda d: d["cards"][0].update(left={"Terran Ghost": 5}), "PTEx")):
            d = copy.deepcopy(self.d)
            d["theme"]["names"]["Terran Ghost"] = "고스트"
            change(d)
            with self.subTest(why=why):
                self.assertTrue(any(why in x for x in look(d)), look(d))

    def test_names_show_in_game(self):
        """이름만 적고 기본값 사용을 켜 두거나, 끄면서 능력치나 무기 피해를 빠뜨린 맵을 알아챈다."""
        names = recipe.unit_names(self.d, self.units)
        raw = quality.sections(self.cli)[b"UNIx"]
        self.assertEqual(quality.named(self.cli, raw, names), [])
        ling, claw = 37, 35                              # 저글링과 그 무기
        for at, value, why in ((ling, 1, "Zerg Zergling: 기본값 사용이 켜져"), (0x5E, 0, "이름을 안 지었는데"),
                               (228 + ling * 4 + 1, 0, "Zerg Zergling: 능력치"), (228 * 16 + claw * 2, 0, "Zerg Zergling: 무기 35 의 피해가 0")):
            broken = bytearray(raw)
            broken[at] = value
            with self.subTest(why=why):
                self.assertTrue(any(why in x for x in quality.named(self.cli, bytes(broken), names)))

    def test_dead_slots_in_extra_triggers(self):
        """얹은 트리거가 게임이 무시하는 칸에 변수를 두면 알아챈다."""
        path = os.path.join(self.dir.name, "slots.scx")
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
