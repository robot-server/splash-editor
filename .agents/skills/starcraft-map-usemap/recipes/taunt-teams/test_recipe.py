#!/usr/bin/env python3
"""약올리기 레시피 검사. 배운 맵 없이 돈다. SPLASH_CLI 와 SC_INSTALL 이 있어야 한다.

    python3 test_recipe.py            # 전부
    python3 test_recipe.py Rules      # 트리거가 규칙대로 도는지 (몇 초)
    python3 test_recipe.py Refuse     # 망친 설계를 거절하는지
    python3 test_recipe.py Maps       # 맵을 만들어 본다. 느리다. 위의 둘과 동시에 돌려도 된다"""
import contextlib
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import play  # noqa: E402
import recipe  # noqa: E402
import rules  # noqa: E402
from design import CYCLE, Design, Refused, copy_problems, cycles, plan_problems, read, ticks  # noqa: E402

EX = os.path.join(HERE, "examples")
DESIGNS = [os.path.join(EX, n) for n in sorted(os.listdir(EX)) if n.endswith(".json")]
STATS = play.load_stats()
FIRST = Design(read(os.path.join(EX, "ice-lake.json")))      # 다섯 대 둘, 벙커. 규칙은 이 설계를 바꿔 가며 본다
BASE, CIV, HERO, PICKER, HUT = os.path.join(EX, "ice-lake.json"), FIRST.civilian, FIRST.hero, FIRST.picker, FIRST.shelter["unit"]
# 예시가 안 쓰는 규칙의 글. 시험에서 켤 때 쓴다
WORDS = {"warp": "@술래가 돌아갔습니다", "freeze": "@술래가 멈췄습니다", "steal": "@{색} 훔쳤습니다", "back": "@{초}초 뒤에 다시", "bonus": "@{돈}원", "win_goal": "@목표를 이뤘습니다", "lose_goal": "@목표를 뺏겼습니다", "siege": "@반쯤 부서졌습니다"}


def add(side, **good):
    """물건 하나를 더 파는 change."""
    def change(d):
        d["text"]["messages"].update(WORDS)
        d["goods"][side].append({"id": "new", "price": 100, "name": "새 물건", "say": "@샀습니다", "show": "Data Disc", **good})
    return change


class Table(unittest.TestCase):
    """설계의 네모를 땅으로 보고 트리거를 손으로 한 바퀴씩 돌린다."""

    def start(self, here, path=BASE, change=None):
        data = read(path)
        if change:
            change(data)
        self.D = Design(data)
        self.A = play.Arena(self.D, STATS)
        self.W = self.A.world(here, random.Random(3), [])
        self.W.fight = lambda frames: None              # 싸움과 걷기는 멈추고 규칙만 본다
        self.var = lambda name, p=8: self.W.deaths[p, rules.names(self.D)[0][name]]
        return self.W

    def run_for(self, n):
        for _ in range(n):
            self.W.advance()

    def until(self, clock):
        while self.W.timer is None or self.W.timer_left > clock:
            self.W.advance()

    def to(self, u, name):
        l, t, r, b = self.A.places[name]
        u.x, u.y = (l + r) / 2, (t + b) / 2

    def heard(self, word):
        """그 말이 든 글을 본 사람들."""
        return {p for _t, p, text in self.W.log if word in text}

    def kill(self, p, kind):
        for u in list(self.W.mine(p, kind)):
            self.W.drop(u)

    def buy(self, p, side, kind, target=None):
        i = next(i for i, g in enumerate(self.D.goods[side]) if g["kind"] == kind and (target is None or g.get("target") == target))
        self.W.ore[p] = max(self.W.ore[p], 9999)
        self.to(self.W.mine(p, PICKER)[0], f"{side} {i}")
        self.W.advance()
        return self.D.goods[side][i]


class Rules(Table):
    def test_empty_seats(self):
        W = self.start([2, 6])
        self.run_for(3)
        self.assertEqual({u.own for u in W.units if u.own <= 8}, {2, 6})
        self.assertEqual(self.var("mode"), rules.BOTH)

    def test_computer_becomes_tagger(self):
        for n in (1, 3, 4, 5):
            W = self.start(list(range(1, n + 1)))
            self.run_for(2)
            self.assertEqual(self.var("mode"), rules.PC_TAGS)
            self.assertFalse([u for u in W.units if u.own == 8])
            self.until(self.D.release - 6)
            want = 1 if n < 4 else 2                                          # 예시의 규칙: 시민 셋에 술래 하나꼴
            self.assertEqual(len([u for u in W.units if u.own == 8]), want)
            self.assertEqual(self.var("phase"), rules.PLAY)                   # 술래가 생기기 전에 끝나 버리지 않는다
            self.until(ticks(self.D.d["computer"]["waves"][-1]["at"]) - 3)
            herd = sum(w["count"] for w in self.D.d["computer"]["waves"])
            self.assertEqual(len([u for u in W.units if u.own == 8]), want + herd)      # 졸개는 몇 명이든 같다

    def test_computer_keeps_thinking(self):
        W = self.start([1])
        self.until(self.D.release - 6)
        seen = set()
        for i in range(60):
            W.mine(1, CIV)[0].x += 40 if i < 30 else -40
            W.advance()
            seen |= {u.goal for u in W.units if u.own == 8}
        self.assertGreater(len(seen), 3)

    def test_computer_becomes_citizens(self):
        for tags in ([6], [6, 7]):
            W = self.start(tags)
            self.run_for(3)
            self.assertEqual(len(W.mine(8, CIV)), self.D.d["computer"]["lives"])
            self.assertTrue(all(any(W.inbox(c, f"pad {i}") for i, p in enumerate(self.D.pads) if p["side"] == "citizen") for c in W.mine(8, CIV)))
            hero, civ = W.mine(6, HERO)[0], W.mine(8, CIV)[0]
            hero.x, hero.y = civ.x, civ.y
            W.advance()
            self.assertIsNotNone(civ.goal)                                    # 술래가 오면 달아난다
            for c in list(W.mine(8, CIV)):
                W.drop(c)
            W.advance()
            self.run_for(8)
            self.assertFalse(W.mine(8, CIV))                             # 다 잡으면 다시 나오지 않는다
            self.assertEqual({W.result.get(p) for p in tags}, {"Victory"})

    def test_income(self):
        W = self.start([1, 6])
        self.run_for(2)
        i, pad = next((i, p) for i, p in enumerate(self.D.pads) if p["side"] == "citizen" and p["grade"] == 1)
        civs, base, pay = W.mine(1, CIV), self.D.rules["base"]["citizen"], self.D.pad_pay(pad)
        for c in civs:
            self.to(c, f"pad {i}")
        was = W.ore[1]
        W.advance()
        self.assertEqual(W.ore[1] - was, base + pay)                          # 둘이 서도 한 번만 들어온다
        b = W.mine(1, HUT)[0]
        self.to(b, f"pad {i}")
        for c in civs:
            c.inside = b
            b.load.append(c)
        was = W.ore[1]
        W.advance()
        self.assertEqual(W.ore[1] - was, base + pay)                          # 벙커 안에서도 들어온다

    def test_bunker_mends(self):
        W = self.start([1, 2, 6])
        self.run_for(3)
        mine, other = W.mine(1, HUT)[0], W.mine(2, HUT)[0]
        for c in list(W.mine(2, CIV))[:1]:
            W.drop(c)
        for b in (mine, other):
            b.hp = 5
        self.run_for(int(self.D.shelter["heals"] / CYCLE) + 2)
        self.assertEqual((mine.hp, other.hp), (mine.max, other.max))          # 시민이 하나라도 살아 있으면 다 낫는다

    def test_shop(self):
        W = self.start([1, 6])
        self.run_for(2)
        W.ore[1] = 0
        i, gun = next((i, g) for i, g in enumerate(self.D.goods["citizen"]) if g["kind"] == "unit")
        self.to(W.mine(1, PICKER)[0], f"citizen {i}")
        W.advance()
        self.assertEqual(len(W.mine(1, gun["unit"])), 0)
        self.assertTrue(W.inbox(W.mine(1, PICKER)[0], "citizen wait"))        # 못 사도 고르는 유닛은 돌아온다
        W.ore[1] = 1000
        g = self.buy(1, "citizen", "unit")
        self.assertEqual(len(W.mine(1, g["unit"])), g.get("count", 1))
        self.assertLessEqual(W.ore[1], 9999 - g["price"] + 20)
        life = next(g for g in self.D.goods["citizen"] if g["kind"] == "life")
        for _ in range(8):
            W.ore[1] = 9999
            self.buy(1, "citizen", "life")
        self.assertEqual(len(W.mine(1, CIV)), life["limit"])

    def test_lock_guard_jam(self):
        W = self.start([1, 6])
        self.run_for(2)
        lock = next(g for g in self.D.goods["tagger"] if g["kind"] == "lock")
        W.ore[6] = W.ore[1] = 9999
        self.buy(6, "tagger", "lock")
        i, what = next((i, g) for i, g in enumerate(self.D.goods["citizen"]) if g["id"] == lock["target"])
        unit = self.D.good_unit("citizen", what)
        for wait, n in ((0, 0), (int(lock["seconds"] / CYCLE) + 2, 1)):       # 막혔다가 시간이 지나면 풀린다
            self.run_for(wait)
            was = len(W.mine(1, unit))
            W.ore[1] = 9999
            self.to(W.mine(1, PICKER)[0], f"citizen {i}")
            W.advance()
            self.assertEqual(len(W.mine(1, unit)) - was, n)
        W.ore[1] = W.ore[6] = 9999
        self.buy(1, "citizen", "guard")
        self.buy(6, "tagger", "lock")
        self.assertEqual(self.var("lock0"), 0)                     # 튕겨 냈다. 돈은 나갔다
        self.assertLess(W.ore[6], 9999 - lock["price"] + 20)
        W.ore[1] = W.ore[6] = 9999
        self.buy(1, "citizen", "jam")
        kid = next(g for g in self.D.goods["tagger"] if g["kind"] == "unit")
        self.buy(6, "tagger", "unit")
        self.assertEqual(len(W.mine(6, kid["unit"])), 0)

    def test_trap(self):
        W = self.start([1, 6])
        self.run_for(2)
        hero = W.mine(6, HERO)[0]
        self.to(hero, "nook 0")
        W.ore[6] = 500
        W.advance()
        self.assertEqual(hero.hp, hero.max)                                   # 벙커가 없으면 아무 일 없다
        self.to(W.mine(1, HUT)[0], "mouth 0")
        W.advance()
        self.assertAlmostEqual(hero.hp, hero.max * self.D.rules["trap_left"] / 100)
        self.assertLess(W.ore[6], 30)
        hero.hp = hero.max
        self.run_for(3)
        self.assertEqual(hero.hp, hero.max)                                   # 술래마다 한 번뿐이다

    def test_out_and_leave(self):
        W = self.start([1, 2, 6])
        self.run_for(2)
        for c in list(W.mine(1, CIV)):
            W.drop(c)
        W.advance()
        self.assertEqual(self.var("seat1"), rules.GONE)
        self.assertFalse(W.mine(1, PICKER))
        self.assertEqual(self.var("phase"), rules.PLAY)               # 한 사람이 남아서 계속한다
        self.run_for(3)
        self.assertEqual({p for _t, p, text in W.log if self.D.d["text"]["colors"][0] in text}, {1, 2, 6})
        W.leave(2)
        self.run_for(3)
        self.assertEqual(self.var("phase"), rules.CATCH)

    def test_any_seat_alone(self):
        """혼자서는 어느 자리에 앉아도 시작하고, 이기고 질 수 있다."""
        hero = HERO
        for p in range(1, 8):
            unit = CIV if p <= 5 else hero
            for good in (True, False):
                W = self.start([p])
                self.until(self.D.release - 8)
                self.assertEqual(self.var("phase"), rules.PLAY)
                for u in [u for u in W.units if (u.own == 8 if good else u.own == p and u.kind == unit)]:
                    W.drop(u)
                self.run_for(8)
                self.assertEqual(W.result.get(p), "Victory" if good else "Defeat", (p, good))

    def test_someone_leaves(self):
        """나간 사람 때문에 남은 사람이 지거나 멈추지 않고, 나갔다고 모두에게 알린다."""
        for here, gone, phase in (([1, 3, 6, 7], 1, rules.PLAY), ([2, 4, 5, 7], 4, rules.PLAY), ([2, 3, 6, 7], 6, rules.PLAY), ([3, 6], 6, rules.KILL), ([3, 7], 3, rules.CATCH), ([2, 3], 2, rules.PLAY)):
            W = self.start(here)
            self.until(self.D.release - 8)
            W.leave(gone)
            self.run_for(8)
            self.assertEqual(self.var("phase"), phase, (here, gone))
            color = self.D.d["text"]["colors"][gone - 1]
            self.assertEqual({p for _t, p, text in W.log if color in text}, {p for p in here if p != gone}, (here, gone))
            if phase == rules.PLAY:                  # 남은 사람은 그대로 벌고, 끝까지 간다
                p = next(p for p in here if p != gone)
                was = W.ore[p]
                self.run_for(3)
                self.assertGreater(W.ore[p], was)
                self.until(0)
                self.run_for(8)
                self.assertTrue(all(W.result.get(p) for p in here if p != gone))
            else:
                self.assertEqual({W.result.get(p) for p in here if p != gone}, {"Victory"})

    def test_writes_only_to_living_seats(self):
        """죽음 수를 적는 칸은 트리거를 도는 본인과 컴퓨터(P8)뿐이다. 빈자리와 나간 사람 칸에는 게임이 안 적는다."""
        for path in DESIGNS:
            for _who, _conds, acts, _keep in play.parse(rules.Script(Design(read(path))).build()):
                for name, a in acts:
                    if name in ("Set Deaths", "Create Unit"):
                        self.assertIn(a[0], ("Current Player", rules.PC))
                    if name in ("Kill Unit", "Remove Unit"):
                        self.assertNotEqual(a[0], rules.NEUTRAL)

    def test_crumble(self):
        W = self.start([1, 6])
        self.until(self.D.crumble - 3)
        self.assertFalse(W.mine(1, HUT))
        W.make(HUT, 1, 500, 500)
        self.run_for(2)
        self.assertFalse(W.mine(1, HUT))
        self.assertTrue(W.mine(1, CIV))

    def test_endings(self):
        for p, kind, good in ((6, HERO, 1), (1, CIV, 6), (None, None, 1)):
            W = self.start([1, 6])
            self.until(self.D.release - 8 if p else 0)
            self.kill(p, kind)
            self.run_for(8)
            self.assertEqual(W.result, {good: "Victory", 7 - good: "Defeat"})

    def test_same_for_everyone(self):
        """몇 명이 하든 시작 돈, 버는 돈, 체력이 같다. 인원 보정은 적었을 때만 켜진다."""
        got = set()
        for here in ([1], [1, 2, 3, 4, 5], [1, 6], [2, 6, 7], [6], [6, 7]):
            W = self.start(here)
            self.run_for(5)
            got |= {("시민" if p <= 5 else "술래", W.ore[p], next(u.hp for u in W.units if u.own == p and u.kind in (CIV, HERO))) for p in here if p != 7}      # 6번은 이 예시에서 돈줄 위에 선다
        self.assertEqual(len(got), 2, got)
        extra = {"citizens": 1, "taggers": 2, "citizen": 300, "citizen_pay": 5, "citizen_goods": [next(g["id"] for g in FIRST.goods["citizen"] if g["kind"] == "unit")]}
        for here, more in (([1, 6, 7], 300), ([1, 2, 6], 0)):
            W = self.start(here, change=lambda d: (d.update(handicap=[extra]), d["text"]["messages"].update(WORDS)))
            self.run_for(2)
            self.assertEqual(W.ore[1] >= 300, bool(more))
            self.assertEqual(len([u for u in W.units if u.own == 1 and u.dmg]) > 0, bool(more))

    def test_freeze_warp_recall_shield(self):
        W = self.start([1, 6], change=add("citizen", kind="freeze", seconds=10))
        self.until(self.D.release - 5)
        hero = W.mine(6, HERO)[0]
        self.to(hero, "pad 0")
        self.buy(1, "citizen", "freeze")
        spot = hero.x, hero.y
        for wait, held in ((2, True), (cycles(10) + 2, False)):
            self.run_for(wait)
            hero.x += 300
            W.advance()
            self.assertEqual(abs(hero.x - spot[0]) < 40, held)
        W = self.start([1, 6], change=add("citizen", kind="warp"))
        self.until(self.D.release - 5)
        hero = W.mine(6, HERO)[0]
        self.to(hero, "pad 0")
        self.buy(1, "citizen", "warp")
        self.assertTrue(W.inbox(hero, "den"))
        W = self.start([1, 6], change=add("citizen", kind="recall"))
        self.run_for(2)
        self.to(W.mine(1, CIV)[0], "pad 1")
        self.buy(1, "citizen", "recall")
        self.assertTrue(all(W.inbox(c, "gate") for c in W.mine(1, CIV)))
        W = self.start([1, 6], change=add("citizen", kind="shield", seconds=8))
        self.run_for(2)
        self.buy(1, "citizen", "shield")
        self.run_for(1)
        self.assertTrue(W.mine(1, CIV)[0].safe)
        self.run_for(cycles(8) + 2)
        self.assertFalse(W.mine(1, CIV)[0].safe)

    def test_steal_gamble_open_custom_spy(self):
        W = self.start([1, 2, 6], change=add("tagger", kind="steal", money=70))
        self.run_for(2)
        W.ore[1] = W.ore[2] = 200
        self.buy(6, "tagger", "steal")
        self.run_for(1)
        self.assertTrue(130 <= W.ore[1] <= 150 and 130 <= W.ore[2] <= 150, W.ore)
        self.assertEqual(self.heard("훔쳤습니다"), {1, 2, 6})
        W = self.start([1, 6], change=add("citizen", kind="gamble", win=5000, odds=2, miss="@꽝"))
        self.run_for(2)
        for _ in range(30):
            W.ore[1] = 0
            self.buy(1, "citizen", "gamble")
            self.run_for(1)
        won = len([1 for _t, _p, text in W.log if "@샀습니다" in text])
        self.assertTrue(4 < won < 26 and won + len([1 for _t, _p, text in W.log if "@꽝" in text]) == 30, won)
        W = self.start([1, 6], change=add("citizen", kind="open", line=0))
        self.run_for(2)
        was = len(W.bar_units)
        self.buy(1, "citizen", "open")
        self.assertLess(sum(u.hp > 0 for u in W.bar_units.values()), was)
        W = self.start([1, 6], change=add("tagger", kind="custom", acts=['Set Resources("Current Player", Add, 777, ore)', 'Set Deaths("Player 8", "{var:jam}", Set To, {cycles:10})']))
        self.run_for(2)
        self.buy(6, "tagger", "custom")
        self.assertTrue(W.ore[6] > 10600 and self.var("jam") > 5)
        W = self.start([1, 6], change=add("tagger", kind="spy", seconds=10))
        self.run_for(2)
        self.buy(6, "tagger", "spy")
        self.assertIn(1, W.eyes[6])
        self.run_for(cycles(10) + 2)
        self.assertNotIn(1, W.eyes[6])

    def test_events(self):
        kid = next(g for g in FIRST.goods["tagger"] if g["kind"] == "unit")
        late = lambda **e: lambda d: d["events"].append({"at": "10:00", "say": "@일이 났습니다", **e})
        for here, want in (([1, 6], 6), ([1], 8)):   # 컴퓨터가 술래여도 온다
            W = self.start(here, change=lambda d: (late(kind="horde", good=kid["id"], count=9)(d), d["computer"].update(waves=[])))
            self.until(603)
            was = len(W.mine(want, kid["unit"]))
            self.run_for(6)
            self.assertEqual(len(W.mine(want, kid["unit"])) - was, 9)
            self.assertEqual(self.heard("일이 났습니다"), set(here))
        W = self.start([1, 2, 6], change=late(kind="gift", side="citizen", good="life", count=1))
        self.until(603)
        was = len(W.mine(1, CIV))
        self.run_for(6)
        self.assertEqual(len(W.mine(1, CIV)), was + 1)
        W = self.start([1, 6], change=late(kind="cash", side="both", money=500))
        self.until(603)
        was = W.ore[1], W.ore[6]
        self.run_for(6)
        self.assertTrue(500 < W.ore[1] - was[0] < 560 and 500 < W.ore[6] - was[1] < 560)
        W = self.start([1, 6], change=late(kind="double", seconds=20))
        i = next(i for i, p in enumerate(self.D.pads) if p["side"] == "citizen")
        base, pay = self.D.rules["base"]["citizen"], self.D.pad_pay(self.D.pads[i])
        self.until(590)
        self.to(W.mine(1, CIV)[0], f"pad {i}")
        self.to(W.mine(1, CIV)[-1], f"pad {i}")
        was = W.ore[1]
        W.advance()
        self.assertEqual(W.ore[1] - was, base + 2 * pay)
        W = self.start([1, 6], change=late(kind="reveal"))
        self.until(590)
        self.assertTrue(1 in W.eyes[6] and 6 in W.eyes[1])

    def test_goals(self):
        def money(side):
            return lambda d: (d["rules"].update(goals=[{"kind": "money", "side": side, "amount": 3000}]), d["text"]["messages"].update(WORDS))
        for side, p in (("citizen", 1), ("tagger", 6)):
            W = self.start([1, 6], change=money(side))
            self.until(self.D.release - 8)
            W.ore[p] = 3000
            self.run_for(8)
            self.assertEqual(W.result, {p: "Victory", 7 - p: "Defeat"})
        guard = {"kind": "guard", "unit": "Protoss Temple", "at": FIRST.d["gate"], "name": "@지킬 것", "hp": 900, "armor": 0, "holds": 20}
        with_guard = lambda d: (d["rules"].update(goals=[guard]), d["text"]["messages"].update(WORDS))
        W = self.start([1, 6], change=with_guard)
        self.until(self.D.release - 8)
        self.assertEqual(self.var("phase"), rules.PLAY)
        self.kill(12, "Protoss Temple")
        self.run_for(8)
        self.assertEqual(W.result, {1: "Defeat", 6: "Victory"})

        # 컴퓨터 술래는 그 앞에 머문 시간으로 부순다
        W = self.start([1], change=with_guard)
        self.until(self.D.release - 8)
        boss = next(u for u in W.units if u.own == 8)
        for wait, phase in ((cycles(20) - 3, rules.PLAY), (6, rules.GOAL_T)):
            for _ in range(wait):
                self.to(boss, "guard 0")
                W.advance()
            self.assertEqual(self.var("phase"), phase)
        self.assertEqual(self.heard("반쯤 부서졌습니다"), {1})
        # 컴퓨터 시민도 돈줄에서 모아 이긴다
        W = self.start([6], change=lambda d: (money("citizen")(d), d["computer"].update(goal=400)))
        self.run_for(20)
        self.assertGreater(W.ore[8], 60)
        self.until(5)
        self.assertEqual(W.result, {6: "Defeat"})

    def test_comes_back(self):
        """되살기를 켜면 몫만큼 다시 나오고, 기다리는 동안에는 안 끝난다."""
        W = self.start([1, 6], change=lambda d: (d["rules"].update(back={"citizen": {"times": 1, "after": 10}}), d["text"]["messages"].update(WORDS)))
        self.run_for(2)
        self.kill(1, CIV)
        self.run_for(4)
        self.assertEqual((self.var("phase"), len(W.mine(1, CIV))), (rules.PLAY, 0))
        self.run_for(cycles(10))
        self.assertEqual((self.var("phase"), len(W.mine(1, CIV))), (rules.PLAY, 1))
        self.kill(1, CIV)
        self.run_for(8)
        self.assertEqual(W.result, {1: "Defeat", 6: "Victory"})

    def test_time_is_up_for_taggers(self):
        W = self.start([1, 6], change=lambda d: d["rules"].update(timeout="tagger"))
        self.until(0)
        self.run_for(8)
        self.assertEqual(W.result, {1: "Defeat", 6: "Victory"})

    def test_hide_beside_shelter(self):
        """들어갈 수 없는 은신처는 곁에 서면 안 맞는다."""
        W = self.start([1, 6], change=lambda d: d["people"]["shelter"].update(unit="Terran Supply Depot"))
        self.run_for(2)
        civ, i = W.mine(1, CIV)[0], next(i for i, p in enumerate(self.D.pads) if p["side"] == "citizen")
        self.to(civ, f"pad {i}")
        self.run_for(2)
        self.assertFalse(civ.safe)
        self.to(W.mine(1, "Terran Supply Depot")[0], f"pad {i}")
        self.run_for(2)
        self.assertTrue(civ.safe)

    def test_other_sides(self):
        """세 대 셋, 여섯 대 하나로도 시작하고 끝난다."""
        for c, t in ((3, 3), (6, 1), (1, 1)):
            def change(d):
                d["sides"] = {"citizens": c, "taggers": t}
                d["homes"] = (d["homes"] + [[d["homes"][0][0], d["homes"][0][1] + 4]])[:c]
                d["text"]["colors"] = (d["text"]["colors"] * 2)[:c + t]
            for gone, win in ((HERO, range(1, c + 1)), (CIV, range(c + 1, c + t + 1))):
                W = self.start(list(range(1, c + t + 1)), change=change)
                self.until(self.D.release - 8)
                self.assertEqual(self.var("phase"), rules.PLAY)
                for p in range(1, 8):
                    self.kill(p, gone)
                self.run_for(8)
                self.assertEqual({p for p, r in W.result.items() if r == "Victory"}, set(win))
                self.assertEqual(len(W.result), c + t)

    def test_everyone_ends_together(self):
        """이긴 사람과 진 사람이 같은 바퀴에 끝난다. 한 사람이 먼저 이기면 나머지가 모두 진다."""
        W = self.start([1, 2, 3, 6, 7])
        self.until(self.D.release - 8)
        self.kill(6, HERO)
        self.kill(7, HERO)
        for _ in range(12):
            W.advance()
            self.assertIn(len(W.result), (0, 5))
        self.assertEqual({p for p, r in W.result.items() if r == "Victory"}, {1, 2, 3})

    def test_no_text_in_code(self):
        """설계의 글에 모두 표시를 붙이면 표시 없는 한글이 트리거에 하나도 없다."""
        for path in DESIGNS:
            data = read(path)

            def mark(v, key=""):
                if isinstance(v, dict):
                    return {k: mark(x, k) for k, x in v.items()}
                if isinstance(v, list):
                    return [mark(x, key) for x in v]
                return "@" + v if isinstance(v, str) and re.search("[가-힣]", v) else v
            text = rules.Script(Design(mark(data))).build()
            for quoted in re.findall(r'"((?:[^"\\]|\\.)*)"', text):
                if re.search("[가-힣]", quoted):
                    self.assertIn("@", quoted, path)


class Refuse(unittest.TestCase):
    def bad(self, change, word, path=BASE):
        data = read(path)
        change(data)
        try:
            found = plan_problems(Design(data))
        except Refused as e:
            found = e.bad
        self.assertTrue(any(word in where or word in why for _k, where, why in found), f"{word}: {found[:4]}")

    def test_examples_pass(self):
        for path in DESIGNS:
            self.assertEqual(plan_problems(Design(read(path))) + copy_problems(Design(read(path)), path), [])

    def test_broken(self):
        self.bad(lambda d: d.pop("aim"), "정하지 않았습니다")
        self.bad(lambda d: d.update(trap=1), "모르는 칸")
        self.bad(lambda d: d["people"]["tagger"].update(unit="Protoss Reaver"), "이동 속도를 모릅니다")
        self.bad(lambda d: d["computer"]["taggers"][0].update(unit=d["people"]["tagger"]["unit"]), "유닛 종류마다 하나뿐")
        self.bad(lambda d: d["rules"].update(limit="1:00"), "rules.limit")
        self.bad(lambda d: d["sides"].update(citizens=6), "7명까지")
        self.bad(lambda d: d["computer"]["taggers"][1].update({"from": 9}), "computer.taggers")
        self.bad(lambda d: d["events"].append({"at": "24:50", "kind": "reveal", "say": "이르다"}), "풀려난 뒤")
        self.bad(lambda d: d["events"].append({"at": "4:00", "kind": "cash", "say": "돈"}), "cash 에는")
        self.bad(lambda d: d["traps"][0].update(nook=[2, 2, 4, 4]), "술래 돈줄이 없습니다")
        self.bad(lambda d: d["rules"]["sight"].update(citizen=["shop", "all"]), "bend.sight")
        self.bad(lambda d: d["rules"]["sight"].update(tagger=[]), "상점(shop)")
        self.bad(lambda d: d["rules"].update(goals=[{"kind": "guard"}]), "guard 에는")
        self.bad(lambda d: d["people"]["civilian"].update(unit="Zerg Zergling"), "벙커에는")
        self.bad(lambda d: d["text"].update(price="{이름}"), "값이 보입니다")
        self.bad(lambda d: d["text"]["messages"].update(caught="{빨강}잡혔습니다"), "{색}")
        self.bad(lambda d: d["text"]["messages"].update(trap="등신 같은 술래"), "욕이나 비하")
        self.bad(lambda d: d["text"]["messages"].update(out=" "), "비었습니다")
        self.bad(lambda d: d["text"].update(goals_tagger="술래가 할 일|시민을 모두 잡으세요"), "색이 없습니다")
        self.bad(lambda d: d["homes"].__setitem__(1, [d["homes"][0][0] + 3, d["homes"][0][1]]), "너무 붙었습니다")
        self.bad(lambda d: d.update(scenery=[{"unit": "Terran Marine", "at": [5, 5], "name": "병사"}]), "scenery[0]")
        plain_shop = lambda d: [d["goods"].update({s: [g for g in rows if g["kind"] in ("life", "builder", "worker", "unit", "heal")]}) for s, rows in d["goods"].items()]
        self.bad(plain_shop, "방해하는 물건")
        data = read(BASE)
        plain_shop(data)
        data["bend"] = {"goods": "사용자가 싸움만 하게 해 달라고 했다"}
        self.assertEqual(plan_problems(Design(data)), [])                     # 까닭을 적으면 풀린다

    def test_things_people_say(self):
        """NOTES.md '할 법한 말로 해 보기' 의 열 가지. 설계만 고쳐서 검사를 넘고, 봇이 한 판을 끝까지 한다."""
        good = lambda **g: {"id": "new", "name": "새 물건", "say": "샀습니다", "show": "Data Disc", "price": 100, **g}
        gun = lambda unit, n: {"id": f"gun{n}", "kind": "unit", "unit": unit, "name": f"총 {n}", "price": 60 * n, "hp": 40 * n, "damage": 4 * n, "bonus": n, "say": "샀습니다"}

        def three(d):
            d["sides"] = {"citizens": 3, "taggers": 3}
            d["homes"], d["text"]["colors"] = d["homes"][:3], d["text"]["colors"][:6]

        def freeze(d):
            d["goods"]["citizen"].append(good(kind="freeze", seconds=10))
            d["shops"]["citizen"][2] += 4                  # 물건이 여덟이면 한 줄이 더 넓다. 검사가 얼마나 넓힐지 알려 준다
            d["ground"]["areas"].append(d["shops"]["citizen"])

        def save(d):
            d["rules"].update(goals=[{"kind": "money", "side": "citizen", "amount": 1500}], timeout="tagger")

        def again(d):
            d["rules"]["back"] = {"citizen": {"times": 2, "after": 30}}

        def beside(d):
            d["people"]["shelter"]["unit"] = "Terran Supply Depot"

        def horde(d):
            d["events"] = [e for e in d["events"] if e["kind"] != "crumble"] + [{"at": "9:00", "kind": "horde", "good": "kid", "count": 12, "say": "졸개 떼가 옵니다"}]

        def square(d):
            d["ground"]["rect"] = d["ground"].pop("areas")

        def monster(d):
            d["people"]["tagger"]["unit"] = "Torrasque (Ultralisk)"
            d["upgrades"]["citizen"].append({"kind": "보병 방어", "name": d["upgrades"]["citizen"][0]["name"], "price": 90, "step": 40, "seconds": 15, "levels": 5})

        def guns(d):
            units = "Terran Marine", "Terran Firebat", "Terran Ghost", "Gui Montag (Firebat)", "Jim Raynor (Marine)"
            d["goods"]["citizen"] = [gun(u, n) for n, u in enumerate(units, 1)]
            d["goods"]["tagger"] = [g for g in d["goods"]["tagger"] if g["kind"] != "lock"]
            d["computer"]["guards"] = [{"at": "20:00", "good": "gun1", "count": 6}]
            d["people"].pop("builder")
            d["bend"] = {"goods": "막기 같은 건 빼고 총만 다섯 가지 팔아 줘"}

        def short(d):
            d["aim"].update(level="아주 어려움", minutes=[2, 5])
            d["rules"].update(limit="7:00", release="6:30")
            d["events"] = [{"at": "3:00", "kind": "crumble", "say": "벙커가 무너집니다"}]
            for key in ("waves", "guards"):
                d["computer"][key] = [{**w, "at": f"{5 - i}:00"} for i, w in enumerate(d["computer"][key][:4])]

        for change in (three, freeze, save, again, beside, horde, square, monster, guns, short):
            data = read(BASE)
            data["text"]["messages"].update({k: v.strip("@") for k, v in WORDS.items()})
            change(data)
            D = Design(data)
            self.assertEqual(plan_problems(D), [], change.__name__)
            A = play.Arena(D, STATS)
            for c, t in ((D.C, D.T), (1, 0), (0, 1)):
                self.assertNotEqual(play.game(A, c, t, 1)["end"], "안 끝남", (change.__name__, c, t))

    def test_forge_has_power(self):
        """프로토스 업그레이드 건물마다 같은 주인의 파일런이 붙어 있다. 없으면 건물이 꺼져서 업그레이드를 못 한다."""
        for path in DESIGNS:
            D = Design(read(path))
            fake = type("B", (), {"D": D, "d": D.d})()
            rows = recipe.Builder.buildings(fake)
            for unit, (x, y), own in rows:
                if unit == "Protoss Forge":
                    self.assertIn(("Protoss Pylon", (x, y + 2), own), rows, path)

    def test_too_many_news(self):
        """알릴 일이 너무 많으면 재기 전에 멈춘다."""
        data = read(BASE)
        data["events"] += [{"at": "5:00", "kind": "say", "say": f"{n}번째 소식"} for n in range(30)]
        with self.assertRaises(SystemExit):
            play.measure(data, STATS, [(1, 0, 1, (.6, .6), ("normal", "normal"))], None, 1)

    def test_flipped_example_is_a_copy(self):
        data = read(BASE)
        w = data["size"][0]
        data["ground"]["areas"] = [[w - x - p, y, p, q] for x, y, p, q in data["ground"]["areas"]]
        found = copy_problems(Design(data), None)
        self.assertTrue({"ground", "text", "goods, people"} <= {where for _k, where, _w in found})
        data["bend"] = {"similar": "예시와 비슷하게 해 달라고 했다"}
        self.assertEqual(copy_problems(Design(data), None), [])

    def judge(self, change):
        data = read(BASE)
        change(data)
        D = Design(data)
        return recipe.judge(D, STATS, {(x + i, y + j) for x, y, w, h in D.areas for i in range(w) for j in range(h)}, 1, 5)[1]

    def test_too_easy(self):
        weak = self.judge(lambda d: d["people"]["tagger"].update(hp=250, shields=0))
        self.assertTrue([1 for k, _w, why in weak if k == "균형" and "술래 편이 약함" in why], weak)

    def test_impossible(self):
        strong = self.judge(lambda d: d["people"]["tagger"].update(hp=60000, damage=90))
        self.assertTrue([1 for k, _w, why in strong if k == "균형" and "시민 편이 약함" in why], strong)


class Maps(unittest.TestCase):
    """맵을 실제로 만든다. 균형은 recipe.py 가 재므로 여기서는 재지 않는다(--keep-refused)."""

    def make(self, data, *more):
        with tempfile.TemporaryDirectory() as tmp:
            path, out = os.path.join(tmp, "d.json"), os.path.join(tmp, "out.scx")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            said = io.StringIO()
            try:
                with contextlib.redirect_stdout(said):
                    recipe.main(["--design", path, out, "--keep-refused", *more])
            except Refused as e:
                return [r for r in e.bad if r[0] not in ("베낌", "남긴 맵")], None
            r = subprocess.run([sys.executable, os.path.join(HERE, "..", "..", "scripts", "check_map.py"), out], capture_output=True, text=True)
            return [], r.returncode == 0 or r.stdout

    def test_swap_units_and_add(self):
        """유닛을 바꾸고 트리거를 더 얹어도 공통 검사를 통과한다."""
        data = read(BASE)
        data["concept"] += " (바꿈)"
        used = {g.get("unit") for g in data["goods"]["citizen"]}
        gun = next(g for g in data["goods"]["citizen"] if g["kind"] == "unit")
        gun.update(unit=next(u for u in ("Samir Duran (Ghost)", "Alexei Stukov (Ghost)") if u not in used), name="바꾼 총")
        big = [g for g in data["goods"]["citizen"] if g["kind"] == "unit"][-1]
        big.update(unit="Terran Goliath", name="바꾼 로봇", bonus=0)          # 무기가 포탑에 달린 유닛
        self.assertGreater(STATS["Terran Goliath"]["ground_cooldown"], 0)
        bad, ok = self.make_free(data, "--extra-triggers", os.path.join(EX, "extra-gift.txt"))
        self.assertEqual((bad, ok), ([], True))

    def make_free(self, data, *more):
        """예시를 고친 설계를 베낌 검사 없이 만든다."""
        real = recipe.copy_problems
        recipe.copy_problems = lambda *_a: []
        try:
            return self.make(data, *more)
        finally:
            recipe.copy_problems = real

    def test_square_ground(self):
        """네모로 깐 땅은 적은 칸 그대로 나오고 벽으로 새지 않는다. 방어 업그레이드와 세 번째 컴퓨터 술래를 더해도 통과한다."""
        data = read(os.path.join(EX, "dark-store.json"))
        data["upgrades"]["citizen"].append({"kind": "보병 방어", "name": data["upgrades"]["citizen"][0]["name"], "price": 90, "step": 40, "seconds": 15, "levels": 5})
        data["computer"]["taggers"].append({"unit": "Zerg Ultralisk", "name": "셋째", "hp": 1500, "damage": 6, "from": 4})
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.make_free(data, "--dump-walk", os.path.join(tmp, "w.json")), ([], True))
            walk = {tuple(t) for t in read(os.path.join(tmp, "w.json"))}
        cells = {(x + i, y + j) for x, y, w, h in data["ground"]["rect"] for i in range(w) for j in range(h)}
        self.assertEqual(walk, cells)
        data["den_doors"][0]["to"][0] -= 2                                    # 문을 반만 막으면 샌다
        bad, _ok = self.make_free(data)
        self.assertTrue(any("문을 닫아도" in why for _k, _w, why in bad), bad)

    def test_cut_road_and_leaking_door(self):
        data = read(BASE)
        x, y, w, h = data["den"]
        data["den_doors"] = [{"at": [x + w // 2, data["den_doors"][0]["at"][1]], "to": [x + w // 2 + 1, data["den_doors"][0]["to"][1]]}]
        a = next(p["rect"] for p in data["pads"] if p["side"] == "citizen")
        data["scenery"] = [{"unit": "Warp Gate", "at": a[:2], "name": "가리는 건물"}]
        far = max((p for p in data["pads"] if p["side"] == "citizen"), key=lambda p: p["grade"])
        u, v, p, q = far["rect"]                       # 그 돈줄 둘레의 바닥과 무늬를 걷어 낸다. 무늬도 땅을 만든다
        near = lambda r: r[0] < u + p + 9 and u - 9 < r[0] + r[2] and r[1] < v + q + 9 and v - 9 < r[1] + r[3]
        data["ground"]["areas"] = [r for r in data["ground"]["areas"] if not near(r)]
        data["ground"]["patches"] = [r for r in data["ground"]["patches"] if not near(r["rect"])]
        real = recipe.plan_problems
        recipe.plan_problems = lambda _D: []
        try:
            bad, _ok = self.make(data)
        finally:
            recipe.plan_problems = real
        self.assertTrue(any("문을 닫아도" in why for _k, _w, why in bad), bad)
        self.assertTrue(any(where == "scenery[0].at" for _k, where, _w in bad), bad)
        self.assertTrue(any(where.startswith("pads") and "걸어갈 수 없" in why for _k, where, why in bad), bad)


if __name__ == "__main__":
    unittest.main()
