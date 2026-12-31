#!/usr/bin/env python3
"""배운 맵 없이 도는 시험. 나눠서 돌릴 수 있다.

    python3 test_recipe.py                 # 빠른 것 모두 (칸, 부대, 트리거, 자리)
    python3 test_recipe.py Shape Seats     # 이름을 골라서
    python3 test_recipe.py Build           # 예시로 맵을 지어 되읽는다 (SC_INSTALL 필요, 느리다)
"""
from __future__ import annotations

import concurrent.futures
import copy
import glob
import json
import os
import re
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import balance  # noqa: E402
import design as form  # noqa: E402
import land  # noqa: E402
import recipe  # noqa: E402
import rules  # noqa: E402
import world  # noqa: E402

EXAMPLES = sorted(glob.glob(os.path.join(HERE, "examples", "*.json")))


def flat(d):
    """지형을 안 그리고 온통 걸을 수 있는 땅으로 본 길. 트리거만 볼 때 쓴다."""
    w, h = d["land"]["size"]
    g = types.SimpleNamespace(w=w, h=h, walk=[[True] * w for _ in range(h)])
    g.wide = g.walk
    return world.Maze(g)


def game(d, people, *, seed=1, minutes=40, quits=None, plan=None, weak=True):
    """짧은 판. weak 면 건물을 약하게 해서 빨리 끝낸다."""
    d = copy.deepcopy(d)
    if weak:
        d["break"]["core"].update(hp=2500, shields=0)
        for f in (d["break"].get("fronts") or {}).values():
            f.update(hp=600, shields=0)
    lobby, got = land.Lobby(d), [{} for _ in d["styles"][0]["rooms"]]
    return balance.play((d, flat(d), lobby, got, None, people, seed, 1.0, plan or {"smart": 0}, minutes, quits))


def alone(job):
    return game(job[0], [job[1]], seed=job[1])


class Base(unittest.TestCase):
    def setUp(self):
        self.all = [(os.path.basename(p), form.load(p)) for p in EXAMPLES]
        self.d = copy.deepcopy(self.all[0][1])

    def refused(self, d, at):
        bad = form.check(d)
        self.assertTrue(any(at in a for a, _ in bad), f"{at} 로 거절해야 하는데: {bad.tell() or '통과'}")


class Shape(Base):
    def test_examples_pass(self):
        self.assertGreaterEqual(len(self.all), 2)
        for name, d in self.all:
            self.assertEqual(form.check(d), [], name)

    def test_every_must_is_asked(self):
        """꼭 있어야 하는 칸을 하나씩 빼면 그 칸을 정하라고 알려 준다."""
        for path, _, must, _ in form.FORMAT:
            if not must or "[]" in path or "*" in path:
                continue
            d, node = copy.deepcopy(self.d), None
            *ps, last = path.split(".")
            node = d
            for p in ps:
                node = node[p]
            del node[last]
            self.refused(d, path)

    def test_stray_and_wrong(self):
        def bend(at, **change):
            d = copy.deepcopy(self.d)
            change["do"](d)
            self.refused(d, at)
        bend("land.hmm", do=lambda d: d["land"].update(hmm=1))
        bend("teams[0].computers", do=lambda d: d["teams"][0].update(computers=0))
        bend("teams", do=lambda d: [t.update(humans=5) for t in d["teams"]])
        bend("crew.token", do=lambda d: d["crew"].update(token=d["crew"]["drafter"]))
        bend("crew.drafter", do=lambda d: d["crew"].update(drafter="Kakaru (Twilight Critter)"))
        bend("computer.scout", do=lambda d: (d["computer"].pop("scout", None), next(iter(d["squads"].values())).update(units={"Protoss Dark Templar": 2})))
        bend("start.max", do=lambda d: (d["start"].update(max=12), next(iter(d["squads"].values())).update(units={"Zerg Zergling": 24})))
        bend("team_units[0]", do=lambda d: d.update(team_units=[{"unit": "Protoss Observer", "at": [20, 60], "invincible": True}]))
        bend("break.need", do=lambda d: d["break"].update(need=99))
        bend("names.", do=lambda d: d["names"].pop(d["crew"]["drafter"]))
        bend("text.goal", do=lambda d: d["text"].update(goal="{nope}"))
        bend("text.win", do=lambda d: d["text"].update(win="신전을(를) 부쉈습니다"))

    def test_support_only_squad_is_refused(self):
        next(iter(self.d["squads"].values()))["units"] = {"Terran Medic": 3}
        self.refused(self.d, "squads.")

    def test_same_as_example_is_refused(self):
        bad = form.Bad()
        d = copy.deepcopy(self.d)
        d["title"] = "다른 이름"
        recipe.alike(d, EXAMPLES, bad)
        self.assertTrue(any("squads" in a for a, _ in bad) and any("text" in a for a, _ in bad), bad.tell())
        d["allow"] = {"alike": "사용자가 같은 맵을 조금만 바꿔 달라고 했다"}
        bad = form.Bad()
        recipe.alike(d, EXAMPLES, bad)
        self.assertEqual(bad, [])


class Text(Base):
    def test_no_words_in_code(self):
        """글에 모두 표시를 붙여 트리거를 만들었을 때 표시 없는 한글이 없으면, 글이 코드에 박혀 있지 않은 것이다."""
        for name, d in self.all:
            d = copy.deepcopy(d)
            mark = lambda v: [mark(x) for x in v] if isinstance(v, list) else "@" + v
            d["text"] = {k: mark(v) for k, v in d["text"].items()}
            text = rules.Rules(d, land.Lobby(d)).text() + rules.briefing(d)
            for line in re.findall(r'"((?:[^"\\]|\\.)*)"', text):
                if re.search("[가-힣]", line):
                    self.assertIn("@", line, name)

    def test_variables_stay_on_living_seats(self):
        """값은 뛰는 자리에만 적는다. P9 부터는 게임이 무시한다."""
        for name, d in self.all:
            text = rules.Rules(d, land.Lobby(d)).text()
            s = form.Seats(d)
            for who, _ in re.findall(r'Set Deaths\("([^"]+)", "([^"]+)"', text):
                self.assertTrue(who == "Current Player" or int(who.split()[1]) in s.bots, f"{name}: {who}")
            self.assertNotRegex(text, r'Create Unit[^(]*\("Player (9|1[0-2])"')

    def test_slots_never_appear(self):
        """값을 적는 유닛 종류가 맵에 나오면 죽을 때마다 값이 틀어진다."""
        for name, d in self.all:
            lobby = land.Lobby(d)
            r = rules.Rules(d, lobby)
            r.text()
            here = {u for u, *_ in recipe.layout(d, lobby)} | set(form.used_units(d))
            self.assertFalse(set(r.slot.values()) & here, name)


class Seats(Base):
    """어느 자리에 혼자 앉아도, 도중에 나가도, 다 앉아도 끝이 나고 이긴 사람 모두가 한 바퀴에 이긴다."""

    def ended(self, r, note):
        self.assertIsNotNone(r["winner"], f"{note}: {r['minutes']:.0f}분이 지나도 안 끝났다")

    def test_alone_in_every_seat(self):
        jobs = [(name, d, p) for name, d in self.all for p in form.Seats(d).people]
        with concurrent.futures.ProcessPoolExecutor(balance.WORKERS) as ex:
            for (name, _, p), r in zip(jobs, ex.map(alone, [(d, p) for _, d, p in jobs])):
                self.ended(r, f"{name} {p}번 혼자")
                self.assertIn(p, r["result"], f"{name}: {p}번이 승패를 못 받았다")

    def test_someone_leaves(self):
        for name, d in self.all:
            people = form.Seats(d).people
            if len(people) < 2:
                continue
            r = game(d, people, quits=(people[0], 20))
            self.ended(r, f"{name} 도중에 나감")

    def test_winners_win_together(self):
        for name, d in self.all:
            s = form.Seats(d)
            r = game(d, s.people, seed=3)
            self.ended(r, name)
            mates = [p for p in s.people if s.team[p] == r["winner"]]
            self.assertTrue(all(r["result"].get(p) == "Victory" for p in mates), f"{name}: {r['result']}")
            self.assertEqual(len({r["when"][p] for p in mates}), 1 if mates else 0)
            self.assertTrue(all(r["result"].get(p) != "Victory" for p in s.people if s.team[p] != r["winner"]))

    def test_seats_do_not_change_the_enemy(self):
        """인원수 보정이 없다: 사람 수가 달라도 컴퓨터 한 자리 몫의 물량은 같다."""
        for name, d in self.all:
            self.assertFalse(d.get("humans_scale"), name)
            text = rules.Rules(d, land.Lobby(d)).text()
            on = copy.deepcopy(d)
            on["humans_scale"] = True
            self.assertGreater(len(rules.Rules(on, land.Lobby(on)).text()), len(text), name)


class Flow(Base):
    def world(self, d, people, minutes, hands=True):
        lobby, got = land.Lobby(d), [{} for _ in d["styles"][0]["rooms"]]
        r, w = balance.setup(d, flat(d), lobby, got, None, people, 5)
        crew = [balance.Hand(w, r, n, got, {"smart": 0}, 5) for n in people] if hands else []
        while w.time < minutes * 60:
            w.turn()
            for h in crew:
                h.act()
        return r, w

    def test_support_left_alone_is_cleared(self):
        d = self.d
        r, w = self.world(d, [1], .3)
        x0, y0, x1, y1 = w.box["field"]
        for u in list(w.pick("Men", 1, w.box["field"])):
            u.alive = False
        w.count_cache.clear()
        w.make("Terran Medic", 1, (x0 + x1) / 2, (y0 + y1) / 2)
        for _ in range(6):
            w.turn()
        self.assertFalse([u for u in w.pick("Terran Medic", 1) if u.alive], "메딕만 남았는데 안 치워졌다")

    def test_draft_waits_until_all_dead(self):
        d = self.d
        r, w = self.world(d, [1], .5)
        if not w.pick("Men", 1, w.box["field"]):
            self.skipTest("아직 부대가 없다")
        drafter = d["crew"]["drafter"]
        for u in w.pick(drafter, 1):
            u.alive = False
        w.count_cache.clear()
        for u in w.pick("Men", 1, w.box["field"]):
            u.safe = True
        for _ in range(30):
            w.turn()
        self.assertFalse(w.pick(drafter, 1), "부대가 살아 있는데 시민이 나왔다")

    def test_computers_draft_grow_and_break(self):
        for name, d in self.all:
            soft = copy.deepcopy(d)
            r, w = self.world(soft, [1], 6)
            bots = [b for b in r.s.bots]
            self.assertTrue(any(w.custom[b] >= 2 for b in bots), f"{name}: 컴퓨터가 안 큰다 {[w.custom[b] for b in bots]}")
            hurt = [u for u in w.f.units if u.building and u.own in bots and u.hp < u.maxhp]
            gone = sum(w.deaths.get((o, r.slot.get("broken", "")), 0) for o in r.s.owner)
            self.assertTrue(hurt or gone, f"{name}: 6분 동안 아무 건물도 안 다쳤다")


class Squads(unittest.TestCase):
    def test_duels_make_sense(self):
        z, m = {"Zerg Zergling": 8}, {"Zerg Mutalisk": 3}
        self.assertGreater(world.duel(m, z), .5, "저글링은 뮤탈을 못 친다")
        self.assertLess(world.duel({"Terran Vulture": 3}, {"Protoss Dragoon": 3}), .5)
        self.assertGreater(world.duel({"Protoss Zealot": 5}, {"Protoss Zealot": 3}), .5)

    def test_dominant_squad_is_refused(self):
        d = form.load(EXAMPLES[0])
        q = d["rooms"][d["styles"][0]["rooms"][0]][0]
        d["squads"][q]["units"] = {"Protoss Archon": 6}
        d["styles"] = [{**d["styles"][0], "rooms": d["styles"][0]["rooms"][:1]}]
        bad = form.Bad()
        balance.squads(d, bad, [])
        self.assertTrue(any(q in a for a, _ in bad), bad.tell())


class Land(Base):
    def test_places_turn(self):
        for name, d in self.all:
            x0, y0, w, h = d["land"]["field"]
            for p in land.places(d):
                for x, y in [p["core"], p["home"], p["scrap"], *[s for rows in p["fronts"].values() for s in rows]]:
                    self.assertTrue(x0 <= x < x0 + w and y0 <= y < y0 + h, name)

    def test_lobby_does_not_overlap(self):
        for name, d in self.all:
            lobby = land.Lobby(d)
            self.assertEqual(lobby.lost, [], name)
            boxes = lobby.boxes()
            for i, (a, b, c, e) in enumerate(boxes):
                for x, y, w, h in boxes[:i]:
                    self.assertTrue(a >= x + w or x >= a + c or b >= y + h or y >= b + e, name)


class Build(Base):
    """예시로 맵을 짓는다. 모의는 빼고 지형, 배치, 능력치, 되읽기만 본다."""

    def test_sketch_and_cut_road(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, d in self.all:
                d = copy.deepcopy(d)
                d["land"]["doodads"] = 0
                d["allow"] = {"alike": "시험"}
                out = os.path.join(tmp, "a.scx")
                recipe.build(out, d, only_sketch=True)
                self.assertTrue(os.path.getsize(out) > 20000, name)
            d["land"]["paint"].append({"shape": "ellipse", "terrain": "없음", "tile": True, "each": True, "at": d["land"]["place"]["home"], "size": [14, 14]})
            with self.assertRaises(form.Refused):
                recipe.build(out, d, only_sketch=True)


if __name__ == "__main__":
    names = [a for a in sys.argv[1:] if not a.startswith("-")]
    pick = names or ["Shape", "Text", "Seats", "Flow", "Squads", "Land"]
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(globals()[n]) for n in pick)
    sys.exit(not unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful())
