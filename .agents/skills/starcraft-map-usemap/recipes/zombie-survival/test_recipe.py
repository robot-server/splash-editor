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

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import engine  # noqa: E402
import form  # noqa: E402
import quality  # noqa: E402
import recipe  # noqa: E402

EX = os.path.join(HERE, "examples")
TOWN, MINE = os.path.join(EX, "old-town.json"), os.path.join(EX, "snow-mine.json")
P8, P12 = "Player 8", "Player 12"
# 변수 칸을 고르는 데만 쓰는 가짜 건물 이름. 해석기에서는 이름이 다르기만 하면 된다.
STATS = {str(i): {"name": f"Zerg Test {i}", "staredit_group": 0x11} for i in range(60)}


def design(path=TOWN, **sets):
    d = recipe.load(path, settings=[f"{k.replace('__', '.')}={v}" for k, v in sets.items()])
    d["_count"] = Counter({"cash": 100, "ammo": 60, "food": 60, **{r: 5 for r in d["recruits"]}})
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
        self.d, self.u = d, d["units"]
        maker = engine.Script(d, STATS)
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
        self.deaths, self.switch, self.money, self.friend = Counter(), {}, Counter(), {}
        self.timer = self.clock = 0.0
        self.ended, self.said, self.healed = {}, [], 0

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
        building = u[1] in (engine.BEACON, self.u["upgrader"])
        return unit in (u[1], "Any unit") or (unit == "Men" and not building)

    def find(self, who, unit, loc=None):
        return [u for u in self.units if u[0] == who and self.fits(u, unit) and self.inside(u, loc)]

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
            return self.test(len(self.find(who, a[1], a[2])), a[3], int(a[4]))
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

    QUIET = {"Preserve Trigger", "Wait", "Comment", "Center View", "Minimap Ping", "Play WAV", "Order", "Set Mission Objectives",
             "Leader Board Points", "Leaderboard Computer Players"}

    def act(self, me, name, a):
        if name in self.QUIET:
            return
        a = [me if x == "Current Player" else x for x in a]
        change = lambda old, how, n: {"Set To": n, "Add": old + n, "Subtract": max(0, old - n)}[how]
        if name == "Set Deaths":
            self.deaths[a[0], a[1]] = change(self.deaths[a[0], a[1]], a[2], int(a[3]))
        elif name == "Set Switch":
            self.switch[a[0]] = a[1] == "set"               # 난수는 늘 0 으로 둔다
        elif name in ("Set Resources", "Set Score"):
            self.money[a[0], a[3]] = change(self.money[a[0], a[3]], a[1], int(a[2]))
        elif name == "Set Countdown Timer":
            self.timer = change(self.timer, a[0], int(a[1]))
        elif name == "Set Alliance Status":
            self.friend[me, a[0]] = a[1]
        elif name == "Create Unit":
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
            for u in self.find(a[0], a[1], a[3]):
                u[2:] = self.mid(a[4])
        elif name == "Move Location":
            got = self.find(a[0], a[1], a[2])
            x, y = got[0][2:] if got else self.mid(a[2])
            x0, y0, x1, y1 = self.box[a[3]]
            w, h = (x1 - x0) // 2, (y1 - y0) // 2
            self.box[a[3]] = [x - w, y - h, x + w, y + h]
        elif name == "Modify Unit Hit Points":
            self.healed += 1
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

    def test_format_page_matches_the_table(self):
        with open(os.path.join(HERE, "FORMAT.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), form.table(), "python3 form.py > FORMAT.md 로 다시 쓰세요")

    def test_no_design_shows_the_guide(self):
        with self.assertRaisesRegex(SystemExit, "정해진 맵을 만들지 않습니다"):
            recipe.main(["x.scx"])


class Words(unittest.TestCase):
    """트리거에 나오는 글은 모두 설계에서 와야 한다."""

    MARK = "@@"

    def marked(self, path):
        d = design(path)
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

    def test_goods_stay_and_empty_slots_only_shrink_what_you_get(self):
        for people in range(1, 7):
            w = World(design(absent_loot=0.14), people)
            goods = [w.u[k] for k in engine.ITEMS]
            helpers = [w.u[r] for r in w.d["recruits"]]
            w.units += [[P12, u, 5, 5] for u in goods for _ in range(20)] + [[P12, u, 5, 5] for u in helpers for _ in range(5)]
            w.cycle()
            left = [len(w.find(P12, u)) for u in helpers]
            self.assertEqual(left, [5 - round(5 * 0.14 * (6 - people))] * len(helpers))
            w.run(60)
            self.assertEqual([len(w.find(P12, u)) for u in goods], [20] * len(goods), "놓인 물건이 저절로 사라지면 안 된다")
            self.assertEqual([len(w.find(P12, u)) for u in helpers], left, "첫 바퀴가 지난 뒤에 동료가 사라지면 안 된다")
            before = w.money["Player 1", "ore"]
            w.place(P12, "cash", "home 1")
            w.run(0.5)
            self.assertEqual(w.money["Player 1", "ore"] - before, engine.portion(w.d, w.d["pickups"]["cash"][0], 6 - people))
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
        w = self.world()
        w.run(5)
        w.drop(w.find(P12, "Any unit", "box 0"))
        w.run(0.5)
        self.assertEqual(len(w.find(P12, "Any unit", "box 0")), sum(w.d["boxes"][0]["drop"].values()))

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

    def test_night_grows_with_people_and_dawn_clears(self):
        seen = []
        for people in (1, 3):
            w = self.world(people=people, **{**SHORT, "clock.night": 90, "clock.timer": 5})
            self.assertEqual(w.foes(), 0, "첫 낮은 안전하다")
            w.run(8 + 88)
            seen.append(w.foes())
            w.place(P8, w.d["foes"][0], "den 0")
            w.run(3)
            self.assertEqual((w.foes(), w.foes("den 0")), (0, 1), "아침에는 거리의 적만 죽는다")
        cap = w.d["nights"][0]["cap"]
        self.assertGreaterEqual(seen[0], cap)
        self.assertGreaterEqual(seen[1], 3 * cap)
        self.assertLess(seen[1], 3 * cap + 12)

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
            d["map"]["rows"] = [r[:30] + "##" + r[32:] if i < 48 else r for i, r in enumerate(d["map"]["rows"])]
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
            d["map"]["rows"] = [r[:30] + ("##" if not 22 <= i <= 25 else r[30:32]) + r[32:] if i < 48 else r for i, r in enumerate(d["map"]["rows"])]
        self.refused("타일보다 좁습니다", self.spoil(thin), games="6")

    def test_empty_field(self):
        def field(d):
            d["map"]["rows"] = ["." * 64 if i < 48 else r for i, r in enumerate(d["map"]["rows"])]
        self.refused("비어 있습니다|벽 덩어리", self.spoil(field))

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

    def test_more_on_top(self):
        code, said = self.make(MINE, "--add", os.path.join(EX, "extra-hire.json"), "--extra-triggers", os.path.join(EX, "extra-bonus.txt"), games="30")
        self.assertEqual(code, 0, said)
        c = engine.scmap.Cli(os.path.join(self.tmp.name, "made.scx"))
        d = recipe.load(MINE, [os.path.join(EX, "extra-hire.json")])
        quality.check_saved(d, c)                          # 저장본의 시계와 체력을 다시 읽어 견준다
        c.edit("unitdef", "set", c.path, d["units"]["food"], "--default", "on")
        with self.assertRaisesRegex(SystemExit, "이름이 게임에 나오지 않습니다: " + d["units"]["food"]):
            quality.check_saved(d, c)
        d["clock"]["timer"], d["stats"]["hero"]["hp"] = 50, 1
        with self.assertRaisesRegex(SystemExit, "화면 시계가(.|\n)*체력"):
            quality.check_saved(d, c)


if __name__ == "__main__":
    unittest.main()
