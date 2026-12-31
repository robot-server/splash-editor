"""배운 맵 없이 도는 시험. SPLASH_CLI 와 SC_INSTALL 이 필요하다. 오래 걸리면 묶음을 나눠 돌린다.

    python3 test_recipe.py Rules Design      # 몇 초
    python3 test_recipe.py Ground Refuse     # 30초쯤
    python3 test_recipe.py Level             # 두 예시의 난이도. 1~2분
    python3 test_recipe.py Map               # 맵을 짓고 다시 읽는다. 1분쯤
"""
import collections
import copy
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import form  # noqa: E402
import ground  # noqa: E402
import recipe  # noqa: E402
import replay  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
import watch  # noqa: E402

EXAMPLES = ("lab", "jungle")
SCRIPTS = os.path.join(HERE, "..", "..", "scripts")
STATS = recipe.unit_stats()
_lands = {}


def design(name):
    return form.load(os.path.join(HERE, "examples", name + ".json"))


def area(d, kind):
    return next(a for a in d["areas"] if a["kind"] == kind)


def survey(d):
    """땅을 만들어 잰다. 같은 지형이면 한 번만 만든다."""
    P = form.Plan(d, STATS)
    key = json.dumps([d["map"], [[a[k] for k in ("at", "size", "floor")] + [a.get("cover")] for a in d["areas"]]])
    if key not in _lands:
        with tempfile.TemporaryDirectory() as tmp:
            _lands[key] = ground.Land(recipe.dig(os.path.join(tmp, os.path.basename(tmp) + ".scx"), d), scmap, d)
    land = _lands[key]
    return P, land, [watch.Field(land, P, i) for i in range(len(P.areas))]


class Player:
    """트리거를 그대로 돌리며 유닛을 손으로 옮겨 본다."""

    def __init__(self, name, people=1, seed=1, change=None, extra="", places=()):
        self.d = design(name)
        if change:
            change(self.d)
        self.P = form.Plan(self.d, STATS)
        self.R = rules.Rules(self.P)
        self.W = replay.World(self.R.build(extra), rules.places(self.P), people, seed)
        self.W.units += [replay.Unit("Player 8", n, (x / 32 - .5, y / 32 - .5)) for n, x, y, _s in recipe.placed(self.P)]
        self.W.places.update(places)
        self.W.run(6)

    def get(self, name):
        return self.W.deaths[self.R.slot(name)]

    def my(self, name, who=1):
        return self.W.deaths[f"Player {who}", rules.MINE[name]]

    def units(self, who=1):
        return [u for u in self.W.units if u.who == f"Player {who}" and u.kind != rules.EYE]

    def go(self, place, who=1, seconds=.6):
        for u in self.units(who):
            u.at = self.W.middle(place)
        self.W.run(seconds)

    def solve(self, i, who=1):
        """이 구역에서 할 일을 한다. 승강기는 아직 안 탄다."""
        a = self.P.areas[i]
        if a["kind"] == "hostage":
            self.go("hug", who)
        if a["kind"] == "missile":
            self.go(f"panel {i}", who)
            for u in self.units(who):
                if u.kind == self.P.missile.type:
                    u.at = self.W.middle(f"target {i}")
            self.W.run(.4)
        if a["kind"] == "boss":
            self.W.kill(self.W.find("Player 7", self.P.boss[i].type, ""))
            self.W.run(.4)
        if "pickup" in a:
            self.go(f"spot {i}.{self.get(f'spot {i}') - 1}", who)

    def leave(self, i, who=1):
        self.go(f"out {i}", who, sum(self.d["lift"]) + 1)

    def until(self, i, who=1):
        """앞 구역을 모두 끝내고 i 구역에 선다."""
        for k in range(self.my("area", who) - 1, i):
            self.solve(k, who)
            self.leave(k, who)


class Rules(unittest.TestCase):
    def test_plays_to_the_end(self):
        for name in EXAMPLES:
            for people in (1, 2, 6):
                with self.subTest(name=name, people=people):
                    p = Player(name, people, seed=people)
                    p.until(len(p.P.areas))
                    self.assertEqual({v for v in p.W.end.values()}, {"Victory"})
                    self.assertEqual(len(p.W.end), people)
                    self.assertEqual(p.get("saved"), 2)

    def test_random_places_change_every_game(self):
        rolls = [tuple(Player("lab", seed=s).get(f"spot {i}") for i in (1, 5)) for s in range(8)]
        self.assertGreater(len(set(rolls)), 3)
        spots = {r[0] for r in rolls}
        self.assertTrue(spots <= {1, 2, 3})

    def test_lift_waits_for_the_job_and_the_clock(self):
        p = Player("lab")
        p.until(1)
        p.go("out 1", seconds=12)
        self.assertEqual(p.my("area"), 2)                       # 권총 없이는 못 탄다
        self.assertIn(rules.esc(p.d["text"]["locked"]), p.W.said["Player 1"])
        p.solve(1)
        p.leave(1)
        self.assertEqual(p.my("area"), 3)

    def test_weapon_changes_the_body_once(self):
        p = Player("jungle")
        p.until(2)
        self.assertEqual([u.kind for u in p.units()], [p.P.forms[1].type])

    def test_everyone_picks_and_eats_their_own(self):
        p = Player("lab", 2)
        for who in (1, 2):
            p.until(2, who)
            self.assertEqual([u.kind for u in p.units(who)], [p.P.forms[1].type])
        q = Player("lab", 2)
        q.until(1)
        q.units()[0].hp = 5
        q.go("food 1.0")
        self.assertEqual(q.units()[0].hp, 100)
        q.units()[0].hp = 5
        q.go("food 1.0")
        self.assertEqual(q.units()[0].hp, 5)                    # 한 사람이 한 번

    def test_hostage_lost_ends_the_game(self):
        p = Player("lab")
        p.until(2)
        p.go("hug")
        p.W.kill([u for u in p.units() if u.kind == p.P.hostage.type])
        p.W.run(7)
        self.assertEqual(p.W.end["Player 1"], "Defeat")

    def test_spare_hostage_does_not_end_the_game(self):
        p = Player("lab", change=lambda d: d.update(need=1))
        p.until(2)
        p.go("hug")
        p.W.kill([u for u in p.units() if u.kind == p.P.hostage.type])
        p.leave(2)
        self.assertEqual((p.my("area"), p.W.end), (4, {}))

    def test_death_return_and_defeat(self):
        p = Player("lab")
        lives = p.d["lives"][0]
        for left in range(lives, 0, -1):
            self.assertEqual(p.my("lives"), left)
            p.W.kill(p.units())
            p.W.run(5)
            self.assertEqual(len(p.units()), 1)
        p.W.kill(p.units())
        p.W.run(4)
        self.assertEqual(p.W.end["Player 1"], "Defeat")

    def test_returns_with_the_weapon_in_the_same_area(self):
        p = Player("lab")
        p.until(3)
        p.W.kill(p.units())
        p.W.run(5)
        self.assertEqual([u.kind for u in p.units()], [p.P.forms[1].type])
        self.assertTrue(p.W.inside(p.units()[0], "in 3"))

    def test_one_dead_player_does_not_end_it_for_others(self):
        p = Player("lab", 2)
        for _ in range(p.d["lives"][1] + 1):
            p.W.kill(p.units(1))
            p.W.run(5)
        self.assertEqual((p.my("out", 1), p.W.end), (1, {}))
        p.until(len(p.P.areas), 2)
        self.assertEqual(set(p.W.end.values()), {"Victory"})

    def test_leaver_gives_the_hostage_back(self):
        for name, a, b, keep in (("lab", 1, 2, False), ("lab", 5, 3, True), ("jungle", 2, 1, False)):      # 나가는 자리, 남는 자리, 유닛이 그대로 남는지
            with self.subTest(name=name, leaves=a, stays=b, keep=keep):
                p = Player(name, tuple(sorted((a, b))))
                i = next(k for k, x in enumerate(p.P.areas) if x["kind"] == "hostage")
                p.until(i, a)
                p.until(i, b)
                p.go("hug", a)
                self.assertIn(p.P.hostage.type, [u.kind for u in p.units(a)])
                p.W.leave(f"Player {a}", keep)
                p.W.run(5)
                self.assertEqual(len([u for u in p.W.units if u.kind == p.P.hostage.type and u.who == "Player 8"]), 1)
                self.assertEqual((p.get("dead"), p.W.end), (0, {}))
                p.until(len(p.P.areas), b)
                self.assertEqual(p.W.end, {f"Player {b}": "Victory"})

    def test_leaving_anywhere_never_stops_the_others(self):
        for name in EXAMPLES:
            kinds = {}                                           # 종류마다 마지막 구역 하나씩
            for i, a in enumerate(design(name)["areas"]):
                kinds[a["kind"]] = i
            for i in kinds.values():
                with self.subTest(name=name, area=i):
                    p = Player(name, (2, 4))
                    p.until(i, 2)
                    p.W.leave("Player 2")
                    p.W.run(4)
                    p.until(len(p.P.areas), 4)
                    self.assertEqual(p.W.end, {"Player 4": "Victory"})

    def test_any_seat_can_play_alone_or_with_gaps(self):
        for name in EXAMPLES:
            for seats in ((3,), (6,), (2, 5), (1, 4, 6)):
                with self.subTest(name=name, seats=seats):
                    p = Player(name, seats)
                    self.assertEqual({p.my("lives", s) for s in seats}, {p.d["lives"][len(seats) - 1]})
                    p.W.run(40)
                    self.assertEqual(p.W.end, {})
                    for s in seats:
                        p.until(len(p.P.areas) - 1, s)
                    p.until(len(p.P.areas), seats[0])
                    self.assertEqual(p.W.end, {f"Player {s}": "Victory" for s in seats})

    def test_everyone_down_ends_it_without_the_empty_seats(self):
        p = Player("lab", (3, 5))
        p.W.leave("Player 3")
        for _ in range(p.d["lives"][1] + 1):
            p.W.kill(p.units(5))
            p.W.run(5)
        self.assertEqual(p.W.end, {"Player 5": "Defeat"})

    def test_hostage_death_still_loses(self):
        p = Player("lab", (2,))
        p.until(2, 2)
        p.go("hug", 2)
        p.W.kill([u for u in p.units(2) if u.kind == p.P.hostage.type])
        p.W.run(7)
        self.assertEqual(p.W.end, {"Player 2": "Defeat"})

    def test_minimap_points_at_the_next_goal(self):
        for name in EXAMPLES:
            p = Player(name)
            seen = lambda: {w for _t, w in p.W.pings["Player 1"]}
            self.assertIn("out 0", seen())
            self.assertFalse([u for u in p.W.units if u.kind == rules.EYE])      # 잠깐 비추고 지운다
            for i, a in enumerate(p.P.areas):
                p.until(i)
                p.W.pings.clear()
                p.W.run(31)                                      # 놓쳐도 30초 안에 다시 뜬다
                goal = {f"cell {i}.{k}" for k in range(len(a.get("cells", [])))} or ({f"panel {i}"} if "panel" in a else set())
                if not goal and "boss" not in a:
                    goal = {f"spot {i}.{k}" for k in range(len(a.get("pickup", {}).get("spots", [])))} or {f"out {i}"}
                self.assertEqual(seen(), goal, a["id"])
                if goal != {f"out {i}"}:                         # 할 일을 마치면 바로 승강기를 가리킨다
                    p.W.pings.clear()
                    p.solve(i)
                    p.W.run(1)
                    self.assertIn(f"out {i}", seen(), a["id"])

    def test_mines_follow_the_guide(self):
        for name in EXAMPLES:
            for seed in (1, 2, 3):
                p = Player(name, seed=seed)
                i = next(k for k, a in enumerate(p.P.areas) if a["kind"] == "mines")
                p.until(i)
                f = p.P.areas[i]["field"]
                self.assertEqual([u.kind for u in p.units()], [p.P.forms[0].type])          # 무기를 빼앗긴다
                safe = {(r, p.get(f"row {i}.{r}") - 1) for r in range(f["rows"])}
                guide, trail = next(u for u in p.W.units if u.kind == p.P.guide.type), set()
                for _ in range(600):
                    p.W.cycle()
                    trail |= {(r, c) for r in range(f["rows"]) for c in range(f["columns"]) if p.W.inside(guide, f"mine {i}.{r}.{c}")}
                self.assertEqual(trail, safe)
                r, c = 0, next(c for c in range(f["columns"]) if (0, c) not in safe)
                p.go(f"step {i}.{r}.{c}", seconds=.3)
                self.assertFalse(p.units())
                p.W.run(5)
                p.go(f"step {i}.0.{next(c for r, c in safe if r == 0)}", seconds=.3)
                self.assertTrue(p.units())

    def test_missile_opens_the_gate_and_can_be_retried(self):
        p = Player("jungle")
        i = next(k for k, a in enumerate(p.P.areas) if a["kind"] == "missile")
        p.until(i)
        p.go(f"panel {i}")
        one = [u for u in p.units() if u.kind == p.P.missile.type]
        self.assertEqual(len(one), 1)
        p.W.kill(one)
        p.W.run(7)
        self.assertEqual(len([u for u in p.units() if u.kind == p.P.missile.type]), 1)      # 터지면 다시 나온다
        self.assertTrue(p.W.find("Player 8", p.d["props"]["gate"], ""))
        next(u for u in p.units() if u.kind == p.P.missile.type).at = p.W.middle(f"target {i}")
        p.W.run(.4)
        self.assertFalse(p.W.find("Player 8", p.d["props"]["gate"], ""))

    def test_fake_boss_punishes_and_real_one_clears(self):
        p = Player("jungle")
        i = next(iter(p.P.fake))
        p.until(i)
        p.W.run(1)
        fakes = p.W.find("Player 7", p.P.fake[i].type, "")
        real = p.W.find("Player 7", p.P.boss[i].type, "")
        self.assertEqual((len(fakes), len(real), {u.hp for u in fakes}), (2, 1, {real[0].hp}))      # 체력 막대로는 못 가린다
        dogs = len(p.W.find("Player 7", p.P.dog.type, f"zone {i}"))
        p.W.kill(fakes[:1])
        p.W.run(.4)
        self.assertEqual(len(p.W.find("Player 7", p.P.dog.type, f"zone {i}")), dogs + 2)
        p.W.kill(real)
        p.W.run(.4)
        self.assertFalse(p.W.find("Player 7", p.P.fake[i].type, ""))
        self.assertEqual(p.get(f"done {i}"), 1)

    def test_patrols_wander_differently(self):
        trails = []
        for seed in (1, 2, 3):
            p = Player("lab", seed=seed)
            g = next(u for u in p.W.units if u.kind == p.P.guards["watch"].type)
            trail = []
            for _ in range(60):
                p.W.run(1)
                trail.append(tuple(round(v) for v in g.at))
            self.assertGreater(len(set(trail)), 8)               # 한자리에 서 있지 않는다
            trails.append(tuple(trail))
        self.assertEqual(len(set(trails)), 3)

    def test_strength_follows_the_number_of_people(self):
        def crowd(n):
            p = Player("lab", n)
            p.until(len(p.P.areas) - 1)
            p.W.run(1)
            return len([u for u in p.W.units if u.who == "Player 7"]), p.W.find("Player 7", p.P.boss[len(p.P.areas) - 1].type, "")[0].hp
        one, six = crowd(1), crowd(6)
        self.assertLess(one[0], six[0])
        self.assertLess(one[1], six[1])

    def test_variables_never_overlap(self):
        for name in EXAMPLES:
            R = Player(name).R
            self.assertEqual(len(set(R.vars.values())), len(R.vars))
            self.assertEqual({p for p, _u in R.vars.values()}, {"Player 7"})     # P8~P12 에 두면 게임에서 시작하자마자 진다
            used = {*R.P.units(), *R.P.d["props"].values()}
            self.assertFalse(used & {u for _p, u in R.vars.values()})             # 적이 죽을 때 값이 저절로 바뀌면 안 된다

    def test_standing_still_never_ends_the_game(self):
        for name in EXAMPLES:
            for people in (1, 6):
                with self.subTest(name=name, people=people):
                    p = Player(name, people)
                    p.W.run(120)
                    self.assertEqual((p.W.end, len(p.units()), p.my("lives")), ({}, 1, p.d["lives"][people - 1]))

    def test_refuses_variables_in_empty_seats(self):
        extra = 'Trigger("Player 1"){\nConditions:\n\tDeaths("Player 10", "Terran Academy", Exactly, 0);\n\nActions:\n\tVictory();\n}'
        with self.assertRaisesRegex(ValueError, "Player 10"):
            Player("lab", extra=extra)

    def test_extra_triggers_find_their_names(self):
        with open(os.path.join(HERE, "examples", "bonus.triggers"), encoding="utf-8") as f:
            p = Player("lab", extra=f.read(), places={"bonus": [6, 107, 3, 2]})
        before = p.my("lives")
        p.go("bonus")
        self.assertEqual(p.my("lives"), before + 1)
        with self.assertRaises(ValueError):
            Player("lab", extra="{칸:없는것}")


class Design(unittest.TestCase):
    def bad(self, change, *words, name="lab"):
        d = design(name)
        change(d)
        faults = form.shape(d) or form.judge(d, STATS)
        text = "\n".join(faults)
        for w in words:
            self.assertIn(w, text)

    def test_examples_are_clean(self):
        for name in EXAMPLES:
            d = design(name)
            self.assertEqual(form.shape(d) + form.judge(d, STATS) + recipe.damages(form.Plan(d, STATS))[1], [])

    def test_no_design_no_map(self):
        r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), "x.scx"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("NOTES.md", r.stderr)

    def test_unknown_missing_and_wrong(self):
        self.bad(lambda d: d.update(speed=3), "speed: 모르는 칸")
        self.bad(lambda d: d.pop("lives"), "lives: 빠졌습니다")
        self.bad(lambda d: d.update(lives=[1, 2]), "lives", "여섯 개")

    def test_twice_the_same_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"need": 1, "need": 2}')
            with self.assertRaises(ValueError):
                form.load(path)

    def test_wrong_cast(self):
        self.bad(lambda d: d["dog"].update(unit="Terran Marine"), "이미 씁니다")
        self.bad(lambda d: d["guards"]["watch"].update(unit="Terran Goliath"), "guards.watch", "알아채는 거리")
        self.bad(lambda d: d["forms"][0].update(unit="Infested Duran"), "무기가 없는 유닛")
        self.bad(lambda d: d["forms"][4].update(unit="Aldaris (Templar)"), "하늘을 못 쏩니다")
        self.bad(lambda d: d["forms"][3].update(unit="Hunter Killer (Hydralisk)"), "저격수의", "길어야")
        self.bad(lambda d: next(a for a in d["areas"] if a.get("boss", {}).get("style") == "fake")["boss"].update(fake="Terran Ghost"), "그림이 같은 짝", name="jungle")

    def test_boss_that_dies_at_once(self):
        self.bad(lambda d: d["areas"][-1]["boss"].update(share=[16, 16, 16, 16, 16, 16]), "만에 죽습니다", "6명")

    def test_wrong_flow(self):
        self.bad(lambda d: d["areas"].pop(0), "areas[0]", name="jungle")
        self.bad(lambda d: d["areas"].append(d["areas"].pop(0)), "areas 의 마지막")
        self.bad(lambda d: d["areas"][1]["guards"][1].update(who="watch"), "who 가 저마다 달라야")
        self.bad(lambda d: d["areas"][0]["guards"][0].update(nodes=[[5, 20], [9, 8]]), "들어오자마자")
        self.bad(lambda d: d["areas"][0].update(at=[40, 98]), "겹칩니다")

    def test_weapon_already_in_hand(self):
        self.bad(lambda d: d["areas"][5]["pickup"].update(form="pistol"), "주울 까닭이 없습니다")

    def test_words(self):
        self.bad(lambda d: d["text"].update(dead="죽었습니다"), "{수}")
        self.bad(lambda d: d["text"].update(win="인질을(를) 구했습니다"), "받침")
        self.bad(lambda d: d["text"].update(win="{보라}이김"), "모르는 표시")

    def test_copying_an_example_is_refused(self):
        d = design("lab")
        for a in d["areas"]:                                      # 좌우로 뒤집고 글만 그대로 둔다
            w = a["size"][0]
            a["floor"] = [[s[0], w - s[1] - s[3], *s[2:]] if s[0] == "b" else [s[0], w - s[1], *s[2:]] if s[0] == "o" else
                          [s[0], s[1], *(w - v if k % 2 == 0 else v for k, v in enumerate(s[2:]))] for s in a["floor"]]
        text = "\n".join(recipe.likeness(d, design("lab"), "lab.json"))
        for word in ("floor", "차례", "글", "수치"):
            self.assertIn(word, text)
        self.assertEqual(recipe.likeness(design("jungle"), design("lab"), "lab.json"), [])

    def test_all_words_come_from_the_design(self):
        """글을 모두 표시로 바꾸면 트리거에 다른 한글이 남지 않는다."""
        d = design("jungle")
        d["text"] = {k: "#{수}" if k == "dead" else "#" for k in d["text"]}
        d.update(objectives="#", board="#", briefing=["#"] * 3)
        for a in d["areas"]:
            a["enter"] = "#"
            for k in ("pickup", "boss"):
                if k in a:
                    a[k]["say"] = "#"
        R = rules.Rules(form.Plan(d, STATS))
        self.assertFalse(re.findall("[가-힣]+", R.build() + recipe.briefing(d, R)))


class Ground(unittest.TestCase):
    def test_examples(self):
        for name in EXAMPLES:
            P, land, W = survey(design(name))
            self.assertEqual(recipe.terrain_faults(P, land, W), [])

    def test_walls_hide(self):
        P, land, W = survey(design("lab"))
        i = next(k for k, a in enumerate(P.areas) if a["id"] == "garage")
        left, right = P.at(i, (4, 10)), P.at(i, (28, 10))
        self.assertFalse(land.sees(left, right))                  # 사이에 벽 조각이 둘 있다
        self.assertTrue(land.sees(P.at(i, (5, 14)), P.at(i, (27, 14))))

    def test_every_tileset_keeps_rooms_apart(self):
        """타일셋 여덟 가지에서 방이 새지 않고 벽이 시야를 가린다. 셋씩만 본다."""
        for t in (0, 3, 6):
            d = {"map": {"size": [64, 64], "tileset": t, "seed": 2, "ground": [[ground.SETS[t][3][0], .3]]},
                 "areas": [{"at": [2, 2], "size": [28, 28], "floor": [["b", 2, 2, 24, 24]], "cover": [[11, 12, 6, 4]]}, {"at": [32, 2], "size": [30, 28], "floor": [["o", 16, 14, 11, 10]]}]}
            with tempfile.TemporaryDirectory() as tmp:
                land = ground.Land(recipe.dig(os.path.join(tmp, os.path.basename(tmp) + ".scx"), d), scmap, d)
            a, b = land.pool(8, 16), land.pool(48, 16)
            self.assertTrue(a and b and not a & b, ground.SETS[t][0])
            self.assertFalse(land.sees((8, 16), (24, 16)), ground.SETS[t][0])


class Refuse(unittest.TestCase):
    """망친 설계를 거절한다."""

    def faults(self, change, name="lab"):
        d = design(name)
        change(d)
        P, land, W = survey(d)
        return "\n".join(recipe.terrain_faults(P, land, W))

    def test_blocked_road(self):
        self.assertIn("걸어서 못 갑니다", self.faults(lambda d: area(d, "sneak").update(cover=[[18, 2, 4, 12]])))

    def test_patrol_that_sees_nothing(self):
        def corner(d):
            d["areas"][1]["guards"] = [{"who": "watch", "nodes": [[29, 13], [29, 15]]}]
            d["areas"][1]["pickup"]["spots"] = [[5, 6], [5, 12]]
        self.assertIn("순찰이 한 번도 못 보는 길", self.faults(corner))

    def test_gate_with_a_gap(self):
        self.assertIn(".gate", self.faults(lambda d: area(d, "missile").update(gate=[22, 20, 3, 4])))

    def test_missile_road_open_to_walkers(self):
        self.assertIn(".launch", self.faults(lambda d: area(d, "missile")["floor"].append(["r", 3.4, 7, 8, 7, 24])))

    def test_beacon_in_the_wall(self):
        """가운데는 바닥이어도 비콘 몸이 벽에 걸리면 알린다."""
        def edge(d):
            P, land, W = survey(d)
            a = d["areas"][1]
            pool, (ox, oy) = W[1].pools[0], a["at"]
            x, y = min(q for q in pool if (q[0] - 1, q[1]) not in pool and q[1] == oy + 14)
            a["pickup"]["spots"][0] = [x - ox, y - oy]
        self.assertIn("비콘(3x2타일)이 벽에 걸립니다", self.faults(edge))

    def judge(self, change, key, name="lab"):
        """한 가지 사람만 돌려 본다. 기준은 그대로 쓴다."""
        d = design(name)
        change(d)
        P, land, W = survey(d)
        games, low, high = watch.GOALS[key]
        won = watch.rate(watch.measure(P, W, key[1], key[0], 16))
        return won, low, high

    def test_too_easy(self):
        def soft(d):
            for g in [*d["guards"].values(), d["dog"], *(a["boss"] for a in d["areas"] if "boss" in a)]:
                g["damage"] = 1
        won, _low, high = self.judge(soft, (1, "careful"))
        self.assertGreater(won, high)

    def test_too_hard(self):
        def cruel(d):
            for g in d["guards"].values():
                g["damage"] *= 5
        won, low, _high = self.judge(cruel, (1, "careful"))
        self.assertLess(won, low)

    def test_command_line_refuses_and_leaves_no_map(self):
        d = design("lab")
        area(d, "sneak")["cover"] = [[18, 2, 4, 12]]
        with tempfile.TemporaryDirectory() as tmp:
            path, out = os.path.join(tmp, "a.json"), os.path.join(tmp, "a.scx")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False)
            r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), "--design", path, out], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("걸어서 못 갑니다", r.stderr)
            self.assertIn("[닮음]", r.stderr)                     # 예시를 고친 것이라 닮음도 함께 알린다
            self.assertFalse(os.path.exists(out))


class Level(unittest.TestCase):
    def test_examples(self):
        for name in EXAMPLES:
            P, _land, W = survey(design(name))
            report, bad = watch.judge(P, W)
            self.assertEqual(bad, [], f"{name}\n{report}")


class Map(unittest.TestCase):
    def test_build_and_reread(self):
        name = "jungle"
        d = design(name)
        P = form.Plan(d, STATS)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "m.scx")
            recipe.build(out, P, STATS)
            check = subprocess.run([sys.executable, os.path.join(SCRIPTS, "check_map.py"), out], capture_output=True, text=True)
            self.assertEqual(check.returncode, 0, check.stdout)
            self.assertEqual(subprocess.run([sys.executable, os.path.join(SCRIPTS, "check_buttons.py"), out], capture_output=True).returncode, 0)
            cli = scmap.Cli(out)
            self.assertNotIn("Memory", cli.trigger_text())         # EUD 를 쓰지 않는다
            self.assertEqual(len(replay.parse(cli.trigger_text().replace("\r", ""))), len(replay.parse(rules.Rules(P).build())))
            have = collections.Counter(u["owner"] for u in cli.units() if u["type_name"] != "Start Location")
            self.assertEqual(set(have), {8})                       # 요원과 적은 모두 트리거가 만든다. 없는 사람의 유닛이 남지 않는다

    def test_other_units_and_extras(self):
        """유닛을 바꾸고 트리거와 물건을 얹어도 지어진다."""
        d = design("lab")
        d["guards"]["heavy"].update(unit="Fenix (Zealot)")
        d["forms"][2].update(unit="Infested Duran")
        self.assertEqual(form.judge(d, STATS), [])
        P = form.Plan(d, STATS)
        with open(os.path.join(HERE, "examples", "bonus.triggers"), encoding="utf-8") as f:
            extra = f.read()
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "m.scx")
            recipe.build(out, P, STATS, extra, form.load(os.path.join(HERE, "examples", "bonus.objects.json")))
            text = scmap.Cli(out).trigger_text()
            self.assertIn("Fenix (Zealot)", text)
            self.assertNotIn("Protoss Zealot", text)
            self.assertIn('"bonus"', text)


if __name__ == "__main__":
    unittest.main()
