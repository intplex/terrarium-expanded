"""Optional water inspectors and observed-only uncertainty stay separate from maps."""

import json
import unittest
from unittest.mock import patch

import visualtest.tests.test_water_renderer as fixtures
from visualtest.maps.survey_png import _decode
from visualtest.maps.water_policy import TYPE_COLORS
from visualtest.maps.water_renderer import WaterRenderer


class CompactWaterTests(unittest.TestCase):
    setUp = fixtures.WaterRendererTests.setUp
    tile = fixtures.WaterRendererTests.tile
    plane = fixtures.WaterRendererTests.plane
    water_tile = fixtures.WaterRendererTests.water_tile

    def test_detail_modes_keep_identical_maps_and_only_requested_inspectors(self):
        tile = self.water_tile(
            [
                {},
                {"oceanMask": 1, "mappedWaterSurfaceY": 62},
                {"waterBodyKind": 1, "inlandWaterY": 75, "mappedWaterSurfaceY": 75},
            ]
        )
        dense = {"xCoordinates", "zCoordinates", "values", "validity"}
        for layer in ("water", "coastline", "water-height", "bathymetry"):
            base = None
            for mode in ("none", "json", "html", "all"):
                with self.subTest(layer=layer, mode=mode):
                    directory = self.root / f"{layer}-{mode}"
                    result = WaterRenderer(layer).render(
                        tile, directory, map_details=mode
                    )
                    png = result.image.read_bytes()
                    if base is None:
                        base = png
                    self.assertEqual(base, png)
                    sidecar = json.loads(result.image.with_suffix(".json").read_text())
                    self.assertEqual(mode in ("json", "all"), dense <= sidecar.keys())
                    if mode in ("none", "html"):
                        self.assertFalse(dense & sidecar.keys())
                        self.assertEqual("summary", sidecar["details"])
                    self.assertEqual(mode in ("html", "all"), "report" in result.legend)
                    page = result.image.with_suffix(".html")
                    self.assertEqual(mode in ("html", "all"), page.exists())
                    if page.exists():
                        self.assertIn('id="data"', page.read_text())
                        self.assertIn('"values":', page.read_text())

    def test_pending_cells_are_transparent_and_observed_degraded_models_stay_visible(
        self,
    ):
        tile = self.water_tile(
            [
                {
                    "oceanMask": 1,
                    "mappedWaterSurfaceY": 62,
                    "waterDataComplete": 0,
                    "sourceWaterDataAvailable": 0,
                    "sourceWaterPixelKnown": 0,
                }
            ]
        )
        result = WaterRenderer("water").render_tiles(
            [tile],
            self.root / "partial",
            fixtures.bounds(-5, -3, -2, -2),
            map_details="all",
        )
        _, _, pixels = _decode(result.image.read_bytes())
        self.assertEqual(bytes(TYPE_COLORS["ocean"]) + b"\xff" + bytes(8), pixels)
        _, _, overlay = _decode(
            result.image.with_name("water-uncertainty.png").read_bytes()
        )
        self.assertEqual(bytes.fromhex("d946b8a0") + bytes(8), overlay)
        self.assertEqual(1, result.coverage["observedSamples"])
        self.assertEqual(2, result.coverage["pendingSamples"])
        self.assertEqual(1, result.coverage["uncertainSamples"])
        self.assertEqual(0, result.coverage["validSamples"])
        self.assertEqual(0, result.coverage["waterTypeSampleCounts"]["ocean"])
        self.assertEqual(1, result.coverage["modelWaterTypeSampleCounts"]["ocean"])
        document = json.loads(result.image.with_suffix(".json").read_text())
        self.assertEqual(
            ["ocean", "unresolved", "unresolved"], document["values"]["modelWaterType"]
        )
        self.assertEqual(["unresolved"] * 3, document["values"]["waterType"])

    def test_observed_but_unavailable_sample_is_not_counted_as_a_pending_tile(self):
        tile = self.water_tile([{}])
        self.plane(tile, "columnValid", [0])
        result = WaterRenderer("water").render_tiles(
            [tile],
            self.root / "missing-observed",
            fixtures.bounds(-5, -3, -3, -2),
            map_details="none",
        )
        _, _, pixels = _decode(result.image.read_bytes())
        _, _, overlay = _decode(
            result.image.with_name("water-uncertainty.png").read_bytes()
        )
        self.assertEqual(bytes(8), pixels)
        self.assertEqual(bytes.fromhex("d946b8a0") + bytes(4), overlay)
        self.assertEqual(1, result.coverage["observedSamples"])
        self.assertEqual(1, result.coverage["pendingSamples"])

    def test_overlay_off_omits_file_and_links_without_changing_model_pixels_or_support(
        self,
    ):
        tile = self.water_tile(
            [
                {
                    "oceanMask": 1,
                    "mappedWaterSurfaceY": 62,
                    "sourceWaterPixelKnown": 0,
                }
            ]
        )
        renderer = WaterRenderer("water")
        visible = renderer.render(tile, self.root / "overlay", map_details="all")
        hidden = renderer.render(
            tile, self.root / "no-overlay", map_details="all", uncertainty_overlay=False
        )
        self.assertEqual(visible.image.read_bytes(), hidden.image.read_bytes())
        self.assertEqual(visible.coverage, hidden.coverage)
        self.assertFalse(hidden.image.with_name("water-uncertainty.png").exists())
        self.assertNotIn("uncertaintyOverlay", hidden.legend)
        page = hidden.image.with_suffix(".html").read_text()
        self.assertNotIn('src="water-uncertainty.png"', page)
        self.assertNotIn('id="show-uncertainty"', page)
        self.assertIn("The uncertainty image was not generated", page)
        self.assertIn("uncertaintyFlags", page)

    def test_compact_sidecar_size_does_not_expand_with_pending_grid(self):
        tile = self.water_tile([{}])
        renderer = WaterRenderer("water")
        with patch(
            "visualtest.maps.water_renderer.water_html",
            side_effect=AssertionError("HTML should not be constructed"),
        ):
            small = renderer.render(
                tile, self.root / "small", map_details="none", uncertainty_overlay=False
            )
            large = renderer.render_tiles(
                [tile],
                self.root / "large",
                fixtures.bounds(-5, -3, 59, 61),
                map_details="none",
                uncertainty_overlay=False,
            )
        small_size, large_size = (
            result.image.with_suffix(".json").stat().st_size
            for result in (small, large)
        )
        self.assertLess(large_size, 20_000)
        self.assertLess(large_size, small_size + 500)
        document = json.loads(large.image.with_suffix(".json").read_text())
        self.assertEqual(4095, document["coverage"]["pendingSamples"])
        self.assertEqual(64, document["grid"]["width"])
        self.assertEqual(-5, document["grid"]["anchorX"])

    def test_invalid_options_fail_before_output_creation(self):
        tile = self.water_tile([{}])
        output = self.root / "invalid"
        for options in ({"map_details": "dense"}, {"uncertainty_overlay": "off"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                WaterRenderer("water").render(tile, output, **options)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
