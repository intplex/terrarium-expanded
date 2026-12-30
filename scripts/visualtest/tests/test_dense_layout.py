"""Native block ownership is independent of static map resolution."""

import unittest

from visualtest.previews.bundle.grid import grid_sample_limit
from visualtest.previews.bundle.ownership import validate_windows
from visualtest.previews.regional.layout import dense_grid, dense_tiles, overview_grid


class DenseLayoutTests(unittest.TestCase):
    def test_continent_has_native_blocks_and_bounded_overview(self):
        bounds = dict(minX=-32768, minZ=-30757, maxXExclusive=-1820, maxZExclusive=-911)
        aligned = dict(
            minX=-32768, minZ=-30768, maxXExclusive=-1808, maxZExclusive=-896
        )
        grid = dense_grid(bounds)
        tiles = dense_tiles(bounds, aligned, 512)
        overview = overview_grid(bounds, 32)
        self.assertEqual(923_674_008, grid["width"] * grid["height"])
        self.assertEqual(923_674_008, sum(tile["retainedSamples"] for tile in tiles))
        self.assertEqual(3_612_645, sum(tile["touchedSnapshots"] for tile in tiles))
        self.assertEqual(3599, len(tiles))
        self.assertEqual(
            (968, 933, 32),
            tuple(overview[key] for key in ("width", "height", "blocksPerPixel")),
        )
        validate_windows(grid, tiles)

    def test_negative_clipped_edges_have_one_owner_per_block(self):
        bounds = dict(minX=-19, minZ=-17, maxXExclusive=18, maxZExclusive=20)
        aligned = dict(minX=-32, minZ=-32, maxXExclusive=32, maxZExclusive=32)
        tiles = dense_tiles(bounds, aligned, 16)
        grid = dense_grid(bounds)
        counts = {}
        for tile in tiles:
            area = tile["bounds"]
            for z in range(area["minZ"], area["maxZExclusive"]):
                for x in range(area["minX"], area["maxXExclusive"]):
                    counts[x, z] = counts.get((x, z), 0) + 1
        self.assertEqual(37 * 37, len(counts))
        self.assertTrue(all(count == 1 for count in counts.values()))
        validate_windows(grid, tiles)

    def test_static_spacing_never_reduces_generation(self):
        bounds = dict(minX=0, minZ=0, maxXExclusive=512, maxZExclusive=512)
        grid = dense_grid(bounds)
        self.assertEqual(512 * 512, grid["width"] * grid["height"])
        self.assertEqual(64, overview_grid(bounds, 8)["width"])
        self.assertEqual(8, overview_grid(bounds, 64)["width"])

    def test_only_tagged_block_grids_get_the_larger_storage_budget(self):
        grid = dense_grid(dict(minX=0, minZ=0, maxXExclusive=8192, maxZExclusive=8192))
        self.assertGreater(grid_sample_limit(grid), 8192**2)
        legacy = dict(grid)
        legacy.pop("storagePolicy")
        self.assertLess(grid_sample_limit(legacy), 8192**2)
        with self.assertRaisesRegex(ValueError, "one native column"):
            grid_sample_limit(dict(grid, blocksPerPixel=2))

    def test_ownership_rejects_overlap_and_holes_without_bitmap(self):
        grid = dict(width=1_000_000, height=512)
        left = dict(
            sampleWindow=dict(
                minColumn=0, maxColumnExclusive=500_000, minRow=0, maxRowExclusive=512
            )
        )
        right = dict(
            sampleWindow=dict(
                minColumn=500_000,
                maxColumnExclusive=1_000_000,
                minRow=0,
                maxRowExclusive=512,
            )
        )
        validate_windows(grid, [left, right])
        with self.assertRaisesRegex(ValueError, "multiple owners"):
            validate_windows(grid, [left, left, right])
        with self.assertRaisesRegex(ValueError, "without owners"):
            validate_windows(grid, [left])


if __name__ == "__main__":
    unittest.main()
