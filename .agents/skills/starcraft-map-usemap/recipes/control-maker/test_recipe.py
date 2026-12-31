#!/usr/bin/env python3
"""배운 맵 없이 도는 검사: python3 test_recipe.py [이름 일부 ...]   (SPLASH_CLI, SC_INSTALL 필요)

규칙은 트리거 글을 그대로 돌려 보고, 일부러 망친 설계가 거절되는지 본다. 맵을 만드는 검사는 마지막 둘뿐이다.
"""
import copy
import functools
import os
import re
import sys
import tempfile
import unittest

import recipe
import fight
import ground
import play
import quality
import rules
from rules import CIV, HOST, KEEPER

DESIGNS = ("swamp-pass.json", "orbit-dock.json")


@functools.lru_cache(maxsize=None)
def original(name: str):
    return recipe.load(os.path.join(recipe.HERE, "examples", name))


def load(name: str = DESIGNS[0]):
    return copy.deepcopy(original(name))


def at_make(people=(1, 2), name: str = DESIGNS[0]) -> play.Game:
    """첫 사람이 막 만들기 시작한 판."""
    game = play.Game(*load(name), people)
    while game.state() != rules.MAKE:
        game.step()
    return game


def settle(game: play.Game, n: int = 3) -> None:
    for _ in range(n):
        game.step()


class Workshop(unittest.TestCase):
    """공방과 비콘."""

    def test_only_maker_gets_the_shop(self):
        game = at_make()
        self.assertTrue(all(u[0] == "Player 1" for u in game.units if u[1] in game.solid))
        self.assertTrue(game.pick("Player 1", CIV, "console") and game.pick("Player 2", CIV, "seats"))
        self.assertEqual((game.ore["Player 1"], game.ore["Player 2"]), (rules.FOLK, 0))

    def test_units_come_to_the_yard_and_become_samples(self):
        game = at_make()
        game.send("Player 1", "Terran Marine", "shop")
        settle(game, 1)
        self.assertEqual(len(game.pick("Player 1", "Terran Marine", "yard")), 1)
        game.units = [u for u in game.units if u[1] != "Terran Marine"]
        game.send("Player 1", "Terran Marine", "pad mine", 3)
        game.send("Player 1", "Zerg Zergling", "pad foe", 5)
        settle(game, 6)
        self.assertEqual((game.var("mine"), game.var("foes")), (3, 5))
        self.assertEqual((len(game.pick(KEEPER, "Men", "pen mine")), len(game.pick(KEEPER, "Men", "pen foe"))), (3, 5))

    def test_cap_and_unusable_foes(self):
        game = at_make()
        cap = game.design["rules"]["cap"]
        game.send("Player 1", "Terran Marine", "pad mine", cap + 4)
        game.send("Player 1", "Terran Medic", "pad foe")
        settle(game, cap + 3)
        self.assertEqual((game.var("mine"), game.var("foes")), (cap, 0))
        self.assertEqual(len(game.pick("Player 1", "Men", "yard")), 5)

    def test_beacons(self):
        game = at_make()
        game.send("Player 1", "Terran Marine", "pad mine", 2)
        settle(game)
        game.civilian("Player 1", "button start")                    # 적이 없으면 시작하지 않는다
        settle(game, 1)
        self.assertEqual(game.state(), rules.MAKE)
        self.assertTrue(game.pick("Player 1", CIV, "console"))
        for button, name, after in (("ground", "ground", 2), ("ground", "ground", 1), ("flip", "flip", 1), ("flip", "flip", 0), ("mine", "mine", 0)):
            game.civilian("Player 1", f"button {button}")
            settle(game, 1)
            self.assertEqual(game.var(name), after)
        self.assertFalse(game.pick(KEEPER, "Men", "pen mine"))

    def test_every_protoss_building_has_power(self):
        """상자 너비와 명단이 어떻든 파일런 곁에 있어야 한다."""
        design, units = load(DESIGNS[1])
        for wide in range(16, 58, 3):
            design["hall"]["shop"] = [100, 8, 100 + wide, 60]
            shop = ground.shop_of(design, units)
            mid = lambda b: (b["x"] + b["w"] / 2, b["y"] + b["h"] / 2)
            pylons = [mid(b) for b in shop if b["unit"] == "Protoss Pylon"]
            for b in shop:
                if b["unit"].startswith("Protoss"):
                    self.assertTrue(any(abs(mid(b)[0] - x) <= 6 and abs(mid(b)[1] - y) <= 4 for x, y in pylons), (wide, b))

    def test_lifted_building_is_replaced(self):
        game = at_make()
        name = next(b["name"] for b in game.shop if b["unit"] == "Terran Barracks")
        game.units = [u for u in game.units if u[1] != "Terran Barracks"]
        settle(game, 1)
        self.assertEqual(len(game.pick("Player 1", "Terran Barracks", name)), 1)

    def test_flip_and_ground_move_both_armies(self):
        for button in ("ground", "flip"):
            game = at_make()
            game.send("Player 1", "Terran Marine", "pad mine")
            game.send("Player 1", "Zerg Zergling", "pad foe")
            settle(game)
            game.civilian("Player 1", f"button {button}")
            settle(game, 1)
            game.civilian("Player 1", "button start")
            while game.state() != rules.READY:
                game.step()
            g, side = (2, "a") if button == "ground" else (1, "b")
            for p in (1, 2):
                self.assertTrue(game.pick(f"Player {p}", "Terran Marine", ground.start(g, p, side)))
                self.assertTrue(game.pick(HOST, "Men", ground.start(g, p, "b" if side == "a" else "a")))


class Turns(unittest.TestCase):
    """차례와 목숨."""

    def test_rehearsal_swamp(self):
        self.assertEqual(play.rehearse(*load(DESIGNS[0])), [])

    def test_rehearsal_orbit(self):
        self.assertEqual(play.rehearse(*load(DESIGNS[1])), [])

    def test_give_up_and_flyers_outside(self):
        design, units = load()
        game = play.Game(design, units, (1, 2))
        base = play.script(design, units, lambda w, t: True)

        def plan(g, who, state):
            base(g, who, state) if state != rules.FIGHT else None
        try:
            play.drive(game, lambda g, w, s: (_ for _ in ()).throw(StopIteration) if s == rules.FIGHT else plan(g, w, s))
        except (StopIteration, RuntimeError):
            pass
        self.assertEqual(game.state(), rules.FIGHT)
        foes = game.pick(HOST, "Men", game.field("Player 1"))
        for u in foes:                                               # 적은 밖으로 나가도 죽지 않고 돌아온다
            l, t, r, b = game.box["out 1 1 top"]
            u[2:] = [(l + r) / 2, (t + b) / 2 - .5]
        game.step()
        self.assertTrue(foes)
        self.assertEqual(len(game.pick(HOST, "Men", game.field("Player 1"))), len(foes))
        game.civilian("Player 1", "give up")
        for u in game.pick("Player 2", "Men", game.field("Player 2")):
            l, t, r, b = game.box["out 1 2 top"]
            u[2:] = [(l + r) / 2, (t + b) / 2]
        settle(game, 2)
        self.assertEqual([game.var("done", f"Player {p}") for p in (1, 2)], [rules.FAILED] * 2)

    def test_broken_rules_are_caught(self):
        """모의가 정말 잡아내는지: 트리거를 망가뜨리면 걸려야 한다."""
        design, units = load()
        text = rules.Script(design, units, ground.shop_of(design, units)).text()
        everyone = range(1, 7)
        run = lambda t: play.drive(play.Game(design, units, everyone, t), play.script(design, units, lambda w, n: w == "Player 2"), 9000)
        marine = 'Create Unit("Current Player", "Terran Marine", 1, "mine 3")'
        self.assertIn(marine, text)
        with self.assertRaises(play.Broken):
            run(text.replace(marine, marine.replace(", 1,", ", 2,")))
        stop = rules.put("goto", rules.TALLY)
        with self.assertRaises(play.Stuck):
            run(text.replace(stop, rules.put("goto", rules.COUNT)))


class Slots(unittest.TestCase):
    """값을 적는 칸. 게임은 P9~P12 와 빈자리, 나간 사람의 칸에 적는 것을 무시한다."""

    def test_values_live_only_on_the_computer(self):
        for name in DESIGNS:
            design, units = load(name)
            text = rules.Script(design, units, ground.shop_of(design, units)).text()
            self.assertEqual(set(re.findall(r'Set Deaths\("([^"]+)"', text)), {HOST})
            self.assertFalse(set(re.findall(r'Create Unit\("([^"]+)"', text)) - {HOST, KEEPER, rules.ME})
            self.assertNotIn(f'"{rules.MINE}"', text)

    def test_no_value_rises_by_itself(self):
        """P8 이 가질 수 있는 유닛은 값을 적는 칸에 하나도 없고, 칸끼리도 안 겹친다."""
        units = load()[1]["units"]
        owned = {x for u, f in units.items() for x in (u, *f.get("becomes", []), f.get("egg"))} | {"Vulture Spider Mine", "Protoss Scarab"}
        kinds = [unit for _, unit in rules.VARS.values()]
        self.assertFalse(owned & set(kinds))
        self.assertEqual(len(kinds), len(set(kinds)))

    def test_rehearsal_ignores_what_the_game_ignores(self):
        """적의 수를 P9 에 적으면(예전 코드) 모의가 잡아낸다."""
        design, units = load()
        text = rules.Script(design, units, ground.shop_of(design, units)).text()
        for n in range(rules.MOST_ROSTER):
            unit = rules.VARS[f"f{n}"][1]
            text = text.replace(f'"{HOST}", "{unit}"', f'"Player 9", "{unit}"')
        with self.assertRaises(play.Broken):
            play.drive(play.Game(design, units, (1, 2), text), play.script(design, units, lambda w, t: True))
        with self.assertRaisesRegex(ValueError, "P9~P12"):
            recipe.build("x.scx", design, units, extra_triggers='Set Deaths("Player 11", "Terran Marine", Add, 1);')

    def test_values_outlive_the_player(self):
        game = at_make((1, 2))
        game.leave("Player 2")
        settle(game, rules.BEAT + 2)
        self.assertEqual((game.var("beat", "Player 2"), game.var("done", "Player 2")), (0, rules.GONE))
        self.assertEqual(game.var("done", "Player 5"), rules.GONE)       # 처음부터 빈자리


class Refusals(unittest.TestCase):
    """망친 설계는 거절한다."""

    def says(self, lines, word):
        self.assertTrue(any(word in x for x in lines), lines)

    def test_missing_and_unknown_cells(self):
        design, _ = load()
        del design["rules"]["lives"]
        design["hall"]["door"] = [1, 2]
        self.says(quality.shape(design), "rules.lives: 빠졌습니다")
        design["rules"]["lives"] = 3
        self.says(quality.shape(design), "hall.door: 모르는 칸")

    def test_roster(self):
        design, units = load()
        del design["roster"]["Zerg Hydralisk"]
        self.says(quality.roster(design, units), "변태")
        design, units = load()
        design["solo"]["boards"][0]["foe"] = {"Terran Medic": 3}
        self.says(quality.roster(design, units), "적으로 못 넣는")
        design["solo"]["boards"] = design["solo"]["boards"][:3]
        self.says(quality.roster(design, units), "6판 이상")

    def test_too_easy_and_too_hard(self):
        design, units = load()
        design["solo"]["boards"][0]["purse"], design["solo"]["boards"][1]["purse"] = 2400, 100
        rows = fight.measure(design, units, (1, 2))
        self.assertTrue(rows[0]["share"] > quality.SHARE[1] and rows[0]["blind"] > quality.BLIND, rows[0])
        self.assertLess(rows[1]["best"], quality.BEST)

    def test_run_limits(self):
        flat = lambda best, share, blind, single: {"board": 1, "best": best, "share": share, "blind": blind, "single": {"Terran Marine": single}, "winners": [], "seconds": 9}
        design, units = load()
        real = fight.measure
        try:
            for lives, row, word in ((3, flat(.72, .1, 0, 0), "다 깰 확률"), (7, flat(1, .5, .55, 0), "어택땅만"), (3, flat(1, .3, 0, 1), "마린 만 뽑아도")):
                design["rules"]["lives"] = lives
                fight.measure = lambda d, u, row=row: [row | {"board": n} for n in range(1, 9)]
                bad, _ = quality.balance(design, units)
                self.says(bad, word)
        finally:
            fight.measure = real

    def test_length(self):
        design, _ = load()
        design["rules"] |= {"make": 360, "fight": 300, "lives": 9, "max_turns": 6}
        bad, _ = quality.flow(design, [None] * 14)
        self.says(bad, "혼자 하면")
        self.says(bad, "차례를 다 써서")

    def test_plan(self):
        design, units = load()
        design["grounds"][0]["at"][1] = [40, 46]
        design["hall"]["buttons"]["mine"] = [122, 12]
        bad = quality.plan(design, units)
        self.says(bad, "4칸 이상 띄우세요")
        self.says(bad, "console 에서 4칸")
        design["hall"]["shop"] = [7, 6, 20, 10]
        self.says(quality.plan(design, units), "hall.shop 이 좁습니다")

    def test_texts(self):
        design, _ = load()
        design["text"]["messages"]["full"] = "유닛을(를) 더 못 넣습니다 {purse}"
        bad = quality.texts(design)
        self.says(bad, "표기")
        self.says(bad, "{purse}")
        design["text"]["messages"]["late_other"] = "{color}이 늦었습니다"
        self.says(quality.texts(design), "보라이")

    def test_colors(self):
        for name in DESIGNS:
            self.assertEqual(quality.texts(load(name)[0]), [])
        design, _ = load()
        design["text"]["objectives"] = "끝까지 버티면 승리"
        design["text"]["messages"] |= {"clear": "깼습니다", "wiped": "\u000e전멸"}
        bad = quality.texts(design)
        for word in ("이기는 조건은", "지는 조건은", "text.messages.clear", "text.messages.wiped: 색은"):
            self.says(bad, word)

    def test_copy_of_example(self):
        others = {DESIGNS[0]: load(DESIGNS[0])[0]}
        design, _ = load()
        for g in design["grounds"]:
            for m in g["look"]["marks"]:
                m["at"][0] *= -1
        bad = quality.copied(design, others)
        self.says(bad, "모양이 같은")
        self.says(bad, "글")
        self.assertEqual(quality.copied(load(DESIGNS[1])[0], others), [])

    def test_blocked_ground(self):
        design, units = load()
        design["grounds"][0]["look"]["marks"] = [{"type": "Water", "at": [0, 0], "size": [3, 22], "shape": "box"}]
        with tempfile.TemporaryDirectory() as tmp:
            bad = quality.terrain(ground.lay(os.path.join(tmp, "x.scx"), design), design, units)
        self.says(bad, "걸어갈 수 없습니다")


class Maps(unittest.TestCase):
    """맵을 만들어 본다."""

    def test_every_text_comes_from_the_design(self):
        """글에 모두 표시를 붙이면 트리거와 브리핑에 표시 없는 한글이 없어야 한다."""
        design, units = load()

        def mark(v):
            return {k: mark(x) for k, x in v.items()} if isinstance(v, dict) else [mark(x) for x in v] if isinstance(v, list) else "@" + v.replace("\n", "\n@")
        design["text"] = mark(design["text"])
        for x in design["solo"]["boards"] + design["grounds"]:
            x["name"] = "@" + x["name"]
        script = rules.Script(design, units, ground.shop_of(design, units))
        text = script.text() + recipe.briefing(design["text"], script.fill)
        for quoted in re.findall(r'"((?:[^"\\]|\\.)*)"', text):
            for line in quoted.split("\\r\\n"):
                if re.search("[가-힣]", line):
                    self.assertIn("@", line)

    def test_other_roster_and_extras(self):
        """유닛을 바꾸고 더 얹은 맵도 공통 검사를 통과한다."""
        import check_map
        design, units = load()
        design["people"] = 3
        design["roster"] = {"Terran Marine": 50, "Terran Ghost": 100, "Terran Goliath": 125, "Terran Wraith": 200, "Zerg Zergling": 75,
                            "Protoss Reaver": 275, "Protoss Dark Templar": 200, "Protoss Dragoon": 160}
        design["text"]["names"] = {u: u.split()[-1] for u in design["roster"]}
        design["text"]["colors"] = design["text"]["colors"][:3]
        for b in design["solo"]["boards"]:
            b["foe"] = {"Protoss Dragoon": 3, "Terran Marine": 4}
        more = 'Trigger("Player 1"){\nConditions:\n\tAlways();\n\nActions:\n\tCenter View("lamp");\n}'
        extra = {"locations": [{"name": "lamp", "box": [170, 28, 174, 32]}], "units": [{"unit": "Terran Vulture", "x": 172, "y": 30}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.scx")
            recipe.build(path, design, units, extra=extra, extra_triggers=more, checked=True)
            bad, _ = check_map.check(path)
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], *(x for a in sys.argv[1:] for x in (("-k", a) if not a.startswith("-") else (a,)))])
