#!/usr/bin/env python3
"""lottery-defense 검사. 원본 맵은 필요 없고 SPLASH_CLI 와 SC_INSTALL 이 있어야 돈다.

    python3 test_recipe.py RuleTest    # 규칙: 트리거를 읽어 돌리는 작은 해석기
    python3 test_recipe.py GateTest    # 망친 설계가 거절되는지 (값·글·지형)
    python3 test_recipe.py BalanceTest # 난이도가 어긋난 설계가 거절되는지
    python3 test_recipe.py MapTest     # 맵을 실제로 만들어 다시 읽기
    python3 test_recipe.py OptionTest  # 선택 항목: 꺼짐, 트리거, 거절, 맵
    python3 test_recipe.py OptionBalanceTest  # 선택 항목의 쓸모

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
import balance_options  # noqa: E402
import design  # noqa: E402
import land  # noqa: E402
import options  # noqa: E402
import recipe  # noqa: E402
import rules  # noqa: E402

READY = bool(os.environ.get("SPLASH_CLI") and os.environ.get("SC_INSTALL"))
FOE = "Player 7"
DESIGNS = sorted(glob.glob(os.path.join(design.HERE, "examples", "*", "design.json")))
SNOW, RIVER, STATION, DESERT = (os.path.join(design.HERE, "examples", x, "design.json") for x in ("snow-hill", "river-triangle", "station-rush", "desert-boss"))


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
    """트리거를 플레이어 차례로, 위에서 아래로 돌린다. 앉은 사람만 돈다.

    게임처럼 P9~P12, 빈자리, 나간 사람 자리에 하는 일은 조용히 무시한다. 읽으면 0 이거나 나가기 전의 값이다."""

    def __init__(self, c, seated=(1,), seed=0, extra=()):
        self.c, self.rng = c, random.Random(seed)
        self.units, self.deaths = collections.Counter(), collections.Counter()
        self.gas, self.ore, self.score = collections.Counter(), collections.Counter(), collections.Counter()
        self.switch, self.timer = {}, 0
        self.said, self.ended, self.cuts = collections.defaultdict(list), {}, []
        self.memory = {}                                        # 주소의 EPD → (값, 마스크)
        self.ignored = collections.Counter()                    # 게임이 무시한 일: (동작, 자리, 유닛이나 자원) → 번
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
            return self.cmp((self.gas if a[3] == "gas" else self.ore)[a[0]], a[1], a[2])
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

    def leave(self, p):
        """사람이 나간다. 그 자리의 트리거는 멈추고, 값은 그대로 남아 더 바뀌지 않는다. 유닛은 중립이 된다."""
        me = f"Player {p}"
        self.players.remove(me)
        for key in [k for k in self.units if k[0] == me]:
            self.units["Player 12", key[1], key[2]] += self.units.pop(key)

    def act(self, me, name, a):
        if name in ("Create Unit", "Set Deaths", "Set Resources", "Set Score") and a[0] not in self.players:
            self.ignored[name, a[0], a[1]] += 1
            return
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
        elif name == "Modify Unit Hit Points":
            assert a[0] == FOE and a[3:] == ["0", "Anywhere"]       # 0 은 모두
            self.cuts.append((a[1], int(a[2])))
        elif name == "Set Memory Masked":
            assert a[1] == "Set To"
            self.memory[int(a[0])] = int(a[2]), int(a[3], 16)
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
        """카운트다운을 0 으로 두고 웨이브 하나를 연다. 다 나올 때까지 돌리고 유닛마다 나온 수를 센다."""
        self.timer = 0
        self.cycle()
        k = self.deaths["Player 8", rules.V_START] or None
        w, out = self.c.waves[self.deaths["Player 8", rules.V_ROUND] - 1], collections.Counter()
        for _ in range(max(self.c.lane(w, s, k)["last"] for s in w["send"]) + 3):
            for unit in {self.c.unit(s["foe"]) for s in w["send"]} if clear else ():
                out[unit] += self.take(FOE, unit, "Anywhere")
            self.cycle()
        return out

    def want(self, i, k=None):
        """i번째 웨이브에서 유닛마다 나와야 할 수."""
        out = collections.Counter()
        for s in self.c.waves[i]["send"]:
            out[self.c.unit(s["foe"])] += self.c.lane(self.c.waves[i], s, k)["total"]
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
        """적힌 확률대로 나온다. 스위치의 모든 경우에 결과가 꼭 하나씩이고 그 몫이 칸 수와 같다."""
        for path in DESIGNS:
            c = load(path)
            for t in c.tickets:
                n, hits = design.size(t), collections.Counter()
                for bits in range(n):
                    got = [k for k, low, want in rules.blocks(t) if all(bits >> b & 1 == want >> b & 1 for b in low)]
                    self.assertEqual(len(got), 1, (t["id"], bits))
                    hits[got[0]] += 1
                self.assertEqual(hits, design.slots(t), t["id"])
        for path in (SNOW, STATION):
            c = load(path)
            for t in c.tickets:
                w, seen = self.world(c), collections.Counter()
                for _ in range(160):
                    w.deaths["Player 1", rules.V_DRY] = 0
                    seen[self.scratch(w, t)] += 1
                self.assertLessEqual(set(seen), set(design.slots(t)), t["id"])
                for kind, n in design.slots(t).items():
                    self.assertAlmostEqual(seen[kind] / 160, n / design.size(t), delta=.13, msg=f"{t['id']} {kind}")

    def test_blanks_in_a_row_are_paid_back(self):
        w, pity = self.world(), self.c.d["pity"]
        t = next(t for t in self.c.tickets if design.slots(t).get("none", 0) >= 3)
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
        """자기가 잡은 만큼 자기 시민이 온다. 몇 명이 앉든 처음 받는 것과 나오는 적이 같다."""
        for seats in ((1,), (1, 3), tuple(range(1, self.c.players + 1))):
            w = self.world(seated=seats)
            before = {p: w.citizens(p) for p in seats}
            self.assertEqual(set(before.values()), {self.c.d["start"]["citizens"]})
            w.kill(1, self.c.d["kills_per_citizen"] * 2)
            w.cycle(5)
            self.assertEqual({p: w.citizens(p) - before[p] for p in seats}, {p: 2 * (p == 1) for p in seats})
            self.assertEqual(w.open_wave(), w.want(0))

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
        for i in range(len(c.waves)):
            self.assertEqual(w.ended, {}, i)
            self.assertEqual(w.open_wave(), w.want(i))
            self.assertEqual(w.deaths["Player 8", rules.V_ROUND], i + 1)
        w.timer = 0 if c.rules["win"] == "time" else 50        # 나머지는 시계가 남았어도 잡으면 이긴다
        w.cycle(3)
        return w

    def test_holding_to_the_end_wins(self):
        for path in DESIGNS:
            c = load(path)
            for seats in ((1,), (2,), tuple(range(1, c.players + 1))):
                w = self.finish(c, seated=seats)
                self.assertEqual(w.ended, {f"Player {p}": "Victory" for p in seats})

    def test_waves_fit_their_time(self):
        """줄마다 적힌 때와 간격으로 나오고, 난이도 셈이 쓰는 표와 수가 같다."""
        for path in DESIGNS:
            c = load(path)
            w, table = self.world(c), balance.Table(c, land.survey(c))
            for i, x in enumerate(c.waves):
                w.timer, seen, want = 0, collections.Counter(), collections.Counter()
                for at in range(x["seconds"] * design.TICK):
                    w.cycle()
                    for unit in {c.unit(s["foe"]) for s in x["send"]}:
                        seen[unit, at] += w.take(FOE, unit, "Anywhere")
                    if w.timer != 50:
                        w.timer = 50
                for s in x["send"]:
                    v = c.lane(x, s)
                    for k in range(v["pops"]):
                        want[c.unit(s["foe"]), v["first"] + k * v["gap"]] += v["each"] * len(v["gates"])
                self.assertEqual(+seen, want, i)
                self.assertEqual(sum((sum(v.values()) for v in table.plan(i, None))), c.total(x))

    def test_leftovers_do_not_stop_the_win(self):
        """원본처럼 한도 아래로만 버티면, 적이 남아 있어도 이긴다."""
        w = self.world()
        for _ in self.c.waves:
            w.open_wave()
        w.units.clear()
        w.units[FOE, "Zerg Ultralisk", "way 0"] = self.c.limit() - 1
        w.timer = 0
        w.cycle(3)
        self.assertEqual(w.ended, {"Player 1": "Victory"})

    def test_pileup_loses_together(self):
        for seats in ((1,), tuple(range(1, self.c.players + 1))):
            w = self.world(seated=seats)
            limit, at = self.c.limit(), (FOE, "Terran SCV", "way 0")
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
                w.leave(2)
            w.open_wave()
        w.timer = 0
        w.cycle(3)
        self.assertEqual(w.ended, {"Player 1": "Victory"})

    def test_any_seats(self):
        """누가 어느 자리에 앉든(P1 이 비어도, 중간이 비어도) 준비물이 오고, 다 나오고, 이기고 진다."""
        for path in DESIGNS:
            c = load(path)
            n, foe = c.players, (FOE, c.unit(next(iter(c.foes))), "way 0")
            seats = [*((p,) for p in range(1, n + 1)), (2, n), tuple(range(2, n + 1)), tuple(range(1, n + 1))]
            for s in seats:
                w = self.world(c, seated=s)
                self.assertEqual({p: w.citizens(p) for p in s}, dict.fromkeys(s, c.d["start"]["citizens"]), s)
                self.assertEqual(w.open_wave(), w.want(0), s)
                self.assertFalse([k for k in w.ignored if k[2] not in (rules.V_END, rules.V_NEWS, rules.V_PAY) and k[0] == "Set Deaths"], s)
                w.units[foe] = c.limit()
                w.cycle(3 + c.rules["grace"] * design.TICK)
                self.assertEqual(w.ended, {f"Player {p}": "Defeat" for p in s})
            for s in ((n,), (2, n)):
                self.assertEqual(self.finish(c, seated=s).ended, {f"Player {p}": "Victory" for p in s})

    def test_someone_leaves_at_any_time(self):
        """누가 언제 나가도 남은 사람은 그대로 간다. 적의 수와 한도는 그대로고 끝도 온다."""
        for path in DESIGNS:
            c = load(path)
            everyone = range(1, c.players + 1)
            for gone, when, win in [((1,), 0, True), ((1,), 2, False), (tuple(range(1, c.players)), 1, False)]:
                w, stay = self.world(c, seated=tuple(everyone)), [p for p in everyone if p not in gone]
                for i in range(len(c.waves) if win else 3):
                    if i == when:
                        for p in gone:
                            w.leave(p)
                    self.assertEqual(w.open_wave(), w.want(i), (gone, i))
                if win:
                    w.timer = 0 if c.rules["win"] == "time" else 50
                else:
                    have = w.citizens(stay[0])
                    w.kill(stay[0], c.d["kills_per_citizen"])
                    w.cycle(3)
                    self.assertEqual((w.citizens(stay[0]), w.ended), (have + 1, {}))
                    w.units[FOE, c.unit(next(iter(c.foes))), "way 0"] = c.limit()
                w.cycle(3 + c.rules["grace"] * design.TICK)
                self.assertEqual(w.ended, {f"Player {p}": "Victory" if win else "Defeat" for p in stay})

    def test_dead_slots_are_ignored(self):
        """도구 자체를 본다. 빈자리, 나간 자리, P9~P12 에 적은 값은 안 남는다."""
        w = self.world(seated=(2, 3))
        for who in ("Player 1", "Player 9", "Player 12"):
            w.act("Player 8", "Set Deaths", [who, rules.V_PAY, "Set To", "7"])
            w.act("Player 8", "Create Unit", [who, "Terran Marine", "1", "cave 1"])
            self.assertEqual((w.deaths[who, rules.V_PAY], w.count(who, "Any unit")), (0, 0))
        w.act("Player 8", "Set Deaths", ["Player 3", rules.V_PAY, "Set To", "7"])
        w.leave(3)
        w.act("Player 8", "Set Deaths", ["Player 3", rules.V_PAY, "Set To", "0"])
        self.assertEqual((w.deaths["Player 3", rules.V_PAY], w.count("Player 3", "Any unit")), (7, 0))

    # -- 골격 위에 얹기 --

    # -- 설계가 고르는 것 --

    def with_(self, change, path=SNOW):
        return design.make(broken(change, path))

    def test_bosses(self):
        """보스가 나올 때 누구나 한 번 알고, 잡으면 모두 상을 한 번 받는다."""
        c = load()
        boss, seats = c.foes["fenix"], (1, 3)
        w = self.world(c, seated=seats)
        for _ in range(4):
            w.open_wave()
        w.open_wave(clear=False)
        said = c.say("boss", name=c.name("fenix"))
        self.assertEqual([w.said[f"Player {p}"].count(said) for p in seats], [1, 1])
        w.take(FOE, "Protoss Zealot", "Anywhere")
        have = {p: w.citizens(p) for p in seats}
        self.assertEqual(w.take(FOE, boss["unit"], "Anywhere"), 1)
        w.cycle(20)
        self.assertEqual({p: w.citizens(p) - have[p] for p in seats}, dict.fromkeys(seats, boss["prize"]["citizens"]))
        fell = c.say("felled", name=c.name("fenix"), prize=c.gift_name(boss["prize"]))
        self.assertEqual([w.said[f"Player {p}"].count(fell) for p in seats], [1, 1])

    def test_gifts_when_a_wave_opens(self):
        c = load(STATION)
        w = self.world(c, seated=(2, 3))
        w.open_wave(), w.open_wave()
        have = w.ore["Player 2"]
        w.open_wave()
        self.assertEqual([w.ore[f"Player {p}"] - have for p in (2, 3)], [30, 30])

    def test_boss_must_fall_in_time(self):
        """must 인 보스가 남은 채 시계가 0 이 되면 모두 진다. 졸개가 남은 것은 괜찮다."""
        c = load(DESERT)
        for left, end in (("Terran SCV", None), (c.unit("b1"), "Defeat")):
            w = self.world(c, seated=(2, 4))
            w.open_wave(), w.open_wave()
            w.units[FOE, left, "way 3"] = 1
            w.timer = 0
            w.cycle(3)
            self.assertEqual(w.ended, {f"Player {p}": end for p in (2, 4)} if end else {})

    def test_ways_to_win(self):
        """clear 는 다 잡아야, boss 는 보스를 잡아야 이긴다. 시계가 다 되도록 못 하면 진다."""
        for path, need in ((STATION, None), (DESERT, "b4")):
            c = self.with_(lambda d: d.update(limit=600), path)
            for won in (True, False):
                w = self.world(c, seated=(1, 2))
                for _ in c.waves[:-1]:
                    w.open_wave()
                w.open_wave(clear=False)
                w.cycle(3)
                self.assertEqual(w.ended, {})
                w.units[FOE, "Terran Medic", "way 0"] = 1         # 끝까지 남은 졸개
                for unit in [c.unit(need)] if need else ["Men"]:
                    w.take(FOE, unit, "Anywhere") if won else None
                if not won:
                    w.timer = 0
                w.cycle(3)
                self.assertEqual(w.ended, dict.fromkeys(("Player 1", "Player 2"), "Victory" if won else "Defeat"))

    def test_grace(self):
        """한도를 넘어도 그 시간 안에 줄이면 산다. 줄이면 처음부터 다시 센다."""
        c = load(STATION)
        w, at, long = self.world(c), (FOE, "Zerg Drone", "way 0"), c.rules["grace"] * design.TICK
        for _ in range(2):
            w.units[at] = c.limit()
            w.cycle(long - 3)
            self.assertEqual(w.ended, {})
            w.units[at] = c.limit() - 1
            w.cycle(5)
        self.assertEqual(w.said["Player 1"].count(c.say("grace", limit=c.limit())), 2)
        w.units[at] = c.limit()
        w.cycle(long + 3)
        self.assertEqual(w.ended, {"Player 1": "Defeat"})

    def test_pace(self):
        """clear 는 다 잡으면 시계를 줄이고, clock 은 그대로 기다린다."""
        for path, left in ((STATION, rules.HURRY), (SNOW, 60)):
            w = self.world(load(path))
            w.open_wave()
            w.timer = 60
            w.cycle(3)
            self.assertEqual(w.timer, left)

    def test_headcount_only_when_asked(self):
        """보정은 적었을 때만 켜진다. 켜면 앉은 사람 수의 값이 쓰인다."""
        self.assertNotIn(rules.V_START, "\n".join(rules.triggers(self.c)))
        c = self.with_(lambda d: d.update(headcount={"why": "혼자 할 땐 적게", "crowd": [.3, .5, .8, 1], "limit": [100, 150, 200, 300]}))
        for seats in ((3,), (1, 2, 4)):
            w, k = self.world(c, seated=seats), len(seats)
            self.assertEqual(w.open_wave(), w.want(0, k))
            w.units[FOE, "Terran SCV", "way 0"] = c.limit(k)
            w.cycle(3)
            self.assertEqual(w.ended, {f"Player {p}": "Defeat" for p in seats})
        self.assertLess(c.total(c.waves[0], 1), c.total(c.waves[0], 4) / 2)

    def test_what_is_left_out_is_not_in_the_map(self):
        """꽝 보상, 시민 0명 도움, 업그레이드, 확률표를 빼면 트리거와 글에도 없다."""
        def bare(d):
            for k in ("pity", "aid", "upgrades"):
                d.pop(k)
            d["tickets"] = [t for t in d["tickets"] if t["id"] != "ore"]
            d["screen"] = {"odds": False}
            d["foes"]["fenix"].pop("prize")
        c = self.with_(bare)
        text = "\n".join(rules.triggers(c))
        for x in (rules.V_POOR + '", Add', c.theme["messages"]["pity"][:6], "/8"):
            self.assertNotIn(f'"Current Player", "{x}' if "Terran" in x else x, text)
        self.assertEqual((c.upgrades(), c.yard()), ([], []))
        self.assertEqual(self.finish(c).ended, {"Player 1": "Victory"})

    def test_one_more_wave(self):
        def more(d):
            d["foes"]["more"] = {"unit": "Protoss Probe", "hp": 500}
            d["waves"].insert(5, {"send": [{"foe": "more", "count": 40}, {"foe": "ling", "count": 60, "pack": 20, "start": 30}], "seconds": 90, "press": .3})
        self.assertEqual(self.finish(self.with_(more)).ended, {"Player 1": "Victory"})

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
                               ({"unit_settings": [{"unit": self.c.unit("scv"), "hp": 5}]}, "이미 씁니다"),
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
        self.refused("꽝 없는 유닛 복권.*bend.floor", lambda d: (t(d, "unit")["slots"].__setitem__(0, "none"), d.pop("pity")))
        self.refused("끝없이 늘어납니다", lambda d: t(d, "citizen")["slots"].__setitem__(0, "citizens:9"))
        self.refused("도박이 아니라", lambda d: [x.update(slots=x["slots"][-1:] * 8) for x in d["tickets"]])
        self.refused("미네랄이 나올 데가 없는데", lambda d: d["tickets"].remove(t(d, "ore")))

    def test_units_that_break_the_game(self):
        for swap, word in (("vulture=Fenix (Zealot)", "사거리"), ("bat=Protoss Dark Templar", "숨어"), ("goliath=Terran Ghost", "같은 유닛"),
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

    def test_colors(self):
        """이기고 지는 법이 색으로 안 갈리거나, 안 쓰는 부호나 자리에 색을 넣으면 거절한다."""
        def text(change):
            return lambda d: change(d["theme"], d["theme"]["messages"])
        self.refused("지는 조건 빨강", text(lambda t, m: t.update(objectives=[x.replace("\x06", "\x02") for x in t["objectives"]])))
        self.refused("할 일 노랑.*이기는 조건 초록", text(lambda t, m: t.update(objectives=[design.plain(x) for x in t["objectives"]])))
        self.refused("0x11 은 쓰지 않습니다", text(lambda t, m: m.update(wave="\x11{n}: {name}")))
        self.refused("절반은 넘기세요", text(lambda t, m: m.update({k: design.plain(x) if isinstance(x, str) else list(map(design.plain, x)) for k, x in m.items()})))
        for key, x in (("title", "\x03눈"), ("briefing", ["\x03적"]), ("tickets", {"unit": "\x03유닛"})):
            self.refused(f"theme.*{key}|^{key}|{key}: 색 부호", lambda d: d["theme"].update({key: {**d["theme"][key], **x} if isinstance(x, dict) else x}))

    def test_hidden_prices_are_refused(self):
        """드는 시민 수가 비콘 이름에 없거나, 얹은 상점의 값이 근처에 안 보이면 거절한다."""
        self.refused("pad 에는", lambda d: d["theme"].update(pad="{ticket}"))
        c = load()
        trigs, objects = extra(c, "sure-shop")
        self.assertEqual(list(recipe.hidden_prices(c, trigs, objects)), [])
        for change in (lambda o: o["unit_settings"][0].update(name="영웅 탱크 바로 사기"), lambda o: o["units"][0].update(x=60)):
            o = copy.deepcopy(objects)
            change(o)
            self.assertRegex("\n".join(recipe.hidden_prices(c, trigs, o)), "sure pad: 드는 값 8 이")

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

    def test_fields_are_checked_and_explained(self):
        for word, change in (("limit: 빠졌습니다", lambda d: d.pop("limit")), ("foes.bat.hp: 정수", lambda d: d["foes"]["bat"].update(hp="1")), ("waves\\[2\\].send\\[0\\].speed: 모르는 칸", lambda d: d["waves"][2]["send"][0].update(speed=1)),
                             ("rules: 빠졌습니다", lambda d: d.pop("rules")),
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
            d["places"]["homes"][0] = d["tickets"][0]["at"]
            d["tickets"][1]["pad"], d["tickets"][0]["pad"] = d["tickets"][0]["pad"], d["tickets"][1]["pad"]
        said = []
        with self.assertRaises(design.CliError) as e:
            recipe.inspect(design.make(broken(many), strict=False), say=said.append)
        self.assertRegex(str(e.exception), "5의 배수(.|\n)*시간을 숫자로(.|\n)*너무 가까워")
        self.assertRegex("\n".join(said), "업그레이드 건물은(.|\n)*알림: (.|\n)*4명: 보고 고르면")

    def test_beacons_look_different(self):
        def twins(d):
            a, b = d["tickets"][0], min(d["tickets"][1:], key=lambda t: abs(t["at"][0] - d["tickets"][0]["at"][0]) + abs(t["at"][1] - d["tickets"][0]["at"][1]))
            spare = [p for p in design.PADS if p.startswith("Zerg")]
            for t in d["tickets"]:
                t["pad"] = spare.pop() if t in (a, b) else next(p for p in design.PADS if not p.startswith("Zerg") and p not in {x["pad"] for x in d["tickets"] if x is not t})
        self.assertRegex("\n".join(design.notes(design.make(broken(twins), strict=False))), "같은 종족")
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
            self.assertRegex("\n".join(design.copied(c)), "예시 snow-hill 와 너무 같습니다: 길 모양.*웨이브의 적.*복권의 칸")
            c.bend["copy"] = "지난번 맵이랑 비슷하게 해 줘"            # 일부러 비슷하게 해 달라면 푼다
            self.assertEqual(list(design.copied(c)), [])
        for path in DESIGNS:
            self.assertEqual(list(design.copied(load(path))), [])

    def test_bend_opens_the_frame_but_not_the_playable(self):
        """뼈대는 까닭을 적으면 풀리고, 놀 수 있는지를 재는 것은 못 푼다."""
        def units_only(d):
            d["tickets"] = [t for t in d["tickets"] if t["id"] in ("unit", "bulk")]
            d["upgrades"], d["start"]["minerals"] = d["upgrades"], 50
            d["jackpots"] = []
        def with_bend(change, **why):
            return lambda d: (change(d), d.update(bend=why))
        self.refused("세 종류는 되어야.*bend.few", units_only)
        self.assertEqual(self.why(with_bend(units_only, few="복권 두 개만"), SNOW).count("bend"), 0)
        self.refused("맵 전체를.*bend.reveal", lambda d: d["map"].update(reveal=["all"]))
        self.refused("풀 수 있는 것은", lambda d: d.update(bend={"difficulty": "그냥 만들어"}))
        self.refused("풀 수 있는 것은", lambda d: d.update(bend={"few": " "}))
        self.refused("끝없이", with_bend(lambda d: d["pity"].update(citizens=20), luck="많이 줘"))

    def test_taste_is_only_told(self):
        """취향은 거절하지 않고 알려 준다."""
        def plain(d):
            d["tickets"] = [t for t in d["tickets"] if t["id"] not in ("citizen", "ore")]
            d["start"]["minerals"], d["jackpots"] = 30, ["hbattle"]
            d["foes"]["ultra"]["hp"] = 100
        self.assertEqual(self.why(plain), "")
        c = design.make(broken(plain))
        self.assertRegex("\n".join(design.notes(c)), "미네랄이 나오는 복권이 없습니다(.|\n)*시민이 나오는 복권이 없습니다")
        d = copy.deepcopy(load(STATION).d)
        d["map"]["doodads"] = []
        self.assertRegex("\n".join(land.notes(design.make(d), land.survey(design.make(d)))), "doodads: 0개")

    def test_waves_that_cannot_run_are_refused(self):
        send = lambda **kw: lambda d: d["waves"][0]["send"][0].update(kw)
        for word, change in (("시간 안에 다 나오지 못하거나", send(count=9000)), ("caves 는 굴의 번호", send(caves=[7])), ("start 와 until", send(start=200)),
                             ("foes 에 없습니다", send(foe="nobody")), ("must.*boss", send(must=True)), ("hold.*보스에만", send(hold=.5)),
                             ("끝 웨이브에 보스가 없습니다", lambda d: (d["rules"].update(win="boss"), d["waves"][-1]["send"].pop())),
                             ("rules.pace", lambda d: d["rules"].update(pace="fast")), ("difficulty.level", lambda d: d["difficulty"].update(level="nightmare")),
                             ("어느 웨이브에도", lambda d: d["foes"].update(ghosty={"unit": "Zerg Drone", "hp": 5})),
                             ("쓸 데가 없습니다", lambda d: d.pop("upgrades")), ("messages.late", lambda d: d["rules"].update(win="clear")),
                             ("press.*모든 웨이브", lambda d: d["waves"][0].pop("press")), ("더하면 9", lambda d: d["tickets"][0]["slots"].append("none")),
                             ("headcount", lambda d: d.update(headcount={"why": "", "crowd": [1, 1, 1, 1]}))):
            self.refused(word, change)

    def test_square_land(self):
        """네모 칸과 벽으로만 깐 땅도 된다. 벽 그림이 어긋나거나 없는 지형이면 까닭을 말한다."""
        c = load(STATION)
        self.assertEqual(list(land.problems(c, land.survey(c))), [])
        def walls(d):
            d["map"].update(tileset="badlands", ground="Dirt", walls=[[13, 32, 70, 2]], doodads=[], blocks=[{"terrain": "Water", "box": [0, 60, 96, 2]}])
        with self.assertRaisesRegex(design.CliError, "없는 지형"):
            land.survey(design.make(broken(lambda d: d["map"]["blocks"].append({"terrain": "Lava", "box": [0, 0, 2, 2]}), STATION), strict=False))
        c = design.make(broken(walls, STATION), strict=False)
        ground = land.survey(c)
        self.assertRegex("\n".join(land.problems(c, ground)), "map.walls .*짝수")
        c.map["walls"] = [[12, 32, 70, 2]]
        ground = land.survey(c)
        self.assertEqual({ground.at(x + .5, 33) for x in range(12, 82)}, {0})      # 벽은 새지 않는다
        self.assertTrue(ground.at(10, 33) and ground.at(40, 30) and not ground.at(40, 61))


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class BalanceTest(unittest.TestCase):
    """난이도와 복권의 쓸모. 셈이 많아 따로 돌린다."""

    def judged(self, change, path=SNOW):
        """(거절하는 까닭, 알림)."""
        c = design.make(broken(change, path), strict=False)
        bad, soft = balance.judge(c, land.survey(c), n=10)
        return "\n".join(bad), "\n".join(soft)

    def test_examples_pass(self):
        for path in DESIGNS:
            with self.subTest(path):
                recipe.inspect(load(path), say=lambda s: None)

    def test_level_is_the_only_yardstick(self):
        """같은 판도 고른 난이도에 따라 통과하고 거절된다."""
        easy = lambda d: [x.update(hp=max(1, x["hp"] // 5)) for x in d["foes"].values()]
        self.assertRegex(self.judged(easy)[0], "보다 쉽습니다")
        self.assertEqual(self.judged(lambda d: (easy(d), d["difficulty"].update(level="easy")))[0], "")
        hard = lambda d: [x.update(hp=x["hp"] * 2) for x in d["foes"].values()]
        self.assertRegex(self.judged(hard)[0], "보다 어렵습니다")

    def test_lone_player_is_not_a_reason(self):
        """혼자일 때의 승률은 알려 주기만 한다."""
        c, said = load(DESERT), []
        bad, _ = balance.judge(c, land.survey(c), say=said.append)
        self.assertEqual(bad, [])
        self.assertRegex("\n".join(said), "다른 사람 수의 승률.*1명")

    def test_tune_keeps_the_shape(self):
        """--tune 은 고비를 펴지 않는다. 낮게 적은 웨이브는 낮고 높게 적은 웨이브는 높다."""
        def valley(d):
            for w, x in zip(d["waves"], (.2, .5, .15, .5, .15, .55)):
                w["press"], w["rest"] = x, 60 if x > .4 else 0           # 고비 뒤에 비울 틈을 둔다
            d["waves"][6:12] = []
            d["foes"] = {k: v for k, v in d["foes"].items() if any(s["foe"] == k for w in d["waves"] for s in w["send"])}
        c = design.make(broken(valley), strict=False)
        ground = land.survey(c)
        balance.tune(c, ground)
        got = balance.peaks(balance.runs(balance.Table(c, ground), c.seats, "watch", 20), len(c.waves))
        self.assertTrue(got[1] > got[2] * 1.5 and got[3] > got[4] * 1.5, got)

    def test_tickets_nobody_should_buy(self):
        def one_answer(d):                                      # 한 복권만 압도적으로 좋다
            next(x for x in d["tickets"] if x["id"] == "unit")["slots"][:] = ["hbattle"] * 8
        self.assertRegex(self.judged(one_answer)[1], "만 사도|제일 낫습니다")

        def useless(d):
            next(x for x in d["tickets"] if x["id"] == "air")["slots"][:] = ["none"] * 7 + ["wraith"]
        self.assertRegex(self.judged(useless)[1], "tickets 의 air.*제일 나은 때가")

    def test_short_range_needs_spots_not_a_share_of_the_road(self):
        """길을 두 배로 늘려도 같은 자리에서 닿는 길의 길이는 그대로이므로 판정이 바뀌지 않는다."""
        c = load()
        t = balance.Table(c, land.survey(c))
        self.assertEqual(balance.reach(c, t), ([], []))
        t.field.road = t.field.road * 2
        cover = t.field.cover
        t.field.cover = lambda *a: [v / 2 for v in cover(*a)]
        self.assertEqual(balance.reach(c, t), ([], []))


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

    def test_prices_are_seen_on_the_spot(self):
        """비콘과 견본 미네랄을 누르면 드는 시민 수가 나온다. 표시 유닛을 누르면 사람 수마다의 값이 모두 나온다."""
        for path, argv in [*((p, ()) for p in DESIGNS), (SNOW, ("--options", PIECE)), (SNOW, ("--options", EUD))]:
            c = load(path, *argv)
            with tempfile.TemporaryDirectory() as tmp:
                cli, _, _ = self.make(tmp, c)
                name = lambda u: re.search(r"표시 이름: (.*) \[맵 이름\]", cli.run("unitdef", "get", cli.path, u))[1]
                for t in c.tickets:
                    for unit in c.signs(t):
                        self.assertIn(str(t["cost"]), re.findall(r"\d+", name(unit)))
                for k, x in c.options.items():
                    want = [x["cost"]] if "cost" in x else [min(x["prices"].values()), max(x["prices"].values())]
                    self.assertLessEqual(set(map(str, want)), set(re.findall(r"\d+", name(x["unit"]))), k)
                piles = {r["type_name"]: r["resource"] for r in cli.units() if r["type_name"] in recipe.MINERALS}
                self.assertEqual(piles, {c.show(t): t["cost"] for t in c.tickets if c.show(t) in recipe.MINERALS})

    def test_swapped_map_leaves_nothing_behind(self):
        old = load()
        c = load(SNOW, "--unit", "tank=Zerg Hydralisk", "--unit", "hydra=Zerg Drone", "--unit", "goliath=Protoss Dragoon", "--unit", "goon=Protoss Probe")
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
        self.assertEqual(struct.unpack_from("<I", sections["UNIx"], 228 + drone * 4)[0] / 256, c.foes["hydra"]["hp"])

    def test_one_line_more_grows_the_map(self):
        """웨이브 한 줄과 복권 한 줄을 더하면 맵에도 그만큼 는다."""
        d = copy.deepcopy(next(load(p).d for p in [RIVER]))
        base = len(rules.triggers(design.make(d)))
        d["foes"]["more"] = {"unit": "Zerg Ultralisk", "hp": 9000}
        d["waves"].append({"send": [{"foe": "more", "count": 60}], "seconds": 100, "press": .5})
        x, y = d["places"]["homes"][0]
        t = d["tickets"][0]
        d["tickets"].append({**t, "id": "extra", "cost": 3, "pad": next(p for p in design.PADS if p not in {t["pad"] for t in d["tickets"]}),
                             "show": "Terran Civilian", "at": [x - 1, y - 7.5], "show_at": [x + 4, y - 8]})
        d["theme"]["tickets"]["extra"] = "덤 뽑기"
        c = design.make(d)
        self.assertEqual(list(land.problems(c, land.survey(c))), [])
        with tempfile.TemporaryDirectory() as tmp:
            cli, sections, text = self.make(tmp, c)
        self.assertGreaterEqual(len(rules.triggers(c)), base + 8)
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
            c.foes["scv"]["hp"] += 1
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


PIECE = os.path.join(design.HERE, "examples", "snow-hill", "options.json")
EUD = os.path.join(design.HERE, "examples", "snow-hill", "options-eud.json")


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class OptionTest(unittest.TestCase):
    """선택 항목 cut(체력 깎기)과 sell(되팔기)."""

    @classmethod
    def setUpClass(cls):
        cls.c = load(SNOW, "--options", PIECE)
        cls.cut, cls.sell = cls.c.options["cut"], cls.c.options["sell"]

    def world(self, seated=(1,), c=None):
        w = World(c or self.c, seated=seated)
        w.cycle((c or self.c).d["start"]["citizens"] + 5)
        return w

    # -- 꺼짐 --

    def test_nothing_changes_when_off(self):
        """options 가 없거나 비었으면 트리거·로케이션·이름에 선택 항목의 흔적이 없다."""
        for path in DESIGNS:
            plain = load(path)
            d = copy.deepcopy(plain.d)
            self.assertNotIn("options", d)
            d["options"] = {}
            empty = design.make(d)
            text = "\n".join(rules.triggers(plain))
            self.assertEqual(rules.triggers(empty), rules.triggers(plain))
            self.assertEqual(empty.boxes(), plain.boxes())
            self.assertFalse({"cut", "sell"} & set(plain.boxes()))
            for x in (rules.V_REST, rules.V_ARMY, rules.V_STAY, rules.V_HASTE, "Memory", "Modify Unit", '"cut"', '"sell"'):
                self.assertNotIn(x, text)
            self.assertEqual(balance_options.judge(plain, None), [])

    def test_on_only_adds_triggers(self):
        """켜도 뼈대의 트리거는 유닛 수를 세는 동작, 시작 글, 임무 목표만 다르다."""
        plain, on = rules.triggers(load()), rules.triggers(self.c)
        lost = [t for t in plain if t not in on]
        self.assertTrue(all("Create Unit" in t or "Mission Objectives" in t or "Leader Board" in t for t in lost), lost[:1])
        only = copy.deepcopy(self.c.d)
        del only["options"]["sell"]
        self.assertFalse([t for t in plain if t not in rules.triggers(design.make(only)) and "Create Unit" in t])

    # -- 빈자리와 나간 사람 --

    def test_options_work_from_any_seat(self):
        """P1 이 비었거나 나갔어도 깎기와 되팔기가 된다."""
        for seats, gone in (((3,), ()), ((2, 4), ()), ((1, 2, 3, 4), (1, 4))):
            w = self.world(seats)
            for p in gone:
                w.leave(p)
            p, x, cost = [s for s in seats if s not in gone][-1], self.cut, self.cut["cost"]
            me = f"Player {p}"
            w.units[FOE, self.c.unit("scv"), "way 0"] = 9
            w.ore[me] = cost
            self.assertEqual(self.ask(w, p), options.say(self.c, "cut", "done", left=x["uses"] - 1))
            self.assertEqual((w.ore[me], len(w.cuts)), (0, sum(not v.get("boss") for v in self.c.foes.values())))
            role, price = options.by_price(self.c)[0]
            w.units[me, self.c.unit(role), "sell"] = 1
            w.deaths[me, rules.V_ARMY] = self.sell["keep"] + 1
            w.cycle(self.sell["stay"] * design.TICK + 3)
            self.assertEqual((w.ore[me], w.count(me, self.c.unit(role))), (price, 0))

    # -- 체력 깎기 --

    def ask(self, w, p=1):
        """시민 한 명을 표시 유닛 옆으로 보낸다. 시민은 그대로 돌아와야 한다."""
        have = w.citizens(p)
        w.walk(p, "cut")
        w.cycle()
        self.assertEqual((w.citizens(p), w.count(f"Player {p}", self.c.unit("citizen"), "cut")), (have, 0))
        w.cycle(2)
        return w.said[f"Player {p}"][-1]

    def test_cut_pays_and_hits_every_wave_once(self):
        c, x = self.c, self.cut
        for seats in ((1,), (1, 2, 3)):
            w, cost = self.world(seats), x["cost"]
            w.units[FOE, c.unit("scv"), "way 0"] = 9
            w.ore["Player 1"] = cost - 1
            self.assertEqual(self.ask(w), options.say(c, "cut", "poor", cost=cost))
            self.assertEqual((w.cuts, w.ore["Player 1"]), ([], cost - 1))
            w.ore["Player 1"] = cost + 5
            self.assertEqual(self.ask(w), options.say(c, "cut", "done", left=x["uses"] - 1))
            self.assertEqual(w.ore["Player 1"], 5)
            self.assertEqual(w.cuts, [(v["unit"], x["percent"]) for v in c.foes.values() if not v.get("boss")])
            w.cycle(20)
            self.assertEqual([w.said[f"Player {p}"].count(options.say(c, "cut", "done", left=x["uses"] - 1)) for p in seats], [1] * len(seats))

    def test_cut_is_limited_for_the_whole_team(self):
        """간격과 횟수는 다 같이 쓴다. 같은 때에 둘이 눌러도 한 번만 나간다."""
        c, x = self.c, self.cut
        w = self.world((1, 2))
        w.units[FOE, c.unit("scv"), "way 0"] = 9
        w.ore["Player 1"] = w.ore["Player 2"] = 99999
        w.walk(1, "cut")
        w.walk(2, "cut")
        w.cycle(2)
        self.assertEqual((len(w.cuts), w.ore["Player 2"]), (sum(not v.get("boss") for v in c.foes.values()), 99999))
        for i in range(1, x["uses"] + 2):
            self.assertEqual(self.ask(w, 2), options.say(c, "cut", "wait" if i < x["uses"] else "empty"))
            w.cycle(x["rest"] * design.TICK)
            self.ask(w, 2)
            self.assertEqual(len(w.cuts), sum(not v.get("boss") for v in c.foes.values()) * min(i + 1, x["uses"]))
        self.assertEqual(w.deaths["Player 8", rules.V_REST], 0)

    def test_cut_is_not_wasted_on_an_empty_road(self):
        w = self.world()
        w.ore["Player 1"] = 99999
        self.assertEqual(self.ask(w), options.say(self.c, "cut", "wait"))
        self.assertEqual((w.cuts, w.ore["Player 1"]), ([], 99999))

    # -- 되팔기 --

    def give(self, w, **roles):
        """유닛을 되파는 자리에 세우고 가진 수를 맞춘다."""
        for role, k in roles.items():
            w.units["Player 1", self.c.unit(role), "sell"] += k
        w.deaths["Player 1", rules.V_ARMY] += sum(roles.values())

    def test_sell_one_by_one_cheapest_first(self):
        c, x, me = self.c, self.sell, "Player 1"
        w, full, price = self.world(), x["stay"] * design.TICK, x["prices"]
        w.deaths[me, rules.V_ARMY] = x["keep"]
        self.give(w, htank=1, vulture=1)
        w.cycle(full - 1)
        self.assertEqual(w.ore[me], 0)
        w.cycle()
        self.assertEqual((w.ore[me], w.count(me, c.unit("vulture")), w.count(me, c.unit("htank"))), (price["vulture"], 0, 1))
        w.cycle(design.TICK)
        self.assertEqual((w.ore[me], w.count(me, "Men", "sell")), (price["vulture"] + price["htank"], 0))
        self.assertEqual(w.said[me][-1], options.say(c, "sell", "done", name=c.name("htank"), price=price["htank"]))
        self.assertEqual(w.deaths[me, rules.V_ARMY], x["keep"])

    def test_sieged_tank_can_be_sold(self):
        w, x = self.world(), self.sell
        w.deaths["Player 1", rules.V_ARMY] = 99
        w.units["Player 1", design.SIEGE[self.c.unit("tank")], "sell"] = 1
        w.cycle(x["stay"] * design.TICK + 1)
        self.assertEqual(w.ore["Player 1"], x["prices"]["tank"])

    def test_passing_by_does_not_sell(self):
        w, x = self.world(), self.sell
        w.deaths["Player 1", rules.V_ARMY] = 99
        for _ in range(20):
            w.units["Player 1", self.c.unit("vulture"), "sell"] = 1
            w.cycle(x["stay"] * design.TICK - 2)
            del w.units["Player 1", self.c.unit("vulture"), "sell"]
            w.cycle(2)
        self.assertEqual(w.ore["Player 1"], 0)

    def test_last_units_and_jackpots_stay(self):
        c, x, me = self.c, self.sell, "Player 1"
        w = self.world()
        self.give(w, vulture=x["keep"] + 3)
        w.cycle(400)
        self.assertEqual((w.count(me, c.unit("vulture")), w.ore[me]), (x["keep"], 3 * x["prices"]["vulture"]))
        self.assertEqual(w.said[me].count(options.say(c, "sell", "last")), 1)               # 서 있는 동안 도배되지 않는다
        w = self.world()
        w.deaths[me, rules.V_ARMY] = 50
        self.give(w, hbattle=1)
        w.cycle(400)
        self.assertEqual((w.count(me, c.unit("hbattle")), w.ore[me], w.said[me].count(options.say(c, "sell", "no"))), (1, 0, 1))

    def test_counting_what_you_own(self):
        """처음 받은 유닛과 당첨 유닛을 빠짐없이 센다. 여러 기짜리도 그 수만큼."""
        d = copy.deepcopy(self.c.d)
        d["start"]["units"] = ["ghost", "tank"]
        c = design.make(d)
        w, me = self.world(c=c), "Player 1"
        t = next(t for t in c.tickets if t["id"] == "bulk")
        for _ in range(12):
            w.units[me, c.unit("citizen"), "P1 home"] += t["cost"]
            w.walk(1, f"pad {t['id']}", t["cost"])
            w.cycle(3)
        have = sum(w.count(me, c.unit(r)) for r in c.units)
        self.assertGreater(have, 10)
        self.assertEqual(w.deaths[me, rules.V_ARMY], have)

    def test_scratching_and_selling_is_not_a_business(self):
        """유닛 복권을 긁어 다 되팔기를 되풀이해도 시민은 늘지 않고, 미네랄은 미네랄 복권의 절반을 넘지 않는다."""
        c, me = self.c, "Player 1"
        best = max(options.ore(t) for t in c.tickets)
        for t in c.tickets:
            self.assertLessEqual(options.resale(c, t), best * options.RESALE)
        t = next(t for t in c.tickets if t["id"] == "unit")
        w = self.world()
        w.deaths[me, rules.V_ARMY] = self.sell["keep"]
        for _ in range(60):
            w.units[me, c.unit("citizen"), "P1 home"] += 1
            have = w.citizens()
            w.walk(1, "pad unit")
            w.cycle(2)
            for key in [k for k in w.units if k[0] == me and k[1] != c.unit("citizen")]:
                w.units[me, key[1], "sell"] += w.units.pop(key)
            w.cycle(self.sell["stay"] * design.TICK + 5)
            self.assertEqual((w.citizens(), w.count(me, "Men", "sell")), (have - 1, 0))
        self.assertLess(w.ore[me] / 60, best * options.RESALE)

    def test_sale_gives_only_ore_and_never_takes_citizens(self):
        """시민은 서 있어도 안 팔리고, 유닛을 팔아도 가스(처치 수)와 줄 시민은 그대로다."""
        c, me = self.c, "Player 1"
        w = self.world()
        w.deaths[me, rules.V_ARMY] = 50
        w.gas[me] = 3
        have = w.citizens()
        w.walk(1, "sell")
        w.cycle(400)
        self.assertEqual((w.citizens(), w.ore[me], w.deaths[me, rules.V_ARMY]), (have, 0, 50))
        self.assertEqual(w.take(me, c.unit("citizen"), "sell"), 1)
        w.cycle(2)
        self.give(w, tank=1)
        w.cycle(self.sell["stay"] * design.TICK + 5)
        self.assertEqual((w.ore[me], w.gas[me], w.deaths[me, rules.V_PAY], w.citizens()), (self.sell["prices"]["tank"], 3, 0, have - 1))

    def test_options_leave_the_draw_and_the_kills_alone(self):
        """추첨 스위치를 읽거나 바꾸지 않고, 적을 바로 죽이지 않고, 체력은 적의 것만 고친다."""
        for text in map("\n".join, (rules._cut(self.c), rules._sell(self.c))):
            self.assertNotRegex(text, r"Switch|Kill Unit|Score|gas|randomize")
        hit = re.findall(r'Modify Unit Hit Points\("([^"]+)"', "\n".join(rules.triggers(self.c)))
        self.assertEqual(set(hit), {FOE})

    # -- 거절 --

    def refused(self, word, change):
        d = copy.deepcopy(self.c.d)
        change(d["options"])
        with self.subTest(word), self.assertRaisesRegex(design.CliError, word):
            design.make(d)

    def test_bad_values_are_refused(self):
        put = lambda k, **kw: lambda o: o[k].update(kw)
        text = lambda k, **kw: lambda o: o[k]["text"].update(kw)
        prices = lambda **kw: lambda o: o["sell"]["prices"].update(kw)
        for word, change in (
                ("options.heal: 모르는 선택 항목", lambda o: o.update(heal={})), ("options.cut.cost: 빠졌습니다", lambda o: o["cut"].pop("cost")),
                ("options.cut.price: 모르는 칸", put("cut", price=3)), ("options.cut.percent: 정수", put("cut", percent="40")),
                ("options.cut.at: \\[x, y\\]", put("cut", at=[1])), ("options.cut.text.heal: 빠졌습니다", lambda o: o["cut"]["text"].pop("heal")),
                ("\\{costs\\} 가 있어야", text("cut", name="깎기")), ("\\{range\\} 가 있어야", text("sell", name="되팔기")),
                ("options.cut.cost: 정수", put("cut", cost=[10, 20])), ("options.cut.cost: 미네랄 1~5000", put("cut", cost=0)),
                ("options.cut.percent: 20~40", put("cut", percent=80)), ("options.cut.uses: 1~5", put("cut", uses=30)),
                ("options.cut.rest: 30~300", put("cut", rest=5)), ("크리터", put("cut", unit="Ursadon (Ice World Critter)")),
                ("모르는 유닛", put("cut", unit="Dark Wizard")), ("땅에 서 있는", put("sell", unit="Protoss Observer")),
                ("쓰고 있습니다", put("cut", unit="Terran SCV")), ("쓰고 있습니다", put("sell", unit=self.cut["unit"])),
                ("쓰고 있습니다", put("sell", unit="Terran Siege Tank (Siege Mode)")),
                ("쓸 수 없는 칸", text("cut", wait="{cost}")), ("\\{left\\} 가 있어야", text("cut", done="깎았습니다")), ("조사", text("sell", no="유닛을(를) 못 팝니다")),
                ("모르는 역할", prices(dragon=3)), ("더 센 ghost", prices(vulture=15, ghost=9)), ("값이 모두 같습니다", lambda o: o["sell"].update(prices={"ghost": 5, "tank": 5})),
                ("돈벌이", prices(vulture=60, ghost=61, goliath=62, tank=63, hmarine=64, hghost=65, hgoliath=65, htank=66)),
                ("options.sell.keep: 1~20", put("sell", keep=0)), ("options.sell.stay: 2~10", put("sell", stay=0)),
                ("options.sell.text.no: 못 파는", lambda o: o["sell"]["text"].pop("no")), ("나올 일이 없는", prices(wraith=46, battle=47, hbattle=48))):
            self.refused(word, change)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"options": {}, "limit": [1]}, f)
            with self.assertRaisesRegex(design.CliError, "options 칸 하나만"):
                load(SNOW, "--options", path)

    def test_bad_places_are_refused(self):
        ground = land.survey(self.c)
        self.assertEqual(list(land.problems(self.c, ground)), [])
        for word, name, at in (("복권방 안의", "cut", [32, 32]), ("새로 나온 시민", "cut", [80, 12]), ("비콘과 겹칩니다", "cut", [73, 13]),
                               ("유닛 자리 안의", "sell", [80, 8]), ("새로 나온 당첨 유닛", "sell", [30, 33])):
            d = copy.deepcopy(self.c.d)
            d["options"][name]["at"] = at
            with self.subTest(word):
                self.assertRegex("\n".join(land.problems(design.make(d), ground)), word)

    def test_notes_tell_every_field(self):
        with open(os.path.join(design.HERE, "NOTES.md"), encoding="utf-8") as f:
            table = f.read().partition("## 선택 항목")[2].partition("\n## ")[0]
        for name in options.FIELDS:
            part = table.partition(f"**`options.{name}`**")[2].partition("**`options.")[0]
            for k in (*options.FIELDS[name], *options.TEXTS[name]):
                self.assertIn(f"`{k}`", part, f"options.{name}.{k} 가 NOTES 의 표에 없다")

    # -- 맵 --

    def test_map(self):
        """만든 맵에 표시 유닛·로케이션·이름이 있고, 글은 모두 설계에서 온다."""
        def mark(x):
            return "§" + x if isinstance(x, str) else {k: mark(v) for k, v in x.items()} if isinstance(x, dict) else [mark(v) for v in x]
        c = design.make(self.c.d)
        c.theme, c.unit_names = mark(c.theme), mark(c.unit_names)
        for x in c.options.values():
            x["text"] = mark(x["text"])
        with tempfile.TemporaryDirectory() as tmp:
            cli, sections, text = MapTest.make(self, tmp, c)
            spots = cli.run("location", "list", cli.path)
        self.assertTrue(re.search(r"\bcut\b", spots) and re.search(r"\bsell\b", spots))
        everything = MapTest.strings(sections)
        lines = [ln for s in everything for ln in s.splitlines() if re.search("[가-힣]", ln)]
        self.assertEqual([ln for ln in lines if "§" not in ln or "{" in ln], [])
        for k in c.options:
            self.assertIn(options.say(c, k, "name"), everything)
        self.assertEqual(text.count("Modify Unit Hit Points"), sum(not x.get("boss") for x in c.foes.values()) * c.players)
        with self.assertRaisesRegex(design.CliError, "이미 씁니다"), tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"unit_settings": [{"unit": self.sell["unit"], "hp": 5}]}, f)
            recipe.load_extra(self.c, None, path)


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class EudTest(unittest.TestCase):
    """선택 항목 eud_haste: 한 사람이 내면 모두의 공격 간격이 짧아진다."""

    @classmethod
    def setUpClass(cls):
        cls.c = load(SNOW, "--options", EUD)
        cls.x = cls.c.options["eud_haste"]

    def world(self, seated=(1,)):
        w = World(self.c, seated=seated)
        w.cycle(self.c.d["start"]["citizens"] + 5)
        return w

    def say(self, key, **kw):
        return options.say(self.c, "eud_haste", key, **kw)

    def cooldowns(self, w):
        """무기 번호 → 메모리에 적힌 공격 간격. 마스크 밖의 바이트는 건드리지 않은 것이다."""
        first = (options.COOLDOWNS - options.DEATHS) // 4
        return {(at - first) * 4 + i: value >> 8 * i & 255 for at, (value, mask) in w.memory.items() for i in range(4) if mask >> 8 * i & 255}

    def test_one_pays_everyone_is_faster(self):
        c, w = self.c, self.world((1, 2, 3))
        base, cost = options.swift_weapons(c), options.price(c, 3, 0)
        self.assertEqual(self.cooldowns(w), base)                               # 시작할 때는 원래 값이다
        have = w.citizens(2)
        w.ore["Player 2"] = cost + 7
        w.walk(2, "eud_haste")
        w.cycle(30)
        self.assertEqual([w.ore[f"Player {p}"] for p in (1, 2, 3)], [0, 7, 0])
        self.assertEqual((w.citizens(2), w.count("Player 2", c.unit("citizen"), "eud_haste")), (have, 0))
        done = self.say("done", level=1, faster=options.faster(self.x["cooldown"][0]))
        self.assertEqual([w.said[f"Player {p}"].count(done) for p in (1, 2, 3)], [1, 1, 1])
        self.assertEqual([w.said[f"Player {p}"].count(self.say("paid", cost=cost)) for p in (1, 2, 3)], [0, 1, 0])
        self.assertEqual(self.cooldowns(w), {k: round(v * self.x["cooldown"][0] / 100) for k, v in base.items()})

    def test_two_at_once_pay_once(self):
        w, cost = self.world((1, 2)), options.price(self.c, 2, 0)
        for p in (1, 2):
            w.ore[f"Player {p}"] = 9999
            w.walk(p, "eud_haste")
        w.cycle(self.x["rest"] * design.TICK - 2)
        self.assertEqual((w.ore["Player 1"], w.ore["Player 2"], w.deaths["Player 8", rules.V_HASTE]), (9999 - cost, 9999, 1))
        self.assertIn(self.say("wait"), w.said["Player 2"])
        w.cycle(5)
        self.assertEqual(w.deaths["Player 7", rules.V_LOCK], 0)

    def test_every_step_costs_more_until_the_top(self):
        c, w, me = self.c, self.world(), "Player 1"
        last = options.swift_weapons(c)
        for level, percent in enumerate(self.x["cooldown"]):
            cost = options.price(c, 1, level)
            w.ore[me] = cost - 1
            w.walk(1, "eud_haste")
            w.cycle(3)
            self.assertEqual((w.said[me][-1], w.ore[me]), (self.say("poor", cost=cost), cost - 1))
            w.ore[me] = cost
            w.walk(1, "eud_haste")
            w.cycle(self.x["rest"] * design.TICK + 3)
            now = self.cooldowns(w)
            if level + 1 < len(self.x["cooldown"]):                             # 오를 때마다 다음 값을 알린다
                self.assertEqual(w.said[me][-1], self.say("next", cost=options.price(c, 1, level + 1)))
            self.assertEqual((w.ore[me], w.deaths["Player 8", rules.V_HASTE]), (0, level + 1))
            self.assertTrue(all(options.SHORTEST <= now[k] < last[k] for k in last))
            last = now
        w.ore[me] = 99999
        w.walk(1, "eud_haste")
        w.cycle(3)
        self.assertEqual((w.said[me][-1], w.ore[me]), (self.say("top"), 99999))

    def test_only_prize_weapons_change(self):
        """시즈 모드와 포탑의 무기까지 모두 들어가고, 적의 무기는 하나도 없다."""
        c, mine = self.c, set(options.swift_weapons(self.c))
        for role in c.units:
            self.assertLessEqual(options.held(c, c.unit(role)), mine)
        self.assertLessEqual(options.held(c, design.SIEGE[c.unit("tank")]), mine)
        self.assertFalse(mine & set().union(*(options.held(c, w["unit"]) for w in c.foes.values())))
        # 공중만 치는 무기의 값은 표에서 온다. 빠진 것이 없어야 한다
        base = options.base_cooldowns(c)
        self.assertEqual([st["name"] for st in c.stats.values() if st["air_weapon"] < 130 and not base.get(st["air_weapon"])], [])

    def test_bad_values_are_refused(self):
        def refused(word, change):
            d = copy.deepcopy(self.c.d)
            change(d)
            with self.subTest(word), self.assertRaisesRegex(design.CliError, word):
                design.make(d)
        put = lambda **kw: lambda d: d["options"]["eud_haste"].update(kw)
        text = lambda **kw: lambda d: d["options"]["eud_haste"]["text"].update(kw)
        for word, change in (("eud_haste.cost: 정수", put(cost=[10])), ("eud_haste.cooldown: 정수", put(cooldown=[.9])),
                             ("eud_haste.cooldown: 단계마다", put(cooldown=[90, 40])), ("eud_haste.cooldown: 단계마다", put(cooldown=[90, 88])),
                             ("eud_haste.cooldown: 단계마다", put(cooldown=[])), ("eud_haste.rest: 5~60", put(rest=0)),
                             ("text.about: 맵 설명", text(about="빨라집니다.")), ("\\{level\\} 가 있어야", text(done="빨라졌습니다")),
                             ("같은 무기를 씁니다", lambda d: d["foes"]["scv"].update(unit="Terran Siege Tank (Siege Mode)"))):
            refused(word, change)

    def test_added_enemy_with_the_same_weapon_is_refused(self):
        unit = design.SIEGE[self.c.unit("tank")]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"units": [{"unit": unit, "x": 9, "y": 9, "owner": 7}]}, f)
            with self.assertRaisesRegex(design.CliError, "같은 무기"):
                recipe.load_extra(self.c, None, path)
            recipe.load_extra(load(), None, path)                                # 꺼져 있으면 상관없다
            path = os.path.join(tmp, "x.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write(f'Trigger("Player 7"){{\nConditions:\n\tAlways();\n\nActions:\n\tCreate Unit("Player 7", "{unit}", 1, "cave 1");\n}}')
            with self.assertRaisesRegex(design.CliError, "같은 무기"):
                recipe.load_extra(self.c, path)

    def test_places(self):
        both = copy.deepcopy(self.c.d)
        both["options"].update(copy.deepcopy(load(SNOW, "--options", PIECE).d["options"]))
        ground = land.survey(self.c)
        self.assertEqual(list(land.problems(design.make(both), ground)), [])     # 셋을 다 켜도 자리가 안 겹친다
        both["options"]["eud_haste"]["at"] = [83, 9]
        self.assertRegex("\n".join(land.problems(design.make(both), ground)), "options.cut 의 자리와 겹칩니다")

    def test_map(self):
        """켠 맵에는 적은 만큼만 EUD 가 있고 맵 설명이 그것을 알린다. 끈 맵에는 하나도 없다."""
        with tempfile.TemporaryDirectory() as tmp:
            cli, _, text = MapTest.make(self, tmp, self.c)
            want = sum(len(options.memory(self.c, i)) for i in range(len(self.x["cooldown"]) + 1))
            self.assertEqual(text.count("Memory"), want)
            self.assertIn(f"EUD {want}군데", cli.run("eud", "list", cli.path))
            self.assertRegex(cli.run("eud", "check", cli.path), r"안 되는 자리 : 0(.|\n)*쓰기가 막힌 자리 +: 0(.|\n)*경계가 아닌 자리: 0(.|\n)*모르는 자리 +: 0")
            self.assertIn(self.say("about"), cli.run("info", cli.path))
            self.c.options["eud_haste"]["cooldown"][-1] -= 5                    # 맵과 설계가 다르면 알아챈다
            try:
                self.assertRegex("\n".join(recipe.verify(cli, self.c)), "메모리 자리")
            finally:
                self.c.options["eud_haste"]["cooldown"][-1] += 5
        with tempfile.TemporaryDirectory() as tmp:
            cli, _, _ = MapTest.make(self, tmp, load())
            self.assertIn("EUD 로 쓰이는 조건·동작이 없습니다", cli.run("eud", "list", cli.path))
            self.assertNotIn("EUD", cli.run("info", cli.path))


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class SayTest(unittest.TestCase):
    """사용자가 할 법한 말이 코드를 고치지 않고 설계만으로 되는가. NOTES.md 의 "사용자가 이렇게 말하면" 표와 짝이다."""

    def done(self, path, change, *more):
        """고친 설계가 검사를 통과하고, 한 판이 끝까지 돈다. more 는 더 볼 것."""
        c = design.make(broken(change, path))
        self.assertEqual(list(land.problems(c, land.survey(c))), [])
        w = RuleTest.finish(self, c)
        self.assertEqual(w.ended, {"Player 1": "Victory"})
        return c, "\n".join(rules.triggers(c))

    world = RuleTest.world

    @staticmethod
    def ticket(d, i):
        return next(t for t in d["tickets"] if t["id"] == i)

    def test_no_boss(self):
        def change(d):
            for w in d["waves"]:
                w["send"] = [s for s in w["send"] if not d["foes"][s["foe"]].get("boss")]
            d["foes"] = {k: v for k, v in d["foes"].items() if not v.get("boss")}
        self.assertNotIn("Torrasque", self.done(SNOW, change)[1])

    def test_two_gates_by_turns(self):
        def change(d):
            for i, w in enumerate(d["waves"]):
                for s in w["send"]:
                    s["caves"] = [i % 2 + 1]
        c, _ = self.done(SNOW, change)
        self.assertEqual([c.gates(w["send"][0]) for w in c.waves[:3]], [[1], [2], [1]])

    def test_ten_minutes(self):
        def change(d):
            del d["waves"][2:8]
            d["foes"] = {k: v for k, v in d["foes"].items() if any(s["foe"] == k for w in d["waves"] for s in w["send"])}
        self.assertLess(self.done(SNOW, change)[0].length() * .0112, 12)

    def test_square_base_on_another_tileset(self):
        name = {"Rusty Pit": "Substructure Panels", "Low Platform": "Substructure", "Platform": "Floor", "Plating": "Plating", "Solar Array": "Roof", "Dark Platform": "Substructure Plating"}

        def change(d):
            d["map"].update(tileset="installation", ground="Bottomless Pit", doodads=[])
            for b in d["map"]["blocks"]:
                b["terrain"] = name[b["terrain"]]
        self.done(STATION, change)

    def test_only_unit_tickets(self):
        def change(d):
            d["tickets"] = [t for t in d["tickets"] if t["id"] in ("unit", "hero", "air")]
            d["jackpots"] = ["hbattle"]
            d["waves"][0]["gift"] = {"minerals": 40}
            d["theme"]["messages"]["gift"] = "\x07선물: {prize}"
        d = self.done(SNOW, lambda d: (change(d), [d["units"].pop(k) for k in ()]))[0]
        self.assertEqual({design.prize(k)[0] for t in d.tickets for k in design.slots(t)}, {"unit", "none"})

    def test_one_in_a_hundred(self):
        def change(d):
            self.ticket(d, "air")["slots"] = {"none": 32, "wraith*2": 16, "battle": 15, "hbattle*3": 1}
            d["jackpots"] = ["hbattle*3"]
        c, text = self.done(SNOW, change)
        self.assertIn('"Switch6", randomize', text)
        self.assertIn("1/64", text)

    def test_pure_luck(self):
        c, text = self.done(SNOW, lambda d: (d.pop("pity"), d.pop("aid")))
        self.assertNotIn(c.theme["messages"]["aid"][2:8], text)

    def test_kill_them_all_at_the_end(self):
        def change(d):
            d["rules"]["win"] = "clear"
            d["theme"]["messages"]["late"] = "\x06시간 안에 다 못 잡았습니다."
        self.done(SNOW, change)

    def test_citizens_every_wave(self):
        def change(d):
            for w in d["waves"]:
                w["gift"] = {"citizens": 2}
        c, text = self.done(SNOW, change)
        self.assertEqual(text.count("이번 웨이브 선물"), len(c.waves))

    def test_armored_enemy(self):
        """방어력은 한 발이 약한 유닛일수록 크게 깎는다."""
        plain, hard = (balance.Table(c, land.survey(c)) for c in (load(), self.done(SNOW, lambda d: d["foes"]["zealot"].update(armor=20))[0]))
        i = plain.names.index("zealot")
        left = {r: hard.rate(r, 0, i) / plain.rate(r, 0, i) for r in ("ghost", "battle")}
        self.assertLess(left["ghost"], left["battle"] - .1)

    def test_each_line_has_its_price(self):
        c, _ = self.done(SNOW, lambda d: d["upgrades"].update(lines={"battle": {"cost": 9, "step": 4}, "ghost": {"cost": 1, "step": 0}}))
        self.assertEqual([c.up(u)["cost"] for u in c.upgrades()], [1, 1, 9])

    def test_no_upgrades(self):
        def change(d):
            d.pop("upgrades")
            d["tickets"].remove(self.ticket(d, "ore"))
            d["places"].pop("yards")
        self.assertEqual(self.done(SNOW, change)[0].yard(), [])

    def test_see_the_whole_map(self):
        c, _ = self.done(SNOW, lambda d: (d["map"].update(reveal=["all"]), d.update(bend={"reveal": "맵 다 보이게 해 줘"})))
        ground = land.survey(c)
        self.assertGreater(len(land.lamps(c, ground, 9)), len(land.lamps(load(), ground, 9)))


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class SeedTest(unittest.TestCase):
    def test_examples_stand_on_any_seed(self):
        """CLI 가 절벽 변종을 어떻게 뽑아도 두 예시의 지형이 기준을 지킨다. 길이 벽에 붙어 있으면 여기서 걸린다."""
        old = os.environ.get("SPLASH_SEED")
        try:
            for path in DESIGNS:
                c, seen = load(path), set()
                for seed in ("1", "3", "7"):
                    os.environ["SPLASH_SEED"] = seed
                    ground = land.survey(c)
                    seen.add(str(ground.grid))
                    with self.subTest(path=path, seed=seed):
                        self.assertEqual(list(land.problems(c, ground)), [])
                if c.map.get("paint"):                                          # 네모로 깐 땅에는 뽑는 절벽이 없다
                    self.assertGreater(len(seen), 1)                                # 씨앗마다 정말 다시 쟀는지
        finally:
            os.environ.pop("SPLASH_SEED", None)
            if old is not None:
                os.environ["SPLASH_SEED"] = old


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class OptionBalanceTest(unittest.TestCase):
    """선택 항목의 쓸모. 셈이 많아 따로 돌린다."""

    def test_herd_keeps_the_damage_it_took(self):
        h = balance_options.Herd(100)
        h.add(4)
        self.assertEqual((h.hit(130, 0), h.n), (1, 3))          # 하나 죽고 다음 것이 70 남는다
        self.assertEqual(h.hit(70, 0), 1)
        h.hit(120, 0)
        self.assertEqual(h.n, 1)
        h.hit(30, 0)                                            # 50 남았던 것이 20..50 사이로 준다
        self.assertEqual((h.cut(.6), h.hit(59, 0), h.hit(1, 0)), (1, 0, 1))                 # 60 으로 도로 찬다
        h = balance_options.Herd(100)
        h.add(5)
        self.assertEqual((h.hit(495, 1), h.hit(5, 1)), (0, 5))  # 고르게 맞으면 한꺼번에 죽는다

    def test_useful_but_not_the_answer(self):
        """예시는 모든 기준을 지키고, 헐값 깎기는 너무 쉽거나 고민이 없다고 알려 준다."""
        c = load(SNOW, "--options", PIECE)
        ground = land.survey(c)
        self.assertEqual(balance_options.judge(c, ground), [])

        def judged(change, **kw):
            d = copy.deepcopy(c.d)
            change(d["options"])
            return "\n".join(balance_options.judge(design.make(d, strict=False), ground, **kw))

        def cheap(o):
            del o["sell"]
            o["cut"].update(cost=1, uses=5, rest=30, percent=20)
        self.assertRegex(judged(cheap, n=10), "선택 항목을 잘 쓰면 승률|돈이 되는 대로 쓰는 것")

    def test_haste_is_a_choice(self):
        """예시는 모든 기준을 지키고, 헐값이면 너무 쉽다고, 못 살 값이면 쓸모없다고 거절된다."""
        c = load(SNOW, "--options", EUD)
        ground = land.survey(c)
        self.assertEqual(balance_options.judge(c, ground), [])
        for cost, word in ((3, "선택 항목을 잘 쓰면 승률"), (4000, "나아지지 않습니다|항목 덕이 아닙니다")):
            d = copy.deepcopy(c.d)
            d["options"]["eud_haste"]["cost"] = cost
            self.assertRegex("\n".join(balance_options.judge(design.make(d, strict=False), ground, n=20)), word)


if __name__ == "__main__":
    unittest.main()
