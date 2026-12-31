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
from design import BUNKER, CIVILIAN, CYCLE, PICKER, Design, Refused, copy_problems, plan_problems, read  # noqa: E402

EX = os.path.join(HERE, "examples")
DESIGNS = [os.path.join(EX, n) for n in sorted(os.listdir(EX)) if n.endswith(".json")]
STATS = play.load_stats()
VAR = rules.VAR


class Table(unittest.TestCase):
    """설계의 네모를 땅으로 보고 트리거를 손으로 한 바퀴씩 돌린다."""

    def start(self, here, path=DESIGNS[0], change=None):
        data = read(path)
        if change:
            change(data)
        self.D = Design(data)
        self.A = play.Arena(self.D, STATS)
        self.W = self.A.world(here, random.Random(3), [])
        self.W.fight = lambda frames: None              # 싸움과 걷기는 멈추고 규칙만 본다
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

    def said(self, key):
        """그 글을 본 사람들."""
        want = re.sub(r"\\x..|\{[^}]*\}.*", "", rules.rich(self.D.words[key], **self.D.values(), 돈="{", 값="{", 색="{", 물건="{") if "{돈}" not in self.D.words[key] and "{값}" not in self.D.words[key]
                      and "{색}" not in self.D.words[key] and "{물건}" not in self.D.words[key] else "")
        return {p for _t, p, text in self.W.log if want and want in text}

    def buy(self, p, side, kind, target=None):
        i = next(i for i, g in enumerate(self.D.goods[side]) if g["kind"] == kind and (target is None or g.get("target") == target))
        self.to(self.W.mine(p, PICKER)[0], f"{side} {i}")
        self.W.advance()
        return self.D.goods[side][i]


class Rules(Table):
    def test_empty_seats(self):
        W = self.start([2, 6])
        self.run_for(3)
        self.assertEqual({u.own for u in W.units if u.own <= 8}, {2, 6})
        self.assertEqual(W.deaths[8, VAR["mode"]], rules.BOTH)

    def test_computer_becomes_tagger(self):
        for n in (1, 3, 4, 5):
            W = self.start(list(range(1, n + 1)))
            self.run_for(2)
            self.assertEqual(W.deaths[8, VAR["mode"]], rules.PC_TAGS)
            self.assertFalse([u for u in W.units if u.own == 8])
            self.until(self.D.release - 6)
            want = 1 if n < 4 else 2                                          # 시민 셋에 술래 하나꼴
            self.assertEqual(len([u for u in W.units if u.own == 8]), want)
            self.assertEqual(W.deaths[8, VAR["phase"]], rules.PLAY)           # 술래가 생기기 전에 끝나 버리지 않는다
            self.until(play.rules.ticks(self.D.d["computer"]["waves"][-1]["at"]) - 3)
            herd = sum(w["counts"][n - 1] for w in self.D.d["computer"]["waves"])
            self.assertEqual(len([u for u in W.units if u.own == 8]), want + herd)

    def test_computer_keeps_thinking(self):
        W = self.start([1])
        self.until(self.D.release - 6)
        seen = set()
        for i in range(60):
            W.mine(1, CIVILIAN)[0].x += 40 if i < 30 else -40
            W.advance()
            seen |= {u.goal for u in W.units if u.own == 8}
        self.assertGreater(len(seen), 3)

    def test_computer_becomes_citizens(self):
        for tags in ([6], [6, 7]):
            W = self.start(tags)
            self.run_for(3)
            self.assertEqual(len(W.mine(8, CIVILIAN)), self.D.d["computer"]["lives"][len(tags) - 1])
            self.assertTrue(all(any(W.inbox(c, f"pad {i}") for i, p in enumerate(self.D.pads) if p["side"] == "citizen") for c in W.mine(8, CIVILIAN)))
            hero, civ = W.mine(6, self.D.people["tagger"]["unit"])[0], W.mine(8, CIVILIAN)[0]
            hero.x, hero.y = civ.x, civ.y
            W.advance()
            self.assertIsNotNone(civ.goal)                                    # 술래가 오면 달아난다
            for c in list(W.mine(8, CIVILIAN)):
                W.drop(c)
            W.advance()
            self.run_for(3)
            self.assertFalse(W.mine(8, CIVILIAN))                             # 다 잡으면 다시 나오지 않는다
            self.assertEqual({W.result.get(p) for p in tags}, {"Victory"})

    def test_income(self):
        W = self.start([1, 6], change=lambda d: [r.update(citizen=0, tagger=0, citizen_pay=0, tagger_pay=0) for r in d["handicap"]])
        self.run_for(2)
        i, pad = next((i, p) for i, p in enumerate(self.D.pads) if p["side"] == "citizen" and p["grade"] == 1)
        civs, base, pay = W.mine(1, CIVILIAN), self.D.d["numbers"]["base"]["citizen"], self.D.pad_pay(pad)
        for c in civs:
            self.to(c, f"pad {i}")
        was = W.ore[1]
        W.advance()
        self.assertEqual(W.ore[1] - was, base + pay)                          # 둘이 서도 한 번만 들어온다
        b = W.mine(1, BUNKER)[0]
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
        mine, other = W.mine(1, BUNKER)[0], W.mine(2, BUNKER)[0]
        for c in list(W.mine(2, CIVILIAN))[:1]:
            W.drop(c)
        for b in (mine, other):
            b.hp = 5
        self.run_for(int(self.D.people["bunker"]["heals"] / CYCLE) + 2)
        self.assertEqual((mine.hp, other.hp), (mine.max, other.max))          # 시민이 하나라도 살아 있으면 다 낫는다

    def test_shop(self):
        W = self.start([1, 6])
        self.run_for(2)
        W.ore[1] = 0
        self.buy(1, "citizen", "unit")
        gun = next(g for g in self.D.goods["citizen"] if g["kind"] == "unit")
        self.assertEqual(len(W.mine(1, gun["unit"])), 0)
        self.assertTrue(W.inbox(W.mine(1, PICKER)[0], "citizen wait"))        # 못 사도 고르는 유닛은 돌아온다
        W.ore[1] = 1000
        g = self.buy(1, "citizen", "unit")
        self.assertEqual(len(W.mine(1, g["unit"])), g.get("count", 1))
        self.assertLessEqual(W.ore[1], 1000 - g["price"] + 20)
        life = next(g for g in self.D.goods["citizen"] if g["kind"] == "life")
        for _ in range(8):
            W.ore[1] = 9999
            self.buy(1, "citizen", "life")
        self.assertEqual(len(W.mine(1, CIVILIAN)), life["limit"])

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
        self.assertEqual(W.deaths[8, VAR["lock0"]], 0)                     # 튕겨 냈다. 돈은 나갔다
        self.assertLess(W.ore[6], 9999 - lock["price"] + 20)
        W.ore[1] = W.ore[6] = 9999
        self.buy(1, "citizen", "jam")
        kid = next(g for g in self.D.goods["tagger"] if g["kind"] == "unit")
        self.buy(6, "tagger", "unit")
        self.assertEqual(len(W.mine(6, kid["unit"])), 0)

    def test_trap(self):
        W = self.start([1, 6])
        self.run_for(2)
        hero = W.mine(6, self.D.people["tagger"]["unit"])[0]
        self.to(hero, "nook 0")
        W.ore[6] = 500
        W.advance()
        self.assertEqual(hero.hp, hero.max)                                   # 벙커가 없으면 아무 일 없다
        self.to(W.mine(1, BUNKER)[0], "mouth 0")
        W.advance()
        self.assertAlmostEqual(hero.hp, hero.max * self.D.d["numbers"]["trap_left"] / 100)
        self.assertLess(W.ore[6], 30)
        hero.hp = hero.max
        self.run_for(3)
        self.assertEqual(hero.hp, hero.max)                                   # 술래마다 한 번뿐이다

    def test_out_and_leave(self):
        W = self.start([1, 2, 6])
        self.run_for(2)
        for c in list(W.mine(1, CIVILIAN)):
            W.drop(c)
        W.advance()
        self.assertEqual(W.deaths[8, VAR["seat1"]], rules.GONE)
        self.assertFalse(W.mine(1, PICKER))
        self.assertEqual(W.deaths[8, VAR["phase"]], rules.PLAY)               # 한 사람이 남아서 계속한다
        self.run_for(3)
        self.assertEqual({p for _t, p, text in W.log if self.D.d["text"]["colors"][0] in text}, {1, 2, 6})
        W.leave(2)
        self.run_for(3)
        self.assertEqual(W.deaths[8, VAR["phase"]], rules.CATCH)

    def test_any_seat_alone(self):
        """혼자서는 어느 자리에 앉아도 시작하고, 이기고 질 수 있다."""
        hero = Design(read(DESIGNS[0])).people["tagger"]["unit"]
        for p in range(1, 8):
            unit = CIVILIAN if p <= 5 else hero
            for good in (True, False):
                W = self.start([p])
                self.until(self.D.release - 8)
                self.assertEqual(W.deaths[8, VAR["phase"]], rules.PLAY)
                for u in [u for u in W.units if (u.own == 8 if good else u.own == p and u.kind == unit)]:
                    W.drop(u)
                self.run_for(4)
                self.assertEqual(W.result.get(p), "Victory" if good else "Defeat", (p, good))

    def test_someone_leaves(self):
        """나간 사람 때문에 남은 사람이 지거나 멈추지 않고, 나갔다고 모두에게 알린다."""
        for here, gone, phase in (([1, 3, 6, 7], 1, rules.PLAY), ([2, 4, 5, 7], 4, rules.PLAY), ([2, 3, 6, 7], 6, rules.PLAY), ([3, 6], 6, rules.KILL), ([3, 7], 3, rules.CATCH), ([2, 3], 2, rules.PLAY)):
            W = self.start(here)
            self.until(self.D.release - 8)
            W.leave(gone)
            self.run_for(4)
            self.assertEqual(W.deaths[8, VAR["phase"]], phase, (here, gone))
            color = self.D.d["text"]["colors"][gone - 1]
            self.assertEqual({p for _t, p, text in W.log if color in text}, {p for p in here if p != gone}, (here, gone))
            if phase == rules.PLAY:                  # 남은 사람은 그대로 벌고, 끝까지 간다
                p = next(p for p in here if p != gone)
                was = W.ore[p]
                self.run_for(3)
                self.assertGreater(W.ore[p], was)
                self.until(0)
                self.run_for(4)
                self.assertTrue(all(W.result.get(p) for p in here if p != gone))
            else:
                self.assertEqual({W.result.get(p) for p in here if p != gone}, {"Victory"})

    def test_writes_only_to_living_seats(self):
        """죽음 수를 적는 칸은 트리거를 도는 본인과 컴퓨터(P8)뿐이다. 빈자리와 나간 사람 칸에는 게임이 안 적는다."""
        for path in DESIGNS:
            for who, _conds, acts, _keep in play.parse(rules.Script(Design(read(path))).build()):
                for name, a in acts:
                    if name in ("Set Deaths", "Create Unit"):
                        self.assertIn(a[0], ("Current Player", rules.PC))
                    if name in ("Kill Unit", "Remove Unit"):
                        self.assertNotEqual(a[0], rules.NEUTRAL)

    def test_crumble(self):
        W = self.start([1, 6])
        self.until(self.D.crumble - 3)
        self.assertFalse(W.mine(1, BUNKER))
        W.make(BUNKER, 1, 500, 500)
        self.run_for(2)
        self.assertFalse(W.mine(1, BUNKER))
        self.assertTrue(W.mine(1, CIVILIAN))

    def test_endings(self):
        def kill(p, kind):
            for u in list(self.W.mine(p, kind)):
                self.W.drop(u)
        hero = Design(read(DESIGNS[0])).people["tagger"]["unit"]
        for p, kind, good in ((6, hero, [1]), (1, CIVILIAN, [6]), (None, None, [1])):
            W = self.start([1, 6])
            self.until(self.D.release - 8)
            if p:
                kill(p, kind)
                self.run_for(4)
            else:
                self.until(0)
                self.run_for(4)
            self.assertEqual({q: W.result.get(q) for q in (1, 6)}, {q: "Victory" if q in good else "Defeat" for q in (1, 6)})

    def test_handicap(self):
        for r in read(DESIGNS[0])["handicap"]:
            here = list(range(1, r["citizens"] + 1)) + [6, 7][:r["taggers"]]
            W = self.start(here)
            self.run_for(1)
            W.advance()
            for p in here:
                side = "citizen" if p <= 5 else "tagger"
                self.assertGreaterEqual(W.ore[p], r[side])
                self.assertLessEqual(W.ore[p], r[side] + 40 + 2 * r.get(side + "_pay", 0))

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
    def bad(self, change, word, path=DESIGNS[0]):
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
        self.bad(lambda d: d.pop("traps"), "빠졌습니다")
        self.bad(lambda d: d.update(trap=1), "모르는 칸")
        self.bad(lambda d: d["people"]["tagger"].update(unit="Zerg Zergling"), "쓸 수 없습니다")
        self.bad(lambda d: d["people"]["picker"] and d["computer"]["taggers"][0].update(unit=d["people"]["tagger"]["unit"]), "유닛 종류마다 하나뿐")
        self.bad(lambda d: d["handicap"].pop(), "빠진 줄")
        self.bad(lambda d: d["numbers"].update(limit="6:00"), "numbers.limit")
        self.bad(lambda d: next(r for r in d["handicap"] if (r["citizens"], r["taggers"]) == (1, 0)).update(citizen=100), "아무것도 주지 말고")
        self.bad(lambda d: next(r for r in d["handicap"] if (r["citizens"], r["taggers"]) == (2, 2)).update(citizen=900), "시작할 때")
        self.bad(lambda d: d["computer"]["taggers"][1].update({"from": 2}), "시민 셋에 하나꼴")
        self.bad(lambda d: d["numbers"].update(crumble="1:00"), "numbers.crumble")
        self.bad(lambda d: d["goods"]["tagger"].__delitem__(slice(5, None)), "서로 방해하는 물건")
        self.bad(lambda d: [b.pop("opens", None) for b in d["barriers"]], "opens")
        self.bad(lambda d: d["traps"][0].update(nook=[2, 2, 4, 4]), "술래 돈줄이 없습니다")
        self.bad(lambda d: d["text"]["messages"].update(caught="{빨강}잡혔습니다"), "{색}")
        self.bad(lambda d: d["text"]["messages"].update(trap="등신 같은 술래"), "욕이나 비하")
        self.bad(lambda d: d["text"]["messages"].update(out=" "), "비었습니다")
        self.bad(lambda d: d["text"].update(goals_tagger="술래가 할 일|시민을 모두 잡으세요"), "색이 없습니다")
        self.bad(lambda d: d["homes"].__setitem__(1, [d["homes"][0][0] + 3, d["homes"][0][1]]), "너무 붙었습니다")
        self.bad(lambda d: d.update(scenery=[{"unit": "Terran Marine", "at": [5, 5], "name": "병사"}]), "scenery[0]")

    def test_flipped_example_is_a_copy(self):
        data = read(DESIGNS[0])
        w = data["size"][0]
        data["ground"]["areas"] = [[w - x - p, y, p, q] for x, y, p, q in data["ground"]["areas"]]
        found = copy_problems(Design(data), None)
        self.assertTrue({"ground.areas", "text", "goods, people"} <= {where for _k, where, _w in found})

    def judge(self, change):
        data = read(DESIGNS[0])
        change(data)
        D = Design(data)
        walk = {(x + i, y + j) for x, y, w, h in data["ground"]["areas"] for i in range(w) for j in range(h)}
        return recipe.judge(D, STATS, walk, 1, 5, [(5, 2)], False)[1]

    def test_too_easy_and_impossible(self):
        weak = self.judge(lambda d: d["people"]["tagger"].update(hp=250, shields=0))
        self.assertTrue([1 for k, _w, why in weak if k == "균형" and "술래" in why], weak)
        strong = self.judge(lambda d: d["people"]["tagger"].update(hp=60000, damage=90))
        self.assertTrue([1 for k, _w, why in strong if k == "균형" and "시민" in why], strong)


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
        data = read(DESIGNS[0])
        data["concept"] += " (바꿈)"
        used = {g.get("unit") for g in data["goods"]["citizen"]}
        gun = next(g for g in data["goods"]["citizen"] if g["kind"] == "unit")
        gun.update(unit=next(u for u in ("Samir Duran (Ghost)", "Alexei Stukov (Ghost)") if u not in used), name="바꾼 총")
        big = [g for g in data["goods"]["citizen"] if g["kind"] == "unit"][-1]
        big.update(unit="Terran Goliath", name="바꾼 로봇", bonus=0)          # 무기가 포탑에 달린 유닛
        self.assertGreater(STATS["Terran Goliath"]["ground_cooldown"], 0)
        # 예시를 조금 고친 것이라 베낌으로 거절되지만, 지형과 저장은 따로 본다
        real = recipe.copy_problems
        recipe.copy_problems = lambda *_a: []
        try:
            bad, ok = self.make(data, "--extra-triggers", os.path.join(EX, "extra-gift.txt"))
        finally:
            recipe.copy_problems = real
        self.assertEqual((bad, ok), ([], True))

    def test_cut_road_and_leaking_door(self):
        data = read(DESIGNS[0])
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
