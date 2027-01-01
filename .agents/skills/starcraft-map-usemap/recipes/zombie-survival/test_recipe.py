#!/usr/bin/env python3
"""좀비 생존 골격 검사. 원본 맵은 쓰지 않는다.

    python3 test_recipe.py

트리거 글을 작은 해석기로 돌려 줍기·탄약·식량·감염·부활·낮밤·탈출이 이어지는지 본다.
SPLASH_CLI 와 SC_INSTALL 이 있으면 망친 지형과 난이도를 거절하는지, 유닛을 바꾸고
더 얹은 맵이 나오는지도 본다 (몇 분 걸린다).
"""
import copy
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import engine  # noqa: E402
import form  # noqa: E402
import quality  # noqa: E402
import recipe  # noqa: E402
import rooms  # noqa: E402

EX = os.path.join(HERE, "examples")
TOWN, MINE = os.path.join(EX, "old-town.json"), os.path.join(EX, "snow-mine.json")
ON = [os.path.join(EX, "options-build.json"), os.path.join(EX, "options-core.json")]     # 선택 항목 둘 다
NIGHT = os.path.join(EX, "options-night.json")                                           # EUD 를 쓰는 선택 항목
GEAR = os.path.join(EX, "options-gear.json")                                             # 줍는 무기. EUD 를 쓴다
P8, P12 = "Player 8", "Player 12"
# 트리거로 못 만드는 유닛 (units.dat 의 staredit_avail 에 2 가 없다). 돈과 탄약으로 쓰는 조각이 여기 든다. 미리 놓은 것은 멀쩡하다
UNBORN = re.compile("Mineral Cluster|Vespene Gas |Interceptor|Scarab|Raszagal|DuGalle|Mengsk|Aldaris")
# 변수 칸을 고르는 데만 쓰는 가짜 건물 이름. 해석기에서는 이름이 다르기만 하면 된다.
STATS = {str(i): {"name": f"Zerg Test {i}", "staredit_group": 0x11} for i in range(60)}
# 밤에 시야가 줄 유닛 (번호, 이름, 낮 시야, 포탑). 선택 항목 eud_night 만 본다
SIGHTS = {name: {"name": name, "id": i, "sight": n, "subunit1": sub, "staredit_group": 0} for i, name, n, sub in (
    (0, "Terran Marine", 7, 228), (1, "Terran Ghost", 9, 228), (3, "Terran Goliath", 8, 4), (4, "Goliath Turret", 8, 228),
    (7, "Terran SCV", 7, 228), (10, "Gui Montag (Firebat)", 7, 228), (13, "Spider Mine", 3, 228), (34, "Terran Medic", 9, 228))}


def design(path=TOWN, more=(), **sets):
    d = recipe.load(path, more, settings=[f"{k.replace('__', '.')}={v}" for k, v in sets.items()])
    d["_count"] = Counter({"cash": 100, "ammo": 60, "food": 60, **{r: 5 for r in d["recruits"]}})
    d["_stash"] = [(role, (2 + i, 126)) for i, role in enumerate(quality.stock(d))]
    return d


class Places(recipe.Builder):
    """맵 없이 로케이션 상자만 받아 적는다."""

    def __init__(self, d):
        self.d, self.u, self.m = d, d["units"], d["map"]
        self.w, self.h = self.m["size"]
        self.boxes = {}
        self.locations()

    def box(self, name, *px):
        self.boxes[name] = list(px)


class World:
    """트리거를 도는 차례 그대로 흉내 낸다. 유닛은 싸우지도 걷지도 않고, 시험이 옮겨 준다."""

    CALL = re.compile(r"^\t(.+?)\((.*)\);$")
    ARG = re.compile(r'\s*(?:"((?:[^"\\]|\\.)*)"|([^,"]+))')

    def __init__(self, d, people=1, extra=""):
        d["messages"] = {k: f"#{k}# " + "".join(re.findall(r"\{[^}]*\}", v)) for k, v in d["messages"].items()}
        for name, x in (d.get("options") or {}).items():
            x["text"] = {k: f"#{name}_{k}#" for k in x["text"]}
        self.d, self.u = d, d["units"]
        self.aboard, self.shy, self.shares = set(), False, []       # 벙커에 탄 유닛, Bring 이 탄 유닛을 아예 못 보는가, 체력을 맞춘 비율
        maker = engine.Script(d, {**STATS, **SIGHTS})
        maker.extra = recipe.fill_tokens(extra, d, maker.var) if extra else ""
        self.var, text = maker.var, maker.build()
        self.people = [f"Player {i + 1}" for i in range(people)]
        self.live = {}
        for block in text.split(engine.SEP.strip()):
            cond, act = block.split("Actions:")
            acts = [a for a in self.calls(act) if a[0] != "Comment"]
            if all(name in ("Wait", "Preserve Trigger") for name, _a in acts):    # 하이퍼 트리거는 뺀다
                continue
            keep = ("Preserve Trigger", []) in acts
            for who in re.findall(r'"([^"]+)"', block.strip().split("\n")[0]):
                self.live.setdefault(who, []).append([self.calls(cond), acts, keep, True])
        self.box = Places(d).boxes
        self.units = [["Player 7", self.u["upgrader"], *self.mid(f"desk {i + 1}")] for i in range(d["players"])]
        self.units += [[P12, b["unit"], *self.mid(f"box {k}")] for k, b in enumerate(d["boxes"]) if b.get("drop")]
        self.units += [[P12, self.u[role], x * 32 + 16, y * 32 + 16] for role, (x, y) in d["_stash"]]
        build, core = engine.option(d, "build"), engine.option(d, "core")
        self.solid = {engine.BEACON, self.u["upgrader"], engine.BARRACKS, engine.BUNKER, engine.TOWER, core and core["unit"]}
        spot = lambda at: (at[0] * 32, at[1] * 32)
        if build:
            self.units += [[P12, build["item"]["unit"], *spot(at)] for at in build["spots"]]
            self.units += [["Player 7", engine.BARRACKS, *spot(at)] for at in build["barracks"]]
        if core:
            self.units.append([P8, core["unit"], *spot(core["at"])])
        self.memory = {}                                            # EUD 로 적은 자리 (EPD: 4바이트 값)
        self.deaths, self.switch, self.money, self.friend = Counter(), {}, Counter(), {}
        self.timer = self.clock = 0.0
        self.ended, self.said, self.healed, self.orders = {}, [], 0, []

    def calls(self, part):
        out = []
        for line in part.split("\n"):
            m = self.CALL.match(line)
            if m:
                out.append((m.group(1), [a if a or not b else b.strip() for a, b in self.ARG.findall(m.group(2))]))
        return out

    def mid(self, loc):
        x0, y0, x1, y1 = self.box[loc]
        return (x0 + x1) // 2, (y0 + y1) // 2

    def inside(self, u, loc):
        if loc in (None, "Anywhere"):
            return True
        x0, y0, x1, y1 = self.box[loc]
        return x0 <= u[2] < x1 and y0 <= u[3] < y1

    def fits(self, u, unit):
        building = u[1] in self.solid
        return unit in (u[1], "Any unit") or (unit == "Men" and not building)

    def find(self, who, unit, loc=None):
        return [u for u in self.units if who in (u[0], "All players") and self.fits(u, unit) and self.inside(u, loc)]

    def there(self, who):
        """게임이 있다고 치는 자리인가. 컴퓨터와 지금 남아 있는 사람뿐이다. P9~P12, 안 쓰는 자리, 빈 사람 자리, 나간 사람은 아니다."""
        return who in (*self.people, "Player 7", P8)

    def leave(self, who):
        """도중에 나간다. 그 사람의 트리거는 멈추고 변수는 그대로 굳으며 유닛은 중립이 된다."""
        self.people.remove(who)
        for u in self.find(who, "Any unit"):
            u[0] = P12

    def drop(self, gone):
        ids = {id(u) for u in gone}
        self.units = [u for u in self.units if id(u) not in ids]

    @staticmethod
    def test(value, how, n):
        return value >= n if how == "At least" else value <= n if how == "At most" else value == n

    def holds(self, me, name, a):
        who = me if a and a[0] == "Current Player" else a[0] if a else None
        if name == "Deaths":
            return self.test(self.deaths[who, a[1]], a[2], int(a[3]))
        if name == "Bring":
            seen = [u for u in self.find(who, a[1], a[2]) if id(u) not in self.aboard or a[3] != "At most" and not self.shy]
            return self.test(len(seen), a[3], int(a[4]))
        if name == "Command":
            return self.test(len(self.find(who, a[1])), a[2], int(a[3]))
        if name == "Switch":
            return self.switch.get(a[0], False) == (a[1] == "set")
        if name in ("Accumulate", "Score"):
            kind = a[3] if name == "Accumulate" else a[1]
            how, n = (a[1], a[2]) if name == "Accumulate" else (a[2], a[3])
            return self.test(self.money[who, kind], how, int(n))
        if name == "Countdown Timer":
            return self.test(math.ceil(self.timer), a[0], int(a[1]))
        if name == "Elapsed Time":
            return self.test(int(self.clock), a[0], int(a[1]))
        if name == "Always":
            return True
        raise AssertionError(f"모르는 조건 {name}")

    QUIET = {"Preserve Trigger", "Wait", "Comment", "Center View", "Minimap Ping", "Play WAV", "Set Mission Objectives",
             "Leader Board Points", "Leaderboard Computer Players"}

    def act(self, me, name, a):
        if name in self.QUIET:
            return
        a = [me if x == "Current Player" else x for x in a]
        change = lambda old, how, n: {"Set To": n, "Add": old + n, "Subtract": max(0, old - n)}[how]
        if name in ("Set Deaths", "Create Unit", "Set Resources", "Set Score") and not self.there(a[0]):
            return                                          # 게임은 아무 말 없이 넘어간다
        if name == "Order":
            self.orders.append((self.clock, a[3]))
        elif name == "Set Deaths":
            self.deaths[a[0], a[1]] = change(self.deaths[a[0], a[1]], a[2], int(a[3]))
        elif name == "Set Memory":
            assert a[1] == "Add"
            self.memory[int(a[0])] = self.memory.get(int(a[0]), 0) + int(a[2])
        elif name == "Set Memory Masked":
            epd, n, mask = int(a[0]), int(a[2]), int(a[3])
            self.memory[epd] = self.memory.get(epd, 0) & ~mask | n & mask
        elif name == "Set Switch":
            self.switch[a[0]] = a[1] == "set"               # 난수는 늘 0 으로 둔다
        elif name in ("Set Resources", "Set Score"):
            self.money[a[0], a[3]] = change(self.money[a[0], a[3]], a[1], int(a[2]))
        elif name == "Set Countdown Timer":
            self.timer = change(self.timer, a[0], int(a[1]))
        elif name == "Set Alliance Status":
            self.friend[me, a[0]] = a[1]
        elif name == "Create Unit":
            if not UNBORN.search(a[1]):
                self.units += [[a[0], a[1], *self.mid(a[3])] for _ in range(int(a[2]))]
        elif name in ("Remove Unit", "Kill Unit"):
            self.drop(self.find(a[0], a[1]))
        elif name in ("Remove Unit At Location", "Kill Unit At Location"):
            got = self.find(a[0], a[1], a[3])
            self.drop(got if a[2] == "All" else got[:int(a[2])])
        elif name == "Give Units to Player":
            got = self.find(a[0], a[2], a[4])
            for u in got if a[3] == "All" else got[:int(a[3])]:
                u[0] = a[1]
        elif name == "Move Unit":
            got = self.find(a[0], a[1], a[3])
            for u in got if a[2] == "All" else got[:int(a[2])]:
                u[2:] = self.mid(a[4])
        elif name == "Move Location":
            got = self.find(a[0], a[1], a[2])
            x, y = got[0][2:] if got else self.mid(a[2])
            x0, y0, x1, y1 = self.box[a[3]]
            w, h = (x1 - x0) // 2, (y1 - y0) // 2
            self.box[a[3]] = [x - w, y - h, x + w, y + h]
        elif name == "Modify Unit Hit Points":
            self.healed += 1
            self.shares.append((a[1], int(a[2])))
        elif name == "Display Text Message":
            self.said.append((me, a[1]))
        elif name in ("Victory", "Defeat"):
            self.ended[me] = name
        else:
            raise AssertionError(f"모르는 동작 {name}")

    def cycle(self):
        for who in [*self.people, "Player 7", P8]:
            for t in self.live.get(who, ()):
                if t[3] and all(self.holds(who, *c) for c in t[0]):
                    t[3] = t[2]
                    for a in t[1]:
                        self.act(who, *a)
        step = 1 / engine.CYCLES
        self.clock += step
        self.timer = max(0, self.timer - step)

    def run(self, seconds, until=None):
        for _ in range(round(seconds * engine.CYCLES)):
            self.cycle()
            if until and until():
                return True
        return False

    # -- 시험에서 쓰는 손 ----------------------------------------------
    def heard(self, key, who=None):
        return sum(f"#{key}#" in s for w, s in self.said if who in (None, w))

    def move(self, loc, who="Player 1", role="hero"):
        for u in self.find(who, self.u[role]):
            u[2:] = self.mid(loc)

    def place(self, who, role, loc):
        self.units.append([who, self.u.get(role, role), *self.mid(loc)])

    def value(self, var, who="Player 1"):
        return self.deaths[who, self.var[var]]

    def foes(self, loc="outside"):
        return len(self.find(P8, "Men", loc))

    def alive(self, who="Player 1"):
        return len(self.find(who, self.u["hero"]))


class Options(unittest.TestCase):
    """선택 항목: 건설 해금과 소굴 부수기. 맵을 만들지 않고 트리거와 설계만 본다."""

    def world(self, people=1, **sets):
        w = World(design(MINE, ON, **sets), people)
        w.run(1)
        return w

    def test_off_changes_nothing(self):
        for path in (TOWN, MINE):
            plain, empty = design(path), design(path)
            empty["options"] = {}
            a, b = engine.Script(plain, STATS), engine.Script(empty, STATS)
            self.assertEqual((a.build(), a.var), (b.build(), b.var))
            self.assertFalse({"plan", "full", "inside", "where", "core", "by core", "broke"} & set(a.var))
            self.assertFalse({n for n in Places(plain).boxes if n.startswith(("site", "core"))})

    def test_words_come_from_the_design(self):
        d = Words().marked(MINE, ON)
        for x in d["options"].values():
            x["text"] = {k: Words.MARK + v for k, v in x["text"].items()}
        d["options"]["core"]["den"] = Words.MARK + d["options"]["core"]["den"]
        text = engine.Script(d, STATS).build()
        korean = [s for s in re.findall(r'"((?:[^"\\]|\\.)*)"', text) if re.search("[가-힣]", s)]
        self.assertEqual([s for s in korean if Words.MARK not in s], [])
        self.assertEqual({t for t in re.findall(r"^\t(\w[\w ]*?)\(", text, re.M) if "EUD" in t or "Memory" in t}, set())

    def test_variables_do_not_touch_used_units(self):
        d = design(MINE, ON)
        used = engine.used_units(d)
        self.assertLessEqual({u for u, *_x in engine.option_units(d)} | {engine.BARRACKS}, used)
        self.assertFalse(set(engine.Script(d, STATS).var.values()) & used)

    def test_plan_opens_the_bunker(self):
        w = self.world(2)
        plan = w.d["options"]["build"]["item"]["unit"]
        self.assertEqual(len(w.find("Player 1", engine.BARRACKS)), 0)
        spot = next(u for u in w.units if u[1] == plan)[2:]
        w.find("Player 1", w.u["hero"])[0][2:] = spot
        w.run(0.5)
        self.assertEqual([len(w.find(p, engine.BARRACKS)) for p in ("Player 1", "Player 2", "Player 7")], [1, 0, 3])
        self.assertEqual((len(w.find(P12, plan)), len(w.find("Player 1", w.u["robot"])), w.heard("build_got", "Player 1")), (1, 1, 1))
        w.find("Player 1", w.u["hero"])[0][2:] = w.find(P12, plan)[0][2:]                # 두 장째는 안 주워진다
        w.run(9)
        self.assertEqual(len(w.find(P12, plan)), 1)
        self.assertGreater(w.heard("build_again", "Player 1"), 0)

    def built(self, **sets):
        w = self.world(**sets)
        w.find("Player 1", w.u["hero"])[0][2:] = w.find(P12, w.d["options"]["build"]["item"]["unit"])[1][2:]
        w.run(0.5)
        w.units.append(["Player 1", engine.BUNKER, *w.find("Player 1", w.u["hero"])[0][2:]])
        return w

    def test_bunker_limit(self):
        w = self.built()
        w.run(0.5)
        self.assertEqual((len(w.find("Player 1", engine.BARRACKS)), w.heard("build_bunker_full")), (0, 1))
        w.drop(w.find("Player 1", engine.BUNKER))
        w.run(0.5)
        self.assertEqual((len(w.find("Player 1", engine.BARRACKS)), w.heard("build_bunker_full")), (1, 1), "부서지면 다시 지을 수 있다")

    def test_tower_limit_pays_back(self):
        w = self.built()
        t = w.d["options"]["build"]["tower"]
        w.money["Player 1", "ore"] = 0
        w.units += [["Player 1", engine.TOWER, 100 + 64 * i, 100] for i in range(t["limit"] + 2)]
        w.run(1)
        self.assertEqual((len(w.find("Player 1", engine.TOWER)), w.money["Player 1", "ore"]), (t["limit"], 2 * t["cost"]))

    def test_shop_keeps_the_builder_until_the_plan(self):
        w = self.world()
        k, item = next((k, x) for k, x in enumerate(w.d["shop"]["items"]) if "robot" in x["give"])
        w.money["Player 1", "ore"] = item["cost"]
        w.move(f"shop {k}", role="shopper")
        w.run(0.2)
        self.assertEqual((w.money["Player 1", "ore"], w.heard("build_locked"), len(w.find("Player 1", w.u["robot"]))), (item["cost"], 1, 0))
        w.deaths["Player 1", w.var["plan"]] = 1
        w.run(8)
        w.move(f"shop {k}", role="shopper")
        w.run(0.2)
        self.assertEqual((w.money["Player 1", "ore"], len(w.find("Player 1", w.u["robot"]))), (0, 1))

    def test_life_goes_on_in_a_bunker(self):
        """벙커에 탄 유닛을 Bring 이 보든 못 보든 로케이션은 벙커에 있고, 죽은 것으로 치지 않고, 안 물린다."""
        for shy in (False, True):
            with self.subTest(shy=shy):
                w = self.built()
                w.shy = shy
                hero = w.find("Player 1", w.u["hero"])[0]
                w.run(0.5)
                food, lives = w.money["Player 1", "Custom"], w.value("empty")
                w.aboard.add(id(hero))
                w.place(P8, w.d["foes"][0], "body 1")
                w.run(20)
                self.assertEqual((w.value("inside"), w.value("where"), w.value("sick")), (1, 1, 0))
                self.assertLessEqual(w.value("bite"), 1, "닿은 시간이 쌓이지 않는다")
                self.assertEqual(w.mid("body 1"), tuple(w.find("Player 1", engine.BUNKER)[0][2:]))
                self.assertEqual((w.alive(), w.value("alive"), w.value("empty")), (1, 1, lives))
                self.assertLess(w.money["Player 1", "Custom"], food, "식량은 그대로 줄어든다")
                w.aboard.clear()
                w.drop(w.find("Player 1", engine.BUNKER))
                w.move("den 0 inside")
                w.run(0.5)
                self.assertEqual((w.value("inside"), w.value("where")), (0, 2))

    def test_horde_comes_to_the_bunker(self):
        w = self.built(clock__day=5, clock__night=60)
        w.shy = True
        w.aboard.add(id(w.find("Player 1", w.u["hero"])[0]))
        w.run(50)
        self.assertGreater(w.foes(), 0, "벙커 안에 있어도 밤에는 떼가 온다")

    def test_core_health_follows_people_only_when_asked(self):
        core, alone = design(MINE, ON)["options"]["core"], 3000
        for people in (1, 2, 4):
            w = self.world(people)
            w.move("den 1 inside")
            w.run(2)
            self.assertEqual([n for u, n in w.shares if u == core["unit"]], [], "보정을 안 켜면 몇 명이든 체력이 같다")
            w = self.world(people, scale__core_alone=alone)
            w.move("den 1 inside")
            w.run(2)
            got = [n for u, n in w.shares if u == core["unit"]]
            if people == 4:
                self.assertEqual(got, [])
            else:
                want = alone + (core["hp"] - alone) * (people - 1) / 3
                self.assertEqual(len(got), 1)
                self.assertAlmostEqual(got[0] / 100 * core["hp"], want, delta=core["hp"] / 100)

    def test_guards_and_the_second_way_to_win(self):
        w = self.world(2)
        g = w.d["options"]["core"]["guard"]
        w.run(30)
        self.assertEqual(w.foes("den 1"), 0, "아무도 없으면 안 나온다")
        w.move("core area")
        w.run(g["every"] + 1)
        self.assertGreaterEqual(w.foes("core guard"), sum(g["foes"].values()))
        w.run(120)
        self.assertLess(w.foes("den 1"), g["cap"] + sum(g["foes"].values()) + sum(w.d["dens"][1]["pack"]["foes"].values()))
        self.assertEqual((w.heard("core_found", "Player 1"), w.ended), (1, {}))
        w.drop(w.find(P8, w.d["options"]["core"]["unit"]))
        w.drop(w.find(P8, "Men"))
        w.run(20)
        self.assertEqual(w.ended, {"Player 1": "Victory", "Player 2": "Victory"})
        self.assertEqual((w.heard("core_win"), w.heard("win"), w.foes("den 1")), (2, 0, 0), "부순 소굴에서는 더 안 나온다")

    def test_waiting_still_wins(self):
        w = self.world(clock__timer=5)
        w.deaths[P8, w.var["ship"]] = 1
        w.move("rescue")
        w.run(10)
        self.assertEqual((w.ended, w.heard("win"), w.heard("core_win")), ({"Player 1": "Victory"}, 1, 0))

    def sight(self, w, unit):
        at = engine.SIGHT + unit
        return w.memory[(at - at % 4 - 0x0058A364) // 4] >> at % 4 * 8 & 0xFF

    def test_night_shortens_sight_and_day_brings_it_back(self):
        w = World(design(MINE, [NIGHT], clock__day=20, clock__night=20), 2)
        epd = (engine.SIGHT - 0x0058A364) // 4
        w.memory = {epd + i: 0x63636363 for i in range(12)}            # 옆 유닛의 시야는 99 로 채워 두고 안 바뀌는지 본다
        night = w.d["options"]["eud_night"]["sight"]
        for seconds, want in ((2, [7, 9, 7, 7, 9]), (20, [night] * 5), (20, [7, 9, 7, 7, 9]), (20, [night] * 5)):
            w.run(seconds)
            self.assertEqual([self.sight(w, i) for i in (0, 1, 7, 10, 34)], want)
            self.assertEqual({self.sight(w, i) for i in range(48)} - {7, 9, night}, {99})
            self.assertEqual([self.sight(w, i) for i in (2, 3, 4, 8)], [99] * 4, "골리앗과 안 적은 유닛은 그대로다")
        self.assertEqual([w.heard("eud_night_dusk", p) for p in ("Player 1", "Player 2")], [1, 1], "첫 밤에 한 번만 알린다")

    def test_night_takes_the_turret_along(self):
        d = design(MINE, [NIGHT])
        d["options"]["eud_night"]["units"] = ["hero", "goliath"]
        self.assertEqual(engine.night_memory(d, SIGHTS), [(222133, 5 << 8, 9 << 8, 0xFF << 8), (222133, 5 << 24, 8 << 24, 0xFF << 24), (222134, 5, 8, 0xFF)])

    def test_gear_is_found_and_belongs_to_the_finder(self):
        """총을 주우면 주운 사람의 공격만, 방탄복을 주우면 방어만 한 단계 오른다. 자리는 플레이어마다 46칸이다."""
        level = lambda w, player, n: (w.memory.get((0x58D2B0 + 46 * (player - 1) + n - 0x58A364) // 4, 0) >> (0x58D2B0 + 46 * (player - 1) + n) % 4 * 8) & 0xFF
        w = World(design(TOWN, [GEAR]), 3)
        w.run(1)
        for player, role in ((1, "weapon"), (2, "vest"), (2, "weapon"), (2, "weapon")):
            w.place(P12, role, f"home {player}")
            w.run(0.5)
        self.assertEqual([[level(w, p, n) for n in (7, 0)] for p in (1, 2, 3)], [[1, 0], [2, 1], [0, 0]])
        self.assertEqual(sum(w.memory.values()), sum(1 << (0x58D2B0 + 46 * (p - 1) + n) % 4 * 8 for p, n in ((1, 7), (2, 0), (2, 7), (2, 7))), "다른 자리는 안 건드린다")
        self.assertEqual((w.heard("eud_gear_got_weapon", "Player 2"), w.heard("eud_gear_got_vest"), len(w.find(P12, w.u["weapon"], "home 2"))), (2, 1, 0))
        self.assertEqual(len(w.find("Player 1", w.u["upgrader"])), 1, "둘 다 고르면 장비 건물도 있다")

    def test_gear_may_replace_the_shop(self):
        d = design(TOWN, [GEAR])
        d["options"]["eud_gear"]["bay"] = False
        w = World(d, 1)
        w.run(1)
        self.assertEqual(w.find("Player 1", w.u["upgrader"]), [])
        self.assertNotIn("weapon", design(TOWN)["units"], "안 켜면 아무것도 안 바뀐다")
        for change, word in ((lambda g: g["weapon"]["where"].update({"달나라": 1}), "없는 동네"), (lambda g: g["text"].pop("got_vest"), "got_vest"),
                             (lambda g: g["text"].update(description="좋다"), "EUD 를 쓴다고"), (lambda g: (g.pop("weapon"), g.pop("vest")), "주울 것이 없습니다"),
                             (lambda g: g["vest"].update(unit="Uraj Crystal"), "모두 보라색")):
            d = recipe.read(GEAR)
            change(d["options"]["eud_gear"])
            with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False)
                f.flush()
                with self.assertRaisesRegex(SystemExit, word):
                    quality.check_form(recipe.load(TOWN, [f.name]))

    def test_robots_may_be_found(self):
        """로봇은 상점에서 사도 되고 건물에서 만나도 된다. 설계가 고른다."""
        w = World(design(), 1)
        w.run(1)
        w.place(P12, "robot", "home 1")
        w.run(0.5)
        self.assertEqual(len(w.find("Player 1", w.u["robot"])), 1)

    def test_no_eud_unless_asked(self):
        for path, more in ((TOWN, ()), (MINE, ()), (MINE, ON)):
            self.assertNotIn("Memory", engine.Script(design(path, more), {**STATS, **SIGHTS}).build())
        a, b = (engine.Script(design(MINE, more), {**STATS, **SIGHTS}) for more in ((), [NIGHT]))
        a.build(), b.build()
        self.assertEqual(a.var, b.var, "변수 자리는 그대로다")

    def test_bad_night_is_refused(self):
        def said(change, more=(NIGHT,)):
            d, rep = recipe.load(MINE, more), quality.Report()
            change(d["options"]["eud_night"])
            stats = {**SIGHTS, **{n: {"name": n, "id": 100 + i, "sight": 8, "subunit1": 228, "ground_damage": 5, "ground_range": far}
                                  for i, (n, far) in enumerate([(d["units"][r], 160 if r == "spitter" else 15) for r in d["foes"]] + [(u, 0) for u, *_x in engine.option_units(d) if u not in SIGHTS])}}
            stats = {k: {"ground_damage": 5, "ground_range": 128, **v} for k, v in stats.items()}
            try:
                quality.check_form(d, rep)
                quality.check_option_units(d, stats, rep)
            except SystemExit as e:
                return str(e)
            return str(rep.bad)
        self.assertNotIn("선택 항목", said(lambda o: None))
        for why, change in (
                ("options.eud_night.sight = 11", lambda o: o.update(sight=11)),
                ("안 보이는 데서 쏩니다", lambda o: o.update(sight=4)),
                ("2 이상 짧아야", lambda o: o.update(sight=8)),
                ("줄지 않습니다", lambda o: o.update(sight=7)),
                ("options.eud_night.units", lambda o: o.update(units=["hero", "wolf"])),
                ("hero 를 꼭", lambda o: o.update(units=["guard"])),
                ("앞을 봐 줄 동료가 없습니다", lambda o: o["units"].append("goliath")),
                ("EUD 를 쓴다고", lambda o: o["text"].update(description="밤에 시야가 줄어듭니다.")),
                ("options.eud_night.text.dusk", lambda o: o["text"].pop("dusk"))):
            with self.subTest(why):
                self.assertIn(why, said(change))
        self.assertNotIn("선택 항목", said(lambda o: o["units"].append("goliath"), (ON[0], NIGHT)), "감시탑이 있으면 골리앗도 줄일 수 있다")

    def test_the_bunker_must_pay_off(self):
        """벙커를 써도 판 전체로 더 못 이기면 거절한다. 모의 대신 정해 둔 승률을 넣어 가르는 줄만 본다."""
        def said(gain, few=quality.FULL):
            rep = quality.Report()
            with mock.patch.object(quality, "rate", lambda *_a, build=None, stay=None, **_k: (0 if stay else 50 + gain * (build == "use"), None)), \
                    mock.patch.object(quality, "one_night", lambda *a, **_k: 100 * a[-1]):
                quality.play_build(design(MINE, ON), {}, rep, few, {3: (None, 0.2, 0)})
            return str(rep.bad), str(rep.notes)
        self.assertIn("판 전체 승률", said(quality.BUILD_HELP)[0])
        self.assertEqual(said(quality.BUILD_HELP + 1)[0], "{}")
        self.assertIn("가리지 않았습니다", said(0, 6)[1], "판 수가 적어 안 가렸으면 그렇다고 적는다")

    def test_the_party_sets_the_difficulty(self):
        """난이도는 설계가 정한 인원에서 본다. 혼자 다 져도 첫 밤만 넘기면 되고, 보정을 켰을 때만 혼자의 비율을 본다."""
        def said(alone, party, full, first=100, **sets):
            d, rep = design(**sets), quality.Report()
            def rate(d, _stats, people, _games, box=None, skill=1.0, **how):
                box = {} if box is None else box
                box.update(why=Counter(), when=Counter(), left=Counter(), whole=Counter(), money=0, broke=[], first=first)
                return (0 if how else {1: alone, d["party"]: party}.get(people, full)), None
            with mock.patch.object(quality, "rate", rate):
                quality.check_play(d, {}, rep)
            return str(rep.bad)
        self.assertEqual(said(0, 70, 100), "{}", "혼자는 지고 다 차면 늘 이겨도 된다")
        self.assertIn("첫 밤을 넘기는 판", said(0, 70, 100, first=10))
        self.assertIn("4명: 30%", said(0, 30, 70))
        self.assertIn("4명: 100%", said(0, 100, 100))
        self.assertIn("6명: 5%", said(0, 70, 5))
        self.assertIn("1명: 0%", said(0, 70, 70, scale__horde="true"))
        self.assertIn("차이는", said(50, 70, 79, scale__horde="true") + said(80, 50, 50, scale__horde="true"))

    def test_bad_options_are_refused(self):
        def said(change):
            d = recipe.load(MINE, ON)
            change(d["options"], d)
            rep = quality.Report()
            try:
                quality.check_form(d, rep)
            except SystemExit as e:
                return str(e)
            return str(rep.bad)
        self.assertNotIn("선택 항목", said(lambda o, d: None))
        for why, change in (
                ("options.bild", lambda o, d: o.update(bild=o.pop("build"))),
                ("options.build.bunker.speed", lambda o, d: o["build"]["bunker"].update(speed=3)),
                ("options.core.hp", lambda o, d: o["core"].pop("hp")),
                ("options.build.bunker.hp = 9000", lambda o, d: o["build"]["bunker"].update(hp=9000)),
                ("options.build.bunker.limit = 5", lambda o, d: o["build"]["bunker"].update(limit=5)),
                ("사람 수", lambda o, d: o["build"]["barracks"].pop()),
                ("1~4개", lambda o, d: o["build"].update(spots=[[52, 60]] * 5)),
                ("Terran SCV", lambda o, d: o["build"].update(builder="hero")),
                ("벙커에 못 탑니다", lambda o, d: d["units"].update(hero="Infested Duran")),
                ("props 나 boxes", lambda o, d: d["props"][0].update(unit=engine.BUNKER)),
                ("소굴이 없습니다", lambda o, d: o["core"].update(den="3번 갱도")),
                ("options.core.guard.foes", lambda o, d: o["core"]["guard"].update(foes={"ghost": 1})),
                ("scale.core_alone = 300", lambda o, d: d.update(scale={"core_alone": 300})),
                ("scale.loot = 0.5", lambda o, d: d.update(scale={"loot": 0.5})),
                ("party = 5", lambda o, d: d.update(party=5))):
            with self.subTest(why):
                self.assertIn(why, said(change))


class Form(unittest.TestCase):
    """맵을 만들지 않고 설계만 보고 거절하는 것."""

    def test_examples_pass(self):
        for path in (TOWN, MINE):
            quality.check_form(design(path))

    def test_bad_designs_are_refused(self):
        def edit(d, path, value):
            *up, last = path
            for k in up:
                d = d[k]
            d[last] = value
        cases = [
            ("빈 글", ("messages", "dead"), "", "글이 비었습니다"),
            ("괄호 조사", ("messages", "dead"), "해독제을(를) 사세요", "괄호 조사"),
            ("모르는 자리", ("messages", "dead"), "{돈}원", "모르는 자리"),
            ("숫자 빠짐", ("messages", "got_cash"), "돈을 주웠습니다", "빠졌습니다"),
            ("고민 없음", ("dilemmas",), ["하나"], "dilemmas"),
            ("동료 없음", ("recruits",), [], "동료"),
            ("부활이 공짜", ("revive", "cost"), 0, "부활"),
            ("너무 짧은 판", ("clock", "timer"), 15, "35~75분"),
            ("낮에 오는 구조대", ("clock", "day"), 270, "낮에 옵니다"),
            ("딱 떨어지지 않는 시계", ("clock", "timer"), 59, "5의 배수"),
            ("시계와 다른 글", ("description",), "좀비를 피해 40분을 버티세요. 1~6인 협동.", "40분 는 설계의 어느 시간과도"),
            ("시계와 다른 구조 알림", ("messages", "rescue_soon"), "2분 뒤 구조선이 옵니다. 시계 {분}:00", "2분"),
            ("시계와 다른 안내", ("messages", "night"), "{밤}번째 밤입니다. 90초를 버티세요.", "90초"),
            ("판 길이를 안 적은 목표", ("objectives",), "광장에서 구조선을 타세요.", "60분이 없습니다"),
            ("색이 같은 물건", ("units", "food"), "Zerg Vespene Gas Sac Type 1", "초록색입니다"),
            ("이름 없는 건물", ("prop_names",), {"Terran Beacon": "발판"}, "Terran Barracks.*이름이 없습니다"),
            ("이름 없는 비콘", ("prop_names",), {}, "Terran Beacon 의 이름이 없습니다"),
            ("같은 유닛에 값 두 번", ("settings",), [{"unit": "Hero", "name": "x", "hp": 1}], "두 번 적었습니다"),
            ("한쪽에서만 오는 떼", ("gates",), [[3, 3 + i] for i in range(8)], "네 방향"),
            ("구석의 구조 자리", ("rescue",), [6, 6], "가운데"),
            ("값표에 빠진 값", ("messages", "prices"), "식량 250", "값표를 꼭"),
            ("모여서 시작", ("starts",), [[20 + 3 * i, 20] for i in range(6)], "흩어"),
            ("맵에 넣은 소리", ("sounds", "pick"), ["staredit\\wav\\a.wav", 100], "스타에 원래 있는 소리"),
        ]
        for name, path, value, why in cases:
            d = design()
            edit(d, path, value)
            if name == "같은 유닛에 값 두 번":
                d["settings"][0]["unit"] = d["units"]["hero"]
            with self.subTest(name), self.assertRaisesRegex(SystemExit, why):
                quality.check_form(d)

    def test_shop_and_nights_are_checked(self):
        d = design()
        d["shop"]["items"] = [i for i in d["shop"]["items"] if "stipend" not in i["give"]]
        with self.assertRaisesRegex(SystemExit, "stipend"):
            quality.check_form(d)
        d = design()
        d["nights"].reverse()
        with self.assertRaisesRegex(SystemExit, "갈수록"):
            quality.check_form(d)

    def test_blank_and_unknown_cells_come_together(self):
        d = design()
        del d["hunger"], d["infection"]["warn"]
        d["clock"]["total"], d["players"] = 3000, "여섯"
        d["boxes"][0]["drops"] = {"food": 1}
        said = "\n".join(form.check(d))
        for word in ("hunger 가 없습니다", "infection.warn", "clock.total 는 모르는 칸", "players", "boxes[0].drops"):
            self.assertIn(word, said)

    def test_every_fault_is_told_at_once(self):
        d = design()
        d["messages"]["dead"], d["clock"]["timer"], d["rescue"] = "", 59, [6, 6]
        with self.assertRaises(SystemExit) as e:
            quality.check_form(d)
        for word in ("글이 비었습니다", "5의 배수", "가운데", "[잰 것]"):
            self.assertIn(word, str(e.exception))

    def test_copy_of_an_example_is_refused(self):
        for turn in (lambda r: r, lambda r: [x[::-1] for x in r], lambda r: r[::-1]):
            d = design()
            d["_path"], d["map"]["rows"] = "/tmp/other.json", turn(d["map"]["rows"])
            rep = quality.Report()
            quality.check_fresh(d, rep)
            said = " ".join(rep.bad.get("예시", ()))
            self.assertRegex(said, "지형이 예시 old-town")
            self.assertRegex(said, "똑같은 문장")

    def test_goals_must_be_colored(self):
        for lost in ("노랑", "초록", "빨강"):
            d = design()
            d["objectives"] = d["objectives"].replace("{%s}" % lost, "{기본}")
            with self.assertRaisesRegex(SystemExit, f"objectives 에 {lost} 이 없습니다"):
                quality.check_form(d)
        d = design()
        d["messages"]["poor"] = "{회색}돈이 부족합니다. {값}원이 필요합니다."
        with self.assertRaisesRegex(SystemExit, "모르는 자리가 있습니다.*회색"):
            quality.check_form(d)

    def test_triggers_the_game_ignores_are_refused(self):
        d, stats = design(), {u: {"staredit_avail": 0 if UNBORN.search(u) else 2} for u in ("Terran Marine", "Mineral Cluster Type 1", "Gerard DuGalle (BattleCruiser)")}
        quality.check_triggers(d, stats, 'Create Unit("Player 8", "Terran Marine", 1, "a");Set Deaths("Current Player", "Cave", Add, 1);')
        for line, word in (('Create Unit("Player 12", "Terran Marine", 1, "a")', "Player 12 로"), ('Create Unit("Player 8", "Mineral Cluster Type 1", 1, "a")', "못 만드는 유닛"),
                           ('Create Unit with Properties("Player 1", "Gerard DuGalle (BattleCruiser)", 1, "a", 1)', "못 만드는 유닛"),
                           ('Set Deaths("Player 9", "Cave", Add, 1)', "Player 9 의 Set Deaths")):
            with self.assertRaisesRegex(SystemExit, word):
                quality.check_triggers(d, stats, line)
        four = design(MINE)
        with self.assertRaisesRegex(SystemExit, "Player 5 의 Set Deaths"):              # 4인 맵의 안 쓰는 자리
            quality.check_triggers(four, stats, 'Set Deaths("Player 5", "Cave", Add, 1)')

    def test_stash_is_out_of_reach(self):
        """창고는 아무도 못 들어가는 땅에, 거리에서 떨어져 잡힌다. 그런 땅이 없으면 거절한다."""
        class Land:
            w = h = 40

            def __init__(self, rooms):
                self.open = [[any(a <= x < c and b <= y < e for a, b, c, e in rooms) for x in range(40)] for y in range(40)]
                self.mini = [[self.open[y // 4][x // 4] for x in range(160)] for y in range(160)]
        d, at = design(), [5, 5]
        for k in ("starts", "gates", "boxes", "props", "dens", "locations", "extra_units"):
            d[k] = []
        d["starts"], d["rescue"], d["map"]["street"] = [at], at, [0, 0, 40, 30]
        d["shop"].update(lobby=at, revive=at, items=[], desks=[])
        d["boxes"] = [{"unit": "a", "at": at, "drop": {"cash": 5, "food": 4}}]
        got = quality.stash(d, Land([(1, 1, 12, 12), (14, 2, 18, 8), (28, 2, 34, 8), (28, 32, 32, 36)]))
        self.assertEqual(Counter(role for role, _at in got), {"cash": 5, "food": 4})
        self.assertEqual(len({p for _role, p in got}), 9)
        self.assertTrue(all(28 <= x < 32 and 32 <= y < 36 for _role, (x, y) in got), "거리 바깥이 먼저다")
        got = quality.stash(d, Land([(1, 1, 12, 12), (14, 2, 18, 8), (28, 2, 34, 8)]))
        self.assertTrue(all(28 <= x < 34 and 2 <= y < 8 for _role, (x, y) in got), "바깥에 없으면 먼 데다")
        for rooms in ([(1, 1, 38, 38)], [(1, 1, 12, 12), (13, 2, 16, 8)], [(1, 1, 12, 12), (12, 3, 28, 4), (28, 2, 34, 8)]):     # 다 닿는다, 너무 가깝다, 이어졌다
            with self.assertRaisesRegex(SystemExit, "미리 놓아 둘 데가 없습니다"):
                quality.stash(d, Land(rooms))

    def test_bad_rooms_are_told(self):
        for change, word in (
                (lambda m: m.pop("rooms"), "map.rooms 가 없습니다"),
                (lambda m: m["rooms"][0].update(box=[1, 4, 10, 9]), "짝수여야"),
                (lambda m: m["rooms"][1].update(box=[8, 4, 10, 9]), "겹칩니다"),
                (lambda m: m["rooms"][0].update(doors=[["n", 8]]), "벽을 벗어납니다"),
                (lambda m: m["rooms"][0].update(floor="Snow"), "바닥 Snow 은 타일셋 0 에 없습니다"),
                (lambda m: m["city"].pop("locked"), "map.city 에 locked 을 적으세요"),
                (lambda m: m["doors"].pop("wide"), "map.doors.wide 에"),
                (lambda m: m["doors"].update(hp=100), "40~100%"),
                (lambda m: m["flat"].update({"=": "Snow"}), "map.flat 의 = = Snow"),
                (lambda m: m.update(tileset=1, flat={}), "벽으로 쓸 건물 지형이 없습니다")):
            d = design()
            change(d["map"])
            with self.assertRaisesRegex(SystemExit, word):
                quality.check_form(d)

    def test_furniture_leaves_the_way_open(self):
        d = recipe.load(TOWN)
        want = sum(recipe.read(TOWN)["map"]["furniture"].values())
        names = set(recipe.read(TOWN)["map"]["furniture"])
        placed = [x for x in d["props"] if x["unit"] in names]
        self.assertGreater(len(placed), 0.8 * want)
        self.assertEqual(d["props"], recipe.load(TOWN)["props"], "같은 설계는 같은 자리에 놓인다")
        foot = {(x["at"][0] - i, x["at"][1] - j) for x in placed for i in (0, 1) for j in (0, 1)}
        self.assertEqual(len(foot), 4 * len(placed))
        for x in placed:                                       # 부속 건물의 몸은 왼쪽으로 튀어나온다. 벽이나 다른 가구에 닿으면 게임이 못 놓는다
            left = {(x["at"][0] - 2, x["at"][1] - j) for j in (0, 1)}
            self.assertFalse(left & foot, x)
            self.assertTrue(any(left <= rooms.inside(r) for r in d["map"]["rooms"]), x)
        for r in d["map"]["rooms"]:
            if r["box"][1] < 96:
                self.assertTrue(rooms.whole(rooms.inside(r) - foot), r)
                for door in r["doors"]:
                    x, y, w, h = rooms.door_cells(r, door)
                    self.assertFalse(foot & {(i, j) for i in range(x, x + w) for j in range(y - 1, y + h + 1)}, (r, door))

    def test_format_page_matches_the_table(self):
        with open(os.path.join(HERE, "FORMAT.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), form.table(), "python3 form.py > FORMAT.md 로 다시 쓰세요")

    def test_no_design_shows_the_guide(self):
        with self.assertRaisesRegex(SystemExit, "정해진 맵을 만들지 않습니다"):
            recipe.main(["x.scx"])


class Words(unittest.TestCase):
    """트리거에 나오는 글은 모두 설계에서 와야 한다."""

    MARK = "@@"

    def marked(self, path, more=()):
        d = design(path, more)
        def mark(v):
            return self.MARK + v
        for key in ("title", "description", "objectives", "leaderboard"):
            d[key] = mark(d[key])
        for key in ("messages", "names", "forces"):
            d[key] = {k: mark(v) for k, v in d[key].items()}
        d["briefing"] = [mark(v) for v in d["briefing"]]
        for x in d["shop"]["items"]:
            x["bought"] = mark(x["bought"])
        for x in d["dens"]:
            x["name"] = mark(x["name"])
        for x in d["nights"]:
            if "warn" in x:
                x["warn"] = mark(x["warn"])
        return d

    def test_every_word_comes_from_the_design(self):
        for path in (TOWN, MINE):
            text = engine.Script(self.marked(path), STATS).build()
            korean = [s for s in re.findall(r'"((?:[^"\\]|\\.)*)"', text) if re.search("[가-힣]", s)]
            self.assertGreater(len(korean), 40)
            self.assertEqual([s for s in korean if self.MARK not in s], [])

    def test_colors_are_safe_and_no_eud(self):
        for path in (TOWN, MINE):
            text = engine.Script(design(path), STATS).build()
            self.assertLessEqual(set(re.findall(r"\\x([0-9A-F]{2})", text)), {"02", "03", "04", "05", "06", "07", "11"})
            self.assertNotRegex(text, "EUD|Memory")

    def test_two_examples_share_nothing(self):
        a, b = design(TOWN), design(MINE)
        words = lambda d: {re.sub(r"\{[^}]*\}", "", t).strip() for _w, t in quality.texts(d) if len(t) > 6}
        self.assertEqual(words(a) & words(b), set())
        self.assertNotEqual(a["units"]["hero"], b["units"]["hero"])
        self.assertNotEqual(a["map"]["tileset"], b["map"]["tileset"])
        same = sum(x == y for r, q in zip(a["map"]["rows"], b["map"]["rows"]) for x, y in zip(r, q))
        self.assertLess(same, 0.5 * 64 * 64)


SHORT = dict(clock__day=8, clock__night=8, clock__timer=1, clock__soon=0.5)


class Flow(unittest.TestCase):
    def world(self, path=TOWN, people=1, extra="", **sets):
        w = World(design(path, **sets), people, extra)
        w.run(0.5)
        return w

    def test_start(self):
        w = self.world(people=2)
        s = w.d["start"]
        self.assertEqual((w.alive(), w.alive("Player 2"), w.alive("Player 3")), (1, 1, 0))
        self.assertEqual([w.money["Player 1", k] for k in ("ore", "gas")], [s["money"], s["ammo"]])
        self.assertEqual(len(w.find("Player 1", w.u["upgrader"])), 1)
        self.assertEqual(w.friend["Player 1", P8], "Enemy")
        self.assertAlmostEqual(w.timer, 60 * w.d["clock"]["timer"], delta=2)
        w.run(40)
        self.assertEqual(w.heard("prices", "Player 1"), 1, "비콘에는 글자가 없으니 값표를 알려 준다")

    def test_goods_stay_and_only_the_asked_scale_shrinks_what_you_get(self):
        """보정을 안 켜면 몇 명이 하든 동료 수와 줍는 양이 같다. scale.loot 을 켜면 빈자리만큼 준다. 어느 쪽이든 놓인 물건은 안 사라진다."""
        for people, loot in ((n, x) for n in range(1, 7) for x in (0, 0.14)):
            w = World(design(**({"scale__loot": loot} if loot else {})), people)
            goods = [w.u[k] for k in engine.ITEMS]
            helpers = [w.u[r] for r in w.d["recruits"]]
            w.units += [[P12, u, 5, 5] for u in goods for _ in range(20)] + [[P12, u, 5, 5] for u in helpers for _ in range(5)]
            w.cycle()
            left, lying = [len(w.find(P12, u)) for u in helpers], [20 + quality.stock(w.d).count(k) for k in engine.ITEMS]     # 거리에 스무 개씩, 나머지는 창고
            self.assertEqual(left, [5 - round(5 * loot * (6 - people))] * len(helpers))
            w.run(60)
            self.assertEqual([len(w.find(P12, u)) for u in goods], lying, "놓인 물건이 저절로 사라지면 안 된다")
            self.assertEqual([len(w.find(P12, u)) for u in helpers], left, "첫 바퀴가 지난 뒤에 동료가 사라지면 안 된다")
            before = w.money["Player 1", "ore"]
            w.place(P12, "cash", "home 1")
            w.run(0.5)
            self.assertEqual(w.money["Player 1", "ore"] - before, engine.portion(w.d, w.d["pickups"]["cash"][0], 6 - people))
            if not loot:
                self.assertEqual(w.money["Player 1", "ore"] - before, w.d["pickups"]["cash"][0])
            self.assertIn("Player 1", [who for who, _t in w.said])

    def test_pick_up(self):
        w = self.world()
        before = [w.money["Player 1", k] for k in ("ore", "gas", "Custom")]
        for role in ("cash", "ammo", "food", "heal"):
            w.place(P12, role, "home 1")
        w.run(0.5)
        first = [engine.portion(w.d, w.d["pickups"][k][0], 5) for k in ("cash", "ammo", "food")]
        got = [w.money["Player 1", k] - b for k, b in zip(("ore", "gas", "Custom"), before)]
        self.assertEqual(got[:2], first[:2])
        self.assertAlmostEqual(got[2], first[2], delta=2)
        self.assertEqual(w.healed, 1)
        self.assertEqual(len(w.find(P12, "Any unit", "home 1")), 0)

    def test_recruit_joins(self):
        w = self.world()
        role = w.d["recruits"][0]
        w.place(P12, role, "home 1")
        w.run(0.5)
        self.assertEqual(len(w.find("Player 1", w.u[role])), 1)

    def test_box_drops_goods(self):
        """상자마다 적은 물건이 적은 수만큼 나와서 주워진다. 돈과 탄약은 트리거로 못 만드는 유닛이라 미리 놓은 것이 와야 한다."""
        for path, more in ((TOWN, ()), (MINE, ()), (MINE, ON), (MINE, [NIGHT])):
            w = World(design(path, more), 2)
            w.run(5)
            boxes = [(k, x) for k, x in enumerate(w.d["boxes"]) if x["drop"]]
            for n, (k, x) in enumerate(boxes):
                w.place(P8, w.d["foes"][0], f"box {k}")                          # 마침 상자 곁에 있던 진짜 적
                foes, before = Counter(u[1] for u in w.find(P8, "Any unit")), len(w.units)
                w.drop(w.find(P12, x["unit"], f"box {k}"))
                w.run(0.5)
                self.assertEqual(Counter(u[1] for u in w.find(P12, "Any unit", f"box {k}")), Counter({w.u[r]: c for r, c in x["drop"].items()}), (path, k))
                self.assertEqual(Counter(u[1] for u in w.find(P8, "Any unit")), foes, "컴퓨터의 유닛은 늘지도 줄지도 않는다")
                self.assertEqual(len(w.units), before - 1)
                self.assertFalse(w.find("Player 7", w.u["cash"], f"box {k}"))
                w.drop(w.find(P8, "Any unit", f"box {k}"))
                w.move(f"box {k}", "Player 1" if n % 2 else "Player 2")
                w.run(1)
                self.assertFalse([u for u in w.find(P12, "Any unit", f"box {k}") if u[1] != w.u["cure"]], "나온 것을 주울 수 있다")
                w.move("home 1", "Player 1" if n % 2 else "Player 2")
            self.assertFalse([u for role, _at in w.d["_stash"] for u in w.find(P12, w.u[role], "stash")], "남거나 모자라지 않는다")

    def test_nothing_is_kept_where_the_game_ignores_it(self):
        """P9~P12 와 안 쓰는 자리에는 값도 안 적고 유닛도 안 만든다. 못 만드는 유닛을 만들지도 않는다."""
        for path, more in ((TOWN, ()), (MINE, ()), (MINE, ON), (MINE, [NIGHT])):
            d = design(path, more)
            text = engine.Script(d, {**STATS, **SIGHTS}).build()
            may = {"Current Player", "Player 7", P8, *[f"Player {i + 1}" for i in range(d["players"])]}
            self.assertLessEqual(set(re.findall(r'(?:Create Unit|Set Deaths)\("([^"]+)"', text)), may)
            self.assertEqual([u for u in re.findall(r'Create Unit\("[^"]+", "([^"]+)"', text) if UNBORN.search(u)], [])

    def test_people_may_leave(self):
        """도중에 나간 사람을 기다리지도, 쫓지도 않는다. 남은 사람끼리 이기고 진다."""
        for path, more in ((TOWN, ()), (MINE, ()), (MINE, ON)):
            for people, gone in ((2, ["Player 1"]), (3, ["Player 2"]), (4, ["Player 1", "Player 4"])):
                for end in ("Victory", "Defeat"):
                    w = World(design(path, more, clock__day=20, clock__night=20, hunger=5), people)
                    w.run(12)
                    for who in gone:
                        w.leave(who)
                    w.run(1)
                    w.orders, since = [], w.clock
                    self.assertTrue(w.run(30, lambda: w.foes() > 0), "남은 사람에게는 밤마다 떼가 온다")
                    w.run(40)
                    aims = {loc for t, loc in w.orders if t > since}
                    self.assertFalse(aims & {f"body {who[-1]}" for who in gone}, "나간 사람 자리로는 안 간다")
                    for who in w.people:
                        if end == "Defeat":
                            w.drop(w.find(who, w.u["hero"]))
                    if end == "Victory":
                        w.timer = 0
                        w.run(1)
                        for who in w.people:
                            w.move("rescue", who)
                    w.run(w.d["revive"]["grace"] + 2)
                    self.assertEqual(w.ended, {who: end for who in w.people}, (path, people, gone, end))

    def test_any_seat_will_do(self):
        """앞자리가 비어도 된다. 혼자 P3 에 앉거나 P2 와 P4 만 앉아도 떼가 오고, 이기고 진다."""
        for path, more in ((TOWN, ()), (MINE, ()), (MINE, ON)):
            for seats in (["Player 3"], ["Player 2", "Player 4"]):
                for end in ("Victory", "Defeat"):
                    d = design(path, more, clock__day=20, clock__night=20, hunger=5)
                    w = World(d, 0)
                    w.people = list(seats)
                    w.run(12)
                    self.assertEqual([w.alive(f"Player {i + 1}") for i in range(d["players"])], [int(f"Player {i + 1}" in seats) for i in range(d["players"])])
                    self.assertEqual(w.value("absent", P8), d["players"] - len(seats))
                    self.assertFalse(w.ended)
                    self.assertTrue(w.run(30, lambda: w.foes() > 0))
                    if end == "Victory":
                        w.timer = 0
                        w.run(1)
                    for who in seats:
                        w.move("rescue", who) if end == "Victory" else w.drop(w.find(who, w.u["hero"]))
                    w.run(d["revive"]["grace"] + 2)
                    self.assertEqual(w.ended, {who: end for who in seats}, (path, seats, end))

    def test_prices_are_seen_at_the_shop(self):
        """사기 전에 값을 안다. 대기실을 나서면 값표가, 비콘 곁에서는 그 물건의 값이 한 번씩 뜬다. 살 때 빠지는 돈과 같다."""
        for path in (TOWN, MINE):
            w = self.world(path=path)
            tags = lambda: [s for who, s in w.said if "#price_tag#" in s or "#revive_tag#" in s]
            w.run(3)
            self.assertEqual((w.heard("prices"), tags()), (0, []))
            w.move("clinic", role="shopper")
            for u in w.find("Player 1", w.u["shopper"]):
                u[3] -= 50                                         # 비콘에 올라서지는 않고 곁에만
            w.run(3)
            self.assertEqual((w.heard("prices"), len(tags())), (1, 1))
            for k, item in enumerate(w.d["shop"]["items"], 1):
                w.money["Player 1", "ore"], before = 5000, len(tags())
                w.move(f"look {k}", role="shopper")
                for u in w.find("Player 1", w.u["shopper"]):
                    u[3] -= 50
                w.run(2)
                self.assertEqual(len(tags()), before + 1, item["key"])
                self.assertIn(engine.plain(item["label"]), tags()[-1])
                self.assertIn(str(item["cost"]), tags()[-1])
                self.assertEqual(w.money["Player 1", "ore"], 5000, "곁에 간 것만으로는 안 사진다")
            self.assertLessEqual(w.heard("prices"), 2, "값표를 자꾸 되풀이하지 않는다")

    def test_ammo(self):
        w = self.world()
        w.money["Player 1", "Kills"] = 100
        w.run(0.2)
        self.assertEqual(w.money["Player 1", "gas"], w.d["start"]["ammo"] - 1, "한 마리에 하나씩 준다")
        w.money["Player 1", "gas"] = 0
        w.run(0.2)
        self.assertEqual(w.friend["Player 1", P8], "Ally", "탄약이 없으면 못 쏜다")
        w.money["Player 1", "gas"] = 5
        w.run(0.2)
        self.assertEqual(w.friend["Player 1", P8], "Enemy")

    def test_hunger(self):
        w = self.world()
        w.run(10)
        self.assertAlmostEqual(w.d["start"]["food"] - w.money["Player 1", "Custom"], 10.5 / w.d["hunger"], delta=2)
        w.money["Player 1", "Custom"] = 0
        w.run(0.5)
        self.assertEqual((w.alive(), w.heard("starved")), (0, 1))

    def test_infection_kills_unless_cured(self):
        for cured in (True, False):
            w = self.world()
            rule = w.d["infection"]
            w.place(P8, w.d["biters"][0], "home 1")
            w.run(rule["contact"] + 0.5)
            self.assertEqual(w.heard("infected"), 1)
            w.drop(w.find(P8, "Any unit"))
            if cured:
                w.place(P12, "cure", "home 1")
            w.run(rule["time"] + 1)
            self.assertEqual(w.alive(), int(cured))
            self.assertEqual(len(w.find(P8, w.u[w.d["final_form"]])), int(not cured))

    def test_revive_is_free_once(self):
        w = self.world(people=2)
        for turn, money in enumerate((0, 0, w.d["revive"]["cost"])):
            w.drop(w.find("Player 1", w.u["hero"]))
            w.run(0.3)
            w.money["Player 1", "ore"] = money
            w.move("clinic", role="shopper")
            w.run(0.3)
            self.assertEqual(w.alive(), int(turn != 1), turn)
            self.assertEqual(len(w.find("Player 1", w.u["shopper"], "lobby")), 1, "점원은 늘 돌아온다")
        self.assertEqual(w.money["Player 1", "ore"], 0)
        self.assertEqual(w.heard("poor"), 1)

    def test_shop(self):
        w = self.world(MINE)
        for k, item in enumerate(w.d["shop"]["items"]):
            with self.subTest(item["key"]):
                w.money["Player 1", "ore"] = item["cost"] - 1
                if "cure" in item["give"]:
                    w.deaths["Player 1", w.var["sick"]] = 600
                said = w.heard("poor")
                w.move(f"shop {k}", role="shopper")
                w.run(0.2)
                self.assertEqual(w.heard("poor"), said + 1)
                w.money["Player 1", "ore"] = item["cost"]
                w.move(f"shop {k}", role="shopper")
                w.run(0.2)
                self.assertEqual(w.money["Player 1", "ore"], 0)
                for role, n in item["give"].items():
                    if role in ("mine", "robot"):
                        self.assertEqual(len(w.find("Player 1", w.u[role], "home 1")), n)
        self.assertEqual((w.value("sick"), w.value("stipend")), (0, 1))
        k = next(i for i, x in enumerate(w.d["shop"]["items"]) if x.get("limit"))
        w.money["Player 1", "ore"] = 9000
        w.move(f"shop {k}", role="shopper")
        w.run(0.2)
        self.assertEqual((w.money["Player 1", "ore"], w.heard("sold_out")), (9000, 1))

    def test_stipend(self):
        w = self.world(stipend__every=5)
        w.deaths["Player 1", w.var["stipend"]] = 2
        w.money["Player 1", "ore"] = 0
        w.run(10.2)
        self.assertEqual(w.money["Player 1", "ore"], 2 * 2 * w.d["stipend"]["amount"])

    def test_dens(self):
        w = self.world()
        w.move("den 0 door")
        w.run(w.d["dens"][0]["pack"]["every"] + 0.5)
        self.assertEqual(len(w.find("Player 1", w.u["hero"], "den 0")), 1)
        self.assertGreater(w.foes("den 0"), 0)
        w.move("den 0 exit")
        w.run(0.2)
        self.assertEqual(len(w.find("Player 1", w.u["hero"], "outside")), 1)

    def test_night_is_the_same_for_any_number_and_dawn_clears(self):
        """떼는 몇 명이 하든 party 명 몫이다. scale.horde 를 켰을 때만 살아 있는 사람 수를 따라간다."""
        seen, party = [], design()["party"]
        for people, more in ((1, {}), (3, {}), (6, {}), (1, {"scale.horde": "true"}), (3, {"scale.horde": "true"})):
            w = self.world(people=people, **{**SHORT, "clock.night": 90, "clock.timer": 5, **more})
            self.assertEqual(w.foes(), 0, "첫 낮은 안전하다")
            w.run(8 + 88)
            seen.append(w.foes())
            w.place(P8, w.d["foes"][0], "den 0")
            w.run(3)
            self.assertEqual((w.foes(), w.foes("den 0")), (0, 1), "아침에는 거리의 적만 죽는다")
        cap = w.d["nights"][0]["cap"]
        for got, share in zip(seen, (party, party, party, 1, 3)):
            self.assertGreaterEqual(got, share * cap)
            self.assertLess(got, share * cap + 12)

    def test_a_den_is_the_same_for_any_number(self):
        """소굴에서 적이 나오는 빠르기도 몇 명이 들어가 있든 같다."""
        seen = []
        for people in (1, 3):
            w = self.world(people=people, **{"dens.0.pack.cap": 60})
            for who in w.people:
                w.move("den 0 inside", who)
            w.run(40)
            seen.append(w.foes("den 0"))
        self.assertGreater(seen[0], 0)
        self.assertEqual(seen[0], seen[1])

    def test_escape_together(self):
        """둘 가운데 한 명이 죽어 있어도, 남은 사람이 타면 함께 이긴다."""
        for path in (TOWN, MINE):
            w = self.world(path, people=2, **SHORT)
            self.assertTrue(w.run(70, lambda: w.value("ship", P8)))
            w.run(0.3)
            self.assertAlmostEqual(w.clock, 60, delta=2, msg="화면 시계가 0이 되면 온다")
            self.assertEqual(w.heard("rescue_soon", "Player 1"), 1)
            self.assertEqual(len(w.find("Player 7", w.u["rescue"], "rescue")), 1)
            w.drop(w.find("Player 2", w.u["hero"]))
            w.run(1)
            self.assertEqual(w.ended, {})
            w.move("rescue")
            w.run(1)
            self.assertEqual(w.ended, {"Player 1": "Victory", "Player 2": "Victory"})

    def test_everyone_dead(self):
        for back in (True, False):
            w = self.world()
            w.run(16)
            w.drop(w.find("Player 1", w.u["hero"]))
            w.run(w.d["revive"]["grace"] / 2)
            self.assertEqual((w.ended, w.heard("all_dead")), ({}, 1))
            if back:
                w.move("clinic", role="shopper")
            w.run(w.d["revive"]["grace"])
            self.assertEqual(w.ended, {} if back else {"Player 1": "Defeat"})

    def test_extra_triggers(self):
        with open(os.path.join(EX, "extra-bonus.txt"), encoding="utf-8") as f:
            extra = f.read()
        w = self.world(MINE, extra=extra, **{**SHORT, "clock.timer": 4})
        start = w.money["Player 1", "ore"]
        self.assertFalse(w.run(45, lambda: w.money["Player 1", "ore"] > start), "셋째 밤이 지나기 전에는 안 준다")
        self.assertTrue(w.run(8, lambda: w.money["Player 1", "ore"] == start + 500))
        w.run(5)
        self.assertEqual(w.money["Player 1", "ore"], start + 500, "한 번만 준다")
        with self.assertRaisesRegex(SystemExit, "하이퍼"):
            recipe.fill_tokens('Trigger("Player 8"){\nActions:\n\tWait(100);\n}', w.d, w.var)


@unittest.skipUnless(os.environ.get("SPLASH_CLI") and os.environ.get("SC_INSTALL"), "SPLASH_CLI 와 SC_INSTALL 이 있어야 한다")
class Maps(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def make(self, path, *more, games="12"):
        out = os.path.join(self.tmp.name, "made.scx")
        r = subprocess.run([sys.executable, os.path.join(HERE, "recipe.py"), "--design", path, out, *more],
                           capture_output=True, text=True, env={**os.environ, "ZOMBIE_GAMES": games})
        self.assertEqual(os.path.exists(out), r.returncode == 0, "거절했으면 파일이 없어야 한다")
        return r.returncode, r.stdout + r.stderr

    def spoil(self, change):
        d = recipe.load(TOWN)
        change(d)
        path = os.path.join(self.tmp.name, "spoiled.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        return path

    def refused(self, why, path, *more, games="12"):
        code, said = self.make(path, *more, "--check", games=games)
        self.assertNotEqual(code, 0, said)
        self.assertRegex(said, why)

    def test_cut_road(self):
        def wall(d):
            d["props"], d["boxes"] = [], [x for x in d["boxes"] if not 50 < x["at"][0] < 74]   # 건물 자리 탓에 거절되지 않게
            d["map"]["rows"] = [r[:34] + "##" + r[36:] if i < 48 else r for i, r in enumerate(d["map"]["rows"])]
        self.refused("걸어갈 수 없습니다", self.spoil(wall))

    def test_rejection_shows_numbers_and_keeps_the_land(self):
        def bad(d):
            d["areas"][0]["items"]["cash"], d["props"][0]["at"] = 400, d["rescue"]
        path = self.spoil(bad)
        code, said = self.make(path, "--keep-rejected", games="6")
        self.assertNotEqual(code, 0)
        for word in (r"\[물자\]", r"\[자리\]", r"\[잰 것\]", "모의 익숙한 사람", "막힌 땅"):
            self.assertRegex(said, word)
        self.assertEqual([f for f in os.listdir(self.tmp.name) if f.endswith(".scx")], ["made.쓰지마세요.scx"])

    def test_narrow_road(self):
        def thin(d):
            d["props"], d["boxes"] = [], [x for x in d["boxes"] if not 50 < x["at"][0] < 74]
            d["map"]["rows"] = [r[:34] + ("##" if i != 26 else r[34:36]) + r[36:] if i < 48 else r for i, r in enumerate(d["map"]["rows"])]
        self.refused("타일보다 좁습니다", self.spoil(thin), games="6")

    def test_empty_field(self):
        def field(d):
            d["map"]["rows"] = ["=" * 64 if i < 48 else r for i, r in enumerate(d["map"]["rows"])]
            d["map"]["rooms"] = [r for r in d["map"]["rooms"] if r["box"][1] >= 80]
        code, said = self.make(self.spoil(field), "--check", games="6")
        self.assertNotEqual(code, 0)
        for word in ("비어 있습니다", "방이 1?[0-9]개입니다. 설계", "트인 땅이 거리의 [0-9]+% 입니다. 설계"):
            self.assertRegex(said, word)

    def test_shut_rooms(self):
        def shut(d):
            for r in d["map"]["rooms"][:3]:
                r["doors"] = []
            for r in d["map"]["rooms"][3:]:
                r["doors"] = [[*o[:2], "open"] for o in r["doors"]]
            d["boxes"], d["props"] = [x for x in d["boxes"] if x["at"][1] > 24], []
        code, said = self.make(self.spoil(shut), "--check", games="6")
        self.assertNotEqual(code, 0)
        for word in ("들어갈 수 없는 방이 있습니다: 북쪽 집 1", "부숴야 들어가는 방이 [0-9]% 입니다. 설계"):
            self.assertRegex(said, word)

    def test_walls_hold_and_doors_open(self):
        """방은 벽으로 다 막히고 문으로만 드나든다. 타일셋 다섯에서 실제 타일로 본다."""
        for tileset, floor, step in ((0, "Mud", "Grass"), (4, "Dirt", "Jungle"), (5, "Dirt", "Dried Mud"), (6, "Dirt", "Snow"), (7, "Dirt", "Mud")):
            c = engine.scmap.Cli(os.path.join(self.tmp.name, f"r{tileset}.scx"))
            c.run("new", c.path, "64", "64", str(tileset), "--install", c.install, "--terrain", "2")
            boxes = [([4, 4, 10, 9], []), ([20, 4, 10, 9], [["n", 3]]), ([36, 4, 10, 9], [["s", 4]]), ([4, 20, 10, 9], [["w", 3]]), ([20, 20, 10, 9], [["e", 2]])]
            d = {"units": {}, "map": {"tileset": tileset, "size": [64, 64], "rows": ["-" * 32] * 32, "flat": {"-": step}, "floor": floor, "step": step, "seed": 3, "street": [0, 0, 64, 64],
                                      "doors": {"wide": "a", "side": "b"}, "rooms": [{"box": b, "doors": o} for b, o in boxes]}}
            self.assertEqual(rooms.faults(d), [])
            rooms.Painter(c, d).paint()
            grid = engine.scmap.walk_grid(c, tileset, 0, 0, 64, 64)
            for box, doors in boxes:
                way = engine.scmap.walk_reachable(grid, (4 * 60 + 1, 4 * 60 + 1), (4 * (box[0] + 4) + 1, 4 * (box[1] + 3) + 1))
                self.assertEqual(way, bool(doors), (tileset, box, doors))

    def test_units_that_cannot_stand_are_refused(self):
        """걷는 유닛과 물건의 몸이 벽에 닿으면 게임이 시작하자마자 "놓을 수 없다" 고 알린다. 건물은 벽에 닿아도 그대로 선다."""
        d = recipe.load(TOWN)
        b = recipe.Builder(os.path.join(self.tmp.name, "fit.scx"), d)
        b.terrain()
        x, y, _w, _h = d["map"]["rooms"][0]["box"]
        b.raw("Terran Physics Lab", (x + 2, y + 4), 12, 0, 0)          # 부속 건물의 몸은 왼쪽 벽에 닿지만 건물은 자리를 안 본다
        b.raw("Mineral Cluster Type 2", (x + 5, y + 5), 12, 0, 0)
        b.raw("Terran Marine", (x + 5, y + 5), 12, 0, 0)               # 물건과 겹친 사람은 옆 빈 자리로 옮겨진다
        quality.check_fit(d, b)
        for unit in ("Mineral Cluster Type 2", "Terran Marine"):
            b.raw(unit, (x, y + 6), 12, 0, 0)                          # 벽 속
            with self.assertRaisesRegex(SystemExit, unit + r" .*벽이나 맵 끝에 닿습니다"):
                quality.check_fit(d, b)
            b.c.edit("unit", "remove", b.c.path, "3")

    def test_the_design_picks_the_city(self):
        """문이 다 열린 마을도, 큰 터가 있는 도시도 설계가 그렇게 적으면 된다."""
        def loose(d):
            for r in d["map"]["rooms"]:
                r["doors"] = [[*o[:2], "open"] for o in r["doors"]]
            d["map"]["city"] = {"rooms": 20, "locked": 0, "open": 1, "indoors": 0.1}
        _code, said = self.make(self.spoil(loose), "--check", games="6")
        self.assertNotIn("[방]", said)
        self.assertIn("문을 부숴야 들어가는 방 0개", said)

    def test_doors_are_saved(self):
        code, said = self.make(TOWN, games="30")
        self.assertEqual(code, 0, said)
        c, d = engine.scmap.Cli(os.path.join(self.tmp.name, "made.scx")), recipe.load(TOWN)
        spots = {tuple(at) for _u, at in rooms.doors(d)}
        saved = [u for u in c.units() if u["type_name"] == d["map"]["doors"]["wide"] and u["owner"] == 12]
        self.assertEqual({(u["x"] // 32, u["y"] // 32) for u in saved}, spots)
        unit = quality.compare_maps.load(c.path)["UNIT"]
        full = {(unit[o + 14] & 2, unit[o + 17]) for o in range(0, len(unit), 36) if unit[o + 8] == 109 and unit[o + 16] == 11}      # 체력을 쓴다는 표시, 체력 %
        self.assertEqual(full, {(2, round(100 * d["map"]["doors"]["hp"] / d["stats"]["barricade"]["hp"]))}, "새로 짓는 바리케이드보다 약한 문이다")
        ore = {(u["x"] // 32, u["y"] // 32): u["index"] for u in c.units() if u["type_name"] == engine.PRICE}
        amount = {o // 36: int.from_bytes(unit[o + 20:o + 24], "little") for o in range(0, len(unit), 36)}
        self.assertEqual({at: amount[i] for at, i in ore.items()}, {tuple(at): cost for at, cost in quality.price_spots(d)}, "비콘 아래 미네랄의 양이 값이다")
        home, items = rooms.indoors(d), {d["units"][k] for k in engine.ITEMS}
        street = [u for u in c.units() if u["type_name"] in items and u["owner"] == 12 and u["y"] < 96 * 32]
        within = sum((u["x"] // 32, u["y"] // 32) in home for u in street)
        self.assertGreater(within, 0.6 * len(street), "물자의 대부분은 방 안에 있다")

    def test_too_easy(self):
        self.refused("가 탈출합니다|이깁니다", TOWN, "--set", "stats.hero.hp=3000")

    def test_too_hard(self):
        self.refused("만 탈출합니다", TOWN, "--horde", "1.6")

    def test_wrong_units(self):
        self.refused("걸어 다니며", TOWN, "--unit", "hero=Terran Wraith")
        self.refused("브루들링", TOWN, "--unit", "dog=Zerg Broodling")

    def test_tech_table_uses_real_names(self):
        c = engine.scmap.Cli(os.path.join(self.tmp.name, "x.scx"))
        real = {v["name"] for v in json.loads(c.run("unit-stats", c.install, "--json")).values()}
        self.assertLessEqual(set(recipe.FREE) | set(recipe.LEARN), real, "이름이 틀리면 기술이 조용히 막힌다")

    def test_options_on(self):
        code, said = self.make(MINE, "--add", ON[0], "--add", ON[1], games="30")
        self.assertEqual(code, 0, said)
        for word in ("모의 건설 익숙한 사람 3명", "벙커만 지키기", "모의 소굴 익숙한 사람 3명", "공격을 안 올리고"):
            self.assertIn(word, said)
        c, d = engine.scmap.Cli(os.path.join(self.tmp.name, "made.scx")), recipe.load(MINE, ON)
        quality.check_saved(d, c)
        have = Counter((u["owner"], u["type_name"]) for u in c.units())
        self.assertEqual([have[7, engine.BARRACKS], have[8, d["options"]["core"]["unit"]], have[12, d["options"]["build"]["item"]["unit"]]], [4, 1, 2])
        d["options"]["core"]["hp"] = 7000
        with self.assertRaisesRegex(SystemExit, "체력"):
            quality.check_saved(d, c)

    def test_eud_night_on(self):
        code, said = self.make(MINE, "--add", NIGHT, games="30")
        self.assertEqual(code, 0, said)
        self.assertIn("이 맵은 EUD 를 씁니다", said)
        c, d = engine.scmap.Cli(os.path.join(self.tmp.name, "made.scx")), recipe.load(MINE, [NIGHT])
        quality.check_saved(d, c)
        self.assertIn("EUD 10군데", c.run("eud", "list", c.path))
        self.assertRegex(c.run("eud", "check", c.path), r"안 되는 자리 : 0\n(.|\n)*막힌 자리 +: 0\n")
        self.assertIn("EUD 를 씁니다", c.run("string", "list", c.path), "맵 설명에도 적힌다")
        d["options"]["eud_night"]["sight"] = 6
        with self.assertRaisesRegex(SystemExit, "EUD 로 적는 자리"):
            quality.check_saved(d, c)
        del d["options"]["eud_night"]
        with self.assertRaisesRegex(SystemExit, "끈 맵에는 하나도"):
            quality.check_saved(d, c)

    def test_eud_gear_on(self):
        code, said = self.make(TOWN, "--add", GEAR, games="30")
        self.assertEqual(code, 0, said)
        self.assertIn("이 맵은 EUD 를 씁니다(eud_gear)", said)
        c, d = engine.scmap.Cli(os.path.join(self.tmp.name, "made.scx")), recipe.load(TOWN, [GEAR])
        quality.check_saved(d, c)
        self.assertRegex(c.run("eud", "check", c.path), r"안 되는 자리 : 0\n(.|\n)*막힌 자리 +: 0\n")
        have = Counter(u["type_name"] for u in c.units() if u["owner"] == 12)
        for k in ("weapon", "vest"):
            self.assertEqual(have[d["units"][k]], sum(d["options"]["eud_gear"][k]["where"].values()))
        del d["options"]["eud_gear"]
        with self.assertRaisesRegex(SystemExit, "끈 맵에는 하나도"):
            quality.check_saved(d, c)

    def test_bad_option_places_are_refused(self):
        def spots(d):
            d["options"]["build"]["spots"][0] = [84, 30]                   # 벽 속
            d["options"]["build"]["barracks"][0] = d["starts"][0]
            d["options"]["core"]["at"] = [106, 99]                         # 들어가는 자리 바로 옆
        d = recipe.load(MINE, ON)
        spots(d)
        path = os.path.join(self.tmp.name, "spoiled.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        code, said = self.make(path, "--check", games="6")
        self.assertNotEqual(code, 0)
        for word in ("options.build.spots", "options.build.barracks", "핵이 소굴에 들어가는 자리에서|core.reach 안"):
            self.assertRegex(said, word)

    def test_more_on_top(self):
        code, said = self.make(MINE, "--add", os.path.join(EX, "extra-hire.json"), "--extra-triggers", os.path.join(EX, "extra-bonus.txt"), games="30")
        self.assertEqual(code, 0, said)
        c = engine.scmap.Cli(os.path.join(self.tmp.name, "made.scx"))
        d = recipe.load(MINE, [os.path.join(EX, "extra-hire.json")])
        rect = re.search(r"\((\d+), (\d+)\) - \((\d+), (\d+)\).*\bstash$", c.run("location", "list", c.path), re.M)
        x0, y0, x1, y1 = map(int, rect.groups())
        there = [u for u in c.units() if x0 <= u["x"] < x1 and y0 <= u["y"] < y1]
        self.assertEqual((len(there), {u["owner"] for u in there}), (len(quality.stock(d)), {12}), "창고에는 상자에서 나올 것만 있다")
        d["_stash"] = [("", (u["x"] // 32, u["y"] // 32)) for u in there]
        quality.check_saved(d, c)                          # 저장본의 시계와 체력, 창고를 다시 읽어 견준다
        c.edit("unit", "remove", c.path, str(there[0]["index"]))
        with self.assertRaisesRegex(SystemExit, "창고에 놓인 물건이 다릅니다"):
            quality.check_saved(d, c)
        del d["_stash"]
        c.edit("unitdef", "set", c.path, d["units"]["food"], "--default", "on")
        with self.assertRaisesRegex(SystemExit, "이름이 게임에 나오지 않습니다: " + d["units"]["food"]):
            quality.check_saved(d, c)
        d["clock"]["timer"], d["stats"]["hero"]["hp"] = 50, 1
        with self.assertRaisesRegex(SystemExit, "화면 시계가(.|\n)*체력"):
            quality.check_saved(d, c)


if __name__ == "__main__":
    unittest.main()
