"""거점 밀기 레시피 검사: python3 test_recipe.py   (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)

트리거는 이 파일의 작은 해석기로 돌린다. 싸움은 정해진 비율로 잡고 정해진 때에 건물을 부수는 것으로
대신하므로, 진행이 멈추지 않는지와 승패가 맞게 나는지만 본다. 난이도는 balance.py 가 본다.
"""
import json
import os
import re
import subprocess
import tempfile
import unittest

import recipe
import scmap

STATS = recipe.unit_table()
CYCLE = recipe.CYCLE
ORDER = ["gate", "pool", "den", "nest", "cavern", "tunnel", "core"]
EXAMPLES = os.path.join(recipe.HERE, "examples")
MARK = "※"
QUIET = {"Set Alliance Status", "Run AI Script", "Center View", "Set Mission Objectives", "Leaderboard Computer Players",
         "Leader Board Points", "Minimap Ping", "Preserve Trigger"}


def parse(text):
    out = []
    for block in text.split(scmap.TRIGGER_SEP):
        owners = [int(n) for n in re.findall(r"Player (\d+)", block[:block.index("{")])]
        head, body = block.split("Actions:")
        rows = [[(name, [a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,]+', args)])
                 for name, args in re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M)] for part in (head, body)]
        out.append({"owners": owners, "when": rows[0], "do": rows[1], "done": set()})
    return out


class Game:
    """트리거 해석기. smash 는 [(거점, 초)], kill 은 한 바퀴에 잡는 적의 비율이다."""

    def __init__(self, plan, seats, smash=(), kill=.5, leave=None):
        self.rows, self.plan, self.kill = parse(plan.triggers()), plan, kill
        self.present, self.smash, self.leave = set(seats), list(smash), leave or {}
        self.deaths, self.score, self.ore, self.switch, self.result = {}, {}, {}, set(), {}
        self.countdown, self.time, self.said, self.raids = 0, 0.0, [], []
        self.foes, self.made = [], {}          # [유닛, 로케이션, 남은 주기]
        self.stands = {}                       # 자리 → 서 있는 로케이션
        self.given, self.elites, self.healed, self.moves, self.beaten = [], [], [], [], 0
        self.hq, self.where = True, {f"site-{s['id']}": plan.building(s) for s in plan.sites}
        self.standing = set(self.where.values())
        self.boss = plan.name(plan.foes["boss"]["id"])

    def who(self, word, me):
        return me if word == "Current Player" else int(word.split()[-1])

    @staticmethod
    def compare(value, how, number):
        return {"At least": value >= int(number), "At most": value <= int(number), "Exactly": value == int(number)}[how]

    def count(self, owner, unit, place=None):
        if owner == recipe.FOE:
            men = sum(unit in ("Men", f[0]) and place in (None, f[1]) for f in self.foes)
            return men + (unit in self.standing)
        if owner == recipe.ALLY:
            return int(self.hq)
        return int(self.stands.get(owner) == place)

    def holds(self, me, name, a):
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return self.compare(self.time / .672, *a)
        if name == "Countdown Timer":
            return self.compare(self.countdown, *a)
        if name == "Deaths":
            return self.compare(self.deaths.get((self.who(a[0], me), a[1]), 0), a[2], a[3])
        if name == "Score":
            return self.compare(self.score.get((self.who(a[0], me), a[1]), 0), a[2], a[3])
        if name == "Accumulate":
            return self.compare(self.ore.get(self.who(a[0], me), 0), a[1], a[2])
        if name == "Bring":
            return self.compare(self.count(self.who(a[0], me), a[1], a[2]), a[3], a[4])
        if name == "Command":
            return self.compare(self.count(self.who(a[0], me), a[1]), a[2], a[3])
        if name == "Switch":
            return (a[0] in self.switch) == (a[1] == "set")
        raise AssertionError(f"모르는 조건 {name}")

    @staticmethod
    def change(table, key, how, number):
        old = table.get(key, 0)
        table[key] = max(0, {"Set To": int(number), "Add": old + int(number), "Subtract": old - int(number)}[how])

    def act(self, me, name, a):
        if name == "Set Deaths":
            self.change(self.deaths, (self.who(a[0], me), a[1]), a[2], a[3])
        elif name == "Set Score":
            self.change(self.score, (self.who(a[0], me), a[3]), a[1], a[2])
        elif name == "Set Resources":
            self.change(self.ore, self.who(a[0], me), a[1], a[2])
        elif name == "Set Countdown Timer":
            self.countdown = int(a[1]) + (self.countdown if a[0] == "Add" else 0)
        elif name == "Set Switch":
            self.switch.add(a[0])
        elif name == "Create Unit":
            if self.who(a[0], me) == recipe.FOE:
                self.foes += [[a[1], a[3], 0] for _ in range(int(a[2]))]
                self.made[a[3]] = self.made.get(a[3], 0) + int(a[2])
                if a[3].startswith("gate-"):
                    self.raids.append((self.time, a[3], int(a[2])))
            else:
                self.elites.append((me, a[1], int(a[2]), a[3]))
        elif name == "Order":
            for f in self.foes:
                if f[1] == a[2] and a[2] != "home":
                    f[1], f[2] = "way", 20
        elif name == "Modify Unit Hit Points":
            if me != recipe.FOE:          # 적의 트리거는 본부를 고치는 것이다
                self.healed.append((me, a[-1]))
        elif name == "Move Unit":
            self.moves.append((me, a[3], a[4]))
            self.stands[me] = a[4]
        elif name == "Give Units to Player":
            self.given.append((self.who(a[1], me), a[2], int(a[3]), a[4]))
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.append((round(self.time), me, a[1]))
        elif name not in QUIET:
            raise AssertionError(f"모르는 액션 {name}")

    def move(self):
        for f in self.foes:
            if f[1] == "way":
                f[2] -= 1
                if f[2] <= 0:
                    f[1] = "home"
        self.beaten = self.beaten + 1 if sum(f[1] == "home" for f in self.foes) > 60 else 0
        if self.beaten > 10:
            self.hq = False
        dead = self.foes[:round(len(self.foes) * self.kill + .49)] if self.kill else []
        self.foes = self.foes[len(dead):]
        for i, f in enumerate(dead):
            seat = sorted(self.present)[i % len(self.present)]
            number = next(int(k) for k, s in STATS.items() if s["name"] == f[0])
            self.change(self.score, (seat, "Kills"), "Add", STATS[str(number)]["destroy_score"])

    def cycle(self):
        for seat, when in self.leave.items():
            if self.time >= when:
                self.present.discard(seat)
        while self.smash and self.time >= self.smash[0][1]:
            self.standing.discard(self.where[f"site-{self.smash.pop(0)[0]}"])
        for me in sorted(self.present) + [recipe.ALLY, recipe.FOE]:
            for row in self.rows:
                if me in row["owners"] and me not in row["done"] and me not in self.result and all(self.holds(me, *c) for c in row["when"]):
                    if not any(n == "Preserve Trigger" for n, _a in row["do"]):
                        row["done"].add(me)
                    for call in row["do"]:
                        self.act(me, *call)
        self.move()
        self.time += CYCLE
        self.countdown = max(0, self.countdown - CYCLE / .672)

    def run(self, limit=3000):
        while self.time < limit and len(self.result) < len(self.present):
            self.cycle()
        return self


def schedule(order=ORDER, every=80):
    return [(k, every * (i + 1)) for i, k in enumerate(order)]


def raid_sizes(game):
    """습격마다 나온 수. 한 습격은 같은 때에 나온다."""
    out = {}
    for t, _gate, n in game.raids:
        out[round(t, 2)] = out.get(round(t, 2), 0) + n
    return [out[t] for t in sorted(out)]


class Flow(unittest.TestCase):
    def setUp(self):
        self.plan = recipe.Plan(STATS)

    def test_every_party_wins(self):
        """누가 앉든 이기고, 지키는 적과 쏟아지는 적이 사람 수만큼 나온다."""
        for bits in range(1, 16):
            seats = [p for p in range(1, 5) if bits >> p - 1 & 1]
            with self.subTest(seats=seats):
                g = Game(self.plan, seats, schedule()).run()
                self.assertEqual(g.result, dict.fromkeys(seats, "Victory"))
                for s in self.plan.sites:
                    want = sum(sum(w.values()) for w in [s["guards"], *s["bursts"]]) * len(seats)
                    self.assertEqual(g.made[f"site-{s['id']}"], want, s["id"])

    def test_waiting_loses(self):
        """아무것도 부수지 않으면 습격이 커지다가 진다."""
        for seats in ([1], [1, 2, 3, 4]):
            g = Game(self.plan, seats, kill=0).run()
            self.assertEqual(set(g.result.values()), {"Defeat"})
            sizes = raid_sizes(g)
            self.assertGreater(sizes[-1], sizes[0])

    def test_raids_shrink_after_break(self):
        r = self.plan.rules
        late = r["first_raid"] + r["raid_every"] * 6 + 5
        g = Game(self.plan, [1], [("gate", late)])
        while g.time < late + r["calm"] + 10:
            g.cycle()
        sizes = raid_sizes(g)
        self.assertGreater(sizes[-2], sizes[0] * 3)
        self.assertLess(sizes[-1], sizes[-2] / 2)
        gap = g.raids[-1][0] - late
        self.assertTrue(r["calm"] - 3 < gap < r["calm"] + 6, gap)

    def test_skipping_side_sites(self):
        """옆 거점은 건너뛰어도 이긴다. 대신 그 거점의 습격이 계속 온다."""
        g = Game(self.plan, [1], schedule(["gate", "pool", "nest", "core"])).run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertIn("gate-cavern", g.made)

    def test_any_order(self):
        """뒤 거점을 먼저 부숴도 막히지 않는다."""
        self.assertEqual(Game(self.plan, [2], schedule(ORDER[::-1])).run().result, {2: "Victory"})

    def test_boss_must_die(self):
        g = Game(self.plan, [1], schedule(["core"]), kill=0)
        while g.time < 160:
            g.cycle()
            g.beaten = 0          # 본부는 버틴다고 친다
        self.assertEqual(g.count(recipe.FOE, g.boss), 1)
        self.assertEqual(g.result, {})

    def test_player_leaves(self):
        g = Game(self.plan, [1, 3], schedule(), leave={3: 200}).run()
        self.assertEqual(g.result, {1: "Victory"})
        last = self.plan.sites[-1]
        self.assertEqual(g.made["site-core"], sum(sum(w.values()) for w in last["bursts"]) + 2 * sum(last["guards"].values()))

    def test_rewards(self):
        g = Game(self.plan, [1, 4], schedule()).run()
        rewards = {s["id"]: s["reward"] for s in self.plan.sites}
        lab, depot = self.plan.hero["lab"], self.plan.race["supply"]
        for seat in (1, 4):
            self.assertEqual([x for x in g.given if x[0] == seat and x[1] == lab], [(seat, lab, 1, f"yard{seat}")])
            self.assertEqual(sum(x[2] for x in g.given if x[0] == seat and x[1] == depot), self.plan.depots()[1] * self.plan.supply_steps())
            self.assertEqual(sum(x[2] for x in g.elites if x[0] == seat), rewards["cavern"]["elite"])
            self.assertGreaterEqual(g.ore[seat], self.plan.rules["start_minerals"] + sum(r.get("minerals", 0) for r in rewards.values()))
            self.assertEqual(g.score[seat, "Custom"], len(self.plan.sites))

    def test_kills_become_minerals(self):
        g = Game(self.plan, [1], kill=0)
        g.cycle()
        before = g.ore[1]
        g.score[1, "Kills"] = 1234
        for _ in range(3):
            g.cycle()
        self.assertEqual((g.ore[1] - before, g.score[1, "Kills"]), (24 * self.plan.ore, 34))

    def test_pads(self):
        """출격은 마지막으로 부순 자리로, 귀환은 본진으로. 회복은 본진에 적이 없을 때만."""
        g = Game(self.plan, [1], schedule(["gate", "pool"], 60), kill=1)
        g.stands[1] = "sortie"
        while g.time < 50:
            g.cycle()
        self.assertEqual(g.moves, [])
        while g.time < 130:
            g.cycle()
            if g.time > 122 and g.stands[1] == "land-gate":
                g.stands[1] = "sortie"
        self.assertEqual([m[2] for m in g.moves], ["land-gate", "land-pool"])
        g.stands[1] = "back-gate"
        g.cycle()
        self.assertEqual(g.stands[1], "arrive")
        g.stands[1], g.foes, g.kill = "clinic", [["Zerg Zergling", "home", 0]], 0
        g.cycle()
        self.assertEqual(g.healed, [])
        g.foes = []
        g.cycle()
        self.assertEqual(g.healed, [(1, "clinic")])


class More(unittest.TestCase):
    """더 얹기: 기본 진행이 그대로 남는지 본다."""

    def test_extra_triggers_leave_the_rest(self):
        base = recipe.Plan(STATS)
        plan = recipe.Plan(STATS, extra=os.path.join(EXAMPLES, "shop.json"), extra_triggers=os.path.join(EXAMPLES, "breather.trig"))
        self.assertTrue(plan.triggers().startswith(base.triggers() + scmap.TRIGGER_SEP))
        self.assertEqual(plan.units()[:len(base.units())], base.units())
        self.assertEqual(len(parse(plan.triggers())), len(parse(base.triggers())) + 3)
        one, two = (Game(p, [1, 2], schedule()).run() for p in (base, plan))
        self.assertEqual(one.result, two.result)
        self.assertEqual({k: v for k, v in one.made.items() if k.startswith("site-")}, {k: v for k, v in two.made.items() if k.startswith("site-")})
        self.assertTrue(any("늦어집니다" in text for _t, _p, text in two.said))

    def test_shop(self):
        g = Game(recipe.Plan(STATS, extra=os.path.join(EXAMPLES, "shop.json")), [1], kill=1)
        g.cycle()
        g.stands[1], g.ore[1] = "shop", 900
        g.cycle()
        self.assertEqual((g.ore[1], g.elites, g.stands[1]), (100, [(1, "Jim Raynor (Marine)", 1, "arrive")], "arrive"))

    def test_one_more_site(self):
        """목록에 하나를 더하면 거점이 하나 늘고, 앞의 거점은 그대로다."""
        base, plan = recipe.Plan(STATS), recipe.Plan(STATS, rules=os.path.join(EXAMPLES, "add_site.json"))
        self.assertEqual(len(plan.sites), len(base.sites) + 1)
        places = plan.locations()
        self.assertEqual({k: places[k] for k in base.locations()}, base.locations())
        g = Game(plan, [1], schedule(ORDER[:-1] + ["queen", "core"])).run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertEqual(g.made["site-queen"], 36)
        self.assertEqual(Game(plan, [1], schedule()).run().result, {1: "Victory"})


class Choices(unittest.TestCase):
    def test_every_unit(self):
        """고를 수 있는 유닛은 모두 만들어지고, 양쪽 능력치와 무기가 섞이지 않는다."""
        for row in recipe.load("units.json")["heroes"]:
            for foes in recipe.load("units.json")["foes"]:
                with self.subTest(unit=row["label"], foes=foes):
                    if recipe.load("units.json")["foes"][foes]["race"] == row["race"]:
                        with self.assertRaises(recipe.RecipeError):
                            recipe.Plan(STATS, row["label"], foes)
                        continue
                    plan, guns = recipe.Plan(STATS, row["label"], foes), {}
                    ours = {row["id"], row["elite"]}
                    self.assertFalse(ours & {plan.foes[r]["id"] for r in (*recipe.ROLES, "turret")})
                    for number, d in plan.definitions().items():
                        for g, (hit, more) in d["weapons"].items():
                            self.assertEqual(guns.setdefault(g, number in ours), number in ours, f"무기 {g}")
                            self.assertTrue(0 < hit < 65536 and more >= 0)
                    self.assertEqual(Game(plan, [1], schedule()).run().result, {1: "Victory"})

    def test_refused(self):
        for word in ("시즈 탱크", "럴커", "다크 템플러", "레이스", "SCV", "없는유닛"):
            with self.subTest(word=word), self.assertRaises(recipe.RecipeError):
                recipe.Plan(STATS, word)
        for rules in ({"모름": 1}, {"hero": {"모름": 1}}, {"add_sites": [dict(recipe.load("rules.json")["sites"][1])]}):
            with self.subTest(rules=rules), self.assertRaises(recipe.RecipeError):
                recipe.Plan(STATS, rules=rules)

    def test_hero_values(self):
        plan = recipe.Plan(STATS, rules={"hero": {"start": 9, "minerals": 25}})
        self.assertEqual(sum(u[0] == 0 for u in plan.units()), 9 * 4)
        self.assertEqual(plan.definitions()[0]["minerals"], 25)
        self.assertIn("9기", plan.briefing())

    def test_no_eud(self):
        text = recipe.Plan(STATS).triggers()
        self.assertNotRegex(text, r"Memory|Masked")
        self.assertTrue(all(1 <= int(n) <= 8 or int(n) == 12 for n in re.findall(r'"Player (\d+)"', text)))


def marked(plan):
    """맵에 나올 수 있는 글마다 표시를 붙인 테마. 데이터에서 오는 이름 칸도 모두 채운다."""
    def mark(v):
        if isinstance(v, str):
            return "\n".join(MARK + line if line else line for line in v.split("\n"))
        return [mark(x) for x in v] if isinstance(v, list) else {k: mark(x) for k, x in v.items()}
    theme = {k: v for k, v in recipe.load("theme.json").items() if not k.startswith("_")}
    theme["labels"] = {**plan.labels, "lab_gives": plan.hero["lab_gives"]}
    theme["buildings"] = {k: v[1] for k, v in plan.foes["buildings"].items()}
    return mark(theme)


class Built(unittest.TestCase):
    """맵을 만들어 연다. 글에는 모두 표시를 붙인다."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.path = os.path.join(cls.dir.name, "a.scx")
        cls.plan = recipe.Plan(STATS, "질럿", theme=marked(recipe.Plan(STATS, "질럿")))
        recipe.build(cls.plan, cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def cli(self, *args):
        return subprocess.run([scmap.find_cli(), *args], capture_output=True, text=True, check=True).stdout

    def test_roundtrip(self):
        self.assertIn("CHK 바이트 일치 : 예", self.cli("roundtrip", self.path))

    def test_all_text_comes_from_the_theme(self):
        """표시가 없는 한글이 맵에 하나도 없다."""
        cli = scmap.Cli(self.path, recipe.install())
        chk = self.path + ".chk"
        cli.run("chk", self.path, chk)
        with open(chk, "rb") as f:
            tables = [bytes(body) for name, body in recipe.read_sections(f.read()) if name in ("STR ", "STRx")]
        lines = [line for t in tables for s in t.split(b"\0") for line in re.split(r"[\r\n]+", s.decode("utf-8", "replace"))]
        korean = [line for line in lines if re.search("[가-힣]", line)]
        self.assertGreater(len(korean), 40)
        self.assertEqual([line for line in korean if MARK not in line], [])

    def test_shortcut_is_refused(self):
        """이웃과 벽 없이 이어지는 거점은 만들지 않는다."""
        extra = dict(recipe.load(os.path.join(EXAMPLES, "add_site.json"))["add_sites"][0], at=[66, 12])
        with self.assertRaisesRegex(recipe.RecipeError, "지름길"):
            recipe.build(recipe.Plan(STATS, rules={"add_sites": [extra]}), os.path.join(self.dir.name, "b.scx"))


if __name__ == "__main__":
    unittest.main()
