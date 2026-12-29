"""Layer sets share inputs without retaining stale rasters between render operations."""

import unittest
from unittest.mock import patch

import visualtest.maps.relief as relief
import visualtest.tests.test_relief as fixtures
from visualtest.maps.preview_layers import render_layers
from visualtest.maps.render_cache import shared_inputs


class RenderReuseTests(unittest.TestCase):
    setUp = fixtures.ReliefTests.setUp
    tile = fixtures.ReliefTests.tile

    def test_selected_layers_decode_one_raster_and_each_render_reads_fresh_inputs(self):
        tile = self.tile(fixtures.bounds(-3, -2, 3, 2), surface=lambda x, z: x + z)
        names = ("topography", "height", "water", "quality")
        with patch.object(relief, "_plane", wraps=relief._plane) as decode:
            first = render_layers(tile, self.root / "first", names, map_details="none")
            self.assertEqual(len(relief.FIELD_ATTRIBUTES), decode.call_count)
            second = render_layers(
                tile, self.root / "second", names, map_details="none"
            )
            self.assertEqual(2 * len(relief.FIELD_ATTRIBUTES), decode.call_count)
        for name in names:
            self.assertEqual(
                first[name].image.read_bytes(), second[name].image.read_bytes()
            )

    def test_failed_render_scope_releases_cached_raster(self):
        tile = self.tile(fixtures.bounds(-3, -2, 3, 2), surface=lambda x, z: x + z)
        with self.assertRaisesRegex(RuntimeError, "render failed"):
            with shared_inputs():
                first = relief.ReliefRaster.from_tiles([tile])
                self.assertIs(first, relief.ReliefRaster.from_tiles([tile]))
                raise RuntimeError("render failed")
        second = relief.ReliefRaster.from_tiles([tile])
        self.assertIsNot(first, second)
        self.assertEqual(first, second)
