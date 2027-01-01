"""배운 맵 없이 도는 시험. SPLASH_CLI 와 SC_INSTALL 이 필요하다. 오래 걸리면 묶음을 나눠 돌린다.

    python3 test_recipe.py Rules Design Units      # 1분쯤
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
        return self.W.deaths[self.R.vars[name]] if name in self.R.vars else 0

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
        if a["kind"] == "hostage" and not self.get(f"done {i}"):
            self.go("hug", who)
        if a["kind"] == "missile" and not self.get(f"done {i}"):
            self.go(f"panel {i}", who)
            for u in self.units(who):
                if u.kind == self.P.missile.type:
                    u.at = self.W.middle(f"target {i}")
            self.W.run(.4)
        if a.get("boss", {}).get("must"):
            self.W.kill(self.W.find("Player 7", self.P.boss[i].type, ""))
            self.W.run(.4)
        if "pickup" in a:
            self.go(f"spot {i}.{self.get(f'spot {i}') - 1 if f'spot {i}' in self.P.draws() else 0}", who)
        if a["kind"] == "steal":
            self.go(f"loot {i}.{self.get(f'loot {i}') - 1 if f'loot {i}' in self.P.draws() else 0}", who)

    def ride(self, i, x, who=1):
        """나가는 곳 x 로 간다. 문이면 열고 걸어 넘어간다."""
        self.go(x["name"], who, .4 if x["door"] else sum(self.P.d["lift"]) + 1)
        if x["door"]:
            self.go(f"in {x['to']}", who)

    def leave(self, i, who=1):
        self.ride(i, self.P.exits(i)[0], who)

    def next(self, goal, who=1):
        """지금 구역의 할 일을 마쳤을 때 goal 로 가는 첫걸음. (나가는 곳, 되돌아가는 구역)."""
        P = self.P
        done = frozenset([k for k in range(len(P.areas)) if self.get(f"done {k}")] + [n for _i, _j, n, _b in P.leaves if self.get(f"open {n}")])
        start = (self.my("area", who) - 1, self.my("form", who), done)
        todo, seen = [(start, None)], {start}
        for (i, f, had), first in todo:
            if i == goal:
                return first
            f, had = max(f, P.gives.get(i, f)), had | {i}
            steps = [((x, None), x["to"] if x["to"] is not None else len(P.areas), had | ({x["name"]} if x["door"] else set())) for x in P.exits(i) if set(x["need"]) <= had and f >= x["form"]]
            steps += [((None, k), k, had) for k, j, n, _b in P.leaves if j == i and n in had]
            for step, to, now in steps:
                state = (to, min(f, P.strip.get(to, f)), now)
                if state not in seen:
                    seen.add(state)
                    todo.append((state, first or step))
        raise AssertionError(f"{goal} 로 가는 길이 없습니다")

    def until(self, goal, who=1):
        """할 일을 하며 goal 구역까지 간다. 구역 수를 주면 끝까지 간다."""
        for _ in range(60):
            i = self.my("area", who) - 1
            if i == goal or f"Player {who}" in self.W.end:
                return
            self.solve(i, who)
            x, back = self.next(goal, who)
            if x:
                self.ride(i, x, who)
            else:
                self.go(f"in {back}", who)
            if goal == len(self.P.areas) and x and x["to"] is None:
                return self.W.run(6)
        raise AssertionError("길을 잃었습니다")


def lives(n):
    """다시 들어올 수 있는 맵으로 바꾼다."""
    def change(d):
        d.update(lives=n, board="남은 목숨")
        d["text"].update(dead="쓰러짐 {수}", back="다시")
    return change


def area_of(p, **want):
    return next(i for i, a in enumerate(p.P.areas) if all(a.get(k) == v for k, v in want.items()))


class Rules(unittest.TestCase):
    def test_plays_to_the_end(self):
        for name in ALL:
            for people in (1, 2, 6):
                if people > design(name)["players"]:
                    continue
                with self.subTest(name=name, people=people):                 # 한 사람씩 차례로 걷게 하므로 시계는 넉넉히 준다
                    p = Player(name, people, seed=people, change=(lambda d: (d["alarm"].pop("near"), d["alarm"].update(last=4), d["escape"].update(clock=900))) if name == "prison" else None)
                    for who in range(1, people + 1) if p.d["win"] == "모두" else [1]:
                        p.until(len(p.P.areas), who)
                    for who in range(1, people + 1) if p.d["win"] == "모두" else []:
                        p.go(f"out {len(p.P.areas) - 1}", who, .1)
                    p.W.run(sum(p.P.d["lift"]) + 7)
                    self.assertEqual({v for v in p.W.end.values()}, {"Victory"})
                    self.assertEqual(len(p.W.end), people)

    def test_places_are_the_same_every_game(self):
        """아무 말이 없으면 무기, 경비, 지뢰가 판마다 같다. 주사위는 설계가 적을 때만 나온다."""
        for name in EXAMPLES:
            p = Player(name)
            self.assertEqual(p.P.draws(), {})
            self.assertNotIn("randomize", p.R.build())
        several = lambda d: d["areas"][1]["pickup"].update(spots=[[13, 25], [6, 24], [7, 9]])
        self.assertGreater(len({Player("lab", seed=s, change=several).get("spot 1") for s in range(8)}), 1)

    def test_door_opens_for_the_right_weapon_and_stays_open(self):
        """맞는 무기를 든 사람이 앞에 서면 열리고, 그 뒤로는 누구나 걸어서 오간다."""
        p = Player("lab", 2)
        p.until(1)
        x = p.P.exits(1)[0]
        gate = lambda: p.W.find("Player 8", p.d["props"]["gate"], "", f"leaf {x['name']}")
        p.go(x["name"], seconds=3)
        self.assertTrue(gate())                                 # 권총 없이는 안 열린다
        self.assertIn(rules.esc(p.d["text"]["locked"]), p.W.said["Player 1"])
        p.solve(1)
        p.go(x["name"])
        self.assertFalse(gate())
        p.go("in 2")
        self.assertEqual(p.my("area"), 3)
        p.until(1, 2)
        p.go("in 2", 2)                                         # 맨손인 사람도 열린 문으로 지나간다
        self.assertEqual((p.my("area", 2), p.my("form", 2)), (3, 0))
        p.go("in 1", 2)
        self.assertEqual(p.my("area", 2), 2)                    # 되돌아가도 된다

    def test_threshold_does_not_flicker(self):
        p = Player("lab")
        p.until(1)
        y = p.W.middle("in 1")[1]
        for x, want in ((33, 2), (31.9, 1), (32.1, 2)):
            p.units()[0].at = (x, y)
            p.W.run(.5)
            self.assertEqual(p.my("area"), want)
        p.W.places["zone 0"][2] += 1                            # 몸이 두 상자에 걸치면 그대로 둔다
        p.units()[0].at = (32.5, y)
        p.W.run(1)
        self.assertEqual(p.my("area"), 2)

    def test_lift_waits_only_when_asked(self):
        p = Player("castle")
        p.go("out 0", seconds=sum(p.P.d["lift"]) + 1)
        self.assertEqual(p.my("area"), 2)
        q = Player("lab")
        i = area_of(q, id="hall")
        q.until(i)
        q.go(f"out {i}", seconds=.3)                            # 원본처럼 밟는 대로 옮겨진다
        self.assertEqual(q.my("area"), area_of(q, id="mine") + 1)

    def test_weapon_changes_the_body_once(self):
        p = Player("jungle")
        p.until(area_of(p, id="village"))
        self.assertEqual([u.kind for u in p.units()], [p.P.forms[1].type])

    def test_everyone_picks_their_own_and_heals_again_and_again(self):
        p = Player("lab", 2)
        for who in (1, 2):
            p.until(2, who)
            self.assertEqual([u.kind for u in p.units(who)], [p.P.forms[1].type])
        for _ in range(3):
            p.units()[0].hp = 5
            p.go("food 2.0", seconds=2)
            self.assertEqual(p.units()[0].hp, 100)
        q = Player("lab", change=lambda d: d.update(food_once=True))
        q.until(2)
        for hp in (100, 5):
            q.units()[0].hp = 5
            q.go("food 2.0", seconds=2)
            self.assertEqual(q.units()[0].hp, hp)

    def test_hostage_talks_and_dies(self):
        """다가가면 말을 나누고, 말이 끝나면 인질이 죽고 목표가 바뀐다. 데려가지 않는다. 문은 그와 상관없이 열린다."""
        for name in EXAMPLES:
            p = Player(name, 2)
            i, a = next((i, a) for i, a in enumerate(p.P.areas) if "meet" in a)
            p.until(i)
            alive = lambda: p.W.find("Player 8", a["meet"]["unit"], "")
            p.W.run(10)
            self.assertTrue(alive())
            p.go(f"meet {i}", seconds=1)
            p.go(f"in {i}", seconds=4 * len(a["meet"]["say"]))
            self.assertFalse(alive())
            for who in (1, 2):
                for line in a["meet"]["say"]:
                    self.assertEqual(p.W.said[f"Player {who}"].count(rules.esc(line)), 1)
            self.assertEqual(p.W.end, {})
            p.solve(i)
            p.leave(i)
            self.assertNotEqual(p.my("area"), i + 1)

    def test_notes_and_dogs_come_from_stepping_there(self):
        p = Player("lab")
        i = area_of(p, id="kennel")
        p.until(i)
        dogs = lambda: p.W.find("Player 7", p.P.dog.type, "")
        self.assertFalse(dogs())
        p.go(f"bark {i}", seconds=.3)
        n = len(p.P.areas[i]["dogs"]["from"])
        self.assertEqual(len(dogs()), n)
        p.go(f"bark {i}", seconds=2)
        self.assertEqual(len(dogs()), n)                        # 한 번뿐이다
        note = rules.esc(p.P.areas[i]["notes"][0]["say"])
        self.assertEqual(p.W.said["Player 1"].count(note), 1)
        q = Player("lab")
        q.until(1)
        q.go("note 1.0")
        self.assertEqual([u.at for u in q.W.units if u.kind == rules.EYE], [q.W.middle("light 1.0")])

    def test_one_life(self):
        """쓰러진 사람은 바로 진다. 남은 사람은 계속한다."""
        p = Player("lab", 2)
        p.W.kill(p.units(1))
        p.W.run(1)
        self.assertEqual(p.W.end, {"Player 1": "Defeat"})
        self.assertFalse(p.units(1))
        p.W.run(10)
        self.assertNotIn("Player 2", p.W.end)
        p.until(len(p.P.areas), 2)
        self.assertEqual(p.W.end["Player 2"], "Victory")

    def test_death_return_and_defeat(self):
        p = Player("lab", change=lives(2))
        for left in (2, 1):
            self.assertEqual(p.my("lives"), left)
            p.W.kill(p.units())
            p.W.run(5)
            self.assertEqual(len(p.units()), 1)
        p.W.kill(p.units())
        p.W.run(4)
        self.assertEqual(p.W.end["Player 1"], "Defeat")

    def test_escorted_hostage_dies_or_lives(self):
        """인질을 데려가는 맵(선택)에서는 인질이 모자라면 모두 진다."""
        p = Player("prison")
        i = area_of(p, id="ward")
        p.until(i)
        p.go("hug")
        p.W.kill([u for u in p.units() if u.kind == p.P.hostage.type])
        p.W.run(7)
        self.assertEqual(p.W.end, {"Player 1": "Defeat"})

    def test_returns_with_the_weapon_in_the_same_area(self):
        p = Player("lab", change=lives(2))
        p.until(3)
        p.W.kill(p.units())
        p.W.run(5)
        self.assertEqual([u.kind for u in p.units()], [p.P.forms[1].type])
        self.assertTrue(p.W.inside(p.units()[0], "in 3"))

    def test_dead_player_may_stay_and_watch(self):
        p = Player("lab", 2, change=lambda d: (d.update(stay=True), d["text"].update(lose_out="모두 쓰러짐")))
        p.W.kill(p.units(1))
        p.W.run(5)
        self.assertEqual((p.my("out", 1), p.W.end), (1, {}))
        p.until(len(p.P.areas), 2)
        self.assertEqual(set(p.W.end.values()), {"Victory"})

    def test_leaver_gives_the_hostage_back(self):
        for a, b, keep in ((1, 2, False), (4, 3, True)):      # 나가는 자리, 남는 자리, 유닛이 그대로 남는지
            with self.subTest(leaves=a, stays=b, keep=keep):
                p = Player("castle", tuple(sorted((a, b))), change=lambda d: d.pop("alarm") and [x["boss"].pop("punish", 0) for x in d["areas"] if "boss" in x] and [x.pop("eyes", 0) for x in d["areas"]])
                i = area_of(p, id="dungeon")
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
                    p.W.run(40)
                    self.assertEqual(p.W.end, {})
                    for s in seats:
                        p.until(len(p.P.areas) - 1, s)
                    p.until(len(p.P.areas), seats[0])
                    self.assertEqual(p.W.end, {f"Player {s}": "Victory" for s in seats})

    def test_everyone_down_ends_it_without_the_empty_seats(self):
        p = Player("lab", (3, 5))
        p.W.leave("Player 3")
        p.W.kill(p.units(5))
        p.W.run(5)
        self.assertEqual(p.W.end, {"Player 5": "Defeat"})

    def test_minimap_guide_only_when_asked(self):
        p = Player("lab")
        p.W.run(40)
        self.assertEqual(p.W.pings["Player 1"], [])
        for name in EXAMPLES:
            p = Player(name, change=lambda d: d.update(lead=[1.5, 30]))
            seen = lambda: {w for _t, w in p.W.pings["Player 1"]}
            self.assertIn("out 0", seen())
            self.assertFalse([u for u in p.W.units if u.kind == rules.EYE])      # 잠깐 비추고 지운다
            for i, a in enumerate(p.P.areas):
                p.until(i)
                p.W.pings.clear()
                p.W.run(31)                                      # 놓쳐도 30초 안에 다시 뜬다
                goal = {"missile": {f"panel {i}"}, "steal": {f"loot {i}.0"}}.get(a["kind"], {f"spot {i}.0"} if "pickup" in a and "out" in a else None)
                if goal and not (a["kind"] in ("missile", "steal") and p.get(f"done {i}")):          # 지나오며 이미 한 일은 다시 안 가리킨다
                    self.assertTrue(goal <= seen(), (a["id"], seen()))

    def test_mines_are_always_the_same(self):
        """안 보이는 죽는 자리는 늘 같다. 안전한 칸만 밟으면 지난다."""
        for name in EXAMPLES:
            p = Player(name)
            i = area_of(p, kind="mines")
            p.until(i)
            f = p.P.areas[i]["field"]
            self.assertNotIn("Player 8", [u.who for u in p.W.units if u.kind in ("Terran SCV", "Protoss Probe")])
            for r, c in enumerate(f["safe"]):
                p.units()[0].at = tuple(v + .5 for v in p.P.step(i, r, c - 1))
                p.W.run(.3)
                self.assertEqual(len(p.units()), 1)
            bad = next(c for c in range(f["columns"]) if c != f["safe"][0] - 1)
            p.units()[0].at = tuple(v + .5 for v in p.P.step(i, 0, bad))
            p.W.run(1)
            self.assertFalse(p.units())

    def test_drawn_mines_follow_the_guide(self):
        for seed in (1, 2, 3):
            p = Player("castle", (4,), seed=seed)
            i = area_of(p, kind="mines")
            p.until(i, 4)
            f = p.P.areas[i]["field"]
            safe = {(r, p.get(f"row {i}.{r}") - 1) for r in range(f["rows"])}
            guide, trail = next(u for u in p.W.units if u.kind == p.P.guide.type), set()
            for _ in range(600):
                p.W.cycle()
                trail |= {(r, c) for r in range(f["rows"]) for c in range(f["columns"]) if p.W.inside(guide, f"mine {i}.{r}.{c}")}
            self.assertEqual(trail, safe)
            p.go(f"step {i}.0.{next(c for c in range(f['columns']) if (0, c) not in safe)}", 4, .3)
            self.assertFalse(p.units(4))

    def test_one_missile_each(self):
        """한 사람에 하나. 남은 사람이 열면 되고, 모두 잃으면 진다."""
        p = Player("jungle", 2)
        i, kind = area_of(p, kind="missile"), p.P.missile.type
        for who in (1, 2):
            p.until(i, who)
        carts = lambda who: [u for u in p.units(who) if u.kind == kind]
        p.go(f"panel {i}")
        self.assertEqual(len(carts(1)), 1)
        p.W.kill(carts(1))
        p.go(f"in {i}"); p.go(f"panel {i}", seconds=12)
        self.assertEqual((carts(1), p.W.end), ([], {}))          # 다시 밟아도 안 나온다. 둘째 사람 몫이 남아 아직 안 진다
        p.go(f"panel {i}", 2)
        carts(2)[0].at = p.W.middle(f"target {i}")
        p.W.run(.4)
        self.assertFalse(p.W.find("Player 8", p.d["props"]["gate"], "", f"gate {i}"))
        q = Player("lab")                                        # 길이 하나뿐인 맵
        i, kind = area_of(q, kind="missile"), q.P.missile.type
        q.until(i)
        q.go(f"panel {i}")
        q.W.run(20)
        self.assertEqual(q.W.end, {})                            # 날아가는 동안에는 안 진다
        q.W.kill([u for u in q.units() if u.kind == kind])
        q.W.run(10)
        self.assertEqual(q.W.end, {"Player 1": "Defeat"})

    def test_losing_every_missile_is_not_the_end_when_another_way_is_open(self):
        """갈림길이 있으면 미사일을 모두 잃어도 안 진다. 돌아가서 다른 길로 끝까지 간다."""
        for people in (1, 3):
            p = Player("jungle", people)
            i, kind = area_of(p, kind="missile"), p.P.missile.type
            for who in range(1, people + 1):
                p.until(i, who)
                p.go(f"panel {i}", who)
                p.W.kill([u for u in p.units(who) if u.kind == kind])
            p.W.run(60)
            self.assertEqual(p.W.end, {})
            back = p.P.no["cross"]
            p.go(f"in {back}")
            self.assertEqual(p.my("area"), back + 1)
            p.ride(back, p.P.exits(back)[0])
            p.solve = lambda j, who=1, solve=p.solve: solve(j, who) if j != i else self.fail("미사일 구역으로 되돌아갔습니다")
            p.until(len(p.P.areas))
            p.W.run(6)
            self.assertEqual(p.W.end, {f"Player {n}": "Victory" for n in range(1, people + 1)})
            self.assertEqual(p.get(f"done {i}"), 0)

    def test_two_missile_ways(self):
        """갈림길이 둘 다 미사일이면, 한쪽을 잃어도 괜찮고 둘 다 잃어야 진다."""
        def both(d):
            rooms = {a["id"]: a for a in d["areas"]}
            keep = {k: rooms["bog"][k] for k in ("id", "at", "size", "out", "next", "door", "in", "enter")}
            rooms["bog"].clear()
            rooms["bog"].update(copy.deepcopy(rooms["cave"]), **keep)
            d["text"]["lose_missile"] = "{빨강}졌습니다."
        p = Player("jungle", change=both)
        rooms, kind = [k for k, a in enumerate(p.P.areas) if a["kind"] == "missile"], p.P.missile.type
        self.assertEqual(p.P.wrecks, [frozenset(rooms)])
        cross = p.P.no["cross"]
        p.until(cross)
        for n, x in enumerate(p.P.exits(cross)):
            p.ride(cross, x)
            p.go(f"panel {x['to']}")
            p.W.kill([u for u in p.units() if u.kind == kind])
            p.W.run(20)
            self.assertEqual(p.W.end, {} if n == 0 else {"Player 1": "Defeat"})
            p.go(f"in {cross}")

    def test_early_loss_is_refused(self):
        """다른 길이 있는데 미사일로 지는 규칙이 켜지면 맵을 안 만든다. 켜는 쪽이 코드든 더 얹은 트리거든 같다."""
        P = form.Plan(design("jungle"), STATS)
        self.assertEqual(P.wrecks, [])
        R = rules.Rules(P)
        text = R.build()
        self.assertIn(R.put("over", "Set To", 1), text)
        self.assertNotIn(R.put("over", "Set To", 5), text)
        d = design("jungle")
        d["text"]["lose_missile"] = "{빨강}졌습니다."
        self.assertIn("text.lose_missile", "\n".join(form.judge(d, STATS)))
        P.wrecks, P.d["text"] = [frozenset([P.no["cave"]])], d["text"]
        with self.assertRaisesRegex(ValueError, "다른 길로 끝에 갈 수 있습니다"):
            rules.Rules(P).build()
        d = design("lab")
        self.assertEqual(form.Plan(d, STATS).wrecks, [frozenset([next(k for k, a in enumerate(d["areas"]) if a["kind"] == "missile")])])
        d["text"].pop("lose_missile")
        self.assertIn("text.lose_missile", "\n".join(form.judge(d, STATS)))
        d = design("jungle")                                     # 밟으면 옮겨져 못 돌아오는 길로 들어가면 미사일을 쓰고 갇힌다
        next(a for a in d["areas"] if a["id"] == "cross")["doors"][0].pop("door")
        d["props"].update(door="Zerg Beacon", door_name="굴 입구")
        next(a for a in d["areas"] if a["id"] == "shrine").pop("form")       # 장갑복 때문에 갇히는 것은 빼고 본다
        self.assertIn("온 길에 따라 갇힙니다", "\n".join(form.judge(d, STATS)))

    def test_missile_returns_when_asked(self):
        p = Player("jungle", change=lambda d: d.update(again=6))
        i, kind = area_of(p, kind="missile"), p.P.missile.type
        p.until(i)
        p.go(f"panel {i}")
        p.W.kill([u for u in p.units() if u.kind == kind])
        p.W.run(7)
        self.assertEqual(len([u for u in p.units() if u.kind == kind]), 1)

    def test_fake_boss_punishes_and_real_one_clears(self):
        p = Player("jungle", change=lambda d: next(a for a in d["areas"] if a["id"] == "shrine")["boss"].update(punish="개"))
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
        self.assertIn(rules.esc(p.P.areas[i]["boss"]["say"]), p.W.said["Player 1"])

    def test_boss_blocks_the_way_but_not_the_door(self):
        """보스를 안 잡아도 맞는 무기만 들면 나간다. must 면 잡아야 한다."""
        p = Player("lab")
        i = area_of(p, id="yard")
        p.until(i)
        p.leave(i)
        self.assertEqual(p.my("area"), i + 2)
        self.assertTrue(p.W.find("Player 7", p.P.boss[i].type, ""))
        q = Player("lab", change=lambda d: next(a for a in d["areas"] if a["id"] == "yard")["boss"].update(must=True))
        q.until(i)
        q.leave(i)
        self.assertEqual(q.get(f"open out {i}"), 0)

    def test_patrols_walk_the_same_way_every_game(self):
        """주사위가 없으면 판마다, 바퀴마다 같다. 주사위를 적으면 판마다 다르다."""
        def trail(seed, change=None, name="jungle"):
            p = Player(name, seed=seed, change=change)
            g = next(u for u in p.W.units if u.kind == p.P.guards["watch"].type)
            out = []
            for _ in range(80):
                p.W.run(1)
                out.append(tuple(round(v) for v in g.at))
            return out
        one = trail(1)
        self.assertEqual(one, trail(2))
        self.assertGreater(len(set(one)), 8)                     # 한자리에 서 있지 않는다
        end = max(q[1] for q in one) - 2
        laps = [k for k, (a, b) in enumerate(zip(one, one[1:])) if a[1] < end <= b[1]]
        gaps = [b - a for a, b in zip(laps, laps[1:])]
        self.assertTrue(len(gaps) > 2 and max(gaps) - min(gaps) <= 2, gaps)           # 박자가 고르다
        loose = lambda d: [g.update(order="주사위", nodes=[[21, 8], [21, 24], [30, 22]]) for g in d["areas"][0]["guards"][:1]]
        self.assertGreater(len({tuple(trail(s, loose)) for s in (1, 2, 3)}), 1)

    def crowd(self, name, people, change=None):
        p = Player(name, people, change=change)
        p.W.run(1)
        return p

    @staticmethod
    def foes(p):
        return collections.Counter(u.kind for u in p.W.units if u.who == "Player 7")

    def test_only_the_foes_grow_with_the_crowd(self):
        """사람이 늘면 적의 수만 는다. 가운데 자리가 비어도 사람 수로 센다."""
        for name in ALL:
            seen = []
            for people in ((1,), (4,), (1, 3, 6), (1, 2, 3, 4, 5, 6)):
                with self.subTest(name=name, people=people):
                    p, n = self.crowd(name, people), len(people)
                    want = collections.Counter()
                    for _i, u, _nodes, count, *_r in p.P.patrols:
                        want[u.type] += form.by(count, n)
                    have = self.foes(p)
                    self.assertEqual({k: have[k] for k in want if want[k]}, {k: v for k, v in want.items() if v})
                    self.assertEqual({p.my("lives", w) for w in people}, {p.d.get("lives", 0)})
                    seen.append(sum(have.values()))
            self.assertEqual(seen[0], seen[1])
            self.assertTrue(seen[1] < seen[2] < seen[3], seen)

    def test_switched_off_means_a_full_house(self):
        off = lambda d: d.update(scale="끔")
        self.assertEqual(self.foes(self.crowd("lab", 1, off)), self.foes(self.crowd("lab", 6)))
        self.assertEqual(self.foes(self.crowd("lab", 6, off)), self.foes(self.crowd("lab", 6)))

    def test_leaving_shrinks_the_guard_and_falling_does_not(self):
        """나가면 서 있는 경비도 남은 사람 몫으로 준다. 쓰러져 진 사람은 그대로 센다."""
        for name in ALL:
            with self.subTest(name=name):
                want = [sum(form.by(row[3], n) for row in form.Plan(design(name), STATS).patrols) for n in range(1, 7)]
                still = lambda d: d.get("alarm", {}).pop("near", None)        # 첫 구역의 경비가 지나가다 울려 증원이 섞이지 않게
                p = self.crowd(name, 6, still)
                count = lambda: sum(len(p.W.find("Player 7", u, "")) for u in {row[1].type for row in p.P.patrols})
                self.assertEqual((count(), p.get("people")), (want[5], 6))
                p.W.leave("Player 2")
                p.W.leave("Player 5")
                p.W.run(5)
                self.assertEqual((count(), p.get("people")), (want[3], 4))
                for n in ("Player 1", "Player 3", "Player 4"):
                    p.W.leave(n)
                p.W.run(5)
                self.assertEqual((count(), p.get("people"), p.W.end), (want[0], 1, {}))
        for name in EXAMPLES:
            p = self.crowd(name, 3)
            p.W.kill(p.units(2))
            p.W.run(12)                                          # 진 사람은 게임에서 빠진다
            self.assertEqual((p.W.end, p.get("people")), ({"Player 2": "Defeat"}, 3))

    def test_dogs_and_squads_count_who_is_left(self):
        """도중에 나오는 적은 나올 때 남아 있는 사람을 센다."""
        for stay, gone in ((6, 0), (6, 3), (1, 0)):
            p = self.crowd("jungle", stay)
            for n in range(stay, stay - gone, -1):
                p.W.leave(f"Player {n}")
            p.W.run(5)
            i = next(k for k, a in enumerate(p.P.areas) if "dogs" in a)
            p.until(i)
            p.go(f"bark {i}", 1, .2)
            self.assertEqual(len(p.W.find("Player 7", p.P.dog.type, "")), form.by(p.P.pack[i], stay - gone) * len(p.P.areas[i]["dogs"]["from"]))

    def test_the_beat_is_the_same_whatever_the_crowd(self):
        """경비가 몇 명이든 같은 때에 같은 자리를 지난다. 수만 늘고 길과 박자는 그대로다."""
        def trail(people):
            p, out = self.crowd("lab", people), []
            for _ in range(60):
                p.W.run(.5)
                out.append([sorted({(u.kind, round(u.at[0], 1), round(u.at[1], 1)) for u in p.W.units if u.who == "Player 7" and p.W.inside(u, f"zone {i}")}) for i in range(3)])
            return out
        self.assertEqual(trail(1), trail(6))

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
                    self.assertEqual((p.W.end, len(p.units()), p.my("lives")), ({}, 1, 0))

    def test_refuses_variables_in_empty_seats(self):
        extra = 'Trigger("Player 1"){\nConditions:\n\tDeaths("Player 10", "Terran Academy", Exactly, 0);\n\nActions:\n\tVictory();\n}'
        with self.assertRaisesRegex(ValueError, "Player 10"):
            Player("lab", extra=extra)

    def test_extra_triggers_find_their_names(self):
        with open(os.path.join(HERE, "examples", "bonus.triggers"), encoding="utf-8") as f:
            p = Player("castle", extra=f.read(), places={"bonus": [6, 79, 3, 2]})
        before = p.my("lives")
        p.go("bonus")
        self.assertEqual(p.my("lives"), before + 1)
        with self.assertRaises(ValueError):
            Player("lab", extra="{칸:없는것}")


class Paths(unittest.TestCase):
    """갈림길, 경보, 드론, 시간 제한 같은 고르는 규칙."""

    def ride(self, p, name, who=1):
        p.go(name, who, sum(p.P.d["lift"]) + 1)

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
        guards = [u for u in p.W.units if u.who == "Player 7" and p.W.inside(u, "zone 0")]
        self.assertTrue(guards and all(u.goal == p.W.middle("lure 0.0") for u in guards))

    def test_lured_guard_goes_back_to_its_round(self):
        """늘 같은 길을 도는 경비도 미끼를 보러 갔다가 제 길로 돌아온다."""
        p = Player("lab", change=lambda d: (d["areas"][0].update(lures=[[4, 20]]), d["props"].update(lure="Protoss Flag Beacon", lure_name="종"), d["text"].update(lure="{노랑}종")))
        g = next(u for u in p.W.units if u.kind == p.P.guards["watch"].type and p.W.inside(u, "zone 0"))
        p.go("lure 0.0", seconds=8)
        self.assertEqual(g.at, p.W.middle("lure 0.0"))
        p.go("in 0", seconds=25)
        seen = set()
        for _ in range(20):
            p.W.run(1)
            seen |= {k for k in (0, 1) if p.W.inside(g, f"node 0.{k}")}
        self.assertEqual(seen, {0, 1})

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
        k = next(k for k, row in enumerate(p.P.patrols) if row[5])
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
        self.bad(lambda d: d.update(crew=3), "crew: 모르는 칸")
        self.bad(lambda d: d.update(lives=[3, 3, 2, 2, 1, 1]), "lives: 정수")          # 사람에게 더 주는 보정은 적을 수도 없다
        self.bad(lambda d: d["areas"][-1]["boss"].update(share=50), "share: 모르는 칸")
        self.bad(lambda d: d["areas"][0]["guards"][0].update(count=[1, 2]), "count", "여섯 개")

    def test_empty_seats_need_a_reason(self):
        """자리를 안 적으면 여섯이고, 비우려면 까닭을 적는다."""
        d = design("prison")
        d.pop("players")
        self.assertEqual((form.Plan(d, STATS).d["players"], form.shape(d) + form.judge(d, STATS)), (6, []))
        self.bad(lambda d: d.update(players=4), "자리를 2개 비웁니다", "bend.seats")
        d.update(players=4, bend={"seats": "넷이서 하고 싶다고 했다"})
        self.assertEqual(form.judge(d, STATS), [])
        self.bad(lambda d: d.update(players=7), "두 자리를 씁니다")

    def test_wrong_growth(self):
        self.bad(lambda d: d.update(grow=[1, 2, 3]), "grow")
        self.bad(lambda d: d.update(scale="꺼 줘"), "scale")
        self.bad(lambda d: d["areas"][0]["guards"][0].update(count=[3, 2, 2, 1, 1, 1]), "적이 줄어듭니다")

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
        self.bad(lambda d: (d["forms"][4].update(unit="Tassadar (Templar)"), d["areas"][-1]["boss"].update(must=True)), "하늘을 쏘는 무기")
        self.bad(lambda d: d["hostage"].update(unit="Terran SCV"), "일꾼", name="prison")
        self.bad(lambda d: next(a for a in d["areas"] if a.get("boss", {}).get("style") == "fake")["boss"].update(fake="Terran Ghost"), "그림이 같은 짝", name="jungle")

    def test_boss_that_dies_at_once(self):
        self.bad(lambda d: d["areas"][-1]["boss"].update(hp=100), "만에 죽습니다", "3명")

    def test_wrong_flow(self):
        self.bad(lambda d: d["areas"][3].update(need=["roof"]), "갇히는 길")
        self.bad(lambda d: next(a for a in d["areas"] if a["id"] == "yard").pop("doors"), "못 들어가는 구역", name="prison")
        self.bad(lambda d: next(a for a in d["areas"] if a["id"] == "hall").pop("need"), "갇히는 길", name="castle")     # 동료를 안 구하고 앞으로 가 버릴 수 있다
        self.bad(lambda d: d["areas"][-1].update(next="gate"), "나가는 승강기가 없습니다")
        self.bad(lambda d: d["areas"][1]["guards"][1].update(who="watch"), "who 가 저마다 달라야")
        self.bad(lambda d: d["areas"][0]["guards"][0].update(nodes=[[5, 20], [9, 8]]), "들어오자마자")
        self.bad(lambda d: d["areas"][0].update(at=[40, 98]), "겹칩니다")

    def test_weapon_already_in_hand(self):
        self.bad(lambda d: d["areas"][5]["pickup"].update(form="pistol"), "주울 까닭이 없습니다")

    def test_words(self):
        self.bad(lambda d: d["text"].update(dead="죽었습니다"), "{수}", name="castle")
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
            for x in a.get("notes", []):
                x["say"] = "#"
            if "meet" in a:
                a["meet"].update(say=["#"], objectives="#")
        R = rules.Rules(form.Plan(d, STATS))
        self.assertFalse(re.findall("[가-힣]+", R.build() + recipe.briefing(d, R)))


def cut(d, *drop):
    """구역을 빼고 앞뒤를 잇는다. 빠진 구역으로 가던 문은 그다음 구역으로 간다."""
    ids = [a["id"] for a in d["areas"]] + [form.END]
    gone = {a["id"]: a.get("next", ids[k + 1]) for k, a in enumerate(d["areas"]) if a["id"] in drop or a["kind"] in drop}
    d["areas"] = [a for a in d["areas"] if a["id"] not in gone]

    def on(to):
        while to in gone:
            to = gone[to]
        return to
    for a in d["areas"]:
        if "out" in a:
            a["next"] = on(a.get("next", ids[ids.index(a["id"]) + 1]))
            if a["next"] == form.END:
                a.pop("door", None)
        a["doors"] = [x for x in a.get("doors", []) if x["to"] not in gone]
        if not a["doors"]:
            a.pop("doors")
    rescue = sum(a["kind"] == "hostage" for a in d["areas"])
    d.pop("need", None)
    if rescue:
        d["need"] = rescue


def three_strikes(d):
    d["alarm"] = {"near": 1, "last": 10, "limit": 3, "count": 2, "backup": {"unit": "Terran Ghost", "name": "증원", "hp": 60, "damage": 8}}
    d["text"].update(alarm="{빨강}경보!{기본} {흰색}{수}번{기본} 남았습니다.", calm="{초록}조용해졌습니다.", lose_alarm="{빨강}너무 많이 들켰습니다.")


def twice(d):
    wire = copy.deepcopy(next(a for a in d["areas"] if a["kind"] == "missile"))
    lab = next(k for k, a in enumerate(d["areas"]) if a["id"] == "lab")
    d["areas"][lab - 1]["next"] = "wire2"
    d["areas"].insert(lab, {**wire, "id": "wire2", "at": [64, 64], "next": "lab"})
    d["areas"] = [a for a in d["areas"] if a["id"] != "roof"]
    d["areas"][-1].update(next=form.END)
    d["areas"][-1].pop("door")


def wander(d):
    for a in d["areas"]:
        for g in a.get("guards", []):
            g.update(order="주사위", beat=3)


def escort(d):
    """원본의 인질 대신 데리고 나오는 구역."""
    a = next(a for a in d["areas"] if "meet" in a)
    at = a.pop("meet")["at"]
    a.update(kind="hostage", cells=[at])
    d.update(need=1, hostage={"unit": "Terran Civilian", "name": "선교사", "hp": 200})
    d["text"].update(hostage="{노랑}같이 나가요.", saved="{초록}먼저 나갔습니다.", lost="{빨강}죽었습니다.", lose_hostage="{빨강}구하지 못했습니다.")


def caught(d):
    k = next(k for k, a in enumerate(d["areas"]) if a["kind"] == "mines")
    cut(d, *[a["id"] for a in d["areas"][:k]])
    d["areas"][0].pop("strip")


def easy(d):
    d["difficulty"] = "쉬움"
    for g in [*d["guards"].values(), d["dog"], *(a["boss"] for a in d["areas"] if "boss" in a)]:
        g["damage"] = round(g["damage"] * .7)


REQUESTS = {                                       # 사용자가 할 법한 말 → (바탕 설계, 고치는 것). 코드는 안 고친다
    "보스 없이 숨기만 하게": ("jungle", lambda d: cut(d, "boss")),
    "지뢰밭은 빼 줘": ("lab", lambda d: cut(d, "mines")),
    "미사일은 두 번 나오게": ("lab", twice),
    "세 번 들키면 지게": ("jungle", three_strikes),
    "경비가 어디로 갈지 모르게": ("jungle", wander),
    "인질을 데리고 나오게": ("jungle", escort),
    "죽어도 세 번까지 다시 들어오게": ("lab", lives(3)),
    "승강기를 기다려서 타게": ("lab", lambda d: (d.update(lift=[5, 4]), d["text"].update(waiting="{노랑}아직{기본} 안 왔습니다."))),
    "보스를 꼭 잡아야 지나가게": ("lab", lambda d: [a["boss"].update(must=True) for a in d["areas"] if "boss" in a]),
    "무기가 판마다 다른 데 있게": ("lab", lambda d: d["areas"][1]["pickup"].update(spots=[[13, 25], [6, 24], [7, 9]])),
    "붙잡힌 채 지뢰밭에서 시작하게": ("lab", caught),
    "둘이서만 하는 짧은 맵으로": ("lab", lambda d: (cut(d, *[a["id"] for a in d["areas"][5:]]), d.update(players=2, minutes=3, bend={"seats": "둘이서만 한다"}))),
    "갈 곳을 미니맵에 찍어 주게": ("lab", lambda d: d.update(lead=[1.5, 30])),
    "은신을 쓰게 해 줘": ("lab", lambda d: (d["forms"][1].update(unit="Infested Duran"), d["forms"][2].update(unit="Alexei Stukov (Ghost)"), d.update(skills=["은신"]))),
    "보스가 오래 끌면 사나워지게": ("lab", lambda d: d["areas"][-1]["boss"].update(rage={"after": 40, "pace": 1.5, "call": 2})),
    "모두 모여야 끝나게": ("lab", lambda d: (d.update(win="모두"), d["text"].update(team="{노랑}동료를 기다립니다."))),
    "먼저 닿은 사람만 이기게": ("lab", lambda d: d.update(win="닿은 사람")),
    "몇 명이 하든 적의 수가 같게": ("lab", lambda d: d.update(scale="끔")),
    "여섯이면 적이 훨씬 많게": ("lab", lambda d: d.update(grow=[1, 1.5, 2, 2.5, 3, 4])),
    "누구나 깨는 쉬운 맵으로": ("lab", easy),
    "아주 어렵게": ("prison", lambda d: d.update(difficulty="아주 어려움", lives=0)),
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


def dark(d):
    """숨는 요원. 경비가 사람의 시야를 함께 봐야 놀이가 된다."""
    d["forms"][0].update(unit="Protoss High Templar")
    d["forms"][1].update(unit="Zeratul (Dark Templar)")
    d["guards"]["watch"].update(unit="Infested Kerrigan (Infested Terran)")
    next(a for a in d["areas"] if a.get("boss", {}).get("style") == "air")["boss"].update(unit="Protoss Carrier", spots=[[16, 18], [34, 18], [24, 18]])          # 더 멀리 보므로 옆 구역에서 뗀다
    d["props"]["gate"] = "Terran Barracks"


def beasts(d):
    """몸이 큰 적과 저그 요원, 그림이 같은 새 짝."""
    d["forms"][0].update(unit="Zerg Defiler")
    d["forms"][1].update(unit="Zerg Drone")
    d["forms"][2].update(unit="Protoss Archon")
    d["guards"]["heavy"].update(unit="Infested Kerrigan (Infested Terran)")
    d["dog"].update(unit="Infested Terran")
    for a in d["areas"]:
        if a.get("boss", {}).get("fake"):
            a["boss"].update(unit="Torrasque (Ultralisk)", fake="Zerg Ultralisk")
    d["props"]["gate"] = "Zerg Spawning Pool"


def templars(d):
    """무기 없는 마법사를 인질로, 새 드론."""
    d["hostage"].update(unit="Protoss Dark Archon")
    d["guards"]["burner"].update(unit="Zerg Zergling")
    d["props"]["drone"] = "Yggdrasill (Overlord)"


OTHERS = {"dark": ("lab", dark), "beasts": ("jungle", beasts), "templars": ("prison", templars)}


class Units(unittest.TestCase):
    """어떤 유닛을 말해도 되고, 게임이 막는 것과 놀이가 안 되는 것만 거절한다."""

    def faults(self, name, change):
        d = design(name)
        change(d)
        return "\n".join(form.shape(d) or form.judge(d, STATS) or form._cast(form.Plan(d, STATS))[0])

    def test_any_unit_goes_to_the_end(self):
        for key, (name, change) in OTHERS.items():
            with self.subTest(key):
                self.assertEqual(self.faults(name, change), "")
                def calm(d):
                    change(d)
                    if name == "prison":
                        d["alarm"].pop("near")
                        d["alarm"].update(last=4)
                p = Player(name, 1, change=calm)
                p.until(len(p.P.areas))
                p.W.run(8)
                self.assertEqual(p.W.end, {"Player 1": "Victory"})

    def test_what_the_map_takes_care_of(self):
        """숨는 요원은 경비가 함께 보고, 탄을 쏘는 보스는 탄을 채워 준다. 그럴 일이 없는 맵에는 안 들어간다."""
        def text(change=None):
            d = design("lab")
            if change:
                change(d)
            return rules.Rules(form.Plan(d, STATS)).build()
        plain, text = text(), text(dark)
        self.assertEqual(text.count('Run AI Script("+Vi'), 12)
        self.assertIn('Modify Unit Hanger Count("Player 7", "Protoss Carrier", 4, 0, "Anywhere")', text)
        self.assertEqual(plain.count('Run AI Script("+Vi'), 6)
        self.assertNotIn("Hanger", plain)
        d = design("lab")
        dark(d)
        tips = "\n".join(form.advise(d, STATS))
        self.assertIn("벽 뒤라도", tips)
        self.assertIn("탄을 쏩니다", tips)

    def test_walls_do_not_hide_when_the_guards_share_the_view(self):
        for change, want in ((None, False), (dark, True)):
            d = design("lab")
            if change:
                change(d)
            P, land, W = survey(d)
            G = watch.Game(P, W, "careful", 1, __import__("random").Random(1), only=P.no["yard"])
            R = watch.Room(G, P.no["yard"])
            a, b = P.at(R.i, (5, 9)), P.at(R.i, (26, 9))          # 사이에 벽 조각이 둘 있다
            self.assertEqual(R.finds(watch.Body(P.guards["watch"], a), watch.Body(P.forms[1], b)), want)

    def test_only_real_reasons_refuse(self):
        boss = lambda style, **v: lambda d: next(a for a in d["areas"] if a.get("boss", {}).get("style") == style)["boss"].update(v)
        for name, change, words in (
                ("lab", lambda d: d["forms"][0].update(unit="Zerg Egg"), "트리거로 만들 수 없습니다"),
                ("lab", lambda d: d["forms"][0].update(unit="Zerg Mutalisk", damage=5), "땅을 걷고"),
                ("lab", lambda d: d["forms"][0].update(unit="Ursadon (Ice World Critter)"), "안 돌아다니는"),
                ("lab", lambda d: d["forms"][0].update(unit="Terran Bunker"), "건물입니다"),
                ("lab", lambda d: d["guards"]["watch"].update(unit="Protoss Dark Templar"), "먼저 보고 피할 수 없습니다"),
                ("lab", lambda d: d["guards"]["watch"].update(unit="Zerg Lurker"), "러커는"),
                ("lab", lambda d: d["guards"]["watch"].update(unit="Terran Siege Tank (Tank Mode)"), "8타일에서 알아챕니다"),
                ("lab", boss("air", unit="Terran Valkyrie"), "못 때리거나"),
                ("lab", boss("runner", unit="Zerg Broodling"), "곧 죽습니다"),
                ("lab", lambda d: d["props"].update(gate="Protoss Photon Cannon"), "땅을 쏘는 건물"),
                ("lab", lambda d: d["props"].update(gate="Terran Refinery"), "간헐천"),
                ("lab", lambda d: d["props"].update(gate="Protoss Temple"), "문 상자보다 큽니다"),
                ("prison", lambda d: d["props"].update(drone="Protoss Observer"), "눈에 보이고"),
                ("prison", lambda d: d["hostage"].update(unit="Zerg Drone"), "일꾼")):
            self.assertIn(words, self.faults(name, change), words)

    def test_big_bodies_need_wide_roads(self):
        """두 타일 길은 지나고 한 타일 길은 못 지난다. 작은 유닛은 안 본다."""
        for unit, wide, want in (("Zerg Ultralisk", True, False), ("Zerg Ultralisk", False, True), ("Protoss Zealot", False, False)):
            d = design("lab")
            d["guards"]["heavy"].update(unit=unit)
            P, land, _W = survey(d)
            a, i = P.areas[0], 0
            land = copy.copy(land)
            if not wide:                                   # 두 순찰 자리 사이를 한 타일만 남기고 막는다
                land.fine = [bytearray(row) for row in land.fine]
                (x0, y0), (x1, y1) = (P.at(i, p) for p in a["guards"][1]["nodes"])
                tall = abs(y1 - y0) >= abs(x1 - x0)
                mid, keep = (int((y0 + y1) / 2), int(x0)) if tall else (int((x0 + x1) / 2), int(y0))
                for k in range(max(P.d["map"]["size"])):
                    if k != keep:
                        for m in range(4):
                            for n in range(4):
                                y, x = (mid * 4 + m, k * 4 + n) if tall else (k * 4 + m, mid * 4 + n)
                                if y < len(land.fine) and x < len(land.fine[0]):
                                    land.fine[y][x] = 0
            self.assertEqual(any("heavy" in x for x in recipe.squeezed(P, land, i)), want, (unit, wide))


class Ground(unittest.TestCase):
    def test_examples(self):
        for name in ALL:
            P, land, W = survey(design(name))
            self.assertEqual(recipe.terrain_faults(P, land, W)[0], [])

    def test_walls_hide(self):
        P, land, W = survey(design("lab"))
        i = next(k for k, a in enumerate(P.areas) if a["id"] == "yard")
        left, right = P.at(i, (5, 9)), P.at(i, (26, 9))
        self.assertFalse(land.sees(left, right))                  # 사이에 벽 조각이 둘 있다
        self.assertTrue(land.sees(P.at(i, (5, 12)), P.at(i, (26, 12))))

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
        self.assertIn("걸어서 못 갑니다", self.faults(lambda d: area(d, "sneak").update(cover=[[18, 2, 2, 27]])))

    def test_patrol_that_sees_nothing(self):
        def corner(d):
            d["areas"][1]["guards"] = [{"who": "watch", "nodes": [[26, 4], [26, 6]]}]
            d["areas"][1]["pickup"]["spots"] = [[6, 25]]
        self.assertIn("순찰이 한 번도 못 보는 길", self.faults(corner))

    def test_gate_with_a_gap(self):
        self.assertIn(".gate", self.faults(lambda d: area(d, "missile").update(gate=[4, 13, 2, 2])))

    def test_door_must_close_and_must_lead_on(self):
        self.assertIn("문을 다 닫아도 gate 까지", self.faults(lambda d: d["areas"][0].update(door=[28, 12, 3, 2])))
        self.assertIn("문을 열어도 store 로 못 갑니다", self.faults(lambda d: d["areas"][1]["floor"].remove(["b", 0, 12, 4, 4])))

    def test_missile_road_open_to_walkers(self):
        self.assertIn(".launch", self.faults(lambda d: area(d, "missile")["floor"].append(["b", 8, 16, 8, 4])))

    def test_beacon_in_the_wall(self):
        """가운데는 바닥이어도 비콘 몸이 벽에 걸리면 알린다."""
        def edge(d):
            P, land, W = survey(d)
            a = d["areas"][1]
            pool, (ox, oy) = W[1].pools[0], a["at"]
            x, y = min(q for q in pool if (q[0] - 1, q[1]) not in pool and q[1] == oy + 14)
            a["pickup"]["spots"][0] = [x - ox, y - oy]
        self.assertIn("비콘(3x2타일)이 벽에 걸립니다", self.faults(edge, "jungle"))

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
        won, _low, high = self.judge(soft, (6, "careful"))
        self.assertGreater(won, high)

    def test_too_hard(self):
        def cruel(d):
            for g in d["guards"].values():
                g["damage"] *= 5
        won, low, _high = self.judge(cruel, (6, "careful"))
        self.assertLess(won, low)

    def test_command_line_refuses_and_leaves_no_map(self):
        d = design("lab")
        area(d, "sneak")["cover"] = [[18, 2, 2, 27]]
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

    def test_units_that_used_to_be_refused(self):
        """예전에 거절하던 유닛으로 지은 맵을 다시 읽어 그 유닛이 맞는지 본다. 이름과 능력치는 지을 때 견준다(reread)."""
        for key, (name, change) in OTHERS.items():
            with self.subTest(key), tempfile.TemporaryDirectory() as tmp:
                d, out = design(name), os.path.join(tmp, "m.scx")
                change(d)
                P, land, W = survey(d)
                self.assertEqual(recipe.terrain_faults(P, land, W)[0], [])
                recipe.build(out, P, STATS)
                for script in ("check_map.py", "check_buttons.py"):
                    check = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), out], capture_output=True, text=True)
                    self.assertEqual(check.returncode, 0, check.stdout)
                cli = scmap.Cli(out)
                made = set(re.findall(r'Create Unit\("[^"]+", "([^"]+)"', cli.trigger_text())) | {u["type_name"] for u in cli.units()}
                want = {spec["unit"] for role, spec in P.cast() if role != "missile"} | {d["props"][k] for k in ("gate", "drone") if k in d["props"] and k + "_name" in d["props"]}
                self.assertEqual(want - made, set())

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
