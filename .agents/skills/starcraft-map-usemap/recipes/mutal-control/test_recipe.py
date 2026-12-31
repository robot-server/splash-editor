"""python3 -m unittest test_recipe -v   (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)

Flow  트리거 글을 simulate.py 로 돌려 진행을 본다. 맵을 만들지 않아 빠르다.
Refuse  망친 설계가 까닭과 함께 거절되는지 본다.
Maps  실제로 맵을 만들어 다시 읽는다. 하나에 30초쯤 걸린다.
"""
import copy
import json
import os
import re
import shutil
import subprocess
import tempfile
import types
import unittest

import balance
import check
import kit
import recipe
import rules
import scmap
import simulate
import words

HERE = os.path.dirname(os.path.realpath(__file__))
EX = os.path.join(HERE, "examples")
FIRST, SECOND = (os.path.join(EX, d, "design.json") for d in ("two-pools", "ring-lake"))
STATS = recipe.unit_stats()


def logic(design=FIRST, extra="", change=None, text_change=None, places=(), **values):
    """(트리거 글, 설계). change 는 읽은 설계를 고친다."""
    game, ground, data, _ids = recipe.read_design(design, STATS, values)
    if change:
        change(game, data)
    data["extra"] = text_change or {}
    return rules.build(game, words.Text(data, game), ground, extra, places), game


def play(text, game, present, **kw):
    return simulate.play(text, game["roles"]["wing"]["unit"], rules.NEST, rules.COUNTERS, rules.FIGHT, present, **kw)


class Flow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text, cls.game = logic()

    def test_each_player_wins_or_loses_alone(self):
        for late in (False, True):
            w = play(self.text, self.game, [1, 3, 4], win={1: 1., 3: .75, 4: 0.}, seed=3, late=late)
            self.assertEqual(w.ended["Player 1"], "Victory")
            self.assertEqual(w.ended["Player 4"], "Defeat")
            self.assertIn("Player 3", w.ended)

    def test_solo_is_not_won_at_the_start(self):
        w = play(self.text, self.game, [2], win=0.)
        self.assertEqual(w.ended, {"Player 2": "Defeat"})
        self.assertEqual(w.stock[("Player 2", "gas")], 0)

    def test_last_one_standing_wins(self):
        w = play(self.text, self.game, [1, 2], win={1: .6, 2: 0.}, seed=1)
        self.assertEqual(w.ended, {"Player 1": "Victory", "Player 2": "Defeat"})
        self.assertTrue(any("탈락해서" in t for _n, who, t in w.texts if who == "Player 1"))
        self.assertLess(w.score["Player 1"], self.game["goal"])

    def test_champion_leaves_others_playing(self):
        w = play(self.text, self.game, [1, 2], win={1: 1., 2: .8}, seed=5)
        self.assertEqual(w.ended["Player 1"], "Victory")
        self.assertFalse(any("탈락해서" in t for _n, who, t in w.texts if who == "Player 2"))

    def test_any_seat_alone(self):
        """빈자리가 어디든 혼자 끝까지 간다. 게임이 무시할 자리에는 아무것도 쓰지 않는다."""
        for p in range(1, self.game["players"] + 1):
            for win, want in ((1., "Victory"), (0., "Defeat")):
                w = play(self.text, self.game, [p], win=win, seed=p, limit=30000)
                self.assertEqual((w.ended, w.ignored), ({f"Player {p}": want}, []))

    def test_someone_leaves(self):
        """도중에 나가도 남은 사람은 제 진행을 잇고, 혼자 남으면 이긴다."""
        for when in (1, 40, 90, 130, 400, 1500):        # 시작, 추첨, 싸움, 결과
            w = play(self.text, self.game, [2, 5], win=.9, seed=when, leave={2: when})
            self.assertEqual((w.ended, w.gone, w.ignored), ({"Player 5": "Victory"}, {"Player 2"}, []))
            w = play(self.text, self.game, [3, 4, 6], win={3: 1., 4: 1., 6: 0.}, seed=when, leave={3: when})
            self.assertEqual((w.ended, w.ignored), ({"Player 4": "Victory", "Player 6": "Defeat"}, []))
        w = play(self.text, self.game, [1, 2, 3, 4, 5, 6], win=.8, seed=9, leave={1: 300, 4: 700})
        self.assertEqual((set(w.ended) | w.gone, w.ignored), ({f"Player {p}" for p in range(1, 7)}, []))

    def test_simulator_ignores_dead_slots(self):
        """시험 도구가 게임처럼 무시하는지. 그러지 않으면 위의 시험이 아무 뜻이 없다."""
        put = lambda who: f'Set Deaths("{who}", "Ion Cannon", Set To, 5)'
        make = lambda who: f'Create Unit("{who}", "Terran Marine", 1, "Anywhere")'
        slots = ["Player 1", "Player 2", "Player 3", "Player 8", "Player 9", "Player 12"]
        w = simulate.World(rules.trig(["Player 8"], ["Always()"], [f(s) for s in slots for f in (put, make)]), [1, 3])
        w.leave(3)
        w.step()
        self.assertEqual({k[0] for k in w.deaths}, {"Player 1", "Player 8"})
        self.assertEqual({k[0] for k, v in w.units.items() if v}, {"Player 1", "Player 8"})
        self.assertEqual(len(w.ignored), 8)

    def test_fresh_squad_and_one_phase_per_turn(self):
        seen, wing = [], ("Player 1", self.game["roles"]["wing"]["unit"])

        def watch(w):
            phase = w.deaths.get(("Player 1", rules.COUNTERS["phase"]), 0)
            if phase == rules.FIGHT and (not seen or seen[-1][0] != phase):
                self.assertEqual(len(w.units[wing]), self.game["squad"])
            seen.append((phase, w.now))
        play(self.text, self.game, [1], win=.7, seed=2, watch=watch)
        allowed = {rules.READY, rules.GIFT, rules.WON, rules.FAILED, rules.CHAMPION, rules.OUT}
        for (a, _x), (b, _y) in zip(seen, seen[1:]):
            self.assertTrue(b in (a, a + 1) or b in allowed, (a, b))
            self.assertFalse(b == a and a not in (0, rules.FIGHT, rules.DONE) and a < rules.CHAMPION, f"{a} 에 머문다")

    def test_draw_lands_on_the_number_and_late_stages_are_bosses(self):
        shown, game = [], self.game

        def watch(w):
            if w.deaths.get(("Player 1", rules.COUNTERS["phase"]), 0) == rules.REVEAL + 1:
                spins = [t for _n, _w, t in w.texts if "난이도" in t and "\\r\\n\\x04" not in t]
                level = w.deaths.get(("Player 1", rules.COUNTERS["level"]), 0)
                self.assertTrue(spins[-1].endswith(f"\\x04{level}"), (spins[-1], level))
                shown.append((w.score["Player 1"], w.stock[("Player 1", "gas")], level, w.deaths.get(("Player 1", rules.COUNTERS["boss"]), 0)))
        for seed in range(4):
            play(self.text, game, [1], win=.85, seed=seed, watch=watch)
        top = len(game["levels"]) + 1
        self.assertEqual({s[2] for s in shown}, set(range(1, top + 1)))      # 0 은 곧장 선물로 넘어간다
        self.assertEqual({s[3] for s in shown if s[2] == top}, set(range(1, len(game["bosses"]) + 1)))
        self.assertTrue(all(s[3] == 0 for s in shown if s[2] != top))
        self.assertTrue(all(s[2] == top for s in shown if s[0] >= game["boss_from"]))

    def test_give_up_and_trespass(self):
        wing, did = self.game["roles"]["wing"]["unit"], []

        def watch(w):
            if w.deaths.get(("Player 1", rules.COUNTERS["phase"]), 0) != rules.FIGHT or len(did) > 1:
                return
            if not did:
                w.units[("Player 1", wing)] = ["arena 2"] * 5 + ["start 1"] * 6
            else:
                self.assertEqual(set(w.units[("Player 1", wing)]), {"start 1"})
                w.units[("Player 1", rules.GIVE_UP)] = ["start 1"]
            did.append(w.now)
        w = play(self.text, self.game, [1, 2], win=1., watch=watch)
        self.assertTrue(any("이번 단계를" in t and "포기" in t for _n, _w, t in w.texts))
        self.assertEqual(w.stock[("Player 1", "gas")] < self.game["lives_cap"], True)
        self.assertEqual(w.count("Player 1", rules.GIVE_UP), 0)


class Extend(unittest.TestCase):
    def test_one_more_number_and_boss(self):
        def more(game, data):
            game["levels"].insert(3, {"id": "extra", "weight": 9, "foes": [["shell", 5, "nw"]]})
            game["bosses"].append({"id": "nest", "role": "robot", "at": "se", "weight": 2, "guards": [],
                                   "gimmick": {"kind": "summon", "foe": ["diver", 2], "every": 8, "max": 6}})
            data["levels"]["extra"] = data["bosses"]["nest"] = {"title": "{shell}", "tip": "하나씩."}
        text, game = logic(change=more)
        self.assertEqual(play(text, game, [1, 2], win=1.).ended, {"Player 1": "Victory", "Player 2": "Victory"})
        self.assertIn('"boss 4 1"', text)

    def test_extra_triggers_keep_the_flow(self):
        with open(os.path.join(EX, "extra", "heal.txt"), encoding="utf-8") as f:
            heal = f.read()
        with open(os.path.join(EX, "extra", "swap.txt"), encoding="utf-8") as f:
            heal += rules.SEP + f.read()
        base = play(logic()[0], logic()[1], [1, 2], win=.8, seed=4)
        text, game = logic(extra=heal, text_change={"heal": "회복"}, places=["heal"])
        self.assertIn('"heal 6"', text)
        got = play(text, game, [1, 2], win=.8, seed=4)
        self.assertEqual((got.ended, got.now, got.score), (base.ended, base.now, base.score))
        self.assertGreater(got.stock[("Player 1", "ore")], base.stock[("Player 1", "ore")])

    def test_unknown_labels(self):
        for bad in ("Trigger({{people}}){\nConditions:\n\tBring({{nope}});\n\nActions:\n}",
                    "Trigger({{people}}){\nConditions:\n\tBring({{arena}});\n\nActions:\n}"):
            with self.assertRaisesRegex(ValueError, "모르는 이름표"):
                logic(extra=bad)


class Refuse(unittest.TestCase):
    """망친 설계는 까닭과 고칠 방향을 달고 거절된다."""

    def broken(self, edit=None, ground=None, text=None, source=FIRST, quick=True, seeds=5):
        with tempfile.TemporaryDirectory() as tmp:
            here = os.path.join(tmp, "d")
            shutil.copytree(os.path.dirname(source), here)
            for name, change in (("design.json", edit), ("text.json", text)):
                data = recipe.load(os.path.join(here, name))
                if change:
                    change(data)
                with open(os.path.join(here, name), "w", encoding="utf-8") as f:
                    json.dump(data, f)
            if ground:
                file = os.path.join(here, "ground.py")
                with open(file, encoding="utf-8") as f:
                    src = f.read()
                new = ground(src)
                self.assertNotEqual(src, new)
                with open(file, "w", encoding="utf-8") as f:
                    f.write(new)
            out = os.path.join(tmp, "x.scx")
            try:
                with self.assertRaises(ValueError) as got:
                    recipe.build(out, os.path.join(here, "design.json"), STATS, quick=quick, seeds=seeds)
                self.assertFalse(os.path.exists(out))
            finally:
                self.assertEqual([n for n in os.listdir(tmp) if n != "d"], [])
            return str(got.exception)

    def test_no_design(self):
        got = subprocess.run(["python3", os.path.join(HERE, "recipe.py"), "x.scx"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(got.returncode, 2)
        self.assertIn("설계하는 순서", got.stderr)

    def test_core_of_the_game(self):
        self.assertIn("기믹이 한 가지뿐", self.broken(lambda d: [b.update(gimmick={"kind": "touch", "size": 3}) for b in d["bosses"]]))
        self.assertIn("5~20개", self.broken(lambda d: d.update(levels=d["levels"][:3])))
        self.assertIn("6~11", self.broken(lambda d: d.update(squad=12)))
        self.assertIn("조합이", self.broken(lambda d: [x.update(foes=[["rifle", 9, "spread"]]) for x in d["levels"]]))
        self.assertIn("모르는 값", self.broken(lambda d: d.update(squad_growth=2)))
        self.assertIn("boss_from", self.broken(lambda d: d.update(boss_from=30)))

    def test_values_that_would_be_lost(self):
        """조용히 버려질 칸과, 저장된 맵이 설계와 다른 값을 잡는다."""
        self.assertIn("levels.rifles: 모르는 칸 hp", self.broken(lambda d: d["levels"][0].update(hp=90)))
        self.assertIn("roles.tank.stats: 모르는 칸 damage", self.broken(lambda d: d["roles"]["tank"]["stats"].update(damage=90)))
        real = recipe.set_units

        def twice(cli, draft, game, ids, *rest):
            real(cli, draft, game, ids, *rest)
            cli.edit("unitdef", "set", draft, str(ids["tank"]), "--hp", "321")
        recipe.set_units = twice
        try:
            self.assertIn("roles.tank 의 hp: 설계 700, 맵 321", self.broken(lambda d: d.update(players=1)))
        finally:
            recipe.set_units = real

    def test_problems_come_together(self):
        got = self.broken(lambda d: d["roles"]["rifle"].update(unit="Terran Medic"), text=lambda t: t.pop("won"))
        self.assertIn("위협이 되지", got)
        self.assertIn("글 칸 won", got)

    def test_keep_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, real = os.path.join(tmp, "x.scx"), check.land
            check.land = lambda *a: [("땅", "고치기")]
            try:
                with self.assertRaises(recipe.Refused):
                    recipe.build(out, FIRST, STATS, quick=True, changes={"players": 1}, keep=True)
            finally:
                check.land = real
            self.assertEqual(os.listdir(tmp), ["x-REJECTED.scx"])

    def test_values_in_dead_slots(self):
        extra = 'Trigger("Player 8"){\nConditions:\n\tAlways();\n\nActions:\n\tSet Deaths("Player 10", "Ion Cannon", Set To, 1);\n}'
        text, game = logic(extra=extra)
        self.assertIn("Set Deaths(Player 10)", str(check.flow(text, game)))

    def test_colors(self):
        self.assertIn("이기는 조건에 초록", self.broken(text=lambda t: t.update(objectives="\u0003제목\u0002 20단계면 승리")))
        self.assertIn("글 won 에 색이 없습니다", self.broken(text=lambda t: t.update(won="다음 단계로 갑니다")))
        self.assertIn("쓰지 않는 색 \\u001f", self.broken(text=lambda t: t.update(stars="\u001f별 {stars}")))

    def test_words(self):
        self.assertIn("won", self.broken(text=lambda t: t.pop("won")))
        self.assertIn("번역투", self.broken(text=lambda t: t.update(won="당신은 승리하였습니다")))
        self.assertIn("조사를 괄호로", self.broken(text=lambda t: t.update(won="보스을(를) 잡음")))
        self.assertIn("모르는 자리표", self.broken(text=lambda t: t.update(won="{boss}")))

    def test_unit_names_are_what_players_say(self):
        """이름을 모르는 유닛은 적으라고 알려 주고, 데이터의 영어 이름이 글에 남으면 거절한다."""
        real = words.nicknames
        words.nicknames = lambda: {k: v for k, v in real().items() if "Duke" not in k}
        try:
            self.assertIn("roles.tank: Edmund Duke (Tank Mode) 을 부르는 이름을 모릅니다", self.broken())
        finally:
            words.nicknames = real
        self.assertIn("영어 유닛 이름", self.broken(text=lambda t: t.update(won="Edmund Duke (Tank Mode) 처치!")))
        self.assertIn("영어 유닛 이름", self.broken(text=lambda t: t.update(unit_names={"rifle": "Terran Marine"})))

    def test_units(self):
        for role, unit, why in (("wing", "Protoss Interceptor", "딸린 유닛"), ("wing", "Zerg Guardian", "공중을 못"),
                                ("wing", "Terran Marine", "날지 못"), ("rifle", "Terran Medic", "위협이 되지"),
                                ("rifle", "Protoss Photon Cannon", "움직이지 못"), ("rifle", "Terran Goliath", "같은 유닛")):
            self.assertIn(why, self.broken(lambda d: d["roles"][role].update(unit=unit)))

    def test_cut_road(self):
        got = self.broken(ground=lambda s: s.replace("seed=2)\n", "seed=2)\n    land = cut(land, path([(1, 17), (39, 17)], 9))\n"))
        self.assertIn("걸어갈 수 없습니다", got)

    def test_home_must_be_flat(self):
        self.assertRegex(self.broken(ground=lambda s: s.replace("(6, 52)", "(22, 50)")), r"HOME 을 \(\d+, \d+\)")

    def test_plain_square(self):
        grid = [[8 <= x < 72 and 8 <= y < 72 for x in range(160)] for y in range(160)]
        ground = types.SimpleNamespace(spots={"a": (6, 6), "b": (14, 14)}, start=(34, 34), layers=[("Dirt", None), ("Crags", None)])
        got = " ".join(why for why, _fix in check.land(grid, ground, 7))
        self.assertIn("거의 네모", got)
        self.assertIn("바닥이 두 가지", got)
        self.assertNotIn("걸어갈 수 없습니다", got)

    def test_too_easy_and_impossible(self):
        def scale(k):
            def edit(d):
                for x in d["levels"] + d["bosses"]:
                    for f in x.get("foes", x.get("guards", [])):
                        f[1] = max(1, min(40, int(f[1] * k)))
            return edit
        self.assertIn("어택땅만", self.broken(scale(.3), quick=False, seeds=2))
        self.assertIn("못 깨는 번호", self.broken(scale(2.6), quick=False, seeds=2))


class Maps(unittest.TestCase):
    def make(self, tmp, name, design=FIRST, **kw):
        out = os.path.join(tmp, name)
        recipe.build(out, design, STATS, quick=True, **kw)
        cli = scmap.Cli(out)
        self.assertTrue(cli.roundtrip())
        return cli

    def test_every_word_comes_from_the_design(self):
        """글을 모두 표시로 바꾸면 맵에 한글이 하나도 남지 않는다."""
        with tempfile.TemporaryDirectory() as tmp:
            here = os.path.join(tmp, "d")
            shutil.copytree(os.path.dirname(FIRST), here)
            data = recipe.load(os.path.join(here, "text.json"))
            count = [0]

            def mark(v):
                if isinstance(v, dict):
                    return {k: mark(x) for k, x in v.items()}
                if isinstance(v, list):
                    return [mark(x) for x in v]
                count[0] += 1
                return "".join(c for c in v if ord(c) < 32 and c != "\n") + f"ZZ{count[0]}"      # 색은 남긴다
            data = mark(data)
            data["unit_names"] = {r: f"UU{r}" for r in recipe.load(FIRST)["roles"]}
            with open(os.path.join(here, "text.json"), "w", encoding="utf-8") as f:
                json.dump(data, f)
            cli = self.make(tmp, "m.scx", os.path.join(here, "design.json"), changes={"players": 2})
            blob = cli.trigger_text() + cli.run("string", "list", cli.path)
            self.assertIn("ZZ1", blob)
            left = [s for s in re.findall(r"[^\n]*[가-힣][^\n]*", cli.trigger_text())]
            self.assertEqual(left, [])

    def test_wing_keeps_its_own_skills(self):
        """바꾼 편대가 원래 쓰는 기술은 열려 있고, 클로킹만 까닭이 있어 막는다."""
        with tempfile.TemporaryDirectory() as tmp:
            for unit, tech, is_open in (("Norad II (Battlecruiser)", 8, True), ("Danimoth (Arbiter)", 21, True), ("Tom Kazansky (Wraith)", 9, False)):
                cli = self.make(tmp, f"{tech}.scx", changes={"units": {"wing": unit}, "players": 1})
                got = cli.run("tech", "get", cli.path, str(tech))
                self.assertEqual(bool(re.search(r"연구 완료 *: 1\b", got)), is_open, got)

    def test_extra_things_are_in_the_map(self):
        with open(os.path.join(EX, "extra", "heal.txt"), encoding="utf-8") as f:
            heal = f.read()
        with tempfile.TemporaryDirectory() as tmp:
            cli = self.make(tmp, "x.scx", changes={"players": 2}, extra_triggers=heal,
                            extra_objects=recipe.load(os.path.join(EX, "extra", "heal.json")), extra_text=recipe.load(os.path.join(EX, "extra", "heal-text.json")))
            self.assertEqual(sum(u["type_name"] == "Terran Beacon" for u in cli.units()), 2)
            for name in ('"heal 1"', '"heal 2"', "회복했습니다"):
                self.assertIn(name, cli.trigger_text())

    def test_two_designs_do_not_look_alike(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = self.make(tmp, "a.scx"), self.make(tmp, "b.scx", SECOND)
            for cli in (a, b):              # 맵에 든 글 전부에 영어 유닛 이름이 없다
                self.assertNotRegex(cli.run("string", "list", cli.path), words.ENGLISH)
            spots = [{(u["type_name"], u["x"], u["y"]) for u in c.units() if u["type_name"] != "Map Revealer"} for c in (a, b)]
            self.assertEqual(spots[0] & spots[1], set())

    def test_buildings_do_not_overlap(self):
        wide = {v["name"]: (v["place_w"] * 32, v["place_h"] * 32) for v in STATS.values()}
        with tempfile.TemporaryDirectory() as tmp:
            for i, (design, unit) in enumerate(((FIRST, None), (SECOND, None), (SECOND, "Terran Battlecruiser"), (FIRST, "Protoss Arbiter"))):
                change = {"units": {"wing": unit}} if unit else {}
                got = [u for u in self.make(tmp, f"{i}.scx", design, changes={"players": 1, **change}).units()
                       if u["owner"] in (0, 1) and u["type_name"] not in ("Map Revealer", "Start Location")]
                self.assertGreaterEqual(len(got), 2)
                for a in got:
                    for b in got:
                        if a is not b:
                            (aw, ah), (bw, bh) = wide[a["type_name"]], wide[b["type_name"]]
                            self.assertTrue(abs(a["x"] - b["x"]) * 2 >= aw + bw or abs(a["y"] - b["y"]) * 2 >= ah + bh, (a, b))

    def test_all_arenas_are_the_same(self):
        ground = kit.Ground(os.path.join(EX, "two-pools", "ground.py"), 6)
        with tempfile.TemporaryDirectory() as tmp:
            cli = self.make(tmp, "a.scx")
            tiles = [cli.tiles(*ground.origin(p), ground.w, ground.h) for p in range(1, 7)]
            self.assertTrue(all(t == tiles[0] for t in tiles))


if __name__ == "__main__":
    unittest.main()
