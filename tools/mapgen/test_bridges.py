"""python3 -m unittest test_bridges (tools/mapgen에서 실행)."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bridges
import scmap


def ready():
    try:
        scmap.find_cli()
        return os.path.isdir(scmap.find_install())
    except scmap.CliError:
        return False


class Geometry(unittest.TestCase):
    def test_same_shore_with_reversed_direction(self):
        for dx, dy in ((1, 1), (-1, 1)):
            for wide in (False, True):
                with self.subTest(dx=dx, dy=dy, wide=wide):
                    plan = bridges.plan_bridge(20, 20, dx, dy, wide=wide)
                    back = bridges.plan_bridge(20, 20, -dx, -dy, wide=wide)
                    self.assertEqual(plan.center, back.center)
                    self.assertEqual(plan.doodad_id, back.doodad_id)
                    self.assertEqual(plan.ends, back.ends[::-1])
                    self.assertEqual(plan.strokes(64, 96, 5, 2), back.strokes(64, 96, 5, 2))

    def test_strokes_stay_on_isom_grid(self):
        for wide in (False, True):
            for dx, dy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                for x, y in ((20, 20), (19, 20), (20, 19), (19, 19)):
                    with self.subTest(dx=dx, dy=dy, x=x, y=y, wide=wide):
                        plan = bridges.plan_bridge(x, y, dx, dy, wide=wide)
                        cx, cy = plan.center
                        self.assertLessEqual(abs(cx - x) + abs(cy - y), 1)
                        self.assertEqual(plan.origin[0] % 2, 0)
                        water = plan.water_strokes(64, 96, 5)
                        banks = plan.bank_strokes(64, 96, 2)
                        for tx, ty, _, brush in water + banks:
                            self.assertTrue(0 <= tx < 64 and 0 <= ty < 96)
                            self.assertEqual(tx % 2, 0)
                            self.assertEqual((tx // 2 + ty) % 2, 0)
                            self.assertEqual(brush, 1)
                        self.assertTrue({p[:2] for p in water}.isdisjoint(p[:2] for p in banks))
                        self.assertTrue(set(plan.ends) <= plan.protected)

    def test_plan_requires_a_diagonal_direction(self):
        with self.assertRaises(ValueError):
            bridges.plan_bridge(20, 20, 0, 1)


@unittest.skipUnless(ready(), "splash-cli와 SC_INSTALL이 필요합니다")
class Placement(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def blank(self, terrain="Dirt"):
        path = str(self.directory / "bridge.scx")
        return scmap.new_map(path, 64, 64, bridges.JUNGLE, terrain)

    def river(self, plan, terrain="Dirt"):
        cli = self.blank(terrain)
        types = cli.terrain_types()
        cli.isom_batch(plan.strokes(64, 64, types["Water"], types["Dirt"]))
        return cli

    def linked(self, cli, plan):
        grid = scmap.walk_grid(cli, bridges.JUNGLE, 0, 0, 64, 64)
        ends = [scmap.nearest_walkable(grid, x * 4 + 2, y * 4 + 2, radius=6) for x, y in plan.ends]
        self.assertTrue(all(ends))
        return scmap.walk_reachable(grid, *ends)

    def test_each_bridge_separates_then_connects_banks_after_reopen(self):
        corners = [(18, 18, 1, 1), (45, 18, -1, 1), (45, 45, -1, -1), (18, 45, 1, -1)]
        for wide in (False, True):
            for x, y, dx, dy in corners:
                with self.subTest(dx=dx, dy=dy, wide=wide):
                    plan = bridges.plan_bridge(x, y, dx, dy, wide=wide)
                    cli = self.river(plan)
                    before = cli.tiles()
                    self.assertTrue(cli.doodad_fits(plan.doodad_id, *plan.center))
                    self.assertFalse(self.linked(cli, plan))
                    self.assertTrue(bridges.place_bridge(cli, plan))

                    reopened = scmap.Cli(cli.path, cli.install)
                    self.assertEqual(reopened.doodads(), [dict(index=0, id=plan.doodad_id,
                                                              x=plan.center[0], y=plan.center[1])])
                    reopened.run("doodad", "check", reopened.path, "--install", reopened.install)
                    self.assertTrue(self.linked(reopened, plan))
                    self.assertTrue(reopened.roundtrip())
                    reopened.edit("doodad", "remove", reopened.path, "0", "--install", reopened.install)
                    self.assertEqual(reopened.tiles(), before)

    def test_rejected_post_placement_check_preserves_map_bytes(self):
        plan = bridges.plan_bridge(22, 22, 1, 1)
        cli = self.river(plan, "Jungle")
        self.assertTrue(cli.doodad_fits(plan.doodad_id, *plan.center))
        before = Path(cli.path).read_bytes()
        with patch.object(scmap, "walk_reachable", return_value=False), \
                patch.object(scmap, "place_doodad", wraps=scmap.place_doodad) as place:
            self.assertFalse(bridges.place_bridge(cli, plan))
            place.assert_called_once()
        self.assertEqual(Path(cli.path).read_bytes(), before)
        self.assertEqual(cli.doodads(), [])

    def test_flat_ground_and_off_map_bridge_are_refused(self):
        cli = self.blank()
        before = Path(cli.path).read_bytes()
        self.assertFalse(bridges.place_bridge(cli, bridges.plan_bridge(20, 20, 1, 1)))
        self.assertFalse(bridges.place_bridge(cli, bridges.plan_bridge(0, 0, 1, 1)))
        self.assertEqual(Path(cli.path).read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
