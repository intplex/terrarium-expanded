"""Continuous map levels preserve native geometry and exact original color sums."""

import unittest

from visualtest.maps.continuous_raster import continuous_levels
from visualtest.maps.raster_pyramid import raster_levels


class ContinuousRasterTests(unittest.TestCase):
    def test_minority_lake_contributes_its_area_without_replacing_land(self):
        pixels = bytes((0, 0, 200, 255, 0, 100, 0, 255, 0, 100, 0, 255, 0, 100, 0, 255))
        levels = list(continuous_levels(pixels, 2, 2))
        self.assertEqual(pixels, levels[0].pixels)
        self.assertEqual(bytes((0, 75, 50, 255)), levels[-1].pixels)

    def test_clipped_footprints_preserve_original_weight_at_every_level(self):
        pixels = bytes((0, 0, 200, 255, 0, 100, 0, 255, 0, 100, 0, 255, 0, 100, 0, 255))
        level = list(
            continuous_levels(pixels, 2, 2, column_widths=[4, 1], row_heights=[4, 1])
        )[-1]
        self.assertEqual(bytes((0, 36, 128, 255)), level.pixels)

    def test_transparent_unknown_values_do_not_tint_observed_colors(self):
        pixels = bytes(
            (10, 90, 20, 255, 255, 0, 255, 0, 255, 0, 255, 0, 255, 0, 255, 0)
        )
        complete = list(continuous_levels(pixels, 2, 2))[-1]
        estimated = list(continuous_levels(pixels, 2, 2, sampled=True))[-1]
        self.assertEqual(bytes((10, 90, 20, 64)), complete.pixels)
        self.assertEqual(bytes((10, 90, 20, 255)), estimated.pixels)

    def test_odd_dimensions_keep_the_original_area_sums(self):
        pixels = b"".join(bytes((value, 0, 0, 255)) for value in range(15))
        levels = list(continuous_levels(pixels, 3, 5))
        self.assertEqual(
            [(3, 5), (2, 3), (1, 2), (1, 1)],
            [(level.width, level.height) for level in levels],
        )
        self.assertEqual(bytes((7, 0, 0, 255)), levels[-1].pixels)

    def test_sampled_water_votes_use_observations_without_filling_native_gaps(self):
        pixels = bytes((0, 0, 200, 255)) + bytes(12)
        full = list(
            raster_levels(
                pixels, 2, 2, max_edge=1, semantic_mask=bytes((1, 255, 255, 255))
            )
        )
        sampled = list(
            raster_levels(
                pixels,
                2,
                2,
                max_edge=1,
                semantic_mask=bytes((1, 255, 255, 255)),
                sampled=True,
            )
        )
        self.assertEqual(bytes(4), full[-1].pixels)
        self.assertEqual(bytes((0, 0, 200, 255)), sampled[-1].pixels)
        self.assertEqual(pixels, sampled[0].pixels)


if __name__ == "__main__":
    unittest.main()
