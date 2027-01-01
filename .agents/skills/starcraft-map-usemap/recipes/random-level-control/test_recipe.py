"""python3 -m unittest test_recipe -v   (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)

나눠 돌릴 수 있다: python3 -m unittest test_recipe.Flow
Flow     트리거 글을 simulate.py 로 돌려 진행을 본다. 맵을 만들지 않아 빠르다.
Phrases  사용자가 할 법한 말이 설계만 고쳐서 되는지 본다.
Refuse   망친 설계가 까닭과 함께 거절되고, 취향은 알려 주기만 하는지 본다.
Walk     땅 편대의 모의가 걸을 수 있는 땅으로만 다니는지 본다.
Maps     실제로 맵을 만들어 다시 읽는다. 하나에 10초쯤 걸린다.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import recipe  # 공용 scripts 폴더를 길에 넣으므로 맨 먼저 부른다
import balance
import check
import kit
import rules
import scmap
import simulate
import words

HERE = os.path.dirname(os.path.realpath(__file__))
EX = os.path.join(HERE, "examples")
POOLS, LAKE, STATION, SKY, PONDS = (os.path.join(EX, d, "design.json") for d in ("peanut-isle", "horseshoe-isle", "station", "scourge-sky", "twin-ponds"))
STATS = recipe.unit_stats()
ONE = {"players": 1, "players_why": "시험을 빨리 하려고"}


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

    def test_empty_rooms_stay_empty(self):
        """적은 지금 있는 사람의 싸움터에만 나오고, 싸우다 나간 사람의 것은 비운다."""
        rooms = lambda w: {s.split()[-1] for (who, _u), v in w.units.items() if who == "Player 8" for s in v}
        for made in (self.pools, self.station, self.sky):
            for seats in ([4], [2, 5, 7], list(range(1, 8))):
                seen = set()
                play(made, seats, win=.8, seed=3, limit=3000, watch=lambda w: seen.update(rooms(w)))
                self.assertEqual(seen, set(map(str, seats)))
            fight, out = rules.beats(made[1])["FIGHT"], []

            def watch(w):
                if not out and value(w, 2, "phase") == fight and "2" in rooms(w):
                    w.leave(2)
                    out.append(w.now)
                elif out and w.now > out[0] + 1:
                    self.assertNotIn("2", rooms(w))
            play(made, [2, 5], win=.8, seed=3, limit=3000, watch=watch)
            self.assertTrue(out)

    def test_buildings_stand(self):
        """해석기가 게임처럼 건물을 가린다. 예시의 건물은 모두 서고, 컴퓨터에게 검은 땅이면 하나도 안 선다."""
        for source, name in ((POOLS, "Terran Missile Turret"), (STATION, "Terran Missile Turret"), (SKY, "Zerg Spore Colony"), (LAKE, "Zerg Spore Colony")):
            game, ground, *_ = recipe.read_design(source, STATS)
            made, yards, seen = logic(source), rules.yards(game, ground.spots), set()
            for seed in range(4):
                w = play(made, [1, 7], win=1., seed=seed, yards=yards, watch=lambda w: seen.update(w.units.get(("Player 8", name), ())))
                self.assertEqual(w.unbuilt, [])
            self.assertTrue(seen, name)
        game, ground, *_ = recipe.read_design(STATION, STATS)
        w = play(self.station, [1], win=1., yards=rules.yards(game, ground.spots), black=True, limit=3000)
        self.assertIn("검은 땅", str(w.unbuilt))

    def test_when_a_building_refuses(self):
        """저그 건물은 보고 있는 땅에, 캐논은 파일런 없이나 같은 바퀴에, 무엇이든 겹친 자리에는 안 선다."""
        kinds = {"Zerg Spore Colony": "creep", "Protoss Pylon": "pylon", "Protoss Photon Cannon": "power", "Terran Missile Turret": "plain"}

        def raise_(*steps):
            w = simulate.World("", [1], yards={"at": {"a": (10, 10), "b": (18, 10), "c": (40, 10), "a+1": (12, 10)}, "kind": kinds})
            for turn, unit, spot in steps:
                w.now = turn
                w.act("Player 1", "Create Unit", ["Player 8", unit, "1", spot])
            return [why[:9] for _u, _s, why in w.unbuilt]
        spore, pylon, cannon, turret, rifle = "Zerg Spore Colony", "Protoss Pylon", "Protoss Photon Cannon", "Terran Missile Turret", "Terran Marine"
        self.assertEqual(raise_((0, spore, "a 1"), (0, spore, "c 1"), (0, spore, "a 2")), [])
        self.assertEqual(len(raise_((0, spore, "a 1"), (0, spore, "b 1"))), 1)
        self.assertEqual(len(raise_((0, rifle, "b 1"), (30, spore, "a 1"))), 1)          # 방금까지 보던 땅
        self.assertEqual(raise_((0, rifle, "b 1"), (60, spore, "a 1")), [])
        self.assertEqual(raise_((0, pylon, "a 1"), (1, cannon, "a+1 1"), (1, turret, "b 1")), [])
        for bad in ([(0, cannon, "a 1")], [(0, pylon, "a 1"), (0, cannon, "a+1 1")], [(0, pylon, "c 1"), (2, cannon, "a 1")], [(0, turret, "a 1"), (0, turret, "a 1")]):
            self.assertEqual(len(raise_(*bad)), 1, bad)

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
        slots = ["Player 1", "Player 2", "Player 3", "Player 8", "Player 9", "Player 12", "Player 7"]
        w = simulate.World(rules.trig(["Player 8"], ["Always()"], [f(s) for s in slots for f in (put, make)]), [1, 3])
        w.leave(3)
        w.step()
        self.assertEqual({k[0] for k in w.deaths}, {"Player 1", "Player 8"})
        self.assertEqual(len(w.ignored), 10)

    def test_one_phase_per_turn(self):
        for made in (self.pools, self.station):
            seen, fight = [], rules.beats(made[1])["FIGHT"]
            play(made, [1], win=.8, seed=2, watch=lambda w: seen.append(value(w, 1, "phase")))
            jumps = {rules.READY, rules.GIFT, rules.WON, rules.FAILED, rules.CHAMPION, rules.OUT}
            for a, b in zip(seen, seen[1:]):
                self.assertTrue(b in (a, a + 1) or b in jumps, (a, b))
                self.assertFalse(b == a and a not in (0, rules.DRAW, fight, rules.WAIT) and a < rules.OUT, f"{a} 에 머문다")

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
        self.assertTrue(len(shown) > top)
        self.assertEqual({s[2] for s in shown if s[1] == top}, set(range(1, len(game["bosses"]) + 1)))
        self.assertTrue(all(s[1] == top for s in shown if s[0] >= game["rules"]["boss_from"]))

    def test_original_way_is_the_default(self):
        """안 적은 칸은 배운 맵의 방식이 된다: 번호는 사람마다 한 번, 가운데로 모여 지킴, 마나는 늘 가득, 보스 보상은 처음만."""
        drop = ("rules", "squad", "stars", "upgrades", "gift", "boss_weight")

        def bare(g, _t):
            for key in drop:
                g.pop(key)
            for s in g["roles"].values():
                for key in ("fixed", "helper", "hidden", "detector"):      # recipe.resolve 가 적어 둔 것
                    s.pop(key, None)
                if s.get("move") == "guard":
                    s.pop("move")
            for x in g["levels"] + g["bosses"]:
                for key in ("weight", "at", "reward"):
                    x.pop(key, None)
            self.assertIn("rules.order = once", rules.settle(g))
        made = logic(change=bare)
        text, game = made
        ground = kit.Ground(os.path.join(EX, "peanut-isle", "ground.py"), rules.SEATS)
        self.assertEqual((game["rules"]["boss_from"], game["rules"]["finish"], game["bosses"][0]["reward"]), (17, "first", {"ore": 1}))
        self.assertEqual(check.design(game, ground.spots)[0], [])
        self.assertIn('Modify Unit Energy("Player 8", "Men", 100, 0, "Anywhere")', text)
        self.assertIn('Order("Player 8", "Terran Marine", "arena 3", "mid 3", patrol)', text)
        for seats in ([1], [1, 2, 6]):
            seen = {p: [] for p in seats}

            def watch(w):
                for p in seats:
                    if value(w, p, "phase") == rules.beats(game)["SPAWN"] and not value(w, p, "boss"):
                        seen[p].append(value(w, p, "level"))
            w = play(made, seats, win=.97, seed=7, watch=watch)
            self.assertEqual(len(w.ended), len(seats))
            for p in seats:                     # 저마다 따로 센다. 남이 만난 번호도 나는 만난다
                self.assertEqual(len(seen[p]), len(set(seen[p])))
                self.assertGreaterEqual(len(seen[p]), 5)

    def test_first_boss_reward_only(self):
        def bosses(g, _t):
            g["rules"].update(boss_from=1, lives_cap=None)
            g.update(stars=0, gift=None, bosses=g["bosses"][:1])
        for again, want in ((False, 1), (True, 20)):
            w = play(logic(change=lambda g, t: (bosses(g, t), g["bosses"][0].update(reward_again=again))), [1], win=1.)
            self.assertEqual((w.ended, w.stock[("Player 1", "ore")]), ({"Player 1": "Victory"}, want))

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
    "보스 없이 졸병만": lambda g, t: (g.update(bosses=[], boss_weight=0), g["rules"].update(order="no_repeat", boss_from=None, lives_cap=None), t.update(bosses={})),
    "나온 적이 또 나와도 되게": lambda g, t: g["rules"].update(order="random"),
    "적이 흩어져서 돌아다니게": lambda g, t: ([s.update(move="roam") for s in g["roles"].values() if s.get("move") == "guard"], level(0, foes=[["rifle", 16, "spread"]])(g, t)),
    "메딕 마나가 떨어지게": lambda g, t: g["rules"].update(energy="spend"),
    "보스 잡을 때마다 미네랄": lambda g, t: [b.update(reward_again=True) for b in g["bosses"]],
    "다크아콘이랑 디파일러도 나오게": lambda g, t: (g["roles"].update(dark={"unit": "Protoss Dark Archon", "move": "guard"}, swarm={"unit": "Zerg Defiler", "move": "guard"}), level(0, foes=[["rifle", 9], ["dark", 1], ["swarm", 2]])(g, t)),
    "마지막에 보스 하나만": lambda g, t: g["rules"].update(boss_from=20, lives_cap=None),
    "두 군데서 한꺼번에 오게": level(0, foes=[{"role": "rifle", "count": 10, "at": ["nw", "se"]}]),
    "거의 다 잡으면 또 나오게": lambda g, t: (level(0, foes=[["rifle", 10], {"role": "rifle", "count": 10, "at": "se", "after": {"left": 2}}])(g, t), t.update(wave="또 옵니다")),
    "5단계짜리 짧은 맵": lambda g, t: (g.update(goal=5), g["rules"].update(boss_from=5)),
    "룰렛 말고 1단계부터 순서대로": lambda g, t: (g.update(gift=None, stars=0), g["rules"].update(order=[x["id"] for x in g["levels"]] + ["tank"], spin="none", boss_from=None, lives_cap=None)),
    "뮤탈에 스커지 섞고 24마리로": lambda g, t: (g["roles"].update(bomb={"unit": "Zerg Scourge"}), g["roles"].pop("diver"), g.update(squad=[["wing", 16], ["bomb", 8]]),
                                       level(3, foes=[["rifle", 20]])(g, t), t["levels"].update(divers={"title": "{rifle}", "tip": "많습니다."}), t["briefing"].__setitem__(0, "뮤탈로 싸웁니다.")),
    "살아남은 애들로 이어서, 깰 때마다 한 마리씩 늘게": lambda g, t: (g["rules"].update(refill="keep"), [x.update(reward={"squad": 1}) for x in g["levels"]], t.update(gain_squad="{wing} +{count}")),
    "업글은 20까지만": lambda g, t: (g["upgrades"].update(attack=20, armor=20), g.update(bend={"upgrades": "업글은 20까지만"})),
    "우리 네 명이서만 할 거야": lambda g, t: g.update(players=4, bend={"players": "네 명이서 한다"}),
    "목숨을 같이 쓰는 협동으로": lambda g, t: g["rules"].update(finish="team"),
    "보스가 순간이동하면서 부하도 부르게": lambda g, t: (g["bosses"][2].update(gimmicks=[{"kind": "blink", "every": 8}, {"kind": "summon", "foe": ["diver", 2], "every": 9, "max": 6}]), t.update(summon="{diver} 추가")),
    "마린만 잔뜩 나오는 뭉치기 연습 맵": lambda g, t: (g.update(bosses=[], boss_weight=0, levels=[{"id": f"m{n}", "weight": 5, "foes": [["rifle", n]]} for n in (16, 24, 32, 40)]),
                                         g["rules"].update(order="random", boss_from=None, lives_cap=None), t.update(bosses={}, levels={f"m{n}": {"title": "{rifle}", "tip": "뭉쳐서 치세요."} for n in (16, 24, 32, 40)})),
    "업그레이드도 포기 버튼도 없이, 1분 버티기로": lambda g, t: (g.update(upgrades=None), g["rules"].update(give_up=False), [x.update(win={"kind": "survive", "seconds": 60}) for x in g["levels"]], t.update(left="{seconds}초")),
}


class Phrases(unittest.TestCase):
    def test_every_phrase_needs_only_the_design(self):
        for say, change in PHRASES.items():
            with self.subTest(say):
                game, text = recipe.load(POOLS), recipe.load(os.path.join(EX, "peanut-isle", "text.json"))
                change(game, text)
                rules.settle(game)
                ground = kit.Ground(os.path.join(EX, "peanut-isle", "ground.py"), game["players"])
                self.assertEqual(check.design(game, ground.spots)[0], [])
                ids, bad = recipe.resolve(game, STATS)
                self.assertEqual(bad + recipe.threats(game, ids, STATS)[0] + recipe.more_faults(game, ids, STATS) + words.problems(text, game)[0], [])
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
                    data["bend"] = {"similar": "시험이라 예시를 고쳐 쓴다", "players": "시험을 빨리 하려고"}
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
        got = self.broken(lambda d: [d.pop(k) for k in ("difficulty", "lives", "bosses", "sounds")])
        for key in ("difficulty", "lives", "bosses", "sounds"):
            self.assertIn(f"{key} 를 안 정했습니다", got)
        got = self.broken(lambda d: (d["rules"].pop("finish"), d["roles"]["rifle"].pop("move")), fine=True)      # 노는 방식은 배운 맵대로 채우고 알린다
        for part in ("rules.finish = first", "roles.rifle.move = guard"):
            self.assertIn(part, got)

    def test_every_seat_is_used(self):
        """인원을 안 적으면 일곱 명이고, 적게 적으려면 까닭이 있어야 한다."""
        game = recipe.load(POOLS)
        game.pop("players")
        self.assertIn("players = 7", rules.settle(game))
        self.assertIn("사람 자리를 3개 남겼습니다", self.broken(lambda d: (d.update(players=4), d["bend"].pop("players"))))
        self.assertIn("players = 8", self.broken(lambda d: d.update(players=8)))
        for source in (POOLS, LAKE, STATION, SKY, PONDS):
            self.assertEqual(recipe.load(source)["players"], rules.SEATS)

    def test_upgrades_are_open(self):
        """공·방업은 안 적으면 0~255 단계다. 좁게 열려면 까닭이 있어야 하고, 적은 값 그대로 맵에 들어간다."""
        game = recipe.load(POOLS)
        for given in ({}, {"upgrades": {"cost": 3}}):
            game.pop("upgrades", None)
            game.update(given)
            rules.settle(game)
            self.assertEqual(game["upgrades"], dict(rules.SHOP, **given.get("upgrades", {})))
        for change in ({"attack": 9}, {"armor": 0}, {"start": 3}):
            self.assertIn("bend.upgrades", self.broken(lambda d: d["upgrades"].update(change)))
        self.assertIn("upgrades =", self.broken(lambda d: d["upgrades"].update(attack=256)))
        self.assertIn("단계마다 1씩 오릅니다", self.broken(lambda d: d["upgrades"].update(step=1), fine=True))
        with tempfile.TemporaryDirectory() as tmp:
            here = os.path.join(tmp, "d")
            shutil.copytree(os.path.dirname(POOLS), here)
            data = recipe.load(os.path.join(here, "design.json"))
            data["upgrades"].update(attack=20, armor=12, start=2)
            data["bend"] = {"similar": "시험", "upgrades": "업글은 20까지만"}
            with open(os.path.join(here, "design.json"), "w", encoding="utf-8") as f:
                json.dump(data, f)
            out = os.path.join(tmp, "x.scx")
            recipe.build(out, os.path.join(here, "design.json"), STATS, quick=True, changes=dict(ONE))
            got = [scmap.Cli(out).run("upgrade", "get", out, up) for up in ("12", "4")]
            self.assertTrue("시작 2, 최대 20" in got[0] and "시작 2, 최대 12" in got[1], got)

    def test_same_as_an_example(self):
        self.assertIn("거의 같습니다", self.broken(lambda d: d["bend"].pop("similar")))
        for a in (POOLS, LAKE, STATION, SKY, PONDS):        # 예시끼리는 닮지 않았다
            recipe.read_design(a, STATS)
        self.assertIn("거의 같습니다", self.broken(lambda d: (d["bend"].pop("similar"), d.update(goal=9, levels=d["levels"][:3])), text=lambda t: t.update(levels={k: t["levels"][k] for k in list(t["levels"])[:3]})))

    def test_values_that_would_be_lost(self):
        """조용히 버려질 칸과, 저장된 맵이 설계와 다른 값을 잡는다."""
        self.assertIn("levels.rifles: 모르는 칸 hp", self.broken(lambda d: d["levels"][0].update(hp=90)))
        self.assertIn("roles.tank.stats.range", self.broken(lambda d: d["roles"]["tank"]["stats"].update(range=9)))
        # 뮤탈과 쿠쿨자처럼 무기가 다르면 되고, 같은 무기를 쓰는 둘에 다른 값을 적으면 거절한다
        share = next((a, b) for a in STATS for b in STATS if a < b and recipe.guns(STATS, int(a)) & recipe.guns(STATS, int(b)))
        names = [STATS[k]["name"] for k in share]
        game = {"roles": {"a": {"unit": names[0], "stats": {"damage": 9}}, "b": {"unit": names[1]}}, "sounds": {}, "rules": {}, "bosses": []}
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
        got = self.broken(lambda d: d["levels"][1].update(foes=[["medic", 9]]), text=lambda t: t.pop("won"))
        self.assertIn("levels.medics 에 편대를 해칠 적이 없습니다", got)
        self.assertIn("글 칸 won", got)

    def test_keep_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, real = os.path.join(tmp, "x.scx"), check.land
            check.land = lambda *a: ([("땅", "고치기")], [])
            try:
                with self.assertRaises(recipe.Refused):
                    recipe.build(out, POOLS, STATS, quick=True, changes=dict(ONE), keep=True)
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

    def test_magic_is_allowed_and_told(self):
        got = self.broken(lambda d: d["roles"]["storm"].update(unit="Protoss Arbiter"), fine=True)
        self.assertIn("마법은 난이도에 안 셌습니다", got)
        self.assertIn("이것부터 잡아야", got)
        self.assertIn("공중을 못 때립니다", self.broken(lambda d: d["roles"]["medic"].update(unit="Protoss Zealot"), text=lambda t: t["unit_names"].update(medic="질럿") if "unit_names" in t else t.update(unit_names={"medic": "질럿"}), fine=True))

    def test_once_needs_something_after(self):
        self.assertIn("번호가 한 번씩만", self.broken(lambda d: (d.update(bosses=[], boss_weight=0), d["rules"].update(boss_from=None, lives_cap=None)), text=lambda t: t.update(bosses={})))

    def test_taste_is_only_told(self):
        """말투, 색, 큰 편대, 보스가 없는 것은 거절하지 않고 알린다."""
        got = self.broken(lambda d: (d.update(squad=[["wing", 14]])), text=lambda t: t.update(won="당신은 승리하였습니다", lost="\u001f전멸"), fine=True)
        for part in ("번역투", "잘 안 쓰는 색", "색이 없습니다", "편대가 14기"):
            self.assertIn(part, got)

    def test_units(self):
        for role, unit, why in (("wing", "Protoss Interceptor", "트리거로 만들 수 없"), ("rifle", "Protoss Observer", "이미 씁니다"), ("hawk", "Protoss Scout", ""),
                                ("wing", "Zerg Guardian", "때리지 못합니다"), ("wing", "Protoss Observer", "둘째부터"), ("wing", "Terran Missile Turret", "움직이지 못"), ("wing", "Ragnasaur (Ashworld Critter)", "저 혼자"), ("wing", "Terran SCV", "upgrades.attack"), ("wing", "Zerg Scourge", "부딪치면"),
                                ("rifle", "Protoss Photon Cannon", "파일런이 없어"), ("rifle", "Zerg Overlord", "포기 버튼"), ("rifle", "Khaydarin Crystal Formation", "무적"), ("rifle", "Goliath Turret", "튕기거나"), ("rifle", "Terran Goliath", "같은 유닛")):
            if why:
                self.assertIn(why, self.broken(lambda d: d["roles"][role].update(unit=unit)))

    def test_walking_squad_needs_land(self):
        """땅 편대는 나오는 곳이 땅이고, 적에게 걸어갈 수 있고, 물러날 땅이 있어야 한다."""
        marine = lambda d: (d["roles"]["wing"].update(unit="Jim Raynor (Marine)"))
        self.assertIn("START 의", self.broken(marine))
        self.assertIn("못 갑니다", self.broken(marine, ground=lambda s: s.replace("START, HOME = (27, 54), (6, 52)", "START, HOME = (10, 53), (8, 51)")))
        small = lambda s: s.replace("START, HOME = (10, 21)", "START, HOME = (29, 24)").replace("eight(30, 21, 10.5, 12.5, 7)", "blob(30, 21, 6, 8)").replace(
            '"top": (40, 10), "bottom": (36, 33), "far": (46, 30)', '"top": (30, 20), "bottom": (30, 23), "far": (31, 22)').replace("inside(road, 1)", "inside(road, 0)").replace("inside(road, .8)", "inside(road, 0)")
        self.assertIn("물러날 땅이", self.broken(source=PONDS, ground=small))

    def test_picture_of_the_strike(self):
        """폭격 그림은 그 보스의 칸이고, 정말 겹칠 때만 막는다."""
        vessel = lambda d: d["roles"]["rifle"].update(unit="Terran Science Vessel")
        self.assertIn("mark 나 blast", self.broken(vessel))
        self.assertIn("폭격 그림", self.broken(lambda d: d["bosses"][2]["gimmicks"][0].update(blast="Protoss Scarab")))
        game = recipe.load(POOLS)
        vessel(game)
        game["bosses"][2]["gimmicks"][0].update(mark="Protoss Probe", blast="Terran Battlecruiser")
        rules.settle(game)
        self.assertEqual(recipe.resolve(game, STATS)[1], [])
        game["bosses"][2]["gimmicks"] = []                  # 폭격 보스가 없으면 그냥 쓸 수 있다
        self.assertEqual(recipe.resolve(game, STATS)[1], [])

    def test_buildings_that_will_not_stand(self):
        """게임이 말없이 안 세울 건물은 만들기 전에 거절한다."""
        spores = lambda at, **kw: lambda d: next(x for x in d["levels"] if x["id"] == "spores").update(foes=[["horse", 2], {"role": "spore", "count": 1, "at": at, **kw}])
        self.assertIn("안 섭니다", self.broken(spores(["west", "east", "earm"]), source=LAKE))      # 둘이 서로 보인다
        self.assertIn("안 섭니다", self.broken(spores("warm", after={"left": 1}), source=LAKE))     # 먼저 나온 적이 보고 있다
        self.assertIn("안 섭니다", self.broken(lambda d: next(x for x in d["levels"] if x["id"] == "spores").update(foes=[["spore", 2, "back"], ["horse", 2]]), source=LAKE))

        def drone(d):
            d["roles"]["hawk"]["unit"] = "Protoss Photon Cannon"
            d["roles"]["hawk"]["move"] = "hold"
        self.assertIn("파일런", self.broken(drone))

    def test_cloak_needs_eyes(self):
        def wraith(d):
            d["roles"]["wing"]["unit"], d["roles"]["hawk"]["unit"], d["rules"]["cloak"] = "Terran Wraith", "Protoss Scout", True
        self.assertIn("탐지하는 적이 없는 싸움", self.broken(wraith))

    def test_missing_sound(self):
        self.assertIn("게임에", self.broken(lambda d: d["sounds"].update(tick="sound\\Misc\\NoSuch.wav")))

    def test_ground(self):
        split = lambda s: s.replace("join, patches", "join, patches, path").replace("seed=2)\n", "seed=2)\n    land = cut(land, path([(1, 32), (39, 10)], 5))\n")
        cut = self.broken(lambda d: d["levels"][0].update(foes=[["rifle", 5, "se"], ["rifle", 5, "nw"]]), ground=split)
        self.assertIn("걸어갈 수 없습니다", cut)
        self.assertRegex(self.broken(ground=lambda s: s.replace("(6, 52)", "(22, 50)")), r"HOME 을 \(\d+, \d+\)")
        self.assertIn("바닥이 한 가지", self.broken(ground=lambda s: re.sub(r'join\(land, home\)\),.*\]', 'join(land, home))]', s, flags=re.S)))
        # 제자리를 지키는 적만 있으면 길이 끊겨도 된다
        self.broken(lambda d: ([s.update(move="hold") for r, s in d["roles"].items() if s.get("move") == "guard"],
                               d["levels"][0].update(foes=[["rifle", 5, "se"], ["rifle", 5, "nw"]])),
                    ground=lambda s: split(s).replace('"mid": (20, 21)', '"mid": (14, 14)').replace('"n": (21, 15)', '"n": (14, 15)').replace('"s": (20, 27)', '"s": (27, 28)'), fine=True)

    def test_difficulty(self):
        def scale(k):
            def edit(d):
                for x in d["levels"] + d["bosses"]:
                    for f in x.get("foes", x.get("guards", [])):
                        if isinstance(f, dict) and f["role"] == "turret":
                            continue                         # 건물을 늘리면 지을 땅이 모자란 것으로 먼저 거절된다
                        at = 1 if isinstance(f, list) else "count"
                        f[at] = max(1, min(60, int(f[at] * k)))
            return edit
        easy = self.broken(scale(.3), quick=False, seeds=2)
        self.assertIn("difficulty", easy)
        self.assertIn("어택땅만", easy)
        self.assertIn("못 깨는 번호", self.broken(scale(2.6), quick=False, seeds=2))
        self.assertIn("아주 쉬움", self.broken(lambda d: d.update(difficulty="아주 쉬움"), quick=False, seeds=2))


class Walk(unittest.TestCase):
    """땅 편대의 모의. 물로는 못 가고, 벽을 돌아 쫓고, 막다른 데보다 트인 데로 빠진다."""

    def setUp(self):
        rows = [[1] * 80 for _ in range(80)]
        for y in range(16, 64):
            rows[y][36:44] = [0] * 8                         # 가운데를 세로로 막고 위아래만 튼다
        self.grid = [bytes(r) for r in rows]
        self.road = balance.Road(self.grid)

    def test_goes_around(self):
        me, seen = {"x": 200., "y": 320.}, []
        for _ in range(400):
            self.road.chase(me, 440, 320, 8)
            self.assertTrue(self.road.open(me["x"], me["y"]))
            seen.append(me["y"])
        self.assertLess(abs(me["x"] - 440) + abs(me["y"] - 320), 20)
        self.assertTrue(min(seen) < 140 or max(seen) > 500)

    def test_backs_off_to_the_open(self):
        rng = __import__("random").Random(1)
        squad = balance.Squad([dict(balance.fighter(STATS, 2), role="w")], (240, 320), "average", rng, self.road)
        dx, dy = balance.TURNS[self.road.away(squad, 8, 60, [(120, 320, 40, 2.)])]
        self.assertGreater(abs(dy), .6)                      # 오른쪽은 벽이라 위나 아래로 빠진다

    def test_enemies_use_the_right_gun(self):
        """땅 편대는 땅을 쏘는 무기로만 맞는다. 터렛은 못 쏘고 성큰은 쏜다."""
        unit = {v["name"]: int(k) for k, v in STATS.items()}
        for foe, hurt in (("Terran Missile Turret", False), ("Zerg Sunken Colony", True)):
            plan = {"grid": self.grid, "spots": {"a": (200, 320)}, "start": (200, 480), "squad": [["w", 1]], "rules": {"energy": "full"},
                    "roles": {"w": {}, "f": {"move": "hold", "fixed": True}},
                    "units": {"w": balance.fighter(STATS, unit["Terran Vulture"]), "f": balance.fighter(STATS, unit[foe])}}
            fight = {"first": [["f", 1, "a"]], "waves": [], "win": {"kind": "kill"}, "limit": None, "boss": None}
            self.assertEqual(balance.battle(plan, fight, "standing", {"w": 1}, 0, 0, 1)[0], not hurt)

    def test_upgrades_that_come_finished(self):
        unit = {v["name"]: int(k) for k, v in STATS.items()}
        slow, fast = (balance.fighter(STATS, unit["Terran Vulture"], None, done) for done in ((), (17,)))
        self.assertGreater(fast["speed"], slow["speed"] * 1.4)
        self.assertEqual(balance.fighter(STATS, unit["Protoss Dragoon"], None, (33,))["ground"]["range"], 192)
        self.assertEqual(balance.fighter(STATS, unit["Protoss Reaver"])["ground"]["dmg"], 100)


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
                cli = self.make(tmp, f"m{n}.scx", os.path.join(here, "design.json"), changes=dict(ONE, players=2))
                self.assertIn("ZZ1", cli.run("string", "list", cli.path))
                self.assertEqual(re.findall(r"[^\n]*[가-힣][^\n]*", cli.trigger_text()), [])

    def test_wing_keeps_its_own_skills(self):
        """바꾼 편대가 원래 쓰는 기술은 열려 있고, 클로킹만 까닭이 있어 막는다."""
        with tempfile.TemporaryDirectory() as tmp:
            for unit, tech, is_open in (("Norad II (Battlecruiser)", 8, True), ("Danimoth (Arbiter)", 21, True), ("Tom Kazansky (Wraith)", 9, False)):
                cli = self.make(tmp, f"{tech}.scx", changes={"units": {"wing": unit}, **ONE})
                got = cli.run("tech", "get", cli.path, str(tech))
                self.assertEqual(bool(re.search(r"연구 완료 *: 1\b", got)), is_open, got)

    def test_extra_things_are_in_the_map(self):
        with open(os.path.join(EX, "extra", "heal.txt"), encoding="utf-8") as f:
            heal = f.read()
        with tempfile.TemporaryDirectory() as tmp:
            cli = self.make(tmp, "x.scx", changes=dict(ONE, players=2), extra_triggers=heal,
                            extra_objects=recipe.load(os.path.join(EX, "extra", "heal.json")), extra_text=recipe.load(os.path.join(EX, "extra", "heal-text.json")))
            self.assertEqual(sum(u["type_name"] == "Terran Beacon" for u in cli.units()), 2)
            for name in ('"heal 1"', '"heal 2"', "회복했습니다"):
                self.assertIn(name, cli.trigger_text())

    def test_any_unit_can_play(self):
        """거절되던 유닛으로 바꿔 만든 맵을 다시 읽는다: 땅 편대, 탄을 쓰는 편대와 적, 숨은 적, 거드는 유닛."""
        def design(tmp, n, source, roles, squad=None, level=None, names=None):
            here = os.path.join(tmp, f"d{n}")
            shutil.copytree(os.path.dirname(source), here)
            game, text = recipe.load(os.path.join(here, "design.json")), recipe.load(os.path.join(here, "text.json"))
            for role, spec in roles.items():
                game["roles"].setdefault(role, {}).update(spec)
            game["squad"], game["bend"] = squad or game["squad"], {"similar": "시험"}
            for i, foes in (level or {}).items():
                game["levels"][i]["foes"] = foes
            text.setdefault("unit_names", {}).update(names or {})
            for name, what in (("design.json", game), ("text.json", text)):
                with open(os.path.join(here, name), "w", encoding="utf-8") as f:
                    json.dump(what, f)
            return os.path.join(here, "design.json")
        cases = [(PONDS, {"wing": {"unit": "Terran Goliath"}, "aid": {"unit": "Terran Medic"}, "nurse": {"unit": "Protoss Reaver"}}, [["wing", 4], ["aid", 2]], None, None,
                  ['Create Unit("Current Player", "Terran Goliath", 4, "start 1")', 'Modify Unit Hanger Count("Player 8", "Protoss Reaver"', 'Bring("Current Player", "Terran Goliath", "Anywhere", Exactly, 0)'],
                  ['Bring("Current Player", "Terran Medic", "Anywhere"'], "Terran Armory"),
                 (PONDS, {"wing": {"unit": "Zeratul (Dark Templar)"}, "blade": {"unit": "Protoss Dark Templar"}, "gun": {"unit": "Protoss Photon Cannon", "move": "hold"},
                          "pylon": {"unit": "Protoss Pylon", "move": "hold"}}, None, {2: [["pylon", 1], ["gun", 2]]}, {"blade": "다크", "gun": "캐논", "pylon": "파일런"},
                  ['Run AI Script("+Vi7")', 'Run AI Script("+Vi0")', 'Create Unit("Player 8", "Protoss Pylon", 1, "cross 1")', 'Create Unit("Player 8", "Protoss Photon Cannon", 1, "cross+1 1")', 'Create Unit("Player 8", "Protoss Photon Cannon", 1, "cross+2 1")'], [], "Protoss Forge"),
                 (POOLS, {"wing": {"unit": "Protoss Carrier"}}, None, None, None, ['Modify Unit Hanger Count("Current Player", "Protoss Carrier"'], ["+Vi7"], "Protoss Cybernetics Core")]
        with tempfile.TemporaryDirectory() as tmp:
            for n, (source, roles, squad, level, names, want, never, lab) in enumerate(cases):
                with self.subTest(n):
                    cli = self.make(tmp, f"{n}.scx", design(tmp, n, source, roles, squad, level, names), changes=dict(ONE))
                    text = cli.trigger_text()
                    self.assertEqual([x for x in want if x not in text], [])
                    self.assertEqual([x for x in never if x in text], [])
                    self.assertIn(lab, [u["type_name"] for u in cli.units()])

    def test_damage_and_prices_are_in_the_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            cli = self.make(tmp, "s.scx", STATION, changes=dict(ONE))
            table = recipe.chunk(cli, "UNIx")[0]
            wraith = next(int(k) for k, v in STATS.items() if v["name"] == "Terran Wraith")
            self.assertEqual({int.from_bytes(table[recipe.DAMAGE_AT + g * 2:][:2], "little") for g in recipe.guns(STATS, wraith)}, {12})
            self.assertRegex(cli.run("upgrade", "get", cli.path, "9"), r"미네랄 *: 1 \(\+0")
            self.assertRegex(cli.run("upgrade", "get", cli.path, "9"), "시작 0, 최대 255")

    def test_only_my_arena_is_lit(self):
        with tempfile.TemporaryDirectory() as tmp:
            cli, ground = self.make(tmp, "s.scx", STATION), kit.Ground(os.path.join(EX, "station", "ground.py"), rules.SEATS)
            self.assertNotIn("+Vi", cli.trigger_text())
            self.assertNotIn("시야 공유", cli.run("force", "list", cli.path).strip().split("\n")[0])     # 켜져 있으면 남의 것도 보인다
            for u in cli.units():
                if u["type_name"] == "Map Revealer":
                    x, y = ground.origin(u["owner"])
                    self.assertTrue(x * 32 <= u["x"] < (x + ground.w) * 32 and y * 32 <= u["y"] < (y + ground.h) * 32)

    def test_buildings_do_not_overlap(self):
        wide = {v["name"]: (v["place_w"] * 32, v["place_h"] * 32) for v in STATS.values()}
        with tempfile.TemporaryDirectory() as tmp:
            for i, (design, unit) in enumerate(((POOLS, None), (LAKE, "Terran Battlecruiser"), (POOLS, "Protoss Arbiter"), (STATION, None))):
                change = {"units": {"wing": unit}} if unit else {}
                got = [u for u in self.make(tmp, f"{i}.scx", design, changes={**ONE, **change}).units()
                       if u["owner"] in (0, 1) and u["type_name"] not in ("Map Revealer", "Start Location")]
                self.assertGreaterEqual(len(got), 2)
                for a in got:
                    for b in got:
                        if a is not b:
                            (aw, ah), (bw, bh) = wide[a["type_name"]], wide[b["type_name"]]
                            self.assertTrue(abs(a["x"] - b["x"]) * 2 >= aw + bw or abs(a["y"] - b["y"]) * 2 >= ah + bh, (a, b))

    def test_seats_in_the_map(self):
        """저장된 맵에서 사람 일곱, 컴퓨터 하나이고 자리마다 시작 위치와 건물이 있다. 빈칸으로 나가면 돌려보낸다."""
        with tempfile.TemporaryDirectory() as tmp:
            cli = self.make(tmp, "s.scx", LAKE)
            rows = cli.run("player", "list", cli.path).strip().split("\n")
            self.assertEqual([("열림" in r, "컴퓨터" in r) for r in rows[:8]], [(True, False)] * 7 + [(False, True)])
            units = cli.units()
            for kind, owners in (("Start Location", range(1, 9)), (rules.NEST, range(1, 8))):
                self.assertEqual(sorted(u["owner"] for u in units if u["type_name"] == kind), list(owners))
            text = cli.trigger_text()
            self.assertIn('"spare 7", "start 7"', text)
            self.assertNotIn('"spare 7", "start 6"', text)
            mask = recipe.chunk(cli, "MASK")[0]                 # 컴퓨터에게 검은 땅이면 건물이 안 선다. 사람에게는 모두 검다
            self.assertEqual({b & 0xFF for b in mask}, {0x7F})

    def test_all_arenas_are_the_same(self):
        with tempfile.TemporaryDirectory() as tmp:
            for design, folder, n in ((POOLS, "peanut-isle", rules.SEATS), (STATION, "station", rules.SEATS)):
                ground, cli = kit.Ground(os.path.join(EX, folder, "ground.py"), n), self.make(tmp, folder + ".scx", design)
                tiles = [cli.tiles(*ground.origin(p), ground.w, ground.h) for p in range(1, n + 1)]
                self.assertTrue(all(t == tiles[0] for t in tiles))
                people = cli.run("force", "list", cli.path).strip().split("\n")[0]
                self.assertEqual("동맹 승리" in people, recipe.load(design)["rules"]["finish"] != "first", people)
                self.assertNotRegex(cli.run("string", "list", cli.path), words.ENGLISH)


if __name__ == "__main__":
    unittest.main()
