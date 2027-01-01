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
ALL = (*EXAMPLES, "prison", "castle")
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
        if a["kind"] == "steal":
            self.go(f"loot {i}.{self.get(f'loot {i}') - 1}", who)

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
        lives = p.d["lives"]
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
        for _ in range(p.d["lives"] + 1):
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
                    self.assertEqual({p.my("lives", s) for s in seats}, {p.d["lives"]})
                    p.W.run(40)
                    self.assertEqual(p.W.end, {})
                    for s in seats:
                        p.until(len(p.P.areas) - 1, s)
                    p.until(len(p.P.areas), seats[0])
                    self.assertEqual(p.W.end, {f"Player {s}": "Victory" for s in seats})

    def test_everyone_down_ends_it_without_the_empty_seats(self):
        p = Player("lab", (3, 5))
        p.W.leave("Player 3")
        for _ in range(p.d["lives"] + 1):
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

    def test_same_foes_whatever_the_crowd(self):
        """인원수 보정은 꺼져 있다. scale 을 적고 표를 주면 켜진다."""
        def crowd(n, change=None):
            p = Player("lab", n, change=change)
            p.W.run(1)
            return len([u for u in p.W.units if u.who == "Player 7"]), p.my("lives")
        self.assertEqual(crowd(1), crowd(6))

        def scaled(d):
            d.update(scale="사람이 많으면 적도 많게", lives=[5, 4, 3, 2, 1, 0])
            d["areas"][0]["guards"][0]["count"] = [1, 1, 2, 2, 3, 3]
        one, six = crowd(1, scaled), crowd(6, scaled)
        self.assertEqual((six[0] - one[0], one[1], six[1]), (2, 5, 0))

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
                    self.assertEqual((p.W.end, len(p.units()), p.my("lives")), ({}, 1, p.d["lives"]))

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


class Paths(unittest.TestCase):
    """갈림길, 경보, 드론, 시간 제한 같은 고르는 규칙."""

    def ride(self, p, name, who=1):
        p.go(name, who, sum(p.d["lift"]) + 1)

    def test_fork_and_back(self):
        """숙소 쪽 갈림길로 가고, 카드를 가지러 갔다가 운동장으로 돌아와 앞으로 간다."""
        p = Player("prison", (2,), change=lambda d: d["alarm"].update(near=1))
        n, me = p.P.no, 2
        area = lambda: p.P.areas[p.my("area", me) - 1]["id"]
        self.ride(p, f"out {n['cell']}", me)
        self.ride(p, f"door {n['block']}.0", me)
        self.assertEqual(area(), "bunk")
        self.ride(p, f"out {n['bunk']}", me)
        self.ride(p, f"out {n['yard']}", me)
        self.assertEqual(area(), "yard")                         # 카드 없이는 못 간다
        self.assertIn(rules.esc(p.d["text"]["locked"]), p.W.said["Player 2"])
        self.ride(p, f"door {n['yard']}.0", me)
        self.assertEqual(area(), "control")
        p.solve(n["control"], me)
        self.assertEqual(p.get(f"done {n['control']}"), 1)
        self.ride(p, f"out {n['control']}", me)
        self.assertEqual(area(), "yard")
        self.ride(p, f"out {n['yard']}", me)
        self.assertEqual(area(), "ward")

    def test_hub_takes_any_order(self):
        for order in (["dungeon", "library"], ["library", "chapel", "dungeon"]):
            with self.subTest(order=order):
                p = Player("castle", (4,))
                n, me = p.P.no, 4
                hall, doors = n["hall"], {x["to"]: x["name"] for x in p.P.exits(n["hall"])}
                p.solve(n["moat"], me); self.ride(p, f"out {n['moat']}", me)
                p.solve(n["armory"], me); self.ride(p, f"out {n['armory']}", me)
                for k in order:
                    self.assertEqual(p.my("area", me), hall + 1)
                    self.ride(p, doors[n[k]], me)
                    self.assertEqual(p.my("area", me), n[k] + 1)
                    p.solve(n[k], me)
                    self.ride(p, f"out {n[k]}", me)
                self.ride(p, f"out {hall}", me)
                for k in ("vault", "sewer"):
                    self.assertEqual(p.my("area", me), n[k] + 1, k)
                    p.solve(n[k], me)
                    self.ride(p, f"out {n[k]}", me)
                p.W.run(6)
                self.assertEqual(p.W.end, {"Player 4": "Victory"})

    def test_all_aboard(self):
        """모두 타야 이기는 맵. 재투입이 끝난 사람과 나간 사람은 안 기다린다."""
        def solo(d):
            d["areas"] = [d["areas"][0], d["areas"][-1]]
            d.pop("need"), d.pop("hostage")
        p = Player("prison", (1, 2, 3), change=solo)
        for who in (1, 2, 3):
            self.ride(p, "out 0", who)
        self.ride(p, "out 1", 1)
        self.assertEqual(p.W.end, {})
        self.assertIn(rules.esc(p.d["text"]["team"]), p.W.said["Player 1"])
        p.W.leave("Player 3")
        self.ride(p, "out 1", 2)
        for who in (1, 2):
            p.go("out 1", who, .1)
        p.W.run(sum(p.d["lift"]) + 7)
        self.assertEqual(p.W.end, {"Player 1": "Victory", "Player 2": "Victory"})

    def near(self, p, i, who=1):
        """경비 하나를 사람 곁에 붙인다."""
        guard = next(u for u in p.W.units if u.who == "Player 7" and p.W.inside(u, f"zone {i}"))
        guard.at, guard.goal = p.units(who)[0].at, None
        return guard

    def test_alarm_brings_backup_and_calms_down(self):
        p = Player("prison", (1,))
        p.go("out 0", seconds=0)
        p.W.units = [u for u in p.W.units if u.who != "Player 7" or u is self.near(p, 0)][:]
        p.W.cycle(); p.W.cycle()
        self.assertEqual((p.get("rings"), len(p.W.find("Player 7", p.P.backup.type, ""))), (1, 1))
        self.assertIn(rules.esc(p.d["text"]["alarm"].replace("{수}", str(p.d["alarm"]["limit"] - 1))), p.W.said["Player 1"])
        self.assertGreater(p.get("alert 0"), 0)
        for u in p.units():
            u.at = p.W.middle("in 0")
        p.W.units = [u for u in p.W.units if u.who != "Player 7" or u.kind == p.P.backup.type]
        p.W.run(p.d["alarm"]["last"] + 14)
        self.assertEqual((p.get("alert 0"), len(p.W.find("Player 7", p.P.backup.type, ""))), (0, 0))      # 돌아가 사라진다
        self.assertIn(rules.esc(p.d["text"]["calm"]), p.W.said["Player 1"])

    def test_alarm_locks_the_lift_and_counts_to_defeat(self):
        p = Player("prison", (1,), change=lambda d: d["alarm"].update(limit=2))
        i = 0
        p.W.deaths[p.R.slot("alert 0")] = 999                    # 울리는 중에는 못 탄다
        p.go("out 0", seconds=sum(p.d["lift"]) + 1)
        self.assertEqual(p.my("area"), 1)
        p.W.deaths[p.R.slot("alert 0")] = 0
        for _ in range(2):
            p.W.deaths[p.R.slot("alert 0")] = 0
            for u in p.units():
                u.at = p.W.middle("in 0")
            self.near(p, i)
            p.W.cycle(); p.W.cycle()
        p.W.run(6)
        self.assertEqual(p.W.end, {"Player 1": "Defeat"})
        self.assertIn(rules.esc(p.d["text"]["lose_alarm"]), p.W.said["Player 1"])

    def test_alarm_when_a_guard_or_a_friend_falls(self):
        p = Player("castle", (1,))
        guard = next(u for u in p.W.units if u.kind == p.P.guards["watch"].type)
        p.W.kill([guard])
        p.W.run(.5)
        self.assertEqual(p.get("rings"), 1)
        p.W.deaths[p.R.slot("alert 0")] = 0
        p.W.kill(p.units())
        p.W.run(.5)
        self.assertEqual(p.get("rings"), 2)

    def test_drone_rings_only_while_it_hovers(self):
        p = Player("prison", (1,))
        i = p.P.no["vent"]
        self.ride(p, "out 0"); self.ride(p, "out 1")
        self.assertEqual(p.my("area"), i + 1)
        e, seen = p.P.areas[i]["eyes"][0], set()
        for _ in range(round((e["on"] + e["off"]) * 2 / replay.STEP)):
            p.W.cycle()
            up = bool(p.W.find("Player 8", p.d["props"]["drone"], "", f"eye {i}.0"))
            lit = 2 <= p.get(f"eye {i}.0") <= rules.cyc(e["on"])
            seen.add((up, lit))
            if lit:
                self.assertTrue(up)                              # 걸릴 때는 늘 눈에 보인다
        self.assertIn((False, False), seen)
        while p.get(f"eye {i}.0") <= rules.cyc(e["on"]) + 1:
            p.W.cycle()
        before = p.get("rings")
        p.go(f"eye {i}.0", seconds=.2)
        self.assertEqual(p.get("rings"), before)
        p.W.run(e["off"] + 1)
        self.assertGreater(p.get("rings"), before)

    def test_deadly_drone(self):
        def deadly(d):
            d["text"]["eye"] = "{빨강}탔습니다."
            next(a for a in d["areas"] if a["id"] == "vent")["eyes"][0]["does"] = "죽음"
        p = Player("prison", (1,), change=deadly)
        i = p.P.no["vent"]
        self.ride(p, "out 0"); self.ride(p, "out 1")
        p.go(f"eye {i}.0", seconds=7)
        self.assertEqual(p.my("lives"), p.d["lives"] - 1)

    def test_lure_and_extra_life(self):
        p = Player("castle", (1,), change=lambda d: (d["areas"][0].update(lures=[[9, 27]], extra=[[31, 27]]), d["props"].update(lure="Zerg Beacon", lure_name="종"), d["text"].update(lure="{노랑}종")))
        lives = p.my("lives")
        p.go("extra 0.0")
        self.assertEqual(p.my("lives"), lives + 1)
        p.go("in 0"); p.go("extra 0.0")
        self.assertEqual(p.my("lives"), lives + 1)               # 한 사람이 한 번
        p.go("lure 0.0", seconds=.1)
        p.go("in 0", seconds=.1)
        guards = [u for u in p.W.units if u.who == "Player 7"]
        self.assertTrue(guards and all(u.goal == p.W.middle("lure 0.0") for u in guards))

    def test_escape_clock(self):
        p = Player("prison", (1,), change=lambda d: d["escape"].update({"from": "cell", "clock": 30}))
        self.assertIn(rules.esc(p.d["escape"]["say"]), p.W.said["Player 1"])
        p.W.run(12)
        self.assertEqual(p.W.end, {})
        p.W.run(12)
        self.assertEqual(p.W.end, {"Player 1": "Defeat"})
        self.assertIn(rules.esc(p.d["text"]["lose_time"]), p.W.said["Player 1"])

    def test_boss_gets_angry_with_time(self):
        p = Player("castle", (1,))
        i, r = p.P.no["vault"], p.P.areas[p.P.no["vault"]]["boss"]["rage"]
        p.W.deaths[p.R.slot(f"reach {i}")] = 1
        p.W.run(r["after"] - 5)
        self.assertEqual(len(p.W.find("Player 7", p.P.dog.type, "", f"zone {i}")), 0)
        p.W.run(6)
        self.assertEqual(len(p.W.find("Player 7", p.P.dog.type, "", f"zone {i}")), r["call"])

    def test_steady_patrol_keeps_its_order(self):
        p = Player("prison", (1,))
        k = next(k for k, row in enumerate(p.P.patrols) if row[5] and row[0] == p.P.no["yard"] or row[5])
        u = next(u for u in p.W.units if u.kind == p.P.patrols[k][1].type and p.W.inside(u, f"zone {p.P.patrols[k][0]}"))
        stops = []
        for _ in range(900):
            p.W.cycle()
            here = [j for j in range(len(p.P.patrols[k][2])) if p.W.inside(u, f"node {k}.{j}")]
            if here and (not stops or stops[-1] != here[0]):
                stops.append(here[0])
        n = len(p.P.patrols[k][2])
        self.assertTrue(len(stops) > 3 and all((b - a) % n == 1 for a, b in zip(stops, stops[1:])), stops)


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
        self.bad(lambda d: d["guards"]["watch"].update(unit="Terran Ghost"), "guards.watch", "알아챕니다")
        self.bad(lambda d: d["forms"][0].update(unit="Infested Duran"), "damage 를 적고")
        self.bad(lambda d: d["forms"][4].update(unit="Aldaris (Templar)"), "하늘을 쏘는 무기")
        self.bad(lambda d: d["hostage"].update(unit="Terran SCV"), "일꾼")
        self.bad(lambda d: next(a for a in d["areas"] if a.get("boss", {}).get("style") == "fake")["boss"].update(fake="Terran Ghost"), "그림이 같은 짝", name="jungle")

    def test_boss_that_dies_at_once(self):
        self.bad(lambda d: d["areas"][-1]["boss"].update(hp=100), "만에 죽습니다", "3명")

    def test_wrong_flow(self):
        self.bad(lambda d: d["areas"][3].update(need=["roof"]), "갇히는 길")
        self.bad(lambda d: next(a for a in d["areas"] if a["id"] == "yard").pop("doors"), "못 들어가는 구역", name="prison")
        self.bad(lambda d: next(a for a in d["areas"] if a["id"] == "hall").pop("need"), "갇히는 길", name="castle")     # 동료를 안 구하고 앞으로 가 버릴 수 있다
        self.bad(lambda d: d.update(lives=[4, 3, 2, 1, 1, 1]), "보정은 사용자가 바랄 때만")
        self.bad(lambda d: d["areas"][-1].update(next="gate"), "나가는 승강기가 없습니다")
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


def cut(d, *drop):
    """구역을 빼고 앞뒤를 잇는다."""
    d["areas"] = [a for a in d["areas"] if a["id"] not in drop and a["kind"] not in drop]
    rescue = sum(a["kind"] == "hostage" for a in d["areas"])
    d.pop("need", None)
    if rescue:
        d["need"] = rescue


def three_strikes(d):
    d["alarm"] = {"near": 1, "last": 10, "limit": 3, "count": 2, "backup": {"unit": "Terran Ghost", "name": "증원", "hp": 60, "damage": 8}}
    d["text"].update(alarm="{빨강}경보!{기본} {흰색}{수}번{기본} 남았습니다.", calm="{초록}조용해졌습니다.", lose_alarm="{빨강}너무 많이 들켰습니다.")


def twice(d):
    wire = next(a for a in d["areas"] if a["kind"] == "missile")
    cut(d, "hostage", "boss", "mines")
    d["areas"].insert(1, {**copy.deepcopy(wire), "id": "wire2", "at": [0, 0]})


def puzzle(d):
    for a in d["areas"]:
        for g in a.get("guards", []):
            g.update(order="차례", beat=3)
    d["bend"] = {"memorize": "정해진 길을 도는 경비를 보고 외우는 퍼즐로"}


def caught(d):
    cut(d, *[a["id"] for a in d["areas"][:7]])
    d["areas"][0].pop("strip")


def easy(d):
    d.update(difficulty="쉬움", lives=6)
    for g in [*d["guards"].values(), d["dog"], *(a["boss"] for a in d["areas"] if "boss" in a)]:
        g["damage"] = round(g["damage"] * .7)


def brutal(d):
    d.update(difficulty="아주 어려움", lives=0)


REQUESTS = {                                       # 사용자가 할 법한 말 → (바탕 설계, 고치는 것). 코드는 안 고친다
    "보스 없이 숨기만 하게": ("jungle", lambda d: cut(d, "boss")),
    "지뢰밭은 빼 줘": ("lab", lambda d: cut(d, "mines")),
    "미사일은 두 번 나오게": ("lab", twice),
    "세 번 들키면 지게": ("jungle", three_strikes),
    "정해진 길을 도는 경비를 보고 외우는 퍼즐로": ("jungle", puzzle),
    "붙잡힌 채 지뢰밭에서 시작하게": ("lab", caught),
    "둘이서만 하는 짧은 맵으로": ("jungle", lambda d: (cut(d, *[a["id"] for a in d["areas"][5:]]), d.update(players=2, crew=2, minutes=3))),
    "길 안내 없이 스스로 찾게": ("prison", lambda d: d.update(lead=[0, 0])),
    "은신을 쓰게 해 줘": ("lab", lambda d: (d["forms"][1].update(unit="Sarah Kerrigan (Ghost)"), next(a for a in d["areas"] if a["id"] == "hall")["boss"].update(unit="Infested Duran"), d.update(skills=["은신"]))),
    "보스가 오래 끌면 사나워지게": ("lab", lambda d: d["areas"][-1]["boss"].update(rage={"after": 40, "pace": 1.5, "call": 2})),
    "모두 모여야 끝나게": ("lab", lambda d: (d.update(win="모두"), d["text"].update(team="{노랑}동료를 기다립니다."))),
    "사람이 많으면 적도 늘게": ("lab", lambda d: (d.update(scale="여럿이면 더 어렵게"), d["areas"][0]["guards"][0].update(count=[1, 1, 1, 2, 2, 3]))),
    "누구나 깨는 쉬운 맵으로": ("lab", easy),
    "아주 어렵게": ("prison", brutal),
}


class Requests(unittest.TestCase):
    """말로 부탁한 것이 설계만 고쳐서 되고, 끝까지 가진다."""

    def test_design_alone_is_enough(self):
        for say, (name, change) in REQUESTS.items():
            with self.subTest(say):
                d = design(name)
                change(d)
                self.assertEqual(form.shape(d) or form.judge(d, STATS), [])
                P = form.Plan(d, STATS)
                self.assertLess(len(rules.places(P)), recipe.PLACES)
                self.assertTrue(replay.parse(rules.Rules(P).build()))
                if name != "prison":                             # 갈림길이 없는 설계는 처음부터 끝까지 가 본다
                    p = Player(name, (2,), change=change)
                    p.until(len(P.areas), 2)
                    p.W.run(6)
                    self.assertEqual(p.W.end, {"Player 2": "Victory"})


class Ground(unittest.TestCase):
    def test_examples(self):
        for name in ALL:
            P, land, W = survey(design(name))
            self.assertEqual(recipe.terrain_faults(P, land, W)[0], [])

    def test_walls_hide(self):
        P, land, W = survey(design("lab"))
        i = next(k for k, a in enumerate(P.areas) if a["id"] == "garage")
        left, right = P.at(i, (4, 10)), P.at(i, (28, 10))
        self.assertFalse(land.sees(left, right))                  # 사이에 벽 조각이 둘 있다
        self.assertTrue(land.sees(P.at(i, (5, 14)), P.at(i, (27, 14))))

    def test_every_tileset_keeps_rooms_apart(self):
        """타일셋 여덟 가지에서 방이 새지 않고 벽이 시야를 가린다. 셋씩만 본다."""
        for t in (0, 3, 6):
            d = {"map": {"size": [64, 64], "tileset": t, "style": "붓", "seed": 2, "ground": [[ground.SETS[t][3][0], .3]]},
                 "areas": [{"at": [2, 2], "size": [28, 28], "floor": [["b", 2, 2, 24, 24]], "cover": [[11, 12, 6, 4]]}, {"at": [32, 2], "size": [30, 28], "floor": [["o", 16, 14, 11, 10]]}]}
            with tempfile.TemporaryDirectory() as tmp:
                land = ground.Land(recipe.dig(os.path.join(tmp, os.path.basename(tmp) + ".scx"), d), scmap, d)
            a, b = land.pool(8, 16), land.pool(48, 16)
            self.assertTrue(a and b and not a & b, ground.SETS[t][0])
            self.assertFalse(land.sees((8, 16), (24, 16)), ground.SETS[t][0])


    def test_square_rooms_in_every_tileset(self):
        """네모 방. 벽이 새지 않고 시야를 가리며, 구덩이는 막되 가리지 않는다."""
        for t in sorted(ground.WALLS):
            d = {"map": {"size": [64, 64], "tileset": t, "style": "네모", "outside": "검정", "seed": 3, "ground": [[ground.SETS[t][3][0], .4]]},
                 "areas": [{"at": [2, 2], "size": [28, 28], "floor": [["b", 2, 2, 24, 22]], "cover": [[12, 4, 2, 6]], "pit": [[10, 14, 8, 4]]}, {"at": [32, 2], "size": [28, 28], "floor": [["b", 2, 2, 24, 22]]}]}
            with tempfile.TemporaryDirectory() as tmp:
                land = ground.Land(recipe.dig(os.path.join(tmp, os.path.basename(tmp) + ".scx"), d), scmap, d)
            a, b = land.pool(6, 8), land.pool(38, 8)
            self.assertEqual((len(a), len(b)), (24 * 22 - 2 * 6 - 8 * 4, 24 * 22), ground.SETS[t][0])
            self.assertFalse(land.sees((8, 8), (24, 8)), ground.SETS[t][0])          # 벽 너머
            self.assertTrue(land.sees((8, 18), (24, 18)), ground.SETS[t][0])         # 구덩이 너머
            self.assertFalse((14, 17) in a)


class Refuse(unittest.TestCase):
    """망친 설계를 거절한다."""

    def faults(self, change, name="lab"):
        d = design(name)
        change(d)
        P, land, W = survey(d)
        return "\n".join(sum(recipe.terrain_faults(P, land, W), []))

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
        games, low, high = watch.goals(d)[key]
        won = watch.rate(watch.measure(P, W, key[1], key[0], 16))
        return won, low, high

    def test_too_easy(self):
        def soft(d):
            for g in [*d["guards"].values(), d["dog"], *(a["boss"] for a in d["areas"] if "boss" in a)]:
                g["damage"] = 1
        won, _low, high = self.judge(soft, (3, "careful"))
        self.assertGreater(won, high)

    def test_too_hard(self):
        def cruel(d):
            for g in d["guards"].values():
                g["damage"] *= 5
        won, low, _high = self.judge(cruel, (3, "careful"))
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
        for name in ALL:
            P, _land, W = survey(design(name))
            report, bad, _tips = watch.judge(P, W)
            self.assertEqual(bad, [], f"{name}\n{report}")


class Map(unittest.TestCase):
    def test_build_and_reread(self):
        for name in ("jungle", "prison"):
            with self.subTest(name=name):
                self.build(name)

    def build(self, name):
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
            self.assertEqual(len([u for u in cli.units() if u["type_name"] == "Start Location"]), d["players"] + 2)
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
