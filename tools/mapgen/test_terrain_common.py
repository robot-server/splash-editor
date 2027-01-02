"""공용 지형 함수에서 좌표와 배치 경계를 확인한다."""
import tempfile
import unittest
from pathlib import Path

from terrain_common import (
    Yard, doodad_center_pixels, doodad_fits, doodad_footprint, expand_cells,
    isom_strokes, ordered_isom_strokes, paired_floor_tile, paint_wall,
    passage_routes, paste_objects, ramp_footprint, reach_map, rect_cells,
    shape_depth, wall_variants,
)


class TerrainCommonTests(unittest.TestCase):
    def test_walkability_depends_on_body_size(self):
        grid = [[x < 8 or x >= 16 or 8 <= y < 11 for x in range(24)] for y in range(20)]
        self.assertIn((20, 10), reach_map(grid, (0, 2), body=3))
        self.assertNotIn((20, 10), reach_map(grid, (0, 2), body=4))
        self.assertNotIn((20, 10), reach_map(grid, (0, 2), [(80, 64, 88, 88)], body=3))

    def test_yard_keeps_building_footprint_and_gap(self):
        grid = [[0] * 10 for _ in range(10)]
        yard = Yard(grid, {"Factory": {"place_w": 3, "place_h": 2}})
        self.assertEqual(yard.near("Factory", [(0, 0), (3, 3)]), (112, 96))
        self.assertEqual(yard.blocks, [(68, 68, 156, 124)])
        self.assertFalse(yard.fits("Factory", 6, 3))
        self.assertTrue(yard.fits("Factory", 6, 3, gap=0))

    def test_passages_must_work_with_other_entrances_closed(self):
        room = rect_cells(0, 0, 7, 7) - {(3, y) for y in (0, 2, 3, 4, 6)}
        closed, routes = passage_routes(room, (1, 3), [{(3, 1)}, {(3, 5)}, set()], {(5, 3)})
        self.assertEqual(closed, rect_cells(0, 0, 3, 7))
        self.assertEqual(routes, (True, True, False))
        closed, routes = passage_routes(room, (1, 3), [{(3, 1)}, {(3, 1)}], {(5, 3)})
        self.assertIn((5, 3), closed)
        self.assertEqual(routes, (True, True))
        room.remove((3, 5))
        _, routes = passage_routes(room, (1, 3), [{(3, 1)}, {(3, 1)}], {(5, 3)})
        self.assertEqual(routes, (False, False))

    def test_doodad_keeps_terrain_bounds_and_reservations(self):
        item = {"w": 2, "h": 3}
        cells = doodad_footprint(3, 5, item)
        self.assertEqual(doodad_center_pixels(3, 5, item), (128, 208))
        self.assertEqual(cells, rect_cells(3, 5, 2, 3))
        self.assertEqual(expand_cells(cells, 1), ramp_footprint(dict(x=3, y=5, **item), 1))

        def terrain_at(x, y):
            return "Dirt" if (x, y) != (4, 7) else "Mud"

        self.assertFalse(doodad_fits(cells, 8, 8, terrain_at, "Dirt"))
        dirt = lambda x, y: "Dirt"
        self.assertTrue(doodad_fits(cells, 8, 8, dirt, "Dirt"))
        self.assertFalse(doodad_fits(cells, 8, 8, dirt, "Dirt", {(4, 7)}))
        self.assertFalse(doodad_fits(cells, 8, 7, dirt, "Dirt"))

    def test_tile_pairs_and_wall_feet_use_same_variant(self):
        left = paired_floor_tile("Dirt", (3, 4), [0, 1, 9], 7, 2, 5, 6, .95)
        right = paired_floor_tile("Dirt", (3, 4), [0, 1, 9], 7, 3, 5, 6, .95)
        self.assertEqual((left >> 4, right >> 4), (3, 4))
        self.assertEqual(left & 15, right & 15)
        groups = (10, 11, 12, 13)
        tiles = {g << 4 | v: (0, 0, 0, 0, v == 1) for g in groups for v in (0, 1, 2)}
        del tiles[13 << 4 | 2]
        variants = wall_variants(tiles, groups)
        self.assertEqual(variants, [0])
        grid = [[0, 0] for _ in range(3)]
        paint_wall(grid, rect_cells(0, 0, 2, 2), groups, variants, 7)
        self.assertEqual(grid, [[160, 176], [192, 208], [0, 0]])

    def test_isom_centers_and_shape_cutout(self):
        cells = [(4, 2), (3, 1), (2, 3), (2, 0), (0, 0)]
        self.assertEqual(isom_strokes(cells, 8), [(4, 2, 8, 1), (2, 3, 8, 1), (0, 0, 8, 1)])
        self.assertEqual(ordered_isom_strokes(cells, 8), [(0, 0, 8, 1), (4, 2, 8, 1), (2, 3, 8, 1)])
        shape = [["b", 0, 0, 8, 8], ["-", ["o", 4, 4, 2, 2]]]
        self.assertGreater(shape_depth(shape, 1, 1), 0)
        self.assertLess(shape_depth(shape, 4, 4), 0)

    def test_paste_uses_own_temporary_file(self):
        class Cli:
            install = "/StarCraft"

            def info(self):
                return {"width": 8, "height": 12}

            def edit(self, *args):
                self.pasted = Path(args[5])
                self.contents = self.pasted.read_text()

        with tempfile.TemporaryDirectory() as tmp:
            cli = Cli()
            cli.path = str(Path(tmp) / "map.scx")
            neighbor = Path(cli.path + ".objects")
            neighbor.write_text("original")
            paste_objects(cli, ["doodad 40 40 1 0 1"])
            self.assertEqual(cli.contents, "splash-objects 1\n8 12\ndoodad 40 40 1 0 1\n")
            self.assertEqual(neighbor.read_text(), "original")
            self.assertFalse(cli.pasted.exists())


if __name__ == "__main__":
    unittest.main()
