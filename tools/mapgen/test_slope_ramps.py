"""비스듬한 벼랑과 램프를 확인한다.

    python3 -m unittest test_slope_ramps          # tools/mapgen 에서

타일셋 표를 다시 재는 시험은 splash-cli 와 SC_INSTALL 이 있어야 돈다.
`SLOPE_RAMP_KEEP=폴더` 를 주면 만든 맵을 남긴다. 눈으로 볼 때 쓴다.
"""

import os
import shutil
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

import scmap

SIZE = 64


def ready() -> bool:
    try:
        scmap.find_cli()
        return os.path.isdir(scmap.find_install())
    except scmap.CliError:
        return False


def strokes(cells, terrain, size=SIZE):
    """ISOM 마름모의 중심은 (짝수 x, y) 이고 (x/2 + y) 가 짝수인 곳이다."""
    return [(x, y, terrain, 1) for x, y in sorted(cells, key=lambda c: (c[1], c[0]))
            if x % 2 == 0 and (x // 2 + y) % 2 == 0 and 0 <= x < size and 0 <= y < size]


class Geometry(unittest.TestCase):
    def test_bank_follows_two_to_one_slope(self):
        """왼쪽 아래로 내려가면 벼랑은 오른쪽으로 두 칸 갈 때 한 칸 내려간다."""
        low, high = scmap.slope_bank("left", 40, 40)
        edge = {x: min(y for a, y in low if a == x) for x in range(32, 49)}
        self.assertEqual(edge[48] - edge[32], 8)
        self.assertFalse(low & high)

    def test_low_ground_is_on_the_named_side(self):
        for way, spot in {"left": (36, 44), "right": (44, 44),
                          "up_left": (36, 36), "up_right": (44, 36)}.items():
            low, high = scmap.slope_bank(way, 40, 40)
            self.assertIn(spot, low, way)
            self.assertIn((80 - spot[0], 80 - spot[1]), high, way)

    def test_unknown_way_is_refused(self):
        for call in (lambda: scmap.slope_bank("down", 10, 10),
                     lambda: scmap.slope_ramps(4, "down")):
            with self.assertRaises(ValueError):
                call()

    def test_spots_come_nearest_first_and_on_the_lattice(self):
        for way in scmap.SLOPE_WAYS:
            for e in scmap.slope_ramps(4, way):
                spots = scmap.slope_ramp_spots(e, 32, 32)
                x, y = spots[0]
                slope = scmap.SLOPE_WAYS[way][0]
                self.assertEqual(2 * (y - 32) - slope * (x - 32), e["offset"])
                self.assertTrue(all(a % 2 == 0 for a, _ in spots))

    def test_every_tileset_has_both_downward_ways(self):
        for ts in range(8):
            for way in ("left", "right"):
                self.assertTrue(scmap.slope_ramps(ts, way), (ts, way))


@unittest.skipUnless(ready(), "splash-cli 와 SC_INSTALL 이 필요하다")
class Placement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keep = os.environ.get("SLOPE_RAMP_KEEP")
        cls.tmp = None if cls.keep else tempfile.TemporaryDirectory()
        cls.dir = cls.keep or cls.tmp.name
        os.makedirs(cls.dir, exist_ok=True)
        cls.scratch = tempfile.TemporaryDirectory()
        cls.bases, cls.lock = {}, threading.Lock()

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()
        if cls.tmp:
            cls.tmp.cleanup()

    def blank(self, name, ts, terrain):
        """그 지형으로 채운 맵과 지형 번호표. 바탕은 한 번만 만들어 베낀다."""
        with self.lock:
            if (ts, terrain) not in self.bases:
                base = scmap.new_map(os.path.join(self.scratch.name, f"{len(self.bases)}.scx"),
                                     SIZE, SIZE, ts, terrain=terrain)
                known = next((t for (n, _), (_, t) in self.bases.items() if n == ts), None)
                self.bases[ts, terrain] = base.path, known or base.terrain_types()
            path, types = self.bases[ts, terrain]
        return scmap.Cli(shutil.copy(path, os.path.join(self.dir, name + ".scx"))), types

    def slope(self, name, ts, high, low, way, at):
        """맵을 가로지르는 비스듬한 벼랑 하나."""
        cli, types = self.blank(name, ts, low)
        cells = {(x, y) for x in range(SIZE) for y in range(SIZE)
                 if scmap.slope_side(way, *at, x, y) <= 0}
        cli.isom_batch(strokes(cells, types[high]))
        return cli

    def linked(self, cli, ts, way, at):
        """벼랑에서 멀리 떨어진 위쪽 땅과 아래쪽 땅이 맵 전체에서 이어지는가."""
        grid = scmap.walk_grid(cli, ts, 0, 0, SIZE, SIZE)
        down = scmap.SLOPE_WAYS[way][1]
        a, b = (scmap.nearest_walkable(grid, at[0] * 4, (at[1] + s * down * 14) * 4, radius=10)
                for s in (-1, 1))
        self.assertTrue(a and b)
        return scmap.walk_reachable(grid, a, b)

    def test_every_measured_ramp_still_fits_and_walks(self):
        """표를 통째로 다시 잰다. 자리를 격자에서 일부러 어긋나게 부른다."""
        for ts in range(8):       # 나란히 돌기 전에 타일 표를 채워 둔다
            cli = scmap.Cli("")
            scmap.tileset_tiles(cli, ts)
            scmap.terrain_groups(cli, ts)
        jobs = [(ts, e, ((32, 32), (31, 30), (33, 33))[n % 3])
                for ts in range(8) for way in scmap.SLOPE_WAYS
                for n, e in enumerate(scmap.slope_ramps(ts, way))]

        def run(job):
            ts, e, at = job
            name = f"{scmap.TILESET_NAMES[ts]}-{e['way']}-{e['id']}-{e['low'].replace(' ', '')}"
            cli = self.slope(name, ts, e["high"], e["low"], e["way"], at)
            before = self.linked(cli, ts, e["way"], at)
            got = scmap.place_slope_ramp(cli, *at, e["way"], ts, ids=[e["id"]])
            return name, before, got, self.linked(cli, ts, e["way"], at)

        with ThreadPoolExecutor(min(8, os.cpu_count() or 2)) as pool:
            rows = list(pool.map(run, jobs))
        self.assertGreaterEqual(len(rows), 94)
        for (ts, e, at), (name, before, got, after) in zip(jobs, rows):
            with self.subTest(name):
                self.assertFalse(before, "램프 없이도 이어져 있다")
                self.assertTrue(got, "놓지 못했다")
                self.assertTrue(after, "놓았는데 안 이어진다")
                self.assertLessEqual(abs(got["x"] + got["w"] / 2 - at[0]), 4)

    def test_bank_turns_a_straight_cliff_into_a_ramp(self):
        """가로로 곧은 벼랑도 slope_bank 대로 깎으면 자리와 방향만으로 놓인다."""
        ts, at = 4, (32, 32)

        def run(way):
            cli, types = self.blank(f"bank-{way}", ts, "High Dirt")
            down = scmap.SLOPE_WAYS[way][1]
            low, high = scmap.slope_bank(way, *at)
            room = {(x, y) for x in range(SIZE) for y in range(SIZE) if down * (y - at[1]) > 0}
            cli.isom_batch(strokes((room | low) - high, types["Dirt"]))
            before = self.linked(cli, ts, way, at)
            return before, scmap.place_slope_ramp(cli, *at, way), self.linked(cli, ts, way, at)

        with ThreadPoolExecutor(4) as pool:
            for way, (before, got, after) in zip(scmap.SLOPE_WAYS, pool.map(run, scmap.SLOPE_WAYS)):
                with self.subTest(way):
                    self.assertFalse(before)
                    self.assertTrue(got)
                    self.assertTrue(after)

    def test_no_room_leaves_the_map_alone(self):
        """두 단을 한 번에 내려가는 벼랑은 표는 맞아도 걸어서 안 이어진다."""
        at = (32, 32)
        # 이 벼랑은 배치 표만 보면 놓을 수 있다고 나온다 (Space Platform 302번)
        cli = self.slope("two-steps", 1, "Elevated Catwalk", "Low Platform", "left", at)
        tiles = cli.tiles()
        fake = dict(id=302, w=6, h=6, way="left", offset=10,
                    high="Elevated Catwalk", low="Low Platform")
        real = scmap.slope_ramps
        scmap.slope_ramps = lambda *_: [fake]
        try:
            self.assertIsNone(scmap.place_slope_ramp(cli, *at, "left", 1, reach=2))
        finally:
            scmap.slope_ramps = real
        self.assertEqual(cli.tiles(), tiles)
        self.assertEqual(cli.doodads(), [])

    def test_flat_ground_and_avoided_cells_are_refused(self):
        flat, _ = self.blank("flat", 4, "Dirt")
        self.assertIsNone(scmap.place_slope_ramp(flat, 32, 32, "left"))
        cli = self.slope("avoid", 4, "High Dirt", "Dirt", "left", (32, 32))
        every = {(x, y) for x in range(SIZE) for y in range(SIZE)}
        self.assertIsNone(scmap.place_slope_ramp(cli, 32, 32, "left", avoid=every))


if __name__ == "__main__":
    unittest.main()
