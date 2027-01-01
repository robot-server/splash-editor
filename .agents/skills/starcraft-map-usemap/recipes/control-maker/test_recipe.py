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
import design as form
import fight
import ground
import play
import quality
import rules
from recipe import UNITS
from rules import CIV, HOST, KEEPER, LEFT

SWAMP, ORBIT, BLOCK, LAVA = DESIGNS = ("swamp-pass.json", "orbit-dock.json", "ruined-block.json", "lava-heroes.json")


@functools.lru_cache(maxsize=None)
def original(name: str) -> dict:
    return recipe.load_json(os.path.join(recipe.HERE, "examples", name))


def raw(name: str = SWAMP) -> dict:
    return copy.deepcopy(original(name))


def load(name: str = SWAMP, change=lambda d: None) -> tuple[dict, dict]:
    """예시를 읽어 change 로 고친 뒤 편 설계와 유닛의 사실."""
    d = raw(name)
    change(d)
    return form.settle(d, UNITS)[:2]


def script(design: dict, facts: dict) -> str:
    return rules.Script(design, facts, ground.shop_of(design, facts, UNITS["size"])).text()


def at_make(people=(1, 2), name: str = SWAMP, change=lambda d: None) -> play.Game:
    """첫 사람이 막 만들기 시작한 판."""
    game = play.Game(*load(name, change), UNITS, people)
    while game.state() != rules.MAKE:
        game.step()
    return game


def settle(game: play.Game, n: int = 3) -> None:
    for _ in range(n):
        game.step()


def rehearse(name: str, change=lambda d: None) -> list[str]:
    return play.rehearse(*load(name, change), UNITS)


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
        cap = game.design["rules"]["cap"][0]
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
        design, facts = load(ORBIT)
        for wide in range(16, 58, 3):
            design["hall"]["shop"] = [100, 8, 100 + wide, 60]
            shop = ground.shop_of(design, facts, UNITS["size"])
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

    def test_shelf_sells_one_and_sends_back(self):
        """한 번 올리면 하나만 사지고 제자리로 돌아간다. 모자라면 글도 없이 그대로 서 있다가 돈이 모이는 바퀴에 사진다."""
        game = at_make(name=BLOCK)
        shelf, got = f"shelf {1 + list(game.design['roster']).index('Terran Goliath')}", lambda: len(game.pick("Player 1", "Terran Goliath", "yard"))
        cash = game.ore["Player 1"]
        game.civilian("Player 1", shelf)
        settle(game, 20)
        self.assertEqual((got(), cash - game.ore["Player 1"]), (1, 150))
        self.assertTrue(game.pick("Player 1", CIV, "console"))
        game.ore["Player 1"] = 149
        game.civilian("Player 1", shelf)
        said = len(game.said)
        settle(game, 20)
        self.assertEqual((got(), game.ore["Player 1"], len(game.said)), (1, 149, said))
        self.assertTrue(game.pick("Player 1", CIV, shelf))
        game.ore["Player 1"] = 150
        settle(game, 1)
        self.assertEqual((got(), game.ore["Player 1"]), (2, 0))
        self.assertTrue(game.pick("Player 1", CIV, "console"))

    def test_shelf_sells_zerglings_in_pairs(self):
        """저글링 값은 두 마리 값이다. 진열대에서 낸 돈과 예산에 세는 값이 같아야 한다."""
        game = at_make(name=BLOCK)
        cash = game.ore["Player 1"]
        game.civilian("Player 1", f"shelf {1 + list(game.design['roster']).index('Zerg Zergling')}")
        settle(game, 5)
        pair = game.pick("Player 1", "Zerg Zergling", "yard")
        self.assertEqual((len(pair), cash - game.ore["Player 1"]), (2, 30))
        for u in pair:
            u[2:] = game.middle("pad foe")
        settle(game, 4)
        self.assertEqual((game.var("foes"), game.var("vfoes")), (2, 30))

    def test_maker_leaves_things_behind(self):
        """만들다 나가면 뽑아 둔 유닛은 치워지고, 진열대의 견본과 공방은 남는다."""
        for name, unit in ((BLOCK, "Terran Marine"), (SWAMP, "Terran Marine")):
            game = at_make((1, 2, 3), name=name)
            show = [KEEPER, unit, *(game.middle("shelf 1") if name == BLOCK else (150, 20))]
            game.units.append(show)
            for spot in ("yard", "pad mine", ground.arena(1, 3)):
                game.send("Player 1", unit, spot)
            game.leave("Player 1")
            settle(game, 60)
            self.assertEqual((game.state(), game.var("my", "Player 2") + game.var("my", "Player 3")), (rules.MAKE, 1))          # 다음 사람이 이어서 만든다
            self.assertEqual([u for u in game.units if u[1] == unit], [show])
            self.assertEqual(len({u[0] for u in game.units if u[1] in game.solid} - {LEFT}), int(name == SWAMP))

    def test_budgets_per_side(self):
        game = at_make(name=BLOCK)
        game.send("Player 1", "Sarah Kerrigan (Ghost)", "pad mine", 2)        # 380 + 380 은 우리 편 예산 700 을 넘는다
        game.send("Player 1", "Zerg Ultralisk", "pad foe", 2)                 # 400 + 400 은 적 예산 900 안이다
        game.send("Player 1", "Infested Terran", "pad mine")
        settle(game, 5)
        self.assertEqual((game.var("mine"), game.var("foes")), (1, 2))
        self.assertEqual((game.var("vmine"), game.var("vfoes")), (380, 800))
        game.civilian("Player 1", "button mine")
        settle(game, 1)
        self.assertEqual((game.var("mine"), game.var("foes"), game.ore["Player 1"]), (0, 0, 1600))

    def test_holding_against_a_still_foe_is_not_a_game(self):
        game = at_make(name=BLOCK)
        game.send("Player 1", "Terran Marine", "pad mine")
        game.send("Player 1", "Terran Marine", "pad foe")
        settle(game)
        for _ in range(2):
            game.civilian("Player 1", "button order")
            settle(game, 1)
        game.civilian("Player 1", "button start")
        settle(game, 1)
        self.assertEqual(game.state(), rules.MAKE)


class Turns(unittest.TestCase):
    """차례, 목표, 셈."""

    def test_rehearsal_lives(self):
        self.assertEqual(rehearse(SWAMP) + rehearse(ORBIT), [])

    def test_rehearsal_points_and_missions(self):
        self.assertEqual(rehearse(BLOCK), [])

    def test_rehearsal_random_turns(self):
        self.assertEqual(rehearse(LAVA), [])

    def start(self, name: str, goal: int = 0, order: int = 0, foes: int = 2, change=lambda d: None, flip: int = 0) -> play.Game:
        """고른 목표와 행동으로 막 싸움이 시작된 판."""
        game = at_make(name=name, change=change)
        for button, times in (("goal", goal), ("order", order), ("flip", flip)):
            for _ in range(times):
                game.civilian("Player 1", f"button {button}")
                game.step()
        cheap = lambda side: min((u for u, e in game.design["roster"].items() if e["side"] in ("both", side)), key=lambda u: game.design["roster"][u]["price"])
        mine, foe = cheap("mine"), cheap("foe")
        game.send("Player 1", mine, "pad mine")
        game.send("Player 1", foe, "pad foe", foes)
        settle(game, foes + 2)
        game.civilian("Player 1", "button start")
        while game.state() != rules.FIGHT:
            game.step()
        return game

    def until(self, game: play.Game, done: int, who: str = "Player 1", limit: int = 3000) -> None:
        for _ in range(limit):
            if game.var("done", who):
                break
            game.step()
        self.assertEqual(game.var("done", who), done)

    def test_hold_reach_raze(self):
        self.until(self.start(BLOCK, goal=0), rules.CLEARED)                  # 가만히 살아만 있어도 버티기는 깬다
        game = self.start(BLOCK, goal=1)
        for u in game.pick("Player 1", "Men", game.field("Player 1")):
            u[2:] = game.middle(ground.start(1, 1, "b"))
        self.until(game, rules.CLEARED)
        self.until(game, rules.FAILED, "Player 2")                            # 안 간 사람은 시간이 다 되면 못 깬다
        game = self.start(BLOCK, goal=2)
        target = game.design["goals"]["raze"]["unit"]
        self.assertEqual(len(game.pick(HOST, target, game.field("Player 1"))), 1)
        game.units = [u for u in game.units if not (u[1] == target and game.inside(u, game.field("Player 1")))]
        self.until(game, rules.CLEARED, limit=2)

    def test_building_stands_for_everyone(self):
        """부술 건물은 유닛보다 먼저, 비콘을 피해 선다. 시작 자리에 세우던 옛 방식이면 하나도 안 선다."""
        for name in (BLOCK, LAVA):
            design, facts = load(name)
            unit, text, real = design["goals"]["raze"]["unit"], script(design, facts), play.Game.__init__
            for place, want in (("nest", 7), ("foe", 0)):
                swap = text.replace(f'"{unit}", 1, "nest ', f'"{unit}", 1, "{place} ')
                play.Game.__init__ = lambda g, d, f, u, here, t=None: real(g, d, f, u, range(1, 8), swap)
                try:
                    for flip in (0, 1) if "flip" in design["hall"]["buttons"] else (0,):
                        game = self.start(name, goal=list(design["goals"]).index("raze"), flip=flip)
                        self.assertEqual(sum(u[:2] == [HOST, unit] for u in game.units), want, (name, place, flip))
                finally:
                    play.Game.__init__ = real

    def test_pour_comes_little_by_little(self):
        game, seen = self.start(BLOCK, goal=2, order=1, foes=5), []
        for _ in range(400):
            seen.append(len(game.pick(HOST, "Men", game.field("Player 1"))))
            game.step()
        self.assertEqual(sorted(set(seen)), [0, 1, 2, 3, 4, 5][min(seen):])
        self.assertEqual(game.var("more"), 0)

    def test_flank_comes_from_both_sides(self):
        game = self.start(LAVA, foes=6)
        self.assertEqual([len(game.pick(HOST, "Men", ground.start(1, 1, s))) for s in ("b", "backa")], [3, 3])

    def test_random_turns_go_around(self):
        """다 한 번씩 만들기 전에는 두 번 걸리지 않고, 늘 1번부터도 아니다."""
        firsts = set()
        for seed in range(12):
            game = play.Game(*load(LAVA), UNITS, (1, 2, 3))
            game.rng.seed(seed)
            play.drive(game, play.script(game, lambda w, t: w != "Player 1" or t % 2))
            order = [game.makers[t] for t in sorted(game.makers)]
            firsts.add(order[0])
            self.assertEqual(len(set(order[:3])), 3, order)
        self.assertGreater(len(firsts), 1)

    def test_give_up_and_flyers_outside(self):
        game = self.start(SWAMP)
        foes = game.pick(HOST, "Men", game.field("Player 1"))
        for u in foes:                                                        # 적은 밖으로 나가도 죽지 않고 돌아온다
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
        design, facts = load()
        text = script(design, facts)

        def run(t: str):
            game = play.Game(design, facts, UNITS, range(1, 8), t)
            play.drive(game, play.script(game, lambda w, n: w == "Player 2"), 9000)
        marine = 'Create Unit("Current Player", "Terran Marine", 1, "mine 3")'
        self.assertIn(marine, text)
        with self.assertRaises(play.Broken):
            run(text.replace(marine, marine.replace(", 1,", ", 2,")))
        put = rules.Script(design, facts, []).put
        with self.assertRaises(play.Stuck):
            run(text.replace(put("goto", rules.TALLY), put("goto", rules.COUNT)))


class Slots(unittest.TestCase):
    """값을 적는 칸. 게임은 P9~P12 와 빈자리, 나간 사람의 칸에 적는 것을 무시한다."""

    def test_values_live_only_on_the_computer(self):
        for name in DESIGNS:
            text = script(*load(name))
            self.assertEqual(set(re.findall(r'Set Deaths\("([^"]+)"', text)), {HOST})
            self.assertFalse(set(re.findall(r'Create Unit\("([^"]+)"', text)) - {HOST, rules.ME})
            self.assertFalse(re.findall(rf'(?:Create|Remove|Kill|Move|Modify|Order)[^("]*\("{KEEPER}", "(?!{rules.MARK})[^\n]*', text))      # P12 것은 넘겨주고 넘겨받기만
            self.assertNotIn(f'"{rules.MINE}"', text)

    def test_saved_unit_numbers_match_the_text(self):
        """CLI 가 다른 번호로 적는 이름은 칸에 없고, 그런 이름이 섞이면 저장본 검사가 잡는다."""
        self.assertNotIn("Unused Zerg Building 2", rules.POOL)
        text, blank = "", bytearray()
        for n, unit in enumerate(("Unused Zerg Building 1", "Unused Zerg Building 2")):
            text += f'Trigger("{HOST}"){{\nConditions:\n\tDeaths("{HOST}", "{unit}", Exactly, 1);\n\nActions:\n\tSet Deaths("{HOST}", "{unit}", Set To, 0);\n}}\n'
            row = bytearray(2400)
            row[12:16], row[344:347] = bytes([145, 0, 0, 15]), bytes([145, 0, 45])      # 둘 다 145번으로 저장된 맵
            blank += row
        self.assertEqual(recipe.swapped(text, bytes(blank)), ["트리거의 Unused Zerg Building 2(153) 가 저장본에는 145 번입니다 (2곳)"])

    def test_no_value_rises_by_itself(self):
        """P8 이 가질 수 있는 유닛은 값을 적는 칸에 하나도 없고, 칸끼리도 안 겹친다."""
        self.assertEqual(len(rules.POOL), len(set(rules.POOL)))
        self.assertFalse(set(rules.POOL) - set(fight.by_name()))
        for name in DESIGNS:
            design, facts = load(name)
            kinds = [unit for _, unit in rules.slots(design).values()]
            owned = {x for u, f in facts.items() for x in (u, *f.get("becomes", []), f.get("egg"))} | set(fight.CARRIED.values()) | {"Vulture Spider Mine"}
            self.assertFalse((owned | {design["goals"].get("raze", {}).get("unit")}) & set(kinds))
            self.assertEqual(len(kinds), len(set(kinds)))

    def test_rehearsal_ignores_what_the_game_ignores(self):
        """적의 수를 P9 에 적으면(예전 코드) 모의가 잡아낸다."""
        design, facts = load()
        text, slots = script(design, facts), rules.slots(design)
        for n in range(len(facts)):
            text = text.replace(f'"{HOST}", "{slots[f"f{n}"][1]}"', f'"Player 9", "{slots[f"f{n}"][1]}"')
        game = play.Game(design, facts, UNITS, (1, 2), text)
        with self.assertRaises(play.Broken):
            play.drive(game, play.script(game, lambda w, t: True))
        for bad, word in (('Set Deaths("Player 11", "Terran Marine", Add, 1);', "P9~P12"), ("Memory(0x58A364, At least, 1);", "bend.eud")):
            with self.assertRaisesRegex(ValueError, word):
                recipe.build("x.scx", design, facts, extra_triggers=bad)

    def test_values_outlive_the_player(self):
        game = at_make((1, 2))
        game.leave("Player 2")
        settle(game, rules.BEAT + 2)
        self.assertEqual((game.var("beat", "Player 2"), game.var("done", "Player 2")), (0, rules.GONE))
        self.assertEqual(game.var("done", "Player 5"), rules.GONE)       # 처음부터 빈자리


class Refusals(unittest.TestCase):
    """못 노는 설계만 거절하고, 취향은 알려 주기만 한다."""

    def says(self, lines, word):
        self.assertTrue(any(word in x for x in lines), lines)

    def bad(self, change, word, name=SWAMP):
        """꼴이 틀리면 settle 이, 규칙이 틀리면 quality 가 잡는다."""
        try:
            design, facts = load(name, change)
            lines = quality.rules(design, facts) + quality.looks(design, facts) + quality.plan(design, facts, UNITS) + quality.texts(design)
        except form.Bad as e:
            lines = e.rows
        self.says(lines, word)

    def test_form(self):
        self.bad(lambda d: d["rules"].pop("make"), "rules.make: 빠졌습니다")
        self.bad(lambda d: d["hall"].update(door=[1, 2]), "hall.door: 모르는 칸")
        self.bad(lambda d: d.update(goals=["win"]), "goals: ")
        self.bad(lambda d: d.update(orders=["rush", "guard"]), "hall.buttons.order: 빠졌습니다")
        self.bad(lambda d: d["text"]["messages"].pop("late"), "text.messages.late: 빠졌습니다")

    def test_every_seat_is_used(self):
        """안 적으면 가장 많은 7명. 적게 하려면 까닭이 있어야 한다."""
        self.bad(lambda d: d.update(people=4), "빈자리를 남기지 마세요")
        self.bad(lambda d: d.update(people=8), "people: 1~7")
        self.assertEqual(load(change=lambda d: d.pop("people"))[0]["people"], 7)
        self.assertEqual(load(change=lambda d: d.update(people=4, people_why="사용자가 넷이서 한다고 했다"))[0]["people"], 4)
        for name in DESIGNS:
            self.assertEqual(load(name)[0]["people"], 7)

    def test_rules_that_cannot_be_played(self):
        self.bad(lambda d: d["roster"].pop("Zerg Hydralisk"), "변태")
        self.bad(lambda d: d["solo"]["boards"][0].update(foe={"Terran Medic": 3}), "적으로 못 넣는")
        self.bad(lambda d: d["rules"]["score"].update(fail=0, nobody=0), "목숨이 줄어드는 일이 없습니다")
        self.bad(lambda d: d["rules"]["score"].update(nobody_rest=-1), "모두 같이 0이")
        self.bad(lambda d: d["rules"]["score"].update(clear=0, per_fail=0), "점수를 얻는 일이 없습니다", BLOCK)
        self.bad(lambda d: d["goals"]["raze"].update(unit="Zerg Hive"), "goals.raze.unit", LAVA)
        self.bad(lambda d: d["goals"]["raze"].update(unit="Zerg Cerebrate"), "크립이 있어야", LAVA)
        self.bad(lambda d: d["goals"]["raze"].update(unit="Protoss Forge"), "파일런이 있어야", LAVA)
        self.bad(lambda d: d["grounds"][0].pop("nest"), "grounds[1].nest", BLOCK)
        self.bad(lambda d: d["rules"]["purse"].update(mine=20), "가장 싼 유닛도 못 삽니다", BLOCK)
        self.bad(lambda d: d["solo"]["boards"][0].update(order="guard"), "버티기(hold)인데", BLOCK)

    def test_impossible_board_is_refused_and_taste_is_told(self):
        flat = lambda best, share, blind: {"board": 1, "best": best, "share": share, "blind": blind, "single": {"Terran Marine": share}, "winners": [], "seconds": 9}
        design, facts = load()
        real = fight.measure
        try:
            for row, where, word in ((flat(.1, 0, 0), 0, "못 깨는 판"), (flat(1, .9, .8), 1, "쉽습니다"), (flat(1, .05, 0), 1, "어렵습니다"), (flat(1, .9, .8), 1, "하나만 뽑아도")):
                fight.measure = lambda d, f, row=row: [row | {"board": n} for n in range(1, 9)]
                got = quality.balance(design, facts)
                self.says(got[where], word)
                self.assertEqual(bool(got[0]), where == 0)
        finally:
            fight.measure = real

    def test_model_tells_easy_from_hard(self):
        design, facts = load()
        design["solo"]["boards"][0]["purse"], design["solo"]["boards"][1]["purse"] = 2400, 100
        easy, hard = fight.measure(design, facts, (1, 2))
        self.assertGreater(easy["share"], .75)
        self.assertLess(hard["best"], .34)

    def test_changed_stats_reach_the_model(self):
        change = lambda d: d["roster"].update({"Zerg Zergling": {"price": 75, "hp": 300, "damage": 40}})
        design, facts = load(change=change)
        self.assertEqual((fight.table(design["roster"], facts)["Zerg Zergling"]["hp"], recipe.damages(design)), (300, {35: 40}))
        plain, strong = fight.measure(*load(), (1,))[0], fight.measure(design, facts, (1,))[0]
        self.assertGreater(plain["best"], strong["best"])

    def test_plan(self):
        self.bad(lambda d: d["grounds"][0]["at"].__setitem__(1, [40, 46]), "이상 띄우세요")
        self.bad(lambda d: d["hall"]["buttons"].update(mine=[122, 12]), "console 에서 3칸")
        self.bad(lambda d: d["hall"].update(shop=[7, 6, 20, 10]), "hall.shop 이 좁습니다")
        self.bad(lambda d: d["hall"].update(shelf=[66, 20, 78, 26]), "hall.shelf 이 좁습니다", BLOCK)
        self.bad(lambda d: d["hall"].update(console=[81, 5]), "console 에서 곧장 걸으면", BLOCK)          # 뒷줄로 가다가 앞줄을 산다
        self.bad(lambda d: d["terrain"].update(base="없음"), "붓(isom)으로 못 그립니다")
        self.bad(lambda d: d["grounds"][0]["look"].update(way="rect", wall=True), "벽은 way 가 rect", ORBIT)

    def test_texts(self):
        self.bad(lambda d: d["text"]["messages"].update(full="유닛을(를) 더 못 넣습니다 {purse}"), "{purse}")
        self.bad(lambda d: d["text"]["messages"].update(late_other="{color}이 늦었습니다"), "보라이")
        self.bad(lambda d: d["text"].update(objectives="끝까지 버티면 승리"), "이기는 조건은")
        self.bad(lambda d: d["text"]["messages"].update(wiped="\u000e전멸"), "text.messages.wiped: 색은")
        for name in DESIGNS:
            self.assertEqual(quality.texts(load(name)[0]), [])

    def test_copy_of_example(self):
        others = {SWAMP: load()[0]}

        def mirror(d):
            for g in d["grounds"]:
                for m in g["look"]["marks"]:
                    m["at"][0] *= -1
        bad = quality.copied(load(change=mirror)[0], others)
        for word in ("모양이 같은", "글:", "roster", "hall", "bend.similar"):
            self.says(bad, word)
        for name in DESIGNS:
            self.assertEqual(quality.copied(load(name)[0], {k: load(k)[0] for k in DESIGNS if k != name}), [])

    def test_blocked_ground(self):
        def block(d):
            d["grounds"][0]["look"]["marks"] = [{"type": "Water", "at": [0, 0], "size": [3, 22], "shape": "box"}]
        design, facts = load(change=block)
        with tempfile.TemporaryDirectory() as tmp:
            bad, _ = quality.terrain(ground.lay(os.path.join(tmp, "x.scx"), design, facts), design, facts, UNITS)
        self.says(bad, "걸어갈 수 없습니다")

    def test_building_needs_free_ground(self):
        """부술 건물이 비콘, 벽, 길목에 걸리면 되는 자리를 알려 주며 거절한다."""
        design, facts = load(BLOCK)
        with tempfile.TemporaryDirectory() as tmp:
            cli = ground.lay(os.path.join(tmp, "x.scx"), design, facts)
            self.assertEqual(quality.terrain(cli, design, facts, UNITS)[0], [])
            for spot, word in (([33, 13.5], "비콘과 겹칩니다"), ([21, 13.5], "못 짓는 땅"), ([39, 13.5], "밖으로")):
                design["grounds"][0]["nest"][0] = spot
                bad = quality.terrain(cli, design, facts, UNITS)[0]
                self.says(bad, word)
                self.says(bad, "되는 자리: [")


ALL_TEXT = {k: "\u0003알림" for k in ("goal", "order", "over", "cleared_all", "bad_mix", "alone", "trapped", "too_easy", "not_mine", "not_foe")}


def wish_no_solo(d):
    del d["solo"]
    d["text"]["messages"] |= ALL_TEXT


def wish_hold(d):
    d["goals"] = {"hold": {"time": 120}}
    for b in d["solo"]["boards"]:
        b["goal"] = "hold"
    d["text"]["goals"] = {"hold": "버티기"}


def wish_points(d):
    d["rules"]["win"] = {"by": "points", "goal": 8, "turns": 12}
    d["rules"]["score"] = {"clear": 1, "all_clear": -1}
    d["text"]["messages"] |= ALL_TEXT


def wish_purse(d):
    d["rules"]["purse"] = {"total": 1500}
    d["text"]["messages"] |= ALL_TEXT


def wish_hero(d):
    d["roster"]["Torrasque (Ultralisk)"] = {"price": 700, "name": "대장", "hp": 900, "side": "foe"}
    d["hall"]["shelf"] = [140, 14, 148, 20]
    d["text"]["names"]["Torrasque (Ultralisk)"] = "대장"
    d["hall"]["supply"] = [160, 6, 178, 12]
    d["text"]["messages"] |= ALL_TEXT


def wish_uneven(d):
    d["rules"]["cap"] = [5, 24]


def wish_calm(d):
    d["orders"] = ["guard"]
    d["text"]["orders"] = {"guard": "제자리"}
    for b in d["solo"]["boards"]:
        b["order"] = "guard"


def wish_boards(d):
    d["solo"] |= {"order": "random", "retry": False, "level": "brutal"}


def wish_two(d):
    d["people"], d["text"]["colors"], d["turn"], d["watch"], d["people_why"] = 2, d["text"]["colors"][:2], "random", "own", "사용자: 둘이서"
    d["rules"] |= {"make": 45, "fight": 60}


def wish_strong(d):
    d["roster"]["Zerg Zergling"] = {"price": 90, "hp": 70, "damage": 8, "name": "덩치 저글링"}


class Wishes(unittest.TestCase):
    """사용자가 할 법한 말이 코드를 안 고치고 설계만 바꿔서 되는지."""

    WISHES = {"혼자 모드는 빼 줘": wish_no_solo, "버티기 판으로": wish_hold, "점수로 겨루고 모두 깨면 만든 사람이 손해": wish_points, "만드는 사람도 정해진 돈으로": wish_purse,
              "영웅도 적으로 넣게": wish_hero, "우리는 다섯, 적은 스물넷": wish_uneven, "적이 가만히 지키게": wish_calm, "혼자 할 때 랜덤으로, 아주 어렵게": wish_boards,
              "둘이서 짧게, 차례는 랜덤, 남의 판은 안 보이게": wish_two, "저글링 체력을 두 배로": wish_strong}

    def grant(self, part: int) -> None:
        for say, change in list(self.WISHES.items())[part::2]:
            with self.subTest(say):
                design, facts = load(change=change)
                self.assertEqual(quality.rules(design, facts) + quality.texts(design) + quality.looks(design, facts) + quality.plan(design, facts, UNITS), [])
                self.assertEqual(play.rehearse(design, facts, UNITS), [])

    def test_first_half(self):
        self.grant(0)

    def test_second_half(self):
        self.grant(1)


def free_air(d):
    """표에 없던 유닛: 우리 편 아비터와 아콘, 적 디바우러. 고르는 유닛은 드론."""
    d["roster"] |= {"Protoss Arbiter": {"price": 300}, "Protoss Archon": 350, "Zerg Devourer": {"price": 200, "side": "foe"}}
    del d["roster"]["Terran Medic"], d["roster"]["Infested Terran"], d["roster"]["Jim Raynor (Vulture)"], d["solo"]
    d["text"]["names"] |= {"Protoss Arbiter": "아비터", "Protoss Archon": "아콘", "Zerg Devourer": "디바우러"}
    d["hall"]["picker"], d["text"]["labels"]["civilian"] = "Zerg Drone", "일꾼"
    d["text"]["messages"]["alone"] = "혼자입니다."


def free_big(d):
    """고르는 유닛이 시민보다 큰 드라군이고, 적으로 일꾼을 낸다. 시작 자리 비콘도 바꾼다."""
    d["roster"] |= {"Terran SCV": {"price": 40, "side": "foe"}}
    d["hall"] |= {"picker": "Protoss Dragoon", "shelf": [66, 8, 102, 28], "signs": {"start_spot": "Zerg Flag Beacon", "order": "Khaydarin Crystal"}}
    d["hall"]["buttons"] |= {"start": [108, 16], "goal": [110, 11], "order": [110, 21], "ground": [118, 13], "flip": [118, 19]}
    d["hall"] |= {"console": [84, 16], "seats": [130, 12], "give_up": [140, 12]}
    d["text"]["names"]["Terran SCV"] = "일꾼"


class Units(unittest.TestCase):
    """어떤 유닛을 말해도 맵이 나온다. 게임이 막거나 놀이가 안 되는 것만 거절한다."""

    def refused(self, change, word):
        with self.assertRaises(form.Bad) as e:
            load(BLOCK, change)
        self.assertTrue(any(word in x for x in e.exception.rows), e.exception.rows)

    def test_what_the_game_cannot_do_is_refused(self):
        for unit, word in (("Raszagal (Corsair)", "트리거로 만들 수 없습니다"), ("Terran Siege Tank (Siege Mode)", "스스로 못 움직여"), ("Power Generator", "건물이나 물건"), ("Spider Mine", "")):
            self.refused(lambda d: d["roster"].update({unit: 100}), f"roster.{unit}: {word}")
        for unit, word in (("Terran Wraith", "날아서"), ("Terran Marine", "명단에 있는"), ("Ursadon (Ice World Critter)", "저 혼자 돌아다녀"), ("Zerg Hive", "건물이나"), ("Nobody", "그런 유닛이")):
            self.refused(lambda d: d["hall"].update(picker=unit), f"hall.picker.{unit}: {word}")
        self.refused(lambda d: d["hall"].update(signs={"start_spot": "Flag"}), "비콘이어야")

    def test_care_is_told_not_refused(self):
        told = lambda change: " / ".join(form.settle((lambda d: (change(d), d)[1])(raw(BLOCK)), UNITS)[2])
        name = lambda d, u: d["text"]["names"].update({u: u})
        self.assertIn("숨은 유닛을 보는 것이 없습니다", told(lambda d: (d["roster"].update({"Protoss Dark Templar": {"price": 300, "from": "shelf"}}), name(d, "Protoss Dark Templar"))))
        self.assertNotIn("숨은 유닛을 보는", told(lambda d: (d["roster"].update({"Protoss Dark Templar": {"price": 300, "from": "shelf"}, "Terran Science Vessel": 200}), name(d, "Protoss Dark Templar"), name(d, "Terran Science Vessel"))))
        self.assertIn("마법으로 싸웁니다", told(lambda d: (d["roster"].update({"Zerg Queen": 200}), name(d, "Zerg Queen"))))

    def check(self, change):
        from compare_maps import load as sections
        design, facts = load(BLOCK, change)
        self.assertEqual(quality.rules(design, facts) + quality.texts(design) + quality.looks(design, facts) + quality.plan(design, facts, UNITS), [])
        self.assertEqual(play.rehearse(design, facts, UNITS), [])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.scx")
            recipe.build(path, design, facts, checked=True)
            import check_map
            self.assertEqual(check_map.check(path)[0], [])
            s = sections(path)
        ids, t = {k: v["id"] for k, v in fight.by_name().items()}, s["TRIG"]
        placed = [(*(int.from_bytes(s["UNIT"][o + i:o + i + 2], "little") for i in (4, 6, 8)), s["UNIT"][o + 16]) for o in range(0, len(s["UNIT"]) - 35, 36)]
        made = {(int.from_bytes(t[q + 16:q + 20], "little"), int.from_bytes(t[q + 24:q + 26], "little")) for o in range(0, len(t), 2400) for q in range(o + 320, o + 2368, 32) if t[q + 26] == 44}
        used = {int.from_bytes(t[o + c + 12:o + c + 14], "little") for o in range(0, len(t), 2400) for c in range(0, 320, 20) if t[o + c + 15] == 3}
        seats = ground.boxes(design, facts, [])["seats"]
        picker = [(x / 32, y / 32, p) for x, y, u, p in placed if u == ids[design["hall"]["picker"]] and p < 7]
        self.assertEqual(sorted(p for x, y, p in picker if seats[0] <= x <= seats[2] and seats[1] <= y <= seats[3]), list(range(7)))
        self.assertIn(ids[design["hall"]["picker"]], used)
        self.assertNotIn(ids[CIV], used | {u for _, _, u, _ in placed})
        return design, s, ids, made, placed

    def test_units_outside_the_table(self):
        design, s, ids, made, placed = self.check(free_air)
        self.assertTrue({(13, ids["Protoss Arbiter"]), (13, ids["Protoss Archon"]), (7, ids["Zerg Devourer"])} <= made)
        self.assertTrue({ids["Protoss Arbiter"], ids["Protoss Archon"], ids["Zerg Devourer"]} <= {u for _, _, u, p in placed if p == 11})       # 진열대의 견본
        self.assertTrue(s["PTEx"][21] and s["PTEx"][22])                      # 아비터의 리콜과 스테이시스

    def test_big_picker_and_worker_foes(self):
        design, s, ids, made, placed = self.check(free_big)
        self.assertIn((7, ids["Terran SCV"]), made)
        self.assertEqual(sum(u == ids["Zerg Flag Beacon"] for _, _, u, _ in placed), 28)


def seen(s: dict, p: int) -> set:
    """저장된 맵에서 p 번(0부터) 사람에게 처음부터 보이는 타일. 자기 리빌러에, 세력이 시야를 나누면 같은 세력 사람의 것까지."""
    w, h = (int.from_bytes(s["DIM "][i:i + 2], "little") for i in (0, 2))
    force, far, out = s["FORC"][:8], fight.by_name()["Map Revealer"]["sight"], set()
    share = s["FORC"][16 + force[p]] & 8
    mates = {q for q in range(8) if q == p or share and force[q] == force[p] and s["OWNR"][q] == 6}
    for o in range(0, len(s["UNIT"]) - 35, 36):
        x, y, unit = (int.from_bytes(s["UNIT"][o + i:o + i + 2], "little") for i in (4, 6, 8))
        if unit == 101 and s["UNIT"][o + 16] in mates:
            x, y = x // 32, y // 32
            out |= {(i, j) for i in range(max(0, x - far), min(w, x + far + 1)) for j in range(max(0, y - far), min(h, y + far + 1))
                    if (i - x) ** 2 + (j - y) ** 2 <= far * far}
    return out


class Maps(unittest.TestCase):
    """맵을 만들어 본다."""

    def test_only_what_the_design_shows_is_seen(self):
        """watch 가 own 이면 남의 경기장은 가운데가 검고, all 이면 모든 경기장 가운데가 보인다. 어느 쪽이든 공방은 보인다."""
        from compare_maps import load as sections
        for watch in ("own", "all"):
            design, facts = load(BLOCK, lambda d: d.update(watch=watch))
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "x.scx")
                recipe.build(path, design, facts, checked=True)
                s = sections(path)
            self.assertEqual(bool(s["FORC"][16] & 8), watch == "all")
            self.assertEqual(list(s["OWNR"][:8]), [6] * 7 + [5])
            self.assertEqual({m & 0xff for m in s["MASK"]}, {0x7f})           # 사람 일곱은 검고 컴퓨터만 걷혀 있다
            units = [(*(int.from_bytes(s["UNIT"][o + i:o + i + 2], "little") for i in (4, 6, 8)), s["UNIT"][o + 16]) for o in range(0, len(s["UNIT"]) - 35, 36)]
            l, t, r, b = ground.boxes(design, facts, [])["seats"]
            self.assertEqual(sorted(p for x, y, u, p in units if u == 15 and l * 32 <= x <= r * 32 and t * 32 <= y <= b * 32), list(range(7)))      # 시민이 모두 제자리 안
            self.assertEqual(sorted(p for *_, u, p in units if u == 214), list(range(8)))
            mid = lambda b: (int((b[0] + b[2]) / 2), int((b[1] + b[3]) / 2))
            for p in range(design["people"]):
                sight = seen(s, p)
                self.assertIn(mid(design["hall"]["yard"]), sight)
                for g in range(1, len(design["grounds"]) + 1):
                    for q in range(design["people"]):
                        self.assertEqual(mid(ground.box_of(design, g, q + 1)) in sight, watch == "all" or p == q, (watch, p, g, q))

    def test_every_text_comes_from_the_design(self):
        """글에 모두 표시를 붙이면 트리거와 브리핑에 표시 없는 한글이 없어야 한다."""
        mark = lambda v: {k: mark(x) for k, x in v.items()} if isinstance(v, dict) else [mark(x) for x in v] if isinstance(v, list) else "@" + v.replace("\n", "\n@")
        for name in DESIGNS:
            design, facts = load(name)
            design["text"] = mark(design["text"])
            for x in design.get("solo", {}).get("boards", []) + design["grounds"]:
                x["name"] = "@" + x["name"]
            made = rules.Script(design, facts, ground.shop_of(design, facts, UNITS["size"]))
            for quoted in re.findall(r'"((?:[^"\\]|\\.)*)"', made.text() + recipe.briefing(design["text"], made.fill)):
                for line in quoted.split("\\r\\n"):
                    if re.search("[가-힣]", line):
                        self.assertIn("@", line)

    def test_changed_stats_and_extras_are_in_the_map(self):
        """능력치를 바꾸고 더 얹은 맵도 공통 검사를 통과한다."""
        import check_map
        from compare_maps import load as sections

        def change(d):
            d["people"], d["text"]["colors"], d["people_why"] = 2, d["text"]["colors"][:2], "시험"
            d["roster"]["Terran Marine"] |= {"damage": 11}
        design, facts = load(BLOCK, change)
        more = 'Trigger("Player 1"){\nConditions:\n\tAlways();\n\nActions:\n\tCenter View("lamp");\n}'
        extra = {"locations": [{"name": "lamp", "box": [120, 28, 124, 32]}], "units": [{"unit": "Terran Vulture", "x": 80, "y": 9, "owner": 7}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.scx")
            recipe.build(path, design, facts, extra=extra, extra_triggers=more, checked=True)
            bad, _ = check_map.check(path)
            s = sections(path)
        self.assertEqual(bad, [])
        self.assertEqual(int.from_bytes(s["UNIx"][228 * 16:228 * 16 + 2], "little"), 11)
        self.assertEqual(int.from_bytes(s["UNIx"][228:232], "little"), 55 * 256)
        self.assertGreater(sum(s["MASK"]), 0)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], *(x for a in sys.argv[1:] for x in (("-k", a) if not a.startswith("-") else (a,)))])
