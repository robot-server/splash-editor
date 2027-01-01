#!/usr/bin/env python3
"""좀비 생존 골격 검사. 원본 맵은 쓰지 않는다.

    python3 test_recipe.py

트리거 글을 작은 해석기로 돌려 줍기·탄약·식량·감염·부활·낮밤·탈출이 이어지는지 본다.
SPLASH_CLI 와 SC_INSTALL 이 있으면 망친 지형과 난이도를 거절하는지, 유닛을 바꾸고
더 얹은 맵이 나오는지도 본다 (몇 분 걸린다).
"""
import contextlib
import copy
import glob
import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter, defaultdict
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import engine  # noqa: E402
import form  # noqa: E402
import quality  # noqa: E402
import recipe  # noqa: E402
import rooms  # noqa: E402

EX = os.path.join(HERE, "examples")
TOWN, MINE, FLOOD = (os.path.join(EX, f"{n}.json") for n in ("old-town", "snow-mine", "flood-town"))
CHASE = os.path.join(EX, "options-chase.json")                                           # 떼를 한 사람씩 보내고 부활을 기다려 주는 예전 방식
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


def design_of(d):
    """해석기에 넣을 수 있게 놓인 수와 창고 자리를 어림으로 채운다."""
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
        for name in {"build", "bomb"} & set(d):
            d[name]["text"] = {k: f"#{name}_{k}#" for k in d[name]["text"]}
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
        self.units += [["Player 7", engine.bay(d)["lab"], *self.mid(f"lab {i + 1}")] for i in range(len(engine.labs(d)))]
        self.units += [[P12, b["unit"], *self.mid(f"box {k}")] for k, b in enumerate(d["boxes"]) if b.get("drop")]
        self.units += [[P12, self.u[role], x * 32 + 16, y * 32 + 16] for role, (x, y) in d["_stash"]]
        build, core = engine.option(d, "build"), engine.option(d, "core")
        self.units += [["Player 7", engine.PYLON, *self.mid(f"power {i + 1}")] for i in range(len(engine.power(d)))]
        self.solid = {engine.BEACON, self.u["upgrader"], engine.bay(d)["lab"], engine.BARRACKS, engine.BUNKER, engine.TOWER, engine.CANNON, engine.FORGE, engine.PYLON, core and core["unit"]}
        spot = lambda at: (at[0] * 32, at[1] * 32)
        if build:
            box = {a["name"]: a["box"] for a in d["areas"]}
            self.units += [[P12, build["item"]["unit"], 16 * (box[a][0] + box[a][2]) + 96 * i, 16 * (box[a][1] + box[a][3])] for a, n in build["where"].items() for i in range(n)]
            self.units += [["Player 7", engine.unlock(d), *spot(at)] for at in build.get("unlock", []) if engine.unlock(d)]
        if core:
            self.units.append([P8, core["unit"], *spot(core["at"])])
        self.memory = {}                                            # EUD 로 적은 자리 (EPD: 4바이트 값)
        self.deaths, self.switch, self.money, self.friend = Counter(), {}, Counter(), {}
        self.timer = self.clock = 0.0
        self.ended, self.said, self.healed, self.orders, self.hunts = {}, [], 0, [], []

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
             "Leader Board Points", "Leaderboard Computer Players", "Set Invincibility", "Set Doodad State", "Run AI Script At Location", "Modify Unit Hanger Count"}

    def act(self, me, name, a):
        if name in self.QUIET:
            return
        a = [me if x == "Current Player" else x for x in a]
        change = lambda old, how, n: {"Set To": n, "Add": old + n, "Subtract": max(0, old - n)}[how]
        if name in ("Set Deaths", "Create Unit", "Set Resources", "Set Score") and not self.there(a[0]):
            return                                          # 게임은 아무 말 없이 넘어간다
        if name == "Run AI Script":
            self.hunts.append(self.clock)
        elif name == "Order":
            self.orders.append((self.clock, a[3]))
        elif name == "Set Deaths":
            self.deaths[a[0], a[1]] = change(self.deaths[a[0], a[1]], a[2], int(a[3]))
        elif name == "Set Memory":
            assert a[1] == "Add"
            self.memory[int(a[0])] = self.memory.get(int(a[0]), 0) + int(a[2])
        elif name == "Set Memory Masked":
            epd, n, mask = int(a[0]), int(a[2]), int(a[3], 0)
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

    def world(self, people=1, limits=False, **sets):
        d = design(MINE, ON, **sets)
        if limits:                                                  # 지을 수 있는 수를 막는 것은 설계가 적을 때만 켜진다
            d["build"]["shelter"]["limit"], d["build"]["tower"]["limit"] = 1, 2
            d["build"]["text"].update(shelter_full="x", tower_full="x")
        w = World(d, people)
        w.run(1)
        return w

    def test_off_changes_nothing(self):
        for path in (TOWN, MINE):
            plain, empty = design(path), design(path)
            for d in (plain, empty):
                del d["build"]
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
        plan = w.d["build"]["item"]["unit"]
        self.assertEqual(len(w.find("Player 1", engine.BARRACKS)), 0)
        spot = next(u for u in w.units if u[1] == plan)[2:]
        w.find("Player 1", w.u["hero"])[0][2:] = spot
        w.run(0.5)
        self.assertEqual([len(w.find(p, engine.BARRACKS)) for p in ("Player 1", "Player 2", "Player 7")], [1, 0, 5])
        self.assertEqual((len(w.find(P12, plan)), len(w.find("Player 1", w.u["robot"])), w.heard("build_got", "Player 1")), (2, 0, 1))
        w.find("Player 1", w.u["hero"])[0][2:] = w.find(P12, plan)[0][2:]                # 한 사람이 두 장째는 안 주워진다
        w.run(9)
        self.assertEqual(len(w.find(P12, plan)), 2)
        self.assertGreater(w.heard("build_again", "Player 1"), 0)

    def built(self, **sets):
        w = self.world(**sets)
        w.find("Player 1", w.u["hero"])[0][2:] = w.find(P12, w.d["build"]["item"]["unit"])[-1][2:]                # 호수 섬의 것. 앞의 둘은 갱도에 있다
        w.run(0.5)
        w.units.append(["Player 1", engine.BUNKER, *w.find("Player 1", w.u["hero"])[0][2:]])
        return w

    def test_bunker_limit(self):
        w = self.built(limits=True)
        w.run(0.5)
        self.assertEqual((len(w.find("Player 1", engine.BARRACKS)), w.heard("build_shelter_full")), (0, 1))
        w.drop(w.find("Player 1", engine.BUNKER))
        w.run(0.5)
        self.assertEqual((len(w.find("Player 1", engine.BARRACKS)), w.heard("build_shelter_full")), (1, 1), "부서지면 다시 지을 수 있다")

    def test_tower_limit_pays_back(self):
        w = self.built(limits=True)
        t = w.d["build"]["tower"]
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

    def test_the_core_keeps_its_health_and_the_guards_grow(self):
        """핵의 체력은 몇 명이 하든 안 건드린다. 게임에 남아 있는 사람이 많으면 지키는 적만 더 나온다."""
        seen = []
        for people in (1, 3, 6):
            w = self.world(people)
            w.move("core area")
            w.drop(w.find(P8, "Men"))
            w.run(w.d["options"]["core"]["guard"]["every"] + 0.5)
            self.assertEqual([n for u, n in w.shares if u == w.d["options"]["core"]["unit"]], [])
            seen.append(len(w.find(P8, "Men", "core guard")))
        g = w.d["options"]["core"]["guard"]["foes"]
        self.assertEqual(seen, [sum(max(1, round(n * engine.more(w.d, k))) for n in g.values()) for k in (1, 3, 6)])
        self.assertLess(seen[0], seen[2])

    def test_guards_and_the_second_way_to_win(self):
        w = self.world(2)
        g = w.d["options"]["core"]["guard"]
        w.run(30)
        self.assertEqual(w.foes("den 1"), 0, "아무도 없으면 안 나온다")
        w.move("core area")
        w.run(g["every"] + 1)
        self.assertGreaterEqual(w.foes("core guard"), sum(g["foes"].values()))
        w.run(120)
        self.assertLess(w.foes("den 1"), engine.most(w.d, g["cap"], 2) + 2 * sum(g["foes"].values()) + sum(w.d["dens"][1]["pack"]["foes"].values()))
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
        def said(change, tower=False):
            d, rep = recipe.load(MINE, [NIGHT]), quality.Report()
            if not tower:
                del d["build"]["tower"]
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
        self.assertNotIn("선택 항목", said(lambda o: o["units"].append("goliath"), True), "감시탑이 있으면 골리앗도 줄일 수 있다")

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

    def test_every_headcount_must_fit(self):
        """난이도는 혼자, 셋, 여섯에서 모두 본다. 혼자가 여럿보다 쉬워도 안 되고, 방어만 올려 이겨도 안 된다. 보정을 끄면 혼자는 첫 밤만 본다."""
        def said(alone, some, full, first=100, only=0, **sets):
            d, rep = design(**sets), quality.Report()
            def rate(d, _stats, people, _games, box=None, skill=1.0, build=None, only=None, **how):
                box = {} if box is None else box
                box.update(why=Counter(), when=Counter(), left=Counter(), whole=Counter(), money=0, broke=[], first=first, gun=[3], armor=[4])
                return (only_win if only else 0 if how else {1: alone, 3: some}.get(people, full)), None
            only_win = only
            with mock.patch.object(quality, "rate", rate):
                del d["build"]                                       # 벙커가 값을 하는지는 다른 시험이 본다
                quality.check_play(d, {}, rep)
            return str(rep.bad), str(rep.notes)
        self.assertEqual(said(60, 70, 75)[0], "{}")
        self.assertIn("1명: 20%", said(20, 70, 75)[0])
        self.assertIn("3명: 30%", said(50, 30, 75)[0])
        self.assertIn("6명: 100%", said(70, 75, 100)[0])
        self.assertIn("첫 밤을 넘기는 판", said(60, 70, 75, first=10)[0])
        self.assertIn("혼자가 여럿보다 쉬우면", said(79, 60, 75)[0])
        self.assertIn("방어만 올려도", said(60, 70, 75, only=90)[0])
        off, notes = said(0, 70, 75, scale__horde="false")
        self.assertEqual(off, "{}", "끄면 혼자는 어려운 것이 맞다")
        self.assertIn("인원 보정: 꺼짐", notes)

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
                ("bild", lambda o, d: d.update(bild=d.pop("build"))),
                ("build.shelter.speed", lambda o, d: d["build"]["shelter"].update(speed=3)),
                ("options.core.hp", lambda o, d: o["core"].pop("hp")),
                ("build.shelter.hp = 9000", lambda o, d: d["build"]["shelter"].update(hp=9000)),
                ("build.shelter.limit = 5", lambda o, d: d["build"]["shelter"].update(limit=5)),
                ("사람 수", lambda o, d: d["build"]["unlock"].pop()),
                ("모르는 동네", lambda o, d: d["build"]["where"].update({"달나라": 1})),
                ("모두 0개", lambda o, d: d["build"].update(where={"막사촌": 0})),
                ("shelter_full", lambda o, d: d["build"]["shelter"].update(limit=1)),
                ("Terran SCV", lambda o, d: d["build"].update(builder="hero")),
                ("벙커에 못 탑니다", lambda o, d: d["units"].update(hero="Infested Duran")),
                ("props 나 boxes", lambda o, d: d["props"][0].update(unit=engine.BUNKER)),
                ("소굴이 없습니다", lambda o, d: o["core"].update(den="3번 갱도")),
                ("options.core.guard.foes", lambda o, d: o["core"]["guard"].update(foes={"ghost": 1})),
                ("scale.loot 는 모르는 칸", lambda o, d: d.update(scale={"loot": 0.1})),
                ("scale.core_alone 는 모르는 칸", lambda o, d: d.update(scale={"core_alone": 300})),
                ("scale.by", lambda o, d: d.update(scale={"by": [1, 2, 3]})),
                ("사람이 늘 때마다 커져야", lambda o, d: d.update(scale={"by": [1, 2, 2, 2, 3, 4]})),
                ("0단계에서 시작해 20단계에서 막힙니다", lambda o, d: d["upgrade"].update(levels=20)),
                ("3단계에서 시작해 255단계에서", lambda o, d: d["upgrade"].update(start=3)),
                ("upgrade.why 는", lambda o, d: d["upgrade"].update(why="원본이 막았다")),
                ("start < levels <= 255", lambda o, d: d["upgrade"].update(levels=300, why="더")),
                ("upgrade.weapon_more 는 모르는 칸", lambda o, d: d["upgrade"].update(weapon_more=100)),
                ("party 는 모르는 칸", lambda o, d: d.update(party=4))):
            with self.subTest(why):
                self.assertIn(why, said(change))


class Form(unittest.TestCase):
    """맵을 만들지 않고 설계만 보고 거절하는 것."""

    def test_examples_pass(self):
        for path in (TOWN, MINE, FLOOD):
            quality.check_form(design(path))

    def test_upgrades_finish_at_once_unless_the_design_says_why(self):
        """시간을 안 적으면 바로 끝난다. 기다리게 하려면 까닭을 적어야 한다."""
        for path in sorted(glob.glob(os.path.join(HERE, "examples", "*.json"))):
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            self.assertNotIn("seconds", d.get("upgrade", {}) if isinstance(d, dict) else {}, path)
        self.assertLessEqual(engine.upgrade_time(design()) * engine.FRAMES / 23.81, 1)
        def said(**up):
            d, rep = design(), quality.Report()
            d["upgrade"].update(up)
            quality.check_form(d, rep)
            return str(rep.bad)
        why = "작업대를 지키며 기다리는 것이 이 맵의 밤이다"
        self.assertEqual(said(), said(seconds=20, slow=why))
        self.assertNotIn("upgrade", said(seconds=0.5))
        for up in ({"seconds": 20}, {"seconds": 1.5, "slow": " "}, {"seconds": 0}, {"slow": why}):
            with self.subTest(up):
                self.assertIn("upgrade.s", said(**up))

    def test_the_play_waits_for_a_slow_upgrade(self):
        """오래 걸리는 업그레이드는 모의에서도 앞의 것이 끝나야 다음 것을 누른다."""
        def bought(seconds):
            game = quality.Game.__new__(quality.Game)
            d = design()
            d["upgrade"]["seconds"] = seconds
            hero = d["stats"]["hero"]["hp"]
            game.d, game.buys, game.bay, game.core, game.cost, game.build, game.stay = d, True, True, None, {"stipend": (10**9, 0, 0, "stipend")}, None, "home"
            game.skill, game.once, game.only = 1.0, False, None
            p = {"sick": 0, "hp": hero, "food": 999, "ammo": 999, "money": 10**6, "stipend": 0, "gun": 0, "armor": 0, "desk": float("inf")}
            for left in range(1000, 990, -1):
                game.choose(p, left)
            return p["gun"] + p["armor"]
        self.assertEqual(bought(1), 10)
        self.assertEqual(bought(7), 2)

    def test_the_original_devices_are_not_dropped_silently(self):
        """폭탄이나 건설을 빼려면 까닭을 적어야 한다. 기다려 주는 시간과 몰아 보내기는 적을 때만 켜진다."""
        def said(change, path=TOWN):
            d, rep = design(path), quality.Report()
            change(d)
            try:
                quality.check_form(d, rep)
            except SystemExit as e:
                return str(e)
            return str(rep.bad)
        for why, change in (
                ("bomb 가 없습니다", lambda d: d.pop("bomb")),
                ("build 가 없습니다", lambda d: d.pop("build")),
                ("뺀 까닭도", lambda d: d.update(without={"bomb": "빼 달라고 했다"})),
                ("상점에 bomb 가 없습니다", lambda d: d["shop"]["items"].pop()),
                ("감시탑은 엔지니어링 베이가", lambda d: d["build"]["text"].update(got="벙커와 감시탑을 지을 수 있습니다.")),
                ("자리가 1개 남습니다", lambda d: d.update(players=5)),
                ("자리를 다 열었는데", lambda d: d.update(without={"seats": "다섯이 한다"})),
                ("bomb.size = 9", lambda d: d["bomb"].update(size=9)),
                ("chase 와 sight", lambda d: d.update(chase=7)),
                ("shop.labs 가 5개", lambda d: d["shop"]["labs"].pop()),
                ("messages.all_dead", lambda d: d["messages"].update(all_dead="{초}초 남았습니다"))):
            with self.subTest(why):
                self.assertIn(why, said(change))
        self.assertEqual(said(lambda d: (d.pop("build"), d.update(without={"build": "빼 달라고 했다"}))), "{}")
        with self.assertRaisesRegex(SystemExit, "messages.all_dead"):
            d = design(FLOOD, [CHASE])
            d["messages"].pop("all_dead")
            quality.check_form(d)
        quality.check_form(design(FLOOD, [CHASE]))

    def test_every_seat_is_open(self):
        """안 적으면 여섯 자리를 다 연다. 예시도 모두 여섯이고, 인원 보정이 켜져 있고, 장비는 255단계까지 오른다. 줄이는 것은 까닭을 적을 때만 된다."""
        for path, more in ((TOWN, ()), (MINE, ()), (FLOOD, ()), (MINE, ON), (MINE, [NIGHT]), (TOWN, [GEAR])):
            d = design(path, more)
            self.assertEqual((d["players"], len({tuple(s) for s in d["starts"]}), engine.scaled(d), engine.levels(d)), (engine.SEATS, engine.SEATS, True, (0, 255)), path)
        bare = recipe.read(TOWN)
        del bare["players"]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.json")
            bare["map"].update(rows=os.path.join(EX, "old-town.txt"), rooms=os.path.join(EX, "old-town-rooms.json"))
            with open(path, "w", encoding="utf-8") as f:
                json.dump(bare, f, ensure_ascii=False)
            self.assertEqual(recipe.load(path)["players"], engine.SEATS)
        d = design(FLOOD)
        d.update(players=5, without={**d["without"], "seats": "다섯이 모여서 한다"}, scale={"by": [1, 1.5, 2, 2.2, 2.4]})
        for spots in (d["starts"], d["shop"]["desks"], d["shop"]["labs"]):
            spots.pop()
        quality.check_form(d)

    def test_upgrade_steps_follow_the_design(self):
        """안 적으면 0~255단계다. 사용자가 "20까지만" 이라고 하면 그 말을 까닭으로 적고, 적은 대로 맵에 들어간다."""
        for more, want in (({}, ("0", "255")), ({"levels": 20, "why": "사용자: 업글은 20까지만"}, ("0", "20")), ({"start": 2, "levels": 9, "why": "사용자가 바랐다"}, ("2", "9"))):
            d = design()
            d["upgrade"].update(more)
            quality.check_form(d)
            b, calls = recipe.Builder.__new__(recipe.Builder), []
            b.d, b.u, b.m, b.stats = d, d["units"], d["map"], defaultdict(lambda: {"hp": 1, "armor": 0})
            b.c = mock.Mock(path="x")
            b.c.edit = lambda *a: calls.append(a)
            b.buttons()
            for n in engine.upgrades(d).values():
                last = [a for a in calls if a[:2] == ("upgrade", "set") and a[3] == str(n)][-1]
                self.assertEqual((last[last.index("--start-level") + 1], last[last.index("--max-level") + 1], last[last.index("--mineral-factor") + 1]), (*want, "0"))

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
        d["messages"]["dead"] = "{회색}죽었습니다."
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
        four["players"] = 4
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
        for x in (d["bomb"], d.get("build", {"text": {}})):
            x["text"] = {k: mark(v) for k, v in x["text"].items()}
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

    def test_people_get_the_same_whatever_the_headcount(self):
        """몇 명이 하든 동료 수와 줍는 양이 같고, 놓인 물건은 저절로 사라지지 않는다. 사람 수에 따라 바뀌는 것은 적의 수뿐이다."""
        for people in range(1, 7):
            w = World(design(), people)
            goods, helpers = [w.u[k] for k in engine.ITEMS], [w.u[r] for r in w.d["recruits"]]
            w.units += [[P12, u, 5, 5] for u in goods for _ in range(20)] + [[P12, u, 5, 5] for u in helpers for _ in range(5)]
            lying = [20 + quality.stock(w.d).count(k) for k in engine.ITEMS]     # 거리에 스무 개씩, 나머지는 창고
            w.run(60)
            self.assertEqual([len(w.find(P12, u)) for u in goods], lying)
            self.assertEqual([len(w.find(P12, u)) for u in helpers], [5] * len(helpers))
            before = w.money["Player 1", "ore"]
            w.place(P12, "cash", "home 1")
            w.run(0.5)
            self.assertEqual(w.money["Player 1", "ore"] - before, w.d["pickups"]["cash"][0])

    def test_pick_up(self):
        w = self.world()
        before = [w.money["Player 1", k] for k in ("ore", "gas", "Custom")]
        for role in ("cash", "ammo", "food", "heal"):
            w.place(P12, role, "home 1")
        w.run(0.5)
        first = [w.d["pickups"][k][0] for k in ("cash", "ammo", "food")]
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
        for path, more in ((TOWN, ()), (MINE, ()), (MINE, ON), (FLOOD, [CHASE])):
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
                    w.run(w.d["revive"].get("grace", 0) + 2)
                    self.assertEqual(w.ended, {who: end for who in w.people}, (path, people, gone, end))

    def test_any_seat_will_do(self):
        """앞자리가 비어도 된다. 혼자 P3 에 앉거나 P2 와 P4 만 앉아도 떼가 오고, 이기고 진다."""
        for path, more in ((TOWN, ()), (MINE, ()), (MINE, ON), (FLOOD, [CHASE])):
            for seats in (["Player 3"], ["Player 2", "Player 4"]):
                for end in ("Victory", "Defeat"):
                    d = design(path, more, clock__day=20, clock__night=20, hunger=5)
                    w = World(d, 0)
                    w.people = list(seats)
                    w.run(12)
                    self.assertEqual([w.alive(f"Player {i + 1}") for i in range(d["players"])], [int(f"Player {i + 1}" in seats) for i in range(d["players"])])
                    self.assertFalse(w.ended)
                    self.assertTrue(w.run(30, lambda: w.foes() > 0))
                    if end == "Victory":
                        w.timer = 0
                        w.run(1)
                    for who in seats:
                        w.move("rescue", who) if end == "Victory" else w.drop(w.find(who, w.u["hero"]))
                    w.run(d["revive"].get("grace", 0) + 2)
                    self.assertEqual(w.ended, {who: end for who in seats}, (path, seats, end))

    def test_the_shop_says_what_it_sells_once(self):
        """비콘 곁에 처음 가면 무엇을 파는지 한 번만 뜬다. 값은 글로 안 뜨고 비콘 아래 미네랄에 있다. 곁에 간 것만으로는 안 사진다."""
        for path in (TOWN, MINE):
            w = self.world(path=path)
            tags = lambda: [s for who, s in w.said if "#shop_tag#" in s or "#revive_tag#" in s]
            for turn in range(2):
                for k in range(len(w.d["shop"]["items"]) + 1):
                    w.money["Player 1", "ore"] = 5000
                    w.move(f"look {k + 1}", role="shopper")
                    for u in w.find("Player 1", w.u["shopper"]):
                        u[3] -= 50                                     # 비콘에 올라서지는 않고 곁에만
                    w.run(0.5)
                    self.assertEqual((len(tags()), w.money["Player 1", "ore"]), (k + 1 if not turn else len(w.d["shop"]["items"]) + 1, 5000))
            for item, said in zip(w.d["shop"]["items"], tags()):
                self.assertIn(engine.plain(item["label"]), said)
            text = engine.Script(design(path), STATS).build()
            for item in design(path)["shop"]["items"]:
                self.assertNotRegex(text, rf"(돈이|값)[^\n]*{item['cost']}")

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
        """첫 번은 공짜, 다음은 돈을 낸다. 돈이 모자라면 그대로 서 있다가 모이는 순간 살아난다. 살아나면 점원은 돌아온다."""
        w, cost = self.world(people=2), design()["revive"]["cost"]
        for money in (0, cost):
            w.drop(w.find("Player 1", w.u["hero"]))
            w.run(0.3)
            w.money["Player 1", "ore"] = max(0, money - 1)
            w.move("clinic", role="shopper")
            w.run(3)
            self.assertEqual((w.alive(), len(w.find("Player 1", w.u["shopper"], "clinic"))), (0, 1) if money else (1, 0), "모자라도 밀어내지 않는다")
            w.money["Player 1", "ore"] = money
            w.run(0.3)
            self.assertEqual((w.alive(), w.money["Player 1", "ore"], len(w.find("Player 1", w.u["shopper"], "lobby"))), (1, 0, 1))

    def test_shop(self):
        """돈이 모자라면 아무 글도 없이 그대로 두고, 모이는 순간 하나만 사진 뒤 대기실로 돌아온다."""
        w, talk = self.world(MINE), lambda w: len([t for _w, t in w.said if "#shop_tag#" not in t])
        for k, item in enumerate(w.d["shop"]["items"]):
            with self.subTest(item["key"]):
                if "cure" in item["give"]:
                    w.deaths["Player 1", w.var["sick"]] = 600
                w.money["Player 1", "ore"], said = item["cost"] - 1, talk(w)
                w.move(f"shop {k}", role="shopper")
                w.run(2)
                self.assertEqual((w.money["Player 1", "ore"], talk(w), len(w.find("Player 1", w.u["shopper"], f"shop {k}"))), (item["cost"] - 1, said, 1))
                w.money["Player 1", "ore"] = 3 * item["cost"]
                w.run(2)
                self.assertEqual((w.money["Player 1", "ore"], len(w.find("Player 1", w.u["shopper"], "lobby"))), (2 * item["cost"], 1), "한 번 올리면 하나만")
                for role, n in item["give"].items():
                    if role in ("mine", "robot"):
                        self.assertEqual(len(w.find("Player 1", w.u[role], "home 1")), n)
        self.assertEqual((w.value("sick"), w.value("stipend")), (0, 1))
        for w, role, bought in ((w, "robot", 1), (self.world(FLOOD), "biker", 3)):          # 갖고 있는 수로 막는 것, 산 수로 막는 것
            k = next(i for i, x in enumerate(w.d["shop"]["items"]) if role in x["give"])
            for _ in range(bought if role == "biker" else 0):
                self.assertTrue(self.buy(w, role))
            if role == "biker":
                w.drop(w.find("Player 1", w.u[role]))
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

    def test_more_people_bring_more_zombies_and_dawn_clears(self):
        """떼는 게임에 남아 있는 사람 수를 따라 는다. 끄면 몇 명이 하든 여섯 명일 때의 떼가 나온다."""
        cap = design()["nights"][0]["cap"]
        for people, size, more in ((1, 1, {}), (3, 3, {}), (6, 6, {}), (1, 6, {"scale.horde": "false"}), (3, 6, {"scale.horde": "false"})):
            w = self.world(people=people, **{**SHORT, "clock.night": 60, "clock.timer": 5, "nights.0.every": 1.5, **more})
            self.assertEqual(w.foes(), 0, "첫 낮은 안전하다")
            w.run(8 + 58)
            want = engine.most(design(), cap, size)
            self.assertGreaterEqual(w.foes(), want)
            self.assertLess(w.foes(), want + 6)
            w.place(P8, w.d["foes"][0], "den 0")
            w.run(3)
            self.assertEqual((w.foes(), w.foes("den 0")), (0, 1), "아침에는 거리의 적만 죽는다")

    def test_the_dead_count_and_leavers_do_not(self):
        """죽어서 기다리는 사람은 세고, 나간 사람은 안 센다. 세는 때는 적이 나올 때마다다."""
        def grown(change):
            w = self.world(people=6, **{**SHORT, "clock.night": 60, "clock.timer": 5, "nights.0.every": 1.5})
            w.run(6)
            change(w)
            w.run(59)
            return w.foes()
        d, cap = design(), design()["nights"][0]["cap"]
        def die(w):
            for who in w.people[1:]:
                w.drop(w.find(who, w.u["hero"]))
        def leave(w):
            for who in w.people[1:]:
                w.leave(who)
        self.assertGreaterEqual(grown(die), engine.most(d, cap, 6))
        self.assertLess(grown(leave), engine.most(d, cap, 1) + 6)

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
        """모두 죽으면 그 자리에서 진다(원본). 한 명이라도 살아 있으면 죽은 사람이 부활할 수 있다."""
        for people, dies, end in ((1, 1, True), (2, 1, False), (2, 2, True), (3, 2, False)):
            w = self.world(people=people)
            w.run(16)
            for i in range(dies):
                w.drop(w.find(f"Player {i + 1}", w.u["hero"]))
            w.run(0.3)
            self.assertEqual(w.ended, {who: "Defeat" for who in w.people} if end else {}, (people, dies))
            if not end:
                w.move("clinic", role="shopper")
                w.run(1)
                self.assertEqual((w.alive(), w.ended), (1, {}))

    def test_coming_back_in_the_same_moment_counts(self):
        """마지막 사람이 죽는 바퀴에 다른 사람이 부활했으면 지지 않는다."""
        w = self.world(people=2)
        w.run(16)
        w.drop(w.find("Player 1", w.u["hero"]))
        w.run(0.3)
        w.move("clinic", role="shopper")
        w.drop(w.find("Player 2", w.u["hero"]))
        w.run(1)
        self.assertEqual((w.alive(), w.ended), (1, {}))

    def test_grace_waits_when_the_design_asks(self):
        """revive.grace 를 적은 맵에서는 그동안 아무나 부활하면 이어진다."""
        for back in (True, False):
            w = World(design(FLOOD, [CHASE]), 1)
            w.run(16.5)
            w.drop(w.find("Player 1", w.u["hero"]))
            w.run(w.d["revive"]["grace"] / 2)
            self.assertEqual((w.ended, w.heard("all_dead")), ({}, 1))
            if back:
                w.move("clinic", role="shopper")
            w.run(w.d["revive"]["grace"])
            self.assertEqual(w.ended, {} if back else {"Player 1": "Defeat"})

    def test_zombies_hunt_on_their_own(self):
        """chase 를 안 적으면 바퀴마다 SuiR 로 저마다 찾아가고, 트리거가 한 사람에게 몰아 보내지 않는다. 적으면 그 반대다."""
        for path, more, alone in ((TOWN, (), True), (MINE, (), True), (FLOOD, (), True), (FLOOD, [CHASE], False)):
            w = World(design(path, more, clock__day=20, clock__night=60), 2)
            w.run(50)
            self.assertGreater(w.foes(), 0)
            self.assertEqual((bool(w.hunts), bool(w.orders)), (alone, not alone), path)
            if alone:
                self.assertEqual(len(w.hunts), round(w.clock * engine.CYCLES), "원본처럼 바퀴마다 부른다")
                self.assertEqual((w.friend[P8, "Player 7"], w.friend["Player 7", P8]), ("Ally", "Ally"), "상점의 견본은 안 노린다")

    def test_a_den_cannot_hold_the_horde_back(self):
        """모두 소굴에 들어가 있어도 거리에는 떼가 나온다."""
        w = self.world(people=2, clock__day=20, clock__night=60)
        for who in w.people:
            w.move("den 0 inside", who)
        w.run(45)
        self.assertGreater(w.foes(), 0)

    def buy(self, w, key, who="Player 1"):
        k, item = next((k, x) for k, x in enumerate(w.d["shop"]["items"]) if x["key"] == key)
        w.money[who, "ore"] = item["cost"]
        w.move(f"shop {k}", who, "shopper")
        w.run(0.3)
        return w.money[who, "ore"] == 0

    def test_bomb_clears_everything_around(self):
        """폭탄은 발밑에 놓이고, 조금 뒤 둘레의 문, 건물, 좀비, 동료, 산 사람까지 없앤다. 앞의 것이 터져야 또 산다."""
        for path, more in ((TOWN, ()), (MINE, ()), (FLOOD, ()), (MINE, ON), (TOWN, [GEAR])):
            d = design(path, more)
            w = World(d, 2)
            w.run(12)
            fuse, unit = d["bomb"]["fuse"], d["units"]["bomb"]
            for role in (d["recruits"][0], "barricade"):
                w.place("Player 1", role, "home 1")
            w.place(P8, d["foes"][0], "home 1")
            w.place(P12, d["boxes"][0]["unit"], "home 1")
            w.place(P8, d["foes"][0], "home 2")
            self.assertTrue(self.buy(w, "bomb"))
            self.assertEqual(len(w.find("Player 1", unit, "home 1")), 1)
            self.assertFalse(self.buy(w, "bomb"))
            self.assertEqual(w.heard("bomb_busy"), 1)
            w.run(fuse - 2)
            self.assertEqual((w.heard("bomb_tick"), len(w.find(P8, "Any unit", "home 1"))), (1, 1), "아직 안 터졌다")
            w.run(2)
            self.assertEqual(w.find("All players", "Any unit", "blast 1"), [], "둘레에는 아무것도 안 남는다")
            self.assertEqual((w.alive(), w.alive("Player 2"), len(w.find(P8, "Any unit", "home 2"))), (0, 1, 1))
            self.assertEqual((w.value("fuse"), w.ended), (0, {}))

    def test_bomb_goes_off_where_it_was_carried(self):
        w = self.world(people=2)
        self.buy(w, "bomb")
        w.move("rescue", role="bomb")
        w.place(P8, w.d["foes"][0], "rescue")
        w.run(w.d["bomb"]["fuse"] + 1)
        self.assertEqual((w.alive(), w.find(P8, "Any unit", "rescue")), (1, []))

    def test_bomb_does_not_break_the_core(self):
        """소굴의 핵은 공격을 올려 부수는 것이라 폭탄 한 발로는 안 이긴다."""
        w = World(design(MINE, ON), 2)
        w.run(12)
        self.buy(w, "bomb")
        w.move("core area", role="bomb")
        w.run(w.d["bomb"]["fuse"] + 2)
        self.assertEqual((w.ended, len(w.find(P8, w.d["options"]["core"]["unit"]))), ({}, 1))

    def test_bomb_opens_the_locked_store(self):
        """폭탄으로 여는 창고가 있고, 부서지면 짐이 나온다."""
        for path in (TOWN, MINE, FLOOD):
            w = self.world(path, people=2)
            heavy = [k for k, x in enumerate(w.d["boxes"]) if quality.heavy(w.d, x)]
            self.assertGreaterEqual(len(heavy), 2)
            k = heavy[0]
            self.buy(w, "bomb")
            w.move(f"box {k}", role="bomb")
            w.run(w.d["bomb"]["fuse"] + 1)
            self.assertEqual(len(w.find(P12, "Any unit", f"box {k}")), sum(w.d["boxes"][k]["drop"].values()))

    def test_builder_is_sold_first_and_plans_open_the_bunker(self):
        """일꾼은 처음부터 판다. 하나만 데리고 있을 수 있고 잃으면 다시 산다. 설계도는 모두 가질 만큼 있고, 벙커는 몇 개든 짓는다."""
        for path in (TOWN, MINE):
            w = self.world(path, people=2)
            self.assertGreaterEqual(sum(w.d["build"]["where"].values()), 2 * w.d["players"])
            self.assertTrue(self.buy(w, "robot"))
            self.assertFalse(self.buy(w, "robot"))
            self.assertEqual((w.heard("sold_out"), len(w.find("Player 1", engine.BARRACKS))), (1, 0))
            w.drop(w.find("Player 1", w.u["robot"]))
            self.assertTrue(self.buy(w, "robot"))
            w.place(P12, "module", "home 1")
            w.run(0.5)
            self.assertEqual((len(w.find("Player 1", engine.BARRACKS)), len(w.find("Player 1", w.u["robot"])), w.heard("build_got")), (1, 1, 1))
            w.units += [["Player 1", engine.BUNKER, *w.mid("rescue")] for _ in range(4)] + [["Player 1", engine.TOWER, *w.mid("rescue")] for _ in range(6)]
            w.run(2)
            self.assertEqual([len(w.find("Player 1", u)) for u in (engine.BARRACKS, engine.BUNKER, engine.TOWER)], [1, 4, 6])

    def test_gear_can_be_raised_past_the_first_step(self):
        """2단계부터 있어야 하는 건물을 사람마다 하나씩 받는다."""
        for path in (TOWN, MINE, FLOOD):
            w = self.world(path, people=2)
            self.assertEqual([len(w.find(p, engine.LAB)) for p in ("Player 1", "Player 2", "Player 3")], [1, 1, 0])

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

    # -- 유닛을 자유롭게 ------------------------------------------------
    TOSS = {"hero": "Protoss Dragoon", "robot": "Protoss Probe", "shopper": "Protoss High Templar"}

    def toss(self, **more):
        """광산을 프로토스로: 드라군이 주인공이고, 탐사정이 파일런 곁에 포톤 캐논을 짓고, 하이 템플러가 상점을 다닌다."""
        with open(MINE, encoding="utf-8") as f:
            d = json.load(f)
        d["units"].update({**self.TOSS, **more})
        for x in d["props"]:
            if x["unit"] == "Protoss Pylon":
                x["unit"] = "Protoss Observatory"
        d["prop_names"]["Protoss Observatory"] = d["prop_names"].pop("Protoss Pylon")
        b = d["build"]
        del b["tower"], b["unlock"]
        b["shelter"].update(name="얼음 포탑", hp=400, armor=0, cost=250, ammo=30)
        b["text"].update(locked="{노랑}진지 도면{기본}부터 주워야 채굴 로봇을 살 수 있습니다.", got="{초록}진지 도면을 얻었습니다. 채굴 로봇으로 나무 장벽 곁에 얼음 포탑을 지으세요.",
                         goal="{흰색}진지 도면{기본}을 주우면 채굴 로봇을 사서 얼음 포탑을 짓습니다.", briefing="{노랑}마을과 갱도마다 진지 도면이 있습니다.|{기본}주운 사람만 채굴 로봇을 삽니다.")
        return d

    def load(self, d, like=MINE, **how):
        """바꾼 설계를 읽는다. 예시의 땅을 그대로 쓰니 그 예시라고 알려 베꼈다고 거절되지 않게 한다."""
        for key in ("rows", "rooms"):
            if isinstance(d["map"].get(key), str):
                d["map"][key] = os.path.join(EX, d["map"][key])
        path = os.path.join(self.tmp.name, "changed.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        d = recipe.load(path, **how)
        d["_path"] = os.path.realpath(like)
        return d

    def checked(self, d):
        """유닛 검사에서 나온 거절과 알림."""
        c = engine.scmap.Cli(os.path.join(self.tmp.name, "x.scx"))
        stats = {v["name"]: {**v, "id": int(k)} for k, v in json.loads(c.run("unit-stats", c.install, "--json")).items()}
        rep = quality.Report()
        try:
            quality.check_form(d, rep)
            quality.check_units(d, stats, rep)
        except SystemExit:
            pass
        return str(rep.bad), str(rep.notes)

    def test_the_gear_building_follows_the_hero(self):
        for hero, bay, lab, ups in (("Terran Vulture", "Terran Armory", engine.LAB, (8, 1)), ("Terran Goliath", "Terran Armory", engine.LAB, (8, 1)),
                                    ("Zerg Ultralisk", "Zerg Evolution Chamber", "Zerg Hive", (10, 3)), ("Hunter Killer (Hydralisk)", "Zerg Evolution Chamber", "Zerg Hive", (11, 3)),
                                    ("Protoss Zealot", "Protoss Forge", "Protoss Templar Archives", (13, 5)), ("Sarah Kerrigan (Ghost)", "Terran Engineering Bay", engine.LAB, (7, 0))):
            with self.subTest(hero):
                d = recipe.load(FLOOD, units=[f"hero={hero}"])
                self.assertEqual((d["units"]["upgrader"], engine.bay(d)["lab"], tuple(engine.upgrades(d).values())), (bay, lab, ups))
                self.assertEqual(d["prop_names"][lab], "무기 정비반", "둘째 건물도 지은 이름을 물려받는다")
                if bay == engine.FORGE:
                    d["_power"] = [[x + 3, y] for x, y in d["shop"]["desks"]]
                w = World(design_of(d), 2)
                w.run(0.5)
                self.assertEqual([len(w.find(p, bay)) for p in ("Player 1", "Player 2", "Player 7")], [1, 1, 4])
                self.assertEqual([len(w.find(p, lab)) for p in ("Player 1", "Player 2", "Player 7")], [1, 1, 4])
                self.assertEqual(len(w.find("Player 1", engine.PYLON)), int(bay == engine.FORGE), "포지는 파일런이 있어야 켜진다")

    def test_old_cell_names_still_work(self):
        """build.bunker 처럼 옛 이름으로 적은 설계, 얹는 파일, --set 이 그대로 돈다."""
        def old(path, name):
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            b = d["build"]
            b["bunker"] = b.pop("shelter")
            if "unlock" in b:
                b["barracks"] = b.pop("unlock")
            b["bunker"]["limit"], b["text"]["bunker_full"] = 1, "다 지었습니다."
            if isinstance(d.get("map"), dict):
                for key in ("rows", "rooms"):
                    d["map"][key] = os.path.join(EX, d["map"][key])
            out = os.path.join(self.tmp.name, name)
            with open(out, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False)
            return out
        d = recipe.load(old(MINE, "a.json"), [old(ON[0], "b.json")], settings=["build.bunker.hp=1111", "build.barracks.0.0=101"])
        self.assertEqual((d["build"]["shelter"]["hp"], d["build"]["shelter"]["limit"], d["build"]["unlock"][0][0], d["build"]["text"]["shelter_full"]), (1111, 1, 101, "다 지었습니다."))
        self.assertFalse({"bunker", "barracks"} & set(d["build"]))

    def test_cannons_wait_for_the_plan(self):
        """포지가 장비 건물이면 포톤 캐논 버튼이 처음부터 열리니 설계도 전에는 탐사정을 안 판다. 주인공이 보병이면 포지를 설계도와 함께 준다."""
        d = self.load(self.toss())
        d["_power"] = [[x + 3, y] for x, y in d["shop"]["desks"]]
        self.assertEqual((engine.unlock(d), d["units"]["barricade"], self.checked(d)[0]), (None, engine.PYLON, "{}"))
        w = World(design_of(d))
        k, item = next((k, x) for k, x in enumerate(d["shop"]["items"]) if "robot" in x["give"])
        w.run(0.5)
        w.money["Player 1", "ore"] = item["cost"]
        w.move(f"shop {k}", role="shopper")
        w.run(0.5)
        self.assertEqual((w.heard("build_locked"), len(w.find("Player 1", "Protoss Probe"))), (1, 0))
        w.place(P12, "module", "home 1")
        w.run(0.5)
        w.move(f"shop {k}", role="shopper")
        w.run(0.5)
        self.assertEqual((w.heard("build_got"), len(w.find("Player 1", "Protoss Probe"))), (1, 1))
        d = self.toss(hero="Terran Ghost")
        d["build"]["unlock"] = [[100 + 4 * i, 47] for i in range(6)]
        d["prop_names"]["Protoss Forge"] = "진지 작업장"
        d = self.load(d)
        self.assertEqual((engine.unlock(d), d["units"]["upgrader"], self.checked(d)[0]), (engine.FORGE, "Terran Engineering Bay", "{}"))
        w = World(design_of(d))
        w.run(0.5)
        self.assertEqual(len(w.find("Player 1", engine.FORGE)), 0)
        w.place(P12, "module", "home 1")
        w.run(0.5)
        self.assertEqual(len(w.find("Player 1", engine.FORGE)), 1)

    def test_the_map_takes_care_of_odd_units(self):
        """숨는 주인공은 좀비가 보게 하고, 탄을 쏘는 유닛의 탄은 채운다. 숨는 적은 탐지할 것이 있으면 받는다."""
        def text(path, *units):
            d = recipe.load(path, units=units)
            d["_power"] = [[x + 3, y] for x, y in d["shop"]["desks"]]
            return d, engine.Script(design_of(d), {**STATS, **SIGHTS}).build()
        d, t = text(FLOOD, "hero=Protoss Dark Templar")
        self.assertEqual([t.count(f'"+Vi{i}"') for i in range(7)], [1] * 6 + [0])
        self.assertIn("시야를 줬습니다", self.checked(d)[1])
        self.assertNotIn("+Vi", text(FLOOD)[1])
        d, t = text(FLOOD, "brute=Protoss Reaver")
        self.assertIn('Modify Unit Hanger Count("Player 8", "Protoss Reaver", 5, 0, "Anywhere")', t)
        self.assertEqual(self.checked(d)[0], "{}")
        self.assertIn("brute 에 쓴 Protoss Reaver", self.checked(d)[1])
        self.assertIn("탐지할 것을 더하면", self.checked(recipe.load(FLOOD, units=["brute=Protoss Dark Templar"]))[0])
        self.assertNotIn("탐지할 것을 더하면", self.checked(recipe.load(TOWN, units=["brute=Protoss Dark Templar"]))[0], "감시탑이 탐지한다")

    def test_any_quiet_walker_may_shop(self):
        for unit, why in (("Protoss High Templar", ""), ("Terran Goliath", ""), ("Protoss Observer", "날아다녀"), ("Zerg Ultralisk", "몸집이 커서"), ("Ursadon (Ice World Critter)", "저 혼자 돌아다녀"),
                          ("Terran Siege Tank (Siege Mode)", "움직이지 못합니다")):
            bad = self.checked(recipe.load(TOWN, units=[f"shopper={unit}"]))[0]
            self.assertEqual(f"shopper: {unit}" in bad, bool(why), bad) if unit != "Terran Goliath" else self.assertNotIn("shopper: ", bad)
            self.assertIn(why, bad)

    def test_what_the_game_forbids_is_still_refused(self):
        for path, unit, why in ((TOWN, "hero=Terran SCV", "공격을 올려 줄 건물이 없어"), (FLOOD, "hero=Protoss Reaver", "공격을 올려 줄 건물이 없어"), (FLOOD, "hero=Aldaris (Templar)", "트리거로 만들 수 없습니다"),
                                (TOWN, "hero=Protoss Dragoon", "벙커에 못 탑니다"), (TOWN, "robot=Zerg Drone", "크립 위에만"), (FLOOD, "brute=Edmund Duke (Siege Mode)", "걸어 다니며"),
                                (FLOOD, "brute=Infested Terran", "한 방")):
            with self.subTest(unit):
                self.assertIn(why, self.checked(recipe.load(path, units=[unit]))[0])

    def built(self, d, games="30"):
        """설계를 맵으로 만들고 저장본을 연다. 모의도 그대로 돌아 난이도가 안 맞으면 거절된다."""
        out, said = os.path.join(self.tmp.name, "made.scx"), io.StringIO()
        with mock.patch.object(recipe, "load", lambda *a: d), mock.patch.dict(os.environ, {"ZOMBIE_GAMES": games}), contextlib.redirect_stdout(said):
            recipe.main(["--design", "x", out])
        c = engine.scmap.Cli(out)
        quality.check_saved(d, c)
        return c, Counter((u["owner"], u["type_name"]) for u in c.units()), said.getvalue()

    def sees_power(self, c, desks):
        """포지마다 같은 주인의 파일런이 힘이 닿는 데 있는가."""
        at = lambda name: [(u["x"], u["y"]) for u in c.units() if u["type_name"] == name and u["owner"] == 7]
        return len(at(engine.FORGE)) == desks and all(any(abs(x - a) // 32 < quality.PSI[abs(y - b) // 32] for a, b in at(engine.PYLON) if abs(y - b) < 160) for x, y in at(engine.FORGE))

    def test_a_protoss_town(self):
        d = self.load(self.toss())
        c, have, said = self.built(d)
        self.assertEqual([have[7, u] for u in (engine.FORGE, "Protoss Templar Archives", engine.PYLON, "Terran Engineering Bay")], [6, 6, 6, 0])
        self.assertTrue(self.sees_power(c, 6))
        for n in (13, 5):
            self.assertRegex(c.run("upgrade", "get", c.path, str(n)), r"시작 0, 최대 255")
        self.assertRegex(c.run("upgrade", "get", c.path, "7"), r"시작 0, 최대 0")
        self.assertIn("모의 건설 익숙한 사람 3명", said)

    def test_a_zerg_hero(self):
        """울트라리스크가 주인공, 골리앗이 적, 디파일러가 심부름꾼이다. 센 주인공에 맞춰 떼를 늘린다."""
        d = recipe.load(FLOOD, units=["hero=Zerg Ultralisk", "sprayer=Zerg Zergling", "shopper=Zerg Defiler", "brute=Terran Goliath"])
        d["scale"] = {"by": [1, 1.2, 1.4, 1.53, 1.67, 1.8]}
        for n, night in enumerate(d["nights"]):
            night["cap"] = round(night["cap"] * 1.2)
            if n >= 5:
                night["pack"] = {k: max(1, round(v * 1.5)) for k, v in night["pack"].items()}
        c, have, _said = self.built(d)
        self.assertEqual([have[7, u] for u in ("Zerg Evolution Chamber", "Zerg Hive", "Terran Engineering Bay")], [6, 6, 0])
        self.assertRegex(c.run("upgrade", "get", c.path, "10"), r"시작 0, 최대 255")
        self.assertRegex(c.run("upgrade", "get", c.path, "11"), r"시작 0, 최대 0")
        shown = c.path + ".trg"
        c.run("trigger", "show", c.path, shown, "--install", c.install)
        with open(shown, encoding="utf-8", errors="replace") as f:
            text = f.read()
        for word in ("Create Unit(Current Player, Zerg Ultralisk", "Create Unit(Player 8, Terran Goliath", "Zerg Defiler", "Zerg Larva"):
            self.assertIn(word, text.replace('"', ""))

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
        self.assertEqual([have[7, engine.BARRACKS], have[7, engine.LAB], have[8, d["options"]["core"]["unit"]], have[12, d["build"]["item"]["unit"]]], [6, 6, 1, 3])
        for n in engine.upgrades(d).values():
            self.assertRegex(c.run("upgrade", "get", c.path, str(n)), r"시작 0, 최대 255", "장비는 0단계에서 255단계까지 오른다")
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
            d["shop"]["labs"][0] = d["starts"][1]
            d["build"]["unlock"][0] = d["starts"][0]
            d["options"]["core"]["at"] = [106, 99]                         # 들어가는 자리 바로 옆
        d = recipe.load(MINE, ON)
        spots(d)
        path = os.path.join(self.tmp.name, "spoiled.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        code, said = self.make(path, "--check", games="6")
        self.assertNotEqual(code, 0)
        for word in ("shop.labs", "build.unlock", "핵이 소굴에 들어가는 자리에서|core.reach 안"):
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
