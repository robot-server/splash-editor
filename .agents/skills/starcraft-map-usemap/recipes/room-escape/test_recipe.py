#!/usr/bin/env python3
"""레시피 시험. 배운 맵 없이 돈다.

    python3 test_recipe.py            # 모두 (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)
    python3 test_recipe.py Flow       # 트리거만. 나눠서 나란히 돌릴 때: Flow, Skill, Refuse, Built
"""
import copy
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest

import engine
import form
import kinds
import likeness
import recipe
import rules
import skill
from compare_maps import load, table

HERE = os.path.dirname(os.path.realpath(__file__))
NAMES = ("station", "desert", "bunker", "snow")
STATS = recipe.unit_stats()
SCRIPTS = os.path.join(HERE, "..", "..", "scripts")


def design(name="station"):
    return recipe.load(os.path.join(HERE, "examples", name + ".json"))


def room(d, kind):
    return next(m for m in d["rooms"] if m["kind"] == kind)


def lives(d, n, mode=0):
    d["modes"][mode]["lives"] = n
    return d


def said(w, who, words):
    return [t for t, p, s in w.said if p == who and words in s]


def presets(path):
    """저장된 맵에서 Create Unit with Properties 가 게임에서 읽을 성질 → 그 성질로 나오는 유닛들. 트리거의 번호 M 은 M-1 째 자리를 읽는다."""
    chk, out = load(path), {}
    ids = {v["id"]: k for k, v in STATS.items()}
    for o in range(0, len(chk["TRIG"]) - 2399, 2400):
        for q in range(o + 320, o + 2368, 32):
            if chk["TRIG"][q + 26] == 11:
                slot, unit = struct.unpack_from("<IH", chk["TRIG"], q + 20)
                able, fields, _owner, _hp, _shield, energy, _ore, _hangar, state = struct.unpack_from("<HHBBBBIHH", chk["UPRP"], (slot - 1) * 20)
                what = "마나 100%" if fields & 8 and energy == 100 and not state else "무적" if able & state & 16 else "빈 자리"
                out.setdefault(what, set()).add(ids[unit])
    return out


class Flow(unittest.TestCase):
    """트리거를 그대로 돌려 본다."""

    def test_everyone_wins(self):
        for name in NAMES:
            d = design(name)
            for present in ((1,), (3,), (d["players"],), (2, 4), tuple(range(1, d["players"] + 1))):
                w = engine.run(d, STATS, present, neutral=len(present) != 1)
                self.assertEqual(w.ended, {f"Player {p}": "Victory" for p in present}, (name, present))
                self.assertEqual(w.ignored, [], "게임이 무시하는 자리에 적었다")
                self.assertFalse([u for u in w.units if u[1] == d["gate"]], "문이 안 열렸다")
                rooms = [s for _, s, ph in w.trail if ph == rules.PLAY]
                self.assertEqual(rooms, list(range(1, len(d["rooms"]) + 1)), "방을 건너뛰었다")

    def test_every_mode_wins(self):
        for name in NAMES:
            for m in design(name)["modes"]:
                self.assertEqual(engine.run(design(name), STATS, (2,), m["id"]).ended, {"Player 2": "Victory"}, (name, m["id"]))

    def test_every_room_can_fail_and_retry(self):
        """방마다 한 번씩 져도 되살아나 다시 깬다. 한 번에 깨야 주는 보상은 못 받는다."""
        for name in NAMES:
            d = design(name)
            solo = [n for n, m in enumerate(d["rooms"], 1) if m["kind"] != "bays"]
            w = engine.run(lives(d, len(solo) + 1), STATS, (1,), good=lambda who, n, k: k != 1)
            self.assertEqual(w.ended, {"Player 1": "Victory"}, (name, w.trail))
            self.assertEqual(w.score["Player 1", "Custom"], 1, "방마다 목숨이 하나씩만 줄어야 한다")

    def test_lives_run_out(self):
        """원본: 한 명이라도 목숨을 다 쓰면 모두 진다. alone 이면 그 사람만 지고 나머지는 계속한다."""
        for name in ("station", "desert"):
            d = design(name)
            w = engine.run(d, STATS, (1, 2), good=lambda who, n, k: who == "Player 2")
            self.assertEqual(w.ended, {"Player 1": "Defeat", "Player 2": "Defeat"}, name)
            self.assertTrue(said(w, "Player 2", re.split("[\2-\7]", d["text"]["out"])[1]), "왜 졌는지 모두가 읽어야 한다")
            self.assertEqual(w.score["Player 1", "Custom"], 0)
        d = design()
        d["modes"][0]["fall"] = "alone"
        w = engine.run(d, STATS, (1, 2), good=lambda who, n, k: who == "Player 2")
        self.assertEqual(w.ended, {"Player 1": "Defeat", "Player 2": "Victory"})

    def test_first_room_ends_in_one_moment(self):
        """원본: 모두 서 있는 그 순간 끝난다. 한 명이라도 비면 안 끝난다. need 를 적으면 그만큼 모아야 끝난다."""
        for need in (None, 60):
            d = design()
            if need:
                d["rooms"][0]["need"] = need
            full, gone = [], []

            def each(w):
                if w.var("stage") == 1 and w.var("phase") == rules.PLAY and not w.var("open"):
                    full.append(all(w.find(rules.TEAM, d["runner"], f"r1 bay{i}") for i in (1, 2, 3)))
                    gone.append(w.t)
            w = engine.World(d, STATS, recipe.triggers(d), recipe.locations(d), recipe.fixed_units(d), (1, 2, 3))
            bot = engine.Bot(w)
            think = bot.think
            bot.think = lambda who: think(who) if who != "Player 3" or w.t > 300 else bot.go(who, "r1 back") if w.var("phase") == rules.PLAY and w.var("stage") == 1 else think(who)
            bot.play(40000, each)
            self.assertEqual(set(w.ended.values()), {"Victory"})
            self.assertGreater(max(gone), 300, "한 명이 비었는데 끝났다")
            self.assertEqual(sum(full) < 5, need is None, sum(full))

    def test_siege_is_crossed_together(self):
        """원본: 시즈 방은 칸이 찼는지 안 본다. 여럿이 한 통로를 함께 건너고, 깬 사람이 나가도 남은 사람과 폭탄은 그대로다."""
        for name, want in (("station", 3), ("bunker", 2)):       # bunker 는 queue 를 켜서 칸이 둘이다
            d, most = design(name), [0]
            i = next(n for n, m in enumerate(d["rooms"], 1) if m["kind"] == "siege")

            def each(w):
                if w.var("stage") == i and w.var("phase") == rules.PLAY:
                    most[0] = max(most[0], sum(1 <= w.var("in", p) <= 7 for p in w.present))
            self.assertEqual(set(engine.run(d, STATS, (1, 2, 3), each=each).ended.values()), {"Victory"})
            self.assertEqual(most[0], want, name)

    def test_mine_room(self):
        """원본의 마지막 방: 줄에 들어가면 마인이 하나 생기고 무적이 풀린다. 모두 맞는 쪽이라야 막대가 나아가고, 틀리면 되돌아간다. 막대가 끝에 닿은 채 count 초를 세면 끝난다."""
        d = design()
        i, m = next((n, m) for n, m in enumerate(d["rooms"], 1) if m["kind"] == "mine")
        text = recipe.triggers(d)
        self.assertEqual(len(re.findall(r'Create Unit\("Player 8", "Vulture Spider Mine", 1', text)), 7)
        self.assertIn(f'Set Invincibility("Current Player", "{d["runner"]}", "r{i}b1 arena", disabled)', text)
        w = engine.World(d, STATS, text, recipe.locations(d), recipe.fixed_units(d), (1, 2))
        bot, seen, start = engine.Bot(w), [], [None]
        side = bot.mine

        def mine(who, *a):                   # 2번은 도중에 한동안 가운데에 서 있는다
            start[0] = start[0] or w.t
            if who == "Player 2" and 100 < w.t - start[0] < 220 and w.var("clock", who) > m["calm"] + 1:
                return bot.go(who, f"r{i}b{w.var('in', who)} post")
            return side(who, *a)
        bot.mine = mine

        def each(w):
            walker = w.find(rules.SYSTEM, m["units"]["walker"])
            if w.var("stage") == i and w.var("phase") == rules.PLAY and walker and start[0]:
                seen.append((w.t - start[0], walker[0][2], w.var("hold"), len(w.find(rules.SYSTEM, kinds.MINE_T))))
        bot.play(40000, each)
        self.assertEqual(set(w.ended.values()), {"Victory"})
        at = {t: x for t, x, *_ in seen}
        self.assertGreater(at[100], at[60])
        self.assertLess(at[215], at[115], "틀린 사람이 있는데 막대가 안 되돌아간다")
        self.assertGreaterEqual(max(h for *_, h, _ in seen), m["count"] * 12 - 1)
        self.assertEqual(max(n for *_, n in seen), 2, "한 사람에 마인 하나")
        self.assertEqual(w.find(rules.SYSTEM, kinds.MINE_T) + w.find(rules.SYSTEM, m["units"]["walker"]), [], "끝나면 치운다")
        self.assertEqual(len(said(w, "Player 1", "\\x03")) >= m["count"], True)

    def test_mine_exit_costs_nothing(self):
        d = design()
        i, m = next((n, m) for n, m in enumerate(d["rooms"], 1) if m["kind"] == "mine")
        m["arena"]["exit"] = [10.5, 9]
        w = engine.World(d, STATS, recipe.triggers(d), recipe.locations(d), recipe.fixed_units(d), (1,))
        bot, out = engine.Bot(w), [0]
        side = bot.mine

        def mine(who, n, b, *a):
            if out[0] < 1 and w.var("clock", who) > 60:
                out[0] += 1
                return bot.go(who, f"r{i}b{b} exit")
            return side(who, n, b, *a)
        bot.mine = mine
        bot.play()
        self.assertEqual((w.ended, out, w.score["Player 1", "Custom"]), ({"Player 1": "Victory"}, [1], d["modes"][0]["lives"]))

    def test_gun_clock(self):
        """원본: 시계가 다 걸어오기 전에 모두 잡아야 한다."""
        d = design()
        i = next(n for n, m in enumerate(d["rooms"], 1) if m["kind"] == "gun")
        w = engine.World(d, STATS, recipe.triggers(d), recipe.locations(d), recipe.fixed_units(d), (1,))
        bot = engine.Bot(w)
        gun, late = bot.gun, [0]

        def idle(who, n, b, m, u, good):     # 떨어뜨리지는 않고, 닿기 전에 처음으로 돌려놓는다
            if w.tried_ == 1:
                for x in w.find(rules.SYSTEM, u["foe"][0], f"r{i}b{b} arena"):
                    x[2:] = [*w.middle(f"r{i}b{b} way1_1"), None]
                late[0] = w.var("clock", who)
            else:
                gun(who, n, b, m, u, good)
        w.tried_ = 0
        bot.gun = lambda who, n, b, m, u, good: (setattr(w, "tried_", bot.tried[who, n]), idle(who, n, b, m, u, good))
        bot.play()
        self.assertEqual((w.ended, w.score["Player 1", "Custom"]), ({"Player 1": "Victory"}, d["modes"][0]["lives"] - 1))
        self.assertGreater(late[0], 300)

    def test_shared_lives(self):
        """목숨을 함께 쓰면 누가 죽든 모두의 수가 줄고, 다 쓰면 함께 진다."""
        d, now = lives(design("bunker"), 3), {}
        careful = lambda who, n, k: who == "Player 1" or now["w"].score[who, "Custom"] < 2      # 목숨이 하나 남을 때까지 4번만 죽는다
        w = engine.run(d, STATS, (1, 4), good=careful, each=lambda w: now.update(w=w))
        self.assertEqual((set(w.ended.values()), w.score["Player 1", "Custom"], w.score["Player 4", "Custom"]), ({"Victory"}, 1, 1))
        w = engine.run(d, STATS, (1, 4), good=lambda who, n, k: who == "Player 1")
        self.assertEqual((set(w.ended.values()), w.trail[-1][1]), ({"Defeat"}, 1))

    def test_one_alive(self):
        d = design()
        self.assertEqual(engine.run(d, STATS, (1,), "crew", good=lambda who, n, k: k != 1).ended, {"Player 1": "Defeat"})
        w = engine.run(d, STATS, (1, 2), "crew", good=lambda who, n, k: who == "Player 2" or k > 2)
        self.assertEqual(set(w.ended.values()), {"Victory"}, "한 명이 살아 있으면 되살아나 끝까지 가야 한다")

    def test_free_loses_only_by_clock(self):
        d = design("bunker")
        d["modes"] = [{"id": "free", "fall": "free", "clock": 5000, "difficulty": "easy", "board": "죽은 수"}]
        d["text"]["objectives"] = d["text"]["intro"] = "-"
        w = engine.run(d, STATS, (3,), good=lambda who, n, k: k > 6)
        self.assertEqual(w.ended, {"Player 3": "Victory"})
        self.assertGreater(w.score["Player 3", "Custom"], 5, "죽은 수를 센다")
        d["modes"][0]["clock"] = 5
        self.assertEqual(engine.run(d, STATS, (3,), good=lambda who, n, k: False).ended, {"Player 3": "Defeat"})

    def test_reward(self):
        """한 번에 깨면 목숨을, 함께 깨면 시계를 받는다. 실패하고 깨면 못 받는다."""
        d = design("snow")
        gifts = sum("reward" in m for m in d["rooms"])
        self.assertEqual(engine.run(d, STATS, (1,)).score["Player 1", "Custom"], d["modes"][0]["lives"] + gifts)
        w = engine.run(d, STATS, (1,), good=lambda who, n, k: n != 1 or k > 1)
        self.assertEqual(w.score["Player 1", "Custom"], d["modes"][0]["lives"] - 1 + gifts - 1)
        d["rooms"][0]["reward"]["when"] = 1                      # 한 바퀴 안에는 못 깬다
        self.assertEqual(engine.run(d, STATS, (1,)).score["Player 1", "Custom"], d["modes"][0]["lives"] + gifts - 1)
        d = design("bunker")
        clocks = []
        engine.run(d, STATS, (1, 2), each=lambda w: clocks.append(w.clock))
        self.assertEqual(sum(b > a for a, b in zip(clocks[200:], clocks[201:])), 1)

    def test_raid(self):
        """보스 방: 모두 들어와야 시작하고, 앞 물결을 다 잡아야 다음이 나온다. 죽은 사람은 다시 들어간다. 다 죽으면 wipe 대로 한다."""
        d = design("bunker")
        n, m = len(d["rooms"]), d["rooms"][-1]
        seen = []

        def each(w):
            if w.var("stage") == n and w.var("phase") == rules.PLAY:
                seen.append((w.var("cycle"), w.var("in", "Player 1") == w.var("in", "Player 2") == 1, len(w.find(rules.SYSTEM, m["units"]["foe"][1])), w.var("open")))
        w = engine.run(d, STATS, (1, 2), good=lambda who, k, t: k < n or t > (who == "Player 1"), each=each)
        self.assertEqual(set(w.ended.values()), {"Victory"})
        self.assertEqual(max(c for c, *_ in seen), len(m["waves"]))
        self.assertTrue(next(both for c, both, *_ in seen if c), "모두 들어오기 전에 시작했다")
        self.assertEqual(max(b for _, _, b, _ in seen), 1, "보스가 여럿 나왔다")
        for wipe, back in (("reset", True), ("keep", False)):
            m["wipe"], marks = wipe, []
            w = engine.run(lives(d, 60), STATS, (1,), good=lambda who, k, t: k < n or t > 3, each=lambda w: marks.append(w.var("cycle")) if w.var("stage") == n else None)
            self.assertEqual(w.ended, {"Player 1": "Victory"})
            self.assertEqual(any(b < a for a, b in zip(marks, marks[1:])), back, wipe)

    def test_headcount(self):
        """인원 보정: 물결이 나올 때 게임에 남아 있는 사람 수로 적의 수만 는다. 죽어 있는 사람도 세고 나간 사람은 뺀다. 끄면 늘 가득 찬 때의 수다."""
        for name in ("bunker", "snow"):
            d = design(name)
            i, m = next((n, m) for n, m in enumerate(d["rooms"], 1) if m["kind"] == "raid")

            def born(present, **kw):
                """물결마다 나온 수. 나오는 바퀴에 하나씩만 잡히므로 새로 는 것만 센다."""
                got, last = [], [0]

                def each(w):
                    if kw.get("leave") and w.var("stage") == i and w.var("cycle") == 1 and "Player 7" not in w.ended:
                        w.leave("Player 7")
                    now = w.var("cycle") if w.var("stage") == i and w.var("phase") == rules.PLAY else 0
                    if now > last[0]:
                        got.append(sum(made))
                    made.clear()
                    last[0] = now
                made = []
                w = engine.World(d, STATS, recipe.triggers(d), recipe.locations(d), recipe.fixed_units(d), present)
                act = w.act

                def watch(me, kind, a):
                    if kind == "Create Unit" and a[0] == rules.SYSTEM and a[1] in m["units"]["foe"] and w.var("stage") == i:
                        made.append(int(a[2]))
                    act(me, kind, a)
                w.act = watch
                engine.Bot(w).play(40000, each)
                self.assertLessEqual(set(w.ended.values()), {"Victory", "Left"})
                return got
            want = lambda n: [sum(f[2] for f in kinds.squad(d, m, row, n)) for row in m["waves"]]
            full = tuple(range(1, 8))
            for present in ((1,), (4,), (2, 3, 5, 7), full):
                self.assertEqual(born(present), want(len(present)), (name, present))
            self.assertEqual(born(full, leave=True), want(7)[:1] + want(6)[1:], name)
            self.assertTrue(all(a <= b <= c for a, b, c in zip(want(1), want(4), want(7))) and want(1) != want(7))
            d["headcount"] = False
            self.assertEqual(born((1,)), want(7))
            self.assertEqual(want(1), want(7))

    def test_only_the_number_of_foes_changes(self):
        """사람 수에 따라 달라지는 것은 나오는 적의 수뿐이다. 목숨과 시계는 몇 명이든 같다."""
        for name in NAMES:
            d = design(name)
            self.assertEqual(d["players"], 7, "사람 자리를 남기지 않는다")
            start = [t for t in engine.parse(recipe.triggers(d)) if ("Set Deaths", [rules.SYSTEM, rules.VARS["stage"], "Set To", "1"]) in t["do"]]
            for i, m in enumerate(d["modes"], 1):
                mine = [dict((k, a) for k, a in t["do"] if k in ("Set Score", "Set Countdown Timer")) for t in start if ("Set Deaths", [rules.SYSTEM, rules.VARS["mode"], "Set To", str(i)]) in t["do"]]
                self.assertEqual(len(mine), 7)
                for acts in mine:
                    self.assertEqual((int(acts["Set Score"][2]), int(acts.get("Set Countdown Timer", [0, 0])[1])), (m.get("lives", 0), m["clock"]), (name, m["id"]))

    def test_seats_default(self):
        d = design()
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "a.json")
            d.pop("players")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)
            self.assertEqual(recipe.load(path)["players"], 7)

    def test_hold(self):
        """버티기 방은 정한 바퀴를 넘기면 끝난다."""
        d = design("snow")
        i = next(n for n, m in enumerate(d["rooms"], 1) if m["kind"] == "raid")
        held = []
        engine.run(d, STATS, (1, 2, 3), each=lambda w: held.append(w.var("hold")) if w.var("stage") == i and w.var("phase") == rules.PLAY else None)
        self.assertLessEqual(abs(max(held) - room(d, "raid")["limit"]), 2)

    def test_bombs_in_order(self):
        """pick 이 order 면 폭탄이 적은 차례대로 뜬다."""
        d = design("bunker")
        i, m = next((n, m) for n, m in enumerate(d["rooms"], 1) if m["kind"] == "siege")
        got = []

        def each(w):
            now = tuple(z for z in range(1, len(m["arena"]["zones"]) + 1) if any(math.dist(u[2:4], w.middle(f"r{i}b1 zone{z}")) < .1 for u in w.find(rules.SYSTEM, m["units"]["bomb"])))
            if now and (not got or got[-1] != now):
                got.append(now)
        w = engine.World(d, STATS, recipe.triggers(d), recipe.locations(d), recipe.fixed_units(d), (1,))
        bot = engine.Bot(w)
        bot.siege = lambda *a: None                                  # 가만히 서 있는다
        bot.play(1100, each)
        self.assertGreater(len(got), 5)
        for k, g in enumerate(got[:10]):
            self.assertEqual(g, tuple(sorted(m["waves"][k % len(m["waves"])])))

    def test_fixed_order_is_fixed(self):
        d = design("bunker")
        i, m = next((n, m) for n, m in enumerate(d["rooms"], 1) if m["kind"] == "order")
        most = {}
        for seed in range(3):
            engine.run(d, STATS, (1,), seed=seed, each=lambda w: [most.__setitem__(t, max(most.get(t, 0), len(w.find(rules.SYSTEM, t, f"r{i}b1 board")))) for t in m["mix"]] if w.var("stage") == i else None)
        self.assertEqual(most, m["mix"])

    def test_sight(self):
        """room 은 방마다 리빌러를 새로 깔고, self 는 하나도 안 만든다. 자리들이 방과 시험장을 다 덮는다."""
        for name in NAMES:
            d = design(name)
            made = re.findall(r'Create Unit\("Current Player", "Map Revealer", 1, "(r\d+)', recipe.triggers(d))
            self.assertEqual(set(made), {f"r{n}" for n in range(1, len(d["rooms"]) + 1)} if d["sight"] == "room" else set(), name)
            self.assertLessEqual(len(recipe.locations(d)), 254)

    def test_coin(self):
        d = design()
        w = engine.run(d, STATS, (1, 2, 3), "over", good=lambda who, n, k: not (who == "Player 3" and n == 2))
        self.assertEqual(set(w.ended.values()), {"Defeat"})
        self.assertEqual(w.trail[-1][1], 2)

    def test_time_over(self):
        d = design()
        d["modes"][0]["clock"] = 5
        self.assertEqual(engine.run(d, STATS, (1,), good=lambda who, n, k: False if n > 1 else True).ended, {"Player 1": "Defeat"})

    def test_leaver_frees_the_booth(self):
        """칸 안에서 나가도 다음 사람이 들어갈 수 있고, 모두 깬 것으로 세는 수도 맞다. 유닛이 중립으로 남든, 사라지든, 남았는데 트리거로 못 치우든 같다."""
        for name in NAMES:
            d = design(name)
            for n, m in enumerate(d["rooms"], 1):
                if m["kind"] == "bays":
                    continue
                for stays, neutral in ((True, True), (False, True), (True, False)):
                    def each(w):
                        if w.var("stage") == n and w.var("in", "Player 1") in range(1, 8) and "Player 1" not in w.ended:
                            w.leave("Player 1", stays)
                    w = engine.run(lives(d, 60), STATS, (1, 2), each=each, limit=6000, neutral=neutral)
                    self.assertEqual(w.ended, {"Player 1": "Left", "Player 2": "Victory"}, (name, m["id"], stays, neutral))
                    self.assertEqual(w.ignored, [])

    def test_values_live_where_the_game_keeps_them(self):
        """죽은 수는 P8 과 그 사람 자신의 것만 바꾼다. 빈 자리, 나간 자리, P9~P12 에 적으면 게임이 무시한다."""
        for name in NAMES:
            d = design(name)
            for t in engine.parse(recipe.triggers(d)):
                for kind, a in t["if"] + t["do"]:
                    if kind in ("Deaths", "Set Deaths", "Create Unit", "Create Unit with Properties"):
                        self.assertIn(a[0], (rules.SYSTEM, rules.ME), (name, kind, a))
        for who in ("Player 1", "Player 9", "Player 12"):
            with self.assertRaisesRegex(ValueError, who):
                rules.fill(f'Set Deaths("{who}", "Terran Marine", Add, 1);', design())

    def test_busy_booth_bounces(self):
        d = design()
        i = next(n for n, m in enumerate(d["rooms"], 1) if m["kind"] == "gun")
        inside = []

        def each(w):
            if w.var("stage") == i and w.var("phase") == rules.PLAY:
                b = w.var("in", "Player 1")
                if 1 <= b <= 7 and not w.var("in", "Player 2"):
                    for u in w.find("Player 2", d["runner"]):
                        u[2:] = [*w.middle(f"r{i} door{b}"), None]
                inside.append((b, w.var("in", "Player 2")))
        w = engine.run(d, STATS, (1, 2), each=each)
        self.assertTrue(said(w, "Player 2", re.split("[\2-\7]", d["text"]["busy"])[1]))
        self.assertFalse([x for x in inside if x[0] == x[1] and 1 <= x[0] <= 7], "한 칸에 둘이 들어갔다")

    def test_no_building_under_tanks(self):
        """건물과 겹친 채 시즈하면 탱크가 죽는다(OpenBW). 발판도 건물이다."""
        d = design()
        where = recipe.locations(d)
        for name, x, y, *_ in recipe.fixed_units(d):
            for key, (a, b, w, h) in where.items():
                if key.endswith(" arena") and room(d, "siege")["id"] == d["rooms"][int(key[1:key.index("b")]) - 1]["id"] and a <= x / 32 <= a + w and b <= y / 32 <= b + h:
                    self.assertEqual(name, d["mark"], key)

    def test_runner_is_safe(self):
        """말은 늘 무적이어야 한다. 사람마다 조건 없이 바퀴마다 건다."""
        for name in NAMES:
            d = design(name)
            for t in engine.parse(recipe.triggers(d).replace("Set Invincibility(", "Set Safety(")):
                if ("Set Safety", ["Current Player", d["runner"], "Anywhere", "enabled"]) in t["do"]:
                    self.assertEqual((t["if"], t["keep"], len(t["who"])), ([("Always", [])], True, d["players"]))
                    break
            else:
                self.fail(name)

    def test_no_flood(self):
        for name in NAMES:
            d = design(name)
            w = engine.run(d, STATS, tuple(range(1, d["players"] + 1)))
            for p in w.present:
                self.assertLess(len([1 for _, q, _ in w.said if q == p]), 12 * len(d["rooms"]))

    def test_variables_are_free(self):
        """값을 담는 칸으로 쓰는 유닛이 맵에 나오면 죽은 수가 저절로 바뀐다."""
        self.assertEqual(len(set(rules.FIRST.values()) | set(rules.MORE)), len(rules.FIRST) + len(rules.MORE))
        for name in NAMES:
            self.assertFalse(set(recipe.cast(design(name))) & set(rules.FIRST.values()))
        self.assertFalse((set(rules.FIRST.values()) | set(rules.MORE)) - set(STATS))

    def test_words_come_from_design(self):
        """글에 모두 표시를 붙이면 표시 없는 한글이 하나도 없어야 한다."""
        d = design()
        hide = lambda v: re.sub(r"\{[^{}]*\}|[가-힣]+", lambda m: re.sub(r"\|[^}]*", "", m[0]) if m[0][0] == "{" else "@", v)      # 자리표는 그대로 둔다
        d["text"] = {k: hide(v) if isinstance(v, str) else v for k, v in d["text"].items()}
        for m in d["modes"]:
            m["board"] = "@"
        for m in d["rooms"]:
            m["text"] = {k: hide(v) for k, v in m["text"].items()}
        d["names"] = {k: "@" for k in d["names"]}
        self.assertEqual(re.findall("[가-힣]+", recipe.triggers(d)), [])

    def test_extra_triggers(self):
        d = design()
        extra = 'Trigger({{people}}){\nConditions:\n\tDeaths({{phase}}, Exactly, {{WON}});\n\nActions:\n\tVictory();\n}'
        with self.assertRaises(ValueError):
            rules.fill(extra, d)
        ok = extra.replace("{{WON}}", "{{PLAY}}")
        self.assertEqual(engine.run(d, STATS, (1,), extra=ok).ended, {"Player 1": "Victory"})

    def test_extra_in_notes(self):
        """NOTES.md 의 얹는 예. 방을 깰 때마다 목숨이 하나 는다."""
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            extra = re.search(r"```\n(Trigger\(.*?)```", f.read(), re.S)[1]
        d = design()
        w = engine.run(d, STATS, (1,), extra=extra)
        self.assertEqual(w.score["Player 1", "Custom"], d["modes"][0]["lives"] + len(d["rooms"]))


class Skill(unittest.TestCase):
    def test_examples_are_fair(self):
        for name in NAMES:
            d = design(name)
            self.assertEqual(recipe.shape(d, STATS), [])
            self.assertEqual(skill.judge(d, skill.measure(d, STATS, 160, 160)), [], name)

    def test_unknown_siege_time(self):
        """시즈에 걸리는 시간은 재지 못했다. 40~90프레임 어디여도 깰 수 있어야 한다."""
        for name in ("station", "bunker"):
            d = design(name)
            for frames in (40, 60, 75, 90):
                h = skill.Hand("보통", random.Random(1))
                wins = sum(skill.do_siege(room(d, "siege"), d, STATS, h, frames)[0] for _ in range(80)) / 80
                self.assertGreater(wins, .3, (name, frames))

    def test_better_hands_do_better(self):
        for name in NAMES[:3]:
            d = design(name)
            t = skill.measure(d, STATS, 120, 60)
            for m in d["modes"]:
                self.assertLessEqual(t["runs"]["서툰", 4, m["id"]]["win"], t["runs"]["잘하는", 4, m["id"]]["win"])

    def test_more_foes_are_harder(self):
        """물결을 늘리거나 체력을 올리면 함께 싸우는 방에서 더 죽는다."""
        d = design("bunker")
        m, h = room(d, "raid"), lambda: skill.Hand("보통", random.Random(3))
        dead = lambda: sum(sum(skill.do_raid(m, d, STATS, h(), 4, 4)[1]) for _ in range(4))
        before = dead()
        m["waves"][0]["foes"] = [[1, 2, 14], [1, 3, 14]]
        self.assertGreater(dead(), before)


class Refuse(unittest.TestCase):
    """일부러 망친 설계."""

    def judged(self, d):
        return "\n".join(skill.judge(d, skill.measure(d, STATS, 80, 60)))

    def shaped(self, change, words, name="station"):
        d = design(name)
        change(d)
        self.assertIn(words, "\n".join(form.check(d) or recipe.shape(d, STATS)))

    def test_shape(self):
        def put(kind, key, value):
            return lambda d: room(d, kind).__setitem__(key, value)
        self.shaped(lambda d: d.__setitem__("titel", "x"), "모르는 칸")
        self.shaped(lambda d: d.pop("runner"), "빠졌습니다")
        self.shaped(lambda d: d.pop("store"), "store.build")
        self.shaped(lambda d: d.pop("lobby"), "고르는 곳")
        self.shaped(lambda d: d.__setitem__("runner", "Rhynadon (Badlands Critter)"), "runner")
        self.shaped(lambda d: d.__setitem__("runner", "Protoss Probe"), "일꾼")
        self.shaped(lambda d: d.__setitem__("gate", "Terran Marine"), "gate")
        self.shaped(lambda d: d["pads"].__setitem__("door", "Terran Beacon"), "다른 비콘")
        self.shaped(lambda d: d["modes"][0].update(fall="free", clock=0) or d["modes"][0].pop("lives"), "질 수가 없습니다")
        self.shaped(lambda d: d["modes"][1].__setitem__("lives", 3), "일 때만")
        self.shaped(lambda d: d["modes"][0].__setitem__("lives", [9, 2]), "꼴이 틀렸습니다")
        self.shaped(lambda d: d["modes"][0].__setitem__("clock", [900, 600]), "꼴이 틀렸습니다")
        self.shaped(lambda d: d.__setitem__("bend", {"headcount": "혼자면 쉽게"}), "모르는 칸")
        self.shaped(lambda d: d.__setitem__("players", 6), "bend.seats")
        self.shaped(lambda d: room(d, "raid")["waves"][0]["foes"][0].__setitem__(2, [5, 2]), "꼴이 틀렸습니다", "bunker")
        self.shaped(lambda d: room(d, "raid")["waves"][0].__setitem__("foes", [[1, 2, [0, 4]]]), "아무도 안 나오는", "bunker")
        self.shaped(lambda d: d.__setitem__("sight", "all"), "bend.sight")
        self.shaped(lambda d: room(d, "bays")["bays"].pop(), "사람 수(7)")
        self.shaped(lambda d: room(d, "bays").__setitem__("reward", {"when": "first", "lives": 1}), "pass 만")
        self.shaped(lambda d: room(d, "pick").__setitem__("reward", {"when": "first", "lives": 1}), "text.reward")
        self.shaped(lambda d: room(d, "gun").pop("energy"), "energy")
        self.shaped(lambda d: room(d, "kite")["waves"][0]["foes"].append([2, 1, 1]), "foe 번호")
        self.shaped(lambda d: room(d, "siege")["waves"].append([9]), "칸 번호")
        self.shaped(put("siege", "waves", [[1, 2]]), "한 번도 안 터지는")
        self.shaped(lambda d: room(d, "sync").__setitem__("gaps", [30, 32, 40, 50]), "gaps", "bunker")
        self.shaped(lambda d: room(d, "sync").__setitem__("grace", 10), "가장 먼 발판", "bunker")
        self.shaped(lambda d: room(d, "mine")["arena"].__setitem__("dens", [[2, 5]]), "안 깨어나")
        self.shaped(lambda d: room(d, "mine")["arena"]["sides"][0].__setitem__(2, 12), "겹칩니다")
        self.shaped(lambda d: d.__setitem__("runner", "Terran Civilian"), "swift")
        self.shaped(lambda d: room(d, "siege")["booths"].append([34, 102]), "queue")
        self.shaped(lambda d: room(d, "gun")["units"].pop("walker"), "walker, walk")
        self.shaped(put("siege", "period", 30), "period")
        self.shaped(lambda d: d["names"].pop("Terran Vulture"), "names.Terran Vulture")
        self.shaped(lambda d: d["text"].__setitem__("stage", "{모름}"), "모르는 자리표")
        self.shaped(lambda d: d["sounds"].__setitem__("fail", "sound\\Terran\\없음.wav"), "설치본에 없습니다")
        self.shaped(lambda d: room(d, "order")["units"].__setitem__("types", ["Terran Marine", "Protoss Zealot"]), "만드는")
        self.shaped(lambda d: d["text"].__setitem__("objectives", re.sub("[\2-\7]", "", d["text"]["objectives"])), "색이 빠졌습니다")
        self.shaped(lambda d: room(d, "pick").__setitem__("units", {**room(d, "pick")["units"], "decoy": "Zerg Zergling"}), "겹칩니다")
        self.shaped(lambda d: d["map"].__setitem__("tileset", 1), "벽으로 쓸", "bunker")
        self.shaped(lambda d: d["rooms"][0]["land"][0].__setitem__(1, 1), "짝수", "bunker")
        self.shaped(lambda d: d["map"].pop("floor"), "map.floor", "bunker")

    def test_taste_is_only_a_note(self):
        """방의 수와 종류, 차례, 마지막 방은 취향이다. 거절하지 않는다."""
        d = design("bunker")
        for keep in (("raid",), ("order", "gun"), ("sync", "siege", "gun")):
            e = {**d, "rooms": [copy.deepcopy(room(d, k)) for k in keep], "stats": {}, "text": {**d["text"], "reward": "받았다"}}
            e["names"] = {u: "이름" for u in recipe.cast(e)}
            self.assertEqual((form.check(e), recipe.shape(e, STATS)), ([], []), keep)

    def test_difficulty_is_chosen(self):
        """같은 방도 고른 난이도에 따라 걸리거나 통과한다."""
        d = design()
        d["modes"][0]["lives"] = 60
        self.assertIn("modes[lives]: normal 인데", self.judged(d))
        d["modes"][0].update(difficulty="easy", clock=2400)
        self.assertNotIn("modes[lives]: easy 인데", self.judged(d))

    def test_impossible(self):
        d = design("desert")
        room(d, "gun")["arena"]["paths"] = [[[13, 1], [13, 12]]]
        d["stats"]["Protoss Scout"]["hp"] = 90
        room(d, "gun")["gap"] = 8
        self.assertIn("rooms[sky](gun): 잘하는 사람도 못 깹니다", self.judged(d))

    def test_lost_seat(self):
        with self.assertRaises(ValueError):
            rules.fill('Create Unit("Player 12", "Terran Marine", 1, "goal");', design())

    def test_copy(self):
        d = design()
        d["title"] = "다른 이름"
        self.assertGreaterEqual(len(likeness.judge(d, design(), "station")), 4)
        for a in NAMES:
            for b in NAMES:
                if a != b:
                    self.assertEqual(likeness.judge(design(a), design(b), b), [], (a, b))
        flipped = copy.deepcopy(room(design(), "bays"))
        w = flipped["size"][0]
        flipped["land"] = [["o", w - s[1], *s[2:]] for s in flipped["land"]]
        self.assertTrue(likeness.alike(flipped, room(design(), "bays")), "뒤집은 것도 같은 모양이다")

    def test_cut_road(self):
        """문까지 가는 길을 끊거나, 방을 시험장에 붙이면 맵을 안 만든다."""
        d = design("desert")
        room(d, "gun")["land"] = [s for s in room(d, "gun")["land"] if s[0] != "r"]
        e = design()
        e["rooms"][2]["at"][0] -= 10
        with tempfile.TemporaryDirectory() as t:
            self.assertIn("끊겼습니다", "\n".join(recipe.ground(os.path.join(t, "cut.scx"), d)[1]))
            self.assertIn("이어졌습니다", "\n".join(recipe.ground(os.path.join(t, "join.scx"), e)[1]))

    def test_draft_is_left(self):
        """지형만 틀려도 눈으로 볼 맵이 남는다."""
        d = design("desert")
        room(d, "gun")["land"] = [s for s in room(d, "gun")["land"] if s[0] != "r"]
        with tempfile.TemporaryDirectory() as t:
            path, out = os.path.join(t, "cut.json"), os.path.join(t, "cut.scx")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)
            r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), "--design", path, out, "--draft", "--tries", "20", "--games", "10"], capture_output=True, text=True)
            self.assertEqual((r.returncode, os.path.exists(out), os.path.exists(out[:-4] + "-draft.scx")), (1, False, True), r.stderr)
            self.assertIn("[지형]", r.stderr)

    def test_no_design_no_map(self):
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, "x.scx")
            r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), out], capture_output=True, text=True)
            self.assertEqual((r.returncode, os.path.exists(out)), (2, False))


class Asked(unittest.TestCase):
    """사용자가 할 법한 말이 코드를 안 고치고 설계만으로 되는지. NOTES.md 의 표와 같은 차례다."""

    def fits(self, d, present=(1, 2), mode=None):
        for u in set(d["names"]) - set(recipe.cast(d)):
            del d["names"][u]
        d["names"] = {u: d["names"].get(u, "이름") for u in recipe.cast(d)}
        d["stats"] = {u: v for u, v in d["stats"].items() if u in d["names"]}
        self.assertEqual((form.check(d), recipe.shape(d, STATS)), ([], []))
        self.assertEqual(set(engine.run(d, STATS, present, mode).ended.values()), {"Victory"})

    def level(self, d):
        self.assertEqual([x for x in skill.judge(d, skill.measure(d, STATS, 100, 100)) if x.startswith("modes")], [])

    def test_only_one_kind_ten_times(self):
        d = design()
        d["rooms"] = [{**copy.deepcopy(room(d, "pick")), "id": f"p{i}", "rounds": 3 + i} for i in range(10)]
        self.fits(d)

    def test_three_short_rooms(self):
        d = design("snow")
        del d["rooms"][1]
        self.fits(d)

    def test_no_boss_no_choice_no_deaths(self):
        """보스 없이, 고르지 않고 바로 시작, 안 죽고 시간만."""
        d = design("bunker")
        d["rooms"].pop()
        d["modes"] = [{"id": "time", "fall": "free", "clock": 700, "difficulty": "easy", "board": "틀린 수"}]
        d["text"]["objectives"] = "\3목표\n\7다 열면 이깁니다\n\6시계가 0이면 집니다"
        d["text"]["intro"] = "바로 시작합니다"
        self.fits(d)

    def test_boss_with_two_sides(self):
        """마지막은 보스, 졸개는 두 군데서."""
        d = design()
        boss = copy.deepcopy(room(design("bunker"), "raid"))
        boss["waves"] = [{"at": 0, "foes": [[2, 1, 1], [1, 2, 4], [3, 3, 1]]}]
        boss["units"]["foe"][0] = "Zerg Hydralisk"               # 저글링은 말이다
        d["rooms"][-1] = {**boss, "at": [33, 56]}
        d["map"].update(floor="Platform", walls=False)
        d = json.loads(json.dumps(d).replace('"Dirt"', '"Plating"'))
        self.fits(d)

    def test_beginners(self):
        d = design("desert")
        d["modes"] = [{**d["modes"][0], "lives": 40, "clock": 3000, "difficulty": "easy"}]
        self.fits(d)
        self.level(d)

    def test_hell(self):
        d = design("station")
        d["modes"] = [{**d["modes"][0], "fall": "pool", "lives": 3, "difficulty": "brutal"}]
        d["text"]["wiped"] = "끝"
        self.fits(d)
        self.level(d)

    def test_square_space_base(self):
        """우주 기지를 네모나게. 벽 없이 우주에 뜬 바닥."""
        d = json.loads(json.dumps(design("bunker")).replace('"Dirt"', '"Plating"'))
        d["map"].update(tileset=1, floor="Platform", walls=False, dark=False)
        self.fits(d)
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(recipe.ground(os.path.join(t, "sq.scx"), d)[1], [])

    def test_chasing_bombs_and_mixed_flyers(self):
        """폭탄이 앞에서 뒤로 쫓아오게, 빠른 것과 느린 것을 섞어 양쪽에서."""
        d = design("bunker")
        room(d, "siege").update(waves=[[i, i + 1] for i in range(1, 9)], pick="order")
        room(d, "gun").update(line=[[1, 1], [2, 2]], pick="order")
        self.fits(d)

    def test_story_and_sounds(self):
        d = design("desert")
        for m in d["rooms"]:
            m["text"]["story"] = "이 방에서 무슨 일이 있었는지 두 줄로 적는다.\n그래서 이렇게 해야 한다."
        d["sounds"]["fail"] = "sound\\Terran\\Marine\\TMaDth00.wav"
        self.fits(d)

    def test_like_last_time(self):
        """저번 맵에서 방 하나만 바꿔 달라면 사용자의 말을 적고 닮음 검사를 푼다."""
        d = design()
        d["bend"] = {"similar": "저번 거랑 똑같은데 방 하나만 바꿔 줘"}
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "same.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f)
            args = type("A", (), {"unlike": [], "tries": 60, "games": 60})
            self.assertEqual(recipe.judge(d, STATS, args, path)["닮음"], [])
            d.pop("bend")
            self.assertTrue(recipe.judge(d, STATS, args, path)["닮음"])


def refit(d, **stats):
    """유닛을 바꾼 설계의 이름과 능력치 칸을 맞춘다."""
    d["stats"].update({u.replace("_", " "): v for u, v in stats.items()})
    d["names"] = {u: d["names"].get(u, "이름") for u in recipe.cast(d)}
    d["stats"] = {u: v for u, v in d["stats"].items() if u in d["names"]}
    return d


def brood():
    """저그 둥지에서 뽑는 방. 문은 파일런, 말은 그대로."""
    d = design()
    m = room(d, "order")
    m["units"].update(maker="Zerg Hatchery", types=["Zerg Hydralisk", "Zerg Drone", "Zerg Mutalisk"])
    m["count"], d["store"]["build"], d["gate"] = 6, [[2, 3], [6, 3], [10, 3], [14, 3]], "Protoss Pylon"
    return refit(d)


def ambush():
    """리버로 치고 빠지고, 마지막은 묻힌 러커와 캐리어와 터지는 테란이 섞인 싸움."""
    d = design("bunker")
    m = room(d, "raid")
    m["units"].update(hero=["Terran Goliath", "Protoss Reaver", "Fenix (Dragoon)"], foe=["Infested Terran", "Protoss Carrier", "Zerg Lurker"])
    m["waves"] = [{"at": 0, "foes": [[1, 2, [1, 3]], [1, 3, [1, 3]]]}, {"at": "clear", "foes": [[2, 1, 1], [3, 4, [1, 2]]]}]
    m["units"]["hero"] = ["Terran Goliath", "Terran Ghost", "Fenix (Dragoon)"]
    return refit(d, **{"Terran_Goliath": {"hp": 400}, "Terran_Ghost": {"hp": 400}, "Protoss_Carrier": {"hp": 200, "shields": 0}, "Zerg_Lurker": {"hp": 80}})


class Units(unittest.TestCase):
    """유닛은 이름 목록으로 막지 않는다. 게임이 막거나 놀이가 안 될 때만 거절하고, 챙길 것은 레시피가 챙긴다."""

    def ok(self, d, present=(1, 3)):
        self.assertEqual((form.check(d), recipe.shape(d, STATS)), ([], []))
        self.assertEqual(set(engine.run(d, STATS, present).ended.values()), {"Victory"})
        return d

    def no(self, words, change, name="station"):
        d = design(name)
        change(d)
        self.assertIn(words, "\n".join(recipe.shape(refit(d), STATS)))

    def test_zerg_nest(self):
        """라바가 모자라면 시계도 안 간다. 틀리면 둥지를 돌려주고 다음 사람이 다시 쓴다."""
        d = self.ok(brood())
        i, m = next((n, m) for n, m in enumerate(d["rooms"], 1) if m["kind"] == "order")
        owners = set()

        def each(w):
            owners.update(u[0] for u in w.units if u[1] == "Zerg Hatchery")
            self.assertEqual(len([u for u in w.units if u[1] == "Zerg Hatchery"]), 8)
            if w.var("stage") == i and not any(1 <= w.var("in", p) <= 7 for p in w.present):
                self.assertEqual({u[0] for u in w.units if u[1] in ("Zerg Hatchery", "Zerg Larva")}, {rules.SYSTEM})
        w = engine.run(d, STATS, (1, 3), good=lambda who, n, k: n != i or k > 1, each=each)
        self.assertEqual(set(w.ended.values()), {"Victory"})
        self.assertEqual(owners, {rules.SYSTEM, "Player 1", "Player 3"})
        self.assertGreater(skill.do_order(m, d, STATS, skill.Hand("잘하는", random.Random(1)))[1], 1)

    def test_twins_come_in_pairs(self):
        d = brood()
        m = room(d, "order")
        d["runner"], d["swift"] = "Devouring One (Zergling)", False
        m["units"]["types"], m["mix"] = ["Zerg Zergling", "Zerg Ultralisk"], {"Zerg Zergling": 3, "Zerg Ultralisk": 2}
        m["count"] = 5
        self.assertIn("짝수", "\n".join(recipe.shape(refit(d), STATS)))
        m["mix"]["Zerg Zergling"], m["count"] = 4, 6
        self.ok(refit(d))

    def test_ammo_detector_and_burrow(self):
        """탄, 탐지 유닛, 묻힌 러커를 레시피가 챙긴다."""
        d = self.ok(ambush(), (1, 2, 3))
        text = recipe.triggers(d)
        self.assertEqual(recipe.eye(d), "Protoss Observer")
        self.assertIn('Modify Unit Hanger Count("Player 8", "Protoss Carrier"', text)
        self.assertRegex(text, r'Create Unit with Properties\("Player 8", "Zerg Lurker", \d, "r5b1 den4", 2\)')
        self.assertNotRegex(text, r'Order\("Player 8", "Zerg Lurker"')
        self.assertIn('Create Unit("Current Player", "Protoss Observer"', text)
        d = design()
        m = room(d, "kite")
        m["units"]["hero"], m["waves"] = "Protoss Reaver", [{"at": 0, "foes": [[1, 1, 1]]}]
        self.assertIn('Modify Unit Hanger Count("Current Player", "Protoss Reaver"', recipe.triggers(self.ok(refit(d))))
        self.assertGreater(sum(skill.do_kite(m, d, STATS, skill.Hand("보통", random.Random(i)))[0] for i in range(10)), 5)

    def test_cloaked_hero_is_seen(self):
        d = design()
        room(d, "kite")["units"].update(hero="Protoss Dark Templar", foe=["Terran Goliath"])
        text = recipe.triggers(self.ok(refit(d)))
        self.assertIn('Run AI Script("+Vi6")', text)
        self.assertNotIn("Run AI Script", recipe.triggers(design()))

    def test_counters_move_out_of_the_way(self):
        """설계가 값 칸으로 쓰던 유닛을 쓰면 그 값만 다른 칸으로 옮긴다. 쓰지 않으면 그대로다."""
        d = design()
        d["gate"] = "Zerg Extractor"                     # 사람마다 어느 칸인지 적던 곳
        self.ok(refit(d))
        text = recipe.triggers(d)
        self.assertNotIn('"Zerg Extractor", Exactly', text)
        self.assertIn('Kill Unit At Location("Player 8", "Zerg Extractor"', text)
        self.assertFalse(set(rules.VARS.values()) & set(recipe.cast(d)))
        recipe.triggers(design())
        self.assertEqual(rules.VARS, rules.FIRST)

    def test_gates_and_runners(self):
        for gate, runner in (("Protoss Pylon", "Infested Duran"), ("Terran Supply Depot", "Zerg Defiler"), ("Zerg Hatchery", "Zerg Lurker")):
            d = design()
            d.update(gate=gate, runner=runner, swift=False)
            self.ok(refit(d))

    def test_still_refused(self):
        kite = lambda **u: lambda d: room(d, "kite")["units"].update(**u)
        for unit in ("Cargo Ship (Unused)", "Protoss Scarab", "Protoss Interceptor", "Nuclear Missile", "Zerg Larva", "Goliath Turret"):
            self.no("만들 수 없습니다" if unit != "Goliath Turret" else "더미", kite(foe=[unit]))
        self.no("가만히 있어도 안 집니다", kite(hero="Terran Wraith"))
        self.no("다 잡을 수 없습니다", kite(foe=["Zerg Mutalisk", "Protoss Zealot"], hero="Protoss Reaver"))
        self.no("저절로 버텨집니다", lambda d: room(d, "kite").update(win="hold") or kite(foe=["Zerg Lurker"])(d))
        self.no("떠서 다녀", lambda d: d.update(runner="Terran Vulture") or kite(hero="Terran Goliath")(d))
        self.no("돌아다녀", lambda d: d.update(runner="Rhynadon (Badlands Critter)", swift=False))
        self.no("4x3", lambda d: d.update(gate="Protoss Temple"))
        self.no("파일런이 있어야", lambda d: room(d, "pick")["units"].update(target="Protoss Photon Cannon"))
        self.no("뽑을 수 있는 건물", lambda d: room(d, "order")["units"].update(maker="Terran Engineering Bay"))

    def built(self, d, *want):
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, "u.scx")
            recipe.build(out, d, STATS)
            for script in ("check_map.py", "check_buttons.py"):
                r = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), out], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            chk = load(out)
            made = {struct.unpack_from("<H", chk["TRIG"], q + 24)[0] for o in range(0, len(chk["TRIG"]) - 2399, 2400) for q in range(o + 320, o + 2368, 32) if chk["TRIG"][q + 26] in (11, 44)}
            placed = [struct.unpack_from("<H", chk["UNIT"], o + 8)[0] for o in range(0, len(chk["UNIT"]) - 35, 36)]
            for unit in want:
                self.assertIn(STATS[unit]["id"], made | set(placed), unit)
            return chk, placed

    def test_built_nest(self):
        d = brood()
        _chk, placed = self.built(d, "Zerg Hydralisk", "Zerg Drone", "Zerg Mutalisk", "Protoss Pylon", "Zerg Spire", "Zerg Hydralisk Den")
        self.assertEqual(placed.count(STATS["Zerg Hatchery"]["id"]), 8)
        self.assertEqual(placed.count(STATS["Zerg Overlord"]["id"]), 7 * recipe.supply(d, "Zerg Overlord"))

    def test_built_ambush(self):
        chk, _placed = self.built(ambush(), "Infested Terran", "Protoss Carrier", "Zerg Lurker", "Protoss Observer", "Terran Goliath")
        able, _f, _o, _h, _s, _e, _r, _g, state = struct.unpack_from("<HHBBBBIHH", chk["UPRP"], (rules.SUNK - 1) * 20)
        self.assertEqual((able & 2, state & 2), (2, 2), "러커가 묻힌 채 나와야 한다")


class Built(unittest.TestCase):
    """맵을 정말 만들어 공통 검사를 돌린다."""

    def make(self, name):
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, name + ".scx")
            d = design(name)
            recipe.build(out, d, STATS)
            for script in ("check_map.py", "check_buttons.py"):
                r = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), out], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertNotIn("색", r.stdout)
            goal = recipe.Say(d)("objectives").replace("\n", "\r\n")
            texts = [t.decode("utf-8", "replace") for t in table(load(out))]
            self.assertIn(goal, texts)
            self.assertIn(re.sub("[\2-\7]", "", goal), texts, "브리핑에는 색을 안 넣는다")
            if any("\3A\2" in m["text"]["tip"] for m in d["rooms"]):
                self.assertTrue(any("\3A\2" in t for t in texts), "색 코드 뒤의 A 가 코드로 읽혔다")
            self.assertEqual(presets(out), {"마나 100%": {m["units"]["hero"] for m in d["rooms"] if m["kind"] == "gun"}} if any(m["kind"] == "gun" for m in d["rooms"]) else {})
            chk = load(out)
            self.assertEqual({b & 127 for b in chk["MASK"]}, {127}, "안 가 본 곳은 검게 시작한다")
            cli = recipe.scmap.Cli(out)
            self.assertIn("없습니다", cli.run("eud", "list", out), "EUD 를 안 쓴다")
            seen = [f"{k}\n" for k in recipe.locations(d) if k.endswith(" air")]
            rows = cli.run("location", "list", out)
            self.assertTrue(all("저공,중공,고공" in l for l in rows.splitlines() if l.endswith(" air")), seen)

    def test_station(self):
        self.make("station")

    def test_desert(self):
        self.make("desert")

    def test_bunker(self):
        self.make("bunker")

    def test_snow(self):
        self.make("snow")


class Notes(unittest.TestCase):
    def test_every_field_is_explained(self):
        with open(os.path.join(HERE, "NOTES.md"), encoding="utf-8") as f:
            text = f.read()
        for line in form.table().splitlines():
            self.assertIn(line, text, "python3 recipe.py --fields 로 표를 다시 뽑아 붙인다")
        for k in kinds.KINDS:
            self.assertIn(f"`{k}`", text)


if __name__ == "__main__":
    unittest.main()
