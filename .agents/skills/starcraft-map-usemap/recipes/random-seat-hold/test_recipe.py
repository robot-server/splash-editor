"""자리 뽑기 레시피 검사: python3 test_recipe.py [Draw] [Flow] [Money] [Choices] [Built]

SPLASH_CLI 와 SC_INSTALL 이 있어야 한다. 갈래끼리는 서로 기대지 않아 따로 돌려도 된다.
트리거는 이 파일의 작은 해석기로 돌린다. 싸움은 정해진 비율로 잡는 것으로 대신하므로 진행과 승패만 본다.
난이도는 balance.py 가 본다.
"""
import collections
import json
import os
import random
import re
import subprocess
import tempfile
import unittest

import plan as P
import recipe
import scmap

STATS = recipe.unit_table()
STEP = .5            # 트리거가 한 바퀴 도는 것으로 치는 초
FOE = 8


def parse(text):
    out = []
    for block in text.split(scmap.TRIGGER_SEP):
        owners = [int(n) for n in re.findall(r"Player (\d+)", block[:block.index("{")])]
        head, body = block.split("Actions:")
        rows = [[(name, [a.strip().strip('"') for a in re.findall(r'"[^"]*"|[^,]+', args)])
                 for name, args in re.findall(r"^\t([A-Z][^(\n]*)\((.*)\);$", part, re.M)] for part in (head, body)]
        keep = any(n == "Preserve Trigger" for n, _a in rows[1])
        out.append((owners, rows[0], [r for r in rows[1] if r[0] != "Preserve Trigger"], keep, set()))
    return out


class Game:
    """kill 은 길에서 잡는 비율, choose(게임, 사람) 은 막사에서 올라갈 비콘 이름들을 차례로 준다."""

    def __init__(self, plan, people, kill=1.0, seed=1, choose=None, leave=None):
        self.plan, self.people, self.kill, self.rng, self.choose, self.leave = plan, set(people), kill, random.Random(seed), choose, leave or {}
        rows = [r for r in parse(plan.triggers()) if not any(n == "Wait" for n, _a in r[2])]
        self.rows = {p: [r for r in rows if p in r[0]] for p in range(1, 9)}
        self.deaths, self.score, self.ore, self.switch = collections.Counter(), collections.Counter(), collections.Counter(), set()
        self.units, self.said, self.result, self.history = [], [], {}, []
        self.time, self.clock, self.todo, self.spawned = 0.0, 0, {}, collections.Counter()

    def v(self, name, who=8):
        return self.deaths[who, name]

    def who(self, word, me):
        return me if word == "Current Player" else int(word.split()[-1])

    @staticmethod
    def compare(value, how, n):
        n = int(n)
        return value >= n if how == "At least" else value <= n if how == "At most" else value == n

    def at(self, owner, unit, place=None):
        return [u for u in self.units if u[0] == owner and (unit in ("Any unit", "Men") or unit == u[1]) and place in (None, "Anywhere", u[2])]

    def holds(self, me, name, a):
        if name == "Deaths":
            return self.compare(self.deaths[self.who(a[0], me), a[1]], a[2], a[3])
        if name == "Always":
            return True
        if name == "Bring":
            return self.compare(len(self.at(self.who(a[0], me), a[1], a[2])), a[3], a[4])
        if name == "Command":
            return self.compare(len(self.at(self.who(a[0], me), a[1])), a[2], a[3])
        if name == "Switch":
            return (a[0] in self.switch) == (a[1] == "set")
        if name == "Countdown Timer":
            return self.compare(self.clock, *a)
        if name == "Elapsed Time":
            return self.compare(int(self.time / .672), *a)
        if name == "Accumulate":
            return self.compare(self.ore[self.who(a[0], me)], a[1], a[2])
        raise AssertionError(f"모르는 조건 {name}")

    @staticmethod
    def change(table, key, how, n):
        table[key] = int(n) if how == "Set To" else max(0, table[key] + (int(n) if how == "Add" else -int(n)))

    def act(self, me, name, a):
        if name == "Set Deaths":
            self.change(self.deaths, (self.who(a[0], me), a[1]), a[2], a[3])
        elif name in ("Create Unit", "Create Unit with Properties"):
            owner = self.who(a[0], me)
            self.units += [[owner, a[1], a[3], 0] for _ in range(int(a[2]))]
            if owner == FOE:
                self.spawned[a[1], a[3]] += int(a[2])
        elif name == "Remove Unit":
            self.units = [u for u in self.units if u not in self.at(self.who(a[0], me), a[1])]
        elif name == "Remove Unit At Location":
            for u in self.at(self.who(a[0], me), a[1], a[3])[:int(a[2])]:
                self.units.remove(u)
        elif name == "Move Unit":
            for u in self.at(self.who(a[0], me), a[1], a[3]):
                u[2] = a[4]
        elif name == "Order":
            for u in self.at(self.who(a[0], me), a[1], a[2]):
                if u[2] != "core":
                    u[2], u[3] = "road", 6 if u[2].startswith("nest") else 1 if a[4] == "move" else u[3]
        elif name == "Set Switch":
            (self.switch.add if a[1] == "set" or a[1] == "randomize" and self.rng.random() < .5 else self.switch.discard)(a[0])
        elif name == "Set Countdown Timer":
            self.clock = int(a[1])
        elif name == "Set Resources":
            self.change(self.ore, self.who(a[0], me), a[1], a[2])
        elif name == "Set Score":
            self.change(self.score, self.who(a[0], me), a[1], a[2])
        elif name in ("Victory", "Defeat"):
            self.result[me] = name
        elif name == "Display Text Message":
            self.said.append((me, a[1], self.time))
        elif name not in ("Set Alliance Status", "Run AI Script", "Center View", "Set Mission Objectives",
                          "Leaderboard Computer Players", "Leader Board Points", "Minimap Ping"):
            raise AssertionError(f"모르는 액션 {name}")

    def play(self):
        """사람이 고르고, 적이 걷고 맞는다."""
        man = self.plan.cast.name("commander")
        for p in self.people:
            if self.v(recipe.SAW, p) == 1 and p not in self.todo:
                self.todo[p] = list(self.choose(self, p)) if self.choose else [f"kit{self.v(recipe.SEAT, p)}_1"]
            if self.v(recipe.SAW, p) == 0:
                self.todo.pop(p, None)
            elif self.todo.get(p):
                for u in self.at(p, man):
                    u[2] = self.todo[p].pop(0)
        for u in self.units[:]:
            if u[0] == FOE and u[2] == "road":
                u[3] -= 1
                if u[3] <= 0:
                    if self.rng.random() < self.kill:
                        self.units.remove(u)
                    else:
                        u[2] = "core"

    def run(self, limit=2400):
        phase = 0
        while self.time < limit and len(self.result) < len(self.people):
            for p, when in self.leave.items():
                if self.time >= when:
                    self.people.discard(p)
            for me in sorted(self.people) + [7, 8]:
                for _owners, when, do, keep, done in self.rows[me]:
                    if me in done or me in self.result or not all(self.holds(me, *c) for c in when):
                        continue
                    if not keep:
                        done.add(me)
                    for call in do:
                        self.act(me, *call)
            now = self.v(recipe.PHASE)
            if now == recipe.PREP and phase != now:
                self.history.append({p: self.v(recipe.SEAT, p) for p in self.people})
            phase = now
            self.play()
            self.time += STEP
            self.clock = max(0, self.clock - STEP / .672)
        return self


def short(n=4, **more):
    return recipe.Plan(STATS, rounds=n, **more)


class Draw(unittest.TestCase):
    def test_every_party(self):
        """누가 앉든 자리가 겹치지 않고, 같은 자리가 연달아 나오지 않으며, 빈자리마다 용병이 선다."""
        for bits in range(1, 16):
            people = [p for p in range(1, 5) if bits >> p - 1 & 1]
            with self.subTest(people=people):
                g = Game(short(), people, seed=bits).run()
                self.assertEqual(set(g.result.items()), {(p, "Victory") for p in people})
                self.assertEqual(len(g.history), 4)
                for row in g.history:
                    self.assertEqual(len(set(row.values())), len(people))
                    self.assertTrue(all(1 <= k <= 4 for k in row.values()))
                for a, b in zip(g.history, g.history[1:]):
                    self.assertTrue(all(a[p] != b[p] for p in people))

    def test_fair(self):
        """첫 라운드에 네 자리가 고르게 나온다."""
        plan, seen = short(3), collections.Counter()
        for seed in range(80):
            g = Game(plan, [2], seed=seed)
            seen[g.run(limit=8).history[0][2]] += 1
        self.assertEqual(set(seen), {1, 2, 3, 4})
        self.assertLess(max(seen.values()), 36)


class Flow(unittest.TestCase):
    def test_full_game(self):
        """열 라운드를 끝까지 가고, 적은 목록에 적은 만큼 정확히 나온다."""
        plan = recipe.Plan(STATS)
        for people in ([3], [1, 2, 3, 4]):
            g = Game(plan, people).run()
            self.assertEqual(set(g.result.values()), {"Victory"})
            for lane in recipe.LANES:
                for role in P.FOES:
                    want = sum(P.scaled(role, r.get(lane, {}).get(role, 0), len(people), plan.rules) for r in plan.rounds)
                    self.assertEqual(g.spawned[plan.cast.name(role), f"nest_{lane}"], want)
            self.assertEqual(g.score[people[0]], plan.rules["life"])

    def test_undefended_loses(self):
        g = Game(short(), [1, 2], kill=0).run()
        self.assertEqual(set(g.result.values()), {"Defeat"})
        self.assertLessEqual(len(g.history), 2)
        self.assertTrue(all(any("패배" in t for who, t, _w in g.said if who == p) for p in (1, 2)))

    def test_player_leaves(self):
        """도중에 나가면 그 자리를 용병이 바로 이어받고 남은 사람은 끝까지 간다."""
        g = Game(short(), [1, 3], leave={3: 45}).run()
        self.assertEqual(g.result, {1: "Victory"})
        self.assertEqual([len(r) for r in g.history][-1], 1)

    def test_nobody_chooses(self):
        """아무것도 고르지 않아도 싸움이 시작될 때 부대 1이 나간다."""
        g = Game(short(3), [4], choose=lambda g, p: []).run()
        self.assertEqual(g.result, {4: "Victory"})
        last = {}
        for who, text, when in g.said:              # 가만히 있는 사람에게 같은 안내가 되풀이되지 않는다
            self.assertGreater(when - last.get((who, text), -99), 5, text)
            last[who, text] = when


class Money(unittest.TestCase):
    def test_shop(self):
        """지원군은 바로 오고, 강화는 다음 라운드부터 그 자리에 남으며, 견본도 같은 수로 늘어난다."""
        plan, snap = recipe.Plan(STATS), []

        def choose(g, p):
            k = g.v(recipe.SEAT, p)
            snap.append((g.v(recipe.ROUND), k, [g.v(recipe.LEVEL, q) for q in range(1, 5)], g.ore[p], dict(collections.Counter(
                (u[0], u[1], u[2]) for u in g.units if u[2].startswith("show")))))
            return [f"level{k}", f"level{k}", f"kit{k}_2", f"kit{k}_1", f"help{k}", f"help{k}", f"help{k}"]
        g = Game(plan, [1], choose=choose).run()
        self.assertEqual(g.result, {1: "Victory"})
        r, levels = plan.rules, [0] * 5
        self.assertEqual(snap[0][3], r["start_minerals"])
        first_seat = snap[0][1]
        self.assertEqual(snap[1][2][first_seat - 1], 1)
        for _round, _k, now, _ore, shown in snap:
            for k, level in enumerate(now, 1):
                self.assertGreaterEqual(level, levels[k])
                self.assertLessEqual(level - levels[k], 1)
                levels[k] = level
                for j, kit in enumerate(plan.seats[k - 1]["kits"], 1):
                    grown = sum(P.amount(pair, level) - P.amount(pair, 0) for pair in kit["units"].values())
                    self.assertEqual(sum(n for (_o, _u, place), n in shown.items() if place == f"show{k}_{j}"), grown)
        said = " ".join(text for _p, text, _t in g.said)       # 안내에 적힌 돈과 실제로 오간 돈이 같다
        coins = lambda sign: sum(int(n) for n in re.findall(rf"\{sign}(\d+)원", said))
        self.assertEqual(r["start_minerals"] + coins("+") - coins("-"), g.ore[1])
        self.assertGreater(coins("-"), 0)

    def test_deploy_counts(self):
        """강화마다 나가는 부대가 데이터와 같고, 한 라운드에 두 번 나가지 않는다."""
        plan = recipe.Plan(STATS)
        for k, seat in enumerate(plan.seats, 1):
            for level in range(P.LEVELS):
                g = Game(plan, [1])
                g.deaths.update({(1, recipe.SEAT): k, (1, recipe.SAW): 2, (8, recipe.PHASE): recipe.PREP, (8, recipe.SETUP): 0,
                                 (k, recipe.LEVEL): level, (k, recipe.OWNER): 1, (8, recipe.LIFE): 9})
                for spot in (f"kit{k}_2", f"kit{k}_1"):
                    g.units.append([1, plan.cast.name("commander"), spot, 0])
                    for _owners, when, do, _keep, _done in g.rows[1]:
                        if any(n == "Always" for n, _a in when) or not all(g.holds(1, *c) for c in when):
                            continue
                        for call in do:
                            g.act(1, *call)
                got = collections.Counter(u[1] for u in g.units if u[0] == 1 and u[2] == f"post{k}")
                want = {plan.cast.name(r): P.amount(p, level) for r, p in seat["kits"][1]["units"].items()}
                self.assertEqual(dict(got), want)


class Choices(unittest.TestCase):
    def test_every_unit(self):
        """고를 수 있는 유닛은 모두 만들어지거나, 왜 안 되는지 알려 준다."""
        for role, spec in P.load("units.json")["roles"].items():
            for unit, label, *_rest in spec["choices"][1:]:
                with self.subTest(role=role, unit=unit):
                    try:
                        plan = recipe.Plan(STATS, {role: unit})
                    except recipe.RecipeError as e:
                        self.assertRegex(str(e), "같은 (유닛|무기)")
                        continue
                    text = plan.triggers()
                    self.assertNotIn(f'"{STATS[str(spec["choices"][0][0])]["name"]}"', text)
                    self.assertEqual(plan.names()[STATS[str(unit)]["name"]], label)

    def test_swap_together(self):
        """서로 자리를 바꾸는 유닛은 함께 바꾸면 된다."""
        plan = recipe.Plan(STATS, {"swarm": "질럿", "rifle": "히드라", "boss": "감염된 케리건"})
        self.assertIn("질럿", plan.say("title"))

    def test_refused(self):
        for swaps in ({"swarm": 103}, {"gun": 83}, {"flyer": 12}, {"nobody": 0}, {"swarm": "없는유닛"}):
            with self.assertRaises(recipe.RecipeError):
                recipe.Plan(STATS, swaps)

    def test_no_eud(self):
        self.assertNotRegex(recipe.Plan(STATS).triggers(), r"Memory|Masked")

    def test_particles(self):
        plan = recipe.Plan(STATS)
        self.assertEqual(plan.say("${brute}은 ${medic}을 ${gun}이"), "울트라는 메딕을 시즈탱크가")
        text = plan.triggers() + plan.briefing()
        self.assertNotRegex(text, r"을\(를\)|이\(가\)|은\(는\)|\$\{")

    def test_more(self):
        """라운드를 하나 더하고 트리거를 얹어도 나머지 진행은 그대로다."""
        here = os.path.join(P.HERE, "examples")
        plan = recipe.Plan(STATS, add=[os.path.join(here, "more-round.json")], extra=[os.path.join(here, "gift.txt")])
        self.assertEqual(len(plan.rounds), 11)
        self.assertEqual(plan.rounds[-1], recipe.Plan(STATS).rounds[-1])
        g = Game(plan, [2, 4]).run()
        self.assertEqual(set(g.result.values()), {"Victory"})
        self.assertEqual(len(g.history), 11)
        self.assertEqual(sum("절반" in t for _p, t, _t in g.said), 2)
        self.assertEqual(sum("샛길로 많이" in t for _p, t, _t in g.said), 2)


class Built(unittest.TestCase):
    """글에 모두 표시를 붙이고 유닛도 바꿔 맵을 한 장 만든다."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        mark = lambda v: ("◆" + v.replace("\n", "\n◆") if isinstance(v, str) else [mark(x) for x in v] if isinstance(v, list)
                          else {k: mark(x) for k, x in v.items()})
        theme = mark(P.load("theme.json"))
        theme["units"] = {role: f"◆{role}" for role in theme["units"]}
        name = os.path.join(cls.dir.name, "t.json")
        with open(name, "w", encoding="utf-8") as f:
            json.dump(theme, f, ensure_ascii=False)
        cls.path = os.path.join(cls.dir.name, "a.scx")
        cls.plan = recipe.Plan(STATS, {"swarm": "히드라", "walker": "드라군"}, name)
        recipe.build(cls.plan, cls.path)
        chk = os.path.join(cls.dir.name, "a.chk")
        subprocess.run([scmap.find_cli(), "chk", cls.path, chk], check=True, capture_output=True)
        with open(chk, "rb") as f:
            cls.sections = dict(recipe.read_sections(f.read()))

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_roundtrip(self):
        out = subprocess.run([scmap.find_cli(), "roundtrip", self.path], capture_output=True, text=True, check=True).stdout
        self.assertIn("CHK 바이트 일치 : 예", out)

    def test_all_text_from_theme(self):
        """표시가 없는 한글이 맵에 하나도 없어야 한다."""
        wide = "STRx" in self.sections
        blob = bytes(self.sections["STRx" if wide else "STR "])
        for part in blob.split(b"\0"):
            text = part.decode("utf-8", "replace")
            for line in re.split(r"[\r\n]+", text):
                if re.search("[가-힣]", line):
                    self.assertIn("◆", line)

    def test_tables(self):
        s = self.sections
        self.assertFalse(any(s["PUNI"][228 * 12:228 * 13]))
        self.assertFalse(any(s["PUPx"][61 * 24:61 * 26]))
        self.assertEqual(s["PTEx"][44 * 24:44 * 25], s["PTEx"][44 * 25:44 * 26])
        self.assertEqual(s["UPRP"][2], 8)
        self.assertEqual(s["UPRP"][7], 100)


if __name__ == "__main__":
    unittest.main()
