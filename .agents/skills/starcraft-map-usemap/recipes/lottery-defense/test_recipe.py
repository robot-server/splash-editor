#!/usr/bin/env python3
"""lottery-defense 검사. 원본 맵은 필요 없고 SPLASH_CLI 와 SC_INSTALL 이 있어야 돈다.

    python3 test_recipe.py RuleTest    # 규칙: 트리거를 읽어 돌리는 작은 해석기
    python3 test_recipe.py GateTest    # 망친 설계가 거절되는지 (값·글·지형)
    python3 test_recipe.py BalanceTest # 난이도가 어긋난 설계가 거절되는지
    python3 test_recipe.py MapTest     # 맵을 실제로 만들어 다시 읽기

해석기는 게임 엔진이 아니다. 유닛이 걷고 부딪치고 쏘는 것은 흉내 내지 않는다.
"""
import argparse
import collections
import copy
import glob
import json
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import balance  # noqa: E402
import design  # noqa: E402
import land  # noqa: E402
import recipe  # noqa: E402
import rules  # noqa: E402

READY = bool(os.environ.get("SPLASH_CLI") and os.environ.get("SC_INSTALL"))
FOE = "Player 7"
DESIGNS = sorted(glob.glob(os.path.join(design.HERE, "examples", "*", "design.json")))
SNOW = os.path.join(design.HERE, "examples", "snow-hill", "design.json")      # 망가뜨리거나 바꿔 보는 검사의 바탕


def load(path=SNOW, *argv):
    ap = argparse.ArgumentParser()
    design.add_options(ap)
    return design.load(ap.parse_args(["--design", path, *argv]))


def extra(c, name):
    path = os.path.join(design.HERE, "examples", "extras", name)
    return recipe.load_extra(c, path + ".txt", path + ".json")


def broken(change, path=SNOW):
    d = copy.deepcopy(load(path).d)
    change(d)
    return d


def inside(at, where):
    return where in ("Anywhere", at)


class World:
    """트리거를 플레이어 차례로, 위에서 아래로 돌린다. 앉은 사람만 돈다."""

    def __init__(self, c, seated=(1,), seed=0, extra=()):
        self.c, self.rng = c, random.Random(seed)
        self.units, self.deaths = collections.Counter(), collections.Counter()
        self.gas, self.ore, self.score = collections.Counter(), collections.Counter(), collections.Counter()
        self.switch, self.timer = {}, 0
        self.said, self.ended = collections.defaultdict(list), {}
        self.players = [f"Player {p}" for p in (*seated, 7, 8)]
        self.mine = {me: [] for me in self.players}
        for t in [*rules.triggers(c), *extra]:
            head, conds, acts = re.fullmatch(r"Trigger\((.*?)\)\{\nConditions:\n(.*?)\nActions:\n(.*)\}", t, re.S).groups()
            conds, acts = self.calls(conds), self.calls(acts)
            for me in re.findall(r'"([^"]+)"', head):
                if me in self.mine:                             # Current Player 는 여기서 한 번만 바꿔 둔다
                    own = [[(name, [me if x == "Current Player" else x for x in a]) for name, a in part] for part in (conds, acts)]
                    self.mine[me].append((*own, any(name == "Preserve Trigger" for name, _ in acts)))

    @staticmethod
    def calls(text):
        return [(name, [a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,]+', args) if a.strip()])
                for name, args in re.findall(r"^\t([\w ]+)\((.*?)\);$", text, re.S | re.M)]

    def count(self, who, unit, where="Anywhere"):
        return sum(n for (o, u, at), n in self.units.items()
                   if o == who and unit in ("Men", "Any unit", u) and inside(at, where))

    @staticmethod
    def cmp(have, how, n):
        n = int(n)
        return have >= n if how == "At least" else have <= n if how == "At most" else have == n

    def cond(self, me, name, a):
        if name == "Always":
            return True
        if name == "Bring":
            return self.cmp(self.count(*a[:3]), *a[3:])
        if name == "Accumulate":
            return self.cmp(self.gas[a[0]], a[1], a[2])
        if name == "Score":
            assert a[1] == "Kills"
            return self.cmp(self.score[a[0]], a[2], a[3])
        if name == "Deaths":
            return self.cmp(self.deaths[a[0], a[1]], a[2], a[3])
        if name == "Countdown Timer":
            return self.cmp(self.timer, *a)
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        raise AssertionError(f"모르는 조건 {name}")

    def take(self, who, unit, where, limit=None):
        """유닛을 없애고 몇 기였는지 돌려준다. 적이면 죽음 수에 센다."""
        got = 0
        for key in list(self.units):
            if key[0] == who and unit in ("Men", "Any unit", key[1]) and inside(key[2], where):
                n = self.units[key] if limit is None else min(self.units[key], limit - got)
                self.units[key] -= n
                if not self.units[key]:
                    del self.units[key]
                got += n
                if who == FOE:
                    self.deaths[FOE, key[1]] += n
        return got

    def act(self, me, name, a):
        change = lambda old, how, n: {"Set To": int(n), "Add": old + int(n), "Subtract": max(0, old - int(n))}[how]
        if name == "Create Unit":
            self.units[a[0], a[1], a[3]] += int(a[2])
        elif name == "Move Unit":
            self.units[a[0], a[1], a[4]] += self.take(a[0], a[1], a[3])
        elif name in ("Remove Unit At Location", "Kill Unit At Location"):
            self.take(a[0], a[1], a[3], None if a[2] == "All" else int(a[2]))
        elif name == "Set Resources":
            for pot in (self.gas, self.ore):
                if ("gas" if pot is self.gas else "ore") in a[3]:
                    pot[a[0]] = change(pot[a[0]], a[1], a[2])
        elif name == "Set Deaths":
            self.deaths[a[0], a[1]] = change(self.deaths[a[0], a[1]], a[2], a[3])
        elif name == "Set Countdown Timer":
            self.timer = int(a[1])
        elif name == "Set Score":
            assert a[3] == "Kills"
            self.score[a[0]] = change(self.score[a[0]], a[1], a[2])
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5
        elif name == "Display Text Message":
            self.said[me].append(a[1])
        elif name in ("Victory", "Defeat"):
            self.ended.setdefault(me, name)

    def cycle(self, n=1):
        for _ in range(n):
            for me in self.players:
                keep = []
                for t in self.mine[me]:
                    for c in t[0]:
                        if not self.cond(me, *c):
                            keep.append(t)
                            break
                    else:
                        for c in t[1]:
                            self.act(me, *c)
                        if t[2]:
                            keep.append(t)
                self.mine[me] = keep

    def walk(self, p, pad, n=1):
        """시민 n명을 비콘으로 걸어 보낸다."""
        who, unit = f"Player {p}", self.c.unit("citizen")
        assert self.units[who, unit, f"P{p} home"] >= n
        self.units[who, unit, f"P{p} home"] -= n
        self.units[who, unit, pad] += n

    def citizens(self, p=1):
        return self.count(f"Player {p}", self.c.unit("citizen"))

    def kill(self, p, n=1):
        """플레이어 p 가 적 n 마리를 잡는다. 킬 점수는 유닛마다 다르지만 0 보다 크기만 하면 된다."""
        for _ in range(n):
            self.score[f"Player {p}"] += 50
            self.cycle()

    def open_wave(self, clear=True):
        """카운트다운을 0 으로 두고 웨이브 하나를 연다. 다 나올 때까지 돌리고 나온 수를 센다."""
        self.timer = 0
        self.cycle()
        k, n = self.deaths["Player 8", rules.V_START], self.deaths["Player 8", rules.V_ROUND]
        w, out = self.c.waves[n - 1], 0
        for _ in range(self.c.total(w, k) // len(self.c.spawns) * (self.c.gap(w, k) + 1) + 10):
            if clear:
                out += self.take(FOE, w["unit"], "Anywhere")
            self.cycle()
        return out


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class RuleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = load()

    def world(self, c=None, **kw):
        w = World(c or self.c, **kw)
        w.cycle((c or self.c).d["start"]["citizens"] + 5)
        return w

    def scratch(self, w, t):
        """복권 한 장을 긁고 나온 상품 글을 돌려준다. 꽝이면 none 이다."""
        c, me = w.c, "Player 1"
        home = (me, c.unit("citizen"), "P1 home")
        for key in [k for k in w.units if k[0] == me]:
            del w.units[key]
        w.ore[me] = w.deaths[me, rules.V_POOR] = 0              # 시민이 없어 받는 1명은 따로 본다
        w.units[home] = t["cost"]
        w.walk(1, f"pad {t['id']}", t["cost"])
        w.cycle()
        self.assertEqual(w.count(me, c.unit("citizen"), f"pad {t['id']}"), 0)       # 값은 한 번만 나간다
        w.cycle(25)
        if w.ore[me]:
            return f"minerals:{w.ore[me]}"
        got = [(r, w.count(me, c.unit(r))) for r in c.units if w.count(me, c.unit(r))]
        self.assertLessEqual(len(got), 1)
        if got:
            return got[0][0] + (f"*{got[0][1]}" if got[0][1] > 1 else "")
        return f"citizens:{w.citizens()}" if w.citizens() else "none"

    def test_ticket_odds(self):
        """칸마다 적힌 확률대로 나온다. 이어진 꽝을 돌려받는 것은 따로 본다."""
        for path in DESIGNS:
            c = load(path)
            for t in c.tickets:
                w, seen = self.world(c), collections.Counter()
                for _ in range(200):
                    w.deaths["Player 1", rules.V_DRY] = 0
                    seen[self.scratch(w, t)] += 1
                self.assertEqual(set(seen), set(t["slots"]), t["id"])
                for kind, n in collections.Counter(t["slots"]).items():
                    self.assertAlmostEqual(seen[kind] / 200, n / 8, delta=.12, msg=f"{t['id']} {kind}")

    def test_blanks_in_a_row_are_paid_back(self):
        w, pity = self.world(), self.c.d["pity"]
        t = next(t for t in self.c.tickets if t["slots"].count("none") >= 3)
        row = back = 0
        for _ in range(300):
            got = self.scratch(w, t)
            row = row + 1 if got == "none" else 0
            self.assertLess(row, pity["blanks"])
            back += got == f"citizens:{pity['citizens']}"
        self.assertGreater(back, 0)

    def test_not_enough_citizens(self):
        w, t = self.world(), max(self.c.tickets, key=lambda t: t["cost"])
        have = w.citizens()
        w.walk(1, f"pad {t['id']}", t["cost"] - 1)
        w.cycle(60)
        self.assertEqual(w.citizens(), have)

    def test_income_is_your_own(self):
        """자기가 잡은 만큼 자기 시민이 온다. 한 사람 몫은 사람 수와 상관없이 비슷하다."""
        for seats in ((1,), (1, 3), tuple(range(1, self.c.players + 1))):
            w, k = self.world(seated=seats), len(seats)
            before = {p: w.citizens(p) for p in seats}
            self.assertEqual(set(before.values()), {self.c.d["start"]["citizens"]})
            w.kill(1, self.c.d["kills_per_citizen"] * 2)
            w.cycle(5)
            self.assertEqual({p: w.citizens(p) - before[p] for p in seats}, {p: 2 * (p == 1) for p in seats})
            each = sum(self.c.total(x, k) for x in self.c.waves) / k
            self.assertAlmostEqual(each / sum(self.c.total(x, 1) for x in self.c.waves), 1, delta=.35)

    def test_nobody_is_left_watching(self):
        """시민이 한 명도 없으면 정해 둔 시간 뒤에 한 명이 오고, 있으면 오지 않는다."""
        w, me, unit = self.world(seated=(1, 2)), "Player 1", self.c.unit("citizen")
        other = w.citizens(2)
        w.take(me, unit, "Anywhere")
        w.cycle(self.c.d["aid"] * design.TICK - 5)
        self.assertEqual(w.citizens(1), 0)
        w.cycle(10)
        self.assertEqual(w.citizens(1), 1)
        w.cycle(self.c.d["aid"] * design.TICK * 2)
        self.assertEqual((w.citizens(1), w.citizens(2)), (1, other))

    def finish(self, c=None, extra=(), seated=(1,)):
        c = c or self.c
        w = self.world(c, seated=seated, extra=extra)
        for i, x in enumerate(c.waves, 1):
            self.assertEqual(w.ended, {}, i)
            self.assertEqual(w.open_wave(), c.total(x, len(seated)))
            self.assertEqual(w.deaths["Player 8", rules.V_ROUND], i)
        w.timer = 0
        w.cycle(3)
        return w

    def test_holding_to_the_end_wins(self):
        for path in DESIGNS:
            c = load(path)
            for seats in ((1,), (2,), tuple(range(1, c.players + 1))):
                w = self.finish(c, seated=seats)
                self.assertEqual(w.ended, {f"Player {p}": "Victory" for p in seats})

    def test_waves_fit_their_time(self):
        """모두 앉아 적이 가장 많을 때도 제시간에 다 나오고, 걸린 시간이 난이도 셈이 쓰는 것과 같다."""
        for path in DESIGNS:
            c = load(path)
            w = self.world(c, seated=tuple(range(1, c.players + 1)))
            for x in c.waves:
                w.timer = 0
                w.cycle()
                took, out = 1, w.take(FOE, x["unit"], "Anywhere")
                while out < c.total(x, c.players):
                    w.cycle()
                    took, out = took + 1, out + w.take(FOE, x["unit"], "Anywhere")
                each, gap = c.total(x, c.players) // len(c.spawns), c.gap(x, c.players)
                self.assertEqual(took, (each - 1) * gap + 1, x["id"])
                self.assertLess(took, x["seconds"] * design.TICK, x["id"])

    def test_leftovers_do_not_stop_the_win(self):
        """원본처럼 한도 아래로만 버티면, 적이 남아 있어도 이긴다."""
        w = self.world()
        for _ in self.c.waves:
            w.open_wave()
        w.units[FOE, self.c.waves[-1]["unit"], "way 0"] = self.c.d["limit"][0] - 1
        w.timer = 0
        w.cycle(3)
        self.assertEqual(w.ended, {"Player 1": "Victory"})

    def test_pileup_loses_together(self):
        for seats in ((1,), tuple(range(1, self.c.players + 1))):
            w = self.world(seated=seats)
            limit, at = self.c.d["limit"][len(seats) - 1], (FOE, self.c.waves[0]["unit"], "way 0")
            w.units[at] = limit - 1
            w.cycle(3)
            self.assertEqual(w.ended, {})
            self.assertIn(str(limit), w.said["Player 1"][-1])               # 경고에 한도가 나온다
            w.units[at] = limit
            w.cycle(3)
            self.assertEqual(w.ended, {f"Player {p}": "Defeat" for p in seats})

    def test_one_leaves(self):
        """한 사람이 나가도 남은 사람이 끝까지 할 수 있다."""
        w = self.world(seated=(1, 2))
        for i in range(len(self.c.waves)):
            if i == 4:
                w.players.remove("Player 2")
            w.open_wave()
        w.timer = 0
        w.cycle(3)
        self.assertEqual(w.ended, {"Player 1": "Victory"})

    # -- 골격 위에 얹기 --

    def test_one_more_wave(self):
        d = copy.deepcopy(self.c.d)
        d["waves"].insert(5, {"id": "more", "unit": "Protoss Probe", "hp": d["waves"][5]["hp"], "count": 40, "seconds": 90})
        w = self.finish(design.make(d))
        self.assertEqual(w.ended, {"Player 1": "Victory"})

    def test_extras_keep_the_game(self):
        c = self.c
        boss, shop = extra(c, "bonus-boss")[0], extra(c, "sure-shop")[0]
        w = self.world(extra=boss)
        for _ in range(6):
            w.open_wave()
        have, kerrigan = w.citizens(), "Infested Kerrigan (Infested Terran)"
        self.assertEqual(w.take(FOE, kerrigan, "Anywhere"), 1)
        w.cycle(12)
        self.assertEqual(w.citizens(), have + 5)
        self.assertEqual(self.finish(extra=shop).ended, {"Player 1": "Victory"})
        w = self.world(extra=shop)
        have = w.citizens()
        w.walk(1, "sure pad", 8)
        w.cycle(3)
        self.assertEqual((w.citizens(), w.count("Player 1", c.unit("htank"))), (have - 8, 1))

    def test_clashing_extras_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for body, word in (({"locations": [{"name": "way 0", "box": [0, 0, 1, 1]}]}, "이미 있는"),
                               ({"unit_settings": [{"unit": self.c.waves[0]["unit"], "hp": 5}]}, "이미 씁니다"),
                               ({"sprites": []}, "모르는 항목")):
                path = os.path.join(tmp, "x.json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(body, f)
                with self.assertRaisesRegex(design.CliError, word):
                    recipe.load_extra(self.c, None, path)


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class GateTest(unittest.TestCase):
    """기준에 못 미치는 설계는 까닭과 함께 거절된다."""

    def why(self, change, path=SNOW):
        """값과 지형에서 거절되는 까닭. 난이도까지 재지 않아 빠르다."""
        c = design.make(broken(change, path), strict=False)
        return "\n".join([*c.bad, *([] if c.broken() else land.problems(c, land.survey(c)))])

    def refused(self, word, change, path=SNOW):
        with self.subTest(word):
            self.assertRegex(self.why(change, path), word)

    def test_no_design_tells_what_to_decide(self):
        with self.assertRaisesRegex(design.CliError, "NOTES.md(.|\n)*tickets(.|\n)*waves"):
            design.load(argparse.Namespace(design=None, theme=None, unit=[]))

    def test_core_must_stay(self):
        t = lambda d, i: next(x for x in d["tickets"] if x["id"] == i)
        self.refused("꽝 없는 유닛 복권", lambda d: t(d, "unit")["slots"].__setitem__(0, "none"))
        self.refused("미네랄 복권", lambda d: d["tickets"].remove(t(d, "ore")))
        self.refused("시민 복권", lambda d: d["tickets"].remove(t(d, "citizen")))
        self.refused("끝없이 늘어납니다", lambda d: t(d, "citizen")["slots"].__setitem__(0, "citizens:9"))
        self.refused("한 판이", lambda d: [w.update(seconds=60) for w in d["waves"]])

    def test_units_that_break_the_game(self):
        for swap, word in (("vulture=Fenix (Zealot)", "사거리"), ("w3=Protoss Dark Templar", "숨어"), ("goliath=Terran Ghost", "같은 유닛"),
                           ("zz=Terran Marine", "모르는 역할"), ("goliath=Protoss Reaver", "무기"), ("citizen=Terran Wraith", "나는"),
                           ("goliath=Zerg Lurker", "버로우")):
            with self.subTest(swap), self.assertRaisesRegex(design.CliError, word):
                load(SNOW, "--unit", swap)

    def test_bad_text(self):
        def say(d, s):
            d["theme"]["messages"]["blank"] = s
        self.refused("조사", lambda d: say(d, "시민을(를) 냅니다"))
        self.refused("빈 글", lambda d: say(d, " "))
        self.refused("쓸 수 없는 칸", lambda d: say(d, "{nothing}"))

    def test_bad_land(self):
        paint = lambda d, **kw: d["map"]["paint"].append({"wobble": 0, **kw})

        def bridge(d):                                          # 언덕을 길과 같은 높이로 밀어 버린다
            for x in d["map"]["paint"]:
                if x["shape"] == "ellipse" and abs(x["at"][0] - 32) < 9 and abs(x["at"][1] - 32) < 9 and x["terrain"].startswith("High"):
                    x["terrain"] = "Snow"
            d["map"]["doodads"] = []
        self.refused("이어집니다|걸을 수 없는", bridge)

        def cut(d):                                             # 길을 절벽 두 줄로 끊는다
            paint(d, terrain="High Snow", shape="line", points=[[32, 0], [32, 64]], width=8)
            d["map"]["doodads"] = []
        self.refused("끊긴|이어집니다", cut)
        self.refused("너무 가까워", lambda d: d["places"]["homes"].__setitem__(0, d["tickets"][0]["at"]))
        self.refused("두대드|벌판", lambda d: d["map"].update(doodads=[]))

    def test_fields_are_checked_and_explained(self):
        for word, change in (("limit: 빠졌습니다", lambda d: d.pop("limit")), ("waves\\[2\\].hp: 정수", lambda d: d["waves"][2].update(hp="1")),
                             ("tickets\\[0\\].price: 모르는 칸", lambda d: d["tickets"][0].update(price=1)),
                             ("line 에는 width", lambda d: d["map"]["paint"].append({"terrain": "Snow", "shape": "line", "points": [[1, 1], [9, 9]]}))):
            with self.subTest(word), self.assertRaisesRegex(design.CliError, word):
                design.make(broken(change))
        with open(os.path.join(design.HERE, "NOTES.md"), encoding="utf-8") as f:
            table = f.read().partition("## 설계 파일 형식")[2].partition("\n## ")[0]
        for where, spec in design.FIELDS.items():
            for k in spec:
                self.assertIn(f"`{k}`", table, f"{where}.{k} 가 NOTES 의 표에 없다")
        for k in (*design.TEXTS, *design.MESSAGES):
            self.assertIn(f"`{k}`", table, f"theme 의 {k} 가 NOTES 의 표에 없다")

    def test_all_reasons_come_at_once(self):
        def many(d):
            d["waves"][0]["seconds"] = 93
            d["theme"]["messages"]["blank"] = "3초 뒤에 다시"
            d["map"]["doodads"] = []
            d["tickets"][1]["pad"], d["tickets"][0]["pad"] = d["tickets"][0]["pad"], d["tickets"][1]["pad"]
        said = []
        with self.assertRaises(design.CliError) as e:
            recipe.inspect(design.make(broken(many), strict=False), say=said.append)
        self.assertRegex(str(e.exception), "5의 배수(.|\n)*시간을 숫자로(.|\n)*doodads")
        self.assertRegex("\n".join(said), "업그레이드 건물은(.|\n)*4명: 보고 고르면")

    def test_beacons_look_different(self):
        def twins(d):
            near = sorted(d["tickets"], key=lambda t: abs(t["at"][0] - d["tickets"][0]["at"][0]) + abs(t["at"][1] - d["tickets"][0]["at"][1]))[1]
            free = near["pad"].split()[0]
            other = next(t for t in d["tickets"] if t is not near and t is not d["tickets"][0] and t["pad"].startswith(free)) if not \
                d["tickets"][0]["pad"].startswith(free) else None
            if other:
                other["pad"], d["tickets"][0]["pad"] = d["tickets"][0]["pad"], other["pad"]
        self.refused("같은 종족", twins)
        self.refused("견본", lambda d: d["tickets"][0].update(show=d["tickets"][1]["show"]))

    def test_joined_land_tells_where(self):
        """길과 복권방 사이의 물에 다리를 놓으면 그 다리의 자리를 알려 준다."""
        def bridge(d):
            d["map"]["paint"].append({"terrain": "Dirt", "shape": "line", "points": [[48, 64], [48, 80]], "width": 5})
        river = os.path.join(design.HERE, "examples", "river-triangle", "design.json")
        why = self.why(bridge, river)
        self.assertRegex(why, r"적의 길 / 복권방 - .*이음새가 \(\d+, \d+\)")
        x, y = map(int, re.search(r"이음새가 \((\d+), (\d+)\)", why).groups())
        self.assertTrue(abs(x - 48) <= 3 and 66 <= y <= 76, (x, y))

    def test_copying_an_example_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "design.json")
            d = broken(lambda d: None)                     # 그대로 베끼고 길만 뒤집는다
            d["places"]["path"] = [[d["map"]["size"][0] - x, y] for x, y in d["places"]["path"]]
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)
            c = design.load(argparse.Namespace(design=path, theme=None, unit=[]), strict=False)
            self.assertRegex("\n".join(design.copied(c)), "예시 snow-hill 와 너무 같습니다: 길 모양.*웨이브의 적.*복권의 여덟 칸")
        for path in DESIGNS:
            self.assertEqual(list(design.copied(load(path))), [])


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class BalanceTest(unittest.TestCase):
    """난이도와 복권의 쓸모. 셈이 많아 따로 돌린다."""

    def judged(self, word, change):
        """난이도에서 거절된다."""
        with self.subTest(word):
            c = design.make(broken(change), strict=False)
            self.assertRegex("\n".join(balance.judge(c, land.survey(c), n=10)), word)

    def test_examples_pass(self):
        for path in DESIGNS:
            with self.subTest(path):
                recipe.inspect(load(path), say=lambda s: None)

    def test_too_easy_or_too_hard(self):
        self.judged("1명일 때 너무 쉽습니다(.|\n)*4명일 때 너무 쉽습니다", lambda d: [w.update(hp=max(1, w["hp"] // 4)) for w in d["waves"]])
        self.judged("너무 어렵습니다.*limit 의 1번째 값을 늘리거나", lambda d: [w.update(hp=w["hp"] * 3) for w in d["waves"]])
        self.judged("(?m)^3명일 때 (너무 쉽습니다|이긴 판은 아슬아슬한 때가 없습니다)", lambda d: d["limit"].__setitem__(2, 900))         # 한 사람 수만 어긋나도 걸린다

    def test_tickets_nobody_should_buy(self):
        def one_answer(d):                                      # 한 복권만 압도적으로 좋다
            next(x for x in d["tickets"] if x["id"] == "unit")["slots"][:] = ["hbattle"] * 8
        self.judged("만 사도|제일 낫습니다", one_answer)

        def useless(d):
            next(x for x in d["tickets"] if x["id"] == "air")["slots"][:] = ["none"] * 7 + ["wraith"]
        self.judged("tickets 의 air.*살 까닭이 없", useless)

        def stingy(d):                                          # 시민이 한 명만 나오는 시민 복권
            next(x for x in d["tickets"] if x["id"] == "citizen")["slots"][:] = ["none"] * 2 + ["citizens:1"] * 6
        self.judged("tickets 의 citizen.*살 까닭이 없", stingy)

    def test_short_range_needs_spots_not_a_share_of_the_road(self):
        """길을 두 배로 늘려도 같은 자리에서 닿는 길의 길이는 그대로이므로 판정이 바뀌지 않는다."""
        c = load()
        t = balance.Table(c, land.survey(c))
        self.assertEqual(list(balance.reach(c, t)), [])
        t.field.road = t.field.road * 2
        cover = t.field.cover
        t.field.cover = lambda *a: [v / 2 for v in cover(*a)]
        self.assertEqual(list(balance.reach(c, t)), [])


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class MapTest(unittest.TestCase):
    """맵을 실제로 만들어 다시 읽는다. 난이도는 GateTest 가 보므로 여기서는 재지 않는다."""

    def make(self, tmp, c, extras=((), None)):
        out = os.path.join(tmp, "m.scx")
        cli = recipe.build(c, out, extras)
        self.assertTrue(cli.roundtrip())
        self.assertEqual(list(recipe.verify(cli, c, extras)), [])
        chk = os.path.join(tmp, "m.chk")
        cli.run("chk", out, chk)
        with open(chk, "rb") as f:
            raw, pos, sections = f.read(), 0, {}
        while pos + 8 <= len(raw):
            tag, size = struct.unpack_from("<4si", raw, pos)
            sections[tag.decode("latin1")] = raw[pos + 8:pos + 8 + size]
            pos += 8 + size
        text = cli.trigger_text()
        self.assertEqual(len(re.findall(r"^Trigger\(", text, re.M)), len(rules.triggers(c)) + len(extras[0]))
        for tag, want in recipe.buttons(c).items():
            if tag in sections:
                self.assertEqual(sections[tag], want, tag)
        for w, (damage, bonus) in c.weapons().items():
            at = 228 * 16 + w * 2
            self.assertEqual((struct.unpack_from("<H", sections["UNIx"], at)[0], struct.unpack_from("<H", sections["UNIx"], at + 260)[0]),
                             (damage, bonus), w)
        return cli, sections, text

    @staticmethod
    def strings(sections):
        t = sections.get("STRx") or sections["STR "]
        f, w = ("I", 4) if "STRx" in sections else ("H", 2)
        n = struct.unpack_from("<" + f, t)[0]
        return {t[o:].split(b"\0")[0].decode("utf-8") for o in struct.unpack_from(f"<{n}{f}", t, w)}

    def test_every_korean_word_comes_from_theme(self):
        """설계의 모든 글에 표시를 붙이면, 표시 없는 한글이 맵에 하나도 없어야 한다."""
        def mark(x):
            if isinstance(x, str):
                return "§" + x if x else x
            return {k: mark(v) for k, v in x.items()} if isinstance(x, dict) else [mark(v) for v in x]
        for path in DESIGNS:
            c = load(path)
            c.theme, c.unit_names = mark(c.theme), mark(c.unit_names)
            with tempfile.TemporaryDirectory() as tmp:
                _, sections, _ = self.make(tmp, c)
            lines = [ln for s in self.strings(sections) for ln in s.splitlines() if re.search("[가-힣]", ln)]
            self.assertGreater(len(lines), 60)
            self.assertEqual([ln for ln in lines if "§" not in ln], [])
            self.assertEqual([ln for ln in lines if "{" in ln], [])

    def test_swapped_map_leaves_nothing_behind(self):
        old = load()
        c = load(SNOW, "--unit", "tank=Zerg Hydralisk", "--unit", "w4=Zerg Drone", "--unit", "goliath=Protoss Dragoon", "--unit", "w7=Protoss Probe")
        with tempfile.TemporaryDirectory() as tmp:
            cli, sections, text = self.make(tmp, c)
            units = cli.run("unit", "list", cli.path)
        everything = self.strings(sections)
        self.assertNotIn('"Terran Siege Tank (Tank Mode)"', text)
        self.assertNotIn("Terran Siege Tank", units)
        self.assertFalse([s for s in everything if re.search(r"(?<!영웅 )탱크", s)])
        self.assertIn("드론", everything)
        self.assertIn("Zerg Evolution Chamber", units)                 # 업그레이드 건물도 따라 바뀐다
        self.assertNotIn("Zerg Evolution Chamber", {b for b, _, _ in old.yard_spots(1)})
        drone = c.stats["Zerg Drone"]["id"]
        self.assertEqual(struct.unpack_from("<I", sections["UNIx"], 228 + drone * 4)[0] / 256, c.waves[3]["hp"])

    def test_one_line_more_grows_the_map(self):
        """웨이브 한 줄과 복권 한 줄을 더하면 맵에도 그만큼 는다."""
        d = copy.deepcopy(next(load(p).d for p in DESIGNS if len(load(p).tickets) < len(design.PADS)))
        base = len(rules.triggers(design.make(d)))
        d["waves"].append({**d["waves"][-1], "id": "more", "unit": "Zerg Ultralisk"})
        x, y = d["places"]["homes"][0]
        t = d["tickets"][0]
        d["tickets"].append({**t, "id": "extra", "cost": 3, "pad": next(p for p in design.PADS if p not in {t["pad"] for t in d["tickets"]}),
                             "show": "Terran Civilian", "at": [x - 1, y - 7.5], "show_at": [x + 4, y - 8]})
        d["theme"]["tickets"]["extra"] = "덤 뽑기"
        c = design.make(d)
        self.assertEqual(list(land.problems(c, land.survey(c))), [])
        with tempfile.TemporaryDirectory() as tmp:
            cli, sections, text = self.make(tmp, c)
        self.assertGreaterEqual(len(rules.triggers(c)), base + design.SLOTS + 3)
        self.assertIn('"pad extra"', text)
        self.assertTrue(any("덤 뽑기" in s for s in self.strings(sections)))

    def test_map_with_extras(self):
        c = load()
        a, b = extra(c, "bonus-boss"), extra(c, "sure-shop")
        with tempfile.TemporaryDirectory() as tmp:
            cli, sections, text = self.make(tmp, c, (a[0] + b[0], {k: a[1][k] + b[1][k] for k in a[1]}))
            self.assertIn('"sure pad"', text)
            self.assertIn("sure pad", cli.run("location", "list", cli.path))
        self.assertIn("보너스 보스", self.strings(sections))

    def test_map_that_differs_from_the_design_is_found(self):
        c = load()
        with tempfile.TemporaryDirectory() as tmp:
            cli, _, _ = self.make(tmp, c)
            c.waves[0]["hp"] += 1
            c.units["ghost"]["power"] *= 2
            c.waves[1]["seconds"] += 5
            wrong = "\n".join(recipe.verify(cli, c))
        self.assertRegex(wrong, "체력(.|\n)*무기(.|\n)*시계")

    def test_old_map_is_not_taken_for_a_new_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "b.scx")
            with open(out, "w") as f:
                f.write("옛 맵")
            bad = subprocess.run([sys.executable, os.path.join(design.HERE, "recipe.py"), "--design", SNOW, "--unit", "vulture=Zerg Zergling",
                                  "--keep-land", out], capture_output=True, text=True)
            self.assertEqual(bad.returncode, 1)
            self.assertRegex(bad.stderr, "옛 맵입니다. 이번 설계로 만든 것이 아닙니다")
            self.assertEqual(sorted(os.listdir(tmp)), ["b.REJECTED.scx", "b.scx"])
            with open(out) as f:
                self.assertEqual(f.read(), "옛 맵")                  # 지우거나 덮지 않는다

    def test_command_line_refuses(self):
        def run(*a):
            return subprocess.run([sys.executable, os.path.join(design.HERE, "recipe.py"), *a], capture_output=True, text=True)
        with tempfile.TemporaryDirectory() as tmp:
            for argv, word in (((), "설계가 없습니다"), (("--design", SNOW, "--unit", "vulture=Zerg Zergling"), "사거리")):
                bad = run(os.path.join(tmp, "b.scx"), *argv)
                self.assertEqual((bad.returncode, word in bad.stderr, os.listdir(tmp)), (1, True, []))


if __name__ == "__main__":
    unittest.main()
