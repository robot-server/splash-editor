#!/usr/bin/env python3
"""레시피 시험. SPLASH_CLI 와 SC_INSTALL 이 있으면 실제로 맵도 만들어 본다.

    python3 test_recipe.py
"""
import copy
import os
import re
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import recipe  # noqa: E402
import simulate  # noqa: E402
import scmap  # noqa: E402

RULES, UNITS, THEME = (recipe.data(n) for n in ("rules.json", "units.json", "theme.json"))


def ready() -> bool:
    try:
        scmap.find_cli()
        scmap.find_install()
        return True
    except scmap.CliError:
        return False


READY = ready()


def blocks(text):
    """트리거 글을 (주인들, 조건 줄, 동작 줄) 로 나눈다."""
    out = []
    for m in re.finditer(r"Trigger\((.*?)\)\{\nConditions:\n(.*?)\nActions:\n(.*?)\n\}", text, re.S):
        lines = [[x.strip().rstrip(";") for x in part.splitlines() if x.strip()]
                 for part in m.groups()[1:]]
        out.append((re.findall(r'"([^"]+)"', m.group(1)), *lines))
    return out


class Rules(unittest.TestCase):
    def setUp(self):
        self.text = recipe.triggers(RULES, UNITS, THEME)
        self.blocks = blocks(self.text)

    def test_limits(self):
        for who, cond, act in self.blocks:
            self.assertLessEqual(len(cond), 16, cond)
            self.assertLessEqual(len(act), 64, act)

    def test_no_eud(self):
        """죽음 수 조건은 정해 둔 칸과 영웅에만 쓴다."""
        known = set(recipe.SLOTS.values()) | {s["unit"] for s in UNITS["heroes"].values()}
        used = set(re.findall(r'Deaths\("[^"]+", "([^"]+)"', self.text))
        self.assertLessEqual(used, known)

    def test_slots_never_die(self):
        """값을 적는 칸은 서로 다르고, 맵에 나오는 유닛이 아니다."""
        slots = list(recipe.SLOTS.values())
        self.assertEqual(len(slots), len(set(slots)))
        live = {s["unit"] for s in recipe.fighters(UNITS).values()}
        live |= {UNITS["tower"]["unit"], UNITS["chooser"]["unit"], *recipe.BEACONS.values()}
        self.assertFalse(live & set(slots))

    def test_wait_only_on_clock(self):
        owners = {o for who, _, act in self.blocks for o in who if any("Wait(" in a for a in act)}
        self.assertEqual(owners, {recipe.CLOCK})

    def test_every_seat_has_same_rules(self):
        """네 자리의 트리거는 자리 번호만 다르다."""
        seen = []
        for i in range(1, 5):
            man, machine = f"Player {i}", f"Player {i + 4}"
            mine = []
            for who, cond, act in self.blocks:
                act = [a for a in act if "Set Alliance Status" not in a]
                clock = who == [recipe.CLOCK] and not any("Give Units" in a for a in act)
                if set(who) <= {man, machine} and act and not clock:
                    mine.append((who, cond, act))
            text = re.sub(rf"{man}\b", "MAN", re.sub(rf"{machine}\b", "COM", repr(mine)))
            text = re.sub(rf"(진영|가게|나오는 곳) {i}", r"\1 N", text)
            seen.append(re.sub(rf'"{i} (\w+)"', r'"N \1"', text))
        self.assertGreater(len(seen[0]), 1000)
        self.assertEqual(len(set(seen)), 1)

    def test_all_are_enemies(self):
        """컴퓨터끼리는 처음에 동맹이라 여덟 명을 모두 적으로 돌려야 혼자서도 난투가 된다."""
        pairs = {(who[0], o) for who, _, act in self.blocks
                 for o in re.findall(r'Set Alliance Status\("([^"]+)", Enemy\)', " ".join(act))}
        self.assertEqual(len(pairs), 8 * 7)

    def test_empty_seat_goes_to_computer(self):
        for i in range(1, 5):
            take = [c for who, c, act in self.blocks
                    if who == [f"Player {i + 4}"] and any("Give Units" in a for a in act)]
            self.assertEqual(len(take), 1)
            self.assertIn(recipe.var("beat", "Exactly", 0, f"Player {i}"), take[0])

    def test_goal_reached_ends_for_everyone(self):
        ends = [(who, act) for who, _, act in self.blocks if act in (["Victory()"], ["Defeat()"])]
        self.assertEqual(len(ends), 2)
        for who, _ in ends:
            self.assertEqual(who, [f"Player {i}" for i in range(1, 5)])

    def test_draw_odds(self):
        """64 가지 스위치 값에서 등급과 계열의 비를 실제 조건으로 센다."""
        count = {}
        tier_rules = [(c, a) for _, c, a in self.blocks
                      if any(x.startswith('Set Deaths("Current Player", "%s"' % recipe.SLOTS["tier"])
                             for x in a) and any("Switch" in x for x in c)]
        for value in range(64):
            on = {s for i, s in enumerate(recipe.DRAW_BITS) if value >> i & 1}
            tier = 1
            for cond, act in tier_rules:
                want = [re.match(r'Switch\("Switch (\d+)", (set|not set)\)', c) for c in cond]
                if all((int(m[1]) in on) == (m[2] == "set") for m in want if m):
                    tier = int(re.search(r"Set To, (\d)", " ".join(act))[1])
            line = value >> 4
            count[tier, line] = count.get((tier, line), 0) + 1
        for line in range(3):
            self.assertEqual([count[t, line] for t in (1, 2, 3)], [12, 3, 1])

    def test_texts_have_no_leftover_placeholders(self):
        whole = self.text + recipe.briefing(RULES, UNITS, THEME)
        self.assertFalse(re.findall(r"\{\w+\}", whole))

    def test_bad_rules(self):
        for key, value in (("goal_kills", 305), ("goal_kills", 10), ("merge", 1)):
            with self.assertRaises(ValueError):
                recipe.check_rules({**RULES, key: value})


class Ground(unittest.TestCase):
    def test_symmetry(self):
        """지형 함수는 좌우·상하로 완전히 같다."""
        for y in range(1, 96):
            for x in range(1, 96):
                self.assertEqual(recipe.ground(x, y), recipe.ground(96 - x, y))
                self.assertEqual(recipe.ground(x, y), recipe.ground(x, 96 - y))


class Simulation(unittest.TestCase):
    def test_game_ends_and_seats_get_help(self):
        rules = {**RULES, "goal_kills": 60}
        spec = simulate.specs(UNITS)
        game = simulate.Game(rules, spec, 1).run()
        self.assertGreaterEqual(max(game["kills"]), 60)
        g = simulate.Game(rules, spec, 1)
        g.kills = [100, 60, 80, 0]
        self.assertEqual([g.behind(p) for p in range(4)], [0, 1, 0, 2])


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요합니다")
class Units(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stats = recipe.unit_stats()

    def test_blocked_units(self):
        for pair, why in (("연사=Protoss Scout", "공중"), ("연사=Zerg Lurker", "명령"),
                          ("연사=Protoss Dark Templar", "숨어"), ("연사=Terran Medic", "무기가 없"),
                          ("연사=Terran Siege Tank (Siege Mode)", "움직이지"),
                          ("연사=Zerg Zergling", "같은 유닛"), ("tower=Terran Marine", "건물이 아닙"),
                          ("연사=No Such Unit", "모르는")):
            with self.subTest(pair), self.assertRaisesRegex(ValueError, why):
                recipe.resolve(recipe.apply_units(UNITS, [pair]), self.stats)

    def test_bad_role(self):
        with self.assertRaises(ValueError):
            recipe.apply_units(UNITS, ["없는역할=Terran Marine"])


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요합니다")
class Build(unittest.TestCase):
    """유닛 하나와 글을 모두 바꿔 한 번만 만들고, 앞 이름과 글이 남는지 센다."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.path = os.path.join(cls.dir.name, "changed.scx")
        cls.stats = recipe.unit_stats()
        cls.units = recipe.apply_units(UNITS, ["연사=Terran Ghost", "chooser=Terran SCV"])

        def swap(v):
            if isinstance(v, dict):
                return {k: swap(x) for k, x in v.items()}
            if isinstance(v, list):
                return [swap(x) for x in v]
            return "NEW " + re.sub(r"[가-힣★]+", "Q", v)
        cls.theme = swap(THEME)
        cls.ids = recipe.build(cls.path, RULES, cls.units, cls.theme, cls.stats)
        cls.cli = scmap.Cli(cls.path)
        cls.text = cls.cli.trigger_text()

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_roundtrip(self):
        self.assertTrue(self.cli.roundtrip())

    def test_nothing_old_left(self):
        for old in ("Terran Marine", "Terran Civilian"):
            self.assertNotIn(f'"{old}"', self.text)
        self.assertIn('"Terran Ghost"', self.text)
        shown = re.findall(r'(?:Display Text Message\(Always Display, |Objectives\()"([^"]*)"', self.text)
        self.assertTrue(shown)
        self.assertFalse([s for s in shown if re.search("[가-힣]", s)])

    def test_stats_follow_unit(self):
        got = self.cli.run("unitdef", "get", self.path, "1")
        self.assertRegex(got, rf"체력\s+: {UNITS['squads']['연사']['hp']} ")
        self.assertIn("NEW Q", got)
        chk = os.path.join(self.dir.name, "a.chk")
        self.cli.run("chk", self.path, chk)
        with open(chk, "rb") as f:
            raw = f.read()
        at = raw.index(b"UNIx")
        self.assertEqual(struct.unpack_from("<I", raw, at + 4)[0], 228 * 16 + 130 * 4)
        for role, spec in {**recipe.fighters(self.units), "tower": self.units["tower"]}.items():
            gun = recipe.gun_of(self.stats, self.ids[role])
            self.assertEqual(struct.unpack_from("<H", raw, at + 8 + 228 * 16 + 2 * gun)[0],
                             spec["damage"], role)

    def test_seats_are_even_and_shops_apart(self):
        """네 진영에서 광장까지 걷는 거리가 같고, 가게에는 걸어서 못 간다."""
        grid = scmap.walk_grid(self.cli, RULES["tileset"], 0, 0, recipe.SIZE, recipe.SIZE)
        cell = lambda p, k: tuple(int(v * 4) for v in recipe.seat(*p, k))
        steps = []
        for k in range(recipe.SEATS):
            far = flood(grid, cell(recipe.CAMP, k))
            steps.append(far[recipe.MID * 4, recipe.MID * 4])
            shop = flood(grid, cell(recipe.HOME, k))
            for spot in recipe.PADS.values():
                self.assertIn(cell(spot, k), shop)
            for j in range(recipe.SEATS):
                self.assertNotIn(cell(recipe.HOME, j), far)
        self.assertLessEqual(max(steps) - min(steps), 4)     # 미니타일 넷 = 한 칸


def flood(grid, start):
    from collections import deque
    seen, queue = {start: 0}, deque([start])
    while queue:
        x, y = queue.popleft()
        for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= b < len(grid) and 0 <= a < len(grid[0]) and grid[b][a] and (a, b) not in seen:
                seen[a, b] = seen[x, y] + 1
                queue.append((a, b))
    return seen


if __name__ == "__main__":
    unittest.main()
