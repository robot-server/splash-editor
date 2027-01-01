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
                    ready = w.timer < self.d["prep"] - 10 if self.d.get("prep") else sum(y[1].startswith("start") for q in w.humans for y in w.units[q]) > 3 or len(home) <= keep
                    if x[0] == u["starter"] and start and phase == rules.PREP and ready:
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
        got = why(lambda d: (labs(d), d.update(blank=8), d["upgrades"]["ids"].remove(9), d["stages"][2].update(foes={"Protoss Scarab": 2})))
        for part in ("더하면", "공중 공업(9): 레이스", "Protoss Scarab 은 적으로 쓸 수 없습니다: 트리거로 만들 수 없습니다"):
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
            "after": lambda d: (twice(d, 11), d["stages"][10]["waves"][1].update(after=0)),
            "aim.leader": lambda d: d["stages"][0].update(aim={"leader": "Zerg Ultralisk", "say": "잡기"}),
            "last 는 fight 가 each": lambda d: d["rules"].update(win="last"),
            "arenas 가 사람 수": lambda d: d["rules"].update(fight="each") or d["text"].update(gone="\x06탈락"),
            "받는 유닛이 하나도": lambda d: (labs(d), d["upgrades"]["ids"].append(14)),
            "파일런에서 멀어": lambda d: labs(d) or d["upgrades"].update(ids=[13, 5, 33, 34, 7, 0, 8, 1, 9, 2]) or d["places"].update(yard_columns=1),
            "돈을 쓸 곳은 있는데": lambda d: (d.pop("pay"), d["text"].pop("pay")),
            "프로브 안내가 없습니다": lambda d: d["text"].update(briefing=d["text"]["briefing"][:4]),
            "build 는 복권에 있는 일꾼의": lambda d: (d["pool"].pop(), d["places"].pop("yards")),
            "끝없이 긁게": lambda d: d["pool"].append({"gives": "ticket", "amount": 9, "weight": 30}) or d["text"].update(prize="{name}"),
            "시간을 숫자로": lambda d: d["text"].update(call="30초 뒤에 시작합니다"),
            "모르는 자리표": lambda d: d["text"].update(won="{score}점"),
            "'저글링이 일곱' 이라고 적었는데": lambda d: d["stages"][0].update(tip="저글링이 일곱 마리 옵니다"),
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
            s.update(foes={"Zerg Zergling": 5})
        d["stages"][15]["tip"] = "\x03벽에 붙어\x02 싸우세요"
        told = "\n".join(plan.check(d))
        self.assertIn("종류 조합", told)
        d["bend"] = {"mix": "저글링 떼만 점점 많이 오게 해 달라고 했다"}
        self.assertNotIn("종류 조합", "\n".join(plan.check(d)))

    def test_silence_means_the_learned_way(self):
        """아무 말이 없으면 배운 맵의 방식이다. 다르게 고르면 무엇이 다른지 알려 준다."""
        for path in (ICE, SHORE):
            self.assertEqual(plan.strays(load(path)), [])
            raw = plan.read(path)
            self.assertFalse({"rules", "prep", "shop", "upgrades"} & set(raw))
            for s in raw["stages"]:
                self.assertFalse({"waves", "order", "aim"} & set(s))
        for path, parts in ((STATION, ("복권 가게", "유닛 데려가기")), (RIVERS, ("공·방업", "저절로 시작하는 시계"))):
            told = "\n".join(plan.check(load(path)))
            for part in ("배운 맵과 다르게 고른 것", *parts):
                self.assertIn(part, told)

    def test_unmeasured_foes_are_only_told(self):
        """마법을 쓰거나 숨는 적도 막지 않는다. 난이도를 못 쟀다고 알리고, 기술과 마나를 준다."""
        d = load()
        d["stages"][5]["foes"] = {"Protoss High Templar": 2, "Terran Medic": 1, "Infested Terran": 3, "Zerg Lurker": 1}
        told = "\n".join(plan.check(d))
        self.assertIn("난이도를 못 쟀습니다", told)
        self.assertIn("적 러커", told)
        self.assertLessEqual({19, 34, 11}, recipe.learned(d))
        self.assertEqual(recipe.learned(load()), set())
        self.assertIn('Create Unit with Properties("Player 8", "Protoss High Templar", 2, "foe 1-1", 7)', rules.Rules(d, {"Protoss High Templar": 7}, 2, [["x"]]).text())

    def test_cannons_in_the_estimate(self):
        """프로브는 가진 돈만큼만 짓고, 포토 캐논만 남으면 진다."""
        d = load()
        d["_field"] = {}
        row = {"Protoss Photon Cannon": (.25, 0.), "Protoss Probe": (2., 0.)}
        g = balance.Game(d, [{**{p["unit"]: (.2, 0.) for p in plan.fighters(d)}, **row}] * len(d["stages"]), 1, "wise", 1.1, 1, .5)
        g.ore, g.built = [30], 0
        self.assertEqual(g.construct(0, 0, 1., 1., "Protoss Probe"), (["Protoss Photon Cannon"] * 4, 1.))
        self.assertEqual(g.ore, [30 - 3 - 16])
        self.assertEqual(len(g.construct(0, 0, 9., 1., "Protoss Probe")[0]), 2)                    # 남은 11원으로는 둘까지
        wave = [{"foes": {"Zerg Zergling": 4}, "from": ["x"], "order": "patrol", "after": 0}]
        place = {"spots": {"x": (1300, 0)}, "wide": 480}
        fort = ["Protoss Photon Cannon"] * 5
        self.assertEqual(fight.fight(fort, wave, 1, .5, place)[0], 0)
        self.assertGreater(fight.fight(fort, wave, 1, .5, place, more=lambda rest, mine: None)[0], 0)
        self.assertEqual(fight.fight([*fort, "Protoss Probe"], wave, 1, .5, place, more=lambda rest, mine: None)[0], 0)
        self.assertGreater(fight.fight(fort, [dict(wave[0], foes={"Terran Siege Tank (Siege Mode)": 1})], 1, .5, place)[0], 0)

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

    def test_headcount_only_adds_foes(self):
        """인원 보정은 기본이 켜짐이고 적의 수만 는다. 끄면 몇 명이 하든 가득 찬 인원의 수다."""
        for path in (ICE, SHORE, STATION):
            d = load(path)
            for s in range(len(d["stages"])):
                row = [sum(plan.foes_of(d, s, n).values()) for n in range(1, 8)]
                self.assertEqual(row, sorted(row))
                self.assertLess(row[0], row[6])
            self.assertIn("인원 보정이 켜져", "\n".join(plan.check(d)))
            off = {**d, "headcount": {**d["headcount"], "on": False}}
            self.assertEqual({str(plan.foes_of(off, 1, n)) for n in range(1, 8)}, {str(plan.foes_of(d, 1, 7))})
            self.assertEqual((balance.crews(d), balance.crews(off)), ([1, 4, 7], [7]))
            self.assertEqual(balance.crews({**d, "headcount": False}), [7])
            self.assertNotIn(rules.SHARED["size"] + '", At least, 1)', script(off))
            # 적을 만드는 것과 그 수를 적은 글 말고는 사람 수를 보는 트리거가 없다
            for _, when, does in play.parse(script(d)):
                if any(n == "Deaths" and a[1] == rules.SHARED["size"] for n, a in when):
                    self.assertFalse({"Set Resources", "Modify Unit Hit Points", "Set Countdown Timer"} & {n for n, _ in does})
                    self.assertFalse([a for n, a in does if n.startswith("Create Unit") and a[0] != "Player 8"])
        d = load(STATION)
        self.assertEqual([plan.foes_of(d, 8, n)["Infested Kerrigan (Infested Terran)"] for n in (1, 4, 7)], [1, 2, 3])
        d = load(RIVERS)
        self.assertEqual({str(plan.foes_of(d, 3, n)) for n in range(1, 8)}, {str(plan.foes_of(d, 3, 1))})
        self.assertIn("지금 있는 사람의 줄에만", "\n".join(plan.check(d)))
        for bad in ({"grow": [1, 2, 3]}, {"grow": [2, 2, 3, 4, 5, 6, 7]}, {"boss": [1, 1, 1.5, 2, 2, 2, 3]}):
            self.assertIn("배인지 7개를", why(lambda d: d.update(headcount=bad)))
        self.assertIn("headcount.each 는 모르는 칸", why(lambda d: d.update(headcount={"each": [6, 4, 4, 3, 3, 3, 3]})))      # 사람에게 더 주는 보정은 없다
        self.assertIn("배틀크루저 한", why(lambda d: d["stages"][15].update(tip="배틀크루저 한 대입니다")))      # 손으로 적은 수는 사람 수를 못 따라간다

    def test_levels_up_to_255(self):
        """공·방업은 0단계에서 255단계까지다. 낮추려면 까닭을 적어야 하고, 적으면 그 값대로 나온다."""
        d = load(RIVERS)
        self.assertEqual([recipe.opened(d)[1][u] for u in (13, 5, 34, 33)], [(0, 255), (0, 255), (0, 1), (0, 1)])
        self.assertIn("255단계까지", script(d) + rules.briefing(d))
        self.assertIn("bend.levels", why(lambda d: d["upgrades"].update(max=20), RIVERS))
        self.assertIn("bend.levels", why(lambda d: d["upgrades"].update(start=3), RIVERS))
        self.assertIn("65535", why(lambda d: d["upgrades"].update(step=400), RIVERS))
        d["upgrades"].update(max=20, start=2)
        d["bend"] = {"levels": "업글은 2에서 시작해 20까지만 해 줘"}
        plan.check(d)
        self.assertEqual(recipe.opened(d)[1][13], (2, 20))
        self.assertIn("20단계까지", rules.briefing(d))

    def test_every_seat_is_used(self):
        """안 적으면 일곱 자리를 모두 쓴다. 자리를 남기려면 까닭을 적어야 한다."""
        for path in PATHS:
            d = load(path)
            self.assertNotIn("players", plan.read(path))
            self.assertEqual(d["players"], 7)
        few = lambda d: (d.update(players=5), d["places"].update(yards=d["places"]["yards"][:5]))
        self.assertIn("2자리가 남습니다", why(few))
        self.assertEqual(why(lambda d: (few(d), d.update(bend={"players": "다섯 명이 할 맵이라고 했다"}))), "")
        self.assertIn("1~7 사이", why(lambda d: d.update(players=8)))

    def test_numbers_in_tips_follow_the_design(self):
        """도움말의 적 수는 설계에서 온다. 적의 수나 사람 수가 바뀌면 글도 따라간다."""
        d = load()
        d["stages"][0]["tip"] = "\x04저글링 {저글링}마리\x02입니다. 붙기 전에 쏘세요"
        for n in (3, 7):
            d["stages"][0]["foes"]["Zerg Zergling"] = n
            self.assertEqual(plan.check_text(d), [])
            self.assertIn(f"저글링 {n}마리", script(d))
        for n in {plan.foes_of(d, 0, k)["Zerg Zergling"] for k in range(1, 8)}:
            self.assertIn(f"저글링 {n}마리", script(d))


def labs(d: dict) -> None:
    """A 에 공·방업을 켠다. 사용자가 바랄 때 하는 그대로다."""
    d["upgrades"] = {"ids": [7, 8, 9, 13, 0, 1, 2, 5], "cost": 15, "step": 5}
    d["text"]["briefing"][3] += " 공업과 방업도 삽니다."


def twice(d: dict, n: int, **kw) -> None:
    """n 단계의 적을 둘로 나눠 오게 한다."""
    s = d["stages"][n - 1]
    foes = s.pop("foes")
    s["waves"] = [{"foes": foes}, {"foes": {"Zerg Zergling": 4}, "after": 30, **kw}]
    d["text"]["wave"] = "\x06더 옵니다: \x04{foes}"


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
            s.update(foes={"Zerg Zergling": 4 + i}, order="attack", **{"from": ["동쪽 끝", "북쪽 비탈"]})
        d["stages"][15]["tip"] = "저글링이 {저글링}마리입니다. \x03벽에 붙으세요"
        d["places"]["arenas"][0]["foes"]["북쪽 비탈"] = [66, 66]
        d["bend"] = {"mix": "저글링 떼만 점점 많이"}
        t = self.play(d)
        self.assertEqual(set(t.w.done.values()), {"Victory"})
        self.assertEqual({x[1] for x in t.trace[4][2]}, {"foe 1-1", "foe 1-2"})

    def test_lunch_break(self):
        """점심시간에 할 거라 다섯 단계만."""
        d = load()
        d.update(stages=d["stages"][:5], minutes=[2, 8])
        self.assertEqual(self.play(d).val("stage"), 5)

    def test_plain(self):
        """프로브도 보너스도 돈도 꽝도 없이 복권만."""
        d = load()
        for k in ("bonus", "pay", "build"):
            d.pop(k)
        d["pool"].pop()
        d["pool"][0]["weight"] += d["blank"] + 1
        d["blank"], d["tickets"] = 0, {"start": 8, "each": 6}
        for k in ("trades", "yards"):
            d["places"].pop(k)
        d["units"].pop("token")
        d["text"]["briefing"] = d["text"]["briefing"][:3]
        for k in ("blank", "odds_blank", "bonus", "trade", "pay"):
            d["text"].pop(k)
        d["text"]["board"] = "킬"
        self.assertEqual(plan.buildings(d), [])
        self.play(d)

    def test_only_attack_upgrades(self):
        """공업도 팔아 줘. 보병은 싸게 열 단계까지. 속업은 사게. 공·방업을 켜면 나오는 유닛의 것을 모두 열어야 한다."""
        d = load()
        labs(d)
        self.assertEqual(why(labs), "")
        self.assertIn("bend.upgrades", why(lambda x: labs(x) or x["upgrades"].update(ids=[7, 8, 9, 13])))
        d["upgrades"].update(ids=[7, 8, 9, 13, 34], lines={"7": {"cost": 5, "max": 10}, "34": {"cost": 90}})
        d["bend"] = {"upgrades": "공업만 팔아 줘", "levels": "보병 공업은 열 단계까지만"}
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
        buyer = next(x for x in t.w.units[2] if x[0] == d["units"]["buyer"])
        self.assertEqual((t.w.count(2, d["units"]["ticket"]) - before, t.w.ore[2], buyer[1]), (1, 70, "home"))      # 한 번 올리면 하나만 사고 돌아간다
        t.w.ore[2], buyer[1] = 20, "shop"
        for _ in range(6):
            t.w.turn()
        self.assertEqual((buyer[1], t.w.ore[2]), ("shop", 20))             # 모자라면 밀어내지도 말하지도 않는다
        t.w.ore[2] = 60
        for _ in range(3):
            t.w.turn()
        self.assertEqual((buyer[1], t.w.ore[2]), ("home", 0))               # 모이는 순간 사진다
        self.assertEqual(sum("부족" in x[2] for x in t.w.says), 0)

    def test_boss_later_and_guards(self):
        """보스는 나중에 나오게, 이 단계 적은 제자리에서 지키게, 마지막은 버티기로."""
        d = load()
        d["stages"][3].update(order="hold")
        twice(d, len(d["stages"]))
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
            d = {"difficulty": {"level": level}, "rules": {"fight": "together"}, "stages": [{}]}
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
        for path, seats in ((ICE, [1]), (ICE, [2, 5, 7]), (ICE, [*range(1, 8)]), (SHORE, [7]), (SHORE, [1, 2, 3, 4]), (STATION, [6]), (STATION, [1, 2, 4, 7]), (RIVERS, [2]), (RIVERS, [7])):
            d, t = load(path), self.run_map(path, seats)
            self.assertEqual(t.w.done, {p: "Victory" for p in seats}, (path, seats, t.val("stage"), t.val("wave")))
            self.assertTrue(all(t.w.count(p, "Map Revealer") for p in seats))         # 시야가 끝까지 남는다
            for s in range(len(d["stages"])):
                got = [x for x in t.trace if x[0] == s + 1]
                self.assertEqual([w for _, w, _ in got], list(range(1, len(got) + 1)))
                first = plan.waves(d, s, len(seats))[0]["foes"]
                seen = {u: sum(x[0] == u for x in got[0][2]) for u in first}
                self.assertEqual(seen, {u: n * len(seats) if t.each else n for u, n in first.items()}, (path, s + 1))
                k = plan.arena_of(d, s) + 1
                if not t.each:
                    self.assertEqual({x[1].split()[1].split("-")[0] for x in got[0][2]}, {str(k)})

    def test_waves_come_in_time(self):
        """앞의 적을 못 잡아도 때가 되면 다음 묶음이 오고, 버티는 단계는 시계가 다 되면 끝난다."""
        t = Table(load(STATION), self.texts[STATION], [1])
        t.kill = lambda foes: None if t.val("stage") == 3 else Table.kill(t, foes)
        t.go(stop=lambda t: t.val("stage") == 4)
        self.assertEqual([len(f) for s, _, f in t.trace if s == 3], [n for n in __import__("itertools").accumulate(sum(w["foes"].values()) for w in plan.waves(load(STATION), 2))])
        self.assertFalse([x for x in t.w.units[8] if x[0] in t.kinds])

    def test_leaving(self):
        """방장이 나가도 다음 사람이 시작하고, 싸우다 나가도 남은 사람은 끝까지 간다."""
        t = self.run_map(ICE, [1, 3, 5], leave=((1, 3), (3, 5)))
        self.assertEqual(t.w.done, {5: "Victory"})
        t = self.run_map(RIVERS, [1, 2, 3], leave=((1, 2), (3, 4)))
        self.assertEqual(t.w.done, {2: "Victory"})
        self.assertEqual(t.val("stage"), 4)
        t = self.run_map(SHORE, [*range(1, 8)], leave=((1, 2), (2, 2), (6, 5)))
        self.assertEqual(t.w.done, {p: "Victory" for p in (3, 4, 5, 7)})
        t = self.run_map(RIVERS, [*range(1, 8)], leave=tuple((p, p + 1) for p in range(1, 7)))
        self.assertEqual(t.w.done, {7: "Victory"})

    def test_seats_in_the_map(self):
        """저장한 맵에 빈자리가 없다: 사람 일곱, 컴퓨터 하나. 시작 자리, 편, 시야도 모두 일곱이다."""
        for path, out in self.maps.items():
            c, units, rows = recipe.chunks(out), scmap.Cli(out).units(), play.parse(self.texts[path])
            self.assertEqual([*c["OWNR"][:8]], [6] * 7 + [5], path)
            self.assertEqual([*c["FORC"][:8]], [0] * 7 + [1], path)
            self.assertEqual(sorted(u["owner"] for u in units if u["type_name"] == "Start Location"), [*range(1, 9)])
            for p in range(1, 8):
                self.assertTrue(any(u["type_name"] == "Map Revealer" and u["owner"] == p for u in units))
                own = [(n, a) for who, _, acts in rows if who == [p] for n, a in acts]
                self.assertEqual(sum(n == "Run AI Script" for n, _ in own), 6, (path, p))
                self.assertEqual(sum(n == "Set Alliance Status" for n, _ in own), 6, (path, p))

    def test_foes_follow_the_people_left(self):
        """적이 나올 때 남아 있는 사람을 센다. 싸우다 나가면 다음부터, 준비하다 나가면 바로 줄고 글도 고쳐진다."""
        for path in (ICE, SHORE, STATION):
            d = load(path)
            t = self.run_map(path, [*range(1, 8)], leave=((1, 2), (4, 3), (6, 3)), stop=lambda t: t.val("stage") == 5 and t.val("phase") == rules.PREP)
            for stage, people in ((1, 7), (2, 6), (3, 4), (4, 4)):        # 적이 나오기 직전에 나가도 빠진다
                self.assertEqual(len(next(f for s, w, f in t.trace if (s, w) == (stage, 1))), sum(plan.waves(d, stage - 1, people)[0]["foes"].values()), (path, stage))
            told = lambda n: rules.esc(plan.listing(d, plan.foes_of(d, 4, n)))
            self.assertIn(told(4), t.w.goal[2])
            t.w.leave(7)
            for _ in range(4):
                t.w.turn()
            self.assertIn(told(3), t.w.goal[2])
            t.go(stop=lambda t: t.val("stage") == 6)
            self.assertEqual(len(next(f for s, w, f in t.trace if (s, w) == (5, 1))), sum(plan.waves(d, 4, 3)[0]["foes"].values()))

    def test_odds_are_told_once(self):
        """확률표는 올라설 때 한 번만 뜬다. 단계가 바뀌어도 내려갔다 오지 않으면 다시 안 뜬다."""
        for path in (ICE, STATION, RIVERS):
            d = load(path)
            t = self.run_map(path, [1], stop=lambda t: t.val("phase") == rules.PREP)
            t.w.units[1].append([d["units"]["ticket"], "odds"])
            t.go(stop=lambda t: t.val("stage") == 4)
            self.assertEqual(sum(rules.esc(plan.fill(d, d["text"]["odds_head"])) in x[2] for x in t.w.says), 1, path)

    def test_nobody_starts(self):
        """시작 유닛을 안 올리면 언제까지고 적이 안 온다. 시계를 켠 맵만 저절로 시작한다."""
        for path in (ICE, SHORE, STATION):
            t = self.run_map(path, [2], start=False, hours=.3)
            self.assertEqual((t.w.done, t.trace, t.val("phase"), t.w.timer), ({}, [], rules.PREP, 0))
            self.assertEqual(t.w.count(2, t.d["units"]["starter"]), 1)
            self.assertEqual(t.go(hours=1.5).w.done, {2: "Victory"})                  # 그러다 올리면 그때 시작한다
        self.assertEqual(self.run_map(RIVERS, [2], start=False).w.done, {2: "Victory"})

    def test_probe_money_and_cannons(self):
        """프로브가 나오면 번 돈으로 짓는다. 지은 것은 단계가 바뀌면 사라지고, 포토 캐논만 남으면 진다."""
        for path in (ICE, SHORE):
            d, shop = load(path), ["Protoss Pylon", "Protoss Photon Cannon", "Protoss Photon Cannon"]
            t = Table(d, self.texts[path], [1]).go(stop=lambda t: t.val("stage") == 2 and t.val("phase") == rules.PREP, keep=4)
            self.assertGreaterEqual(t.w.ore[1], d["pay"]["start"])
            t.w.units[1] += [[x, "start 1"] for x in [*shop, "Protoss Probe"]]
            t.go(stop=lambda t: t.val("stage") == 3 and t.val("phase") == rules.PREP, keep=9)
            self.assertEqual([x for x in t.w.units[1] if x[0] in {*shop, "Protoss Probe"}], [])
            self.assertFalse(t.w.done)
            tokens = d["units"]["ticket"], d["units"]["token"]
            t.w.units[1] = [x for x in t.w.units[1] if x[0] not in tokens and x[0] not in t.fighters] + [[x, "start 1"] for x in shop]
            probe = ["Protoss Probe", "start 1"]
            t.w.units[1].append(probe)
            for _ in range(40):
                t.w.turn()
            self.assertFalse(t.w.done)                                                # 프로브가 살아 있으면 아직이다
            t.w.units[1].remove(probe)
            for _ in range(40):
                t.w.turn()
            self.assertEqual(t.w.done, {1: "Defeat"})
            chunk = recipe.chunks(self.maps[path])
            word = lambda at, u: int.from_bytes(chunk["UNIx"][228 * at + fight.dat()[u]["id"] * 2:][:2], "little")
            self.assertEqual([(word(10, u), word(8, u), word(12, u)) for u in shop[:2]], [(3, 15, 0), (4, 15, 0)])
            self.assertEqual({chunk["PUPx"][p * 61 + u] for p in range(12) for u in range(16)}, {0})      # 공·방업은 켠 맵에서만 산다

    def test_losing(self):
        t = self.run_map(ICE, [1, 2], lose=((1, 4), (2, 4)))
        self.assertEqual(t.w.done, {1: "Defeat", 2: "Defeat"})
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
        d["build"]["Protoss Probe"]["Protoss Photon Cannon"] += 1
        got = "\n".join(recipe.differences(self.maps[ICE], d))
        self.assertIn("만드는 적", got)
        self.assertIn("Protoss Photon Cannon 의 값과 짓는 시간", got)
        d = load(RIVERS)
        d["upgrades"]["cost"] += 1
        self.assertIn("값과 시간", "\n".join(recipe.differences(self.maps[RIVERS], d)))
        d = load(STATION)
        d["stats"]["Infested Kerrigan (Infested Terran)"]["damage"] += 1
        self.assertIn("피해", "\n".join(recipe.differences(self.maps[STATION], d)))

    def test_maps_differ(self):
        for a, b in ((ICE, SHORE), (STATION, RIVERS), (ICE, STATION)):
            got = subprocess.run([sys.executable, os.path.join(SCRIPTS, "compare_maps.py"), self.maps[a], self.maps[b]], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
            for what, top in (("글", .06), ("유닛 배치", .05), ("로케이션 상자", .1)):
                m = re.search(rf"{what}[^\n]*맵 (\d+)개 중 똑같은 것 (\d+)개", got)
                self.assertLess(int(m[2]) / int(m[1]), top, got)


def crew(d: dict, worker: str, build: dict, yard_y: int) -> None:
    """A 의 프로브를 다른 일꾼으로 바꾼다."""
    next(p for p in d["pool"] if p.get("unit") == "Protoss Probe")["unit"] = worker
    d["pool"][-1].pop("say", None)
    d["build"] = {worker: build}
    d["text"]["briefing"][4] = f"{fight.facts()[worker]['ko']} 나오면 미네랄로 건물을 짓습니다. 벙커 값은 {{벙커}}원입니다." if "Terran Bunker" in build else "드론이 나오면 미네랄로 건물을 짓습니다."
    d["text"]["unit_names"] = {}
    d["places"].update(yards=[[57 + 4 * i, yard_y] for i in range(7)], yard_columns=1)
    next(b for b in d["map"]["paint"] if b["terrain"] == "High Dirt")["r"] = [18, 8]
    d["map"]["doodads"] = []
    plan.equip(d)


def swap(d: dict, **kw) -> None:
    for old, new in kw.items():
        next(p for p in d["pool"] if p.get("unit") == old.replace("_", " "))["unit"] = new


def scv(d: dict) -> None:
    """SCV 가 벙커와 터렛을 짓고, 발키리·듀크 탱크·워브링어가 나온다. 적은 제라툴, SCV, 간트리서."""
    crew(d, "Terran SCV", {"Terran Bunker": 6, "Terran Missile Turret": 3}, 21)
    swap(d, Protoss_High_Templar="Terran Valkyrie", Protoss_Archon="Edmund Duke (Tank Mode)", Zerg_Ultralisk="Warbringer (Reaver)")
    d["stages"][2].update(foes={"Zeratul (Dark Templar)": 1, "Terran SCV": 3}, tip="제라툴은 숨어 있습니다. \x03터렛\x02을 지으세요")
    d["stages"][15].update(foes={"Gantrithor (Carrier)": 1}, tip="간트리서 {간트리서}대입니다")


def drone(d: dict) -> None:
    """드론이 성큰과 스포어를 짓는다. 콜로니는 안 적어도 들어간다. 적은 디바우러."""
    crew(d, "Zerg Drone", {"Zerg Sunken Colony": 3, "Zerg Spore Colony": 3}, 20)
    d["stages"][3].update(foes={"Zerg Devourer": 1, "Zerg Zergling": 2}, tip="디바우러는 땅을 못 때립니다")


def nest(d: dict) -> None:
    """D 에 저그 공·방업과 저글링 발업을 더한다."""
    d["upgrades"]["ids"] = [13, 5, 34, 33, 10, 11, 3, 12, 4, 27]
    for y in d["places"]["yards"]:
        y[1] = 73
    d["text"]["briefing"][4] = "양쪽 섬에서 프로토스와 저그의 공업과 방업을 {top}단계까지 올립니다."


class Free(unittest.TestCase):
    """유닛은 기본값일 뿐이다. 표에 없는 유닛도 적기만 하면 나오고, 거절은 게임이 막거나 놀이가 안 될 때만 한다."""

    def build(self, path: str, change) -> tuple[dict, str, str, list]:
        d = load(path)
        change(d)
        plan.check(d)
        with tempfile.TemporaryDirectory() as tmp:
            out, text = os.path.join(tmp, "free.scx"), os.path.join(tmp, "t.txt")
            recipe.build(d, out)                  # 저장본의 능력치, 생산, 기술, 만드는 적의 수를 설계와 견주고 다르면 멈춘다
            scmap.Cli(out).run("trigger", "show", out, text, "--install", scmap.find_install())
            with open(text, encoding="utf-8") as f:
                return d, f.read(), recipe.chunks(out), scmap.Cli(out).units()

    def test_scv_and_strangers(self):
        d, text, c, units = self.build(ICE, scv)
        ids = {u: fight.dat()[u]["id"] for u in ("Terran Bunker", "Terran Missile Turret")}
        self.assertEqual({i for i in range(228) if c["PUNI"][i]}, set(ids.values()))
        self.assertIn("벙커 값은 6원", rules.briefing(d))
        for b in ("Terran Barracks", "Terran Engineering Bay"):
            self.assertEqual(sorted(u["owner"] for u in units if u["type_name"] == b), [*range(1, 8)])
        made = lambda who: {a[1] for _, _, does in play.parse(text) for n, a in does if n.startswith("Create Unit") and a[0] == who}
        self.assertLessEqual({"Terran SCV", "Terran Valkyrie", "Edmund Duke (Siege Tank)", "Warbringer (Reaver)"}, made("Current Player"))
        self.assertLessEqual({"Zeratul (Dark Templar)", "Terran SCV", "Gantrithor (Carrier)"}, made("Player 8"))
        self.assertIn('Modify Unit Hangar Count("Current Player", "Warbringer (Reaver)", 5', text.replace("Hanger", "Hangar"))      # 탄도 채워 준다
        t = Table(d, text, [1, 7]).go()
        self.assertEqual(t.w.done, {1: "Victory", 7: "Victory"})

    def test_drone_has_creep(self):
        d, text, c, units = self.build(ICE, drone)
        self.assertEqual(d["build"]["Zerg Drone"], {"Zerg Creep Colony": 2, "Zerg Sunken Colony": 3, "Zerg Spore Colony": 3})
        spot = [u for u in units if u["type_name"] == "Zerg Creep Colony"]
        self.assertEqual([u["owner"] for u in spot], [12])
        self.assertLess(math.dist((spot[0]["x"] / 32, spot[0]["y"] / 32), d["places"]["arenas"][0]["start"]), 11)
        self.assertIn('Remove Unit("Current Player", "Zerg Larva")', text)
        self.assertEqual(Table(d, text, [3]).go().w.done, {3: "Victory"})

    def test_zerg_upgrades(self):
        d, _, c, units = self.build(RIVERS, nest)
        self.assertEqual([(c["PUPx"][732 + u], c["PUPx"][u]) for u in (10, 11, 3, 12, 4, 27)], [(0, 255)] * 5 + [(0, 1)])
        self.assertEqual(sum(u["type_name"] == "Zerg Hive" for u in units), 7)
        self.assertIn("저그 공중 방업(4)", why(lambda d: (nest(d), d["upgrades"]["ids"].remove(4)), RIVERS))      # 저그 것을 하나라도 팔면 모두 판다

    def test_units_the_game_never_makes(self):
        """만들 수 없는 유닛은 해석기에서도 안 나온다. 얹은 트리거가 만들라고 해도 맵을 내보내지 않는다."""
        for path in PATHS:
            d = load(path)
            self.assertFalse(play.never() & {a[1] for _, _, does in play.parse(script(d)) for n, a in does if n.startswith("Create Unit")})
            t = Table(d, script(d), [2]).go(stop=lambda t: t.val("phase") == rules.PREP, start=False)
            for _ in range(3):
                t.w.turn()
            self.assertEqual(t.w.count(2, d["units"]["starter"]), 1, path)
        d = load(RIVERS)
        d["units"]["starter"] = "Aldaris (Templar)"
        t = Table(d, script(d), [2]).go(hours=.01, start=False)
        self.assertEqual(t.w.count(2, "Aldaris (Templar)"), 0)
        extra = recipe.parse_extra()
        extra["triggers"] = ['Trigger("Player 1"){\nConditions:\n\tAlways();\n\nActions:\n\tCreate Unit("Player 1", "Aldaris (Templar)", 1, "home");\n}']
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(plan.Rejected) as got:
            recipe.build(load(), os.path.join(tmp, "x.scx"), extra)
        self.assertIn("Aldaris (Templar): 트리거로 만들어도", str(got.exception))

    def test_nobody_is_stuck(self):
        """땅을 못 때리는 발키리가 저글링 앞에 혼자 남으면 이기지도 지지도 않는다. 그때는 안 센다."""
        d = load()
        swap(d, Terran_Battlecruiser="Terran Valkyrie") if any(p.get("unit") == "Terran Battlecruiser" for p in d["pool"]) else swap(d, Terran_Wraith="Terran Valkyrie")
        text = script(d)
        for stage, kind, end in ((1, "Zerg Zergling", {1: "Defeat"}), (4, "Zerg Mutalisk", {})):       # 뮤탈과는 싸울 수 있으니 아직 안 졌다
            t = Table(d, text, [1])
            t.kill = lambda foes, t=t, stage=stage: Table.kill(t, foes) if t.val("stage") < stage else None
            t.go(stop=lambda t: t.val("stage") == stage and t.val("phase") == rules.FIGHT and any(x[0] == kind for x in t.w.units[8]))
            t.w.units[1] = [["Terran Valkyrie", "start 1"]]
            for _ in range(40):
                t.w.turn()
            self.assertEqual(t.w.done, end, kind)

    def test_what_is_still_refused(self):
        """게임이 막는 것과 놀이가 안 되는 것은 그대로 거절하고 까닭을 말한다."""
        cases = {
            "제자리에서 못 움직입니다": lambda d: swap(d, Protoss_Archon="Terran Siege Tank (Siege Mode)"),
            "일꾼이 짓게 하세요": lambda d: d["stages"][0].update(foes={"Zerg Sunken Colony": 2}),
            "트리거로 만들 수 없습니다": lambda d: swap(d, Protoss_Archon="Arcturus Mengsk (Battlecruiser)"),
            "starter: Aldaris (Templar) 은 쓸 수 없습니다: 트리거로 만들 수 없습니다": lambda d: d["units"].update(starter="Aldaris (Templar)"),
            "모르는 유닛입니다": lambda d: swap(d, Protoss_Archon="Terran Marin"),
            "1단계: Zerg Lingg 은 모르는": lambda d: d["stages"][0].update(foes={"Zerg Lingg": 2}),
            "질 수가 없습니다": lambda d: d["stages"][0].update(foes={"Zerg Overlord": 3}),
            "볼 길이 없어": lambda d: (d["stages"][0].update(foes={"Zeratul (Dark Templar)": 1}), swap(d, Protoss_Probe="Terran SCV"), d.pop("build"), plan.equip(d), d["build"]["Terran SCV"].pop("Terran Missile Turret")),
            "이 일꾼이 못 짓습니다": lambda d: d["build"]["Protoss Probe"].update({"Terran Bunker": 3}),
        }
        for part, change in cases.items():
            with self.subTest(part):
                self.assertIn(part, why(change))
        self.assertEqual(why(lambda d: d["stages"][0].update(foes={"Zeratul (Dark Templar)": 1}, tip="제라툴입니다. \x03포토\x02를 지으세요")), "")      # 포토 캐논이 본다
        self.assertEqual(why(lambda d: d["units"].update(starter="Terran SCV")), "")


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
                s.update(foes={"Zerg Zergling": 1})
        bad, told = self.rate(spoil)
        self.assertIn("벗어납니다: 1명 100%, 4명 100%, 7명 100%", "\n".join(bad))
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
        win = lambda **k: balance.rate(balance.runs({**d, "rules": {**d["rules"], **k}}, t, 3, "wise", 1.1, 48, .5))
        plain = win()
        self.assertGreater(win(lives=3), plain)
        self.assertGreater(win(keep="all"), plain)


if __name__ == "__main__":
    unittest.main()
