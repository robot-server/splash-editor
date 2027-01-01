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
from design import CYCLE, Design, Refused, copy_problems, cycles, plan_problems, read  # noqa: E402

EX = os.path.join(HERE, "examples")
DESIGNS = [os.path.join(EX, n) for n in sorted(os.listdir(EX)) if n.endswith(".json")]
STATS = play.load_stats()
FIRST = Design(read(os.path.join(EX, "ice-lake.json")))      # 다섯 대 둘, 벙커. 규칙은 이 설계를 바꿔 가며 본다
BASE, CIV, HERO, PICKER, HUT = os.path.join(EX, "ice-lake.json"), FIRST.civilian, FIRST.hero, FIRST.picker, FIRST.shelter["unit"]
# 예시가 안 쓰는 규칙의 글. 시험에서 켤 때 쓴다
WORDS = {"warp": "@술래가 돌아갔습니다", "freeze": "@술래가 멈췄습니다", "steal": "@{색} 훔쳤습니다", "back": "@{초}초 뒤에 다시", "win_goal": "@목표를 이뤘습니다", "lose_goal": "@목표를 뺏겼습니다", "siege": "@반쯤 부서졌습니다",
         "win_time": "@끝까지 버텼습니다", "lose_time": "@시간이 다 됐습니다", "jam": "@상점이 잠겼습니다"}


def timed(d):
    """원본과 다른 방식(설계가 고를 때만): 시계가 다 되면 시민 승, 잠깐만 막는 막기, 두 번 튕기기, 술래 상점 잠그기."""
    d["rules"].update(limit="25:00", timeout="citizen")
    d["text"]["messages"].update(WORDS)
    show = iter(("Khalis Crystal", "Uraj Crystal", "Young Chrysalis", "Terran Vespene Gas Tank Type 2"))
    keep = lambda rows: [g for g in rows if g["kind"] not in ("lock", "guard", "raze", "drain")]
    d["goods"]["tagger"] = [{**g, "show": "Psi Emitter"} if g["kind"] == "heal" else g for g in keep(d["goods"]["tagger"])] + [
        {"id": f"lock{n}", "kind": "lock", "price": 200, "show": next(show), "name": "잠깐 막기", "target": t, "seconds": 60} for n, t in enumerate(("sling", "life"))]
    d["goods"]["citizen"] = keep(d["goods"]["citizen"]) + [{"id": "guard", "kind": "guard", "price": 250, "show": next(show), "name": "막기 튕기기", "times": 2, "say": "@샀습니다"},
                                                          {"id": "jam", "kind": "jam", "price": 300, "show": next(show), "name": "상점 잠그기", "seconds": 60}]


def add(side, **good):
    """물건 하나를 더 파는 change."""
    def change(d):
        d["text"]["messages"].update(WORDS)
        d["goods"][side].append({"id": "new", "price": 100, "name": "새 물건", "say": "@샀습니다", "show": "Protoss Vespene Gas Orb Type 1", **good})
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

    def until(self, seconds):
        """시작하고 그만큼(화면 시계의 초) 지날 때까지."""
        while self.W.time / self.W.unit_time < seconds:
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

    def stand(self, side, what):
        """진열한 물건이 남아 있나."""
        i, g = next((i, g) for i, g in enumerate(self.D.goods[side]) if what in (g["id"], g["kind"]))
        return any(self.W.inbox(u, f"{side} stand {i}") for u in self.W.mine(12, self.D.show(side, g)))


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
            self.until(self.D.release + 6)
            want = 1 if n < 4 else 2                                          # 예시의 규칙: 시민 셋에 술래 하나꼴
            self.assertEqual(len([u for u in W.units if u.own == 8]), want)
            self.assertEqual(self.var("phase"), rules.PLAY)                   # 술래가 생기기 전에 끝나 버리지 않는다
            self.until(self.D.since(self.D.d["computer"]["waves"][-1]["at"]) + 3)
            herd = sum(w["count"] for w in self.D.d["computer"]["waves"])
            self.assertEqual(len([u for u in W.units if u.own == 8]), want + herd)      # 졸개는 몇 명이든 같다

    def test_computer_keeps_thinking(self):
        W = self.start([1])
        self.until(self.D.release + 6)
        seen = set()
        for i in range(60):
            W.mine(1, CIV)[0].x += 40 if i < 30 else -40
            W.advance()
            seen |= {u.goal for u in W.units if u.own == 8}
        self.assertGreater(len(seen), 3)

    def test_computer_retreats(self):
        """많이 맞은 컴퓨터 술래는 술래 방으로 물러나 쉬고, 나아서 다시 나온다. 정한 횟수만큼만 한다."""
        W = self.start([1, 2])
        self.until(self.D.release + 8)
        boss, R = next(u for u in W.units if u.own == 8), self.D.retreat
        gun = next(g for g in self.D.goods["citizen"] if g["id"] == "mg")["unit"]
        marines = [W.make(gun, 1, 1500, 2000) for _ in range(12)]
        den = self.A.middle("den")
        for trip in range(R["times"] + 1):
            for u in [boss, *marines]:
                u.x, u.y = 1500, 2000
            for _ in range(60):
                W.advance()
                if self.var("flee0"):
                    break
            if trip == R["times"]:
                self.assertEqual(self.var("flee0"), 0)                        # 다 썼으면 끝까지 싸운다
                break
            boss.hp = 300
            self.run_for(4)
            self.assertEqual((boss.goal, boss.fight, boss.hp), (den, False, 300))      # 가는 길에는 안 낫고 안 싸운다
            self.to(boss, "lair")
            self.run_for(cycles(R["rest"]) + 3)
            self.assertEqual((self.var("flee0"), round(boss.hp / boss.max * 100)), (0, R["heal"]))
            for _ in range(8):
                W.advance()
            self.assertTrue(boss.fight)
        self.assertEqual(len([1 for _t, p, text in W.log if p == 2 and "회복하러" in text]), R["times"])
        W = self.start([1], change=lambda d: d["computer"].update(retreat={"left": 35, "rest": 12, "heal": 80, "times": 0}))
        self.until(self.D.release + 8)
        self.assertNotIn("flee0", rules.names(self.D)[0])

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
        seen = len(W.log)
        self.run_for(3)
        self.assertEqual(len(W.mine(1, gun["unit"])), 0)
        self.assertTrue(W.inbox(W.mine(1, PICKER)[0], f"citizen {i}"))        # 모자라면 말없이 그대로 서 있다
        self.assertEqual(len(W.log), seen)
        W.ore[1] = gun["price"] * 3
        self.run_for(4)
        self.assertEqual(len(W.mine(1, gun["unit"])), gun.get("count", 1))    # 모이는 순간 하나만 사고 제자리로 간다
        self.assertTrue(W.inbox(W.mine(1, PICKER)[0], "citizen wait"))
        self.kill(1, gun["unit"])
        W.ore[1] = 1000
        g = self.buy(1, "citizen", "unit")
        self.assertEqual(len(W.mine(1, g["unit"])), g.get("count", 1))
        self.assertLessEqual(W.ore[1], 9999 - g["price"] + 20)
        life = next(g for g in self.D.goods["citizen"] if g["kind"] == "life")
        for _ in range(8):
            W.ore[1] = 9999
            self.buy(1, "citizen", "life")
        self.assertEqual(len(W.mine(1, CIV)), life["limit"])

    def test_lock_for_a_while(self):
        W = self.start([1, 6], change=timed)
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

    def test_lock_for_good(self):
        """원본의 막기: 표를 물건까지 옮기면 그 물건은 영영 사라진다. 지킨 물건은 못 막고, 쓸수록 비싸진다."""
        W = self.start([1, 2, 6, 7])
        self.run_for(2)
        goods = self.D.goods
        block, save = next(g for g in goods["tagger"] if g["kind"] == "lock"), next(g for g in goods["citizen"] if g["kind"] == "guard")
        at = {g["id"]: i for i, g in enumerate(goods["citizen"])}
        for n, p in enumerate((6, 7)):               # 두 술래가 함께 센다
            W.ore[p] = 9999
            self.buy(p, "tagger", "lock")
            self.assertTrue(9999 - W.ore[p] >= block["price"] + n * block["rise"] - 5, W.ore[p])
        ticket = W.mine(6, block["show"])[0]
        self.assertTrue(W.inbox(ticket, "citizen wait") and ticket.safe)
        self.run_for(40)
        self.assertTrue(self.stand("citizen", "gun"))                         # 들고만 있으면 아무 일 없다
        self.buy(1, "citizen", "guard")
        self.to(W.mine(1, save["show"])[0], f"citizen stand {at['life']}")
        W.advance()
        self.assertFalse(W.mine(1, save["show"]))
        self.to(ticket, f"citizen stand {at['life']}")
        W.advance()
        self.assertTrue(self.stand("citizen", "life") and W.inbox(ticket, "citizen wait"))      # 지킨 물건이다. 표는 남는다
        self.to(ticket, f"citizen stand {at['gun']}")
        self.run_for(2)
        self.assertEqual((self.stand("citizen", "gun"), W.mine(6, block["show"])), (False, []))
        self.assertEqual(self.heard("영영"), {1, 2, 6, 7})
        for wait in (0, 300):                        # 시간이 지나도 안 돌아온다
            self.run_for(wait)
            for p in (1, 2):
                was = len(W.mine(p, goods["citizen"][at["gun"]]["unit"]))
                W.ore[p] = 9999
                self.to(W.mine(p, PICKER)[0], f"citizen {at['gun']}")
                W.advance()
                self.assertEqual(len(W.mine(p, goods["citizen"][at["gun"]]["unit"])), was)

    def test_raze_and_drain(self):
        W = self.start([1, 6, 7])
        self.run_for(2)
        forge = next(iter(self.D.works("tagger")))
        self.assertEqual(len(W.mine(6, forge)), 1)
        self.buy(1, "citizen", "raze")
        self.run_for(1)
        self.assertEqual((W.mine(6, forge), W.mine(7, forge), self.stand("citizen", "raze")), ([], [], False))
        self.assertTrue(W.mine(1, next(iter(self.D.works("citizen")))))
        self.buy(1, "citizen", "drain")
        self.assertTrue(W.switch["dry tagger"] and not W.switch["dry citizen"])
        self.assertIn('Modify Unit Energy("Current Player", "Protoss Dark Archon", 0, 0, "Anywhere")', rules.Script(self.D).build())

    def test_combos(self):
        """다른 유닛을 가진 채 사면 대신 나온다. uses 는 없어지고 with 는 남는다."""
        W = self.start([1, 6])
        self.run_for(2)
        D, unit = self.D, lambda key: self.D.good_unit("citizen", self.D.by_id["citizen"][key])
        W.make(unit("mg"), 1, 1500, 1500)
        i = next(i for i, g in enumerate(D.goods["citizen"]) if g["id"] == "sling")
        for n in range(6):
            W.ore[1] = 9999
            self.to(W.mine(1, PICKER)[0], f"citizen {i}")
            W.advance()
        big = next(c for c in D.combos["citizen"] if c["buy"] == "sling")
        self.assertEqual((len(W.mine(1, big["unit"])), len(W.mine(1, unit("sling"))), len(W.mine(1, unit("mg")))), (big["limit"], 0, 1))
        sled = next(c for c in D.combos["citizen"] if c.get("uses"))
        i = next(i for i, g in enumerate(D.goods["citizen"]) if g["id"] == sled["buy"])
        for k in range(3):
            W.make(unit("gun"), 1, 1500, 1500)
        for want in ((0, 1, 3), (1, 1, 1), (1, 2, 1)):      # 짓는 유닛이 없으면 그냥 나오고, 있으면 총 둘을 쓴다. 총이 모자라면 다시 그냥 나온다
            W.ore[1] = 9999
            self.to(W.mine(1, PICKER)[0], f"citizen {i}")
            W.advance()
            self.assertEqual((len(W.mine(1, sled["unit"])), len(W.mine(1, unit("builder"))), len(W.mine(1, unit("gun")))), want)

    def test_portals(self):
        """포탈은 그 편만 옮기고, 길막에 묶인 것은 길막이 없어져야 열린다."""
        W = self.start([1, 6])
        self.run_for(2)
        for k, p in enumerate(self.D.portals):
            own, other = (W.mine(1, CIV)[0], W.mine(6, HERO)[0])[::1 if p["side"] == "citizen" else -1]
            for u in (own, other):
                self.to(u, f"portal {k}")
            W.advance()
            self.assertFalse(W.inbox(other, f"exit {k}"))
            self.assertEqual(W.inbox(own, f"exit {k}"), "line" not in p)
            if "line" in p:
                for u in list(W.bar_units.values()):
                    if W.inbox(u, f"bar {p['line']}"):
                        W.drop(u)
                W.advance()
                self.assertTrue(W.inbox(own, f"exit {k}"))
            self.to(other, "den")

    def test_loot(self):
        W = self.start([1, 2, 6])
        self.run_for(2)
        k, r = next((k, r) for k, r in enumerate(self.D.loot) if r["how"] == "pick")
        was, civ = W.ore[1], W.mine(1, CIV)[0]
        self.to(civ, f"loot {k}")
        self.run_for(4)
        self.assertTrue(r["money"] <= W.ore[1] - was < r["money"] + 20)        # 한 번뿐이다
        k, r = next((k, r) for k, r in enumerate(self.D.loot) if r["how"] == "break")
        for n in range(2):
            was = W.ore[2], W.ore[6]
            W.drop(W.mine(12, r["unit"])[0], W.mine(2, CIV)[0])
            self.run_for(3)
            self.assertTrue(r["money"] <= W.ore[2] - was[0] < r["money"] + 20 and W.ore[6] - was[1] < 20)

    def test_tagger_buys_a_life(self):
        """술래도 목숨을 산다. 하나가 쓰러져도 남은 술래가 있으면 안 끝난다."""
        W = self.start([1, 6])
        self.until(self.D.release + 8)
        self.buy(6, "tagger", "life")
        self.assertEqual(len(W.mine(6, HERO)), 2)
        W.drop(W.mine(6, HERO)[0])
        self.run_for(8)
        self.assertEqual(self.var("phase"), rules.PLAY)
        self.kill(6, HERO)
        self.run_for(8)
        self.assertEqual(W.result, {1: "Victory", 6: "Defeat"})

    def test_fliers(self):
        """나는 유닛은 공중을 때리는 무기에만 맞고, 벽을 넘어간다."""
        W = self.start([1, 6])
        del W.fight
        for u in list(W.units):
            if u.own < 9:
                W.drop(u)
        kite, hero, crab = (W.make(u, p, x, 1500) for u, p, x in (("Terran Wraith", 1, 800), (HERO, 6, 830), ("Protoss Dragoon", 6, 2900)))
        for _ in range(20):
            W.fight(15)
        self.assertEqual(kite.hp, kite.max)
        self.assertLess(hero.hp + hero.sh, hero.max + hero.smax)
        crab.x = 860
        for _ in range(4):
            W.fight(15)
        self.assertLess(kite.hp, kite.max)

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
                self.until(self.D.release + 8)
                self.assertEqual(self.var("phase"), rules.PLAY)
                for u in [u for u in W.units if (u.own == 8 if good else u.own == p and u.kind == unit)]:
                    W.drop(u)
                self.run_for(8)
                self.assertEqual(W.result.get(p), "Victory" if good else "Defeat", (p, good))

    def test_someone_leaves(self):
        """나간 사람 때문에 남은 사람이 지거나 멈추지 않고, 나갔다고 모두에게 알린다."""
        for here, gone, phase in (([1, 3, 6, 7], 1, rules.PLAY), ([2, 4, 5, 7], 4, rules.PLAY), ([2, 3, 6, 7], 6, rules.PLAY), ([3, 6], 6, rules.KILL), ([3, 7], 3, rules.CATCH), ([2, 3], 2, rules.PLAY)):
            W = self.start(here)
            self.until(self.D.release + 8)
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
                for q in range(6, 9):                # 술래가 다 쓰러지면 끝까지 간다
                    for u in [u for u in W.units if u.own == q]:
                        W.drop(u)
                self.run_for(8)
                self.assertTrue(all(W.result.get(p) for p in here if p != gone))
            else:
                self.assertEqual({W.result.get(p) for p in here if p != gone}, {"Victory"})

    def test_writes_only_to_living_seats(self):
        """죽음 수를 적는 칸은 트리거를 도는 본인과 컴퓨터(P8)뿐이다. 빈자리와 나간 사람 칸에는 게임이 안 적는다."""
        for path in [p for p in DESIGNS if p != Eight.PATH]:                  # 여덟 명 판은 Eight.test_nobody_is_special 이 본다
            for _who, _conds, acts, _keep in play.parse(rules.Script(Design(read(path))).build()):
                for name, a in acts:
                    if name in ("Set Deaths", "Create Unit"):
                        self.assertIn(a[0], ("Current Player", rules.PC))
                    if name in ("Kill Unit", "Remove Unit"):
                        self.assertNotEqual(a[0], rules.NEUTRAL)

    def test_shelter_lasts(self):
        """아무 말이 없으면 은신처는 술래가 부술 때까지 끝까지 남는다."""
        W = self.start([1, 6])
        self.until(40 * 60)
        self.assertEqual((self.D.crumble, len(W.mine(1, HUT)), self.var("phase"), W.result), (None, 1, rules.PLAY, {}))      # 시간으로 끝나지도 않는다

    def test_crumble(self):
        """켜면 그때 모두 무너지고 새로 지어도 무너진다."""
        W = self.start([1, 6], change=lambda d: d["events"].append({"at": "+16:00", "kind": "crumble", "say": "무너졌습니다"}))
        self.until(self.D.crumble + 3)
        self.assertFalse(W.mine(1, HUT))
        W.make(HUT, 1, 500, 500)
        self.run_for(2)
        self.assertFalse(W.mine(1, HUT))
        self.assertTrue(W.mine(1, CIV))

    def test_endings(self):
        for p, kind, good in ((6, HERO, 1), (1, CIV, 6), (None, None, 1)):
            W = self.start([1, 6], change=None if p else timed)
            self.until(self.D.release + 8 if p else 25 * 60)
            self.kill(p, kind)
            self.run_for(8)
            self.assertEqual(W.result, {good: "Victory", 7 - good: "Defeat"})

    def test_same_for_everyone(self):
        """몇 명이 하든 시작 돈, 버는 돈, 체력이 같다."""
        got = set()
        for here in ([1], [1, 2, 3, 4, 5], [1, 6], [2, 6, 7], [6], [6, 7]):
            W = self.start(here)
            self.run_for(5)
            got |= {("시민" if p <= 5 else "술래", W.ore[p], next(u.hp for u in W.units if u.own == p and u.kind in (CIV, HERO))) for p in here if p != 7}      # 6번은 이 예시에서 돈줄 위에 선다
        self.assertEqual(len(got), 2, got)

    def test_freeze_warp_recall_shield(self):
        W = self.start([1, 6], change=add("citizen", kind="freeze", seconds=10))
        self.until(self.D.release + 5)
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
        self.until(self.D.release + 5)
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
        W = self.start([1, 6], change=add("tagger", kind="custom", acts=['Set Resources("Current Player", Add, 777, ore)', 'Set Deaths("Player 8", "{var:rush}", Set To, {cycles:10})']))
        self.run_for(2)
        self.buy(6, "tagger", "custom")
        self.assertTrue(W.ore[6] > 10600 and self.var("rush") > 5)
        W = self.start([1, 6], change=add("tagger", kind="spy", seconds=10))
        self.run_for(2)
        self.buy(6, "tagger", "spy")
        self.assertIn(1, W.eyes[6])
        self.run_for(cycles(10) + 2)
        self.assertNotIn(1, W.eyes[6])

    def test_events(self):
        kid = next(g for g in FIRST.goods["tagger"] if g["kind"] == "unit")
        late = lambda **e: lambda d: d["events"].append({"at": "+15:00", "say": "@일이 났습니다", **e})
        for here, want in (([1, 6], 6), ([1], 8)):   # 컴퓨터가 술래여도 온다
            W = self.start(here, change=lambda d: (late(kind="horde", good=kid["id"], count=9)(d), d["computer"].update(waves=[])))
            self.until(897)
            was = len(W.mine(want, kid["unit"]))
            self.run_for(6)
            self.assertEqual(len(W.mine(want, kid["unit"])) - was, 9)
            self.assertEqual(self.heard("일이 났습니다"), set(here))
        W = self.start([1, 2, 6], change=late(kind="gift", side="citizen", good="life", count=1))
        self.until(897)
        was = len(W.mine(1, CIV))
        self.run_for(6)
        self.assertEqual(len(W.mine(1, CIV)), was + 1)
        W = self.start([1, 6], change=late(kind="cash", side="both", money=500))
        self.until(897)
        was = W.ore[1], W.ore[6]
        self.run_for(6)
        self.assertTrue(500 < W.ore[1] - was[0] < 560 and 500 < W.ore[6] - was[1] < 560)
        W = self.start([1, 6], change=late(kind="double", seconds=20))
        i = next(i for i, p in enumerate(self.D.pads) if p["side"] == "citizen")
        base, pay = self.D.rules["base"]["citizen"], self.D.pad_pay(self.D.pads[i])
        self.until(910)
        self.to(W.mine(1, CIV)[0], f"pad {i}")
        self.to(W.mine(1, CIV)[-1], f"pad {i}")
        was = W.ore[1]
        W.advance()
        self.assertEqual(W.ore[1] - was, base + 2 * pay)
        W = self.start([1, 6], change=late(kind="reveal"))
        self.until(910)
        self.assertTrue(1 in W.eyes[6] and 6 in W.eyes[1])

    def test_goals(self):
        def money(side):
            return lambda d: (d["rules"].update(goals=[{"kind": "money", "side": side, "amount": 3000}]), d["text"]["messages"].update(WORDS))
        for side, p in (("citizen", 1), ("tagger", 6)):
            W = self.start([1, 6], change=money(side))
            self.until(self.D.release + 8)
            W.ore[p] = 3000
            self.run_for(8)
            self.assertEqual(W.result, {p: "Victory", 7 - p: "Defeat"})
        guard = {"kind": "guard", "unit": "Protoss Temple", "at": FIRST.d["gate"], "name": "@지킬 것", "hp": 900, "armor": 0, "holds": 20}
        with_guard = lambda d: (d["rules"].update(goals=[guard]), d["text"]["messages"].update(WORDS))
        W = self.start([1, 6], change=with_guard)
        self.until(self.D.release + 8)
        self.assertEqual(self.var("phase"), rules.PLAY)
        self.kill(12, "Protoss Temple")
        self.run_for(8)
        self.assertEqual(W.result, {1: "Defeat", 6: "Victory"})

        # 컴퓨터 술래는 그 앞에 머문 시간으로 부순다
        W = self.start([1], change=with_guard)
        self.until(self.D.release + 8)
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
        self.until(24 * 60)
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
        W = self.start([1, 6], change=lambda d: (timed(d), d["rules"].update(timeout="tagger")))
        self.until(25 * 60)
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
                self.until(self.D.release + 8)
                self.assertEqual(self.var("phase"), rules.PLAY)
                for p in range(1, 8):
                    self.kill(p, gone)
                self.run_for(8)
                self.assertEqual({p for p, r in W.result.items() if r == "Victory"}, set(win))
                self.assertEqual(len(W.result), c + t)

    def test_everyone_ends_together(self):
        """이긴 사람과 진 사람이 같은 바퀴에 끝난다. 한 사람이 먼저 이기면 나머지가 모두 진다."""
        W = self.start([1, 2, 3, 6, 7])
        self.until(self.D.release + 8)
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


class Eight(Table):
    """여덟 명이 모두 사람인 판. 컴퓨터가 없어 공용 값을 모두가 제 칸에 들고 있다. 누가 비고 누가 나가도 이어져야 한다."""
    PATH = os.path.join(EX, "ice-lake-8.json")

    def begin(self, here, change=None):
        return self.start(here, self.PATH, change)

    def same(self, *names, slack=0):
        """남은 사람 모두가 같은 값을 들고 있나. 그 값들. 줄어드는 값은 차례 때문에 한 바퀴까지 다르다(slack)."""
        table = rules.names(self.D)[0]
        got = [{self.W.deaths[p, table[n]] for p in self.W.here} for n in names]
        self.assertTrue(all(max(v) - min(v) <= slack for v in got), dict(zip(names, got)))
        return [max(v) for v in got]

    def finish(self, good, bad=()):
        """열 바퀴 안에, 모두 같은 바퀴에 끝난다."""
        for _ in range(14):
            self.W.advance()
            self.assertIn(len(self.W.result), (0, len(good) + len(bad)), self.W.result)
        self.assertEqual(self.W.result, {**dict.fromkeys(good, "Victory"), **dict.fromkeys(bad, "Defeat")})

    def test_nobody_is_special(self):
        """빈자리나 나간 사람의 칸을 읽는 조건이 없고, 어느 트리거도 한 사람만 믿지 않는다."""
        D = Design(read(self.PATH))
        rows = play.parse(rules.Script(D).build())
        self.assertFalse([c for _w, conds, _a, _k in rows for c in conds if c[0] == "Deaths" and c[1][0] != "Current Player"])
        for who, conds, acts, _keep in rows:
            spread = [a for a in acts if a[0] == "Set Deaths" and a[1][0] != "Current Player"]
            for key in {(a[1][1], a[1][2]) for a in spread}:                  # 나누어 적는 값은 빠짐없이 여덟 칸 모두에
                self.assertEqual(sorted(a[1][0] for a in spread if (a[1][1], a[1][2]) == key), [f"Player {n}" for n in range(1, 9)])
            self.assertFalse([a for a in acts if a[0] == "Create Unit" and a[1][0] != "Current Player"])
        unit = list(rules.names(D)[0].values())
        self.assertEqual(len(unit), len(set(unit)))

    def test_starts(self):
        W = self.begin(list(range(1, 9)))
        self.run_for(4)
        self.assertEqual(self.same("phase", *[f"seat{i}" for i in range(1, 9)]), [rules.PLAY] + [rules.SITS] * 8)
        self.assertEqual((len(W.mine(7, HERO)), len(W.mine(8, HERO)), len(W.mine(6, CIV))), (1, 1, 2))
        self.until(self.D.release + 8)
        self.assertFalse([u for u in W.units if u.own == 12 and any(W.inbox(u, f"door {k}") for k in range(len(self.D.d["den_doors"])))])
        self.assertEqual(self.heard("술래가 나왔습니다"), set(range(1, 9)))
        self.assertEqual(len([1 for _t, p, text in W.log if p == 3 and "술래가 나왔습니다" in text]), 1)

    def test_one_side_empty(self):
        """한 편이 처음부터 비었으면 까닭을 알리고 남은 사람의 승리로 끝낸다."""
        for here in ([1], [8], [7, 8], [2, 3, 6], [1, 2, 3, 4, 5, 6]):
            W = self.begin(here)
            self.run_for(4)
            self.assertEqual(self.same("phase"), [rules.ALONE])
            self.assertEqual(self.heard("상대 편에 사람이 없습니다"), set(here))
            self.finish(here)

    def test_endings(self):
        for here in ([1, 7], [6, 8], [2, 5, 7, 8], list(range(1, 9))):
            for kind, good in ((HERO, [p for p in here if p < 7]), (CIV, [p for p in here if p > 6])):
                self.begin(here)
                self.until(self.D.release + 8)
                for p in here:
                    self.kill(p, kind)
                self.finish(good, [p for p in here if p not in good])

    def test_out_then_leave(self):
        """다 잡힌 사람은 제 것을 정리하고 구경한다. 그 말은 모두가 한 번씩 본다. 그러다 나가도 그대로다."""
        W = self.begin([1, 3, 5, 8])
        self.until(self.D.release + 8)
        self.kill(5, CIV)
        self.run_for(4)
        color = self.D.d["text"]["colors"][4]
        self.assertEqual(sorted(p for _t, p, text in W.log if color in text), [1, 3, 5, 8])
        self.assertEqual((self.same("seat5", "phase"), W.mine(5, PICKER), self.heard("남은 판을 구경")), ([rules.GONE, rules.PLAY], [], {5}))
        W.leave(5)
        self.run_for(4)
        self.assertEqual(len([1 for _t, _p, text in W.log if color in text]), 4)
        W.leave(1)
        W.leave(3)
        self.finish([8])

    def test_leaver_is_told_once(self):
        for gone in (1, 4, 7, 8):
            here = [1, 2, 4, 7, 8]
            W = self.begin(here)
            self.until(self.D.release + 8)
            W.leave(gone)
            self.run_for(5)
            color = self.D.d["text"]["colors"][gone - 1]
            self.assertEqual(sorted(p for _t, p, text in W.log if color in text), [p for p in here if p != gone])
            self.assertEqual(self.same("phase", f"seat{gone}"), [rules.PLAY, rules.GONE])

    def test_lock_outlives_its_buyer(self):
        """술래가 물건을 막고 나가도 그 물건은 막힌 채이고, 남은 술래의 값은 오른 채다."""
        W = self.begin([1, 2, 7, 8])
        self.run_for(3)
        block = next(g for g in self.D.goods["tagger"] if g["kind"] == "lock")
        at = next(i for i, g in enumerate(self.D.goods["citizen"]) if g["id"] == "gun")
        self.buy(7, "tagger", "lock")
        self.to(W.mine(7, block["show"])[0], f"citizen stand {at}")
        self.run_for(2)
        W.leave(7)
        self.run_for(3)
        self.assertEqual((self.same("locks"), self.stand("citizen", "gun"), self.heard("영영")), ([1], False, {1, 2, 7, 8}))
        W.ore[8] = block["price"] + block["rise"] - 40
        self.to(W.mine(8, PICKER)[0], f"tagger {self.D.goods['tagger'].index(block)}")
        W.advance()
        self.assertFalse(W.mine(8, block["show"]))

    def test_any_seats_any_leaving(self):
        """아무 자리나 비우고 아무 때나 나가게 해도 멈추지 않고, 남은 사람이 모두 같은 바퀴에 옳게 끝난다."""
        for seed in range(150):
            rng = random.Random(seed)
            here = sorted(rng.sample(range(1, 9), rng.randint(2, 8)))
            W = self.begin(here)
            for _ in range(200):
                if W.result or not W.here:
                    break
                W.advance()
                self.assertIn(len(W.result), (0, len(W.here)), (seed, W.result))
                phase = self.same("phase")[0] if W.here else None
                if phase == rules.PLAY and W.here and rng.random() < .06:
                    p = rng.choice(sorted(W.here))
                    W.leave(p) if rng.random() < .6 else self.kill(p, CIV if p < 7 else HERO)
            if not W.here:
                continue
            cits, tags = (any(W.mine(p, k) for p in r) for k, r in ((CIV, range(1, 7)), (HERO, (7, 8))))
            if W.result:
                side = lambda p: "Victory" if (p < 7) == (self.same("phase")[0] == rules.KILL) else "Defeat"
                self.assertEqual(W.result, dict.fromkeys(W.here, "Victory") if self.same("phase")[0] == rules.ALONE else {p: side(p) for p in W.here}, (seed, here))
            else:
                self.assertTrue(cits and tags, (seed, here))                  # 안 끝났으면 두 편이 다 살아 있다

    def test_ways_that_need_shared_values(self):
        """시계, 잠깐 막기, 상점 잠그기, 두 배, 되살아나기, 멈춤, 훔쳐보기도 컴퓨터 없이 돈다."""
        W = self.begin([2, 7], change=timed)
        self.run_for(3)
        self.buy(7, "tagger", "lock")
        self.assertGreater(self.same("lock0", slack=1)[0], 20)
        self.buy(2, "citizen", "jam")
        kid = next(g for g in self.D.goods["tagger"] if g["kind"] == "unit")
        self.buy(7, "tagger", "unit")
        self.assertFalse(W.mine(7, kid["unit"]))
        self.run_for(cycles(60) + 3)
        self.assertEqual(self.same("lock0", "jam"), [0, 0])
        self.until(25 * 60 - 20)
        self.assertEqual(W.result, {})
        self.until(25 * 60)
        self.finish([2], [7])
        for n, here in enumerate(([1, 7], [6, 8], [3, 5, 7])):
            W = self.begin(here, change=lambda d: (d["rules"].update(back={"citizen": {"times": 1, "after": 10}, "tagger": {"times": 1, "after": 10}}), d["text"]["messages"].update(WORDS)))
            self.until(self.D.release + 8)
            self.kill(here[0], CIV)
            for p in here[1:-1]:
                self.kill(p, CIV)
            self.run_for(4)
            self.assertEqual(self.same("phase"), [rules.PLAY])
            self.run_for(cycles(10) + 2)
            self.assertEqual(len(W.mine(here[0], CIV)), 1)
            self.kill(here[-1], HERO)
            self.run_for(cycles(10) + 6)
            self.assertEqual((self.same("phase"), len(W.mine(here[-1], HERO))), ([rules.PLAY], 1))
            self.kill(here[-1], HERO)
            self.finish(here[:-1], here[-1:])
        W = self.begin([1, 8], change=lambda d: (add("citizen", kind="freeze", seconds=10)(d), d["events"].append({"at": "+5:00", "kind": "double", "seconds": 20, "say": "@두 배"})))
        self.until(self.D.release + 5)
        hero = W.mine(8, HERO)[0]
        self.to(hero, "pad 0")
        self.buy(1, "citizen", "freeze")
        hero.x += 300
        W.advance()
        self.assertTrue(W.inbox(hero, "pad 0"))
        self.until(306)
        self.assertGreater(self.same("rush", slack=1)[0], 5)
        self.assertEqual(sorted(p for _t, p, text in W.log if "두 배" in text), [1, 8])


def good(d, key):
    """설계에서 그 id 의 물건."""
    return next(g for rows in d["goods"].values() for g in rows if g["id"] == key)


def swap_infantry(d):
    """파이어뱃이 벙커에 숨고, 벌처로 고르고, 나는 표를 옮긴다. 길막, 포탈, 장식, 부술 것도 표에 없던 것이다."""
    d["concept"] += " (유닛 바꿈 1)"
    d["people"]["civilian"].update(unit="Terran Firebat", name="불꽃 시민")
    d["people"]["picker"].update(unit="Terran Vulture")
    d["people"]["tagger"].update(unit="Zerg Ultralisk")
    d["upgrades"]["tagger"] = [{"kind": "저그 근접 무기", "name": "주먹 단련", "price": 120, "step": 20}]
    good(d, "lock").update(show="Zerg Scourge")
    good(d, "raze").update(show="Terran Goliath")
    good(d, "crab").update(unit="Edmund Duke (Tank Mode)", name="공작 탱크")
    d["barrier_kinds"][1].update(unit="Protoss Temple")
    for p in d["portals"][2:]:
        p.update(unit="Protoss Stargate")
    for r in d["loot"]:
        if r["how"] == "break":
            r.update(unit="Protoss Photon Cannon")
    d["scenery"] = [{"unit": "Protoss Robotics Facility", "at": [60, 42], "name": "낡은 공장"}]


def swap_zerg(d):
    """해처리 곁에 숨고, 나는 술래가 쫓아오고, 러커와 리버를 판다. 공중 공방업도 연다."""
    d["concept"] += " (유닛 바꿈 2)"
    d["people"]["shelter"].update(unit="Zerg Hatchery")
    d["people"]["builder"].update(unit="Zerg Drone")
    d["people"]["civilian"].update(unit="Zerg Hydralisk", name="꼬마")
    d["people"]["tagger"].update(unit="Protoss Scout", bonus=2)
    d["homes"] = [[43, 70], [49, 70], [43, 75], [49, 75], [55, 75]]
    d["ground"]["areas"][0] = [39, 62, 20, 17]
    for p, r in zip(d["pads"], [[42, 63, 7, 5], [52, 63, 7, 5], *[[x, y, 7, 5] for x, y, _w, _h in (q["rect"] for q in d["pads"][2:10])]]):
        p["rect"] = r
    d["gate"] = [55, 70]
    d["upgrades"] = {"citizen": [{"kind": "함선 무기", "name": "연줄 손질", "price": 100, "step": 20}, {"kind": "함선 방어", "name": "연줄 손질", "price": 100, "step": 20}],
                     "tagger": [{"kind": "프로토스 공중 무기", "name": "부리 갈기", "price": 120, "step": 20}]}
    d["combos"] = {}
    good(d, "sling").update(unit="Zerg Lurker", name="가시")
    good(d, "mg").update(unit="Protoss Reaver", name="눈덩이")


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
        self.bad(lambda d: d["rules"].update(timeout="citizen"), "limit 도 있어야")
        self.bad(lambda d: d["events"][0].update(at="14:00"), '"+14:00"')
        self.bad(lambda d: d["rules"].update(release="1:00"), '"+1:00"')
        self.bad(lambda d: next(g for g in d["goods"]["citizen"] if g["kind"] == "guard").update(times=2), "times 를 빼세요")
        self.bad(lambda d: next(g for g in d["goods"]["tagger"] if g["kind"] == "lock").update(show="Protoss Probe"), "일꾼이라 진열한")
        self.bad(lambda d: d["upgrades"].update(tagger=[]), "raze 는")
        self.bad(lambda d: [g.pop("spells", 0) for g in d["goods"]["citizen"]], "drain 은")
        self.bad(lambda d: d["goods"]["citizen"][5].update(spells=["눈보라"]), "쓸 수 있는 마법")
        self.bad(lambda d: d["combos"]["citizen"][0].update(buy="없음"), "유닛 id 가 아닙니다")
        self.bad(lambda d: d["portals"][0].update(to=d["portals"][1]["at"]), "또 옮겨집니다")
        self.bad(lambda d: d["portals"][0].update(unit="Terran Marine"), "portals[0].unit")
        self.bad(lambda d: d["loot"][0].update(how="steal"), "loot[0].how")
        self.bad(lambda d: d["computer"]["taggers"][0].update(unit=d["people"]["tagger"]["unit"]), "유닛 종류마다 하나뿐")
        self.bad(lambda d: d["rules"].update(limit="1:00"), "rules.limit")
        self.bad(lambda d: d["sides"].update(citizens=6), "컴퓨터가 없습니다. 지우세요")
        self.bad(lambda d: d["sides"].update(citizens=6, taggers=3), "8명까지")
        self.bad(lambda d: d.pop("computer"), "빈 편은 컴퓨터가 맡습니다")
        eight = Eight.PATH
        self.bad(lambda d: d["text"].update(briefing=["시민 여섯, 술래 둘이 겨룹니다."]), "사람끼리만 하는 판", eight)
        self.bad(lambda d: d["text"]["messages"].pop("alone"), "text.messages.alone", eight)
        self.bad(lambda d: d["computer"]["taggers"][1].update({"from": 9}), "computer.taggers")
        self.bad(lambda d: d["events"].append({"at": "+0:10", "kind": "reveal", "say": "이르다"}), "풀려난 뒤")
        self.bad(lambda d: d["events"].append({"at": "+21:00", "kind": "cash", "say": "돈"}), "cash 에는")
        self.bad(lambda d: d["traps"][0].update(nook=[2, 2, 4, 4]), "술래 돈줄이 없습니다")
        self.bad(lambda d: d["rules"]["sight"].update(citizen=["shop", "all"]), "bend.sight")
        self.bad(lambda d: d["rules"]["sight"].update(tagger=[]), "상점(shop)")
        self.bad(lambda d: d["events"].append({"at": "+16:00", "kind": "crumble", "say": "무너졌습니다"}), "text.goals_citizen")       # 켜면 언제인지 시작 글과 도중에 알린다
        self.bad(lambda d: d["events"].append({"at": "+16:00", "kind": "crumble", "say": "무너졌습니다"}), "미리 알려야")
        self.bad(lambda d: d["events"][0].update(say="{막판} 남았습니다"), "crumble 을 켠 맵에서만")
        self.bad(lambda d: d["upgrades"]["tagger"][0].update(seconds=20), "bend.upgrades")
        self.bad(lambda d: d["rules"].update(goals=[{"kind": "guard"}]), "guard 에는")
        self.bad(lambda d: d["people"]["civilian"].update(unit="Zerg Zergling"), "벙커에 못 들어갑니다")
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

    def test_any_unit(self):
        """목록에 없던 유닛도 된다. 거절은 게임이 막거나 놀이가 안 되는 것만이다."""
        for change in (swap_infantry, swap_zerg):
            data = read(BASE)
            change(data)
            D = Design(data)
            self.assertEqual(plan_problems(D), [], change.__name__)
            self.assertTrue(rules.Script(D).build())
        for unit in ("Terran Marine", "Terran Medic", "Terran SCV", "Alexei Stukov (Ghost)"):      # 벙커에 들어가는 테란 보병들
            data = read(BASE)
            for side in data["goods"]:
                data["goods"][side] = [g for g in data["goods"][side] if g.get("unit") != unit]
            data["people"]["civilian"]["unit"] = unit
            self.assertFalse([why for _k, where, why in plan_problems(Design(data)) if where == "people.civilian.unit" and "벙커" in why], unit)
        hero = lambda unit: lambda d: d["people"]["tagger"].update(unit=unit)
        self.bad(hero("Infested Terran"), "한 번 때리면 죽습니다")
        self.bad(hero("Terran Valkyrie"), "땅에 있는 시민을 못 때립니다")
        self.bad(hero("Protoss Photon Cannon"), "스스로 못 움직입니다")
        self.bad(hero("Raszagal (Corsair)"), "트리거로 만들 수 없습니다")
        self.bad(hero("Protoss Dark Templar"), "늘 숨어 있어", os.path.join(EX, "ranch.json"))
        self.bad(hero("없는 유닛"), "모르는 유닛")
        self.bad(hero("Zerg Broodling"), "저절로 죽습니다")
        self.bad(lambda d: d["people"]["picker"].update(unit="Kakaru (Twilight Critter)"), "저 혼자 돌아다녀")
        self.bad(lambda d: d["people"]["picker"].update(unit="Protoss Pylon"), "못 움직여서")
        self.bad(lambda d: d["people"]["shelter"].update(unit="Zerg Sunken Colony"), "일꾼이 지을 수 없습니다")
        self.bad(lambda d: (d["people"]["shelter"].update(unit="Zerg Creep Colony"), d["people"]["builder"].update(unit="Zerg Drone")), "크립 위에만")
        self.bad(lambda d: d["barrier_kinds"][0].update(unit="Protoss Pylon"), "틈으로")
        for name, unit in (("station", "Terran Control Tower"), ("dark-store", "Terran Control Tower"), ("ranch", "Zerg Creep Colony")):      # 권하는 건물이라도 저글링이 새면 거절한다
            self.bad(lambda d: d["barrier_kinds"][0].update(unit=unit), "틈으로", os.path.join(EX, name + ".json"))
        self.bad(lambda d: d["barrier_kinds"][0].update(unit="Mineral Field (Type 1)"), "부술 수 있는")
        self.bad(lambda d: good(d, "raze").update(show="Terran Command Center"), "칸(3x2)보다")
        self.bad(lambda d: d.update(handicap=[]), "모르는 칸")

    def test_things_people_say(self):
        """NOTES.md '할 법한 말로 해 보기' 의 열 가지. 설계만 고쳐서 검사를 넘고, 봇이 한 판을 끝까지 한다."""
        good = lambda **g: {"id": "new", "name": "새 물건", "say": "샀습니다", "show": "Protoss Vespene Gas Orb Type 1", "price": 100, **g}
        gun = lambda unit, n: {"id": f"gun{n}", "kind": "unit", "unit": unit, "name": f"총 {n}", "price": 60 * n, "hp": 40 * n, "damage": 4 * n, "bonus": n, "say": "샀습니다"}

        def three(d):
            d["sides"] = {"citizens": 3, "taggers": 3}
            d["homes"], d["text"]["colors"] = d["homes"][:3], d["text"]["colors"][:6]

        def freeze(d):
            d["goods"]["citizen"].append(good(kind="freeze", seconds=10))

        def save(d):
            d["rules"].update(goals=[{"kind": "money", "side": "citizen", "amount": 1500}], limit="25:00", timeout="tagger")

        def again(d):
            d["rules"]["back"] = {"citizen": {"times": 2, "after": 30}}

        def beside(d):
            d["people"]["shelter"]["unit"] = "Terran Supply Depot"

        def horde(d):
            d["events"].append({"at": "+16:00", "kind": "horde", "good": "kid", "count": 12, "say": "졸개 떼가 옵니다"})

        def square(d):
            d["ground"]["rect"] = d["ground"].pop("areas")

        def monster(d):
            d["people"]["tagger"]["unit"] = "Torrasque (Ultralisk)"
            d["upgrades"]["citizen"].append({"kind": "보병 방어", "name": d["upgrades"]["citizen"][0]["name"], "price": 90, "step": 20})

        def guns(d):
            units = "Terran Marine", "Terran Firebat", "Terran Ghost", "Gui Montag (Firebat)", "Jim Raynor (Marine)"
            d["goods"]["citizen"] = [gun(u, n) for n, u in enumerate(units, 1)]
            d["goods"]["tagger"] = [g for g in d["goods"]["tagger"] if g["kind"] not in ("lock", "raze", "drain")]
            d.pop("combos")
            d["computer"]["guards"] = [{"at": "+5:00", "good": "gun1", "count": 6}]
            d["people"].pop("builder")
            d["bend"] = {"goods": "막기 같은 건 빼고 총만 다섯 가지 팔아 줘"}

        def falls(d, soon="+16:00", at="+17:00"):
            d["events"] += [{"at": soon, "kind": "say", "say": "시작하고 {막판}에 벙커가 무너집니다"}, {"at": at, "kind": "crumble", "say": "벙커가 모두 무너졌습니다"}]
            for key in ("goals_citizen", "goals_tagger"):
                d["text"][key] += "|시작하고 {막판}에 벙커가 모두 무너집니다"

        def short(d):
            d["aim"].update(level="아주 어려움", minutes=[2, 5])
            d["rules"].update(limit="7:00", release="6:30", timeout="citizen")
            d["events"] = []
            falls(d, "4:00", "3:00")
            for key in ("waves", "guards"):
                d["computer"][key] = [{**w, "at": f"{5 - i}:00"} for i, w in enumerate(d["computer"][key][:4])]

        def clocked(d):
            timed(d)
            d["text"]["messages"].update({k: v.strip("@") for k, v in WORDS.items()})

        for change in (three, freeze, save, again, beside, horde, square, monster, guns, falls, short, clocked):
            data = read(BASE)
            data["text"]["messages"].update({k: v.strip("@") for k, v in WORDS.items()})
            change(data)
            D = Design(data)
            self.assertEqual(plan_problems(D), [], change.__name__)
            A = play.Arena(D, STATS)
            for c, t in ((D.C, D.T), (1, 0), (0, 1)):
                self.assertNotEqual(play.game(A, c, t, 1)["end"], "안 끝남", (change.__name__, c, t))

    def test_upgrades_finish_at_once(self):
        """시간을 안 적으면 1초 안에 끝난다. 까닭을 적으면 오래 걸리게도 된다."""
        for path in DESIGNS:
            D = Design(read(path))
            self.assertTrue(all(0 < D.wait(u) * .042 < 1 for rows in D.d["upgrades"].values() for u in rows), path)
        data = read(BASE)
        data["upgrades"]["tagger"][0]["seconds"] = 20
        data["bend"] = {"upgrades": "오래 수련해야 세지는 술래로 해 달라고 했다"}
        D = Design(data)
        self.assertEqual((plan_problems(D), D.wait(data["upgrades"]["tagger"][0])), ([], 476))

    def test_levels(self):
        """안 적으면 0단계에서 255단계까지다. 낮추거나 높여 시작하려면 까닭을 적는다. 적으면 그대로 나온다."""
        for path in DESIGNS:
            D = Design(read(path))
            self.assertEqual({(u.get("start", 0), D.most(u)) for rows in D.d["upgrades"].values() for u in rows}, {(0, 255)}, path)
        self.bad(lambda d: d["upgrades"]["citizen"][0].update(levels=20), "상대 편의 힘으로 맞추세요")
        self.bad(lambda d: d["upgrades"]["citizen"][0].update(start=3), "상대 편의 힘으로 맞추세요")
        self.bad(lambda d: d["upgrades"]["citizen"][0].update(step=300), "65535")
        data = read(BASE)
        data["upgrades"]["citizen"][0].update(levels=20, start=2)
        data["bend"] = {"levels": "업글은 2에서 시작해서 20까지만"}
        D = Design(data)
        self.assertEqual((plan_problems(D), D.most(data["upgrades"]["citizen"][0])), ([], 20))
        W = play.Arena(D, STATS).world([1, 6], random.Random(1))
        self.assertEqual((W.level[1][7], W.level[6][13]), (2, 0))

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
        data["events"] += [{"at": "+20:00", "kind": "say", "say": f"{n}번째 소식"} for n in range(60)]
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
        data["upgrades"]["citizen"][0].update(levels=20, start=2)               # 저장한 맵의 단계를 recipe 가 다시 읽어 견준다
        data["bend"] = {"levels": "업글은 2에서 시작해서 20까지만"}
        gun.update(unit=next(u for u in ("Samir Duran (Ghost)", "Alexei Stukov (Ghost)") if u not in used), name="바꾼 총")
        big = next(g for g in data["goods"]["citizen"] if g["id"] == "mg")
        big.update(unit="Terran Goliath", name="바꾼 로봇", bonus=0)          # 무기가 포탑에 달린 유닛
        next(g for g in data["goods"]["citizen"] if g.get("unit") == "Magellan (Science Vessel)").update(unit="Protoss Carrier", damage=5, hangar=3, spells=[], energy=100)      # 안에 든 것이 싸우는 유닛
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

    def test_any_unit_map(self):
        """목록에 없던 유닛으로 맵을 만들고, 저장본을 다시 읽어 그 유닛이 놓였는지 본다."""
        seen = []
        real = recipe.Builder.saved_problems

        def spy(b):
            with tempfile.TemporaryDirectory() as tmp:
                seen.append(b.c.run("unit", "list", b.c.path) + b.c.run("upgrade", "get", b.c.path, "9") + b.c.trigger_text())
            return real(b)
        recipe.Builder.saved_problems = spy
        try:
            for change, units in ((swap_infantry, ("Terran Firebat", "Terran Vulture", "Zerg Ultralisk", "Zerg Scourge", "Terran Goliath", "Protoss Temple", "Protoss Stargate", "Protoss Photon Cannon",
                                                   "Protoss Robotics Facility", '"Current Player", "Zerg Scourge", "citizen yard", Exactly, 0')),
                                  (swap_zerg, ("Zerg Hatchery", "Zerg Hydralisk", "Protoss Scout", "Protoss Cybernetics Core", "최대 255", 'Modify Unit Hanger Count("Current Player", "Protoss Reaver", 5', '"Protoss Scout", "lair", Exactly, 0'))):
                data = read(BASE)
                change(data)
                bad, ok = self.make_free(data)
                self.assertEqual((bad, ok), ([], True), change.__name__)
                for unit in units:
                    self.assertIn(unit, seen[-1], change.__name__)
        finally:
            recipe.Builder.saved_problems = real

    def test_square_ground(self):
        """네모로 깐 땅은 적은 칸 그대로 나오고 벽으로 새지 않는다. 방어 업그레이드와 세 번째 컴퓨터 술래를 더해도 통과한다."""
        data = read(os.path.join(EX, "dark-store.json"))
        data["upgrades"]["citizen"].append({"kind": "보병 방어", "name": data["upgrades"]["citizen"][0]["name"], "price": 90, "step": 20})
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
