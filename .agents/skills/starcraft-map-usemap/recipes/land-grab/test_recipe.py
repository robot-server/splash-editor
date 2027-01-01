"""배운 맵 없이 도는 시험. 나눠 돌릴 수 있다: python3 test_recipe.py [Rules|Rivals|Refusals|Requests|Maps ...]

Rules, Rivals, Refusals, Requests 는 셈과 모의만 해서 빠르다. Maps 는 예시를 실제로 만들고 SPLASH_CLI 와 SC_INSTALL 이 있어야 한다."""
from __future__ import annotations

import collections
import copy
import json
import os
import pathlib
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.join(HERE, "..", "..", "scripts")
sys.path[:0] = [HERE, SCRIPTS]
import unit_facts as facts  # noqa: E402
import design  # noqa: E402
import play  # noqa: E402
import rules  # noqa: E402
import scmap  # noqa: E402
from design import CYCLE, Design, Refused, copy_problems, plan_problems, shape_problems  # noqa: E402
from world import World, parse  # noqa: E402

EXAMPLES = {f[:-5]: json.load(open(os.path.join(HERE, "examples", f), encoding="utf-8")) for f in sorted(os.listdir(os.path.join(HERE, "examples"))) if f.endswith(".json")}
STATS = play.load_stats()


def small():
    """시험에만 쓰는 작은 판: 3x3 칸, 사람 둘과 컴퓨터 둘."""
    say = {k: f"{{노랑}}{k}{{기본}}" + "".join("{%s}" % s for s in slots) for k, (_f, slots) in design.SAYS.items()}
    ling = {"unit": "Zerg Hydralisk", "n": 6}
    return {
        "concept": "시험", "size": [64, 64], "level": "보통", "players": 1, "length": [2, 30],
        "ground": {"tileset": 4, "how": "네모", "wall": "Water", "cell": "Dirt", "room": "Dirt", "decor": 0},
        "cells": [{"id": f"{r}{c}", "rect": [2 + 14 * c, 2 + 12 * r, 14, 12]} for r in range(3) for c in range(3)],
        "seats": [{"seat": 1, "who": "사람", "team": "가", "home": ["00"], "troops": ling}, {"seat": 2, "who": "사람", "team": "나", "home": ["02"], "troops": ling},
                  {"seat": 7, "who": "컴퓨터", "team": "다", "home": ["20"], "troops": ling, "rival": "기본"}, {"seat": 8, "who": "컴퓨터", "team": "라", "home": ["22"], "troops": ling, "rival": "기본"}],
        "teams": {t: {"name": t} for t in "가나다라"},
        "kinds": [{"id": "굴", "building": "Zerg Sunken Colony", "name": "굴", "hp": 3000, "unit": "Zerg Hydralisk", "n": 1, "every": 6}],
        "units": {"Zerg Hydralisk": {"name": "히드라", "hp": 80, "damage": 10}},
        "claim": {"how": ["밀어내기"], "price": 200, "need": 3, "kind": "굴"},
        "money": {"start": 300, "every": 10, "ore": 15, "kill": 4, "raze": 100}, "cap": {"base": 15, "land": 8},
        "comeback": {"refund": 50}, "win": {}, "landless": 30, "left": "빈 땅", "empty": "빈 땅",
        "rivals": {"기본": {"think": 10, "wait": 5, "troops": 6, "send": "모두", "wants": ["빈 땅", "아무 데나"], "stick": 1, "income": 0}},
        "text": {"title": "시험", "description": "시험", "goals": "{노랑}목표\n{초록}이김\n{빨강}짐", "briefing": ["시험"], "picker": "일꾼", "board": "땅", "forces": ["사람", "컴퓨터"], "tips": [], "say": {k: v for k, v in say.items()}}}


def courier(d):
    d["claim"].update(how=["배달"], courier={"unit": "Zerg Overlord", "name": "나르미", "hp": 200})
    d["rivals"]["기본"]["wait"] = 9000
    return d


def D_at(D, x, y):
    """그 픽셀이 있는 칸."""
    return next(c for c in D.order if D.cells[c]["rect"][0] * 32 <= x < sum(D.cells[c]["rect"][::2]) * 32 and D.cells[c]["rect"][1] * 32 <= y < sum(D.cells[c]["rect"][1::2]) * 32)


def tidy(d):
    """쓰지 않는 글 칸을 남겨도 되므로 필요한 것만 확인한다."""
    return [b for b in plan_problems(Design(d))]


def world(d, here=(1,), seed=1, log=None):
    D = Design(d)
    A = play.Arena(D, STATS)
    return World(D, A.rows, A.land, STATS, list(here), random.Random(seed), A.first, log)


def lands(W, p):
    return W.count["판", p, "Buildings"]


def var(d, name):
    return rules.Script(Design(d)).slot(name)


class Rules(unittest.TestCase):
    def test_hold_claims_and_pays(self):
        d = small()
        d["seats"][2]["rival"] = d["seats"][3]["rival"] = "잠"
        d["rivals"] = {"잠": {**d["rivals"]["기본"], "wait": 9000}}
        d["money"].update(ore=0, kill=0)
        W = world(d)
        W.send([u for u in W.units if u.own == 1 and u.speed], *Design(d).middle("01"))
        for _ in range(12):
            W.advance()
        self.assertEqual(lands(W, 1), 2)
        self.assertEqual(W.ore[1], 100)

    def test_no_money_no_land(self):
        d = small()
        d["money"].update(start=0, ore=0)
        W = world(d)
        W.send([u for u in W.units if u.own == 1 and u.speed], *Design(d).middle("01"))
        for _ in range(12):
            W.advance()
        self.assertEqual(lands(W, 1), 1)

    def test_worker_builds_and_grows(self):
        d = workers(small())
        self.assertEqual(tidy(d), [])
        W = world(d)
        D = Design(d)
        u = W.make("Terran SCV", 1, *D.middle("01"))
        W.advance()
        self.assertTrue(u.dead)
        self.assertEqual(lands(W, 1), 2)
        W.make("Terran SCV", 1, *D.middle("00"))
        for _ in range(3):
            W.advance()
        self.assertEqual(W.count["땅 00", 1, "Zerg Spawning Pool"], 1)
        self.assertEqual(sum(n for (_p, t), n in W.said.items() if "lose_land" in t), 0, "키우는 동안 잃었다고 알리면 안 된다")

    def test_troops_alone_take_nothing_when_a_courier_is_needed(self):
        """배달: 병력과 돈이 있어도 나르는 유닛을 데려가지 않으면 땅이 안 먹힌다."""
        W, D = world(courier(small())), Design(courier(small()))
        W.ore[1] = 5000
        W.send([u for u in W.units if u.own == 1 and u.dmg and u.speed], *D.middle("01"))
        for _ in range(25):
            W.advance()
        self.assertGreater(W.count["땅 01", 1, "Zerg Hydralisk"], 3)
        self.assertEqual(lands(W, 1), 1)
        self.assertEqual(W.total[1, "Zerg Overlord"], 1)

    def test_courier_builds_where_it_stays(self):
        d = courier(small())
        self.assertEqual(tidy(d), [])
        d["money"].update(ore=0, kill=0)
        W, D = world(d), Design(d)
        W.advance()
        ship = next(u for u in W.units if u.own == 1 and u.kind == "Zerg Overlord")
        W.shift(ship, *D.middle("01"))
        for _ in range(2):                                # 지나가는 것만으로는 안 선다
            W.advance()
        self.assertEqual(lands(W, 1), 1)
        for _ in range(3):
            W.advance()
        self.assertEqual(lands(W, 1), 2)
        self.assertEqual(W.ore[1], 100)
        self.assertEqual(W.total[1, "Zerg Overlord"], 0, "값을 치르면 사라지고 돈이 모자라면 새로 안 나온다")
        W.ore[1] = 200
        W.advance()
        ship = next(u for u in W.units if u.own == 1 and u.kind == "Zerg Overlord")
        self.assertIn("땅 01", ship.places, "나중에 얻은 땅에서 나온다")
        self.assertNotIn("터 01", ship.places)
        W.ore[1] = 0
        W.advance()
        self.assertEqual(W.total[1, "Zerg Overlord"], 0)

    def test_zerg_buildings_rise_on_bare_ground(self):
        """나르는 유닛이 보고 있는 땅에 크립이 없어도 선다. 그냥 세워서 안 서면 해처리를 세웠다 치워 크립을 남기고 다시 세운다."""
        d = courier(small())
        d["money"].update(ore=0, kill=0)
        A = play.Arena(Design(d), STATS)
        help_ = [r for r in A.rows if design.CREEP_HELP in str(r)]
        self.assertEqual(len(help_), 9)
        for rows, want in ((A.rows, 1), ([r for r in A.rows if r not in help_], 0)):
            W = World(A.D, rows, A.land, STATS, [1], random.Random(1), A.first, None)
            W.advance()
            ship = next(u for u in W.units if u.own == 1 and u.kind == "Zerg Overlord")
            for _ in range(6):
                if not ship.dead:
                    W.shift(ship, *A.D.middle("01"))
                W.advance()
            self.assertEqual(W.count["땅 01", 1, "Zerg Sunken Colony"], want)
            self.assertEqual(W.total[1, design.CREEP_HELP], 0, "해처리는 남지 않는다")
            self.assertGreater(W.unbuilt[1, "Zerg Sunken Colony"], 0)
        self.assertIn(design.CREEP_HELP, A.D.stands(), "해처리가 설 바닥까지 본다")
        self.assertNotIn(design.CREEP_HELP, Design(cast_support(small())).stands())
        other = rules.Script(Design(cast_support(small()))).build()
        self.assertNotIn(design.CREEP_HELP, other, "크립이 필요 없는 건물이면 쓰지 않는다")

    def test_computer_builds_only_where_it_has_seen(self):
        """컴퓨터가 빈자리를 맡는 건물은 가 본 적 없는 땅에 선다. 컴퓨터의 가리개를 걷어야 한다."""
        d = small()
        d["empty"] = "컴퓨터"
        d["rivals"]["기본"]["wait"] = 9000
        for lifted in (True, False):
            W = world(d, (1,))
            W.lifted = lifted
            W.advance()                                   # 다음 바퀴에는 함께 받은 병력이 그 땅을 보고 스스로 차지할 수 있다
            self.assertEqual(W.count["땅 02", 8, "Buildings"], int(lifted))

    def test_shop_waits_for_money_and_sells_one(self):
        """돈이 모자라면 글 없이 그대로 두고, 모이는 순간 사진다. 사면 제자리로 돌아와 하나만 사진다."""
        d = workers(small())
        d["money"].update(start=0, ore=0, kill=0)
        W, D = world(d), Design(d)
        W.advance()
        man = next(u for u in W.units if u.own == 1 and u.kind == W.D.picker and "상점" in u.places)
        W.shift(man, *W.middle("물건 0"))
        before = sum(W.said.values())
        for _ in range(3):
            W.advance()
        self.assertIn("물건 0", man.places, "돈이 없어도 돌려보내지 않는다")
        self.assertEqual((W.total[1, "Terran SCV"], sum(W.said.values())), (0, before))
        W.ore[1] = 350
        for _ in range(4):
            W.advance()
        self.assertEqual(W.ore[1], 250, "한 번 올리면 하나만 산다")
        self.assertIn("상점 자리", man.places)

    def test_rivals_grow_stronger_with_time(self):
        """later: 시간이 되면 컴퓨터의 건물에서만 센 유닛이 나오고, 상한이 찼으면 약한 병력을 바꾼다."""
        d = small()
        d["units"]["Hunter Killer (Hydralisk)"] = {"name": "사냥꾼", "hp": 200, "damage": 40}
        d["rivals"]["기본"].update(wait=9000, later=[{"after": 2, "unit": "Hunter Killer (Hydralisk)"}])
        self.assertEqual(shape_problems(d) or tidy(d), [])
        W = world(d)
        for _ in range(85):
            W.advance()
        self.assertEqual(W.total[7, "Hunter Killer (Hydralisk)"], 0)
        full = W.total[7, "Men"]
        for _ in range(150):
            W.advance()
        self.assertGreater(W.total[7, "Hunter Killer (Hydralisk)"], 10)
        self.assertLess(W.total[7, "Zerg Hydralisk"], 5)
        self.assertLessEqual(W.total[7, "Men"], full + 1)
        self.assertEqual(W.total[1, "Hunter Killer (Hydralisk)"], 0)

    def test_only_people_win_by_the_crown(self):
        """who 가 사람이면 컴퓨터는 특별한 땅을 처음부터 갖고 있어도 그것으로 못 이긴다."""
        for who, want in (("모두", "Defeat"), ("사람", None)):
            d = small()
            d["rivals"]["기본"]["wait"] = 9000
            d["win"] = {"crown": {"cells": ["20"], "seconds": 20, "how": "이어서", "who": who}}
            self.assertEqual(shape_problems(d) or tidy(d), [])
            W = world(d)
            for _ in range(30):
                W.advance()
            self.assertEqual(W.result.get(1), want)

    def test_empty_seats_are_played_by_the_computer(self):
        """안 들어온 사람의 땅과 병력은 컴퓨터가 맡고, 들어온 사람의 자리는 건드리지 않는다. 끄면 빈 땅으로 남는다."""
        for empty, owner in (("컴퓨터", 8), ("빈 땅", None)):
            d = small()
            d["empty"] = empty
            d["rivals"]["기본"]["wait"] = 9000
            W = world(d, (1,))
            for _ in range(4):
                W.advance()
            self.assertEqual([p for p in range(1, 9) if W.count["땅 02", p, "Buildings"]], [owner] if owner else [])
            self.assertEqual(W.count["땅 02", 8, "Zerg Hydralisk"] >= 6, bool(owner))
            self.assertEqual(W.count["땅 00", 1, "Buildings"], 1)
            W = world(d, (1, 2))
            for _ in range(4):
                W.advance()
            self.assertEqual(W.count["땅 02", 2, "Buildings"], 1)
            for u in [u for u in W.units if u.own == 1]:  # 나중에 다 잃어도 새로 채우지 않는다
                W.drop(u)
            for _ in range(4):
                W.advance()
            self.assertEqual(W.count["땅 00", 7, "Buildings"], 0)

    def test_who_stands_in_is_up_to_the_design(self):
        """컴퓨터가 여럿이면 빈자리를 나눠 맡고, 자리마다 누가 맡을지나 비워 둘지도 정할 수 있다."""
        d = small()
        d["empty"] = "컴퓨터"
        self.assertEqual([Design(d).filler(h) for h in (1, 2)], [7, 8])
        for who in (7, 8, 0):
            d["seats"][1]["stand_in"] = who
            d["rivals"]["기본"]["wait"] = 9000
            self.assertEqual(shape_problems(d) or tidy(d), [])
            W = world(d, (1,))
            for _ in range(4):
                W.advance()
            self.assertEqual([p for p in range(1, 9) if W.count["땅 02", p, "Buildings"]], [who] if who else [])
        d["seats"][1]["stand_in"] = 1
        self.assertTrue(any("stand_in" in w for _k, w, _m in tidy(d)))

    def test_each_side_has_its_own_stand_in(self):
        """편마다 컴퓨터가 있으면 안 들어온 자리도 도중에 나간 자리도 같은 편 컴퓨터가 맡는다."""
        d = small()
        d["empty"] = d["left"] = "컴퓨터"
        d["seats"][1:1] = [{**d["seats"][0], "seat": 3, "home": ["10"]}]
        d["seats"][2:2] = [{**d["seats"][2], "seat": 4, "home": ["12"]}]
        for s in d["seats"]:
            if s["who"] == "컴퓨터":
                s.update(home=[], team={7: "가", 8: "나"}[s["seat"]])
        d["teams"] = {t: {"name": t} for t in "가나"}
        d["rivals"]["기본"]["wait"] = 9000
        self.assertEqual(tidy(d), [])
        W = world(d, (1, 2, 4))
        for _ in range(4):
            W.advance()
        owner = lambda c: [p for p in range(1, 9) if W.count[f"땅 {c}", p, "Buildings"]]
        self.assertEqual([owner(c) for c in ("00", "10", "02", "12")], [[1], [7], [2], [4]])
        W.leave(4)
        for _ in range(3):
            W.advance()
        self.assertEqual([owner(c) for c in ("00", "10", "02", "12")], [[1], [7], [2], [8]])

    def test_one_foe_stops_the_claim(self):
        """내 병력이 훨씬 많아도 적이 하나라도 있으면 안 선다. 나르는 유닛이든 일꾼이든 병력이든 같다."""
        for name, d, kind in (("배달", courier(small()), "Zerg Overlord"), ("일꾼", workers(small()), "Terran SCV"), ("밀어내기", small(), None)):
            with self.subTest(name):
                W, D = world(d), Design(d)
                W.ore[1] = 1000
                W.advance()
                foe = W.make("Zerg Hydralisk", 2, *D.middle("01"))
                mine = [W.make("Zerg Hydralisk", 1, *D.middle("01")) for _ in range(6)]
                body = [next((u for u in W.units if u.own == 1 and u.kind == kind), None) or W.make(kind, 1, *D.middle("01"))] if kind else []
                for u in [foe, *mine, *body]:
                    u.hp = u.max = 1e9
                for _ in range(8):
                    for u in body:
                        W.shift(u, *D.middle("01"))
                    W.advance()
                self.assertGreater(W.count["땅 01", 1, "Zerg Hydralisk"], 5)
                self.assertEqual(W.count["땅 01", 1, "Buildings"], 0)
                self.assertEqual(sum(n for (p, t), n in W.said.items() if p == 1 and "foes" in t), 1 if kind else 0, "왜 안 서는지 한 번만 알린다")
                W.drop(foe)
                for _ in range(6):
                    for u in body:
                        if not u.dead:
                            W.shift(u, *D.middle("01"))
                    W.advance()
                self.assertEqual(W.count["땅 01", 1, "Buildings"], 1)

    def test_landless_courier_comes_to_the_troops(self):
        d = courier(small())
        W, D = world(d), Design(d)
        for u in [u for u in W.units if u.own == 1 and u.building]:
            W.drop(u)
        for _ in range(3):
            W.advance()
        ship = next(u for u in W.units if u.own == 1 and u.kind == "Zerg Overlord")
        self.assertIn("땅 00", ship.places)
        self.assertNotIn("터 00", ship.places)

    def test_a_lone_courier_does_not_stop_the_return(self):
        """병력도 땅도 없이 나르는 유닛만 남은 사람도 우리 편 땅에서 되살아난다."""
        d = courier(teams(small()))
        d["comeback"]["reborn"] = {"every": 10, "unit": "Zerg Hydralisk", "n": 4}
        d["landless"] = 200
        self.assertEqual(tidy(d), [])
        W = world(d, (1, 2))
        W.advance()
        for u in [u for u in W.units if u.own == 1 and (u.building or u.kind == "Zerg Hydralisk")]:
            W.drop(u)
        self.assertEqual(W.total[1, "Zerg Overlord"], 1)
        for _ in range(12):
            W.advance()
        self.assertGreaterEqual(W.total[1, "Zerg Hydralisk"], 4)

    def test_picker_stays_and_keeps_sending(self):
        """작은 지도의 병사는 제자리로 돌아가지 않는다. 서 있는 동안 새로 나온 병력도 계속 보내고, 내려오면 멈춘다."""
        d = small()
        d["size"] = [64, 96]
        d["panel"] = {"rect": [2, 50, 10, 12], "floor": "Dirt", "pad": "Dirt"}
        d["rivals"]["기본"]["wait"] = 9000
        self.assertEqual(tidy(d), [])
        W, D = world(d), Design(d)
        W.advance()
        man = next(u for u in W.units if u.own == 1 and u.kind == W.D.picker)
        self.assertIn("발판 00", man.places, "자기 본진에서 시작한다")
        sent, send = [], W.send
        W.send = lambda units, x, y: (sent.append(([id(u) for u in units], D_at(D, x, y))) if units else None, send(units, x, y))
        W.shift(man, *W.middle("발판 01"))
        W.advance()
        self.assertEqual([c for _u, c in sent], ["01"])
        late = W.make("Zerg Hydralisk", 1, *D.middle("00"))
        there = W.make("Zerg Hydralisk", 1, *D.middle("01"))
        sent.clear()
        for _ in range(4):
            W.advance()
        self.assertTrue(any(id(late) in us for us, _c in sent), "서 있는 동안 나온 병력도 간다")
        self.assertFalse(any(id(there) in us for us, _c in sent), "이미 가 있는 병력은 건드리지 않는다")
        self.assertEqual({c for _u, c in sent}, {"01"})
        self.assertIn("발판 01", man.places)
        sent.clear()
        W.shift(man, *W.middle("발판 10"))               # 내려오지 않고 옆 발판으로 바로 옮겨도 된다
        W.advance()
        self.assertEqual({c for _u, c in sent}, {"10"})
        W.shift(man, *W.middle("지도 자리"))
        W.advance()
        sent.clear()
        for _ in range(8):
            W.make("Zerg Hydralisk", 1, *D.middle("00"))
            W.advance()
        self.assertEqual(sent, [], "내려오면 멈춘다")

    def test_old_land_grows_by_itself(self):
        d = small()
        d["kinds"][0].update(next="큰굴", after=20)
        d["kinds"].append({"id": "큰굴", "building": "Zerg Spawning Pool", "name": "큰굴", "hp": 3000, "unit": "Zerg Hydralisk", "n": 2, "every": 6})
        W = world(d)
        for _ in range(20):
            W.advance()
        self.assertEqual(W.count["땅 00", 1, "Zerg Spawning Pool"], 1)

    def test_everyone_on_the_side_wins_together(self):
        d = teams(small())
        self.assertEqual(tidy(d), [])
        W = world(d, (1, 2))
        for u in [u for u in W.units if u.own > 2]:
            W.drop(u)
        for _ in range(8):
            W.advance()
        self.assertEqual(W.result, {1: "Victory", 2: "Victory"})

    def test_landless_is_out(self):
        d = small()
        d["money"].update(start=0, ore=0, kill=0)
        W = world(d)
        for u in [u for u in W.units if u.own == 1 and u.building]:
            W.drop(u)
        for _ in range(int(30 / CYCLE) + 6):
            W.advance()
            W.ore[1] = 0
        self.assertEqual(W.result.get(1), "Defeat")

    def test_leaver_does_not_stop_the_game(self):
        for left in ("빈 땅", "컴퓨터"):
            for seat in (1, 2):
                d = small()
                d["left"] = left
                d["win"] = {"time": {"minutes": 4, "tie": "함께"}}
                W = world(d, (1, 2))
                for i in range(260):
                    W.advance()
                    if i == 20:
                        W.leave(seat)
                    if i == 22:
                        self.assertEqual(lands(W, 12), 0)
                self.assertIn(3 - seat, W.result)

    def test_clock_picks_the_widest_and_extends_a_tie(self):
        d = small()
        d["rivals"]["기본"]["wait"] = 9000
        d["win"] = {"time": {"minutes": 1, "tie": "연장"}}
        W = world(d, (1, 2))
        for _ in range(int(80 / CYCLE)):
            W.advance()
        self.assertFalse(W.result, "비기면 더 한다")
        W.make("Zerg Sunken Colony", 1, *Design(d).middle("01"))
        for _ in range(int(60 / CYCLE)):
            W.advance()
        self.assertEqual(W.result.get(1), "Victory")

    def test_crown_adds_up(self):
        d = small()
        d["rivals"]["기본"]["wait"] = 9000
        d["win"] = {"crown": {"cells": ["11"], "seconds": 20, "how": "더해서"}}
        W = world(d, (1,))
        W.make("Zerg Sunken Colony", 1, *Design(d).middle("11"))
        for _ in range(24):
            W.advance()
        self.assertEqual(W.result.get(1), "Victory")

    def test_crowd_stays_under_the_limit(self):
        d = small()
        d["rivals"]["기본"]["wait"] = 9000
        W = world(d)
        for _ in range(400):
            W.advance()
        for p in (1, 7, 8):
            self.assertLessEqual(W.total[p, "Men"], 15 + 8 * lands(W, p) + 2)

    def test_wild_refills_but_does_not_pile_up(self):
        d = wild(small())
        self.assertEqual(tidy(d), [])
        d["rivals"]["기본"]["wait"] = 9000
        W = world(d)
        for u in [u for u in W.units if u.own == 6 and not u.building][:3]:
            W.drop(u)
        for _ in range(200):
            W.advance()
        self.assertEqual(W.total[6, "Men"], 5)

    def test_triggers_keep_to_what_the_game_allows(self):
        for name, d in {"작은 판": small(), "일꾼": workers(small()), **EXAMPLES}.items():
            D = Design(d)
            for who, conds, acts, _keep in parse(rules.Script(D).build()):
                self.assertLessEqual(len(conds), 16, name)
                self.assertLess(len(acts), 64, name)
                self.assertFalse([w for w in who if w not in {f"Player {n}" for n in D.seats}], name)
                for kind, a in acts:
                    if kind == "Set Deaths":                 # P8 이나 제 칸에만 적는다. 그 밖의 칸은 비어 있을 수 있다
                        self.assertIn(a[0], ("Current Player", "Player 8"), name)
                    self.assertNotEqual(kind, "Wait", "기다림은 다른 트리거를 막는다")
                for kind, a in conds:
                    if kind == "Deaths":
                        self.assertIn(a[0], ("Current Player", "Player 8"), name)
                    if kind == "Bring" and a[3] == "At most" and a[0] != "Current Player":      # 남의 것을 종류로 '이하' 셀 때는 게임이 다르게 셀 수 있다(OpenBW)
                        self.assertIn(a[1], ("Men", "Buildings"), name)

    def test_people_count_changes_nothing_unless_asked(self):
        """인원수 보정은 기본이 꺼져 있다. 켜야만 사람 수를 센다."""
        d = small()
        S = rules.Script(Design(d))
        S.build()
        self.assertNotIn("people", S.var)
        for e in EXAMPLES.values():                       # 사람이 모두 한편인 맵만 켠다. 사람끼리 겨루는 맵에는 없다
            D = Design(e)
            together = len(D.humans) > 1 and len({D.seats[s]["team"] for s in D.humans}) == 1
            self.assertTrue(all(("by_people" in r) == together for r in e["rivals"].values()))
        d["rivals"]["기본"].update(wait=9000, by_people={"army": [50, 100]})
        self.assertEqual(tidy(d), [])
        got = []
        for here in ((1,), (1, 2)):
            W = world(d, here)
            for _ in range(200):
                W.advance()
            got.append(W.total[7, "Men"])
        self.assertLess(got[0], got[1] - 5)

    def test_placed_units_do_not_overlap(self):
        for name, d in {"작은 판": wild(small()), **EXAMPLES}.items():
            rows = [(x, y) for u, _o, x, y in play.preplaced(Design(d)) if not STATS[u]["flags"] & 1]
            for i, (x, y) in enumerate(rows):
                self.assertFalse([1 for u, v in rows[:i] if abs(x - u) < 17 and abs(y - v) < 17], name)

    def test_words_come_from_the_design(self):
        d = small()
        mark = copy.deepcopy(d)
        mark["text"] = json.loads(re.sub(r"[가-힣]+", lambda m: m[0] if m[0] in (*design.COLORS, "편", *design.Design(d).values()) else "표시", json.dumps(d["text"], ensure_ascii=False)))
        mark["text"]["forces"] = ["표시a", "표시b"]
        for _who, _c, acts, _k in parse(rules.Script(Design(mark)).build()):
            for kind, a in acts:
                if kind in ("Display Text Message", "Set Mission Objectives"):
                    self.assertFalse(set(re.findall(r"[가-힣]+", a[-1])) - {"표시", "가", "나", "다", "라"}, a)


class Rivals(unittest.TestCase):
    """원본에 없던 컴퓨터 상대가 정말 땅을 넓히고 싸우는가."""

    def test_they_expand_from_every_seat(self):
        for send in ("모두", "두 칸", "옆 칸"):
            d = small()
            d["rivals"]["기본"]["send"] = send
            W = world(d)
            for _ in range(int(120 / CYCLE)):
                W.advance()
            self.assertGreaterEqual(lands(W, 7) + lands(W, 8), 5, send)

    def test_they_attack_people(self):
        d = small()
        got = 0
        for seed in range(3):
            W = world(d, seed=seed)
            for _ in range(int(900 / CYCLE)):
                W.advance()
            got += W.result.get(1) == "Defeat"
        self.assertEqual(got, 3, "가만히 있으면 진다")

    def test_strength_follows_the_design(self):
        """성격 칸만 바꿔 쉬움부터 아주 어려움까지 벌어진다."""
        rate = []
        for r in ({"think": 45, "miss": 5, "send": "옆 칸"}, {"think": 5, "send": "모두", "wait": 1, "income": 80, "guard": 4, "wants": ["사람", "빈 땅", "아무 데나"], "buys": [{"unit": "Zerg Hydralisk", "n": 4, "price": 150}]}):
            d = small()
            d["rivals"]["기본"].update(r)
            rows = play.measure(Design(d), STATS, [([1 + i % 2], i, "보통") for i in range(8)], workers=1)
            rate.append(sum(bool(x["won"]) for x in rows))
        self.assertGreaterEqual(rate[0], 6)
        self.assertLessEqual(rate[1], 2)

    def test_no_seat_is_picked_on(self):
        """앞 번호 칸만 자주 치면 그 자리에 앉은 사람만 진다."""
        d, n = small(), var(small(), "target")
        first = collections.Counter()
        for seed in range(60):
            W = world(d, seed=seed)
            while not W.deaths[7, n]:
                W.advance()
            first[W.deaths[7, n]] += 1
        self.assertEqual(len(first), 2)
        self.assertGreater(min(first.values()), 15, first)

    def test_target_choices(self):
        d = small()
        d["win"] = {"crown": {"cells": ["11"], "seconds": 600, "how": "더해서"}}
        d["rivals"]["기본"].update(wants=["특별한 땅", "사람", "앞선 편", "약한 땅", "아무 데나"], weak=4, guard=3)
        self.assertEqual(tidy(d), [])
        W = world(d, (1, 2))
        for _ in range(int(240 / CYCLE)):
            W.advance()
        self.assertTrue(W.count["땅 11", 7, "Buildings"] or W.count["땅 11", 8, "Buildings"] or W.result)


def workers(d):
    d["claim"].update(how=["일꾼"], grow="일꾼", carriers=[{"id": "일꾼", "unit": "Terran SCV", "name": "일꾼", "hp": 60, "price": 100, "gives": {"굴": 100}}])
    d["kinds"][0]["next"] = "큰굴"
    d["kinds"].append({"id": "큰굴", "building": "Zerg Spawning Pool", "name": "큰굴", "hp": 3000, "unit": "Zerg Hydralisk", "n": 2, "every": 6})
    d["shop"] = {"rect": [2, 46, 14, 9], "goods": [{"kind": "일꾼", "carrier": "일꾼", "name": "일꾼", "price": 100, "say": "{초록}일꾼"}]}
    return d


def troop(d, unit, damage, **more):
    """모든 병력을 그 유닛으로 바꾼다."""
    text = json.dumps({k: v for k, v in d.items() if k != "units"}, ensure_ascii=False).replace("Zerg Hydralisk", unit)
    rest = json.loads(text)
    d.clear()
    d.update(rest, units={unit: {"name": "병력", "hp": 120, "damage": damage, **more}})
    return d


def teams(d):
    for s, t in zip(d["seats"], "가가다다"):
        s["team"] = t
    d["teams"] = {"가": {"name": "가"}, "다": {"name": "다"}}
    return d


def wild(d):
    d["seats"].insert(0, {"seat": 6, "who": "야생", "team": "괴물", "home": ["11"]})
    d["cells"][4]["guard"] = {"unit": "Zerg Hydralisk", "n": 5}
    d["text"]["forces"] = ["사람", "컴퓨터", "괴물"]
    return d


class Refusals(unittest.TestCase):
    def refused(self, change, word):
        d = small()
        change(d)
        bad = shape_problems(d) or tidy(d)
        self.assertTrue(any(word in f"{w} {m}" for _k, w, m in bad), f"'{word}' 이 없습니다: {bad}")

    def test_small_is_fine(self):
        self.assertEqual(shape_problems(small()), [])
        self.assertEqual(tidy(small()), [])

    def test_upgrades_end_at_once(self):
        """시간을 안 적으면 1초 안에 끝나고, 오래 걸리게 하려면 까닭이 있어야 한다."""
        def ups(**more):
            d = small()
            d["size"] = [64, 96]
            d["units"]["Zerg Hydralisk"]["bonus"] = 1
            d["upgrades"] = {"rect": [2, 50, 18, 9], "rows": [{"what": "저그 사격", "name": "공업", "building": "공업소", "price": 100, "step": 50, **more}]}
            return d
        self.assertEqual(shape_problems(ups()) or tidy(ups()), [])
        self.assertLessEqual(Design(ups()).ups[0]["seconds"], 1)
        self.assertTrue(any("바로 끝나야" in m for _k, _w, m in tidy(ups(seconds=15))))
        self.assertEqual(tidy(ups(seconds=15, why="오래 연구하는 것이 놀이의 핵심이다")), [])

    def test_upgrades_go_to_the_end(self):
        """단계를 안 적으면 0에서 255까지 열린다. 까닭을 적으면 그 값대로 나오고, 까닭 없이 낮추면 거절한다."""
        def ups(**more):
            d = small()
            d["size"] = [64, 96]
            d["units"]["Zerg Hydralisk"]["bonus"] = 1
            d["upgrades"] = {"rect": [2, 50, 18, 9], "rows": [{"what": "저그 사격", "name": "공업", "building": "공업소", "price": 100, "step": 50, **more}]}
            return d
        self.assertEqual(shape_problems(ups()) or tidy(ups()), [])
        self.assertEqual([Design(ups()).ups[0][k] for k in ("start", "levels")], [0, 255])
        for low in ({"levels": 20}, {"start": 3}):
            self.assertTrue(any("까닭이 없으면" in m for _k, _w, m in tidy(ups(**low))))
            self.assertEqual(shape_problems(ups(**low, why="사용자가 20까지만이라고 함")) or tidy(ups(**low, why="사용자가 20까지만이라고 함")), [])
        self.assertTrue(any("1~255" in m for _k, _w, m in tidy(ups(levels=300))))
        self.assertTrue(any("65535" in m for _k, _w, m in tidy(ups(step=300))))
        W = world(ups(levels=2, start=1, why="시험"))
        row, W.ore[1] = W.D.ups[0], 9000
        self.assertEqual(W.level[1, 11], 1)
        for _ in range(4):
            W.study(1, row)
            W.advance()
        self.assertEqual(W.level[1, 11], 2)

    def test_every_upgrade_building_has_power(self):
        """프로토스 업그레이드 건물이 파일런 범위 밖이면 버튼이 안 눌린다."""
        d = small()
        for whats in (["프로토스 지상"], ["프로토스 지상", "프로토스 지상 방어"], ["프로토스 지상", "프로토스 공중", "프로토스 공중 방어"]):
            d["upgrades"] = {"rect": [2, 50, 10, 18], "rows": [{"what": w, "name": w, "building": "건물", "price": 100, "step": 0} for w in whats]}
            D = Design(d)
            left, top = D.up_corner()
            rows = [(b, own, (left + 1 + 4 * i) * 32 + 48, (top + y) * 32 + 32) for b, y in D.up_rows()[0] for i, own in enumerate(D.humans)]
            pylons = [r for r in play.preplaced(D) if r[0] == "Protoss Pylon"]
            self.assertEqual(design.dark_problems(rows + pylons), [])
            self.assertEqual(len(design.dark_problems(rows)), len(rows))
            self.assertEqual(len(design.dark_problems(rows + [(u, own, x, y + 900) for u, own, x, y in pylons])), len(rows))

    def test_nothing_is_assumed(self):
        for key in design.SHAPE:
            if not key.endswith("?"):
                d = small()
                del d[key]
                self.assertTrue(any(w == key for _k, w, _m in shape_problems(d)), key)

    def test_broken_designs(self):
        def human_at_8(d):
            d["seats"][3].update(who="사람")
            d["seats"][3].pop("rival")
        cases = [
            (human_at_8, "P8"),
            (lambda d: d.update(size=[64, 96], panel={"rect": [2, 50, 30, 30], "floor": "Dirt", "pad": "Dirt"}), "오래 걸립니다"),
            (lambda d: d["claim"].update(how=["배달"]), "나르는 유닛이 없습니다"),
            (lambda d: (d["kinds"][0].update(unit="Protoss Dark Templar"), d["units"].update({"Protoss Dark Templar": {"name": "칼", "hp": 80, "damage": 10}})), "영영 막힙니다"),
            (lambda d: d.update(techs=["고스트 은신"]), "숨은 것을 칸에"),
            (lambda d: courier(d)["claim"].update(how=["배달", "밀어내기"]), "혼자 씁니다"),
            (lambda d: courier(d)["claim"]["courier"].update(name="나르미 200원"), "값을 적지 마세요"),
            (lambda d: d["claim"].update(courier={"unit": "Zerg Overlord", "name": "나르미", "hp": 200}), "'배달' 일 때만"),
            (lambda d: d["seats"].__delitem__(slice(2, 4)), "P8"),
            (lambda d: [s.update(who="야생") for s in d["seats"][2:]], "상대가 없습니다"),
            (lambda d: d["cells"][4].update(rect=[16, 14, 20, 12]), "겹칩니다"),
            (lambda d: d["cells"][8].update(rect=[50, 50, 14, 12]), "비워 둡니다"),
            (lambda d: d.update(roads=[["00", "01"]]), "이웃한 칸이 없습니다"),
            (lambda d: d["cap"].update(land=200), "1700"),
            (lambda d: d["rivals"]["기본"].update(troops=40), "영영 가만히"),
            (lambda d: d["rivals"]["기본"].update(wants=["빈 땅"]), "아무 데나"),
            (lambda d: d["rivals"]["기본"].update(by_people={"income": [1]}), "by_people"),
            (lambda d: d["kinds"][0].update(building="Terran Barracks"), "띄울 수 있어"),
            (lambda d: d["kinds"][0].update(building="Terran Comsat Station"), "애드온"),
            (lambda d: d["kinds"][0].update(building="Zerg Extractor"), "가스"),
            (lambda d: d["kinds"][0].update(unit="Zerg Queen"), "건물을 칠 수 있는 것이 없습니다"),
            (lambda d: d["kinds"][0].update(unit="Terran Siege Tank (Siege Mode)"), "병력으로 못 씁니다"),
            (lambda d: d["kinds"][0].update(unit="Goliath Turret"), "튕기거나"),
            (lambda d: d["kinds"][0].update(unit="Khaydarin Crystal"), "움직이지 못해"),
            (lambda d: d["kinds"][0].update(building="Terran Beacon"), "깨지지 않아"),
            (lambda d: workers(d).update(picker={"unit": "Zerg Larva"}), "가만히 있지 않습니다"),
            (lambda d: d["kinds"][0].update(unit="Terran Barracks"), "건물입니다"),
            (lambda d: d["kinds"][0].update(unit="Zerg Hydralisc"), "잘못 적었나요"),
            (lambda d: workers(d).update(picker={"unit": "Rhynadon (Badlands Critter)"}), "저 혼자 돌아다녀"),
            (lambda d: workers(d).update(picker={"unit": "Zerg Hydralisk"}), "병력이나 나르는 유닛과 같습니다"),
            (lambda d: workers(d).update(picker={"unit": "Terran Bunker"}), "건물입니다"),
            (lambda d: courier(d)["claim"]["courier"].update(unit="Rhynadon (Badlands Critter)"), "저 혼자 돌아다녀"),
            (lambda d: (courier(d), troop(d, "Protoss Zealot", 16)), "영영 못 얻습니다"),
            (lambda d: (troop(d, "Terran Marine", 6), d["kinds"].append({"id": "둘", "building": "Zerg Spawning Pool", "name": "둘", "hp": 900, "unit": "Jim Raynor (Marine)", "n": 1, "every": 6}),
                        d["units"].update({"Jim Raynor (Marine)": {"name": "레이너", "hp": 200, "damage": 30}}), d["claim"].update(how=["배달"], courier={"unit": "Terran Marine", "name": "나르미", "hp": 60})), "병력이나 고르는 유닛과 같습니다"),
            (lambda d: d["claim"].update(how=["일꾼"]), "일꾼이 없습니다"),
            (lambda d: d["claim"].pop("kind"), "claim.kind"),
            (lambda d: d["comeback"].update(reborn={"every": 10, "unit": "Zerg Hydralisk", "n": 3}), "같은 편"),
            (lambda d: d["win"].update(lands={"count": 50, "hold": 10}), "칸입니다"),
            (lambda d: d["text"]["say"].pop("take"), "text.say.take"),
            (lambda d: d["text"].update(goals="목표"), "text.goals"),
            (lambda d: d["text"]["say"].update(take="땅을(를) 얻었습니다 {없는것}"), "없는 이름표"),
            (lambda d: workers(d)["shop"]["goods"][0].update(name="일꾼 100원"), "값을 적지 마세요"),
            (lambda d: workers(d)["claim"]["carriers"][0].update(gives={"굴": 60}), "100"),
            (lambda d: d["kinds"][0].update(building="Protoss Gateway"), "동력"),
            (lambda d: d["kinds"].append({"id": "둘", "building": "Terran Armory", "name": "둘", "hp": 900, "unit": "Zerg Hydralisk", "n": 1, "every": 6}), "크립"),
            (lambda d: d["money"].update(ores=3), "모르는 칸"),
        ]
        for change, word in cases:
            with self.subTest(word):
                self.refused(change, word)

    def test_copies_are_refused(self):
        first = next(iter(EXAMPLES.values()))
        same = copy.deepcopy(first)
        self.assertTrue(copy_problems(Design(same), None))
        for c in same["cells"]:                                  # 뒤집어도 같은 배치다
            c["rect"][0] = same["size"][0] - c["rect"][0] - c["rect"][2]
        self.assertTrue(copy_problems(Design(same), None))
        same["bend"] = {"닮음": "사용자가 그대로 해 달라고 했다"}
        self.assertFalse(copy_problems(Design(same), None))
        for a in EXAMPLES:
            self.assertFalse(copy_problems(Design(EXAMPLES[a]), os.path.join(HERE, "examples", a + ".json")), "예시끼리도 닮지 않는다")

    def test_a_bad_balance_is_refused(self):
        import recipe
        d = small()
        d.update(level="아주 어려움")
        d["rivals"]["기본"].update(think=60, wait=600)
        _text, bad = recipe.judge(Design(d), STATS, None, None, 1, 6)
        self.assertTrue(any(k == "난이도" for k, _w, _m in bad), bad)


# ------------------------------------------------------------------ 사용자가 할 법한 말. 코드를 안 고치고 설계만으로 되는가

def ask_ten_minutes(d):
    d.update(length=[2, 14])
    d["win"] = {"time": {"minutes": 10, "tie": "함께"}}


def ask_space(d):
    d["ground"].update(tileset=1, wall="Space", cell="Platform", line="Plating", room="Dark Platform")


def ask_very_hard(d):
    d["level"] = "아주 어려움"
    d["rivals"]["기본"].update(think=6, wait=1, income=70, guard=4)


def ask_mutal(d):
    """뮤탈 땅따먹기: 떨어진 섬. 벽 대신 하늘이다."""
    d["kinds"] = [{"id": "둥지", "building": "Zerg Spire", "name": "둥지", "hp": 2500, "unit": "Zerg Mutalisk", "n": 1, "every": 8}]
    d["units"] = {"Zerg Mutalisk": {"name": "뮤탈리스크", "hp": 120, "damage": 9}}
    d["claim"]["kind"] = "둥지"
    for s in d["seats"]:
        s["troops"] = {"unit": "Zerg Mutalisk", "n": 6}
    d["cells"] = [{**c, "rect": [c["rect"][0] + 2, c["rect"][1] + 1, 10, 9]} for c in d["cells"]]
    d["roads"] = [[f"{r}{c}", f"{r}{c + 1}"] for r in range(3) for c in range(2)] + [[f"{r}{c}", f"{r + 1}{c}"] for r in range(2) for c in range(3)]


def ask_mixed_units(d):
    d["kinds"] = [{"id": "관문", "building": "Protoss Pylon", "name": "수정탑", "hp": 2500, "unit": "Protoss Zealot", "n": 1, "every": 6}, {"id": "기계", "building": "Warp Gate", "name": "기계실", "hp": 2500, "unit": "Protoss Dragoon", "n": 1, "every": 8}]
    d["units"] = {"Protoss Zealot": {"name": "질럿", "hp": 160, "damage": 8}, "Protoss Dragoon": {"name": "드라군", "hp": 180, "damage": 20}}
    d["claim"]["kind"] = "관문"
    for i in (1, 3, 5, 7):
        d["cells"][i]["kind"] = "기계"
    for s in d["seats"]:
        s["troops"] = {"unit": "Protoss Zealot", "n": 5}


def ask_one_on_one(d):
    d["seats"] = [d["seats"][0], d["seats"][3]]
    d["teams"] = {"가": {"name": "나"}, "라": {"name": "컴퓨터"}}


def ask_two_friends(d):
    teams(d)
    d["comeback"]["reborn"] = {"every": 20, "unit": "Zerg Hydralisk", "n": 4}


def ask_random_buildings(d):
    workers(d)
    d["claim"]["carriers"][0]["gives"] = {"굴": 70, "큰굴": 30}


def ask_no_special_land(d):
    for c in d["cells"]:
        c.pop("perk", None)
    d["win"] = {"lands": {"count": 9, "hold": 5}}


def ask_hatcheries(d):
    d["kinds"] = [{"id": "해처리", "building": "Zerg Hatchery", "name": "해처리", "hp": 3000, "unit": "Zerg Zergling", "n": 2, "every": 7, "next": "레어", "after": 60},
                  {"id": "레어", "building": "Zerg Lair", "name": "레어", "hp": 4000, "unit": "Zerg Zergling", "n": 3, "every": 7, "next": "하이브", "after": 90},
                  {"id": "하이브", "building": "Zerg Hive", "name": "하이브", "hp": 5000, "unit": "Zerg Zergling", "n": 4, "every": 7}]
    d["units"] = {"Zerg Zergling": {"name": "저글링", "hp": 45, "damage": 6}}
    d["claim"]["kind"] = "해처리"
    for s in d["seats"]:
        s["troops"] = {"unit": "Zerg Zergling", "n": 8}


def ask_help_the_weak(d):
    d["comeback"] = {"aid": {"every": 5, "ore": 60}, "under": {"lands": 2, "every": 10, "ore": 30}, "upkeep": {"lands": 6, "every": 10, "ore": 40}, "mend": {"every": 6, "n": 4}}


def ask_neutral_monsters(d):
    wild(d)
    d["win"] = {"crown": {"cells": ["11"], "seconds": 60, "how": "이어서"}}


def ask_computers_fight_each_other(d):
    d["empty"] = "컴퓨터"


def ask_computers_together(d):
    for s in d["seats"]:
        if s["who"] == "컴퓨터":
            s["team"] = "다"
    d["teams"].pop("라")
    d["empty"] = "컴퓨터"


def ask_leave_empty(d):
    d["empty"] = d["left"] = "빈 땅"


def ask_sides(d):
    """편마다 컴퓨터가 하나씩 끼는 편싸움."""
    d["empty"] = d["left"] = "컴퓨터"
    for s, t in zip(d["seats"], "가다가다"):
        s["team"] = t
        if s["who"] == "컴퓨터":
            s["home"] = []
    d["teams"] = {t: {"name": t} for t in "가다"}


def ask_only_people(d):
    d["empty"] = "빈 땅"
    d["seats"] = [s for s in d["seats"] if s["seat"] != 7]
    d["seats"][-1]["home"] = []
    d["teams"].pop("다")
    d["players"] = 2


def ask_against_computers_together(d):
    teams(d)
    d["rivals"]["기본"]["by_people"] = {"army": [70, 100]}


def ask_late_first_attack(d):
    d["rivals"]["기본"]["wait"] = 120


REQUESTS = {"10분짜리로": ask_ten_minutes, "우주 기지로": ask_space, "아주 어렵게": ask_very_hard, "뮤탈로 해 줘": ask_mutal, "질럿이랑 드라군 섞어서": ask_mixed_units, "컴퓨터랑 1대1": ask_one_on_one,
            "컴퓨터끼리도 싸우게": ask_computers_fight_each_other, "컴퓨터끼리 한편으로": ask_computers_together, "빈자리는 비워 둬": ask_leave_empty, "편을 나눠서": ask_sides,
            "컴퓨터 없이 사람끼리만": ask_only_people, "다 같이 컴퓨터랑 싸우게": ask_against_computers_together, "첫 공격 좀 늦춰 줘": ask_late_first_attack,
            "친구랑 한편으로": ask_two_friends, "땅 사면 랜덤 건물": ask_random_buildings, "특별한 땅 없이 전부 차지하면 끝": ask_no_special_land, "해처리 키우는 식으로": ask_hatcheries,
            "지는 사람도 뒤집을 수 있게": ask_help_the_weak, "가운데에 괴물이 지키게": ask_neutral_monsters}


def cast_reavers(d):
    """병력은 탄을 쏘는 유닛과 마법 유닛, 일꾼은 배틀크루저, 고르는 유닛은 울트라리스크."""
    workers(d)
    troop(d, "Protoss Reaver", 60)
    d["kinds"][1]["unit"] = "Protoss Carrier"
    d["units"].update({"Protoss Carrier": {"name": "모함", "hp": 300, "shields": 100, "armor": 2, "damage": 9, "bonus": 1}, "Protoss Dragoon": {"name": "드라군", "hp": 120, "damage": 20}})
    d["kinds"].append({"id": "셋째굴", "building": "Zerg Hydralisk Den", "name": "셋째굴", "hp": 3000, "unit": "Protoss Dragoon", "n": 1, "every": 6})
    d["kinds"][1]["next"] = "셋째굴"
    d["claim"]["carriers"][0]["unit"] = "Terran Battlecruiser"
    d["picker"] = {"unit": "Zerg Ultralisk"}
    d["techs"] = ["사이오닉 스톰"]
    return d


def cast_hidden(d):
    """늘 숨는 병력. 나르는 유닛이 탐지한다. 컴퓨터는 뒤에 영웅을 낸다."""
    courier(d)
    troop(d, "Protoss Dark Templar", 20)
    d["claim"]["courier"]["unit"] = "Terran Science Vessel"
    d["kinds"].append({"id": "대공굴", "building": "Zerg Spawning Pool", "name": "대공굴", "hp": 3000, "unit": "Alexei Stukov (Ghost)", "n": 1, "every": 6})
    d["cells"][1]["kind"] = "대공굴"
    d["units"].update({"Alexei Stukov (Ghost)": {"name": "저격수", "hp": 150, "damage": 30}, "Norad II (Battlecruiser)": {"name": "기함", "hp": 600, "armor": 3, "damage": 40}})
    d["rivals"]["기본"]["later"] = [{"after": 3, "unit": "Norad II (Battlecruiser)"}]
    return d


def cast_support(d):
    """싸우는 유닛에 무기 없는 지원 유닛을 섞고, 표에 없던 건물을 세운다."""
    troop(d, "Infested Duran", 14, bonus=1)
    d["kinds"][0]["building"] = "Terran Bunker"
    d["kinds"].append({"id": "진료소", "building": "Terran Academy", "name": "진료소", "hp": 2500, "unit": "Terran Medic", "n": 1, "every": 9})
    d["cells"][1]["kind"] = d["cells"][3]["kind"] = "진료소"
    d["units"]["Terran Medic"] = {"name": "위생병", "hp": 80, "damage": 0}
    d["size"], d["panel"], d["picker"] = [64, 96], {"rect": [2, 50, 14, 15], "floor": "Dirt", "pad": "Dirt"}, {"unit": "Protoss Probe"}
    return d


CASTS = {"리버와 캐리어": cast_reavers, "숨는 병력": cast_hidden, "지원 유닛과 벙커": cast_support}


class Casts(unittest.TestCase):
    """유닛 이름으로 막지 않는다. 바꾸면 트리거, 배치, 변수가 함께 따라온다."""

    def test_any_unit_makes_a_design(self):
        for name, change in CASTS.items():
            with self.subTest(name):
                d = change(small())
                self.assertEqual(shape_problems(d) or tidy(d), [])
                D = Design(d)
                S = rules.Script(D)
                text = S.build()
                used = {*D.troops(), *D.movers(), D.picker, *(k["building"] for k in D.kinds.values())} | {facts.AMMO[u] for u in D.troops() if u in facts.AMMO}
                self.assertFalse(used & set(S.var.values()), "나오는 유닛의 죽음 수를 변수로 쓰면 어긋난다")
                self.assertFalse(D.picker != "Terran Civilian" and "Terran Civilian" in text)
                rows = [play.game(play.Arena(D, STATS), [1], seed, minutes=20) for seed in (1, 2)]
                self.assertTrue(any(sum(c.values()) > sum(r["curve"][0].values()) for r in rows for c in r["curve"]), "땅이 늘지 않는다")

    def test_the_map_takes_care_of_ammo_and_eyes(self):
        text = rules.Script(Design(cast_reavers(small()))).build()
        for u in ("Protoss Reaver", "Protoss Carrier"):
            self.assertIn(f'Modify Unit Hanger Count("Current Player", "{u}", {rules.LOAD}, 0, "판")', text)
        text = rules.Script(Design(cast_hidden(small()))).build()
        self.assertIn('Run AI Script("+Vi0")', text)
        self.assertNotIn("Run AI Script", rules.Script(Design(small())).build())
        self.assertNotIn("Hanger", rules.Script(Design(small())).build())

    def test_notices_say_what_to_look_at(self):
        for change, words in ((cast_reavers, ("탄은 레시피가", "쓸 유닛이 없습니다")), (cast_hidden, ("숨어 있습니다",)), (cast_support, ("무기가 없어",))):
            text = "\n".join(design.notices(Design(change(small()))))
            for w in words:
                self.assertIn(w, text)
        self.assertEqual(design.unit_notices(Design(small())), [])

    def test_shared_weapons_need_one_value(self):
        """같은 무기를 쓰는 두 유닛은 피해를 다르게 못 한다. 게임은 무기마다 값을 하나만 갖는다."""
        gun, pair = {}, None
        for u in facts.table():
            g = facts.gun(u) if not facts.limits(u) and not facts.building(u) and facts.pace(u) else None
            if g and g["weapon"] in gun:
                pair = gun[g["weapon"]], u
                break
            if g:
                gun[g["weapon"]] = u
        self.assertIsNotNone(pair)
        d = troop(small(), pair[0], 10)
        d["kinds"].append({"id": "둘", "building": "Zerg Spawning Pool", "name": "둘", "hp": 900, "unit": pair[1], "n": 1, "every": 6})
        for hit, bad in ((10, False), (30, True)):
            d["units"][pair[1]] = {"name": "둘째", "hp": 90, "damage": hit}
            self.assertEqual(any("같은 무기" in m for _k, _w, m in tidy(d)), bad, pair)

    def test_siege_mode_is_not_counted_as_a_variable(self):
        """시즈 모드를 연 맵에서 시즈 탱크가 죽어도 사람의 변수가 안 바뀐다."""
        d = courier(troop(small(), "Terran Siege Tank (Tank Mode)", 30))
        d["claim"]["courier"]["unit"] = "Terran SCV"
        d["techs"] = ["시즈 모드"]
        S = rules.Script(Design(d))
        S.build()
        self.assertTrue(all(k.startswith("clock") for k, v in S.var.items() if v == rules.SIEGED))


class Requests(unittest.TestCase):
    def test_each_is_only_a_design_change(self):
        for words, change in REQUESTS.items():
            with self.subTest(words):
                d = small()
                change(d)
                self.assertEqual(shape_problems(d), [])
                self.assertEqual(tidy(d), [])
                A = play.Arena(Design(d), STATS)
                rows = [play.game(A, [1, 2] if A.D.no_computer() else [1], seed, minutes=30) for seed in (1, 2, 3)]
                self.assertTrue(all(r["over"] for r in rows), "끝나지 않는다")
                self.assertTrue(any(sum(c.values()) > sum(r["curve"][0].values()) for r in rows for c in r["curve"]), "땅이 늘지 않는다")


@unittest.skipUnless(os.environ.get("SC_INSTALL"), "SC_INSTALL 이 있어야 한다")
class Maps(unittest.TestCase):
    def made(self, d, tmp, *more):
        path, out = os.path.join(tmp, "d.json"), os.path.join(tmp, "o.scx")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({**d, "bend": {"닮음": "시험"}}, f, ensure_ascii=False)
        r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), "--design", path, out, *more], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return r, out

    def checked(self, d):
        with tempfile.TemporaryDirectory() as tmp:
            r, out = self.made(d, tmp, "--keep-refused")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            for tool in ("check_map.py", "check_buttons.py"):
                c = subprocess.run([sys.executable, os.path.join(SCRIPTS, tool), out], capture_output=True, text=True, stdin=subprocess.DEVNULL)
                self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
            return r.stdout

    def test_examples(self):
        for name, d in EXAMPLES.items():
            with self.subTest(name):
                self.checked(d)

    def test_requests_become_maps(self):
        for words in ("우주 기지로", "뮤탈로 해 줘", "땅 사면 랜덤 건물", "해처리 키우는 식으로", "가운데에 괴물이 지키게", "편을 나눠서", "컴퓨터 없이 사람끼리만"):
            with self.subTest(words):
                d = small()
                REQUESTS[words](d)
                self.checked(d)

    def cast(self, name):
        """저장한 맵을 다시 열어 그 유닛이 나오고, 이름과 능력치가 적힌 대로인지 본다."""
        d = CASTS[name](small())
        D = Design(d)
        with tempfile.TemporaryDirectory() as tmp:
            r, out = self.made(d, tmp, "--keep-refused")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            for tool in ("check_map.py", "check_buttons.py"):
                c = subprocess.run([sys.executable, os.path.join(SCRIPTS, tool), out], capture_output=True, text=True, stdin=subprocess.DEVNULL)
                self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
            cli = scmap.Cli(out)
            text, placed = cli.trigger_text(), cli.run("unit", "list", out)
            for k in D.kinds.values():
                self.assertRegex(text, rf'Create Unit\("Current Player", "{re.escape(k["unit"])}"')
                self.assertRegex(text, rf'Create Unit\("Current Player", "{re.escape(k["building"])}"')
            for u in D.movers():
                self.assertRegex(text, rf'Create Unit\("Current Player", "{re.escape(u)}"')
            if D.goods or "panel" in d:
                self.assertIn(D.picker, placed)
                self.assertNotIn("Terran Civilian", placed)
            for u, s in D.units.items():
                row = cli.run("unitdef", "get", out, u)
                self.assertIn(s["name"], row)
                self.assertRegex(row, rf'체력 +: {s["hp"]} ')
            for u in D.troops():
                if u in facts.AMMO:
                    self.assertRegex(cli.run("unitdef", "get", out, facts.AMMO[u]), "기본값 +: 아니오")
                    self.assertIn(f'Hanger Count("Current Player", "{u}"', text.replace("Hangar", "Hanger"))
            chk = os.path.join(tmp, "o.chk")
            cli.run("chk", out, chk)
            raw, pos = pathlib.Path(chk).read_bytes(), 0
            while raw[pos:pos + 4] != b"UNIx":
                pos += 8 + struct.unpack_from("<i", raw, pos + 4)[0]
            for u, s in D.units.items():                  # 무기의 피해. 포탑과 탄의 무기까지
                for g in filter(None, (facts.gun(u), facts.gun(u, "air"))):
                    self.assertEqual(struct.unpack_from("<H", raw, pos + 8 + 3648 + 2 * g["weapon"])[0], s["damage"], u)
            for u in D.movers():
                for g in filter(None, (facts.gun(u), facts.gun(u, "air"))):
                    self.assertEqual(struct.unpack_from("<H", raw, pos + 8 + 3648 + 2 * g["weapon"])[0], 0, u)

    def test_cast_of_reavers(self):
        self.cast("리버와 캐리어")

    def test_cast_of_hidden(self):
        self.cast("숨는 병력")

    def test_cast_of_support(self):
        self.cast("지원 유닛과 벙커")

    def test_broken_ground_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = small()
            d["ground"]["patches"] = [{"rect": [2, 13, 42, 3], "terrain": "Water"}]
            r, _out = self.made(d, tmp, "--check")
            self.assertIn("걸어갈 수 없습니다", r.stderr)
            d = small()
            d["ground"]["cell"] = "Temple"
            r, _out = self.made(d, tmp, "--check")
            self.assertIn("지을 수 없는 바닥", r.stderr)
            d = small()
            d["ground"]["patches"] = [{"rect": [11, 6, 2, 3], "terrain": "Water"}]
            r, _out = self.made(d, tmp, "--check")
            self.assertIn("몸이 벽에 닿습니다", r.stderr)
            # 건물 자리에 적은 웅덩이는 말없이 덮지 않는다. 성큰 자리든, 크립을 깔 해처리 자리만 걸치든 거절한다
            for rect in ([8, 7, 2, 2], [10, 6, 2, 3]):
                d = small()
                d["ground"]["patches"] = [{"rect": [30, 30, 2, 2], "terrain": "Jungle"}, {"rect": rect, "terrain": "Water"}]
                r, _out = self.made(d, tmp, "--check")
                self.assertIn("ground.patches[1]", r.stderr)
                self.assertIn("cells.00", r.stderr)
            d = small()                                   # 지을 수 있는 지형이면 건물 자리에 걸쳐도 된다
            d["ground"]["patches"] = [{"rect": [6, 5, 6, 5], "terrain": "Jungle"}]
            r, _out = self.made(d, tmp, "--check")
            self.assertNotIn("지을 수 없는 바닥", r.stderr)
            r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), os.path.join(tmp, "x.scx")], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            self.assertIn("설계 파일이 없습니다", r.stderr)


if __name__ == "__main__":
    unittest.main()
