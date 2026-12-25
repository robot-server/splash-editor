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
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import recipe  # noqa: E402

DATA = os.path.join(recipe.HERE, "data")
COURSE = recipe.load_json(os.path.join(DATA, "course.json"))
THEME = recipe.load_json(os.path.join(DATA, "theme.json"))
STATS = recipe.unit_stats()
SLOTS = {k: "slot-" + k for k in recipe.SLOTS + recipe.FREE}
EXAMPLES = os.path.join(recipe.HERE, "examples")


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
    def __init__(self, course, humans, theme=THEME, extra=()):
        self.t = parse(recipe.scmap.TRIGGER_SEP.join(
            [recipe.triggers(course, theme, SLOTS)]
            + [recipe.fill_extra(x, course, SLOTS) for x in extra]))
        self.inside = set()                 # (플레이어, 로케이션)
        self.humans = [f"Player {i}" for i in humans]
        self.units, self.deaths, self.sw = {}, {}, {}
        self.ore, self.log, self.end, self.cycle = {}, [], {}, 0
        self.spent = set()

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


class Flow(unittest.TestCase):
    def test_win_every_stage(self):
        me = COURSE["roles"]["player"]["unit"]
        for humans in ([1], [3], [1, 2, 3, 4]):
            s = Sim(COURSE, humans)
            for n, stage in enumerate(COURSE["stages"], 1):
                self.assertEqual(s.until_fight(), n)
                want = sum(f["count"] * (1 if f.get("shared") else len(humans))
                           for f in stage["foes"])
                self.assertEqual(s.count(recipe.SYSTEM, "Any unit"), want, (humans, n))
                for p in s.humans:
                    self.assertEqual(s.count(p, me), 1)
                    self.assertEqual(s.ore.get(p, 0), (n - 1) * COURSE["reward"])
                # 하나가 죽어도 끝나지 않고 다음 단계에서 돌아온다
                s.kill(s.humans[1:])
                s.step()
                self.assertFalse(s.end)
                s.kill([recipe.SYSTEM])
            for _ in range(5):
                s.step()
            self.assertEqual(s.end, {p: "Victory" for p in s.humans})

    def test_wipe_uses_retries_then_loses(self):
        s = Sim(COURSE, [1, 2])
        for left in reversed(range(COURSE["retries"] + 1)):
            self.assertEqual(s.until_fight(), 1)
            self.assertEqual(s.count(recipe.SYSTEM, "Any unit"), 4)   # 남은 적이 쌓이지 않는다
            s.kill(s.humans)
        for _ in range(5):
            s.step()
        self.assertEqual(s.end, {p: "Defeat" for p in s.humans})
        self.assertFalse(s.ore)

    def test_simultaneous_death_counts_as_clear(self):
        s = Sim(COURSE, [1])
        s.until_fight()
        s.kill(s.humans + [recipe.SYSTEM])
        self.assertEqual(s.until_fight(), 2)

    def test_messages_do_not_repeat(self):
        s = Sim(COURSE, [1])
        s.until_fight()
        for _ in range(50):
            s.step()
        self.assertEqual(len(s.log), len({t for _, _, t in s.log}))


    def test_late_foes_keep_coming(self):
        n = next(i for i, x in enumerate(COURSE["stages"]) if x.get("late"))
        late = COURSE["stages"][n]["late"]
        course = dict(COURSE, stages=[COURSE["stages"][n], COURSE["stages"][0]])
        s = Sim(course, [1, 2])
        s.until_fight()
        first = s.count(recipe.SYSTEM, "Any unit")
        for wave in (1, 2, 3):
            for _ in range(late["every"]):
                s.step()
            more = sum(f["count"] * (1 if f.get("shared") else 2) for f in late["foes"])
            self.assertEqual(s.count(recipe.SYSTEM, "Any unit"), first + wave * more)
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


def longer():
    """보스 앞에 단계 하나를 더한 구성과 글."""
    course, theme = copy.deepcopy(COURSE), copy.deepcopy(THEME)
    course["stages"].insert(-1, {"id": "extra", "foes": [
        {"role": "heavy", "count": 2, "at": "north"}]})
    theme["stages"]["extra"] = {"title": "두 마리", "tip": "하나씩 잡으세요."}
    return course, theme


class Extra(unittest.TestCase):
    """단계를 더하거나 트리거를 얹어도 기본 진행이 그대로인지."""

    def play(self, course, theme, extra):
        s, trace = Sim(course, [1, 2], theme, extra), []
        for _ in course["stages"]:
            trace.append((s.until_fight(), s.count(recipe.SYSTEM, "Any unit")))
            s.kill([recipe.SYSTEM])
        for _ in range(5):
            s.step()
        return s, trace

    def test_same_flow(self):
        for course, theme in ((COURSE, THEME), longer()):
            plain, a = self.play(course, theme, [])
            added, b = self.play(course, theme, [read("bonus.txt"), read("heal.txt")])
            self.assertEqual(a, b)
            self.assertEqual([n for n, _ in a], list(range(1, len(course["stages"]) + 1)))
            self.assertEqual(plain.end, added.end)
            self.assertEqual(set(plain.end.values()), {"Victory"})
            self.assertEqual(added.ore["Player 1"], plain.ore["Player 1"] + 1)   # 보너스 한 번

    def test_heal_once_per_stage(self):
        s = Sim(COURSE, [1], THEME, [read("heal.txt")])
        s.until_fight()
        s.ore["Player 1"] = 5
        s.inside = {("Player 1", "heal")}
        for want in (4, 3):
            for _ in range(5):
                s.step()
            self.assertEqual(s.ore["Player 1"], want)
            s.kill([recipe.SYSTEM])
            s.until_fight()
            s.ore["Player 1"] -= COURSE["reward"]

    def test_bad_extras(self):
        with self.assertRaises(ValueError):
            recipe.fill_extra("{{nothing}}", COURSE, SLOTS)
        for bad in (dict(locations=["arena=1,1,2,2"]), dict(locations=["x=60,1,9,2"]),
                    dict(units=["Zerg Zergling@10,10,8"]), dict(units=["없음@1,1,1"])):
            with self.subTest(bad), self.assertRaises(ValueError):
                recipe.check_extra(recipe.parse_extra(**bad), STATS)


class Balance(unittest.TestCase):
    def test_choices_matter(self):
        found = recipe.survey(COURSE, STATS, seeds=10)
        self.assertEqual(recipe.balance.problems(found), [], found["clear"])


class Units(unittest.TestCase):
    def swap(self, *pairs):
        return recipe.resolve(recipe.apply_units(COURSE, list(pairs)), STATS)

    def test_blocked(self):
        for pair in ("slow=Zerg Mutalisk", "slow=Terran Bunker", "slow=Zerg Lurker",
                     "slow=Protoss Dark Templar", "slow=Terran Medic", "slow=Zerg Zergling",
                     "slow=Terran Siege Tank (Siege Mode)", "player=Protoss Dragoon",
                     "player=Infested Duran", "slow=없는 유닛", "nobody=Terran Marine"):
            with self.subTest(pair), self.assertRaises(ValueError):
                self.swap(pair)

    def test_every_button_is_useful(self):
        """고를 수 있는 조종 유닛마다: 여는 강화는 올릴 건물이 있고 그 유닛에 듣는다."""
        built_in = {0: "Terran Engineering Bay", 7: "Terran Engineering Bay",
                    1: "Terran Armory", 8: "Terran Armory", recipe.THRUSTERS: recipe.SHOP}
        seen = 0
        for uid, row in STATS.items():
            course = recipe.apply_units(COURSE, ["player=" + row["name"]])
            try:
                ids = recipe.resolve(course, STATS)
            except ValueError:
                continue
            seen += 1
            gun = recipe.balance.weapon(STATS, int(uid))
            placed = {recipe.LABS[gun["ground_dmg_upgrade"]]}
            placed |= {recipe.SHOP} if recipe.has_speed(course) else set()
            self.assertGreater(gun["ground_bonus"], 0, row["name"])
            opened = recipe.open_upgrades(course, ids, STATS)
            self.assertEqual({built_in[u] for u in opened}, placed, row["name"])
        self.assertGreater(seen, 10)

    def test_hero_vulture_gets_speed(self):
        course = recipe.apply_units(COURSE, ["player=Jim Raynor (Vulture)"])
        opened = recipe.open_upgrades(course, recipe.resolve(course, STATS), STATS)
        self.assertIn(recipe.THRUSTERS, opened)

    def test_short_course_opens_only_affordable_levels(self):
        for stages, want in ((8, 5), (3, 2), (2, 1)):
            course = dict(COURSE, stages=COURSE["stages"][:stages])
            opened = recipe.open_upgrades(course, recipe.resolve(course, STATS), STATS)
            self.assertEqual(max(opened.values()), want)

    def test_allowed(self):
        self.swap("player=Terran Marine", "shooter=Protoss Dragoon", "heavy=Protoss Archon")


class Built(unittest.TestCase):
    """기본 맵과, 모든 역할과 글을 바꾼 맵을 만들어 옛 값이 남는지 센다."""
    SWAP = ["player=Terran Marine", "slow=Terran Firebat", "swarm=Zerg Broodling",
            "shooter=Protoss Dragoon", "heavy=Protoss Archon", "boss=Edmund Duke (Tank Mode)"]

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.base = os.path.join(cls.dir.name, "base.scx")
        cls.alt = os.path.join(cls.dir.name, "alt.scx")
        def mark(v):
            if isinstance(v, str):
                return "ALT" + "".join(re.findall(r"\{\w+\}", v))
            if isinstance(v, dict):
                return {k: mark(x) for k, x in v.items()}
            return [mark(x) for x in v]
        cls.swapped = recipe.apply_units(COURSE, cls.SWAP)
        cls.more = os.path.join(cls.dir.name, "more.scx")
        extra = recipe.parse_extra([os.path.join(EXAMPLES, n) for n in ("bonus.txt", "heal.txt")],
                                   ["heal=30,22,4,4"], ["Terran Beacon@32,24,12"])
        with ThreadPoolExecutor() as pool:
            for job in [pool.submit(recipe.build, cls.more, *longer(), STATS, extra),
                        pool.submit(recipe.build, cls.base, COURSE, THEME, STATS),
                        pool.submit(recipe.build, cls.alt, cls.swapped, mark(THEME), STATS)]:
                job.result()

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
        for path, each in ((self.base, 3), (self.alt, 2)):
            out = subprocess.run([recipe.scmap.find_cli(), "unit", "list", path,
                                  "--limit", "9999"], capture_output=True, text=True).stdout
            spots = re.findall(r"^\s*\d+\s+(\d+),\s*(\d+)\s+P.*\[무적\]", out, re.M)
            self.assertEqual(len(spots), each * COURSE["players"])
            # 속도 강화를 받는 유닛일 때만 머신샵이 있다
            self.assertEqual(out.count(recipe.SHOP), COURSE["players"] if each == 3 else 0)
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
        for path, course, count in ((self.base, COURSE, 3), (self.alt, self.swapped, 2),
                                    (self.more, longer()[0], 3)):
            c = self.chunks(path)
            want = recipe.open_upgrades(course, recipe.resolve(course, STATS), STATS)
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
        out = subprocess.run([recipe.scmap.find_cli(), "upgrade", "get", self.base,
                              str(recipe.THRUSTERS)], capture_output=True, text=True).stdout
        self.assertRegex(out, rf"미네랄\s*: {COURSE['reward']} ")
        self.assertRegex(out, r"시작 0, 최대 1\b")

    def test_nothing_old_left(self):
        base, alt = self.text(self.base), self.text(self.alt)
        old = {r: COURSE["roles"][r]["unit"] for r in (p.split("=")[0] for p in self.SWAP)}
        for role, name in old.items():
            self.assertGreater(base.count(name), 0, role)
            self.assertEqual(alt.count(name), 0, role)
        self.assertRegex(base, "[가-힣]")
        self.assertIsNone(re.search("[가-힣]", alt))


if __name__ == "__main__":
    unittest.main()
