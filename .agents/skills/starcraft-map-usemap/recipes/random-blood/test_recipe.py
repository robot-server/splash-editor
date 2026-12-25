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


MORE = copy.deepcopy(UNITS)         # 영웅 하나와 조합식 하나를 더한 목록
MORE["heroes"]["혼합3"] = {"tier": 3, "draw": False, "unit": "Infested Kerrigan (Infested Terran)",
                         "hp": 2400, "armor": 3, "damage": 60}
MORE["merges"].insert(0, {"from": {"돌격2": 1, "사격2": 1}, "to": "혼합3"})
EXTRA = recipe.load_json(os.path.join(HERE, "examples", "rhino.json"))
with open(os.path.join(HERE, "examples", "rhino.txt"), encoding="utf-8") as f:
    EXTRA_TRIGGERS = f.read()


def marked(value):
    """테마의 모든 글에 표시를 붙인다."""
    if isinstance(value, dict):
        return {k: marked(v) for k, v in value.items()}
    if isinstance(value, list):
        return [marked(v) for v in value]
    return "ZQ" + value


def sections(cli, folder):
    path = os.path.join(folder, "a.chk")
    cli.run("chk", cli.path, path)
    with open(path, "rb") as f:
        raw = f.read()
    out, at = {}, 0
    while at + 8 <= len(raw):
        size = struct.unpack_from("<I", raw, at + 4)[0]
        out[raw[at:at + 4]] = raw[at + 8:at + 8 + size]
        at += 8 + size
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
        live |= {UNITS["tower"]["unit"], UNITS["chooser"]["unit"], *recipe.BEACONS}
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
                clock = who == [recipe.CLOCK] and "camp 4" not in repr(act)
                if set(who) <= {man, machine} and act and not clock:
                    mine.append((who, cond, act))
            text = re.sub(rf"{man}\b", "MAN", re.sub(rf"{machine}\b", "COM", repr(mine)))
            text = re.sub(rf"(camp|spawn|shop|pad) {i}\b", r"\1 N", text)
            seen.append(text)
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
        """16 가지 스위치 값에서 등급의 비를 실제 조건으로 센다."""
        count = [0] * len(RULES["draw"]["weights"])
        for _, cond, act in self.blocks:
            tier = re.search(r'"%s", Set To, (\d)' % recipe.SLOTS["tier"], " ".join(act))
            if tier and any("Switch" in c for c in cond):
                self.assertEqual(sum("Switch" in c for c in cond), 4)
                count[int(tier[1]) - 1] += 1
        self.assertEqual(count, RULES["draw"]["weights"])

    def test_one_more_line_adds_one_more(self):
        """목록에 한 줄 더하면 그만큼만 늘고 나머지 트리거는 그대로다."""
        now = recipe.triggers(RULES, MORE, THEME)
        old, new = (set(x.split(scmap.TRIGGER_SEP)) for x in (self.text, now))
        added = [x for x in new - old if "Infested Kerrigan" not in x]
        self.assertTrue(new - old)
        # 새 조합식이 들어간 목표 글만 더 바뀐다
        self.assertTrue(all("Set Mission Objectives" in x for x in added), added)
        rules = copy.deepcopy(RULES)
        rules["shop"] += [{"id": "heal", "price": 15, "do": "heal"},
                          {"id": "units", "price": 10, "do": "units", "role": "연사", "count": 3}]
        recipe.check(rules, UNITS)
        self.assertIn('"pad 4 heal"', recipe.triggers(rules, UNITS, THEME))
        self.assertEqual(len({b for _, b, _ in recipe.pads(rules)}), 6)

    def test_texts_have_no_leftover_placeholders(self):
        whole = self.text + recipe.briefing(RULES, UNITS, THEME)
        self.assertFalse(re.findall(r"\{\w+\}", whole))

    def test_bad_lists(self):
        for key, value in (("goal_kills", 305), ("goal_kills", 10), ("shop", []),
                           ("draw", {"weights": [12, 3], "pity_after": 2})):
            with self.subTest(key), self.assertRaises(ValueError):
                recipe.check({**RULES, key: value}, UNITS)
        for merge in ({"from": {"돌격1": 1}, "to": "돌격2"}, {"from": {"없음": 2}, "to": "돌격2"}):
            with self.subTest(merge), self.assertRaises(ValueError):
                recipe.check(RULES, {**UNITS, "merges": [merge]})
        lonely = copy.deepcopy(MORE)
        lonely["merges"].pop(0)
        with self.assertRaisesRegex(ValueError, "얻을 길"):
            recipe.check(RULES, lonely)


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
    """유닛 둘을 바꾸고 모든 글에 표시를 붙여 만든 뒤, 표시 없는 글과 앞 유닛이 남는지 센다."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.path = os.path.join(cls.dir.name, "changed.scx")
        cls.stats = recipe.unit_stats()
        cls.units = recipe.apply_units(UNITS, ["연사=Terran Ghost", "chooser=Terran SCV"])

        cls.theme = marked(THEME)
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

    def test_every_text_comes_from_theme(self):
        found = 0
        for name, body in sections(self.cli, self.dir.name).items():
            if name not in (b"STR ", b"STRx"):
                continue
            for raw in body.split(b"\0"):
                text = raw.decode("utf-8", "ignore")
                if re.search("[가-힣]", text):
                    found += 1
                    self.assertIn("ZQ", text)
        self.assertGreater(found, 40)

    def test_stats_follow_unit(self):
        got = self.cli.run("unitdef", "get", self.path, "1")
        self.assertRegex(got, rf"체력\s+: {UNITS['squads']['연사']['hp']} ")
        chk = sections(self.cli, self.dir.name)
        self.assertEqual(len(chk[b"UNIx"]), 228 * 16 + 130 * 4)
        for role, spec in {**recipe.fighters(self.units), "tower": self.units["tower"]}.items():
            gun = recipe.gun_of(self.stats, self.ids[role])
            self.assertEqual(struct.unpack_from("<H", chk[b"UNIx"], 228 * 16 + 2 * gun)[0],
                             spec["damage"], role)

    def test_nothing_to_press_in_vain(self):
        """연구소도 생산 건물도 없으므로 생산·업그레이드·기술은 모두 막혀 있다."""
        chk = sections(self.cli, self.dir.name)
        for name, kinds, parts in ((b"PUNI", 228, 13), (b"PUPx", 61, 26), (b"PTEx", 44, 26)):
            self.assertEqual(len(chk[name]), kinds * (parts + 12))
            self.assertFalse(any(chk[name][:kinds * parts]), name)

    def test_seats_are_even_and_shops_apart(self):
        """네 진영에서 광장까지 걷는 거리가 같고, 가게에는 걸어서 못 간다."""
        grid = scmap.walk_grid(self.cli, RULES["tileset"], 0, 0, recipe.SIZE, recipe.SIZE)
        cell = lambda p, k: tuple(int(v * 4) for v in recipe.seat(*p, k))
        steps = []
        for k in range(recipe.SEATS):
            far = flood(grid, cell(recipe.CAMP, k))
            steps.append(far[recipe.MID * 4, recipe.MID * 4])
            shop = flood(grid, cell(recipe.HOME, k))
            for spot in [p[2] for p in recipe.pads(RULES)]:
                self.assertIn(cell(spot, k), shop)
            for j in range(recipe.SEATS):
                self.assertNotIn(cell(recipe.HOME, j), far)
        self.assertLessEqual(max(steps) - min(steps), 4)     # 미니타일 넷 = 한 칸


@unittest.skipUnless(READY, "SPLASH_CLI 와 SC_INSTALL 이 필요합니다")
class Extended(unittest.TestCase):
    """영웅·조합식 하나와 중립 사건을 얹어도 기본 진행이 그대로인지 본다."""

    def test_base_is_untouched(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "more.scx")
            recipe.build(path, RULES, MORE, THEME, recipe.unit_stats(), EXTRA, EXTRA_TRIGGERS)
            cli = scmap.Cli(path)
            self.assertTrue(cli.roundtrip())
            made = blocks(cli.trigger_text())
        base = blocks(recipe.triggers(RULES, MORE, THEME))
        more = blocks(EXTRA_TRIGGERS)
        self.assertEqual(len(made), len(base) + len(more))
        shape = lambda rows: [(who, len(c), [a.split("(")[0] for a in act]) for who, c, act in rows]
        self.assertEqual(shape(made[:len(base)]), shape(base))
        self.assertEqual(shape(made[len(base):]), shape(more))

    def test_clashes_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "bad.scx")
            for extra, why in (({"units": [], "unit": []}, "모르는 항목"),):
                with self.assertRaisesRegex(ValueError, why):
                    recipe.build(path, RULES, UNITS, THEME, {}, extra)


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
