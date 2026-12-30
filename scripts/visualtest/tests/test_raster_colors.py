"""Array color rendering preserves the scalar palettes and missing-data rules."""

import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import visualtest.tests.test_relief as relief_fixtures
from visualtest.maps.preview_layers import render_layers
from visualtest.maps.raster_colors import color_ramp, grayscale, rgba_bytes
from visualtest.maps.relief import (
    WATER_STOPS,
    elevation_color,
    elevation_stops,
    height_color,
    shade_color,
    water_color,
)
from visualtest.maps.relief_renderer import ReliefRenderer
from visualtest.maps.render_cache import shared_inputs
from visualtest.maps.tiled.render import render_native
from visualtest.maps.water_analysis import water_pixels
from visualtest.maps.water_policy import COAST_STOPS, TYPE_COLORS
from visualtest.runtime.timing import Timings


class RasterColorTests(unittest.TestCase):
    def test_layer_scoped_water_preparation_is_reused_and_released_before_changed_input(
        self,
    ):
        from visualtest.maps import relief_renderer

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture = SimpleNamespace(root=root, tile_count=0)
            tile = relief_fixtures.ReliefTests.tile(
                fixture, relief_fixtures.bounds(-2, -2, 3, 3), surface=lambda x, z: 40
            )
            size = 25
            for name, values in (
                ("oceanMask", [1] * size),
                ("mappedWaterSurfaceY", [62] * size),
                ("mappedWaterSurfaceYValid", [1] * size),
            ):
                relief_fixtures.ReliefTests.replace_plane(fixture, tile, name, values)
            coverages = []
            for run in range(2):
                with (
                    shared_inputs(),
                    patch.object(
                        relief_renderer,
                        "mapped_water_surface",
                        wraps=relief_renderer.mapped_water_surface,
                    ) as decide,
                ):
                    timing = Timings()
                    results = render_layers(
                        tile,
                        root / f"run-{run}",
                        ("topography", "height", "hillshade", "slope"),
                        map_details="none",
                        timing=timing,
                    )
                    self.assertEqual(size, decide.call_count)
                    coverages.append(
                        [
                            result.coverage["mappedWaterSamples"]
                            for result in results.values()
                        ]
                    )
                    for name in results:
                        self.assertEqual(1, timing.phases["map." + name]["count"])
                relief_fixtures.ReliefTests.replace_plane(
                    fixture, tile, "mappedWaterSurfaceY", [63] * size
                )
            self.assertEqual([[size] * 4, [0] * 4], coverages)

    def test_native_and_standalone_height_match_the_recorded_mountain_capped_scale(
        self,
    ):
        settings = {"min_y": -64, "height": 384, "max_mountain_y": 255, "sea_level": 63}
        ground = np.asarray([[-64, 0, 62, 81, 255, 319]], dtype=np.float64)
        tile = SimpleNamespace(effective_settings=lambda: settings, planes={})
        source = SimpleNamespace(plan={"renderOptions": {"uncertaintyOverlay": False}})
        owner = SimpleNamespace(tile=tile)
        rendered, legends, _, _ = render_native(
            source, owner, {}, SimpleNamespace(ground=ground), ["height"]
        )
        stops = elevation_stops(-64, 256, 63)
        scalar_pixels, _, _ = ReliefRenderer("height")._pixels(
            SimpleNamespace(heights=ground.ravel().tolist()),
            None,
            [None] * ground.size,
            None,
            -64,
            256,
            stops,
        )
        self.assertEqual(255, legends["height"]["heightScale"]["maxY"])
        self.assertEqual(scalar_pixels, rendered["height"].tobytes())
        self.assertEqual([255, 255, 255, 255], rendered["height"][0, -2].tolist())

    def test_piecewise_arrays_match_scalar_at_stops_half_steps_and_rounding_ties(self):
        values = [value / 2 for value in range(-1024, 4097)]
        for stop in WATER_STOPS:
            depth = float(stop["depth"])
            values.extend(
                (
                    math.nextafter(depth, -math.inf),
                    depth,
                    math.nextafter(depth, math.inf),
                )
            )
        self.assertEqual(
            [water_color(value) for value in values],
            [tuple(row) for row in color_ramp(values, WATER_STOPS, "depth")],
        )
        for minimum, maximum, sea in (
            (-64, 320, 63),
            (-64, 256, 81),
            (0, 1, 63),
            (-4, 2, -10),
        ):
            with self.subTest(buildRange=(minimum, maximum), sea=sea):
                stops = elevation_stops(minimum, maximum, sea)
                self.assertEqual(
                    [elevation_color(value, stops) for value in values],
                    [tuple(row) for row in color_ramp(values, stops, "y")],
                )

    def test_grayscale_matches_scalar_clamping_and_single_block_build_ranges(self):
        values = list(range(-512, 1025))
        for minimum, maximum in ((-64, 320), (-64, 256), (0, 1), (-10, -8)):
            with self.subTest(buildRange=(minimum, maximum)):
                self.assertEqual(
                    [height_color(value, minimum, maximum) for value in values],
                    [tuple(row) for row in grayscale(values, minimum, maximum)],
                )
        rgba = rgba_bytes(grayscale([None, -64], -64, 320), np.array([False, True]))
        self.assertEqual(b"\0\0\0\0\0\0\0\xff", rgba)

    def test_relief_pixels_match_scalar_colors_masks_and_shaded_counts(self):
        ground = [None, -1000, -64, 0, 62, 63, 80, 190, 255, 319, 1000]
        slopes = [None, 0, 1, 30, 45, 60, 75, 89, 90, 0.5, None]
        shades = [None, 0, 1, 0.1, 0.5, 0.9, 1, None, 0.75, 0.5, 0.01]
        depths = [2, None, 0, 0.5, 4, 16, None, 256, None, None, None]
        raster = SimpleNamespace(heights=ground)
        stops = elevation_stops(-64, 256, 63)
        for name in ("topography", "height", "hillshade", "slope"):
            with self.subTest(layer=name):
                colors, shaded = [], 0
                for index, value in enumerate(ground):
                    color = None
                    if name == "height" and value is not None:
                        color = height_color(value, -64, 256)
                    elif name == "slope" and slopes[index] is not None:
                        gray = int(255 * slopes[index] / 90 + 0.5)
                        color = (gray, gray, gray)
                    elif name == "hillshade" and shades[index] is not None:
                        gray = 32 + int(223 * shades[index] + 0.5)
                        color = (gray, gray, gray)
                    elif name == "topography" and value is not None:
                        color = (
                            water_color(depths[index])
                            if depths[index] is not None
                            else elevation_color(value, stops)
                        )
                        if depths[index] is None and shades[index] is not None:
                            color = shade_color(color, shades[index])
                            shaded += 1
                    colors.append(color)
                expected = b"".join(
                    bytes(color) + b"\xff" if color is not None else bytes(4)
                    for color in colors
                )
                actual = ReliefRenderer(name)._pixels(
                    raster, slopes, shades, depths, -64, 256, stops
                )
                self.assertEqual(
                    (expected, sum(color is not None for color in colors), shaded),
                    actual,
                )

    def test_water_pixels_keep_model_opacity_separate_from_supported_counts(self):
        raster = SimpleNamespace(ocean_mask=[None, 0, 1, 0, 1, None])
        model = ["unresolved", "dry", "ocean", "LAKE", "RIVER", "ocean"]
        supported = ["unresolved", "dry", "unresolved", "LAKE", "RIVER", "unresolved"]
        heads, depths = [None, -100, 62, 120, 500, None], [None, 0, 1, 4, 256, 3000]
        for layer in ("water", "coastline", "water-height", "bathymetry", "unknown"):
            with self.subTest(layer=layer):
                colors, count = [], 0
                for index, mask in enumerate(raster.ocean_mask):
                    color = None
                    if layer == "coastline" and mask is not None:
                        color = bytes.fromhex(COAST_STOPS[mask]["color"][1:])
                        count += 1
                    elif layer == "water":
                        color = (
                            TYPE_COLORS[model[index]]
                            if model[index] != "unresolved"
                            else None
                        )
                        count += supported[index] != "unresolved"
                    elif layer == "water-height" and heads[index] is not None:
                        color = height_color(heads[index], -64, 320)
                        count += 1
                    elif layer == "bathymetry" and depths[index] is not None:
                        color = water_color(depths[index])
                        count += 1
                    colors.append(color)
                expected = b"".join(
                    bytes(color) + b"\xff" if color is not None else bytes(4)
                    for color in colors
                )
                self.assertEqual(
                    (expected, count),
                    water_pixels(
                        layer, raster, model, supported, heads, depths, -64, 320
                    ),
                )
