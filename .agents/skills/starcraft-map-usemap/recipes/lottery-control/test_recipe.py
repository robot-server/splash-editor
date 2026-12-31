#!/usr/bin/env python3
"""복권 컨트롤 레시피의 자체 검사. 배운 맵 없이 돈다.

    python3 test_recipe.py            # 모두 (3분쯤)
    python3 test_recipe.py Quick      # 값·글·싸움 어림만 (몇 초)
    python3 test_recipe.py Built      # 맵을 만들어 트리거를 돌려 본다
    python3 test_recipe.py Balance    # 난이도와 망친 설계
"""
from __future__ import annotations

import copy
import json
import math
import os
import random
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
FOLDER = os.path.join(HERE, "examples")
PATHS = [os.path.join(FOLDER, n) for n in sorted(os.listdir(FOLDER)) if n.endswith(".json")]
SCRIPTS = os.path.join(HERE, "..", "..", "scripts")


def load(i: int = 0) -> dict:
    return plan.load(PATHS[i])


def why(change, i: int = 0, folder=None) -> str:
    """설계를 고친 뒤 걸리는 까닭."""
    d = load(i)
    change(d)
    try:
        plan.check(d, folder)
    except plan.Rejected as e:
        return str(e)
    return ""


class Quick(unittest.TestCase):
    def test_examples_pass(self):
        for i in range(len(PATHS)):
            self.assertEqual(why(lambda d: None, i, FOLDER), "")

    def test_every_mistake_is_told_at_once(self):
        def spoil(d):
            d["blank"] = 0
            d["bonus"]["trades"] = [[1, 2], [2, 3], [3, 4]]
            d["stages"][0]["foes"] = {"Zerg Lurker": 2}
            d["text"]["intro"] = "보너스을(를) 모으세요"
        got = why(spoil)
        for part in ("더하면", "모아서 바꿀수록", "Zerg Lurker 은 적으로", "조사를 둘 다"):
            self.assertIn(part, got)

    def test_rules_reject(self):
        cases = {
            "모르는 칸": lambda d: d.update(retries=3),
            "선택 항목이 없습니다": lambda d: d.update(options={"eud_speed": {}}),
            "하늘을 때리는 유닛이": lambda d: d.update(pool=[{"unit": u, "weight": 4} for u in (
                "Zerg Zergling", "Terran Firebat", "Terran Vulture", "Protoss Zealot", "Zerg Ultralisk", "Protoss Reaver", "Zerg Lurker")]
                + [{"unit": "Terran Marine", "weight": 1}], blank=3),
            "꽝이": lambda d: d.update(blank=39),
            "임무 창의 글에 색이": lambda d: d["text"].update(goal="적을 다 잡으세요"),
            "tip 에 색이": lambda d: [s.update(tip=s["tip"].translate({c: None for c in range(9)})) for s in d["stages"]],
            "이름이 섞이고": lambda d: d["units"].update(token="Terran Marine"),
            "비콘까지 걸어가": lambda d: d["units"].update(starter="Rhynadon (Badlands Critter)"),
            "바로 앞 단계와": lambda d: d["stages"].insert(1, dict(d["stages"][0], tip="다시")),
            "공중 적만": lambda d: d.update(stages=[s for s in d["stages"] if not all(fight.dat()[u]["flyer"] for u in s["foes"])]),
            "단계는 12~30개": lambda d: d.update(stages=d["stages"][:8]),
            "15% 가 안 됩니다": lambda d: d["upgrades"].update(ids=[9]),
            "파일런에서 멀어": lambda d: d["upgrades"].update(ids=[13, 7, 8, 9]) or d["places"].update(yard_columns=1),
            "보병 방업(0)": lambda d: d["upgrades"]["ids"].remove(0),
            "받는 유닛이 하나도": lambda d: d["upgrades"].update(ids=[7, 8, 9, 13, 14]),
            "공중 공업(9): 레이스": lambda d: d["upgrades"].update(ids=[7, 8, 13]),
            "시간을 숫자로": lambda d: d["text"].update(call="30초 뒤에 시작합니다"),
            "모르는 자리표": lambda d: d["text"].update(won="{score}점"),
            "같은 tip": lambda d: d["stages"][3].update(tip=d["stages"][2]["tip"]),
        }
        for part, change in cases.items():
            with self.subTest(part):
                self.assertIn(part, why(change))

    def test_copy_of_example_is_rejected(self):
        """제목과 컨셉만 바꾼 예시. 뒤집어도 걸린다."""
        def rename(d):
            d["concept"], d["text"]["title"] = "다른 이야기", "다른 제목"
        got = why(rename, folder=FOLDER)
        for part in ("단계이 100%", "복권이 100%", "자리가 100%"):
            self.assertIn(part, got)

        def flip(d):
            rename(d)
            w = d["map"]["size"][0]
            for k in ("start", "foe", "home", "scratch", "go", "odds"):
                d["places"][k][0] = w - d["places"][k][0]
            d["places"]["trades"] = [[w - x, y] for x, y in d["places"]["trades"]]
        self.assertIn("자리가", why(flip, folder=FOLDER))

    def test_text_is_not_in_code(self):
        """글에 모두 표시를 붙이면 표시 없는 한글이 트리거에 남지 않는다."""
        d = load()

        def mark(v):
            return {k: mark(x) for k, x in v.items()} if isinstance(v, dict) else [mark(x) for x in v] if isinstance(v, list) else "@" + v
        d["text"] = mark(d["text"])
        d["text"]["unit_names"] = {u: "@" + f["ko"] for u, f in fight.facts().items()}
        for s in d["stages"]:
            s["tip"] = "@" + s["tip"]
        text = rules.Rules(d, ["A", "B", "C"], {}, 3).text() + rules.briefing(d)
        for line in __import__("re").findall(r'"((?:[^"\\]|\\.)*[가-힣](?:[^"\\]|\\.)*)"', text):
            self.assertTrue(line.startswith("@"), line)

    def test_odds_match_the_triggers(self):
        """트리거가 뽑는 칸의 수가 설계의 weight 와 같고, 빈틈이 없다."""
        for i in range(len(PATHS)):
            d = load(i)
            rows = play.parse(rules.Rules(d, ["A", "B", "C"], {}, 1).text())
            got, last = {}, 0
            for _, conditions, actions in rows:
                span = [(a[2], int(a[3])) for n, a in conditions if n == "Deaths" and a[:2] == ["Current Player", "A"]]
                make = [a for n, a in actions if n.startswith("Create Unit")]
                if len(span) == 2 and make:
                    low, high = dict(span)["At least"], dict(span)["At most"]
                    self.assertEqual(low, last + 1)
                    got[make[0][1]], last = high - low + 1, high
            self.assertEqual(got, {p["unit"]: p["weight"] for p in d["pool"]})
            self.assertEqual(plan.slots(d) - last, d["blank"])

    def test_fight_is_sane(self):
        """뻔한 싸움은 뻔하게 끝나야 한다."""
        lost = lambda mine, foes, hand=.5: fight.fight(mine, foes, 1, hand)[0] > 0
        self.assertFalse(lost(["Zerg Ultralisk"] * 2, ["Terran Marine"] * 3))
        self.assertTrue(lost(["Terran Marine"], ["Zerg Zergling"] * 6))
        self.assertTrue(lost(["Protoss Zealot"] * 6, ["Zerg Mutalisk"]))            # 못 때린다
        self.assertFalse(lost(["Zerg Mutalisk"], ["Protoss Zealot"] * 3))
        self.assertTrue(lost(["Terran Medic"] * 3, ["Terran Siege Tank (Siege Mode)"]))
        ups = [fight.fight(["Terran Marine"] * 5, ["Protoss Zealot"] * 4, s, .5, ups={7: k})[0] for k in (0, 6) for s in range(6)]
        self.assertGreater(sum(ups[:6]), sum(ups[6:]))
        slow, quick = (sum(fight.fight(["Terran Vulture"] * 2, ["Protoss Zealot"] * 4, s, h)[0] for s in range(8)) for h in (0., 1.))
        self.assertGreater(slow, quick)                                             # 손을 쓰면 낫다


class Ground(unittest.TestCase):
    """지형 검사. 지형을 만드는 데 하나에 몇 초 걸린다."""

    def bad(self, change, i=0) -> str:
        d = load(i)
        change(d)
        d["map"]["doodads"] = d["map"].get("doodads", [])[:0]
        return "\n".join(land.problems(d, land.survey(d)))

    def test_cut_road(self):
        got = self.bad(lambda d: d["map"]["paint"].append({"terrain": "High Snow", "shape": "line", "points": [[48, 54], [48, 95]], "width": 9}))
        self.assertIn("걸어올 수 없습니다", got)

    def test_joined_rooms(self):
        def spoil(d):
            m, high = d["map"], ("High Dirt", "High Grass", "High Water")
            m["paint"] = [op for op in m["paint"] if op["terrain"] not in high] + [
                {"terrain": "Snow", "shape": "line", "points": [[20, 36], [20, 68]], "width": 11}]
            m["order"] = [t for t in m["order"] if t not in high]
        self.assertIn("걸어서 이어집니다", self.bad(spoil))

    def test_bad_places(self):
        def spoil(d):
            d["places"]["half"] = [70, 60, 10, 10]
            d["places"]["scratch"] = [22, 26]
            d["places"]["yards"][0] = [20, 60]
        got = self.bad(spoil)
        for part in ("다 덮지 않습니다", "저절로 비콘을 밟습니다", "yards 1번"):
            self.assertIn(part, got)

    def test_first_screen(self):
        self.assertIn("한 화면에 안 들어옵니다", self.bad(lambda d: d["places"].update(scratch=[26, 81]), 1))

    def test_outside_covers_everything(self):
        for i in range(len(PATHS)):
            d = load(i)
            ground = land.survey(d)
            boxes = land.outside(d, ground)
            for part in land.zones(d, ground):                      # 놀이하는 땅은 하나도 안 덮는다
                self.assertFalse([c for c in ground.cells[part] if any(b[0] <= c[0] / 4 < b[2] and b[1] <= c[1] / 4 < b[3] for b in boxes)])
            covered = sum((r - l) * (b - t) for l, t, r, b in boxes)
            self.assertGreater(covered, .3 * ground.w * ground.h)
            for a in boxes:
                self.assertFalse([b for b in boxes if a is not b and a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]])


class Built(unittest.TestCase):
    """맵을 만들어 저장된 트리거를 돌려 본다."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.maps, cls.texts = [], []
        extra = recipe.parse_extra([os.path.join(FOLDER, "extras", "gift.txt")])
        for i in range(len(PATHS)):
            d = load(i)
            out = os.path.join(cls.tmp.name, f"m{i}.scx")
            recipe.build(d, out, extra if i else None)
            cls.maps.append(out)
            cls.texts.append(scmap.Cli(out).trigger_text())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def game(self, i=0, people=1, seats=None, leave=(), lose_at=None, start=True, keep=0, hours=.6, wipe=("ticket", "token")):
        """한 판. seats 는 사람이 앉은 자리(없으면 1번부터 차례로), leave 는 (사람, 나가는 단계), lose_at 은 다 잃는 단계, keep 은 남겨 두는 복권."""
        d = load(i)
        w, u, trace = play.World(self.texts[i], seats or range(1, people + 1), 3, plan.buildings(d)), d["units"], []
        kinds, rng = {x for s in d["stages"] for x in s["foes"]}, random.Random(5)
        while w.now < hours * 3600 and len(w.done) < len(w.humans):
            w.turn()
            phase, stage = w.var(8, rules.SHARED["phase"]), w.var(8, rules.SHARED["stage"])
            foes = [x for x in w.units[8] if x[0] in kinds]
            if phase == rules.RISE:
                trace.append((stage, len(w.humans), tuple(sorted((k, sum(x[0] == k for x in foes)) for k in {x[0] for x in foes}))))
            for p, at in leave:
                if stage == at and p in w.humans:
                    w.leave(p)
            for p in w.humans:
                mine = w.units[p]
                home = [x for x in mine if x[0] == u["ticket"] and x[1] == "home"]
                if phase == rules.PREP and len(home) > keep and sum(x[1] == "start" for x in mine) < 3:
                    home[0][1] = "scratch"
                tokens, (cost, _) = [x for x in mine if x[0] == u["token"]], d["bonus"]["trades"][-1]
                if len(tokens) >= cost:
                    for x in tokens[:cost]:
                        x[1] = f"trade {len(d['bonus']['trades'])}"
                for x in mine:
                    if x[0] == u["starter"] and start and w.timer < d["prep"] - 20:
                        x[1] = "go"
            if phase == rules.FIGHT and foes:
                if stage == lose_at:
                    gone = {u[k] for k in wipe}
                    for p in w.humans:
                        w.units[p] = [x for x in w.units[p] if x[0] == "Map Revealer" or x[1] != "start" and x[0] not in gone]
                else:
                    w.units[8].remove(foes[0])
                    w.kills[rng.choice(w.humans)] += 1
        return d, w, trace

    def test_common_checks(self):
        for path in self.maps:
            for name in ("check_map.py", "check_buttons.py"):
                got = subprocess.run([sys.executable, os.path.join(SCRIPTS, name), path], capture_output=True, text=True, stdin=subprocess.DEVNULL)
                self.assertEqual(got.returncode, 0, got.stdout + got.stderr)

    def test_first_minute(self):
        """시작하면 곧 복권을 받고, 비콘에 올리면 유닛이나 꽝이 나온다."""
        for i, text in enumerate(self.texts):
            d = load(i)
            w = play.World(text, [1], 3, plan.buildings(d))
            while w.now < 10:
                w.turn()
            mine = w.match(1, d["units"]["ticket"], "home")
            self.assertEqual(len(mine), balance.handout(d, "start", 1))
            for x in mine:
                x[1] = "scratch"
            for _ in range(20):
                w.turn()
            self.assertTrue({x[0] for x in w.units[1]} & {p["unit"] for p in d["pool"]})

    def test_values_live_where_the_game_keeps_them(self):
        """P9~P12 의 죽음 수는 게임에서 바뀌지 않는다. 저장본에도 없어야 하고, 얹는 트리거에 있으면 거절한다."""
        for text in self.texts:
            self.assertEqual(recipe.dead_cells(text), [])
        extra = recipe.parse_extra()
        extra["triggers"] = ['Trigger("Player 8"){\nConditions:\n\tAlways();\n\nActions:\n\tSet Deaths("Player 10", "Zerg Egg", Add, 1);\n}']
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(plan.Rejected) as got:
            recipe.build(load(0), os.path.join(tmp, "x.scx"), extra)
        self.assertIn("Player 10", str(got.exception))

    def test_foes_share_our_sight(self):
        """적(P8)이 사람 모두의 시야를 받아야 숨은 유닛을 쏜다."""
        for i, text in enumerate(self.texts):
            got = {a[0] for who, _, does in play.parse(text) if who == [8] for n, a in does if n == "Run AI Script"}
            self.assertEqual(len(got), load(i)["players"], got)

    def test_alone_to_the_end(self):
        for i in range(len(PATHS)):
            d, w, trace = self.game(i)
            self.assertEqual(w.done, {1: "Victory"})
            self.assertEqual(w.count(1, "Map Revealer"), 1)         # 시야가 끝까지 남는다
            self.assertEqual([t[0] for t in trace], list(range(1, len(d["stages"]) + 1)))
            self.assertEqual([dict(t[2]) for t in trace], [s["foes"] for s in d["stages"]])
            kills = sum(sum(s["foes"].values()) for s in d["stages"])
            self.assertEqual(w.ore[1], d["pay"]["start"] + kills // d["pay"]["kills"] * d["pay"]["ore"])

    def test_foes_match_the_board(self):
        """임무 창에 적힌 적과 실제로 나온 적이 사람 수마다 같다."""
        for people in (2, 4):
            d, w, trace = self.game(1, people)
            self.assertEqual(set(w.done.values()), {"Victory"})
            for stage, n, foes in trace:
                line = plan.listing(d, dict(foes))
                told = [t for _, p, t in w.says if p == 1 and f"{stage}번째 길목" in t]
                self.assertTrue(told and all(part in told[0].split("그다음")[0] for part in line.split(", ")), (line, told))

    def test_leaving(self):
        """방장이 나가도 다음 사람이 시작하고, 다음 단계부터 적이 줄어든다."""
        d, w, trace = self.game(0, 3, leave=((1, 3), (2, 5)))
        self.assertEqual(w.done, {3: "Victory"})
        self.assertEqual(dict(trace[8][2]), d["stages"][8]["foes"])

    def test_empty_seats(self):
        """1번이 비어도, 띄엄띄엄 앉아도, 그러다 앞사람이 나가도 끝까지 간다. 적의 수는 앉은 자리가 아니라 사람 수를 따른다."""
        for i, seats, leave, last in ((0, [3], (), [3]), (1, [4], (), [4]), (0, [2, 5, 6], (), [2, 5, 6]), (0, [2, 5, 6], ((2, 3), (6, 7)), [5]),
                                      (1, [2, 4], ((4, 1),), [2])):
            d, w, trace = self.game(i, seats=seats, leave=leave)
            self.assertEqual(w.done, {p: "Victory" for p in last}, (i, seats, leave))
            self.assertEqual([t[0] for t in trace], list(range(1, len(d["stages"]) + 1)))
            for stage, n, foes in trace:
                if not any(at == stage for _, at in leave):
                    self.assertEqual(dict(foes), balance.crowd(d, d["stages"][stage - 1], n), (stage, n))
        _, w, _ = self.game(0, seats=[2, 6], lose_at=3)
        self.assertEqual(w.done, {2: "Defeat", 6: "Defeat"})

    def test_first_look(self):
        """안 가 본 곳은 검다. 시작할 때 복권, 비콘, 싸움터가 밝고, 복권과 긁는 비콘이 한 화면에 있고, 어디로 갈지 글로 나온다."""
        see = fight.dat()["Map Revealer"]["sight"]
        for i, path in enumerate(self.maps):
            d, cli = load(i), scmap.Cli(path)
            ground, names = land.Land(*land.measure(d, cli)), plan.boxes(d)
            spots = {(x // 4 + .5, y // 4 + .5) for z in land.zones(d, ground) for x, y in ground.cells[z]}
            spots |= {(x, y) for k, b in names.items() if k != "half" for x in (b[0], b[2]) for y in (b[1], b[3])}
            for p in range(1, d["players"] + 1):
                eyes = [(u["x"] / 32, u["y"] / 32) for u in cli.units() if u["type_name"] == "Map Revealer" and u["owner"] == p]
                self.assertEqual([s for s in spots if all(math.dist(s, e) > see for e in eyes)], [])
            x, y = plan.look(d)
            for k in ("home", "scratch"):
                at = d["places"][k]
                self.assertTrue(abs(at[0] - x) <= 8.5 and abs(at[1] - y) <= 4.5, k)
            w = play.World(self.texts[i], [2], 3)
            while w.now < 10:
                w.turn()
            self.assertIn(rules.esc(d["text"]["first"]).split("\\x")[1][2:], " ".join(t for _, _, t in w.says))

    def test_nobody_starts(self):
        """아무도 시작하지 않아도 시계가 다 되면 싸움이 난다."""
        _, w, trace = self.game(1, 1, start=False)
        self.assertEqual(w.done, {1: "Victory"})

    def test_losing(self):
        _, w, _ = self.game(0, 2, lose_at=4)
        self.assertEqual(w.done, {1: "Defeat", 2: "Defeat"})
        _, w, _ = self.game(0, 2, lose_at=4, wipe=(), keep=3, hours=.2)
        self.assertEqual(w.done, {})                                # 복권이 남아 있으면 지지 않는다

    def test_units_leave_and_tickets_stay(self):
        """단계가 바뀌면 싸우던 유닛은 사라지고 복권은 남는다."""
        d, w, _ = self.game(0, 1, keep=5, hours=.05)
        fighters = {p["unit"] for p in d["pool"]}
        self.assertGreaterEqual(w.count(1, d["units"]["ticket"]), 5)
        self.assertLessEqual(sum(x[0] in fighters for x in w.units[1]), 3)

    def test_wrong_value_is_caught(self):
        """저장본의 값이 하나라도 다르면 잡아낸다."""
        d = load(0)
        d["stages"][2]["foes"] = {"Protoss Zealot": 9}
        d["upgrades"]["cost"] += 1
        got = "\n".join(recipe.differences(self.maps[0], d))
        self.assertIn("만드는 적", got)
        self.assertIn("값과 시간", got)

    def test_two_maps_differ(self):
        got = subprocess.run([sys.executable, os.path.join(SCRIPTS, "compare_maps.py"), *self.maps], capture_output=True, text=True,
                             stdin=subprocess.DEVNULL).stdout
        for what, top in (("글", .05), ("유닛 배치", .05), ("로케이션 상자", .1)):
            m = __import__("re").search(rf"{what}[^\n]*맵 (\d+)개 중 똑같은 것 (\d+)개", got)
            self.assertLess(int(m[2]) / int(m[1]), top, got)


class Balance(unittest.TestCase):
    """난이도. 오래 걸려 판 수를 줄여 본다."""

    def problems(self, change=lambda d: None, i=0, games=20) -> str:
        d = load(i)
        change(d)
        d["_field"] = land.field(d, land.survey(load(i)))
        return "\n".join(balance.problems(balance.survey(d, games), d))

    def test_too_easy(self):
        def spoil(d):
            d["players"] = 1
            for s in d["stages"]:
                s["foes"] = {u: 1 for u in list(s["foes"])[:1]}
        got = self.problems(spoil)
        self.assertIn("93% 까지", got)

    def test_impossible(self):
        def spoil(d):
            d["players"] = 1
            for s in d["stages"][4:]:
                s["foes"] = {u: n * 3 for u, n in s["foes"].items()}
        self.assertIn("45% 넘게", self.problems(spoil))

    def test_flat(self):
        """처음부터 끝까지 똑같이 쉬운 설계는 아낄 까닭이 없다."""
        def spoil(d):
            d["players"], d["tickets"]["each"] = 1, [9]
            kinds = ({"Zerg Zergling": 4}, {"Terran Marine": 4}, {"Protoss Zealot": 2})
            for i, s in enumerate(d["stages"]):
                s["foes"] = dict(kinds[i % 3])
        got = self.problems(spoil)
        self.assertIn("아낄 까닭이 없습니다", got)
        self.assertIn("어려워지지 않습니다", got)


if __name__ == "__main__":
    unittest.main()
