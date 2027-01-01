"""미로 디펜스 레시피 검사: python3 test_recipe.py [Flow|Shape|Choices|Roles|Land|Built]

트리거를 글에서 읽어 한 바퀴씩 실제로 돌려 본다. SPLASH_CLI 와 SC_INSTALL 이 필요하다.
Land 는 설계의 땅을 그려 거절되어야 할 설계를 넣어 보고, Built 는 맵을 끝까지 만들어 본다.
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

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import recipe     # noqa: E402
import balance    # noqa: E402
import rules      # noqa: E402
import form       # noqa: E402

MARK = "◆"
HANGUL = re.compile("[가-힣]")
STATS = recipe.unit_table() if os.environ.get("SC_INSTALL") else None
FOLDER = os.path.join(recipe.HERE, "examples")
NAMES = sorted(n for n in os.listdir(FOLDER) if os.path.exists(os.path.join(FOLDER, n, "design.json")))
BASE = "river-temple"         # 망가뜨려 보는 시험의 바탕. 예시가 늘어도 시험의 뜻이 바뀌지 않게 이름으로 정한다


def source(name=BASE):
    """설계를 읽는다. 글과 지형 파일은 따로 있어도 여기서 하나로 묶는다."""
    d = recipe.load(os.path.join(FOLDER, name, "design.json"))
    if isinstance(d["text"], str):
        d["text"] = recipe.load(os.path.join(FOLDER, name, d["text"]))
    d["map"]["draw"] = os.path.join(FOLDER, name, d["map"]["draw"])
    return d


def fast(d, seconds=10):
    """단계를 솎고 빨리 넘기게 한다. 흐름만 볼 때 쓴다. 이기는 데 필요한 보스 단계는 남긴다."""
    keep = d.steps[::4]
    if d.goal["type"] == "hunt":
        keep = [s for s in keep if all(x["foe"] != d.goal["foe"] for x in s.streams)] + [next(s for s in reversed(d.steps) if any(x["foe"] == d.goal["foe"] for x in s.streams))]
    d.steps = [recipe.Step(round(seconds / recipe.real(1)), [{**x, "gap": 1.0, "after": min(x["after"], 2)} for x in s.streams]) for s in keep]
    return d


def short(name=BASE, seconds=10, **more):
    return fast(recipe.Design(STATS, source(name), **more), seconds)


def roled(change=lambda r: None, name="snow-canyon"):
    """선택 항목 eud_roles 를 켠 설계. change 는 그 칸을 고친다."""
    s = source(name)
    s["options"] = recipe.load(os.path.join(FOLDER, "options", "roles-snow.json"))["options"]
    change(s["options"]["eud_roles"])
    return s


def waved(rows, leak=1, again=False, goal=None, share="함께", lives=500, per_head=False, step_coins=0, bomb=False):
    """등장 방식을 볼 때 쓰는 작은 설계. 적 a 와 b, 입구 둘, 단계는 rows 그대로다."""
    s = source("orbital-dock")
    s["stages"] = [{"id": "a", "foe": "저글링", "hp": 100, "armor": 0, "news": "가"}, {"id": "b", "foe": "히드라", "hp": 100, "armor": 0, "leak": leak, "again": again, "news": "나"}]
    met = {x["foe"] for r in rows if "foe" in r for x in [r, *r.get("with", [])]}
    s["stages"] = [x for x in s["stages"] if x["id"] in met]
    s["waves"], s["goal"] = [dict(r) for r in rows], goal or {"type": "clear"}
    s["economy"].update(lives=lives, share=share, step_coins=step_coins, ready_clock=40)
    if per_head:
        s["economy"]["lives_per_player"] = True
    s["bend"] = dict.fromkeys(("stages", "length", "pace"), "등장 방식만 보는 시험")
    if bomb:
        s["hall"]["pads"] = [p for p in s["hall"]["pads"] if p["gives"] != "bomb"] + [{"at": [77, 85], "gives": "bomb", "coins": 1}]
    s["text"]["names"].pop("foes")
    for key in ("briefing", "objectives", "last", "victory"):
        s["text"][key] = ["막으세요"] * 3 if key == "briefing" else "{노랑}막으면 {초록}이기고 {빨강}집니다"
    d = recipe.Design(STATS, s, strict=False)
    wrong = [w for part in d.problems.values() for w in part if "분입니다" not in w]          # 시험에 쓰는 판은 짧다
    if wrong:
        raise recipe.RecipeError(" ".join(wrong))
    return d


def split(text):
    """쉼표로 나누되 따옴표 안은 그대로 둔다."""
    return [a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,"]+', text) if a.strip()]


def parse(text):
    out = []
    for block in re.findall(r"Trigger\((.*?)\)\{\s*Conditions:\n(.*?)\nActions:\n(.*?)\}\n", text + "\n", re.S):
        rows = [[(m[1], split(m[2])) for m in re.finditer(r"^\t(?:;)?([A-Za-z ]+)\((.*)\);$", part, re.M)] for part in block[1:]]
        out.append(([int(n) for n in re.findall(r'"Player (\d)"', block[0])], *rows))
    return out


class Game:
    """트리거 해석기. 적은 받은 명령대로 똑바로 걷고, kill 타일을 넘게 걸으면 죽는다."""
    SILENT = {"Center View", "Set Alliance Status", "Run AI Script", "Set Mission Objectives", "Leader Board Points",
              "Leaderboard Computer Players", "Preserve Trigger", "Wait", "Comment", "Play WAV"}

    def __init__(self, d, seats=(1,), kill=None, leave=None, seed=1):
        self.d, self.seats, self.kill, self.leave = d, set(seats), kill, leave or {}
        self.triggers = [t for t in parse(d.triggers()) if any(name != "Wait" for name, _a in t[2])]
        self.done, self.deaths, self.score, self.switch = set(), {}, {}, {}
        self.ore, self.gas = dict.fromkeys(range(1, 9), 0), dict.fromkeys(range(1, 9), 0)
        self.texts, self.result = {p: [] for p in range(1, 9)}, {}
        self.places, self.time, self.clock, self.rng = d.locations(), 0.0, 0.0, random.Random(seed)
        self.last = 1e9                 # 마지막 단계에 들어선 때
        self.units, self.born, self.killed, self.escaped, self.energy, self.memory = [], [], 0, 0, 0, []
        for number, x, y, owner, _still in d.units():
            if owner <= 4 and owner in self.seats and number in (d.coin["id"], d.starter["id"]):
                self.units.append({"owner": owner, "kind": d.name(number), "x": x, "y": y, "to": None, "far": 0})
        self.speed = {d.name(f["id"]): f["speed"] * recipe.FRAMES * recipe.CYCLE for f in d.foes.values()}
        self.order = {q: [i for i, t in enumerate(self.triggers) if q in t[0]] for q in range(1, 9)}

    @staticmethod
    def test(value, how, number):
        return {"At least": value >= number, "At most": value <= number, "Exactly": value == number}[how]

    @staticmethod
    def change(table, key, how, number):
        now = table.get(key, 0)
        table[key] = max(0, {"Set To": number, "Add": now + number, "Subtract": now - number}[how])

    def here(self, player):
        """값을 적을 수 있는 칸인가. 게임은 P9~P12, 아무도 안 들어온 자리, 나가거나 진 사람의 자리에 하는 Set Deaths 와 Create Unit 을 무시한다."""
        return 5 <= player <= 8 or player in self.seats and player not in self.result

    def who(self, word, me):
        return me if word == "Current Player" else int(word.split()[-1])

    def match(self, owner, kind, place=None):
        x0, y0, x1, y1 = self.places[place] if place and place != "Anywhere" else (0, 0, 1e9, 1e9)
        return [u for u in self.units if u["owner"] == owner and kind in ("Men", u["kind"]) and x0 <= u["x"] <= x1 and y0 <= u["y"] <= y1]

    def middle(self, place):
        x0, y0, x1, y1 = self.places[place]
        return (x0 + x1) / 2, (y0 + y1) / 2

    def holds(self, me, name, a):
        if name == "Always":
            return True
        if name in ("Elapsed Time", "Countdown Timer"):
            return self.test(self.time if name[0] == "E" else self.clock, a[0], int(a[1]))
        if name == "Accumulate":
            return self.test((self.ore if a[3] == "ore" else self.gas)[self.who(a[0], me)], a[1], int(a[2]))
        if name == "Deaths":
            return self.test(self.deaths.get((self.who(a[0], me), a[1]), 0), a[2], int(a[3]))
        if name == "Command":
            return self.test(len(self.match(self.who(a[0], me), a[1])), a[2], int(a[3]))
        if name == "Bring":
            return self.test(len(self.match(self.who(a[0], me), a[1], a[2])), a[3], int(a[4]))
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        raise AssertionError(f"모르는 조건: {name}")

    def act(self, me, name, a):
        if name in self.SILENT:
            return
        if name == "Display Text Message":
            self.texts[me].append(a[-1])
        elif name in ("Victory", "Defeat"):
            self.result.setdefault(me, name)
        elif name == "Set Deaths":
            if a[1] == rules.STEP and a[3] == str(len(self.d.steps)):
                self.last = self.time
            if self.here(self.who(a[0], me)):
                self.change(self.deaths, (self.who(a[0], me), a[1]), a[2], int(a[3]))
        elif name == "Set Resources":
            self.change(self.ore if a[3] == "ore" else self.gas, self.who(a[0], me), a[1], int(a[2]))
        elif name == "Set Score":
            self.change(self.score, self.who(a[0], me), a[1], int(a[2]))
        elif name == "Set Countdown Timer":
            self.clock = int(a[1])
        elif name == "Set Switch":
            self.switch[a[0]] = self.rng.random() < .5
        elif name == "Set Memory Masked":
            self.memory.append((int(a[0]), int(a[2]), int(a[3])))
        elif name == "Modify Unit Energy":
            self.energy += 1
        elif name in ("Create Unit", "Create Unit with Properties"):
            x, y = self.middle(a[3])
            for _ in range(int(a[2]) if self.here(self.who(a[0], me)) else 0):
                self.units.append({"owner": self.who(a[0], me), "kind": a[1], "x": x, "y": y, "to": None, "far": 0})
                self.born.append((round(self.time, 1), self.who(a[0], me), a[1]))
        elif name == "Order":
            for u in self.match(self.who(a[0], me), a[1], a[2]):
                u["to"] = self.middle(a[3])
        elif name == "Move Unit":
            for u in self.match(self.who(a[0], me), a[1], a[3])[:int(a[2])]:
                u["x"], u["y"] = self.middle(a[4])
                self.escaped += 1
        elif name in ("Kill Unit", "Remove Unit"):
            for u in self.match(self.who(a[0], me), a[1]):
                self.units.remove(u)
                if name[0] == "K":
                    self.change(self.deaths, (u["owner"], u["kind"]), "Add", 1)
        elif name == "Remove Unit At Location":
            for u in self.match(self.who(a[0], me), a[1], a[3])[:int(a[2])]:
                self.units.remove(u)
                self.escaped += u["owner"] > 4
        else:
            raise AssertionError(f"모르는 동작: {name}")

    def step(self):
        for me in range(1, 9):
            if me < 5 and (me not in self.seats or me in self.result):
                continue
            for i in self.order[me]:
                _who, conditions, actions = self.triggers[i]
                if (me, i) not in self.done and all(self.holds(me, *c) for c in conditions):
                    for name, a in actions:
                        self.act(me, name, a)
                    if ("Preserve Trigger", []) not in actions:
                        self.done.add((me, i))
        self.time += recipe.CYCLE
        self.clock = max(0, self.clock - recipe.CYCLE / recipe.scmap.GAME_TIME_UNIT)
        for u in [u for u in self.units if u["to"]]:
            dx, dy = u["to"][0] - u["x"], u["to"][1] - u["y"]
            d, go = math.hypot(dx, dy), self.speed.get(u["kind"], 10)
            if d:
                u["x"] += dx * min(1, go / d)
                u["y"] += dy * min(1, go / d)
            u["far"] += min(d, go) / 32
            if self.kill and u["far"] >= self.kill:
                self.units.remove(u)
                self.killed += 1
                self.change(self.deaths, (u["owner"], u["kind"]), "Add", 1)
        for p, at in self.leave.items():
            if self.time >= at:
                self.seats.discard(p)

    def run(self, seconds=2000, until=None):
        while self.time < seconds and not (until and until(self)):
            self.step()
            if self.seats and self.seats <= set(self.result):
                break
        return self

    def var(self, player, name):
        return self.deaths.get((player, name), 0)

    def lives(self, p):
        """이 사람이 쓰는 라이프. 함께 쓰면 모두 같은 칸이다."""
        return self.var(int(self.d.bank(p)[-1]), rules.LIVES)

    def carry(self, me, place, n, kind=None):
        """코인을 n 개 발판에 올린다."""
        x, y = self.middle(place)
        for u in self.match(me, kind or self.d.name(self.d.coin["id"]))[:n]:
            u["x"], u["y"] = x, y

    def coins(self, me):
        return len(self.match(me, self.d.name(self.d.coin["id"])))


@unittest.skipUnless(STATS, "SC_INSTALL 이 필요하다")
class Flow(unittest.TestCase):
    def test_every_party_wins(self):
        for name in NAMES:
            d = short(name)
            top = len(d.lanes)
            for seats in {(1,), (top,), tuple(range(1, top + 1)), (1, top)}:
                g = Game(d, seats, kill=12).run()
                self.assertEqual(g.result, dict.fromkeys(seats, "Victory"), (name, seats))
                self.assertEqual({who - 4 for _t, who, _k in g.born if who > 4}, set(seats))
                self.assertEqual({g.lives(p) for p in seats}, {d.eco["lives"]}, "몇 명이 하든 라이프는 같다")

    def test_income(self):
        """하나 잡으면 가스 1, 가스가 차면 코인 1. 셈이 하나도 어긋나지 않는다."""
        for name in NAMES:
            d = short(name)
            d.eco["kills_per_coin"] = 7
            g = Game(d, (1,), kill=12).run()
            made = sum(who == 1 and kind == d.name(d.coin["id"]) for _t, who, kind in g.born)
            self.assertGreater(g.killed, 30)
            self.assertEqual((made - d.eco["start_coins"] - d.eco.get("step_coins", 0) * (len(d.steps) - 1)) * 7 + g.gas[1]
                             + sum(g.var(5, d.name(f["id"])) for f in d.foes.values()), g.killed)          # 끝나는 순간에 잡은 것은 아직 안 센 채로 남는다

    def test_idle_loses(self):
        d = short(seconds=25)
        g = Game(d, (1, 2)).run()
        self.assertEqual(g.result, {1: "Defeat", 2: "Defeat"})
        self.assertRegex(g.texts[1][-1], r"\d+단계")
        self.assertIn(d.line(d.text["leak"]), g.texts[1])

    def test_leak_costs(self):
        """놓친 수만큼만 라이프가 준다. 하나만 남아도 이긴다."""
        d = short()
        lost = Game(short(seconds=10), (1,))
        lost.d.eco["lives"] = 10
        n = Game(self.with_lives(d, 9999), (1,)).run().escaped
        for lives, end in ((n + 1, "Victory"), (n, "Defeat")):
            self.assertEqual(Game(self.with_lives(d, lives), (1,)).run().result, {1: end})

    @staticmethod
    def with_lives(d, n):
        d.eco["lives"] = n
        return d

    def test_waves(self):
        """섞어서, 몰려서, 정한 수만, 고른 입구로, 늦게 나온다. 쉬는 단계에는 아무도 안 나온다."""
        d = waved([{"foe": "a", "hp": 50, "clock": 30, "gap": 2, "pack": 3, "door": "all", "with": [{"foe": "b", "gap": 1, "count": 4, "door": 2, "after": 5}]},
                   {"clock": 20}, {"foe": "b", "clock": 30, "gap": 1.5, "door": [2]}])
        g = Game(d, (1,), kill=12).run()
        self.assertEqual(g.result, {1: "Victory"})
        a, b = (d.name(d.foes[k]["id"]) for k in "ab")
        begin = min(t for t, who, _k in g.born if who == 5)
        rows = [(t - begin, k) for t, who, k in g.born if who == 5]
        first = [t for t, k in rows if t < 20]
        self.assertEqual(sum(k == b for t, k in rows if t < 20.1), 4)
        self.assertGreater(min(t for t, k in rows if k == b), 4.5)
        self.assertEqual({sum(k == a and x == t for x, k in rows) for t in {t for t, k in rows if k == a}}, {6})
        self.assertAlmostEqual(sum(k == a for _t, k in rows), 6 * len({t for t, k in rows if k == a}))
        self.assertTrue(first)
        self.assertFalse([t for t, _k in rows if recipe.real(30) + 1 < t < recipe.real(50) - 1])
        self.assertEqual(sum(d.line(d.text["rest"], step=2) in x for x in g.texts[1]), 1)
        # 입구: 둘째 줄기는 2번 입구에서만 나온다
        doors = [a[3] for t in parse(d.triggers()) for name, a in t[2] if name == "Create Unit with Properties" and a[0] == "Player 5" and a[1] == b]
        self.assertEqual(set(doors), {"1 spawn 2"})

    def test_leak_size(self):
        """적마다 깎이는 라이프가 다르고, again 인 적은 출구에 닿아도 다시 온다."""
        d = waved([{"foe": "b", "clock": 60, "gap": 5, "count": 1}], leak=7)
        g = Game(d, (1,)).run(until=lambda g: g.escaped)
        g.run(g.time + 1)
        self.assertEqual((d.eco["lives"] - g.lives(1), len(g.match(5, "Men"))), (7, 0))
        d = waved([{"foe": "b", "clock": 60, "gap": 5, "count": 1}], leak=7, again=True)
        g = Game(d, (1,)).run(until=lambda g: g.escaped)
        g.run(g.time + 1)
        self.assertEqual((d.eco["lives"] - g.lives(1), len(g.match(5, "Men"))), (7, 1))
        self.assertEqual(Game(d, (1, 2)).run().result, {1: "Defeat", 2: "Defeat"})

    def test_goals(self):
        """시간 버티기는 남은 적이 있어도 이긴다. 보스 잡기는 단계가 남아도 이기고, 안 잡으면 끝나지 않는다. 빈자리의 보스는 기다리지 않는다."""
        rows = [{"foe": "a", "clock": 30, "gap": 3}, {"foe": "b", "clock": 30, "gap": 5, "count": 1}, {"foe": "a", "clock": 60, "gap": 3}]
        d = waved(rows, goal={"type": "timer"})
        g = Game(d, (1,), kill=1e9).run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertGreater(len(g.match(5, "Men")), 0)
        d = waved(rows, goal={"type": "hunt", "foe": "b"}, again=True, leak=1)
        for seats in ((1,), (2,), (1, 2)):
            g = Game(d, seats, kill=20).run()
            self.assertEqual(g.result, dict.fromkeys(seats, "Victory"))
            self.assertLess(g.var(8, rules.STEP), 3)
        d.eco["lives"] = 99999
        self.assertEqual(Game(d, (1,)).run(700).result, {})
        # 한 사람만 잡고 다른 사람은 못 잡으면 아직 못 이긴다
        g = Game(d, (1, 2)).run(until=lambda g: g.var(8, rules.STEP) == 2)
        g.run(g.time + 3)
        g.units = [u for u in g.units if not (u["owner"] == 5 and u["kind"] == d.name(d.foes["b"]["id"]))]
        g.run(g.time + 5)
        self.assertEqual((g.result, g.var(5, rules.CLEAR), g.var(6, rules.CLEAR)), ({}, 1, 0))
        for change, word in ((dict(goal={"type": "hunt", "foe": "b"}), "again: true"), (dict(goal={"type": "hunt", "foe": "z"}, again=True), "goal.foe"),
                             (dict(goal={"type": "hunt", "foe": "a"}, again=True), "again: true")):
            with self.assertRaises(recipe.RecipeError) as e:
                waved(rows, **change)
            self.assertIn(word, str(e.exception))

    def test_own_lives(self):
        """따로 쓰면 다 떨어진 사람만 지고 남은 사람은 이긴다. 함께 쓰면 같이 진다. 몇 명이 하든 라이프는 같고, 보정은 켰을 때만 는다."""
        rows = [{"foe": "a", "clock": 60, "gap": 1}, {"foe": "a", "clock": 60, "gap": 1}]
        for share, end in (("따로", {1: "Defeat", 2: "Victory"}), ("함께", {1: "Defeat", 2: "Defeat"})):
            d = waved(rows, share=share, lives=15)
            g = Game(d, (1, 2))
            while not (g.result.get(1) and g.result.get(2)) and g.time < 900:
                g.step()
                for u in [u for u in g.units if u["owner"] == 6]:          # 둘째 사람은 다 막는다
                    g.units.remove(u)
            self.assertEqual(g.result, end, share)
        for seats in ((1,), (1, 2)):
            for scaled in (False, True):
                d = waved(rows, share="함께", lives=15, per_head=scaled)
                self.assertEqual(Game(d, seats).run(8).lives(1), 15 * (len(seats) if scaled else 1))

    def test_income_by_step(self):
        d = waved([{"foe": "a", "clock": 20, "gap": 5}] * 3, step_coins=2)
        g = Game(d, (1,)).run(until=lambda g: g.var(8, rules.STEP) == 3)
        g.step()
        self.assertEqual(g.coins(1), d.eco["start_coins"] + 4)

    def test_bomb(self):
        """폭탄은 내 레인의 적만 없애고 큰 적은 남긴다. 잡은 수로 치지 않는다."""
        d = waved([{"foe": "a", "clock": 60, "gap": 1, "with": [{"foe": "b", "gap": 5, "count": 1}]}], leak=5, bomb=True)
        g = Game(d, (1, 2)).run(until=lambda g: len(g.match(5, "Men")) > 6)
        other, gas = len(g.match(6, "Men")), g.gas[1]
        g.carry(1, f"pad{len(d.pads)}", 1)
        g.step()
        g.step()
        self.assertEqual({u["kind"] for u in g.match(5, "Men")} - {d.name(d.foes["a"]["id"])}, {d.name(d.foes["b"]["id"])})
        self.assertLessEqual(len(g.match(5, "Men")), 2)
        self.assertGreaterEqual(len(g.match(6, "Men")), other)
        self.assertEqual(g.gas[1], gas)

    def test_player_leaves(self):
        """도중에 나간 자리의 적은 사라지고 남은 사람은 끝까지 간다."""
        d = short()
        at = recipe.real(d.eco["ready_clock"]) + 15
        g = Game(d, (1, 2), kill=12, leave={2: at}).run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertFalse([t for t, who, _k in g.born if who == 6 and t > at + 3])

    def test_empty_and_left_seats(self):
        """몇 자리가 비었거나 누가 나가도, 나간 자리에는 적이 안 나오고 남은 사람은 이긴다. 누가 있는지는 컴퓨터 칸에 적는다."""
        for name in NAMES:
            d = short(name)
            top, at = len(d.lanes), recipe.real(d.eco["ready_clock"]) + 15
            for seats, leave in (((1, top), {1: at}), (tuple(range(1, top + 1)), {p: at + 5 * p for p in range(2, top)}), ((top - 1, top), {top: 5})) if top > 1 else (((1,), {}),):
                g = Game(d, seats, kill=12, leave=leave).run()
                self.assertEqual(g.result, dict.fromkeys(set(seats) - set(leave), "Victory"), (name, seats))
                for p, gone in leave.items():
                    self.assertFalse([t for t, who, _k in g.born if who == p + 4 and t > gone + 3])
                self.assertEqual({who - 4 for _t, who, _k in g.born if who > 4} - set(seats), set())
            # 남의 칸에 적는 값은 모두 컴퓨터(5~8) 칸에 있다
            for who, _c, actions in parse(d.triggers()):
                for word, a in actions:
                    if word == "Set Deaths":
                        self.assertRegex(a[0], r"^(Current Player|Player [5-8])$")

    def test_start(self):
        """시작 발판을 밟으면 바로, 아무도 안 밟으면 준비 시간이 끝날 때 시작한다."""
        d = short()
        late = Game(d, (1,)).run(until=lambda g: g.var(8, rules.STEP)).time
        self.assertAlmostEqual(late, recipe.real(d.eco["ready_clock"]), delta=4)
        g = Game(d, (2,)).run(10)
        g.carry(2, "start", 1, d.name(d.starter["id"]))
        self.assertLess(g.run(until=lambda g: g.var(8, rules.STEP)).time, 11)
        g.run(12)
        self.assertFalse(g.match(2, d.name(d.starter["id"])))

    def test_pads(self):
        """발판마다 값만큼 올리면 물건이 나오고, 모자라면 모자란다고 알려 준다."""
        for name in NAMES:
            d = short(name)
            d.eco["start_coins"] = 9
            for i, pad in enumerate(d.pads, 1):
                cost, spot, kind = d.price(pad), f"pad{i}", pad["gives"]
                if cost > 1:
                    g = Game(d, (1,)).run(1)
                    g.carry(1, spot, cost - 1)
                    g.run(3)
                    self.assertIn(d.line(d.text["poor"], coins=cost), g.texts[1], (name, i))
                    self.assertEqual(g.coins(1), 9)
                g = Game(d, (1,)).run(1)
                if kind == "energy":
                    g.units.append({"owner": 1, "kind": d.name(d.caster["id"]), "x": 0, "y": 0, "to": None, "far": 0})
                lives, army = g.lives(1), len(g.match(1, "Men", "1 court"))
                g.carry(1, spot, cost)
                g.run(3)
                self.assertEqual(g.coins(1), 9 - cost, (name, i))
                if kind == "unit":
                    self.assertEqual(len(g.match(1, "Men", "1 court")), army + 1)
                elif kind == "minerals":
                    self.assertEqual(g.ore[1], cost * d.eco["minerals_per_coin"])
                elif kind == "lives":
                    self.assertEqual(g.lives(1), lives + pad["amount"])
                elif kind == "energy":
                    self.assertEqual(g.energy, 1)

    def test_draws(self):
        """뽑기는 정한 상품만, 모두 비슷한 확률로 나온다."""
        for name in NAMES:
            d = short(name)
            for i, pad in enumerate(d.pads, 1):
                if pad["gives"] != "draw":
                    continue
                g, seen = Game(d, (1,), seed=i).run(1), {}
                for _ in range(400):
                    g.units, g.ore[1] = [], 0
                    g.units += [{"owner": 1, "kind": d.name(d.coin["id"]), "x": 0, "y": 0, "to": None, "far": 0} for _ in range(pad["coins"])]
                    lives = g.lives(1)
                    g.carry(1, f"pad{i}", pad["coins"])
                    g.step()
                    army = g.match(1, "Men", "1 court")
                    got = ((army[0]["kind"], len(army)) if army else ("minerals", g.ore[1]) if g.ore[1]
                           else ("lives", g.lives(1) - lives) if g.lives(1) > lives else ())
                    seen[got] = seen.get(got, 0) + 1
                want = {}
                for p in pad["prizes"]:
                    key = () if not p else (p[0], p[1]) if p[0] in ("minerals", "lives") else (d.name(d.guns[p[0]]["id"]), p[1])
                    want[key] = want.get(key, 0) + 400 / len(pad["prizes"])
                self.assertEqual(set(seen), set(want), (name, i))
                for key, n in want.items():
                    self.assertAlmostEqual(seen[key], n, delta=4 * math.sqrt(n), msg=(name, i, key))

    def test_crowded(self):
        """산 유닛을 옮기지 않으면 더 팔지 않고 코인도 받지 않는다."""
        d = short()
        i = next(i for i, p in enumerate(d.pads, 1) if p["gives"] == "unit" and d.price(p) == 1)
        g = Game(d, (1,)).run(1)
        g.units += [{"owner": 1, "kind": d.name(d.coin["id"]), "x": 0, "y": 0, "to": None, "far": 0} for _ in range(20)]
        n = g.coins(1)
        g.carry(1, f"pad{i}", 99)
        g.run(5)
        self.assertEqual((len(g.match(1, "Men", "1 court")), g.coins(1)), (recipe.CROWD, n - recipe.CROWD))
        self.assertIn(d.line(d.text["crowded"]), g.texts[1])

    def test_sold_out(self):
        d = short()
        i, pad = next((i, p) for i, p in enumerate(d.pads, 1) if p["gives"] == "lives")
        pad["stock"] = pad["amount"] * 2
        g = Game(d, (1,)).run(1)
        g.units += [{"owner": 1, "kind": d.name(d.coin["id"]), "x": 0, "y": 0, "to": None, "far": 0} for _ in range(20)]
        g.carry(1, f"pad{i}", 99)
        g.run(5)
        self.assertEqual(g.lives(1), d.eco["lives"] + pad["stock"])
        self.assertIn(d.line(d.text["sold_out"]), g.texts[1])

    def test_full_length(self):
        """설계의 단계가 처음부터 끝까지 다 나온다. 줄기마다 정한 수와 간격대로다."""
        for name in NAMES:
            d = recipe.Design(STATS, source(name))
            g = Game(d, (1,), kill=4).run()
            self.assertEqual(g.result, {1: "Victory"}, name)
            want = {}
            for s in d.steps[:-1] if d.goal["type"] == "hunt" else d.steps:          # 보스를 잡으면 마지막 단계는 도중에 끝난다
                for x in s.streams:
                    n = x["count"] or (s.seconds - x["after"]) / recipe.cycles(x["gap"]) / recipe.CYCLE * x["pack"] * len(x["door"])
                    kind = d.name(d.foes[x["foe"]]["id"])
                    want[kind] = want.get(kind, 0) + n
            for kind, n in want.items():
                made = sum(who == 5 and k == kind and (d.goal["type"] != "hunt" or t < g.last) for t, who, k in g.born)
                self.assertAlmostEqual(made, n, delta=max(2, n * .15), msg=(name, kind))
            for i, s in enumerate(d.steps, 1):
                x = s.streams[0] if s.streams else None
                told = d.line(d.text["step"], step=i, foe=d.foes[x["foe"]]["label"], hp=x["hp"]) if x else d.line(d.text["rest"], step=i)
                self.assertGreaterEqual(sum(told in t for t in g.texts[1]), 1, (name, i))


@unittest.skipUnless(STATS, "SC_INSTALL 이 필요하다")
class Shape(unittest.TestCase):
    """놀이의 뼈대가 빠진 설계는 땅을 그리기 전에 까닭과 함께 거절한다."""

    def refused(self, change, word, **more):
        s = source()
        change(s)
        with self.assertRaises(recipe.RecipeError) as e:
            recipe.Design(STATS, s, **more)
        self.assertIn(word, str(e.exception))

    def test_core(self):
        """놀이가 안 되는 것은 거절한다."""
        self.refused(lambda s: s["hall"].update(pads=[p for p in s["hall"]["pads"] if p["gives"] != "unit"]), "유닛을 파는 발판")
        self.refused(lambda s: s["upgrade"].update(top=8), "upgrade.top")
        self.refused(lambda s: s["upgrade"].update(start=-1), "upgrade.start")
        self.refused(lambda s: s["economy"].update(kills_per_coin=60), "kills_per_coin")

    def test_bend(self):
        """뼈대에서 벗어난 것은 까닭을 적으면 풀리고, 까닭 없이는 어느 칸에 적는지 알려 준다."""
        def no(*kinds):
            return lambda s: s["hall"].update(pads=[p for p in s["hall"]["pads"] if p["gives"] not in kinds])

        def one_line(s):
            first = next(iter(s["units"]))
            lab = {"spit": "hunter", "bike": "walker"}.get(first)
            s["units"] = {k: v for k, v in s["units"].items() if k in (first, lab)}
            s["hall"]["pads"] = [p for p in s["hall"]["pads"] if p.get("unit") in (None, first, lab, "caster") and p["gives"] != "draw"]
            s["hall"]["pads"].append({"at": [1, 1], "gives": "draw", "coins": 1, "prizes": [["minerals", 5], []]})
            s["plan"]["guns"] = {first: 1}

        def brief(s):
            s["stages"] = s["stages"][:2]
        for key, change in (("pads", no("draw")), ("pads", no("lives", "draw")), ("one_line", one_line), ("stages", brief),
                            ("length", lambda s: [x.update(clock=100) for x in s["stages"]]),
                            ("pace", lambda s: (s["stages"][0].update(clock=20), s["stages"][1].update(clock=60))),
                            ("reveal", lambda s: s["map"].update(reveal=["all"]))):
            s = source()
            gone = set(s["units"]) | {x["id"] for x in s["stages"]}
            change(s)
            gone -= set(s["units"]) | {x["id"] for x in s["stages"]}
            for word in gone:                      # 뺀 유닛과 적은 글에서도 뺀다
                s = json.loads(re.sub(r"\$\{" + word + r"[^}]*\}", "그것", json.dumps(s, ensure_ascii=False)))
            with self.assertRaises(recipe.RecipeError) as e:
                recipe.Design(STATS, s)
            self.assertIn(f"bend.{key}", str(e.exception))
            s["bend"] = {k: "사용자가 그렇게 해 달라고 했다" for k in (key, "length", "pace")}
            recipe.Design(STATS, s)
        self.refused(lambda s: s.update(bend={"difficulty": "그냥 만들어"}), "bend.difficulty")
        self.refused(lambda s: s.update(bend={"pads": " "}), "bend.pads")
        self.refused(lambda s: (s.update(bend={"length": "아주 길게 해 달라고 했다"}), [x.update(clock=600) for x in s["stages"]]), "3~60분")

    def test_form(self):
        """없는 칸, 모르는 칸, 두 번 적은 칸, 표준이 아닌 크기를 칸 이름과 함께 거절한다."""
        for change, word in (
                (lambda s: s["economy"].pop("lives"), "economy.lives: 빠졌습니다"),
                (lambda s: s["stages"][1].update(armour=3), "stages[2].armour: 모르는 칸이라 쓰이지 않습니다. 'armor'"),
                (lambda s: s["text"].update(titel="x"), "text.titel"),
                (lambda s: s["map"].update(size=[100, 128]), "표준 크기가 아닙니다"),
                (lambda s: s["map"].update(tileset="Snow"), "map.tileset"),
                (lambda s: next(iter(s["units"].values())).update(damage="6"), "정수를 적어야 합니다"),
                (lambda s: s["hall"]["pads"][0].update(coins=3), "hall.pads[1].coins")):
            self.refused(change, word)
        s = source()
        s["_메모"] = "밑줄로 시작하는 칸은 메모로 본다"
        recipe.Design(STATS, s)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "design.json")
            text = json.dumps(source(), ensure_ascii=False)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace('"lives": ', '"lives": 1, "lives": ', 1))
            with self.assertRaises(recipe.RecipeError) as e:
                recipe.Design(STATS, path)
            self.assertIn("'lives' 칸을 같은 묶음에 두 번", str(e.exception))

    def test_same_foe_twice(self):
        """능력치는 유닛 종류마다 하나뿐이다. 같은 적을 두 줄에 적으면 마지막 값만 남으므로 거절한다."""
        self.refused(lambda s: s["stages"][2].update(foe=s["stages"][0]["foe"]), "stages[3].foe")
        self.refused(lambda s: s["stages"][2].update(id=s["stages"][0]["id"]), "stages[3].id")

    def test_pace(self):
        """한 단계만 아주 길거나, 한 적이 휙 지나가면 거절한다. 쉬는 단계와 보스 단계는 세지 않는다."""
        self.refused(lambda s: (s["stages"][0].update(clock=20), s["stages"][1].update(clock=60)), "가장 긴 단계")
        self.refused(lambda s: s["stages"][1].update(clock=20, steps=[100]), "가 실제로 모두")

    def test_clock(self):
        """화면 시계는 10의 배수에서 시작하고, 글에는 시계의 숫자만 나온다. 실제 초나 직접 적은 시간은 거절한다."""
        self.refused(lambda s: s["economy"].update(ready_clock=89), "economy.ready_clock: 화면 시계가 89")
        self.refused(lambda s: s["stages"][1].update(clock=37), "stages[2].clock: 화면 시계가 37")
        self.refused(lambda s: s["economy"].update(ready=60), "economy.ready: 모르는 칸")
        s = source("orbital-dock")
        s["waves"][3]["clock"] = 55
        with self.assertRaises(recipe.RecipeError) as e:
            recipe.Design(STATS, s)
        self.assertIn("waves[4].clock: 화면 시계가 55", str(e.exception))
        for told in ("60초 뒤에 시작합니다.", "1분 뒤에 시작합니다.", "${steps}초 뒤에 시작합니다."):
            self.refused(lambda s: s["text"].update(start=told), "시간을 직접 적지 않습니다")
        self.refused(lambda s: s["stages"][0].update(news="30초 동안 나옵니다"), "stages.")
        self.assertEqual(recipe.times("1분 30초, 45초, 2분"), [90, 45, 120])
        self.assertEqual(recipe.times("초보, 4분의 1, 15초보"), [])
        for name in NAMES:
            d = recipe.Design(STATS, source(name))
            self.assertEqual(recipe.times(d.fill(d.text["start"])), [d.eco["ready_clock"]])

    def test_all_kinds_at_once(self):
        """뼈대와 글이 함께 틀리면 함께 알린다. 하나가 다른 것을 가리지 않는다."""
        s = source()
        s["plan"]["guns"] = {"없는것": 1}
        s["text"]["start"] = ""
        with self.assertRaises(recipe.RecipeError) as e:
            recipe.Design(STATS, s)
        self.assertEqual(set(e.exception.groups), {"뼈대", "글"})

    def test_notes_table(self):
        """NOTES.md 의 형식 표가 검사에 쓰는 표와 같다."""
        with open(os.path.join(recipe.HERE, "NOTES.md"), encoding="utf-8") as f:
            notes = f.read()
        for table in (form.table(), recipe.letters()):
            self.assertTrue(table in notes, "python3 recipe.py --format 의 표를 NOTES.md 에 다시 붙이세요")

    def test_words(self):
        self.refused(lambda s: s["text"].update(start=""), "text.start")
        self.refused(lambda s: s["text"].pop("victory"), "text.victory")
        self.refused(lambda s: s["text"]["names"].pop("coin"), "text.names.coin")
        self.refused(lambda s: s["text"].update(leak="가" * 80), "너무 깁니다")

    def test_color(self):
        """모르는 색이거나 대기실 글에 색을 쓰면 거절하고, 색이 모자라면 알려 준다. 색 표시는 글자 수에 안 들어간다."""
        def told(change, word):
            s = source()
            change(s)
            self.assertIn(word, str(recipe.Design(STATS, s).notes))
        for color in ("노랑", "초록", "빨강"):
            told(lambda s: s["text"].update(objectives=s["text"]["objectives"].replace("{" + color + "}", "")), "text.objectives: 임무 목표에 색이 모자랍니다")
        for key in recipe.LOUD:
            told(lambda s: s["text"].update({key: recipe.TAG.sub("", s["text"][key])}), f"text.{key}: 알리는 글인데 색이 없습니다")
        for key in ("title", "description"):
            self.refused(lambda s: s["text"].update({key: "{노랑}막기"}), f"text.{key}: 여기에는 색을 쓰지 않습니다")
        self.refused(lambda s: s["text"]["briefing"].__setitem__(0, "{초록}막으세요"), "text.briefing: 여기에는")
        self.refused(lambda s: s["text"].update(leak="{파랑}놓쳤습니다"), "text.leak: 모르는 색입니다: 파랑")
        self.refused(lambda s: s["text"].update(leak="\x1f놓쳤습니다"), "text.leak: 모르는 색입니다")
        self.refused(lambda s: s["text"].update(tip_place="{노랑}가{흰색}나{빨강}다{초록}라"), "색을 4가지")
        s = source()
        s["text"]["leak"] = "{빨강}" + "가" * 44 + "{기본}"
        recipe.Design(STATS, s)
        for name in NAMES:
            self.assertFalse([n for n in recipe.Design(STATS, source(name)).notes if "색" in n], name)

    def test_price_names(self):
        """견본 이름에 값이 빠진 설계는 거절한다. 꽝이 있는 뽑기는 꽝이 얼마나 나오는지도 적는다."""
        for key, must in recipe.PRICED.items():
            for word in must if key != "bomb" else ():
                def drop(s):
                    n = s["text"]["names"]
                    n[key] = [x.replace("${" + word + "}", "?") for x in n[key]] if key == "draws" else n[key].replace("${" + word + "}", "?")
                self.refused(drop, f"text.names.{key}: 사기 전에 값이 보이도록 ${{{word}}}")
        for name in NAMES:
            s = source(name)
            for i, pad in enumerate(p for p in s["hall"]["pads"] if p["gives"] == "draw"):
                self.assertEqual("${blank}" in s["text"]["names"]["draws"][i], [] in pad["prizes"], (name, i))

    def test_units(self):
        first = next(iter(source()["units"]))
        for word in ("뮤탈", "메딕", "시즈 탱크", "없는유닛", "럴커"):
            self.refused(lambda s: None, word, swap={first: word})
        self.refused(lambda s: None, "함께 쓸 수 없습니다", swap={first: "히드라", source()["stages"][0]["id"]: "히드라"})
        self.refused(lambda s: None, "설계에 없는 이름", swap={"없는이름": "마린"})

    def test_no_design(self):
        """설계를 안 주면 맵을 만들지 않고 무엇을 정해야 하는지 알려 준다."""
        r = subprocess.run([sys.executable, os.path.join(recipe.HERE, "recipe.py"), "x.scx"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        for word in ("컨셉", "구도", "미로", "유닛", "적", "뜰", "글"):
            self.assertIn(word, r.stderr)
        self.assertFalse(os.path.exists("x.scx"))


def marked(value):
    """설계의 모든 글에 표시를 붙인다."""
    if isinstance(value, dict):
        return {k: v if k == "sounds" else marked(v) for k, v in value.items()}
    if isinstance(value, list):
        return [marked(v) for v in value]
    return "\n".join(MARK + line for line in value.split("\n"))


def unmarked(text):
    return [x for x in re.split(r"\\r\\n|\r\n|\r|\n", text) if HANGUL.search(x) and MARK not in x]


def branded(name=BASE, **more):
    """글마다 표시를 붙인 설계. 길이 검사는 원래 글로 이미 했으니 건너뛴다."""
    s = source(name)
    s["text"] = marked(s["text"])
    for stage in s["stages"]:
        stage["news"] = marked(stage["news"])

    class Free(recipe.Design):
        def _letters(self):
            return []
    d = Free(STATS, s, **more)
    for row in [*d.guns.values(), *d.foes.values()]:
        row["label"] = MARK + row["label"]
    return d


@unittest.skipUnless(STATS, "SC_INSTALL 이 필요하다")
class Choices(unittest.TestCase):
    def test_text_from_design(self):
        """맵에 보이는 글은 모두 설계에서 온다."""
        for name in NAMES:
            d = branded(name)
            shown = re.findall(r'"([^"]*)"', d.triggers() + d.briefing()) + list(d.names().values())
            self.assertGreater(sum(MARK in x for x in shown), 40)
            self.assertEqual([y for x in shown for y in unmarked(x)], [])

    def test_plain_korean(self):
        for name in NAMES:
            d = recipe.Design(STATS, source(name))
            shown = d.triggers() + d.briefing() + "".join(d.names().values())
            self.assertNotRegex(shown, r"[을은이]\((를|는|가)\)|으\(로\)|\$\{")

    def test_color_codes(self):
        """색은 정한 다섯 코드로만 나가고, 표시가 화면에 그대로 보이거나 브리핑에 들어가지 않는다."""
        for name in NAMES:
            d = recipe.Design(STATS, source(name), extra_triggers='{노랑}폭탄')
            shown, talk = d.triggers(), d.briefing()
            self.assertNotRegex(shown + talk + "".join(d.names().values()), r"\{(" + "|".join(recipe.COLORS) + r")\}")
            self.assertEqual({x.lower() for x in re.findall(r"\\x([0-9A-Fa-f]{2})", shown)}, {"02", "03", "04", "06", "07"})
            self.assertNotRegex(shown + talk, r"[-]")
            self.assertNotIn("\\x", talk)
            self.assertIn("\\x03폭탄", shown)
            self.assertLessEqual({ord(c) for v in d.names().values() for c in v if ord(c) < 32}, {2, 3, 4, 6, 7})

    def test_signs(self):
        """같은 것을 다른 값에 파는 발판은 견본이 달라 이름이 섞이지 않는다. 값을 바꾸면 이름도 바뀐다."""
        for name in NAMES:
            s = source(name)
            s["hall"]["pads"] += [{"at": [64, 90], "gives": "minerals", "coins": 7}, {"at": [64, 95], "gives": "minerals", "coins": 7},
                                  {"at": [64, 100], "gives": "lives", "coins": 9, "amount": 11, "stock": 22}]
            next(iter(s["units"].values()))["coins"] = 12
            d = recipe.Design(STATS, s, strict=False)
            signs, names = d.signs(), d.names()
            self.assertEqual((len(signs), signs[-3]), (len(d.pads), signs[-2]))
            self.assertEqual(len(set(signs)), len(signs) - 1)
            for number, p in zip(signs, d.pads):
                told = re.findall(r"\d+", recipe.bare(names[d.name(number)]))
                self.assertIn(str(d.price(p)), told)
                if p["gives"] == "minerals":
                    self.assertIn(str(p["coins"] * d.eco["minerals_per_coin"]), told)
        self.assertNotIn(36, recipe.SPARE_SIGNS)

    def test_named(self):
        """유닛과 적을 설계가 부르는 이름으로 부른다. 조사도 그 이름에 맞는다."""
        s = source()
        s["text"]["names"].update(units={"bike": "경찰"}, foes={"scout": "좀비"})
        d = recipe.Design(STATS, s)
        self.assertEqual(d.names()["Protoss Probe"], "좀비")
        self.assertIn("경찰", d.names()["Terran Vulture"])
        self.assertIn("경찰은", d.fill("${bike는}"))
        self.assertNotIn("벌처", d.triggers() + d.briefing() + "".join(d.names().values()))
        self.assertEqual(d.baked()["units"]["bike"]["unit"], "벌처")
        for bad in ({"units": {"없음": "가"}}, {"foes": {"scout": ""}}):
            s["text"]["names"].update(units={}, foes={})
            s["text"]["names"].update(bad)
            with self.assertRaises(recipe.RecipeError):
                recipe.Design(STATS, s)

    def test_heroes_and_tanks(self):
        """영웅과 탱크도 판다. 탱크는 시즈 모드 기술을 열고 두 모습 모두 같은 이름과 피해다."""
        d = recipe.Design(STATS, source("orbital-dock"))
        tank = d.guns["cannon"]
        self.assertEqual((d.parts(5), tank["range"], round(tank["cooldown"] * recipe.FRAMES)), ([5, 6, 30, 31], 12, 75))
        self.assertEqual(d.names()[d.name(5)], d.names()[d.name(30)])
        self.assertEqual(len(d.definitions()[5]["weapons"]), 2)
        s = source()
        s["units"]["spit"]["unit"], s["units"]["walker"]["unit"] = "케리건", "셰자르"
        self.assertEqual({g["id"] for g in recipe.Design(STATS, s, strict=False).guns.values()} & {16, 17}, {16, 17})
        for word in ("탱크", "시즈"):
            with self.assertRaises(recipe.RecipeError):
                recipe.Design(STATS, source(), {"scout": word})

    def test_upgrade_rules(self):
        """0단계부터 시작하면 2단계에 필요한 건물을 사람마다 세운다. 계열마다 값을 다르게 할 수 있다. 미네랄을 못 얻으면 건물을 안 세운다."""
        s = source()
        d = recipe.Design(STATS, s)
        have = [b[0] for b in d.buildings()]
        self.assertEqual((have.count(116), have.count(133)), (len(d.lanes), len(d.lanes)))
        self.assertIn("Zerg Larva", d.triggers())
        s["upgrade"].update(start=3, lines={"bike": {"minerals": 3}})
        d = recipe.Design(STATS, s)
        self.assertNotIn(116, [b[0] for b in d.buildings()])
        self.assertNotIn("Zerg Larva", d.triggers())
        self.assertEqual((d.costs[8]["minerals"], d.costs[8]["more"], d.costs[11]["minerals"]), (3, s["upgrade"]["more"], s["upgrade"]["minerals"]))
        s["upgrade"]["lines"] = {"nobody": {"more": 1}}
        with self.assertRaises(recipe.RecipeError):
            recipe.Design(STATS, s)
        s = source()
        s["hall"]["pads"] = [p for p in s["hall"]["pads"] if p["gives"] not in ("minerals", "draw")]
        s["bend"] = {"pads": "업그레이드 없이 하고 싶다고 했다"}
        self.assertEqual(list(recipe.Design(STATS, s).buildings()), [])

    def test_stands(self):
        """비콘, 시작 유닛, 견본을 설계가 고른다. 다른 데 쓰는 유닛은 거절한다."""
        d = recipe.Design(STATS, source("orbital-dock"))
        self.assertEqual((d.pad_unit, d.start_unit, d.starter["label"]), (194, 195, "질럿"))
        self.assertIn(217, d.signs())
        for change in (lambda s: s["hall"].update(beacons=["terran", "terran"]), lambda s: s["hall"].update(starter="저글링"),
                       lambda s: s["hall"]["pads"][-1].update(show="Terran Marine"), lambda s: s["hall"]["pads"][-1].update(show="Nobody"),
                       lambda s: s["hall"]["pads"][0].update(show="Psi Emitter")):
            s = source("orbital-dock")
            change(s)
            with self.assertRaises(recipe.RecipeError):
                recipe.Design(STATS, s)

    def test_sounds(self):
        """소리는 적은 일에만 난다."""
        s = source()
        self.assertNotIn("Play WAV", recipe.Design(STATS, s).triggers())
        s["text"]["sounds"] = {"leak": "sound\\\\Misc\\\\Buzz.wav"}
        t = recipe.Design(STATS, s).triggers()
        self.assertEqual(t.count("Play WAV"), len(s["lanes"]))
        s["text"]["sounds"] = {"nope": "x"}
        with self.assertRaises(recipe.RecipeError):
            recipe.Design(STATS, s)

    def test_defaults_told(self):
        """안 적은 칸에 무엇이 들어갔는지 알려 준다."""
        s = source()
        for key in ("goal", "difficulty"):
            s.pop(key)
        self.assertIn("goal", recipe.filled(s)[0])
        self.assertIn('difficulty="보통"', recipe.filled(s)[0])

    def test_alike(self):
        """예시를 베낀 설계는 거절하고, 까닭을 적으면 푼다. 예시끼리는 닮지 않았다."""
        for name in NAMES:
            path = os.path.join(FOLDER, name, "design.json")
            self.assertEqual(recipe.copied(recipe.Design(STATS, path), path), [], name)
        s = source("river-temple")
        s["text"]["title"], s["stages"][0]["hp"] = "다른 제목", 999
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "design.json")
            self.assertIn("river-temple", recipe.copied(recipe.Design(STATS, s), path)[0])
            s["bend"] = {"copy": "그 맵을 조금만 바꿔 달라고 했다"}
            self.assertEqual(recipe.copied(recipe.Design(STATS, s), path), [])

    def test_asks(self):
        """사용자가 할 법한 말이 코드를 고치지 않고 설계만으로 된다. NOTES.md 의 표와 같은 것들이다."""
        def boss(s):
            s["stages"].append({"id": "boss", "foe": "토라스크", "hp": 9000, "armor": 5, "leak": 10, "news": "${boss}"})
            s["waves"] = [{"foe": x["id"], "hp": hp, "clock": x["clock"], "gap": x["gap"]} for x in s["stages"][:-1] for hp in x["steps"]]
            s["waves"].append({"foe": "boss", "clock": 60, "gap": 9, "count": 1})
            for x in s["stages"]:
                for key in ("steps", "clock", "gap"):
                    x.pop(key, None)

        def mixed(s):
            boss(s)
            for w in s["waves"][:-1]:
                w.update(pack=4, gap=w["gap"] * 4, **{"with": [{"foe": "scout", "gap": 2}]} if w["foe"] != "scout" else {})

        def heroes(s):
            s["units"]["spit"]["unit"], s["units"]["walker"]["unit"] = "탱크", "케리건"
        why = "사용자가 그렇게 말했다"
        asks = {
            "마지막에 보스, 놓치면 라이프 10": boss,
            "섞여서 한꺼번에 몰려오게": mixed,
            "25분짜리 긴 판으로": lambda s: (s.update(bend={"length": why, "pace": why}), [x.update(clock=150) for x in s["stages"]]),
            "아주 어렵게": lambda s: s.update(difficulty="아주 어려움"),
            "뽑기는 빼고 라이프도 못 사게": lambda s: (s.update(bend={"pads": why}), s["hall"].update(pads=[p for p in s["hall"]["pads"] if p["gives"] not in ("draw", "lives")])),
            "적은 좀비, 벌처는 경찰로 불러 줘": lambda s: s["text"]["names"].update(units={"bike": "경찰"}, foes={"scout": "좀비"}),
            "시간까지만 버티면 이기게": lambda s: s.update(goal={"type": "timer"}),
            "라이프를 다 같이 쓰게": lambda s: s["economy"].update(share="함께", lives=60),
            "라이프 깎일 때 경고음": lambda s: s["text"].update(sounds={"leak": "sound\\\\Misc\\\\Buzz.wav"}),
            "케리건이랑 시즈탱크를 팔게": heroes,
            "차량 업그레이드는 싸게": lambda s: s["upgrade"].update(lines={"bike": {"minerals": 4, "more": 1}}),
            "꽝이 대부분인데 터지면 큰 뽑기": lambda s: next(p for p in s["hall"]["pads"] if p["gives"] == "draw").update(prizes=[["spit", 12]] + [[]] * 31),
        }
        for word, change in asks.items():
            with self.subTest(word):
                s = source()
                change(s)
                d = recipe.Design(STATS, s)
                self.assertEqual(Game(fast(d), (1,), kill=12).run().result, {1: "Victory"})

    def test_swap(self):
        """유닛을 바꾸면 트리거·견본·능력치·업그레이드 건물·글이 함께 바뀐다."""
        old, new = recipe.Design(STATS, source("snow-canyon")), recipe.Design(STATS, source("snow-canyon"), {"rifle": "히드라"})
        self.assertIn("Terran Marine", old.triggers())
        self.assertNotIn("Terran Marine", new.triggers() + new.briefing())
        self.assertIn("Zerg Hydralisk", new.triggers())
        self.assertIn("히드라", new.line(new.text["objectives"]))
        self.assertIn(11, new.labs)
        self.assertIn(139, [b[0] for b in new.buildings()])
        self.assertIn(38, [u[0] for u in new.units()])
        self.assertIn(38, new.definitions())
        self.assertNotIn(0, new.definitions())
        foe = recipe.Design(STATS, source("snow-canyon"), {"pack": "프로브"})
        self.assertIn("Protoss Probe", foe.triggers())
        self.assertNotEqual(foe.foes["pack"]["hp"], old.foes["pack"]["hp"])

    def test_start_upgrade(self):
        """start_upgrade 는 그 유닛의 사거리 업그레이드다. 번호는 저장소의 업그레이드 이름표에서, 원래 사거리는 설치본에서 읽어 맞춘다.

        번호가 틀리면 모의는 늘어난 사거리로 재는데 게임의 유닛은 짧게 쏜다.
        """
        with open(os.path.join(recipe.ROOT, "src", "io", "map_archive.cpp"), encoding="utf-8") as f:
            names = re.findall(r'"([^"]+)"', re.search(r"kUpgradeNames \{(.*?)\};", f.read(), re.S)[1])
        self.assertEqual(len(names), 61)
        # 유닛 → (사거리 업그레이드, 늘어나는 타일). 페닉스 드라군은 업그레이드 없이 타고난다
        longer = {0: ("U238 Shells", 1), 38: ("Grooved Spines", 1), 66: ("Singularity Charge", 2)}
        born = {78: 2}
        d = recipe.Design(STATS, source())
        for row in d.roster["guns"]:
            with self.subTest(row["label"]):
                name, more = longer.get(row["id"], (None, born.get(row["id"], 0)))
                self.assertEqual(names[row["start_upgrade"]] if "start_upgrade" in row else None, name)
                own = max(STATS[str(i)]["ground_range"] for i in d.parts(row["id"]))
                self.assertEqual(row["range"], own // 32 + more)

    def test_same_unit(self):
        """안 바꾼 설계는 적은 수치가 그대로 들어간다."""
        s = source()
        d = recipe.Design(STATS, s)
        for key, u in s["units"].items():
            self.assertEqual((d.guns[key]["damage"], d.guns[key]["plus"]), (u["damage"], u["plus"]))
        for x in s["stages"]:
            self.assertEqual((d.foes[x["id"]]["hp"], d.foes[x["id"]]["armor"]), (x["hp"], x["armor"]))

    def test_no_eud(self):
        for name in NAMES:
            for word, args in [(n, a) for t in parse(recipe.Design(STATS, source(name)).triggers()) for part in t[1:] for n, a in part]:
                self.assertNotIn("Memory", word)
                if word in ("Deaths", "Set Deaths"):
                    self.assertRegex(args[0], r"^(Current Player|Player [1-8])$")

    def test_more(self):
        """단계·발판 한 줄과 추가 트리거를 얹어도 처음부터 끝까지 그대로 간다."""
        def read(name):
            with open(os.path.join(FOLDER, "more", name), encoding="utf-8") as f:
                return f.read()
        s = source("snow-canyon")
        s["stages"].append({**s["stages"][0], "id": "late", "foe": "프로브", "steps": [100], "news": "더한 적"})
        s["hall"]["pads"].append({"at": [64, 84], "gives": "minerals", "coins": 5})
        d = recipe.Design(STATS, s, extra=json.loads(read("bomb.json")),
                          extra_triggers=read("bonus.txt") + recipe.scmap.TRIGGER_SEP + read("bomb.txt"))
        fast(d)
        g = Game(d, (1,), kill=30).run(1)
        g.carry(1, f"pad{len(d.pads)}", 5)
        g.run(2)
        self.assertEqual(g.ore[1], 5 * d.eco["minerals_per_coin"])
        g.units += [{"owner": 1, "kind": d.name(d.coin["id"]), "x": 0, "y": 0, "to": None, "far": 0} for _ in range(6)]
        g.run(until=lambda g: len(g.match(5, "Men")) >= 3)
        g.carry(1, "bomb", 6)
        g.step()
        self.assertEqual(len([u for u in g.match(5, "Men") if u["far"] > 1]), 0)
        g.run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertEqual((sum("보너스" in x for x in g.texts[1]), sum("폭탄" in x for x in g.texts[1])), (1, 1))
        self.assertIn(d.line("더한 적"), g.texts[1])


@unittest.skipUnless(STATS, "SC_INSTALL 이 필요하다")
class Roles(unittest.TestCase):
    """선택 항목 eud_roles."""

    def test_off(self):
        """끄면 트리거·배치·자리·능력치가 그대로고, 켜도 트리거는 하나만 는다."""
        off = recipe.Design(STATS, source("snow-canyon"))
        empty = recipe.Design(STATS, {**source("snow-canyon"), "options": {}})
        on = recipe.Design(STATS, roled(lambda r: r["text"].pop("tip_place")))
        self.assertEqual((off.triggers(), off.memory(), off.notice()), (empty.triggers(), [], ""))
        self.assertNotIn("Memory", off.triggers())
        self.assertEqual((off.units(), off.locations()), (on.units(), on.locations()))
        a, b = [d.triggers().replace(d.line(d.text["objectives"]), "").split(recipe.scmap.TRIGGER_SEP) for d in (off, on)]
        more = [t for t in b if t not in a]
        self.assertEqual((len(b) - len(a), len(more), [t for t in a if t not in b]), (1, 1, []))
        self.assertEqual(more[0].count("Set Memory Masked"), len(on.memory()))
        self.assertIn("EUD", on.notice())

    def test_cells(self):
        """공격 간격·사거리·적을 찾는 거리가 제자리에 들어가고, 같은 칸에 든 옆 유닛의 값은 그대로다."""
        def change(r):
            for key, cooldown, reach in (("sniper", 48, 9), ("heavy", 45, 5), ("elite", 22, 7)):
                r["units"][key].update(cooldown=cooldown, range=reach)
        d = recipe.Design(STATS, roled(change))
        start = 0x656000
        ram = bytearray(b"\xAB" * 0xE000)
        for at, value, mask in d.memory():
            spot = recipe.DEATHS_TABLE + at * 4 - start
            old = int.from_bytes(ram[spot:spot + 4], "little")
            ram[spot:spot + 4] = (old & ~mask | value & mask).to_bytes(4, "little")
        want = {}
        # 드라군과 페닉스 드라군은 2타일이 저절로 더해지므로 그만큼 뺀 값이 들어가야 한다
        for unit, weapon, cooldown, reach in ((1, 2, 48, 9), (66, 66, 45, 3), (78, 67, 22, 5)):
            want[0x656FB8 + weapon] = cooldown
            want[0x662DB8 + unit] = reach
            want.update({0x657470 + weapon * 4 + i: b for i, b in enumerate((reach * 32).to_bytes(4, "little"))})
        self.assertEqual({start + i: b for i, b in enumerate(ram) if b != 0xAB}, want)

    def test_turret(self):
        """골리앗은 몸이 적을 찾고 포탑이 쏜다. 둘 다 적어야 사거리와 찾는 거리가 맞는다."""
        def change(r):
            r.update(units={"walker": {"cooldown": 60, "range": 9}, "spit": {"cooldown": 15, "range": 5}}, stages={})
            r["text"] = {"description": "EUD 맵", "objectives": "{노랑}${walker} ${spit} {초록}승리 {빨강}패배"}
        d = recipe.Design(STATS, roled(change, "river-temple"))
        seek = [recipe.epd(recipe.SEEK_RANGE + i) for i in (3, 4)]
        for at, shift in seek:
            self.assertIn((at, 9 << shift, 0xFF << shift), d.memory())
        self.assertIn((recipe.epd(recipe.MAX_RANGE)[0] + 7, 9 * 32, 0xFFFFFFFF), d.memory())

    def test_refused(self):
        """틀린 값은 칸 이름과 까닭을 함께 알린다."""
        def refuse(change, word, **more):
            with self.assertRaises(recipe.RecipeError) as e:
                recipe.Design(STATS, roled(change), **more)
            self.assertIn(word, str(e.exception))
        units = lambda **rows: lambda r: [r["units"][k].update(v) for k, v in rows.items()]
        for change, word in (
                (units(sniper={"cooldown": 300}), "units.sniper.cooldown: 5~250"),
                (units(sniper={"cooldown": 21}), "그보다 짧게는 못 합니다"),
                (units(sniper={"range": 12}), "units.sniper.range: 2~9"),
                (units(heavy={"range": 2}), "저절로 더해집니다"),
                (units(sniper={"speed": 3}), "units.sniper.speed: 모르는 칸"),
                (lambda r: r["units"].update(gunner={"cooldown": 60, "range": 6}), "units.gunner: units 에 없는 이름표"),
                (lambda r: r.update(units={"sniper": r["units"]["sniper"]}), "두 유닛 넘게"),
                (lambda r: [u.update(cooldown=40) for u in r["units"].values()], "역할이 갈리지 않습니다"),
                (units(sniper={"cooldown": 60, "range": 9}, heavy={"cooldown": 60, "range": 8}, elite={"cooldown": 22, "range": 5}), "비슷합니다"),
                (lambda r: r.setdefault("stages", {}).update(nobody={"hp": 3}), "stages.nobody: stages 에 없는 이름표"),
                (lambda r: r["text"].update(description="미로 디펜스"), "EUD 를 쓴다고 적으세요"),
                (lambda r: r["text"].pop("objectives"), "text.objectives: 빠졌습니다"),
                (lambda r: r["text"].update(objectives="막으세요"), "${sniper} 가 없습니다"),
                (lambda r: r["text"].update(titel="x"), "text.titel: 모르는 칸"),
                (lambda r: r["text"].update(tip_place="가" * 80), "options.eud_roles.text.tip_place 가 너무 깁니다")):
            refuse(change, word)
        refuse(lambda r: None, "--swap 으로 바꾼 유닛", swap={"sniper": "벌처"})
        refuse(lambda r: r.setdefault("stages", {}).update(pack={"hp": 90}), "--swap 으로 바꾼 적", swap={"pack": "프로브"})
        # 같은 무기를 드는 유닛을 따로 더 놓으면 그 유닛도 함께 바뀐다
        refuse(lambda r: None, "같은 무기를 들어 함께 바뀝니다", extra={"units": [["Terran Ghost", 60, 60, 5]]})

    def test_flow(self):
        """켠 맵도 끝까지 가고, 메모리는 시작할 때 한 번만 바꾼다."""
        d = recipe.Design(STATS, roled())
        fast(d)
        for seats in ((1,), (4,), (1, 2, 3, 4)):
            g = Game(d, seats, kill=12).run()
            self.assertEqual(g.result, dict.fromkeys(seats, "Victory"))
            self.assertEqual(sorted(g.memory), sorted(d.memory()))

    def test_piece(self):
        """조각은 options 하나만 담는다. 켠 채로 맞춘 값은 조각에만 적히고 설계의 값은 그대로다."""
        design, piece = os.path.join(FOLDER, "snow-canyon", "design.json"), os.path.join(FOLDER, "options", "roles-snow.json")
        self.assertIn("eud_roles", recipe.optioned(design, piece)["options"])
        with self.assertRaises(recipe.RecipeError):
            recipe.optioned(design, design)
        s = roled()
        d = recipe.Design(STATS, s)
        self.assertEqual((d.baked()["units"], d.baked()["stages"]), (s["units"], s["stages"]))
        for key, row in s["options"]["eud_roles"]["units"].items():
            self.assertEqual((d.guns[key]["range"], round(d.guns[key]["cooldown"] * recipe.FRAMES)), (row["range"], row["cooldown"]))


@unittest.skipUnless(STATS and os.environ.get("SPLASH_CLI"), "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class Land(unittest.TestCase):
    """일부러 망친 설계가 까닭과 함께 거절되는지 본다."""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.lands = {}
        for name in NAMES:
            d = recipe.Design(STATS, source(name))
            _cli, cls.lands[name] = recipe.draw(d, os.path.join(cls.work.name, name + ".scx"))

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def judge(self, change=lambda s: None, name=BASE, **more):
        s = source(name)
        change(s)
        return [w for rows in balance.judge(recipe.Design(STATS, s, **more), self.lands[name])[1].values() for w in rows]

    def test_examples_pass(self):
        for name in NAMES:
            self.assertEqual(self.judge(name=name), [], name)

    def test_roles_pass(self):
        """eud_roles 를 켜도 최소 품질을 지킨다. 한 역할만 사서는 네 판에 한 판까지만 이긴다."""
        d = recipe.Design(STATS, roled())
        report, wrong = balance.judge(d, self.lands["snow-canyon"])
        self.assertEqual([w for rows in wrong.values() for w in rows], [])
        for gun in d.guns.values():
            self.assertLessEqual(report["results"][f"{gun['label']}만", "보통"]["wins"], 1)

    def test_too_easy(self):
        wrong = self.judge(lambda s: [x.update(hp=max(1, x["hp"] // 5)) for x in s["stages"]])
        self.assertTrue(any("너무 쉽습니다" in w for w in wrong), wrong)

    def test_too_hard(self):
        wrong = self.judge(lambda s: [x.update(hp=x["hp"] * 3) for x in s["stages"]])
        self.assertTrue(any("집니다" in w and "낮추" in w for w in wrong), wrong)

    def test_one_way(self):
        """방어력도 물량도 없는 적만 있으면 한 가지 방법으로 다 되므로 거절한다."""
        def flat(s):
            for x in s["stages"]:
                x.update(armor=0, gap=.8, hp=max(1, x["hp"] // 2))
        self.assertTrue(any("한 가지로 다 되면" in w for w in self.judge(flat)))

    def test_prize(self):
        def rich(s):
            pad = next(p for p in s["hall"]["pads"] if p["gives"] == "draw")
            pad["prizes"] = [["minerals", 500]] * 8
        s = source()
        rich(s)
        report, wrong = balance.judge(recipe.Design(STATS, s), self.lands[BASE])          # 취향이라 거절하지 않고 알려 준다
        self.assertTrue(any("뽑기" in w for w in report["notes"]))
        self.assertFalse(any(wrong.values()))

    def test_grades(self):
        """같은 맵이라도 고른 난이도에 맞는지로 잰다. 아주 어려운 예시를 보통이라 하면 거절하고, 보통 예시를 아주 어렵다고 해도 거절한다."""
        self.assertEqual(self.judge(lambda s: s.update(difficulty="쉬움"), "river-temple"), [])
        for level in ("어려움", "아주 어려움"):
            self.assertTrue(any("너무 쉽습니다" in w or "까지여야" in w for w in self.judge(lambda s: s.update(difficulty=level), "river-temple")), level)
        for level in ("쉬움", "보통"):
            self.assertTrue(any("집니다" in w for w in self.judge(lambda s: s.update(difficulty=level), "ember-ring")), level)

    def spoiled(self, body, word):
        """지형 파일을 살짝 망친다."""
        s = source("snow-canyon")
        path = os.path.join(self.work.name, "bad.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"import importlib.util\nspec = importlib.util.spec_from_file_location('good', {s['map']['draw']!r})\n"
                    "good = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(good)\n"
                    "def draw(cli, d):\n    good.draw(cli, d)\n    kinds = cli.terrain_types()\n" + body)
        s["map"]["draw"] = path
        d = recipe.Design(STATS, s)
        _cli, land = recipe.draw(d, os.path.join(self.work.name, "bad.scx"))
        wrong = balance.judge(d, land)[1]
        self.assertTrue(any(word in w for w in wrong["지형"]), wrong["지형"])
        return d, wrong

    def test_all_at_once(self):
        """길이 끊긴 레인이 있어도 다른 레인으로 난이도를 재고 뜰의 값도 함께 알린다."""
        s = source("snow-canyon")
        for x in s["stages"]:
            x["hp"] *= 3
        next(p for p in s["hall"]["pads"] if p["gives"] == "draw")["prizes"] = [["minerals", 900]] * 8
        d = recipe.Design(STATS, s)
        land = copy.copy(self.lands["snow-canyon"])
        land.faults, land.lines = ["1번 레인: 끊김"], [[], *land.lines[1:]]
        report, wrong = balance.judge(d, land)
        self.assertTrue(all(wrong[k] for k in ("지형", "난이도")), wrong)
        self.assertTrue(any("뽑기" in w for w in report["notes"]))

    def test_pointed(self):
        """난이도를 거절할 때는 고칠 칸을 앞에 적는다."""
        for w in self.judge(lambda s: [x.update(hp=x["hp"] * 3) for x in s["stages"]]):
            self.assertRegex(w, r"^(\(|map\.|stages|units|caster|economy|hall|upgrade)")

    def test_cut_road(self):
        self.spoiled("    cli.isom_batch([(x, y, kinds['High Snow'], 1) for x in range(36, 46, 2) for y in range(22, 27) if (x // 2 + y) % 2 == 0])\n",
                     "길이 끊겼습니다")

    def test_open_court(self):
        """터와 길이 걸어서 이어지면 유닛이 길을 막을 수 있다."""
        self.spoiled("    cli.isom_batch([(x, y, kinds['Snow'], 1) for x in range(2, 24, 2) for y in range(4, 36) if (x // 2 + y) % 2 == 0])\n",
                     "이어집니다")


@unittest.skipUnless(STATS and os.environ.get("SPLASH_CLI"), "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class Built(unittest.TestCase):
    """예시 설계로 맵을 만들어 본다. 글마다 표시를 붙여 두어 표시 없는 한글이 있는지도 함께 본다."""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.maps = {}
        for name in NAMES:
            path = os.path.join(cls.work.name, name + ".scx")
            d = branded(name)
            recipe.build(d, path, check=False)
            cls.cli("chk", path, path + ".chk")
            with open(path + ".chk", "rb") as f:
                cls.maps[name] = (d, path, {k: bytes(v) for k, v in recipe.read_sections(f.read())})

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    @staticmethod
    def cli(*args):
        return subprocess.run([os.environ["SPLASH_CLI"], *args], check=True, capture_output=True).stdout.decode("utf-8", "replace")

    def test_roundtrip(self):
        for _d, path, _s in self.maps.values():
            self.assertIn("통과", self.cli("roundtrip", path))

    def test_strings(self):
        for _d, _path, sections in self.maps.values():
            texts = [t.decode("utf-8", "ignore") for t in (sections.get("STRx") or sections["STR "]).split(b"\0")]
            self.assertGreater(sum(MARK in t for t in texts), 40)
            self.assertEqual([y for t in texts for y in unmarked(t)], [])

    def test_same_as_design(self):
        """저장된 맵을 다시 읽어 설계와 견준다. 한 값만 달라도 알아챈다."""
        for d, _path, sections in self.maps.values():
            self.assertEqual(recipe.compare(d, list(sections.items())), [])
            foe, gun = next(iter(d.foes.values())), next(iter(d.guns.values()))
            weapon = next(iter(d.weapons(gun["id"])))
            for name, at in (("UNIx", 228 + foe["id"] * 4 + 1), ("UNIx", 228 * 7 + foe["id"]), ("UNIx", 228 * 16 + weapon * 2),
                             ("UPGx", 62 + d.labs[0] * 2), ("PUPx", 61 * 25 + d.labs[0]), ("UNIT", 4), ("UPRP", 2 * 20 + 5)):
                body = bytearray(sections[name])
                body[at] ^= 1
                self.assertTrue(recipe.compare(d, list({**sections, name: body}.items())), (name, at))

    def test_price_in_map(self):
        """저장된 맵의 발판마다 견본 이름에 값이 있다. 이름이 안 보이거나 값이 다르면 알아챈다."""
        for d, _path, sections in self.maps.values():
            self.assertEqual(recipe.hidden(d, list(sections.items())), [])
            for i, number in enumerate(d.signs(), 1):
                body = bytearray(sections["UNIx"])
                body[number] = 1                                  # 기본값을 쓰면 지은 이름이 게임에 안 나온다
                self.assertIn(f"hall.pads[{i}]", str(recipe.compare(d, list({**sections, "UNIx": body}.items()))))
            pad = next(p for p in d.pads if p["gives"] == "minerals")
            pad["coins"] += 5
            self.assertIn("값이 안 보입니다", str(recipe.hidden(d, list(sections.items()))))
            pad["coins"] -= 5

    def test_clock_in_map(self):
        """저장된 맵의 시계가 달라지거나 글의 시간이 시계와 다르면 알아챈다."""
        for d, _path, sections in self.maps.values():
            body = bytearray(sections["TRIG"])
            at = next(t + 320 + a * 32 for t in range(0, len(body) - 2399, 2400) for a in range(64)
                      if body[t + 320 + a * 32 + 26] == 14 and body[t + 320 + a * 32 + 12])
            body[at + 12] -= 1
            self.assertIn("clock", str(recipe.compare(d, list({**sections, "TRIG": body}.items()))))
            name = "STRx" if "STRx" in sections else "STR "
            told = f"{d.eco['ready_clock']}초".encode()
            self.assertIn(told, sections[name])
            other = sections[name].replace(told, b"9" * (len(told) - 3) + "초".encode())
            self.assertIn("글에는", str(recipe.compare(d, list({**sections, name: other}.items()))))

    def test_roles(self):
        """켠 맵의 EUD 자리가 설계와 같고, 한 값만 달라도 알아챈다. 끈 맵에는 한 자리도 없다."""
        for _d, path, sections in self.maps.values():
            self.assertEqual(recipe.eud_cells(sections["TRIG"]), [])
            self.assertIn("EUD 로 쓰이는 조건·동작이 없습니다", self.cli("eud", "list", path))
        d, path = recipe.Design(STATS, roled()), os.path.join(self.work.name, "roles.scx")
        recipe.build(d, path, check=False)
        sections = {k: bytes(v) for k, v in recipe.saved(recipe.scmap.Cli(path), path)}
        self.assertEqual(sorted(recipe.eud_cells(sections["TRIG"])), sorted(d.memory()))
        self.assertEqual(recipe.compare(d, list(sections.items())), [])
        self.cli("eud", "check", path)
        body, (at, value, _mask) = bytearray(sections["TRIG"]), d.memory()[0]
        spot = body.index(at.to_bytes(4, "little") + value.to_bytes(4, "little"))
        body[spot + 4 + next(i for i in range(4) if value >> 8 * i & 0xFF)] ^= 1
        self.assertIn("eud_roles", str(recipe.compare(d, list({**sections, "TRIG": body}.items()))))
        self.assertIn("eud_roles", str(recipe.compare(self.maps["snow-canyon"][0], list(sections.items()))))

    def test_preview(self):
        """거절된 설계는 원하면 땅만 볼 수 있게 남긴다. 못 쓰는 맵이라고 이름에 적고, 트리거는 넣지 않는다."""
        s = source("snow-canyon")
        s["text"]["start"] = ""
        d = recipe.Design(STATS, s, strict=False)
        path = recipe.preview(d, os.path.join(self.work.name, "p.scx"))
        self.assertTrue(os.path.basename(path).startswith(recipe.SPOILED))
        self.assertFalse(os.path.exists(os.path.join(self.work.name, "p.scx")))
        sections = {k: bytes(v) for k, v in recipe.saved(recipe.scmap.Cli(path), path)}
        self.assertEqual((len(sections["TRIG"]), len(sections["UNIT"]) // 36), (0, len(d.units())))

    def test_tables(self):
        for d, _path, s in self.maps.values():
            self.assertEqual(len(s["UNIT"]) // 36, len(d.units()))
            self.assertFalse(any(s["PUNI"][228 * 12:228 * 13]))                       # 만들 수 있는 유닛은 없다
            tops = s["PUPx"][61 * 24:61 * 25]
            self.assertEqual({i for i in range(61) if tops[i] > 1}, set(d.labs))      # 쓰는 공격 업그레이드만 여러 단계다
            ready = {g["start_upgrade"] for g in d.guns.values() if "start_upgrade" in g}
            self.assertEqual({i for i in range(61) if s["PUPx"][61 * 25 + i]}, ready | (set(d.labs) if d.up["start"] else set()))   # 사거리 업그레이드는 다 된 채 시작한다

    def test_different(self):
        """예시끼리 유닛 자리와 로케이션이 겹치지 않는다."""
        for i, one in enumerate(NAMES):
            for other in NAMES[i + 1:]:
                a, b = [set((u[0], u[1], u[2]) for u in self.maps[n][0].units() if u[0] != recipe.REVEALER) for n in (one, other)]
                self.assertLessEqual(len(a & b), 2, (one, other))
                a, b = [set(self.maps[n][0].locations().values()) for n in (one, other)]
                self.assertLessEqual(len(a & b), 1, (one, other))

    def test_sight(self):
        """처음부터 다 보이지 않는다. 저장된 맵에서 세력의 시야 공유와 리빌러를 읽어, 저마다 자기 레인과 뜰만 보이는지 잰다."""
        def shared(sections):
            """사람이 든 첫 세력의 시야 공유. FORC 는 자리 여덟, 이름 넷(2바이트씩), 깃발 넷이다."""
            return bool(sections["FORC"][16] & 8)

        def lamps(sections):
            out = {}
            for at in range(0, len(sections["UNIT"]), 36):
                x, y, number = struct.unpack_from("<4xHHH", sections["UNIT"], at)
                if number == recipe.REVEALER:
                    out.setdefault(sections["UNIT"][at + 16] + 1, []).append((x / 32, y / 32))
            return out

        def lit(spots, cells):
            """이 칸들 가운데 보이는 몫. 리빌러는 10타일을 본다."""
            return sum(any(math.hypot(a + .5 - x, b + .5 - y) <= recipe.SIGHT for x, y in spots) for a, b in cells) / len(cells)
        for name, (d, _path, sections) in self.maps.items():
            self.assertFalse(shared(sections), name)
            self.assertNotIn("+Vi", d.triggers())
            mine = lamps(sections)
            self.assertEqual(set(mine), set(d.seats), name)
            whole = [(x, y) for y in range(0, d.high, 3) for x in range(0, d.wide, 3)]
            with tempfile.TemporaryDirectory() as folder:
                _cli, land = recipe.draw(recipe.Design(STATS, source(name)), os.path.join(folder, "t.scx"))
            for p in d.seats:
                self.assertEqual(lit(mine[p], land.roads[p - 1] | land.courts[p - 1]), 1, (name, p))          # 내 레인은 빠짐없이
                for at in [d.hall["coins"], d.hall["start"]] + [x["at"] for x in d.pads]:
                    self.assertEqual(lit(mine[p], [(int(at[0]), int(at[1]))]), 1, (name, p, at))
                self.assertLess(lit(mine[p], whole), .7 if len(d.lanes) == 1 else .55, (name, p))
                for q in d.seats:
                    if q != p:
                        self.assertLess(lit(mine[p], land.roads[q - 1] | land.courts[q - 1]), .2, (name, p, q))
        # 남의 레인까지 보이게 고른 맵만 시야를 나눈다
        s = source()
        s["map"]["reveal"] = ["mine", "hall", "others"]
        d, path = recipe.Design(STATS, s), os.path.join(self.work.name, "watch.scx")
        recipe.build(d, path, check=False)
        self.assertIn("+Vi", d.triggers())
        self.assertTrue(shared({k: bytes(v) for k, v in recipe.saved(recipe.scmap.Cli(path), path)}))


if __name__ == "__main__":
    unittest.main()
