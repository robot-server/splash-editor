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
        w = engine.run(design(), STATS, (1, 2), good=lambda who, n, k: who == "Player 2")
        self.assertEqual(w.ended, {"Player 1": "Defeat", "Player 2": "Victory"}, "떨어진 사람만 지고 남은 사람은 계속해야 한다")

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
        d["rooms"], d["party"] = d["rooms"][:], 2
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
        self.assertEqual(len(set(rules.VARS.values()) | set(rules.SPARE)), len(rules.VARS) + len(rules.SPARE))
        for name in NAMES:
            self.assertFalse(set(recipe.cast(design(name))) & (set(rules.VARS.values()) | set(rules.SPARE)))
        self.assertFalse((set(rules.VARS.values()) | set(rules.SPARE)) - set(STATS))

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
                self.assertLessEqual(t["runs"]["서툰", d["party"], m["id"]]["win"], t["runs"]["잘하는", d["party"], m["id"]]["win"])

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
        self.shaped(lambda d: d["modes"][0].__setitem__("lives", [9, 2]), "bend.headcount")
        self.shaped(lambda d: d.__setitem__("sight", "all"), "bend.sight")
        self.shaped(lambda d: room(d, "bays")["bays"].pop(), "사람 수(7)")
        self.shaped(lambda d: room(d, "bays").__setitem__("reward", {"when": "first", "lives": 1}), "pass 만")
        self.shaped(lambda d: room(d, "pick").__setitem__("reward", {"when": "first", "lives": 1}), "text.reward")
        self.shaped(lambda d: room(d, "gun").pop("energy"), "energy")
        self.shaped(lambda d: room(d, "kite")["waves"][0]["foes"].append([2, 1, 1]), "foe 번호")
        self.shaped(lambda d: room(d, "siege")["waves"].append([9]), "칸 번호")
        self.shaped(put("siege", "waves", [[1, 2]]), "한 번도 안 터지는")
        self.shaped(put("sync", "gaps", [30, 32, 40, 50]), "gaps")
        self.shaped(put("sync", "grace", 10), "가장 먼 발판")
        self.shaped(put("siege", "period", 30), "period")
        self.shaped(lambda d: d["names"].pop("Terran Vulture"), "names.Terran Vulture")
        self.shaped(lambda d: d["text"].__setitem__("stage", "{모름}"), "모르는 자리표")
        self.shaped(lambda d: d["sounds"].__setitem__("fail", "sound\\Terran\\없음.wav"), "설치본에 없습니다")
        self.shaped(lambda d: room(d, "order")["units"].__setitem__("types", ["Terran Marine", "Protoss Zealot"]), "만드는")
        self.shaped(lambda d: d["text"].__setitem__("objectives", re.sub("[\2-\7]", "", d["text"]["objectives"])), "색이 빠졌습니다")
        self.shaped(lambda d: room(d, "pick").__setitem__("units", {**room(d, "pick")["units"], "decoy": "Terran Civilian"}), "겹칩니다")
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
        d["modes"][0]["difficulty"] = "easy"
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
