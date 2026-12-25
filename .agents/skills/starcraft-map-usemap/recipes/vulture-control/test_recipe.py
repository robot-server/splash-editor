#!/usr/bin/env python3
"""자체 검사. python3 test_recipe.py  (SPLASH_CLI, SC_INSTALL 이 있어야 한다)

진행은 트리거 글을 한 바퀴씩 풀어 보는 작은 해석기로 본다. 게임을 돌리는 것이 아니다.
"""
import copy
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import recipe  # noqa: E402
from recipe import balance, plan  # noqa: E402

EXAMPLES = os.path.join(recipe.HERE, "examples")
GATES, ROOMS = (plan.load(os.path.join(EXAMPLES, n)) for n in ("four-gates.json", "three-rooms.json"))
STATS = recipe.unit_stats()
SLOTS = {k: "slot-" + k for k in recipe.SLOTS + recipe.FREE}


def args_of(line):
    name, inside = re.match(r"\s*([^(]+)\((.*)\);\s*$", line).groups()
    parts = re.findall(r'"(?:[^"\\]|\\.)*"|[^,]+', inside)
    return name.strip(), [p.strip().strip('"') for p in parts if p.strip()]


def parse(text):
    out = []
    for block in text.split(recipe.scmap.TRIGGER_SEP):
        who, rest = re.match(r"Trigger\((.*?)\)\{\n(.*)\}$", block, re.S).groups()
        cond, act = rest.split("\nActions:\n")
        out.append((re.findall(r'"([^"]+)"', who),
                    [args_of(l) for l in cond.splitlines()[1:] if l.strip()],
                    [args_of(l) for l in act.splitlines() if l.strip()]))
    return out


class Sim:
    def __init__(self, d, humans, extra=()):
        self.t = parse(recipe.scmap.TRIGGER_SEP.join(
            [recipe.triggers(d, SLOTS)]
            + [recipe.fill_extra(x, d, SLOTS) for x in extra]))
        self.inside = set()                 # (플레이어, 로케이션)
        self.humans = [f"Player {i}" for i in humans]
        self.units, self.deaths, self.sw = {}, {}, {}
        self.ore, self.log, self.end, self.cycle = {}, [], {}, 0
        self.spent, self.where = set(), {}

    def count(self, p, unit):
        return sum(n for (q, u), n in self.units.items()
                   if q == p and unit in ("Any unit", u))

    def ok(self, me, c):
        name, a = c
        cmp = lambda have, how, n: {"Exactly": have == int(n), "At least": have >= int(n),
                                    "At most": have <= int(n)}[how]
        who = me if a and a[0] == "Current Player" else a[0] if a else None
        if name == "Always":
            return True
        if name == "Elapsed Time":
            return cmp(self.cycle * 2, *a)
        if name == "Deaths":
            return cmp(self.deaths.get((who, a[1]), 0), a[2], a[3])
        if name == "Bring":
            return cmp(int((who, a[2]) in self.inside), a[3], a[4])
        if name == "Accumulate":
            return cmp(self.ore.get(who, 0), a[1], a[2])
        if name == "Command":
            return cmp(self.count(who, a[1]), a[2], a[3])
        if name == "Switch":
            return self.sw.get(a[0], False) == (a[1] == "set")
        raise AssertionError(name)

    def act(self, me, name, a):
        who = me if a and a[0] == "Current Player" else a[0] if a else None
        if name == "Create Unit":
            self.units[who, a[1]] = self.units.get((who, a[1]), 0) + int(a[2])
        elif name == "Move Unit":
            self.where[who] = a[-1]
        elif name == "Remove Unit":
            self.units = {k: v for k, v in self.units.items() if k[0] != who}
        elif name == "Set Deaths":
            old = self.deaths.get((who, a[1]), 0)
            self.deaths[who, a[1]] = {"Set To": int(a[3]), "Add": old + int(a[3]),
                                 "Subtract": max(0, old - int(a[3]))}[a[2]]
        elif name == "Set Switch":
            self.sw[a[0]] = {"set": True, "clear": False}.get(a[1], self.cycle % 2 == 0)
        elif name == "Set Resources":
            self.ore[who] = self.ore.get(who, 0) + int(a[2]) * (-1 if a[1] == "Subtract" else 1)
        elif name == "Display Text Message":
            self.log.append((self.cycle, me, a[-1]))
        elif name in ("Victory", "Defeat"):
            self.end[me] = name

    def step(self):
        self.cycle += 1
        for p in self.humans + [recipe.SYSTEM]:
            for i, (owners, conds, acts) in enumerate(self.t):
                if p in owners and (i, p) not in self.spent and all(self.ok(p, c) for c in conds):
                    for name, a in acts:
                        self.act(p, name, a)
                    if acts[-1][0] != "Preserve Trigger":
                        self.spent.add((i, p))

    def until_fight(self):
        for _ in range(60):
            self.step()
            if self.end or self.count(recipe.SYSTEM, "Any unit"):
                break
        self.step(), self.step(), self.step()
        return self.deaths[recipe.SYSTEM, SLOTS["stage"]]

    def kill(self, who):
        self.units = {k: v for k, v in self.units.items() if k[0] not in who}


def crowd(foes, people):
    return sum(f["count"] * (1 if f.get("shared") else people) for f in foes)


class Flow(unittest.TestCase):
    def test_win_every_stage(self):
        for d in (GATES, ROOMS):
            me = d["roles"]["player"]["unit"]
            for humans in ([1], [3], [1, 2, 3]):
                s, purse = Sim(d, humans), 0
                for n, stage in enumerate(d["stages"], 1):
                    self.assertEqual(s.until_fight(), n)
                    self.assertEqual(s.count(recipe.SYSTEM, "Any unit"),
                                     crowd(stage["foes"], len(humans)), (humans, n))
                    for p in s.humans:
                        self.assertEqual(s.count(p, me), 1)
                        self.assertEqual(s.ore.get(p, 0), purse)
                        self.assertEqual(s.where[p], stage["start"])
                    # 하나가 죽어도 끝나지 않고 다음 단계에서 돌아온다
                    s.kill(s.humans[1:])
                    s.step()
                    self.assertFalse(s.end)
                    s.kill([recipe.SYSTEM])
                    purse += stage["reward"]
                for _ in range(5):
                    s.step()
                self.assertEqual(s.end, {p: "Victory" for p in s.humans})

    def test_reward_can_differ(self):
        d = copy.deepcopy(ROOMS)
        d["stages"][1]["reward"] = 7
        s, got = Sim(d, [1]), []
        for _ in range(4):
            s.until_fight()
            got.append(s.ore.get("Player 1", 0))
            s.kill([recipe.SYSTEM])
        self.assertEqual(got, [0, 3, 10, 13])

    def test_wipe_uses_retries_then_loses(self):
        for d in (GATES, ROOMS):
            s = Sim(d, [1, 2])
            for _ in range(d["retries"] + 1):
                self.assertEqual(s.until_fight(), 1)
                self.assertEqual(s.count(recipe.SYSTEM, "Any unit"),
                                 crowd(d["stages"][0]["foes"], 2))     # 남은 적이 쌓이지 않는다
                s.kill(s.humans)
            for _ in range(5):
                s.step()
            self.assertEqual(s.end, {p: "Defeat" for p in s.humans})
            self.assertFalse(s.ore)

    def test_simultaneous_death_counts_as_clear(self):
        s = Sim(GATES, [1])
        s.until_fight()
        s.kill(s.humans + [recipe.SYSTEM])
        self.assertEqual(s.until_fight(), 2)

    def test_messages_do_not_repeat(self):
        s = Sim(GATES, [1])
        s.until_fight()
        for _ in range(50):
            s.step()
        self.assertEqual(len(s.log), len({t for _, _, t in s.log}))

    def test_late_foes_keep_coming(self):
        n = next(i for i, x in enumerate(GATES["stages"]) if x.get("late"))
        late = GATES["stages"][n]["late"]
        s = Sim(dict(GATES, stages=[GATES["stages"][n], GATES["stages"][0]]), [1, 2])
        s.until_fight()
        first = s.count(recipe.SYSTEM, "Any unit")
        for wave in (1, 2, 3):
            for _ in range(late["every"]):
                s.step()
            self.assertEqual(s.count(recipe.SYSTEM, "Any unit"), first + wave * crowd(late["foes"], 2))
        # 다음 단계로 시계가 넘어가지 않는다
        s.kill([recipe.SYSTEM])
        self.assertEqual(s.until_fight(), 2)
        before = s.count(recipe.SYSTEM, "Any unit")
        for _ in range(40):
            s.step()
        self.assertEqual(s.count(recipe.SYSTEM, "Any unit"), before)


def read(name):
    with open(os.path.join(EXAMPLES, name), encoding="utf-8") as f:
        return f.read().strip()


def longer(d):
    """마지막 앞에 단계 하나를 더한 설계."""
    raw = copy.deepcopy(d)
    raw["stages"].insert(-1, dict(raw["stages"][-2], title="한 번 더", tip="하나씩 잡으세요.",
                                  foes=raw["stages"][-2]["foes"][:1]))
    return plan.prepare(raw)


class Extra(unittest.TestCase):
    """단계를 더하거나 트리거를 얹어도 기본 진행이 그대로인지."""

    def play(self, d, extra):
        s, trace = Sim(d, [1, 2], extra), []
        for _ in d["stages"]:
            trace.append((s.until_fight(), s.count(recipe.SYSTEM, "Any unit")))
            s.kill([recipe.SYSTEM])
        for _ in range(5):
            s.step()
        return s, trace

    def test_same_flow(self):
        for d in (GATES, longer(ROOMS)):
            plain, a = self.play(d, [])
            added, b = self.play(d, [read("bonus.txt"), read("heal.txt")])
            self.assertEqual(a, b)
            self.assertEqual([n for n, _ in a], list(range(1, len(d["stages"]) + 1)))
            self.assertEqual(plain.end, added.end)
            self.assertEqual(set(plain.end.values()), {"Victory"})
            self.assertEqual(added.ore["Player 1"], plain.ore["Player 1"] + 1)   # 보너스 한 번

    def test_heal_once_per_stage(self):
        s = Sim(GATES, [1], [read("heal.txt")])
        s.until_fight()
        s.ore["Player 1"] = 5
        s.inside = {("Player 1", "heal")}
        for want in (4, 3):
            for _ in range(5):
                s.step()
            self.assertEqual(s.ore["Player 1"], want)
            s.kill([recipe.SYSTEM])
            s.until_fight()
            s.ore["Player 1"] -= GATES["reward"]

    def test_bad_extras(self):
        with self.assertRaises(ValueError):
            recipe.fill_extra("{{nothing}}", GATES, SLOTS)
        for bad in (dict(locations=["arena=1,1,2,2"]), dict(locations=["north=1,1,2,2"]),
                    dict(locations=["x=60,1,9,2"]),
                    dict(units=["Zerg Zergling@10,10,8"]), dict(units=["없음@1,1,1"])):
            with self.subTest(bad), self.assertRaises(ValueError):
                recipe.check_extra(recipe.parse_extra(**bad), GATES, STATS)


class Rejects(unittest.TestCase):
    """일부러 망친 설계가 까닭과 함께 거절되는지."""

    def why(self, change, base=ROOMS):
        d = copy.deepcopy(base)
        change(d)
        with self.assertRaises(plan.Rejected) as got:
            recipe.inspect(plan.prepare(d), STATS)
        return str(got.exception)

    def test_examples_pass(self):
        for d in (GATES, ROOMS):
            recipe.inspect(copy.deepcopy(d), STATS)

    def test_no_design_makes_nothing(self):
        with mock.patch("sys.stderr"):
            self.assertEqual(recipe.main(["nothing.scx"]), 2)
        self.assertFalse(os.path.exists("nothing.scx"))

    def test_terrain(self):
        wall = lambda *box: (lambda d: d["terrain"].append({"draw": "rect", "box": list(box), "with": "wall"}))
        self.assertIn("길이 없습니다", self.why(wall(4, 60, 40, 2)))              # 길을 끊었다
        self.assertIn("벽이거나", self.why(wall(10, 43, 6, 6)))                   # 나올 자리를 막았다
        self.assertIn("경기장과 이어집니다", self.why(lambda d: d["terrain"].append(
            {"draw": "rect", "box": [14, 70, 4, 16], "with": "floor"})))
        self.assertIn("못 걷는 칸이", self.why(lambda d: d.update(size=[128, 128])))

        def cracks(d):
            for y in range(13, 26, 2):
                d["terrain"].append({"draw": "rect", "box": [58, y, 14, 1], "with": "wall"})
        self.assertIn("한 칸짜리 틈", self.why(cracks))

        def box(d):
            d["terrain"] = [{"draw": "rect", "box": [4, 4, 88, 76], "with": "floor"}] + d["terrain"][-3:]
        found = self.why(box)
        self.assertIn("밋밋합니다", found)
        self.assertIn("빈 벌판", found)

        def close(d):
            d["places"]["ridge_end"] = [12, 20, 8, 6]
        self.assertIn("나오자마자 맞습니다", self.why(close))
        self.assertIn("겹치거나", self.why(lambda d: d["shops"].update(facility=[4, 6])))

    def test_rules(self):
        self.assertIn("고민할 것이 없으면", self.why(lambda d: d.update(dilemmas=[])))
        self.assertIn("한 번도 못 올립니다", self.why(lambda d: d["upgrades"]["speed"].update(price=99)))
        self.assertIn("모르는 자리", self.why(lambda d: d["stages"][0]["foes"][0].update(at="없음")))
        self.assertIn("되풀이", self.why(lambda d: [s.update(foes=d["stages"][0]["foes"], late=None)
                                                 for s in d["stages"]]))
        self.assertIn("속업은", self.why(lambda d: d["roles"]["player"].update(unit="Terran Goliath")))
        with self.assertRaises(plan.Rejected):
            plan.prepare({"concept": "빈 설계"})

    def test_text(self):
        self.assertIn("비었습니다", self.why(lambda d: d["stages"][2].update(tip=" ")))
        self.assertIn("조사를 둘 다", self.why(lambda d: d["text"].update(intro="마린을(를) 잡으세요")))
        self.assertIn("모르는 자리표", self.why(lambda d: d["text"].update(retry="{lives}번 남음")))
        self.assertIn("깁니다", self.why(lambda d: d["text"].update(intro="가" * 200)))
        self.assertIn("속업이 없는 맵", self.why(lambda d: d["upgrades"].pop("speed")))

    def test_terrain_from_python(self):
        """지형을 파이썬으로 그린 설계도 같은 검사를 거친다."""
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "land.py"), "w", encoding="utf-8") as f:
                f.write("def draw(grid, d):\n    for y in range(40, 60):\n"
                        "        for x in range(10, 80):\n            grid[y][x] = 'floor'\n")
            found = self.why(lambda d: d.update(terrain="land.py", _path=os.path.join(folder, "mine.json")))
        self.assertIn("start 의 가운데(34,71)가 벽이거나", found)      # 그린 띠 밖이다
        self.assertNotIn("basin_top", found)                          # 그린 띠 안이다
        self.assertIn("three-rooms.json", found)

    def test_copied_example(self):
        found = self.why(lambda d: d.update(_path="/somewhere/mine.json", retries=5))
        self.assertIn("three-rooms.json", found)
        self.assertNotIn("four-gates.json", found)       # 두 예시끼리는 닮지 않았다


class Balance(unittest.TestCase):
    def judge(self, change, base=GATES):
        d = copy.deepcopy(base)
        d["players"] = 1
        d["stages"] = [d["stages"][i] for i in (1, 3, 4, 5)]     # 짧게 줄여 빨리 본다
        change(d)
        d = plan.prepare(d)
        with mock.patch.object(plan, "check_rules", return_value=[]):
            ids, grid = recipe.inspect(d, STATS)
        return "\n".join(balance.problems(recipe.measure(d, STATS, ids, grid, 6), d))

    def test_too_easy(self):
        found = self.judge(lambda d: d["roles"]["player"].update(
            stats={"hp": 3000, "shields": 0, "armor": 50}))
        for word in ("너무 쉽습니다", "서서 쏘기만", "고르는 재미가", "속업이 쓸모없습니다"):
            self.assertIn(word, found)

    def test_too_hard(self):
        self.assertIn("너무 어렵습니다", self.judge(lambda d: d["roles"]["player"].update(
            stats={"hp": 12, "shields": 0, "armor": 0})))

    def test_foes_that_cannot_be_killed(self):
        found = self.judge(lambda d: d["roles"]["swarm"].update(
            stats={"hp": 5000, "shields": 0, "armor": 200}))
        self.assertIn("너무 어렵습니다", found)

    def test_savings(self):
        shop = {"speed": {"price": 3, "step": 0, "max": 1}, "attack": {"price": 1, "step": 1, "max": 3},
                "armor": {"price": 1, "step": 0, "max": 1}}
        self.assertEqual(balance.greedy(shop, [2, 2, 2, 2], ("speed", "attack", "armor")),
                         [(0, 0, 0), (0, 0, 0), (1, 1, 0), (1, 2, 0)])
        self.assertEqual({u for u, _ in balance.purchases(shop, (0, 0, 0), 2)},
                         {(0, 0, 0), (0, 1, 0), (0, 0, 1), (0, 1, 1)})
        self.assertAlmostEqual(balance.clear_rate([.5, 1, .5], 0), .25)
        self.assertAlmostEqual(balance.clear_rate([.5, .5], 1), .5)


class Units(unittest.TestCase):
    def swap(self, **units):
        d = copy.deepcopy(GATES)
        for role, name in units.items():
            d["roles"][role]["unit"] = name
        return d, recipe.resolve(d, STATS)

    def test_blocked(self):
        for role, name in (("slow", "Zerg Mutalisk"), ("slow", "Terran Bunker"), ("slow", "Zerg Lurker"),
                           ("slow", "Protoss Dark Templar"), ("slow", "Terran Medic"),
                           ("slow", "Zerg Zergling"), ("slow", "Terran Siege Tank (Siege Mode)"),
                           ("player", "Protoss Dragoon"), ("player", "Infested Duran"), ("slow", "없는 유닛")):
            with self.subTest(name), self.assertRaises(ValueError):
                self.swap(**{role: name})

    def test_every_button_is_useful(self):
        """고를 수 있는 조종 유닛마다: 여는 강화는 올릴 건물이 있고 그 유닛에 듣는다."""
        built_in = {0: "Terran Engineering Bay", 7: "Terran Engineering Bay",
                    1: "Terran Armory", 8: "Terran Armory", recipe.THRUSTERS: plan.SHOP}
        seen = 0
        for uid, row in STATS.items():
            try:
                d, ids = self.swap(player=row["name"])
            except ValueError:
                continue
            seen += 1
            gun = balance.weapon(STATS, int(uid))
            d["lab"] = plan.LABS[gun["ground_dmg_upgrade"]]
            if row["name"] not in balance.SPEED_UNITS:
                del d["shop"]["speed"]
            self.assertGreater(gun["ground_bonus"], 0, row["name"])
            placed = {name for name, _, _ in plan.buildings(d, 0)} - {plan.FACILITY}
            self.assertEqual({built_in[u] for u in recipe.open_upgrades(d, ids, STATS)}, placed, row["name"])
        self.assertGreater(seen, 10)

    def test_only_affordable_levels(self):
        for stages, want in ((8, 5), (4, 3), (2, 1)):
            d = plan.prepare(dict(GATES, stages=GATES["stages"][:stages]))
            self.assertEqual(d["shop"]["attack"]["max"], want)
            names = [name for name, _, _ in plan.buildings(d, 0)]
            self.assertEqual(plan.FACILITY in names, want > 1)


class Built(unittest.TestCase):
    """예시 맵, 단계와 트리거를 더 얹은 맵, 유닛과 글을 모두 바꾼 맵을 만들어 들여다본다."""
    SWAP = {"player": "Terran Goliath", "slow": "Terran Firebat", "swarm": "Zerg Broodling",
            "shooter": "Protoss Dragoon", "heavy": "Protoss Archon", "boss": "Edmund Duke (Tank Mode)"}

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.base, cls.more, cls.alt = (os.path.join(cls.dir.name, n + ".scx")
                                       for n in ("base", "more", "alt"))

        def mark(v):
            if isinstance(v, str):
                return "ALT" + "".join(re.findall(r"\{\w+\}", v))
            if isinstance(v, dict):
                return {k: mark(x) for k, x in v.items()}
            return [mark(x) for x in v]

        alt = copy.deepcopy(GATES)
        for role, name in cls.SWAP.items():
            alt["roles"][role]["unit"] = name
        del alt["upgrades"]["speed"]
        alt["text"] = mark(alt["text"])
        for s in alt["stages"]:
            s.update(title="ALT", tip="ALT")
        cls.designs = {cls.base: GATES, cls.more: longer(ROOMS), cls.alt: plan.prepare(alt)}
        recipe.build(cls.base, GATES, STATS)
        recipe.build(cls.more, cls.designs[cls.more], STATS, recipe.parse_extra(
            [os.path.join(EXAMPLES, n) for n in ("bonus.txt", "heal.txt")],
            ["heal=46,10,4,4"], ["Terran Beacon@48,12,12"]))
        with mock.patch.object(plan, "check_text", return_value=[]):
            recipe.build(cls.alt, cls.designs[cls.alt], STATS)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def text(self, path):
        """트리거·브리핑을 풀어 쓴 글과 문자열 표 전체."""
        inst, out = recipe.scmap.find_install(), ""
        for kind in ("trigger", "briefing"):
            txt = path + f".{kind}.txt"
            subprocess.run([recipe.scmap.find_cli(), kind, "show", path, txt, "--install", inst],
                           capture_output=True, check=True)
            with open(txt, encoding="utf-8") as f:
                out += f.read()
        table = subprocess.run([recipe.scmap.find_cli(), "string", "list", path],
                               capture_output=True, text=True, check=True).stdout
        # 번호가 붙은 줄만 맵의 문자열이다. 마지막 줄은 CLI 가 찍는 합계다.
        return out + "\n".join(l for l in table.splitlines() if re.match(r"\s*\d+\s", l))

    def test_roundtrip(self):
        for path in (self.base, self.alt, self.more):
            r = subprocess.run([recipe.scmap.find_cli(), "roundtrip", path], capture_output=True)
            self.assertEqual(r.returncode, 0)

    def test_buildings_stand_apart(self):
        for path, each in ((self.base, 3), (self.more, 3), (self.alt, 2)):
            people = self.designs[path]["players"]
            out = subprocess.run([recipe.scmap.find_cli(), "unit", "list", path,
                                  "--limit", "9999"], capture_output=True, text=True).stdout
            spots = re.findall(r"^\s*\d+\s+(\d+),\s*(\d+)\s+P.*\[무적\]", out, re.M)
            self.assertEqual(len(spots), each * people)
            # 속도 강화를 받는 유닛일 때만 머신샵이 있다
            self.assertEqual(out.count(plan.SHOP), people if each == 3 else 0)
            self.assertEqual(len(set(spots)), len(spots))

    def chunks(self, path):
        subprocess.run([recipe.scmap.find_cli(), "chk", path, path + ".chk"],
                       capture_output=True, check=True)
        with open(path + ".chk", "rb") as f:
            data = f.read()
        out, i = {}, 0
        while i < len(data):
            n = struct.unpack_from("<I", data, i + 4)[0]
            out[data[i:i + 4]] = data[i + 8:i + 8 + n]
            i += 8 + n
        return out

    def test_only_used_buttons_are_open(self):
        """막은 뒤 쓰는 것만 열렸는지. 모든 플레이어가 기본값을 따르는 것까지 본다."""
        for path, count in ((self.base, 3), (self.more, 3), (self.alt, 2)):
            c, d = self.chunks(path), self.designs[path]
            rows = recipe.open_upgrades(d, recipe.resolve(d, STATS), STATS)
            want = {up: row["max"] for up, row in rows.items()}
            self.assertEqual(len(want), count)
            up = c[b"PUPx"]
            self.assertEqual({i: n for i, n in enumerate(up[24 * 61:25 * 61]) if n}, want)
            self.assertEqual(set(up[26 * 61:]), {1})
            for i in want:                      # 강화값은 단계마다 받는 미네랄로 살 수 있어야 한다
                self.assertEqual(c[b"UPGx"][i], 0)
            tech, units = c[b"PTEx"], c[b"PUNI"]
            self.assertFalse(any(tech[:24 * 44]) or any(tech[26 * 44:]))
            self.assertFalse(any(units[:12 * 228]) or any(units[13 * 228:]))

    def test_speed_can_be_bought(self):
        for path in (self.base, self.more):
            out = subprocess.run([recipe.scmap.find_cli(), "upgrade", "get", path,
                                  str(recipe.THRUSTERS)], capture_output=True, text=True).stdout
            self.assertRegex(out, rf"미네랄\s*: {self.designs[path]['shop']['speed']['price']} ")
            self.assertRegex(out, r"시작 0, 최대 1\b")

    def test_terrain_is_as_drawn(self):
        """모의가 본 지형과 맵에 깔린 지형이 같은지. 건물 자리만 다를 수 있다."""
        for path in (self.base, self.more):
            d = self.designs[path]
            want = [[r != "wall" for r in row] for row in plan.paint(d)]
            cli = recipe.scmap.Cli(path, recipe.scmap.find_install())
            grid = recipe.scmap.walk_grid(cli, d["tileset"], 0, 0, *d["size"])
            shops = {(x + a, y + b) for x, y in d["shops"]["at"] for a in range(d["shops"]["size"][0])
                     for b in range(d["shops"]["size"][1])}
            wrong = [(x, y) for y, row in enumerate(want) for x, v in enumerate(row)
                     if (x, y) not in shops and bool(grid[y * 4 + 1][x * 4 + 1]) != v]
            self.assertEqual(wrong, [])

    def test_nothing_old_left(self):
        base, alt = self.text(self.base), self.text(self.alt)
        old = {r: GATES["roles"][r]["unit"] for r in self.SWAP}
        for role, name in old.items():
            self.assertGreater(base.count(name), 0, role)
            self.assertEqual(alt.count(name), 0, role)
        self.assertRegex(base, "[가-힣]")
        self.assertIsNone(re.search("[가-힣]", alt))


if __name__ == "__main__":
    unittest.main()
