#!/usr/bin/env python3
"""복권 컨트롤 레시피의 자체 검사. 배운 맵 없이 돈다. 갈래마다 따로 돌릴 수 있다.

    python3 test_recipe.py Quick      # 값·글·싸움 어림 (몇 초)
    python3 test_recipe.py Asked      # 사용자가 할 법한 말이 설계만으로 되는지 (트리거까지 돌려 본다)
    python3 test_recipe.py Ground     # 지형
    python3 test_recipe.py Built      # 예시를 맵으로 만들어 저장된 트리거를 돌려 본다 (1분쯤)
    python3 test_recipe.py Balance    # 난이도
"""
from __future__ import annotations

import copy
import json
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest

import balance
import design as plan
import fight
import land
import play
import recipe
import rules
import scmap

HERE = os.path.dirname(os.path.realpath(__file__))
FOLDER, SCRIPTS = os.path.join(HERE, "examples"), os.path.join(HERE, "..", "..", "scripts")
ICE, STATION, RIVERS, SHORE = (os.path.join(FOLDER, f"{n}.json") for n in ("ice-gully", "station", "four-rivers", "twilight-shore"))
PATHS = [ICE, SHORE, STATION, RIVERS]


def load(path: str = ICE) -> dict:
    return plan.load(path)


def why(change, path: str = ICE, against=()) -> str:
    """설계를 고쳐 걸리는 말을 모은다. 안 걸리면 빈 글."""
    d = load(path)
    change(d)
    try:
        plan.check(d, against)
    except plan.Rejected as e:
        return str(e)
    return ""


def script(d: dict) -> str:
    lights = [[f"light {k}-1"] for k in range(1, len(d["places"]["arenas"]) + 1)]
    return rules.Rules(d, dict.fromkeys(d["units"].values(), 1), 2, lights).text()


class Table:
    """저장된 트리거로 한 판을 따라가는 진행자. 싸움의 승패는 여기서 정한다."""

    def __init__(self, d: dict, text: str, seats, seed: int = 3):
        self.d, self.each = d, d["rules"]["fight"] == "each"
        self.w = play.World(text, seats, seed, plan.buildings(d), self.each)
        self.trace, self.rng = [], random.Random(5)
        self.kinds = {u for s in range(len(d["stages"])) for u in plan.foes_of(d, s)}
        self.fighters = {p["unit"] for p in plan.fighters(d)}

    def val(self, name: str) -> int:
        return self.w.var(8, rules.SHARED[name])

    def go(self, hours=.8, leave=(), lose=(), start=True, keep=0, stop=None):
        """leave 는 (사람, 단계), lose 는 (사람, 단계): 그 단계의 싸움에서 다 잃는다. keep 은 남겨 두는 복권."""
        w, u, was, lost = self.w, self.d["units"], (0, 0), set()
        while w.now < hours * 3600 and len(w.done) < len(w.humans):
            w.turn()
            phase, stage, wave = self.val("phase"), self.val("stage"), self.val("wave")
            foes = [x for x in w.units[8] if x[0] in self.kinds]
            was = (0, 0) if phase == rules.RETRY else was
            if phase == rules.FIGHT and (stage, wave) != was and wave:
                self.trace.append((stage, wave, tuple(sorted((x[0], x[1]) for x in foes))))
                was = stage, wave
            if stop and stop(self):
                return self
            for p, at in leave:
                if stage == at and phase == rules.FIGHT and p in w.humans:
                    w.leave(p)
            for p in w.humans:
                mine = w.units[p]
                home = [x for x in mine if x[0] == u["ticket"] and x[1] == "home"]
                if phase == rules.PREP and len(home) > keep and sum(x[1].startswith("start") for x in mine) < 4:
                    home[0][1] = "scratch"
                for x in mine:
                    if x[0] == u["starter"] and start and w.timer < self.d["prep"] - 10:
                        x[1] = "go"
                if (p, stage) in lose and phase == rules.FIGHT and foes and (p, stage) not in lost:
                    lost.add((p, stage))
                    w.units[p] = [x for x in mine if x[0] in ("Map Revealer", u.get("buyer"))]
                    w.ore[p] = 0
            if phase == rules.FIGHT and foes:
                self.kill(foes)
        return self

    def kill(self, foes) -> None:
        w = self.w
        lanes = {}
        for x in foes:
            lanes.setdefault(x[1].split()[1].split("-")[0] if self.each else "", []).append(x)
        for k, group in lanes.items():
            who = [int(k)] if self.each else w.humans
            if who and who[0] in w.humans and any(x[0] in self.fighters or x[0] == self.d["units"]["ticket"] for p in who for x in w.units[p]):
                for x in group[:3]:
                    w.units[8].remove(x)
                    w.kills[self.rng.choice(who)] += 1


class Quick(unittest.TestCase):
    def test_examples_pass(self):
        for path in PATHS:
            plan.check(load(path), PATHS)

    def test_no_design_no_map(self):
        got = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), "x.scx"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(got.returncode, 2)
        self.assertIn("정해진 맵은 없습니다", got.stderr)

    def test_everything_wrong_at_once(self):
        got = why(lambda d: (d.update(blank=8), d["upgrades"]["ids"].remove(9), d["stages"][2].update(foes={"Zerg Lurker": 2})))
        for part in ("더하면", "공중 공업(9): 레이스", "Zerg Lurker 은 적으로"):
            self.assertIn(part, got)

    def test_rules_reject(self):
        cases = {
            "모르는 칸": lambda d: d.update(retries=3),
            "선택 항목이 없습니다": lambda d: d.update(options={"eud_speed": {}}),
            "difficulty 칸이 없습니다": lambda d: d.pop("difficulty"),
            "level(": lambda d: d["difficulty"].update(level="껌"),
            "이름이 섞이고": lambda d: d["units"].update(token="Terran Marine"),
            "비콘까지 걸어가": lambda d: d["units"].update(starter="Rhynadon (Badlands Critter)"),
            "이 싸움터에 없습니다": lambda d: d["stages"][0].update({"from": "하늘"}),
            "order 는": lambda d: d["stages"][0].update(order="dance"),
            "after": lambda d: d["stages"][10]["waves"][1].update(after=0),
            "aim.leader": lambda d: d["stages"][0].update(aim={"leader": "Zerg Ultralisk", "say": "잡기"}),
            "last 는 fight 가 each": lambda d: d["rules"].update(win="last"),
            "arenas 가 사람 수": lambda d: d["rules"].update(fight="each") or d["text"].update(gone="\x06탈락"),
            "받는 유닛이 하나도": lambda d: d["upgrades"]["ids"].append(14),
            "파일런에서 멀어": lambda d: d["upgrades"].update(ids=[13, 5, 33, 34, 7, 0, 8, 1, 9, 2]) or d["places"].update(yard_columns=1),
            "돈을 쓸 곳은 있는데": lambda d: (d.pop("pay"), d["text"].pop("pay")),
            "끝없이 긁게": lambda d: d["pool"].append({"gives": "ticket", "amount": 9, "weight": 30}) or d["text"].update(prize="{name}"),
            "시간을 숫자로": lambda d: d["text"].update(call="30초 뒤에 시작합니다"),
            "모르는 자리표": lambda d: d["text"].update(won="{score}점"),
            "같은 tip": lambda d: d["stages"][3].update(tip=d["stages"][2]["tip"]),
            "임무 창의 글에 색이": lambda d: d["text"].update(goal="적을 다 잡으세요"),
            "바꾸기 전에 값이": lambda d: d["text"]["names"].update(trade="보너스 바꾸기"),
        }
        for part, change in cases.items():
            with self.subTest(part):
                self.assertIn(part, why(change))

    def test_taste_is_only_told(self):
        """취향은 거절하지 않고 알린다. bend 에 까닭을 적으면 멎는다."""
        d = load()
        for s in d["stages"]:
            s.pop("waves", 0), s.update(foes={"Zerg Zergling": 5}, order="attack", **{"from": "동쪽 끝"})
        d["text"].pop("wave")
        told = "\n".join(plan.check(d))
        self.assertIn("같은 방식으로 나옵니다", told)
        self.assertIn("종류 조합", told)
        d["bend"] = {"mix": "저글링 떼만 점점 많이 오게 해 달라고 했다"}
        self.assertNotIn("종류 조합", "\n".join(plan.check(d)))

    def test_copy_is_rejected_unless_asked(self):
        copycat = lambda d: (d.update(concept="다른 컨셉"), d["text"].update(title="다른 제목"))
        got = why(copycat, against=PATHS)
        for part in ("단계이 100%", "복권이 100%", "자리가 100%"):
            self.assertIn(part, got)
        self.assertEqual(why(lambda d: (copycat(d), d.update(bend={"similar": "저번 맵이랑 똑같은데 글만 바꿔 줘"})), against=PATHS), "")

    def test_odds_match_the_triggers(self):
        """트리거가 뽑는 칸의 수가 설계의 weight 와 같고, 빈틈이 없다."""
        for path in PATHS:
            d, got, last = load(path), [], 0
            for _, conditions, _ in play.parse(script(d)):
                span = dict((a[2], int(a[3])) for n, a in conditions if n == "Deaths" and a[1] == rules.MINE["roll"])
                if len(span) == 2:
                    if span["At least"] == last + 1:
                        got.append(span["At most"] - last)
                        last = span["At most"]
                    else:                       # 싸움터마다 하나씩 있는 같은 칸
                        self.assertLessEqual(span["At most"], last)
            self.assertEqual(got, [p["weight"] for p in d["pool"]])
            self.assertEqual(plan.slots(d) - last, d["blank"])

    def test_text_is_not_in_code(self):
        """글에 모두 표시를 붙이면 표시 없는 한글이 트리거에 남지 않는다. 이름으로 만든 글(적의 목록, 확률표)은 이름의 표시로 본다."""
        for path in PATHS:
            d = load(path)

            def mark(v):
                return {k: mark(x) for k, x in v.items()} if isinstance(v, dict) else [mark(x) for x in v] if isinstance(v, list) else "@" + v
            names = {u: "@" + f["ko"] for u, f in fight.facts().items()}
            d["text"] = {**mark(d["text"]), "unit_names": names}
            for s in d["stages"]:
                s["tip"] = "@" + s["tip"]
                for w in s.get("waves", ()):
                    if "say" in w:
                        w["say"] = "@" + w["say"]
                if "aim" in s:
                    s["aim"]["say"] = "@" + s["aim"]["say"]
            for p in d["pool"]:
                if "say" in p:
                    p["say"] = "@" + p["say"]
            for name, line in re.findall(r'\t(Display Text Message|Set Mission Objectives|Leader Board \w+)\([^"\n]*"((?:[^"\\]|\\.)*)"', script(d)):
                self.assertTrue(line.startswith("@"), line)

    def test_fight_is_sane(self):
        """뻔한 싸움은 뻔하게 끝나야 한다."""
        w = lambda order="attack", **foes: [{"foes": {k.replace("_", " "): n for k, n in foes.items()}, "from": ["x"], "order": order, "after": 0}]
        place = {"spots": {"x": (1300, 0)}, "wide": 480}
        lost = lambda mine, waves, **kw: fight.fight(mine, waves, 1, .5, place, **kw)[0] > 0
        self.assertFalse(lost(["Zerg Ultralisk"] * 2, w(Terran_Marine=3)))
        self.assertTrue(lost(["Terran Marine"], w(Zerg_Zergling=6)))
        self.assertTrue(lost(["Protoss Zealot"] * 6, w(Zerg_Mutalisk=1)))           # 못 때린다
        self.assertFalse(lost(["Terran Marine"] * 6, w("hold", Zerg_Hydralisk=1)))   # 제자리에 선 적에게는 다가간다
        many = w(Zerg_Zergling=8) + [dict(w(Zerg_Zergling=8)[0], after=60)]
        self.assertTrue(lost(["Terran Marine"] * 6, w(Zerg_Zergling=16)))
        self.assertLess(sum(lost(["Terran Marine"] * 9, x) for x in [many]), 1 + sum(lost(["Terran Marine"] * 9, x) for x in [w(Zerg_Zergling=16)]))
        self.assertFalse(lost(["Zerg Ultralisk"], w(Terran_Marine=40), aim={"hold": 8}))    # 버티기만 하면 된다
        boss = [dict(w(Zerg_Zergling=1)[0], foes={"Zerg Zergling": 1, "Terran Siege Tank (Siege Mode)": 9})]
        self.assertFalse(lost(["Zerg Mutalisk"] * 4, boss, aim={"leader": "Zerg Zergling"}))
        strong = {"Terran Marine": {"damage": 60}}
        self.assertFalse(lost(["Terran Marine"] * 3, w(Zerg_Zergling=8), stats=strong))
        self.assertAlmostEqual(fight.fight([("Zerg Ultralisk", .5)], w(Terran_Marine=1), 1, .5, place)[1][0][1], .5, delta=.05)   # 다친 채로 데려간다

    def test_headcount_is_off_unless_asked(self):
        """몇 명이 하든 적도 복권도 같다. 사용자가 바랄 때만 켠다."""
        d = load()
        self.assertEqual({balance.handout(d, 3, n) for n in range(1, 7)}, {4})
        self.assertEqual(plan.foes_of(d, 5, 1), plan.foes_of(d, 5, 6))
        self.assertNotIn(rules.SHARED["size"] + '", At least', script(d))
        d["headcount"] = {"each": [6, 4, 4, 3, 3, 3], "foes": True}
        self.assertIn("headcount 가 켜져", "\n".join(plan.check(d)))
        self.assertGreater(sum(plan.foes_of(d, 5, 6).values()), sum(plan.foes_of(d, 5, 1).values()))
        self.assertIn(rules.SHARED["size"] + '", At least', script(d))


def one_arena(d: dict) -> None:
    d["places"]["arenas"] = d["places"]["arenas"][:1]


class Asked(unittest.TestCase):
    """사용자가 할 법한 말이 코드를 안 고치고 설계만으로 되는가. 값과 글을 검사하고, 트리거를 끝까지 돌려 본다."""

    def play(self, d: dict, seats=(1, 2), **kw) -> Table:
        plan.check(d)
        t = Table(d, script(d), seats).go(**kw)
        self.assertEqual(set(t.w.done), set(t.w.humans), (t.val("phase"), t.val("stage"), t.w.now))
        return t

    def test_no_air_only_swarm(self):
        """저글링 떼만 점점 많이 오게 해 줘. 공중은 빼고."""
        d = load()
        for i, s in enumerate(d["stages"]):
            s.pop("waves", 0), s.update(foes={"Zerg Zergling": 5 + 2 * i}, order="attack", **{"from": ["동쪽 끝", "북쪽 비탈"]})
        d["text"].pop("wave")
        d["bend"] = {"mix": "저글링 떼만 점점 많이"}
        t = self.play(d)
        self.assertEqual(set(t.w.done.values()), {"Victory"})
        self.assertEqual({x[1] for x in t.trace[4][2]}, {"foe 1-1", "foe 1-2"})

    def test_lunch_break(self):
        """점심시간에 할 거라 다섯 단계만."""
        d = load()
        d.update(stages=d["stages"][:5], minutes=[2, 8])
        d["text"].pop("wave")
        self.assertEqual(self.play(d).val("stage"), 5)

    def test_plain(self):
        """업그레이드도 보너스도 돈도 꽝도 없이 복권만."""
        d = load()
        for k in ("upgrades", "bonus", "pay"):
            d.pop(k)
        d["pool"][0]["weight"] += d["blank"]
        d["blank"], d["tickets"] = 0, {"start": 8, "each": 6}
        for k in ("trades", "yards", "yard_columns"):
            d["places"].pop(k)
        d["units"].pop("token")
        d["text"]["briefing"] = d["text"]["briefing"][:3]
        for k in ("blank", "odds_blank", "pity", "bonus", "trade", "pay"):
            d["text"].pop(k)
        d["text"]["board"] = "킬"
        self.assertEqual(plan.buildings(d), [])
        self.play(d)

    def test_only_attack_upgrades(self):
        """공업만 팔아 줘. 보병은 싸게 열 단계까지. 속업은 사게."""
        d = load()
        self.assertIn("bend.upgrades", why(lambda x: x["upgrades"].update(ids=[7, 8, 9, 13])))
        d["upgrades"].update(ids=[7, 8, 9, 13, 34], lines={"7": {"cost": 5, "max": 10}, "34": {"cost": 90}})
        d["bend"] = {"upgrades": "공업만 팔아 줘"}
        plan.check(d)
        self.assertEqual(plan.lines(d)[7], (5, 5, 10))
        self.assertEqual(plan.lines(d)[34], (90, 5, 1))
        self.assertIn("Protoss Citadel of Adun", plan.buildings(d))
        self.assertNotIn((34, (1, 1)), recipe.opened(d)[1].items())

    def test_no_mines(self):
        """마인은 못 쓰게, 벌처 속업도 없이."""
        d = load()
        d["locked"] = {"techs": [3], "upgrades": [17]}
        plan.check(d)
        techs, ups = recipe.opened(d)
        self.assertNotIn(3, techs)
        self.assertNotIn(17, ups)

    def test_survivors_and_lives(self):
        """살아남은 유닛은 다음 단계로 데려가고, 목숨은 셋."""
        d = load()
        d["rules"].update(keep="all", heal=True, lives=3)
        d["text"]["life"] = "\x06전멸! \x02남은 목숨 \x04{lives}"
        t = self.play(d, lose=((1, 4), (2, 4)))
        self.assertEqual(set(t.w.done.values()), {"Victory"})
        self.assertEqual(sum("전멸" in x[2] for x in t.w.says), 2)           # 두 사람에게 한 번씩
        self.assertEqual([s for s, w, _ in t.trace if w == 1].count(4), 2)     # 4단계를 다시 했다
        self.assertTrue(any(x[0] in t.fighters for x in t.w.units[1]))
        t = Table(d, script(d), [1]).go(lose=((1, 4),), stop=lambda t: t.val("stage") == 4 and t.val("lives") == 2 and t.val("phase") == rules.PREP, keep=99)
        self.assertGreaterEqual(t.w.count(1, d["units"]["ticket"]), d["tickets"]["start"])     # 다시 해 볼 만큼 받는다
        t = self.play(d, lose=tuple((p, s) for p in (1, 2) for s in (3, 4, 5)))
        self.assertEqual(set(t.w.done.values()), {"Defeat"})

    def test_buy_tickets_and_prizes(self):
        """미네랄로 복권을 사게, 복권에서 돈이나 복권 두 장도 나오게."""
        d = load(STATION)
        d["pool"][-1:] = [{"gives": "ore", "amount": 60, "weight": 2}, {"gives": "ticket", "amount": 2, "weight": 1}]
        t = Table(d, script(d), [2]).go(stop=lambda t: t.val("phase") == rules.PREP)
        t.w.ore[2] = 130
        next(x for x in t.w.units[2] if x[0] == d["units"]["buyer"])[1] = "shop"
        before = t.w.count(2, d["units"]["ticket"])
        for _ in range(6):
            t.w.turn()
        self.assertEqual((t.w.count(2, d["units"]["ticket"]) - before, t.w.ore[2]), (2, 10))
        self.assertEqual(sum("부족" in x[2] for x in t.w.says), 0)

    def test_boss_later_and_guards(self):
        """보스는 나중에 나오게, 이 단계 적은 제자리에서 지키게, 마지막은 버티기로."""
        d = load()
        d["stages"][3].update(order="hold")
        last = d["stages"][-1]
        last["waves"][1].update(after=80)
        last["aim"] = {"hold": 100, "say": "\x07시계가 0이 될 때까지 버티기"}
        t = Table(d, script(d), [1])
        guard = [a for _, c, acts in play.parse(script(d)) if any(x[1][1:] == [rules.SHARED["stage"], "Exactly", "4"] for x in c if x[0] == "Deaths") for n, a in acts if n == "Order"]
        self.assertEqual(guard, [])
        t.go()
        self.assertEqual(t.w.done, {1: "Victory"})

    def test_each_for_themselves(self):
        """사람마다 따로 싸우고 마지막까지 남은 사람이 이기게."""
        d = load(RIVERS)
        t = self.play(d, seats=(1, 2, 4), lose=((1, 2), (1, 4), (4, 3), (4, 5)))
        self.assertEqual(t.w.done, {1: "Defeat", 2: "Victory", 4: "Defeat"})
        self.assertEqual(t.val("stage"), 5)                                     # 하나만 남은 그 자리에서 끝난다
        t = self.play(d, seats=(3,), lose=((3, 6),))                           # 혼자는 끝까지 간다. 목숨 하나를 잃어도 다음 단계에 돌아온다
        self.assertEqual((t.w.done, t.val("stage")), ({3: "Victory"}, len(d["stages"])))
        t = self.play(d, seats=(1, 2), lose=tuple((p, s) for p in (1, 2) for s in (3, 7)))
        self.assertEqual(set(t.w.done.values()), {"Defeat"})                     # 함께 떨어지면 아무도 못 이긴다
        t = self.play(d, seats=(1, 3), lose=((1, len(d["stages"])), (3, len(d["stages"]))))
        self.assertEqual(set(t.w.done.values()), {"Defeat"})                     # 마지막 단계에는 돌아올 다음이 없다

    def test_very_easy_and_hell(self):
        """친구들이랑 가볍게 / 백 명 중 한 명만 깨는 지옥."""
        rows = lambda won, all_: {"table": [{}], "margin": 1, "other": {}, "last": 1, "wise": [(i < won, 0, 1, 60, [60]) for i in range(all_)]}
        for level, won, ok in (("쉬움", 95, True), ("쉬움", 40, False), ("지옥", 2, True), ("지옥", 50, False), ("보통", 65, True)):
            d = {"difficulty": {"level": level, "people": 1}, "rules": {"fight": "together"}, "stages": [{}]}
            self.assertEqual(not balance.problems(rows(won, 100), d)[0], ok, (level, won))

    def test_strong_marines_and_fanfare(self):
        """마린 공격력을 두 배로. 대박이 나오면 팡파르. 순위판에는 남은 복권."""
        d = load()
        d.update(stats={"Terran Marine": {"damage": 12, "hp": 80}}, board="tickets")
        d["pool"][0].update(say="\x07마린이다!", sound="sound\\Misc\\YouWin.wav")
        plan.check(d)
        text = script(d)
        self.assertIn('Play WAV("sound\\\\Misc\\\\YouWin.wav"', text)
        self.assertIn(f'Leader Board Control(', text)
        self.assertEqual(fight.shots("Terran Marine", d["stats"])[0][0], 12)


class Ground(unittest.TestCase):
    def bad(self, change, path=ICE) -> str:
        d = load(path)
        change(d)
        d["map"]["doodads"] = []
        return "\n".join(land.problems(d, land.survey(d))[0])

    def test_cut_road(self):
        got = self.bad(lambda d: d["map"]["paint"].append({"terrain": "High Snow", "shape": "line", "points": [[48, 54], [48, 95]], "width": 9}))
        self.assertIn("걸어올 수 없습니다", got)

    def test_bad_places(self):
        def spoil(d):
            d["places"]["scratch"] = [22, 26]
            d["places"]["yards"][0] = [20, 60]
        got = self.bad(spoil)
        for part in ("저절로 비콘을 밟습니다", "yards 1번"):
            self.assertIn(part, got)
        self.assertIn("한 화면에 안 들어옵니다", self.bad(lambda d: d["places"].update(scratch=[26, 81]), SHORE))

    def test_square_rooms(self):
        """네모 타일로 깐 방도 된다. 벽을 두른 방은 새지 않고, 벽 그림이 없는 타일셋은 알려 준다."""
        d = load(STATION)
        self.assertEqual(land.problems(d, land.survey(d))[0], [])
        d["map"].update(tileset="badlands", ground="Dirt")
        swap = {"Platform": "Asphalt", "Dark Platform": "Dirt", "Plating": "Asphalt", "Solar Array": "Rocky Ground", "Rusty Pit": "Mud", "Space": land.VOID}
        for f in d["map"]["tiles"]["floor"]:
            f["terrain"] = swap[f["terrain"]]
        d["map"]["tiles"].update(wall=True, rest=land.VOID)
        ground = land.survey(d)
        self.assertEqual(land.problems(d, ground)[0], [])
        self.assertEqual(len(set(land.zones(d, ground)[0]) | {land.zones(d, ground)[1]}), 4)
        with self.assertRaises(plan.Rejected) as got:
            land.survey(dict(load(STATION), map={**load(STATION)["map"], "tiles": {**load(STATION)["map"]["tiles"], "wall": True}}))
        self.assertIn("벽 그림이 없습니다", str(got.exception))

    def test_tickets_inside_the_arena(self):
        """복권 비콘을 싸움터 안에 둬 줘: 거절하지 않고 알린다."""
        d = load(STATION)
        d["map"]["tiles"]["floor"].append({"terrain": "Platform", "box": [44, 74, 18, 6]})
        bad, told = land.problems(d, land.survey(d))
        self.assertEqual(bad, [])
        self.assertIn("복권은 무적", "\n".join(told))

    def test_outside_covers_everything(self):
        for path in PATHS:
            d = load(path)
            ground = land.survey(d)
            boxes = land.outside(d, ground)
            for part in {*land.zones(d, ground)[0], land.zones(d, ground)[1]}:      # 놀이하는 땅은 하나도 안 덮는다
                self.assertFalse([c for c in ground.cells[part] if any(b[0] <= c[0] / 4 < b[2] and b[1] <= c[1] / 4 < b[3] for b in boxes)])
            for a in boxes:
                self.assertFalse([b for b in boxes if a is not b and a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]])


class Built(unittest.TestCase):
    """맵을 만들어 저장된 트리거를 돌려 본다."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.maps, cls.texts, cls.extra = {}, {}, recipe.parse_extra([os.path.join(FOLDER, "extras", "gift.txt")])
        for path in PATHS:
            out = os.path.join(cls.tmp.name, os.path.basename(path)[:-5] + ".scx")
            recipe.build(load(path), out, cls.extra if path == SHORE else None)
            cls.maps[path], cls.texts[path] = out, scmap.Cli(out).trigger_text()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_map(self, path=ICE, seats=(1,), **kw) -> Table:
        return Table(load(path), self.texts[path], seats).go(**kw)

    def test_common_checks(self):
        for path in self.maps.values():
            for name in ("check_map.py", "check_buttons.py"):
                got = subprocess.run([sys.executable, os.path.join(SCRIPTS, name), path], capture_output=True, text=True, stdin=subprocess.DEVNULL)
                self.assertEqual(got.returncode, 0, got.stdout + got.stderr)

    def test_first_minute(self):
        """시작하면 곧 복권을 받고, 비콘에 올리면 유닛이나 꽝이 나온다."""
        for path, text in self.texts.items():
            d = load(path)
            t = Table(d, text, [2]).go(stop=lambda t: t.val("phase") == rules.PREP)
            self.assertLess(t.w.now, 12)
            mine = t.w.match(2, d["units"]["ticket"], "home")
            self.assertEqual(len(mine), d["tickets"]["start"])
            for x in mine:
                x[1] = "scratch"
            for _ in range(14):
                t.w.turn()
            self.assertTrue({x[0] for x in t.w.units[2]} & t.fighters)
            self.assertTrue(any(rules.esc(d["text"]["first"])[4:20] in x[2] for x in t.w.says))

    def test_to_the_end_with_the_right_foes(self):
        for path, seats in ((ICE, [1]), (ICE, [2, 5, 6]), (SHORE, [4]), (SHORE, [1, 2, 3, 4]), (STATION, [3]), (STATION, [1, 2, 4]), (RIVERS, [2])):
            d, t = load(path), self.run_map(path, seats)
            self.assertEqual(t.w.done, {p: "Victory" for p in seats}, (path, seats, t.val("stage"), t.val("wave")))
            self.assertTrue(all(t.w.count(p, "Map Revealer") for p in seats))         # 시야가 끝까지 남는다
            for s in range(len(d["stages"])):
                got = [x for x in t.trace if x[0] == s + 1]
                self.assertEqual([w for _, w, _ in got], list(range(1, len(got) + 1)))
                first = plan.waves(d, s)[0]["foes"]
                seen = {u: sum(x[0] == u for x in got[0][2]) for u in first}
                self.assertEqual(seen, {u: n * len(seats) if t.each else n for u, n in first.items()}, (path, s + 1))
                k = plan.arena_of(d, s) + 1
                if not t.each:
                    self.assertEqual({x[1].split()[1].split("-")[0] for x in got[0][2]}, {str(k)})

    def test_waves_come_in_time(self):
        """앞의 적을 못 잡아도 때가 되면 다음 묶음이 오고, 버티는 단계는 시계가 다 되면 끝난다."""
        t = Table(load(SHORE), self.texts[SHORE], [1])
        t.kill = lambda foes: None if t.val("stage") == 5 else Table.kill(t, foes)
        t.go(stop=lambda t: t.val("stage") == 6)
        self.assertEqual([len(f) for s, _, f in t.trace if s == 5], [n for n in __import__("itertools").accumulate(sum(w["foes"].values()) for w in plan.waves(load(SHORE), 4))])
        self.assertFalse([x for x in t.w.units[8] if x[0] in t.kinds])

    def test_leaving(self):
        """방장이 나가도 다음 사람이 시작하고, 싸우다 나가도 남은 사람은 끝까지 간다."""
        t = self.run_map(ICE, [1, 3, 5], leave=((1, 3), (3, 5)))
        self.assertEqual(t.w.done, {5: "Victory"})
        t = self.run_map(RIVERS, [1, 2, 3], leave=((1, 2), (3, 4)))
        self.assertEqual(t.w.done, {2: "Victory"})
        self.assertEqual(t.val("stage"), 4)

    def test_nobody_starts(self):
        """아무도 시작하지 않아도 시계가 다 되면 싸움이 난다."""
        self.assertEqual(self.run_map(SHORE, [2], start=False).w.done, {2: "Victory"})

    def test_losing(self):
        t = self.run_map(ICE, [1, 2], lose=((1, 4), (2, 4)))
        self.assertEqual(t.w.done, {1: "Defeat", 2: "Defeat"})
        t = self.run_map(SHORE, [1, 2], lose=((1, 4), (2, 4)))                      # 목숨이 둘이라 그 단계를 다시 한다
        self.assertEqual(set(t.w.done.values()), {"Victory"})
        t = Table(load(ICE), self.texts[ICE], [1])
        t.kill = lambda foes: None
        t.go(hours=.1, keep=3)
        t.w.units[1] = [x for x in t.w.units[1] if x[0] not in t.fighters]
        t.go(hours=.2, keep=99)
        self.assertEqual(t.w.done, {})                                               # 복권이 남아 있으면 지지 않는다

    def test_what_stays(self):
        """유닛은 사라지고 복권은 남는 맵과, 유닛이 따라오는 맵. 옮겨 간 싸움터가 밝아진다."""
        t = self.run_map(ICE, [1], keep=5, stop=lambda t: t.val("stage") == 3 and t.val("phase") == rules.PREP)
        self.assertGreaterEqual(t.w.count(1, t.d["units"]["ticket"]), 5)
        self.assertEqual(sum(x[0] in t.fighters for x in t.w.units[1]), 0)
        t = self.run_map(STATION, [1, 2], stop=lambda t: t.val("stage") == 4 and t.val("phase") == rules.PREP)
        army = [x for x in t.w.units[1] if x[0] in t.fighters]
        self.assertTrue(army)
        self.assertEqual({x[1] for x in army}, {"start 2"})
        self.assertTrue([x for x in t.w.units[1] if x[0] == "Map Revealer" and x[1].startswith("light 2")])

    def test_first_look(self):
        """안 가 본 곳은 검다. 시작할 때 복권방과 첫 싸움터만 밝고, 복권과 긁는 비콘이 한 화면에 있다."""
        see = fight.dat()["Map Revealer"]["sight"]
        for path, out in self.maps.items():
            d, cli = load(path), scmap.Cli(out)
            ground = land.Land(*land.measure(d, cli))
            parts, room = land.zones(d, ground)
            for p in range(1, d["players"] + 1):
                eyes = [(u["x"] / 32, u["y"] / 32) for u in cli.units() if u["type_name"] == "Map Revealer" and u["owner"] == p]
                dark = lambda part: [c for c in {(x // 4 + .5, y // 4 + .5) for x, y in ground.cells[part]} if all(math.dist(c, e) > see for e in eyes)]
                first = parts[p - 1] if d["rules"]["fight"] == "each" else parts[plan.arena_of(d, 0)]
                self.assertEqual((dark(room), dark(first)), ([], []))
                for other in set(parts) - {first}:
                    self.assertGreater(len(dark(other)), .5 * ground.size(other), path)
            self.assertEqual(set(recipe.chunks(out)["MASK"]), {255})
            x, y = plan.look(d)
            for k in ("home", "scratch"):
                self.assertTrue(abs(d["places"][k][0] - x) <= 8.5 and abs(d["places"][k][1] - y) <= 4.5, k)

    def test_tickets_cannot_die(self):
        """복권과 비콘에 올리는 유닛은 무적으로 나온다."""
        for path, text in self.texts.items():
            for u in load(path)["units"].values():
                made = [(n, a) for _, _, acts in play.parse(text) for n, a in acts if n.startswith("Create Unit") and a[1] == u]
                self.assertTrue(made)
                self.assertEqual({(n, a[-1]) for n, a in made}, {("Create Unit with Properties", "1")})

    def test_values_live_where_the_game_keeps_them(self):
        """P9~P12 의 죽음 수는 게임에서 바뀌지 않는다. 저장본에도 없어야 하고, 얹는 트리거에 있으면 거절한다."""
        for text in self.texts.values():
            self.assertEqual(recipe.dead_cells(text), [])
        extra = recipe.parse_extra()
        extra["triggers"] = ['Trigger("Player 8"){\nConditions:\n\tAlways();\n\nActions:\n\tSet Deaths("Player 10", "Zerg Egg", Add, 1);\n}']
        with self.assertRaises(plan.Rejected) as got:
            recipe.build(load(), os.path.join(self.tmp.name, "x.scx"), extra)
        self.assertIn("Player 10", str(got.exception))

    def test_foes_share_our_sight(self):
        """적(P8)이 사람 모두의 시야를 받아야 숨은 유닛을 쏜다."""
        for path, text in self.texts.items():
            got = {a[0] for who, _, does in play.parse(text) if who == [8] for n, a in does if n == "Run AI Script"}
            self.assertEqual(len(got), load(path)["players"], got)

    def test_sounds_exist(self):
        for text in self.texts.values():
            for path in {a[0].replace("\\\\", "\\") for _, _, does in play.parse(text) for n, a in does if n == "Play WAV"}:
                got = subprocess.run([scmap.find_cli(), "has-asset", scmap.find_install(), path], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
                self.assertIn("있음", got, path)

    def test_wrong_value_is_caught(self):
        """저장본의 값이 하나라도 다르면 잡아낸다. 무기 피해도 본다."""
        d = load()
        d["stages"][2]["foes"] = {"Protoss Zealot": 9}
        d["upgrades"]["cost"] += 1
        got = "\n".join(recipe.differences(self.maps[ICE], d))
        self.assertIn("만드는 적", got)
        self.assertIn("값과 시간", got)
        d = load(STATION)
        d["stats"]["Infested Kerrigan (Infested Terran)"]["damage"] += 1
        self.assertIn("피해", "\n".join(recipe.differences(self.maps[STATION], d)))

    def test_maps_differ(self):
        for a, b in ((ICE, SHORE), (STATION, RIVERS), (ICE, STATION)):
            got = subprocess.run([sys.executable, os.path.join(SCRIPTS, "compare_maps.py"), self.maps[a], self.maps[b]], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
            for what, top in (("글", .06), ("유닛 배치", .05), ("로케이션 상자", .1)):
                m = re.search(rf"{what}[^\n]*맵 (\d+)개 중 똑같은 것 (\d+)개", got)
                self.assertLess(int(m[2]) / int(m[1]), top, got)


class Balance(unittest.TestCase):
    """난이도. 오래 걸려 판 수를 줄여 본다."""

    def rate(self, change, path=ICE, games=16):
        d = load(path)
        change(d)
        d["_field"] = land.fields(d, land.survey(load(path)))
        return balance.problems(balance.survey(d, games), d)

    def test_too_easy_for_the_level(self):
        def spoil(d):
            for s in d["stages"]:
                s.pop("waves", 0), s.update(foes={"Zerg Zergling": 1}, **{"from": "동쪽 끝", "order": "attack"})
        bad, told = self.rate(spoil)
        self.assertIn("고른 난이도는", "\n".join(bad))
        self.assertIn("아낄 까닭이 없습니다", "\n".join(told))

    def test_nobody_can_win(self):
        def spoil(d):
            for s in d["stages"][3:]:
                for w in s.get("waves") or [s]:
                    w["foes"] = {u: n * 4 for u, n in w["foes"].items()}
        self.assertIn("한 판도 못 깹니다", "\n".join(self.rate(spoil)[0]))

    def test_lives_and_survivors_help(self):
        d = load()
        d["_field"] = land.fields(d, land.survey(d))
        t = balance.worth(d, .5)
        win = lambda **k: balance.rate(balance.runs({**d, "rules": {**d["rules"], **k}}, t, 1, "wise", 1.1, 48, .5))
        plain = win()
        self.assertGreater(win(lives=3), plain)
        self.assertGreater(win(keep="all"), plain)


if __name__ == "__main__":
    unittest.main()
