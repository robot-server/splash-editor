"""부대 막기 레시피 검사: python3 test_recipe.py   (SPLASH_CLI 와 SC_INSTALL 이 있어야 한다)

트리거는 이 파일의 작은 해석기로 돌린다. 싸움은 정해진 비율로 잡는 것으로 대신하므로
진행이 멈추지 않는지, 승패가 맞게 나는지만 본다. 난이도는 balance.py 가 본다.
"""
import json
import os
import re
import subprocess
import tempfile
import unittest

import recipe
import scmap
import waves

STATS = recipe.unit_table()
CYCLE = 1.26      # 하이퍼 트리거 없이 트리거가 한 바퀴 도는 초


def parse(text):
    out = []
    for block in text.split(scmap.TRIGGER_SEP):
        owners = [int(n) for n in re.findall(r"Player (\d)", block[:block.index("{")])]
        head, body = block.split("Actions:")
        calls = [re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M) for part in (head, body)]
        rows = [[(name, [a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,]+', args)])
                 for name, args in part] for part in calls]
        out.append({"owners": owners, "when": rows[0], "do": rows[1], "done": set()})
    return out


class Game:
    """트리거 해석기. kill(자리, 시각) 은 길에서 만난 적을 잡는 비율(0~1)."""

    def __init__(self, plan, seats, kill, leave=None):
        self.rows, self.plan, self.kill, self.leave = parse(plan.triggers()), plan, kill, leave or {}
        self.present, self.seats = set(seats), set(seats)
        self.deaths, self.score, self.ore, self.result = {}, {}, dict.fromkeys(range(1, 9), 0), {}
        self.switch, self.countdown, self.time, self.said = False, 0, 0.0, []
        self.foes = []        # [유닛, 로케이션, 자리, 남은 주기]
        self.made = dict.fromkeys(range(1, 5), 0)
        self.boss, self.most, self.sweeps = plan.name(plan.leader), 0, 0

    def who(self, word, me):
        return me if word == "Current Player" else int(word[-1])

    def compare(self, value, how, number):
        return {"At least": value >= int(number), "At most": value <= int(number),
                "Exactly": value == int(number)}[how]

    def foes_at(self, unit, place=None):
        return [f for f in self.foes if unit in ("Men", "Any unit", f[0]) and place in (None, f[1])]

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
        if name == "Bring":
            return self.compare(len(self.foes_at(a[1], a[2])), a[3], a[4])
        if name == "Command":
            return self.compare(len(self.foes_at(a[1])), a[2], a[3])
        if name == "Switch":
            return self.switch == (a[1] == "set")
        raise AssertionError(f"모르는 조건 {name}")

    def change(self, table, key, how, number):
        old = table.get(key, 0)
        table[key] = {"Set To": int(number), "Add": old + int(number), "Subtract": old - int(number)}[how]
        if table is not self.score:
            table[key] = max(0, table[key])

    def act(self, me, name, a):
        if name == "Set Deaths":
            self.change(self.deaths, (self.who(a[0], me), a[1]), a[2], a[3])
        elif name == "Set Score":
            self.change(self.score, (self.who(a[0], me), a[3]), a[1], a[2])
        elif name == "Set Resources":
            self.change(self.ore, self.who(a[0], me), a[1], a[2])
        elif name == "Set Countdown Timer":
            self.countdown = int(a[1])
        elif name == "Set Switch":
            self.switch = not self.switch
        elif name == "Create Unit":
            seat = int(a[3][-1])
            if a[1] != self.boss:
                self.made[seat] += int(a[2])
            self.foes += [[a[1], a[3], seat, 3] for _ in range(int(a[2]))]
        elif name == "Order":
            for f in self.foes_at(a[1], None if a[2] == "Anywhere" else a[2]):
                if f[1] != "core":
                    f[1], f[3] = ("way:" + a[3], 5) if not f[1].startswith("way:") else (f[1], f[3])
        elif name == "Kill Unit At Location":
            for f in self.foes_at(a[1], a[3])[:int(a[2])]:
                self.foes.remove(f)
        elif name == "Kill Unit":
            self.foes, self.sweeps = [], self.sweeps + 1
        elif name == "Remove Unit At Location":
            self.foes = [f for f in self.foes if f[2] != int(a[3][-1])]
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.append((me, a[1]))
        elif name not in ("Set Alliance Status", "Run AI Script", "Center View", "Set Mission Objectives",
                          "Leaderboard Computer Players", "Leader Board Points", "Remove Unit", "Minimap Ping"):
            raise AssertionError(f"모르는 액션 {name}")

    def move(self):
        for f in self.foes:
            if f[1].startswith("way:"):
                f[3] -= 1
                if f[3] <= 0:
                    f[1] = f[1][4:]
        for seat in self.present:
            field = [f for f in self.foes if f[2] == seat and f[1] == "way:core"]
            for f in field[:round(len(field) * self.kill(seat, self.time) + .49)]:
                self.foes.remove(f)
                worth = STATS[str(self.plan.unit if f[0] != self.boss else self.plan.leader)]["destroy_score"]
                self.score[seat, "Kills"] = self.score.get((seat, "Kills"), 0) + worth

    def run(self, limit=9000):
        while self.time < limit and len(self.result) < len(self.present):
            for seat, when in self.leave.items():
                if self.time >= when:
                    self.present.discard(seat)
            for me in sorted(self.present) + [8]:
                for row in self.rows:
                    if me not in row["owners"] or me in row["done"] or me in self.result:
                        continue
                    if all(self.holds(me, *c) for c in row["when"]):
                        keep = any(n == "Preserve Trigger" for n, _a in row["do"])
                        for call in row["do"]:
                            if call[0] != "Preserve Trigger":
                                self.act(me, *call)
                        if not keep:
                            row["done"].add(me)
            self.most = max(self.most, len(self.foes))
            self.move()
            self.time += CYCLE
            self.countdown = max(0, self.countdown - CYCLE / .672)
        return self


class Flow(unittest.TestCase):
    def setUp(self):
        self.plan = recipe.Plan(STATS)

    def test_every_party_starts_and_wins(self):
        """누가 앉든 바로 지지 않고, 그 산길로만 정해진 부대가 와서 이긴다."""
        for bits in range(1, 16):
            seats = [p for p in range(1, 5) if bits >> p - 1 & 1]
            with self.subTest(seats=seats):
                g = Game(self.plan, seats, lambda s, t: .9).run()
                self.assertEqual(set(g.result.items()), {(p, "Victory") for p in seats})
                for p in range(1, 5):
                    self.assertEqual(g.made[p], self.plan.hordes * waves.HORDE_SIZE if p in seats else 0)
                self.assertLess(abs(g.time / waves.length(self.plan.sizes, self.plan.rules) - 1), .15)
                self.assertEqual(g.sweeps, 0)

    def test_undefended_loses_after_one_rescue(self):
        for seats in ([1], [1, 2, 3, 4]):
            g = Game(self.plan, seats, lambda s, t: 0).run()
            self.assertEqual(set(g.result.values()), {"Defeat"})
            self.assertEqual(g.sweeps, 1)
            self.assertGreater(g.time, self.plan.rules["first_wait"])

    def test_player_leaves(self):
        """도중에 나간 자리는 비워지고 남은 사람은 끝까지 간다."""
        g = Game(self.plan, [1, 3], lambda s, t: .9, leave={3: 200}).run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertLess(g.made[3], self.plan.hordes * waves.HORDE_SIZE)

    def test_income(self):
        g = Game(self.plan, [2], lambda s, t: .9).run()
        r = self.plan.rules
        least = (r["start_minerals"] + (len(self.plan.sizes) - 1) * r["wave_grant"]
                 + self.plan.hordes * waves.HORDE_SIZE * r["bounty"])
        self.assertGreaterEqual(g.ore[2], least)

    def test_long_game(self):
        plan = recipe.Plan(STATS, hordes=500)
        g = Game(plan, [1, 2, 3, 4], lambda s, t: .9).run()
        self.assertEqual(set(g.result.values()), {"Victory"})
        self.assertLess(g.most, 1200)

    def test_waves(self):
        for n in (20, 33, 100, 237, 1000):
            sizes = waves.wave_sizes(n, self.plan.rules)
            self.assertEqual(sum(sizes), n)
            self.assertGreaterEqual(min(sizes), 1)


class Choices(unittest.TestCase):
    def test_every_enemy(self):
        """고를 수 있는 적은 모두 만들어지고, 막는 쪽의 능력치나 무기를 건드리지 않는다."""
        for row in recipe.load("units.json")["enemies"]:
            with self.subTest(unit=row["label"]):
                plan = recipe.Plan(STATS, row["label"])
                ours = {next(int(i) for i, s in STATS.items() if s["name"] == n) for n in plan.rules["defence"]}
                self.assertFalse({plan.unit, plan.leader} & ours)
                guns = {}
                for number, d in plan.definitions().items():
                    side = number in ours
                    for gun in d["weapons"]:
                        self.assertEqual(guns.setdefault(gun, side), side, f"무기 {gun}")
                self.assertGreater(plan.horde_stats["damage"], 0)
                parse(plan.triggers())

    def test_no_old_words(self):
        """적과 글을 바꾸면 기본 이름과 기본 글이 남지 않는다."""
        base = recipe.load("theme.json")
        mine = json.loads(json.dumps(base))
        swap = lambda v: ("새글 ${unit}" if isinstance(v, str) else
                          [f"새글{i}" for i, _ in enumerate(v)] if isinstance(v, list) else
                          {k: f"새이름{i}" for i, k in enumerate(v)})
        mine = {k: swap(v) for k, v in mine.items() if k != "labels"}
        mine["labels"] = {"unit": "눈사람", "leader": "큰 눈사람"}
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as f:
            json.dump(mine, f)
            f.flush()
            plan = recipe.Plan(STATS, "히드라", "울트라", 60, f.name)
        text = plan.triggers() + plan.briefing() + json.dumps(plan.names(), ensure_ascii=False) + plan.say("title")
        for word in ("저글링", "히드라", "울트라", "Zergling", "성소", "산길", "우두머리", "굴"):
            self.assertNotIn(word, text)
        self.assertIn("눈사람", text)

    def test_refused(self):
        for word in ("다크 템플러", "럴커", "배틀크루저", "없는유닛"):
            with self.assertRaises(recipe.RecipeError):
                recipe.Plan(STATS, word)
        with self.assertRaises(recipe.RecipeError):
            recipe.Plan(STATS, hordes=5)

    def test_no_eud(self):
        self.assertNotRegex(recipe.Plan(STATS).triggers(), r"Memory|Masked|Player \d{2}")


class Built(unittest.TestCase):
    """맵을 두 장 만들어 연다. 한 장은 적·글·부대 수를 모두 바꾼다."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.path = os.path.join(cls.dir.name, "a.scx")
        cls.plan = recipe.Plan(STATS)
        cls.lengths = recipe.build(cls.plan, cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def cli(self, *args):
        return subprocess.run([scmap.find_cli(), *args], capture_output=True, text=True, check=True).stdout

    def test_roundtrip(self):
        self.assertIn("CHK 바이트 일치 : 예", self.cli("roundtrip", self.path))

    def test_lanes_are_even(self):
        steps = [n for pair in self.lengths.values() for n in pair]
        self.assertLess(max(steps) - min(steps), 6)

    def test_power(self):
        """미리 놓은 건물은 모두 수정탑의 힘이 닿는 곳에 있다."""
        placed = [(STATS[str(u)]["name"], x, y, o) for u, x, y, o in self.plan.units()]
        pylons = [p for p in placed if p[0] == "Protoss Pylon"]
        for name, x, y, owner in placed:
            if STATS_NAME[name]["speed"] == 0 and owner <= 4 and name not in (
                    "Protoss Pylon", "Protoss Nexus", "Map Revealer", "Start Location"):
                self.assertTrue(any(o == owner and ((x - a) / 256) ** 2 + ((y - b) / 160) ** 2 < .8
                                    for _n, a, b, o in pylons), (name, x, y))

    def test_other_map(self):
        path = os.path.join(self.dir.name, "b.scx")
        recipe.build(recipe.Plan(STATS, "골리앗", "아콘", 1000), path)
        text = self.cli("info", path) + self.cli("string", "list", path)
        self.assertIn("골리앗", text)
        self.assertNotIn("저글링", text)


STATS_NAME = {s["name"]: s for s in STATS.values()}

if __name__ == "__main__":
    unittest.main()
