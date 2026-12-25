"""미로 디펜스 레시피 검사: python3 test_recipe.py [Flow|Roads|Choices|Built]

트리거를 글에서 읽어 한 바퀴씩 실제로 돌려 본다. 원본 맵은 쓰지 않는다. SPLASH_CLI 와 SC_INSTALL 이 필요하다.
Built 만 맵을 만들어 본다.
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

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import recipe     # noqa: E402
import balance    # noqa: E402
import terrain    # noqa: E402

MARK = "◆"
HANGUL = re.compile("[가-힣]")
STATS = recipe.unit_table() if os.environ.get("SC_INSTALL") else None
SHORT = {"first_wait": 6, "waves": [
    {"wait": 12, "groups": [["walker", 3, 10, 1]]},
    {"wait": 12, "groups": [["swarm", 5, 10, .5], ["shield", 2, 20, 1]]},
    {"wait": 12, "groups": [["boss", 1, 30, 1], ["swarm", 3, 20, .5], ["walker", 2, 20, 1]]}]}


def split(text):
    """쉼표로 나누되 따옴표 안은 그대로 둔다."""
    return [a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,"]+', text) if a.strip()]


def parse(text):
    out = []
    for block in re.findall(r"Trigger\((.*?)\)\{\s*Conditions:\n(.*?)\nActions:\n(.*?)\}", text, re.S):
        rows = [[(m[1], split(m[2])) for m in re.finditer(r"^\t(?:;)?([A-Za-z ]+)\((.*)\);$", part, re.M)] for part in block[1:]]
        out.append(([int(n) for n in re.findall(r'"Player (\d)"', block[0])], *rows))
    return out


class Game:
    """트리거 해석기. 적은 받은 명령대로 똑바로 걷고, 걸은 거리가 kill 타일을 넘으면 죽는다."""
    QUIET = {"Center View", "Set Alliance Status", "Run AI Script", "Set Mission Objectives", "Leader Board Points",
             "Leaderboard Computer Players", "Minimap Ping", "Preserve Trigger", "Wait", "Comment"}

    def __init__(self, plan, seats=(1,), kill=None, leave=None):
        self.plan, self.seats, self.kill, self.leave = plan, set(seats), kill, leave or {}
        self.triggers = [t for t in parse(plan.triggers()) if any(name != "Wait" for name, _a in t[2])]
        self.done, self.deaths, self.score = set(), {}, {}
        self.ore = dict.fromkeys(recipe.SEATS, 0)
        self.foes, self.army, self.texts, self.result = [], {p: [] for p in recipe.SEATS}, {p: [] for p in recipe.SEATS}, {}
        self.places, self.time, self.clock = plan.locations(), 0.0, 0.0
        self.stand = {}                    # 사람 → 민간인이 올라가 있는 로케이션
        self.moved, self.paths, self.born, self.escaped = [], [], [], 0
        self.speed = {plan.name(plan.cast[r]["id"]): e["speed"] * recipe.FRAMES * recipe.CYCLE for r, e in plan.enemies.items()}
        self.order = {q: [i for i, t in enumerate(self.triggers) if q in t[0]] for q in range(1, 9)}

    @staticmethod
    def test(value, how, number):
        return {"At least": value >= number, "At most": value <= number, "Exactly": value == number}[how]

    @staticmethod
    def change(table, key, how, number):
        now = table.get(key, 0)
        table[key] = max(0, {"Set To": number, "Add": now + number, "Subtract": now - number}[how])

    def who(self, word, me):
        return me if word == "Current Player" else int(word.split()[-1])

    def inside(self, foe, place):
        x0, y0, x1, y1 = self.places[place]
        return x0 - 12 <= foe["x"] <= x1 + 12 and y0 - 12 <= foe["y"] <= y1 + 12

    def holds(self, me, name, a):
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return self.test(self.time, a[0], int(a[1]))
        if name == "Countdown Timer":
            return self.test(self.clock, a[0], int(a[1]))
        if name == "Accumulate":
            return self.test(self.ore[self.who(a[0], me)], a[1], int(a[2]))
        if name == "Deaths":
            return self.test(self.deaths.get((self.who(a[0], me), a[1]), 0), a[2], int(a[3]))
        if name == "Command":
            return self.test(sum(f["owner"] == self.who(a[0], me) for f in self.foes), a[2], int(a[3]))
        if name == "Bring":
            who = self.who(a[0], me)
            if who > 4:
                n = sum(f["owner"] == who and f["kind"] == a[1] and self.inside(f, a[2]) for f in self.foes)
            elif a[1] == "Men":
                n = len(self.army[who]) if a[2].endswith("arrive") else 0
            else:
                n = int(self.stand.get(who) == a[2])
            return self.test(n, a[3], int(a[4]))
        raise AssertionError(f"모르는 조건: {name}")

    def act(self, me, name, a):
        if name in self.QUIET:
            return
        if name == "Display Text Message":
            self.texts[me].append(a[-1])
        elif name in ("Victory", "Defeat"):
            self.result.setdefault(me, name)
        elif name == "Set Deaths":
            self.change(self.deaths, (self.who(a[0], me), a[1]), a[2], int(a[3]))
        elif name == "Set Resources":
            self.change(self.ore, self.who(a[0], me), a[1], int(a[2]))
        elif name == "Set Score":
            self.change(self.score, self.who(a[0], me), a[1], int(a[2]))
        elif name == "Set Countdown Timer":
            self.clock = int(a[1])
        elif name == "Create Unit":
            self.army[me].append(a[1])
        elif name == "Create Unit with Properties":
            x0, y0, x1, y1 = self.places[a[3]]
            self.foes.append({"owner": me, "kind": a[1], "x": (x0 + x1) / 2, "y": (y0 + y1) / 2, "to": None, "far": 0,
                              "path": [], "slot": int(a[4])})
            self.born.append((round(self.time, 1), me, a[1]))
        elif name == "Order":
            who = self.who(a[0], me)
            x0, y0, x1, y1 = self.places[a[3]]
            for f in self.foes:
                if f["owner"] == who and self.inside(f, a[2]):
                    f["to"], f["name"] = ((x0 + x1) / 2, (y0 + y1) / 2), a[3]
        elif name == "Kill Unit":
            for f in [f for f in self.foes if f["owner"] == self.who(a[0], me)]:
                self.foes.remove(f)
                self.change(self.deaths, (f["owner"], f["kind"]), "Add", 1)
        elif name == "Remove Unit":
            self.foes = [f for f in self.foes if f["owner"] != self.who(a[0], me)]
        elif name == "Remove Unit At Location":
            if a[0] == "Player 12":
                self.moved.append(a[3])
                return
            f = next(f for f in self.foes if f["owner"] == me and f["kind"] == a[1] and self.inside(f, a[3]))
            self.foes.remove(f)
            self.paths.append(f["path"])
            self.escaped += 1
        elif name == "Move Unit":
            self.moved.append(a[4])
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
        for f in list(self.foes):
            if f["to"]:                    # 한 바퀴에 여러 번 받은 명령은 마지막 것만 남는다
                if f["path"][-1:] != [f["name"]]:
                    f["path"].append(f["name"])
                dx, dy = f["to"][0] - f["x"], f["to"][1] - f["y"]
                d, go = math.hypot(dx, dy), self.speed.get(f["kind"], 10)
                if d:
                    f["x"] += dx * min(1, go / d)
                    f["y"] += dy * min(1, go / d)
                f["far"] += min(d, go) / 32
            if self.kill and f["far"] >= self.kill:
                self.foes.remove(f)
                self.change(self.deaths, (f["owner"], f["kind"]), "Add", 1)
        self.seats -= {p for p, at in self.leave.items() if self.time >= at}

    def run(self, seconds=2000, until=None):
        while self.time < seconds and not (until and until(self)):
            self.step()
            if self.seats and self.seats <= set(self.result):
                break
        return self

    def var(self, player, name):
        return self.deaths.get((player, name), 0)


@unittest.skipUnless(STATS, "SC_INSTALL 이 필요하다")
class Flow(unittest.TestCase):
    def plan(self, **more):
        return recipe.Plan(STATS, rules={**copy.deepcopy(SHORT), **more})

    def test_every_party_wins(self):
        for seats in ((1,), (3,), (2, 4), (1, 2, 3, 4)):
            g = Game(self.plan(), seats, kill=60).run()
            self.assertEqual(g.result, dict.fromkeys(seats, "Victory"), seats)
            self.assertEqual({who - 4 for _t, who, _k in g.born}, set(seats))
            self.assertEqual(len(g.born), 16 * len(seats))
            self.assertEqual(g.var(8, recipe.LIVES), 20 * len(seats))

    def test_income(self):
        g = Game(self.plan(), (2,), kill=60).run()
        r = self.plan().rules
        earned = sum(n * r["enemies"][k]["bounty"] for w in SHORT["waves"] for k, n, *_r in w["groups"])
        self.assertEqual(g.ore[2], r["start_minerals"] + earned + 2 * r["wave_grant"])

    def test_idle_loses(self):
        """가만히 있으면 지고, 몇 웨이브까지 버텼는지 알려 준다."""
        g = Game(self.plan(lives=8), (1, 2)).run()
        self.assertEqual(g.result, {1: "Defeat", 2: "Defeat"})
        self.assertIn("웨이브까지", g.texts[1][-1])
        self.assertIn(self.plan().line(self.plan().theme["leak"]), g.texts[1])

    def test_leak_costs(self):
        """모두 놓치면 일반 적은 1씩, 보스는 5가 줄어 20이 준다. 하나만 남아도 이긴다."""
        for lives, end in ((21, "Victory"), (20, "Defeat")):
            g = Game(self.plan(lives=lives), (1,)).run()
            self.assertEqual((g.result, g.var(8, recipe.LIVES)), ({1: end}, lives - 20))

    def test_player_leaves(self):
        """도중에 나간 자리의 적은 사라지고 남은 사람은 끝까지 간다."""
        g = Game(self.plan(), (1, 3), kill=60, leave={3: 15}).run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertFalse([t for t, who, _k in g.born if who == 7 and t > 18])

    def test_shop(self):
        plan = self.plan(first_wait=600)
        for i, role in enumerate(("gunner", "cannon", "caster"), 1):
            g = Game(plan, (4,))
            g.run(1)
            g.stand[4] = f"4 shop{i}"
            g.run(15)
            cost = plan.rules["roles"][role]["cost"]
            n = min(plan.rules["start_minerals"] // cost, recipe.CROWD)
            self.assertEqual(g.army[4], [plan.name(plan.cast[role]["id"])] * n)
            self.assertEqual(g.ore[4], plan.rules["start_minerals"] - n * cost)
            self.assertIn(plan.line(plan.theme["poor"], cost=cost), g.texts[4])

    def test_crowded(self):
        """산 유닛을 옮기지 않으면 더 팔지 않고 돈도 받지 않는다."""
        plan = self.plan(first_wait=600, start_minerals=2000)
        g = Game(plan)
        g.run(1)
        g.stand[1] = "1 shop1"
        g.run(20)
        self.assertEqual((len(g.army[1]), g.ore[1]), (recipe.CROWD, 2000 - 50 * recipe.CROWD))
        self.assertIn(plan.line(plan.theme["crowded"]), g.texts[1])

    def test_hopeless_text(self):
        """웨이브 번호와 적 소개가 웨이브마다 한 번씩 나온다."""
        g = Game(self.plan(), (1,), kill=60).run()
        for i in range(1, 4):
            self.assertEqual(sum(f"웨이브 {i} / 3" in x for x in g.texts[1]), 1)
        self.assertEqual(sum("보스" in x for x in g.texts[1]), 1)

    def test_full_length(self):
        """정해 둔 웨이브가 처음부터 끝까지 다 나온다."""
        plan = recipe.Plan(STATS)
        g = Game(plan, (1,), kill=30).run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertEqual(len(g.born), sum(n for w in plan.waves for _k, n, *_r in w["groups"]))


@unittest.skipUnless(STATS, "SC_INSTALL 이 필요하다")
class Roads(unittest.TestCase):
    def test_every_way(self):
        """골짜기를 어떻게 열어도 적은 모든 자리를 차례로 거쳐 출구까지 간다."""
        rules = {**copy.deepcopy(SHORT), "first_wait": 6, "lives": 200,
                 "waves": [{"wait": 9, "groups": [["swarm", 2, 50, 1], ["shield", 2, 50, 1], ["boss", 1, 50, 1]]}]}
        plan = recipe.Plan(STATS, rules=rules)
        ids = list(plan.loops)
        for bits in range(8):
            opened = [x for i, x in enumerate(ids) if bits >> i & 1]
            seat = bits % 4 + 1
            g = Game(plan, (seat,))
            g.run(.3)
            for x in opened:
                g.deaths[seat, recipe.LOOP_VARS[ids.index(x)]] = 1
            g.run()
            want, at = [], "spawn"
            while at != "exit":
                at = plan.onward(at, opened)
                want.append(f"{seat} {at}")
            self.assertEqual(len(g.paths), 5, opened)
            for path in g.paths:
                self.assertEqual(path, want, opened)

    def test_open_in_the_middle(self):
        """적이 걷는 도중에 골짜기를 열어도 멈추는 적이 없다."""
        rules = {**copy.deepcopy(SHORT), "lives": 500, "start_minerals": 5000,
                 "waves": [{"wait": 30, "groups": [["swarm", 20, 50, .6], ["walker", 12, 50, 1], ["boss", 4, 50, 3]]}]}
        plan = recipe.Plan(STATS, rules=rules)
        g = Game(plan)
        for i, at in ((2, 20), (1, 27), (3, 34)):
            g.run(at)
            g.stand[1] = f"1 sign{i}"
        g.run(400)
        self.assertEqual((g.escaped, g.result), (36, {1: "Victory"}))
        self.assertEqual(g.ore[1], 5000 - 3 * plan.rules["loop_cost"])     # 한 번씩만 받는다
        self.assertEqual(len(g.moved), 6)                                  # 비콘이 사라지고 표시가 지름길로 옮겨 간다

    def test_lanes_apart(self):
        """한 자리의 로케이션은 다른 자리의 길에 닿지 않는다."""
        plan = recipe.Plan(STATS)
        for name, (x0, y0, x1, y1) in plan.locations().items():
            seat = int(name[0])
            left, top = 48 * 32 * (seat in (2, 4)), 64 * 32 * (seat > 2)
            self.assertTrue(left <= x0 < x1 <= left + 48 * 32 and top <= y0 < y1 <= top + 64 * 32, name)

    def test_loops_are_worth_it(self):
        plan = recipe.Plan(STATS)
        road = balance.Road(plan)
        self.assertGreater(road.length(set(plan.loops)), 1.7 * road.length(set()))


@unittest.skipUnless(STATS, "SC_INSTALL 이 필요하다")
class Balance(unittest.TestCase):
    def test_choices_matter(self):
        """섞으면 이기고, 한 가지만 되풀이하면 진다."""
        plan = recipe.Plan(STATS)
        road, hill = balance.Road(plan), plan.layout["hill"]
        won = {s: balance.play(plan, hill, s, "보통", 3, road)["win"] for s in balance.STYLES}
        self.assertTrue(won["섞기"] and won["길 하나 먼저"], won)
        other = recipe.Plan(STATS, {"gunner": "히드라", "cannon": "드라군", "walker": "골리앗", "boss": "토라스크"})
        self.assertTrue(balance.play(other, hill, "섞기", "보통", 3)["win"])
        self.assertFalse(balance.play(other, hill, "마린만", "보통", 3)["win"])
        for style in ("유닛만", "마린만", "골리앗만", "템플러만", "가만히"):
            self.assertFalse(won[style], won)


def marked(value):
    """테마의 모든 글에 표시를 붙인다."""
    if isinstance(value, dict):
        return {k: marked(v) for k, v in value.items()}
    if isinstance(value, list):
        return [marked(v) for v in value]
    return "\n".join(MARK + line for line in value.split("\n"))


def unmarked(text):
    return [x for x in re.split(r"\\r\\n|\r\n|\r|\n", text) if HANGUL.search(x) and MARK not in x]


@unittest.skipUnless(STATS, "SC_INSTALL 이 필요하다")
class Choices(unittest.TestCase):
    def test_text_from_theme(self):
        """맵에 보이는 글은 모두 테마에서 온다."""
        plan = recipe.Plan(STATS, theme=marked(recipe.load("theme.json")))
        shown = re.findall(r'"([^"]*)"', plan.triggers() + plan.briefing()) + list(plan.names().values())
        self.assertGreater(sum(MARK in x for x in shown), 40)
        self.assertEqual([y for x in shown for y in unmarked(x)], [])

    def test_plain_korean(self):
        plan = recipe.Plan(STATS)
        shown = plan.triggers() + plan.briefing() + "".join(plan.names().values())
        self.assertNotRegex(shown, r"[을은이]\((를|는|가)\)|으\(로\)|\$\{")
        self.assertIn("마린으로는", shown)
        self.assertIn("히드라로는", recipe.Plan(STATS, {"gunner": "히드라", "walker": "벌처"}).triggers())

    def test_swap(self):
        """유닛을 바꾸면 트리거·견본·능력치·사거리 업그레이드·글이 함께 바뀐다."""
        old, new = recipe.Plan(STATS), recipe.Plan(STATS, {"gunner": "히드라", "walker": "골리앗", "cannon": "드라군",
                                                           "boss": "토라스크"})
        self.assertNotIn("Terran Marine", new.triggers() + new.briefing())
        self.assertIn("Zerg Hydralisk", new.triggers())
        self.assertIn("히드라", new.line(new.theme["objectives"]))
        self.assertEqual(new.start_upgrades(), {28, 33})
        self.assertIn(38, [u[0] for u in new.units()])
        self.assertNotIn(0, [u[0] for u in new.units()])
        self.assertIn(38, new.definitions())
        self.assertEqual(len(old.units()), len(new.units()))
        # 싼 유닛은 바꿔도 방어력 높은 적을 거의 못 뚫고, 센 유닛은 뚫는다
        armor, guns = new.enemies["shield"]["armor"], new.guns
        self.assertLess(guns["gunner"]["damage"] - armor, guns["gunner"]["damage"] / 6)
        self.assertGreater(guns["cannon"]["damage"] - armor, guns["cannon"]["damage"] / 3)

    def test_defaults_untouched(self):
        """유닛을 안 바꾸면 rules.json 의 수치가 그대로 들어간다."""
        plan = recipe.Plan(STATS)
        for role, e in plan.rules["enemies"].items():
            self.assertEqual((plan.enemies[role]["hp"], plan.enemies[role]["armor"]), (e["hp"], e["armor"]))
        for role in ("gunner", "cannon"):
            self.assertEqual(plan.guns[role]["damage"], plan.rules["roles"][role]["damage"])

    def test_every_unit(self):
        """목록의 유닛은 어느 역할에 넣어도 끝까지 간다."""
        for row in recipe.load("units.json")["guns"]:
            recipe.Plan(STATS, {row["role"]: row["label"], "walker": "아콘"}).triggers()
        for row in recipe.load("units.json")["enemies"]:
            if row["label"] in ("마린", "골리앗", "저글링", "질럿", "울트라"):
                continue
            plan = recipe.Plan(STATS, {"walker": row["label"]}, rules=copy.deepcopy(SHORT))
            self.assertEqual(Game(plan, kill=60).run().result, {1: "Victory"}, row["label"])

    def test_refused(self):
        for chosen in ({"swarm": "뮤탈"}, {"walker": "다크 템플러"}, {"gunner": "시즈 탱크"}, {"boss": "메딕"},
                       {"walker": "마린"}, {"swarm": "질럿"}, {"gunner": "벌처"}, {"gunner": "골리앗"}, {"cannon": "마린"}, {"gunner": "없는유닛"}):
            with self.assertRaises(recipe.RecipeError, msg=str(chosen)):
                recipe.Plan(STATS, chosen)
        for rules in ({"waves": [{"wait": 5, "groups": [["swarm", 50, 50, 1]]}, {"wait": 5, "groups": [["swarm", 1, 5, 1]]}]},
                      {"waves": [{"wait": 5, "groups": [["ghost", 1, 50, 1]]}]}, {"waves": [{"wait": 5, "groups": []}]}):
            with self.assertRaises(recipe.RecipeError):
                recipe.Plan(STATS, rules=rules)

    def test_no_eud(self):
        for name, args in [(n, a) for t in parse(recipe.Plan(STATS).triggers()) for part in t[1:] for n, a in part]:
            self.assertNotIn("Memory", name)
            if name in ("Deaths", "Set Deaths"):
                self.assertRegex(args[0], r"^(Current Player|Player [1-8])$")

    def test_more(self):
        """웨이브·상점 한 줄과 추가 트리거를 얹어도 처음부터 끝까지 그대로 간다."""
        def read(name):
            with open(os.path.join(recipe.HERE, "examples", name), encoding="utf-8") as f:
                return f.read()
        rules = copy.deepcopy(SHORT)
        rules["waves"].append({"wait": 10, "groups": [["swarm", 4, 50, .5]]})
        rules["shop"] = recipe.load("rules.json")["shop"] + [{"id": "life", "gives": "life", "cost": 200, "amount": 2}]
        plan = recipe.Plan(STATS, rules=rules, extra=json.loads(read("bomb.json")),
                           extra_triggers=read("bonus.txt") + recipe.scmap.TRIGGER_SEP + read("bomb.txt"))
        g = Game(plan, (1,), kill=60)
        g.run(1)
        g.stand[1] = "1 shop4"
        g.run(1.5)
        g.stand = {}
        self.assertEqual(g.var(8, recipe.LIVES), 22)
        g.run(200, until=lambda g: g.ore[1] >= 400 and len(g.foes) >= 2)
        ore, n = g.ore[1], len(g.foes)
        g.stand[1] = "1 bomb"
        g.run(g.time + .1)
        self.assertEqual((g.foes, n >= 2), ([], True))
        self.assertLess(g.ore[1], ore)
        g.run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertEqual(len(g.born), 20)
        self.assertEqual((sum("보너스" in x for x in g.texts[1]), sum("폭탄" in x for x in g.texts[1])), (1, 1))


@unittest.skipUnless(STATS and os.environ.get("SPLASH_CLI"), "SPLASH_CLI 와 SC_INSTALL 이 필요하다")
class Built(unittest.TestCase):
    """맵 한 장을 만들어 본다. 글마다 표시를 붙여 두어 표시 없는 한글이 있는지도 함께 본다."""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.map = os.path.join(cls.work.name, "t.scx")
        cls.plan = recipe.Plan(STATS, theme=marked(recipe.load("theme.json")))
        cls.hills = recipe.build(cls.plan, cls.map)
        chk = cls.map + ".chk"
        cls.cli("chk", cls.map, chk)
        with open(chk, "rb") as f:
            cls.sections = dict(recipe.read_sections(f.read()))

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    @staticmethod
    def cli(*args):
        return subprocess.run([os.environ["SPLASH_CLI"], *args], check=True, capture_output=True).stdout.decode("utf-8", "replace")

    def test_roundtrip(self):
        self.assertIn("통과", self.cli("roundtrip", self.map))

    def test_strings(self):
        blob = bytes(self.sections.get("STRx") or self.sections["STR "])
        texts = [t.decode("utf-8", "ignore") for t in blob.split(b"\0")]
        self.assertGreater(sum(MARK in t for t in texts), 40)
        self.assertEqual([y for t in texts for y in unmarked(t)], [])

    def test_hill(self):
        """모의가 쓰는 언덕 칸이 실제 지형과 맞고, 네 자리의 넓이가 비슷하다."""
        ours = set(self.plan.layout["hill"])
        for seat, cells in self.hills.items():
            self.assertLess(len(ours - cells) / len(ours), .05, seat)

    def test_units(self):
        self.assertEqual(len(self.sections["UNIT"]) // 36, len(self.plan.units()))


if __name__ == "__main__":
    unittest.main()
