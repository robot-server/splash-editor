"""밀리 생성기의 요청한 입구가 저장 파일까지 보존되는지 확인한다.

tools/mapgen에서 MELEE_ENTRANCE_TEST=1 python3 -m unittest test_melee_entrances.
splash-cli와 SC_INSTALL이 필요하다.
"""

import ast
import math
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import scmap


SCRIPT = (Path(__file__).resolve().parents[2]
          / ".agents/skills/starcraft-map-melee/scripts/make_melee.py")
sys.path.insert(0, str(SCRIPT.parent))
import make_melee


class RampDispatch(unittest.TestCase):
    def test_all_ways_use_slope_ramp(self):
        protected = {(x, y) for x in range(10) for y in range(10)}
        ramps = [types.SimpleNamespace(center=(4, 4), way=way, protected=protected)
                 for way in scmap.SLOPE_WAYS]
        starts = list(range(4))
        avoid = {(20, 20)}
        dd2 = {"id": 13, "x": 1, "y": 1, "w": 6, "h": 6}
        with mock.patch.object(scmap, "place_slope_ramp", return_value=dd2) as dd2_place:
            required = make_melee.place_main_ramps(
                object(), starts, ramps, 4, "Dirt", "High Dirt", avoid)
        self.assertEqual(len(required), 4)
        self.assertEqual(dd2_place.call_count, 4)
        self.assertEqual([call.args[3] for call in dd2_place.call_args_list],
                         list(scmap.SLOPE_WAYS))
        for call in dd2_place.call_args_list:
            self.assertEqual(call.kwargs.get("avoid"), avoid)

        for ts, low, high in ((0, "Dirt", "High Dirt"),
                              (4, "Jungle", "Temple")):
            with self.subTest(ts=ts, low=low), \
                    mock.patch.object(scmap, "place_slope_ramp", return_value=dd2) as normal:
                make_melee.place_main_ramps(object(), starts, ramps, ts, low, high, avoid)
                self.assertEqual(normal.call_count, 4)

    def test_ramp_failure_raises(self):
        ramp = types.SimpleNamespace(center=(4, 4), way="up_left", protected={(4, 4)})
        with mock.patch.object(scmap, "place_slope_ramp", return_value=None):
            with self.assertRaises(scmap.CliError):
                make_melee.place_main_ramps(object(), [(1, 1)], [ramp],
                                            4, "Dirt", "High Dirt", set())

    def test_saved_doodads_are_checked(self):
        cli = types.SimpleNamespace(doodads=lambda: [])
        make_melee.check_saved_entrances(cli, [])
        with self.assertRaises(scmap.CliError):
            make_melee.check_saved_entrances(cli, [(12, 1, 2)])


@unittest.skipUnless(os.environ.get("MELEE_ENTRANCE_TEST"), "설치본을 쓰는 밀리 통합 검사")
class MeleeEntrances(unittest.TestCase):
    def assert_ramps(self, cli, players, size, symmetry):
        starts = make_melee.start_positions(players, symmetry, size, size, 25)
        args = types.SimpleNamespace(players=players, natural_distance=24, main_entry="ramp")
        sites = make_melee.plan_naturals(args, starts, size, size)
        ramps = [make_melee.melee_shape.slope_entrance(start, site[:2])
                 for start, site in zip(starts, sites)]
        doors = cli.doodads()
        self.assertEqual(len(doors), len(ramps), doors)
        props = scmap.tileset_tiles(cli, 4)
        tiles = cli.tiles(0, 0, size, size)
        full_walk = scmap.walk_grid(cli, 4, 0, 0, size, size)
        saved_starts = {(u["x"] // 32, u["y"] // 32) for u in cli.units()
                        if u["type"] == scmap.START_LOCATION}
        self.assertEqual(saved_starts, set(starts))
        claimed_flags = set()
        for start, ramp in zip(starts, ramps):
            with self.subTest(start=start, way=ramp.way):
                # DD2 수가 아니라 저장된 램프 속성 칸과 국소 통행으로 각 입구를 센다.
                flags = {(x, y) for x, y in ramp.protected
                         if 0 <= x < size and 0 <= y < size
                         and (props.get(tiles[y][x]) or (0, 0, 0, 0))[3]}
                self.assertTrue(flags)
                self.assertFalse(flags & claimed_flags)
                claimed_flags.update(flags)
                nearby = [d for d in doors if (d["x"], d["y"]) in ramp.protected]
                ids = {e["id"] for e in scmap.slope_ramps(4, ramp.way)
                       if (e["low"], e["high"]) == ("Dirt", "High Dirt")}
                self.assertEqual(len(nearby), 1)
                self.assertIn(nearby[0]["id"], ids)

                x0, y0 = max(0, ramp.center[0] - 12), max(0, ramp.center[1] - 12)
                x1, y1 = min(size, ramp.center[0] + 13), min(size, ramp.center[1] + 13)
                grid = [row[x0 * 4:x1 * 4] for row in full_walk[y0 * 4:y1 * 4]]
                ends = [scmap.nearest_walkable(grid, (x - x0) * 4 + 2,
                                               (y - y0) * 4 + 2, radius=8)
                        for x, y in ramp.ends]
                self.assertTrue(all(p is not None for p in ends), ends)
                self.assertTrue(scmap.walk_reachable(grid, *ends))
                closed = [row[:] for row in grid]
                for x, y in flags:
                    if x0 <= x < x1 and y0 <= y < y1:
                        for my in range((y - y0) * 4, (y - y0 + 1) * 4):
                            for mx in range((x - x0) * 4, (x - x0 + 1) * 4):
                                closed[my][mx] = 0
                self.assertFalse(scmap.walk_reachable(closed, *ends))
        self.assertEqual(len(ramps), players)
        return {ramp.way for ramp in ramps}

    def check_map(self, kind, expected_ids=None):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / f"{kind}.scx"
            proc = subprocess.run([
                sys.executable, str(SCRIPT), str(path), "--players", "2",
                "--size", "128x128", "--tileset", "jungle",
                "--symmetry", "rot180", "--main-entry", kind,
                "--doodads", "0", "--install", scmap.find_install(),
            ], capture_output=True, text=True, timeout=300)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

            cli = scmap.Cli(str(path))
            doors = cli.doodads()
            if kind == "ramp":
                ways = self.assert_ramps(cli, 2, 128, "rot180")
                self.assertTrue(ways & {"up_left", "up_right"})
                self.assertTrue(ways & {"left", "right"})
            else:
                self.assertEqual(len(doors), 2, doors)
                self.assertTrue(all(door["id"] in expected_ids for door in doors), doors)
            out = cli.run("doodad", "check", cli.path, "--install", cli.install)
            self.assertRegex(out, rf"어긋난 두대드\s+0개\s*/\s*전체\s+{len(doors)}개")
            self.assertIn("CHK 바이트 일치 : 예", cli.run("roundtrip", cli.path))

            units = cli.units()
            starts = [unit for unit in units if unit["type"] == scmap.START_LOCATION]
            self.assertEqual(len(starts), 2)
            # 기본 본진, 앞마당과 바깥 멀티 두 곳의 자원까지 저장했는지 확인한다.
            self.assertEqual(sum(unit["type"] in scmap.MINERALS for unit in units), 60)
            self.assertEqual(sum(unit["type"] == scmap.VESPENE_GEYSER for unit in units), 8)
            grid = scmap.walk_grid(cli, 4, 0, 0, 128, 128)
            points = [scmap.nearest_walkable(grid, unit["x"] // 8, unit["y"] // 8,
                                            radius=8) for unit in starts]
            self.assertTrue(all(points), points)
            self.assertTrue(scmap.walk_reachable(grid, *points))

    def test_eight_player_expansion_search(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "eight.scx"
            proc = subprocess.run([
                sys.executable, str(SCRIPT), str(path), "--players", "8",
                "--size", "192x192", "--tileset", "jungle", "--seed", "2",
                "--main-entry", "ramp", "--doodads", "0", "--expansions", "1",
                "--main-minerals", "8", "--main-gas", "1",
                "--natural-minerals", "7", "--natural-gas", "1",
                "--expansion-minerals", "7", "--expansion-gas", "1",
                "--install", scmap.find_install(),
            ], capture_output=True, text=True, timeout=600)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            match = re.search(r"멀티 1 앵커 (\[.*\])", proc.stdout)
            self.assertIsNotNone(match, proc.stdout)
            points = ast.literal_eval(match.group(1))
            self.assertEqual(len(points), 8)
            images = scmap.symmetric_points(*points[0], "radial", 8, 192, 192)
            self.assertEqual(points, [(round(x), round(y)) for x, y in images])
            self.assertTrue(all(math.dist(a, b) >= 2 * scmap.TARGET_BASE_RADIUS
                                for i, a in enumerate(points) for b in points[:i]))
            cli = scmap.Cli(str(path))
            units = cli.units()
            self.assertEqual(sum(u["type"] in scmap.MINERALS for u in units), 176)
            self.assertEqual(sum(u["type"] == scmap.VESPENE_GEYSER for u in units), 24)
            ways = self.assert_ramps(cli, 8, 192, "radial")
            self.assertTrue({"up_left", "up_right"} <= ways)
            self.assertTrue({"left", "right"} <= ways)
            self.assertIn("CHK 바이트 일치 : 예", cli.run("roundtrip", cli.path))

    def test_bridge_optional_doodad_limit(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bridge.scx"
            proc = subprocess.run([
                sys.executable, str(SCRIPT), str(path), "--players", "4",
                "--size", "128x128", "--tileset", "jungle", "--seed", "17",
                "--main-entry", "bridge", "--doodads", "8",
                "--install", scmap.find_install(),
            ], capture_output=True, text=True, timeout=600)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            doors = scmap.Cli(str(path)).doodads()
            bridges = [d for d in doors if d["id"] in {268, 269, 270, 271}]
            self.assertEqual(len(bridges), 4, doors)
            self.assertEqual(len(doors) - len(bridges), 8, doors)

    def test_requested_ramps_survive(self):
        self.check_map("ramp")

    def test_requested_bridges_survive_with_naturals(self):
        self.check_map("bridge", {268, 269, 270, 271})
