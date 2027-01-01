"""python3 -m unittest test_recipe -v   (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)

나눠 돌릴 수 있다: python3 -m unittest test_recipe.Flow
Flow     트리거 글을 simulate.py 로 돌려 진행을 본다. 맵을 만들지 않아 빠르다.
Phrases  사용자가 할 법한 말이 설계만 고쳐서 되는지 본다.
Refuse   망친 설계가 까닭과 함께 거절되고, 취향은 알려 주기만 하는지 본다.
Maps     실제로 맵을 만들어 다시 읽는다. 하나에 10초쯤 걸린다.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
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
POOLS, LAKE, STATION, SKY = (os.path.join(EX, d, "design.json") for d in ("two-pools", "ring-lake", "station", "scourge-sky"))
STATS = recipe.unit_stats()


def logic(design=POOLS, extra="", change=None, more_text=None, places=()):
    """(트리거 글, 설계). change(설계, 글) 는 읽은 것을 고친다."""
    game, ground, data, _ids, _notes = recipe.read_design(design, STATS)
    if change:
        change(game, data)
    data["extra"] = more_text or {}
    return rules.build(game, words.Text(data, game), ground, extra, places), game


def play(made, present, **kw):
    text, game = made
    wings = [game["roles"][r]["unit"] for r, _n in game["squad"]]
    return simulate.play(text, wings, rules.NEST, rules.COUNTERS, rules.beats(game)["FIGHT"], present, **kw)


def value(w, p, key):
    return w.deaths.get((f"Player {p}", rules.COUNTERS[key]), 0)


class Flow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pools, cls.station, cls.sky = logic(), logic(STATION), logic(SKY)

    def test_first_wins_and_the_rest_lose(self):
        for late in (False, True):
            w = play(self.pools, [1, 3, 4], win={1: .8, 3: 1., 4: 0.}, seed=3, late=late)
            self.assertEqual(w.ended, {"Player 1": "Defeat", "Player 3": "Victory", "Player 4": "Defeat"})
        late = [play(self.pools, [1, 2], win=.95, seed=s) for s in range(6)]
        self.assertTrue(all("Victory" in w.ended.values() for w in late))      # 2초 안에 같이 깨면 둘 다 이긴다
        self.assertTrue(any("다른 사람이 먼저" in t for w in late for _n, _who, t in w.texts))

    def test_all_wait_and_win_together(self):
        w = play(self.station, [1, 2, 4], win={1: 1., 2: .85, 4: 0.}, seed=2)
        self.assertEqual(w.ended, {"Player 1": "Victory", "Player 2": "Victory", "Player 4": "Defeat"})

    def test_team_shares_stages_and_lives(self):
        w = play(self.sky, [1, 2, 3], win=1.)
        self.assertEqual(set(w.ended.values()), {"Victory"})
        fights = sum("버텼습니다" in t and "팀" not in t for _n, _who, t in w.texts)
        self.assertLessEqual(fights, self.sky[1]["goal"] + 2)      # 셋이 합쳐서 센다. 같은 때 끝난 싸움만 더 있을 수 있다
        w = play(self.sky, [1, 3], win=0.)
        self.assertEqual(w.ended, {"Player 1": "Defeat", "Player 3": "Defeat"})

    def test_any_seat_alone(self):
        """빈자리가 어디든 혼자 끝까지 간다. 게임이 무시할 자리에는 아무것도 쓰지 않는다."""
        for made in (self.pools, self.station, self.sky):
            for p in range(1, made[1]["players"] + 1):
                for win, want in ((1., "Victory"), (0., "Defeat")):
                    w = play(made, [p], win=win, seed=p)
                    self.assertEqual((w.ended, w.ignored), ({f"Player {p}": want}, []))

    def test_someone_leaves(self):
        """도중에 나가도 남은 사람은 제 진행을 잇는다."""
        for when in (1, 40, 90, 400, 1500):
            w = play(self.pools, [2, 5], win=.9, seed=when, leave={2: when})
            self.assertEqual((w.ended, w.ignored), ({"Player 5": "Victory"}, []))
            w = play(self.station, [1, 3, 4], win={1: 1., 3: 1., 4: 1.}, seed=when, leave={3: when})
            self.assertEqual((w.ended, w.ignored), ({"Player 1": "Victory", "Player 4": "Victory"}, []))
            w = play(self.sky, [1, 2], win=1., seed=when, leave={1: when})
            self.assertEqual((w.ended, w.ignored), ({"Player 2": "Victory"}, []))
        # 다 깨고 기다리던 사람이 나가도 남은 사람이 멈추지 않는다
        w = play(self.station, [1, 2], win={1: 1., 2: .6}, seed=1, leave={1: 5000})
        self.assertIn("Player 2", w.ended)

    def test_last_one_standing(self):
        w = play(self.pools, [1, 2], win={1: .7, 2: 0.}, seed=1)
        self.assertEqual(w.ended, {"Player 1": "Victory", "Player 2": "Defeat"})
        self.assertTrue(any("탈락해서" in t for _n, who, t in w.texts if who == "Player 1"))
        w = play(logic(change=lambda g, _t: g["rules"].update(last_one="play")), [1, 2], win={1: 1., 2: 0.}, seed=1)
        self.assertGreater(w.score["Player 1"], self.pools[1]["goal"])

    def test_simulator_ignores_dead_slots(self):
        """시험 도구가 게임처럼 무시하는지. 그러지 않으면 위의 시험이 아무 뜻이 없다."""
        put = lambda who: f'Set Deaths("{who}", "Ion Cannon", Set To, 5)'
        make = lambda who: f'Create Unit("{who}", "Terran Marine", 1, "Anywhere")'
        slots = ["Player 1", "Player 2", "Player 3", "Player 8", "Player 9", "Player 12"]
        w = simulate.World(rules.trig(["Player 8"], ["Always()"], [f(s) for s in slots for f in (put, make)]), [1, 3])
        w.leave(3)
        w.step()
        self.assertEqual({k[0] for k in w.deaths}, {"Player 1", "Player 8"})
        self.assertEqual(len(w.ignored), 8)

    def test_one_phase_per_turn(self):
        for made in (self.pools, self.station):
            seen, fight = [], rules.beats(made[1])["FIGHT"]
            play(made, [1], win=.8, seed=2, watch=lambda w: seen.append(value(w, 1, "phase")))
            jumps = {rules.READY, rules.GIFT, rules.WON, rules.FAILED, rules.CHAMPION, rules.OUT}
            for a, b in zip(seen, seen[1:]):
                self.assertTrue(b in (a, a + 1) or b in jumps, (a, b))
                self.assertFalse(b == a and a not in (0, fight, rules.WAIT) and a < rules.OUT, f"{a} 에 머문다")

    def test_draw_lands_on_the_number(self):
        shown, game = [], self.pools[1]

        def watch(w):
            if value(w, 1, "phase") == rules.beats(game)["REVEAL"] + 1:
                spins = [t for _n, _w, t in w.texts if "난이도" in t and "\\r\\n\\x04" not in t]
                self.assertTrue(spins[-1].endswith(f"\\x04{value(w, 1, 'level')}"))
                shown.append((w.score["Player 1"], value(w, 1, "level"), value(w, 1, "boss")))
        for seed in range(4):
            play(self.pools, [1], win=.85, seed=seed, watch=watch)
        top = len(game["levels"]) + 1
        self.assertEqual({s[1] for s in shown}, set(range(1, top + 1)))
        self.assertEqual({s[2] for s in shown if s[1] == top}, set(range(1, len(game["bosses"]) + 1)))
        self.assertTrue(all(s[1] == top for s in shown if s[0] >= game["rules"]["boss_from"]))

    def test_listed_and_not_repeated(self):
        for made, listed in ((self.station, True), (self.sky, False)):
            game, seen = made[1], []

            def watch(w):
                if value(w, 1, "phase") == rules.beats(game)["SPAWN"]:
                    seen.append((w.score["Player 1"], value(w, 1, "level"), value(w, 1, "boss")))
            play(made, [1], win=.8, seed=4, watch=watch)
            if listed:
                ids = [x["id"] for x in game["levels"]] + [game["bosses"][0]["id"]]
                for stage, level, boss in seen:
                    self.assertEqual(ids[level - 1], game["rules"]["order"][stage - 1])
                    self.assertEqual(boss, int(level == len(ids)))
            else:
                self.assertTrue(all(a[1] != b[1] for a, b in zip(seen, seen[1:])))

    def test_fleet_carries_over_and_grows(self):
        game, wing, sizes = self.station[1], "Terran Wraith", []

        def watch(w):
            phase = value(w, 1, "phase")
            if phase == rules.beats(game)["FIGHT"] and value(w, 1, "time") == 5:
                fleet = w.units[("Player 1", wing)]
                sizes.append(len(fleet))
                if len(sizes) == 1:
                    del fleet[4:]                # 다섯이 죽는다
        play(self.station, [1], win=1., watch=watch)
        self.assertEqual(sizes[:3], [9, 4, 5])      # 죽은 것은 안 돌아오고 2구역 보상으로 하나 는다
        w_sizes = []
        play(self.pools, [1], win=1., watch=lambda w: w_sizes.append(len(w.units[("Player 1", "Zerg Mutalisk")])) if value(w, 1, "time") == 5 else None)
        self.assertEqual(set(w_sizes), {11})

    def test_waves_target_survive_limit(self):
        made, now = self.station, rules.beats(self.station[1])["FIGHT"]
        ends = {}

        def watch(w):
            if value(w, 1, "phase") == now:
                ends[value(w, 1, "level")] = value(w, 1, "time")
            if value(w, 1, "phase") == rules.WON + 1:
                self.assertEqual(sum(len(v) for (who, _u), v in w.units.items() if who == "Player 8"), 0)     # 남은 적을 치운다
        play(made, [1], win=1., watch=watch)
        self.assertGreaterEqual(ends[5], rules.turns(35) - 1)       # 다 잡아도 시간이 될 때까지 버틴다
        w = simulate.World(made[0], [1])
        w.units[("Player 1", rules.NEST)] = ["start 1"]
        for _ in range(4000):                    # 아무도 안 죽는 싸움. 순찰을 치우고 대공포만 부순다
            w.step()
            if value(w, 1, "phase") == now:
                guns = w.units.get(("Player 8", "Terran Missile Turret"), [])
                if value(w, 1, "level") == 2 and value(w, 1, "time") == 30:
                    guns.clear()
                    self.assertTrue(w.units[("Player 8", "Terran Marine")])
                elif value(w, 1, "level") == 1:
                    w.units[("Player 8", "Terran Marine")] = []
            if value(w, 1, "level") == 3:
                break
        self.assertEqual(value(w, 1, "level"), 3)
        made = logic(STATION, change=lambda g, _t: g["rules"].update(order=["sniper"]))
        w = play(made, [1], hold=10 ** 6, limit=2500)         # 못 잡고 시간이 지난다
        self.assertTrue(any("시간이 다" in t for _n, _w, t in w.texts))
        self.assertEqual(w.stock[("Player 1", "gas")] < made[1]["lives"], True)

    def test_give_up_and_trespass(self):
        wing, did, now = "Zerg Mutalisk", [], rules.beats(self.pools[1])["FIGHT"]

        def watch(w):
            if value(w, 1, "phase") != now or len(did) > 1:
                return
            if not did:
                w.units[("Player 1", wing)] = ["arena 2"] * 5 + ["start 1"] * 6
            else:
                self.assertEqual(set(w.units[("Player 1", wing)]), {"start 1"})
                w.units[("Player 1", rules.GIVE_UP)] = ["start 1"]
            did.append(w.now)
        w = play(self.pools, [1, 2], win=1., watch=watch)
        self.assertTrue(any("이번 단계를" in t and "포기" in t for _n, _w, t in w.texts))


class Extend(unittest.TestCase):
    def test_extra_triggers_keep_the_flow(self):
        parts = []
        for name in ("heal.txt", "swap.txt"):
            with open(os.path.join(EX, "extra", name), encoding="utf-8") as f:
                parts.append(f.read())
        extra = rules.SEP.join(parts)
        base = play(logic(), [1, 2], win=.85, seed=4)
        made = logic(extra=extra, more_text={"heal": "회복"}, places=["heal"])
        self.assertIn('"heal 6"', made[0])
        got = play(made, [1, 2], win=.85, seed=4)
        self.assertEqual((got.ended, got.now, got.score), (base.ended, base.now, base.score))
        self.assertGreater(got.stock[("Player 1", "ore")], base.stock[("Player 1", "ore")])

    def test_unknown_labels(self):
        for bad in ("{{people}}){\nConditions:\n\tBring({{nope}}", "{{people}}){\nConditions:\n\tBring({{arena}}"):
            with self.assertRaisesRegex(ValueError, "모르는 이름표"):
                logic(extra=f"Trigger({bad});\n\nActions:\n}}")

    def test_values_in_dead_slots(self):
        text, game = logic(extra='Trigger("Player 8"){\nConditions:\n\tAlways();\n\nActions:\n\tSet Deaths("Player 10", "Ion Cannon", Set To, 1);\n}')
        self.assertIn("Set Deaths(Player 10)", str(check.flow(text, game)))


def level(i, **kw):
    return lambda g, _t: g["levels"][i].update(kw)



# 말: 설계에서 고칠 것. 코드는 그대로다
PHRASES = {
    "보스 없이 졸병만": lambda g, t: (g.update(bosses=[], boss_weight=0), g["rules"].update(boss_from=None, lives_cap=None), t.update(bosses={})),
    "마지막에 보스 하나만": lambda g, t: g["rules"].update(boss_from=20, lives_cap=None),
    "두 군데서 한꺼번에 오게": level(0, foes=[{"role": "rifle", "count": 10, "at": ["w", "e"]}]),
    "거의 다 잡으면 또 나오게": lambda g, t: (level(0, foes=[["rifle", 10, "w"], {"role": "rifle", "count": 10, "at": "e", "after": {"left": 2}}])(g, t), t.update(wave="또 옵니다")),
    "5단계짜리 짧은 맵": lambda g, t: (g.update(goal=5), g["rules"].update(boss_from=5)),
    "룰렛 말고 1단계부터 순서대로": lambda g, t: (g.update(gift=None, stars=0), g["rules"].update(order=[x["id"] for x in g["levels"]] + ["tank"], spin="none", boss_from=None, lives_cap=None)),
    "뮤탈에 스커지 섞고 24마리로": lambda g, t: (g["roles"].update(bomb={"unit": "Zerg Scourge"}), g["roles"].pop("diver"), g.update(squad=[["wing", 16], ["bomb", 8]]),
                                       level(5, foes=[["rifle", 20, "spread"]])(g, t), t["levels"].update(divers={"title": "{rifle}", "tip": "많습니다."}), t["briefing"].__setitem__(0, "뮤탈로 싸웁니다.")),
    "살아남은 애들로 이어서, 깰 때마다 한 마리씩 늘게": lambda g, t: (g["rules"].update(refill="keep"), [x.update(reward={"squad": 1}) for x in g["levels"]], t.update(gain_squad="{wing} +{count}")),
    "목숨을 같이 쓰는 협동으로": lambda g, t: g["rules"].update(finish="team"),
    "보스가 순간이동하면서 부하도 부르게": lambda g, t: (g["bosses"][2].update(gimmicks=[{"kind": "blink", "every": 8}, {"kind": "summon", "foe": ["diver", 2], "every": 9, "max": 6}]), t.update(summon="{diver} 추가")),
    "마린만 잔뜩 나오는 뭉치기 연습 맵": lambda g, t: (g.update(bosses=[], boss_weight=0, levels=[{"id": f"m{n}", "weight": 5, "foes": [["rifle", n, "spread"]]} for n in (16, 24, 32, 40)]),
                                         g["rules"].update(boss_from=None, lives_cap=None), t.update(bosses={}, levels={f"m{n}": {"title": "{rifle}", "tip": "뭉쳐서 치세요."} for n in (16, 24, 32, 40)})),
    "업그레이드도 포기 버튼도 없이, 1분 버티기로": lambda g, t: (g.update(upgrades=None), g["rules"].update(give_up=False), [x.update(win={"kind": "survive", "seconds": 60}) for x in g["levels"]], t.update(left="{seconds}초")),
}


class Phrases(unittest.TestCase):
    def test_every_phrase_needs_only_the_design(self):
        ground = kit.Ground(os.path.join(EX, "two-pools", "ground.py"), 6)
        for say, change in PHRASES.items():
            with self.subTest(say):
                game, text = recipe.load(POOLS), recipe.load(os.path.join(EX, "two-pools", "text.json"))
                change(game, text)
                self.assertEqual(check.design(game, ground.spots)[0], [])
                ids, bad = recipe.resolve(game, STATS)
                self.assertEqual(bad + recipe.more_faults(game, ids, STATS) + words.problems(text, game)[0], [])
                made = rules.build(game, words.Text(text, game), ground)
                self.assertEqual(check.flow(made, game), [])


class Refuse(unittest.TestCase):
    """못 노는 설계는 까닭과 고칠 방향을 달고 거절된다."""

    def broken(self, edit=None, ground=None, text=None, source=POOLS, quick=True, fine=False, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            here = os.path.join(tmp, "d")
            shutil.copytree(os.path.dirname(source), here)
            for name, change in (("design.json", edit), ("text.json", text)):
                data = recipe.load(os.path.join(here, name))
                if name == "design.json":
                    data["bend"] = {"similar": "시험이라 예시를 고쳐 쓴다"}
                    data["players"] = 1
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
            if fine:
                return str(recipe.build(out, os.path.join(here, "design.json"), STATS, quick=quick, **kw)["notes"])
            with self.assertRaises(ValueError) as got:
                recipe.build(out, os.path.join(here, "design.json"), STATS, quick=quick, **kw)
            self.assertEqual([n for n in os.listdir(tmp) if n != "d"], [])
            return str(got.exception)

    def test_no_design(self):
        got = subprocess.run(["python3", os.path.join(HERE, "recipe.py"), "x.scx"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(got.returncode, 2)
        self.assertIn("NOTES.md", got.stderr)

    def test_nothing_is_decided_silently(self):
        got = self.broken(lambda d: [d.pop(k) for k in ("difficulty", "stars", "gift", "sounds")])
        for key in ("difficulty", "stars", "gift", "sounds"):
            self.assertIn(f"{key} 를 안 정했습니다", got)
        got = self.broken(lambda d: [d["rules"].pop(k) for k in ("finish", "view", "refill")] + [d["roles"]["rifle"].pop("move")])
        for key in ("finish", "view", "refill"):
            self.assertIn(f"rules.{key} 를 안 정했습니다", got)

    def test_same_as_an_example(self):
        self.assertIn("거의 같습니다", self.broken(lambda d: d.pop("bend")))
        for a in (POOLS, LAKE, STATION, SKY):        # 예시끼리는 닮지 않았다
            recipe.read_design(a, STATS)
        self.assertIn("거의 같습니다", self.broken(lambda d: (d.pop("bend"), d.update(goal=9, levels=d["levels"][:3])), text=lambda t: t.update(levels={k: t["levels"][k] for k in list(t["levels"])[:3]})))

    def test_values_that_would_be_lost(self):
        """조용히 버려질 칸과, 저장된 맵이 설계와 다른 값을 잡는다."""
        self.assertIn("levels.rifles: 모르는 칸 hp", self.broken(lambda d: d["levels"][0].update(hp=90)))
        self.assertIn("roles.tank.stats.range", self.broken(lambda d: d["roles"]["tank"]["stats"].update(range=9)))
        # 뮤탈과 쿠쿨자처럼 무기가 다르면 되고, 같은 무기를 쓰는 둘에 다른 값을 적으면 거절한다
        share = next((a, b) for a in STATS for b in STATS if a < b and recipe.guns(STATS, int(a)) & recipe.guns(STATS, int(b)))
        names = [STATS[k]["name"] for k in share]
        game = {"roles": {"a": {"unit": names[0], "stats": {"damage": 9}}, "b": {"unit": names[1]}}, "sounds": {}, "rules": {}}
        self.assertIn("같은 무기", str(recipe.more_faults(game, {"a": int(share[0]), "b": int(share[1])}, STATS)))
        real = recipe.set_units

        def twice(cli, draft, game, ids, *rest):
            real(cli, draft, game, ids, *rest)
            cli.edit("unitdef", "set", draft, str(ids["tank"]), "--hp", "321")
        recipe.set_units = twice
        try:
            self.assertIn("roles.tank 의 hp: 설계 700, 맵 321", self.broken())
        finally:
            recipe.set_units = real

    def test_problems_come_together(self):
        got = self.broken(lambda d: d["roles"]["rifle"].update(unit="Terran Medic"), text=lambda t: t.pop("won"))
        self.assertIn("위협이 되지", got)
        self.assertIn("글 칸 won", got)

    def test_keep_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, real = os.path.join(tmp, "x.scx"), check.land
            check.land = lambda *a: ([("땅", "고치기")], [])
            try:
                with self.assertRaises(recipe.Refused):
                    recipe.build(out, POOLS, STATS, quick=True, changes={"players": 1}, keep=True)
            finally:
                check.land = real
            self.assertEqual(os.listdir(tmp), ["x-REJECTED.scx"])

    def test_words(self):
        self.assertIn("조사를 괄호로", self.broken(text=lambda t: t.update(won="보스을(를) 잡음")))
        self.assertIn("모르는 자리표", self.broken(text=lambda t: t.update(won="{boss}")))
        self.assertIn("영어 유닛 이름", self.broken(text=lambda t: t.update(won="Edmund Duke (Tank Mode) 처치!")))
        real = words.nicknames
        words.nicknames = lambda: {k: v for k, v in real().items() if "Duke" not in k}
        try:
            self.assertIn("부르는 이름을 모릅니다", self.broken())
        finally:
            words.nicknames = real

    def test_taste_is_only_told(self):
        """말투, 색, 큰 편대, 보스가 없는 것은 거절하지 않고 알린다."""
        got = self.broken(lambda d: (d.update(squad=[["wing", 14]])), text=lambda t: t.update(won="당신은 승리하였습니다", lost="\u001f전멸"), fine=True)
        for part in ("번역투", "잘 안 쓰는 색", "색이 없습니다", "편대가 14기"):
            self.assertIn(part, got)

    def test_units(self):
        for role, unit, why in (("wing", "Protoss Interceptor", "딸린 유닛"), ("rifle", "Protoss Observer", "이미 씁니다"), ("hawk", "Protoss Scout", ""),
                                ("wing", "Zerg Guardian", "때리지 못합니다"), ("wing", "Terran Marine", "날지 못"), ("wing", "Zerg Scourge", "부딪치면"),
                                ("rifle", "Protoss Photon Cannon", "움직이지 못"), ("rifle", "Terran Goliath", "같은 유닛")):
            if why:
                self.assertIn(why, self.broken(lambda d: d["roles"][role].update(unit=unit)))

    def test_cloak_needs_eyes(self):
        def wraith(d):
            d["roles"]["wing"]["unit"], d["roles"]["hawk"]["unit"], d["rules"]["cloak"] = "Terran Wraith", "Protoss Scout", True
        self.assertIn("탐지하는 적이 없는 싸움", self.broken(wraith))

    def test_missing_sound(self):
        self.assertIn("게임에", self.broken(lambda d: d["sounds"].update(tick="sound\\Misc\\NoSuch.wav")))

    def test_ground(self):
        cut = self.broken(ground=lambda s: s.replace("seed=2)\n", "seed=2)\n    land = cut(land, path([(1, 17), (39, 17)], 9))\n"))
        self.assertIn("걸어갈 수 없습니다", cut)
        self.assertRegex(self.broken(ground=lambda s: s.replace("(6, 52)", "(22, 50)")), r"HOME 을 \(\d+, \d+\)")
        self.assertIn("바닥이 한 가지", self.broken(ground=lambda s: re.sub(r'join\(land, home\)\),.*\]', 'join(land, home))]', s, flags=re.S)))
        # 제자리를 지키는 적만 있으면 길이 끊겨도 된다
        self.broken(lambda d: [s.update(move="hold") for r, s in d["roles"].items() if r != "wing" and s["move"] == "roam"],
                    ground=lambda s: s.replace("seed=2)\n", "seed=2)\n    land = cut(land, path([(1, 18), (39, 18)], 6))\n"), fine=True)

    def test_difficulty(self):
        def scale(k):
            def edit(d):
                for x in d["levels"] + d["bosses"]:
                    for f in x.get("foes", x.get("guards", [])):
                        f[1] = max(1, min(60, int(f[1] * k)))
            return edit
        easy = self.broken(scale(.3), quick=False, seeds=2)
        self.assertIn("difficulty", easy)
        self.assertIn("어택땅만", easy)
        self.assertIn("못 깨는 번호", self.broken(scale(2.6), quick=False, seeds=2))
        self.assertIn("아주 쉬움", self.broken(lambda d: d.update(difficulty="아주 쉬움"), quick=False, seeds=2))


class Maps(unittest.TestCase):
    def make(self, tmp, name, design=POOLS, **kw):
        out = os.path.join(tmp, name)
        recipe.build(out, design, STATS, quick=True, **kw)
        cli = scmap.Cli(out)
        self.assertTrue(cli.roundtrip())
        return cli

    def test_every_word_comes_from_the_design(self):
        """글을 모두 표시로 바꾸면 맵에 한글이 하나도 남지 않는다."""
        with tempfile.TemporaryDirectory() as tmp:
            for n, source in enumerate((POOLS, STATION)):
                here = os.path.join(tmp, f"d{n}")
                shutil.copytree(os.path.dirname(source), here)
                data, count = recipe.load(os.path.join(here, "text.json")), [0]

                def mark(v):
                    if isinstance(v, dict):
                        return {k: mark(x) for k, x in v.items()}
                    if isinstance(v, list):
                        return [mark(x) for x in v]
                    count[0] += 1
                    return f"ZZ{count[0]}"
                game = recipe.load(source)
                data = dict(mark(data), unit_names={r: f"UU{r}" for r in game["roles"]})
                game["bend"] = {"similar": "시험"}
                for name, what in (("text.json", data), ("design.json", game)):
                    with open(os.path.join(here, name), "w", encoding="utf-8") as f:
                        json.dump(what, f)
                cli = self.make(tmp, f"m{n}.scx", os.path.join(here, "design.json"), changes={"players": 2})
                self.assertIn("ZZ1", cli.run("string", "list", cli.path))
                self.assertEqual(re.findall(r"[^\n]*[가-힣][^\n]*", cli.trigger_text()), [])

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

    def test_damage_and_prices_are_in_the_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            cli = self.make(tmp, "s.scx", STATION, changes={"players": 1})
            table = recipe.chunk(cli, "UNIx")[0]
            wraith = next(int(k) for k, v in STATS.items() if v["name"] == "Terran Wraith")
            self.assertEqual({int.from_bytes(table[recipe.DAMAGE_AT + g * 2:][:2], "little") for g in recipe.guns(STATS, wraith)}, {12})
            self.assertRegex(cli.run("upgrade", "get", cli.path, "9"), r"미네랄 *: 1 \(\+1")

    def test_only_my_arena_is_lit(self):
        with tempfile.TemporaryDirectory() as tmp:
            cli, ground = self.make(tmp, "s.scx", STATION), kit.Ground(os.path.join(EX, "station", "ground.py"), 4)
            self.assertNotIn("+Vi", cli.trigger_text())
            for u in cli.units():
                if u["type_name"] == "Map Revealer":
                    x, y = ground.origin(u["owner"])
                    self.assertTrue(x * 32 <= u["x"] < (x + ground.w) * 32 and y * 32 <= u["y"] < (y + ground.h) * 32)

    def test_buildings_do_not_overlap(self):
        wide = {v["name"]: (v["place_w"] * 32, v["place_h"] * 32) for v in STATS.values()}
        with tempfile.TemporaryDirectory() as tmp:
            for i, (design, unit) in enumerate(((POOLS, None), (LAKE, "Terran Battlecruiser"), (POOLS, "Protoss Arbiter"), (STATION, None))):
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
        with tempfile.TemporaryDirectory() as tmp:
            for design, folder, n in ((POOLS, "two-pools", 6), (STATION, "station", 4)):
                ground, cli = kit.Ground(os.path.join(EX, folder, "ground.py"), n), self.make(tmp, folder + ".scx", design)
                tiles = [cli.tiles(*ground.origin(p), ground.w, ground.h) for p in range(1, n + 1)]
                self.assertTrue(all(t == tiles[0] for t in tiles))
                self.assertNotRegex(cli.run("string", "list", cli.path), words.ENGLISH)


if __name__ == "__main__":
    unittest.main()
