"""Relief exports keep sample inspectors optional without changing map pixels."""

import json
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "lib"))
import relief_renderer
import test_relief as fixtures


class ReliefDetailsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.fixture = SimpleNamespace(root=self.root, tile_count=0)

    def tile(self, rectangle=None, spacing=1, holes=()):
        return fixtures.ReliefTests.tile(
            self.fixture,
            rectangle or fixtures.bounds(-5, -7, 12, 10),
            spacing,
            lambda x, z: 2 * x - z + 40,
            holes,
        )

    def test_all_modes_keep_identical_images_and_coverage_for_every_relief_layer(self):
        tile = self.tile(holes={(0, 0)})
        count = tile.receipt["grid"]["width"] * tile.receipt["grid"]["height"]
        fixtures.ReliefTests.replace_plane(self.fixture, tile, "oceanMask", [1] * count)
        fixtures.ReliefTests.replace_plane(
            self.fixture, tile, "mappedWaterSurfaceY", [62] * count
        )
        fixtures.ReliefTests.replace_plane(
            self.fixture, tile, "mappedWaterSurfaceYValid", [1] * count
        )
        for name in relief_renderer.NAMES:
            images, coverages = [], []
            for mode in ("none", "json", "html", "all"):
                with self.subTest(layer=name, mode=mode):
                    output = self.root / f"{name}-{mode}"
                    rendered = relief_renderer.ReliefRenderer(name).render(
                        tile, output, map_details=mode
                    )
                    images.append(rendered.image.read_bytes())
                    coverages.append(rendered.coverage)
                    sidecar = json.loads((output / f"{name}.json").read_text())
                    full_json = mode in ("json", "all")
                    html = mode in ("html", "all")
                    self.assertEqual(full_json, sidecar["containsSampleValues"])
                    for field in ("values", "xCoordinates", "zCoordinates"):
                        self.assertEqual(full_json, field in sidecar)
                    self.assertEqual(html, (output / f"{name}.html").exists())
                    self.assertEqual(html, "report" in rendered.legend)
                    self.assertEqual(f"{name}.json", rendered.legend["data"])
                    self.assertEqual(rendered.coverage, sidecar["coverage"])
            self.assertTrue(all(image == images[0] for image in images))
            self.assertTrue(all(value == coverages[0] for value in coverages))

    def test_compact_partial_overview_does_not_build_html_or_serialize_missing_samples(
        self,
    ):
        tile = self.tile(fixtures.bounds(-5, -7, -1, -3))
        output = self.root / "partial"
        with patch.object(
            relief_renderer,
            "relief_html",
            side_effect=AssertionError("No inspector requested"),
        ):
            result = relief_renderer.ReliefRenderer("topography").render_tiles(
                [tile], output, fixtures.bounds(-5, -7, 123, 121), map_details="none"
            )
        sidecar_path = output / "topography.json"
        sidecar = json.loads(sidecar_path.read_text())
        self.assertLess(sidecar_path.stat().st_size, 12_000)
        self.assertFalse((output / "topography.html").exists())
        self.assertEqual(16_384, result.coverage["plannedSamples"])
        self.assertEqual(16, result.coverage["groundValidSamples"])
        self.assertEqual(
            (128, 128), (sidecar["grid"]["width"], sidecar["grid"]["height"])
        )
        self.assertFalse(
            {"values", "validity", "xCoordinates", "zCoordinates"} & sidecar.keys()
        )

    def test_compact_grid_recovers_negative_unaligned_clipped_sample_coordinates(self):
        tile = self.tile(spacing=4)
        output = self.root / "coordinates"
        relief_renderer.ReliefRenderer("height").render(
            tile, output, map_details="none"
        )
        document = json.loads((output / "height.json").read_text())
        grid, bounds = document["grid"], document["blockBounds"]
        spacing = grid["blocksPerPixel"]
        coordinates = [
            (
                min(
                    bounds["maxXExclusive"] - 1,
                    grid["anchorX"] + u * spacing + spacing // 2,
                ),
                min(
                    bounds["maxZExclusive"] - 1,
                    grid["anchorZ"] + v * spacing + spacing // 2,
                ),
            )
            for v in range(grid["height"])
            for u in range(grid["width"])
        ]
        self.assertEqual(list(tile.sample_coordinates()), coordinates)

    def test_html_mode_embeds_values_but_links_to_a_compact_json_summary(self):
        tile = self.tile(spacing=4)
        output = self.root / "html"
        relief_renderer.ReliefRenderer("topography").render(
            tile, output, map_details="html"
        )
        page = (output / "topography.html").read_text()
        match = re.search(
            r'<script type="application/json" id="data">(.*?)</script>', page, re.S
        )
        self.assertIsNotNone(match)
        inline = json.loads(match.group(1))
        summary = json.loads((output / "topography.json").read_text())
        self.assertTrue(inline["containsSampleValues"])
        self.assertFalse(summary["containsSampleValues"])
        self.assertIn("values", inline)
        self.assertNotIn("values", summary)
        self.assertIn("Map summary and legend", page)
        self.assertNotIn("Numeric values and legend", page)

    def test_invalid_details_fail_before_sampling_or_creating_output(self):
        output = self.root / "invalid"
        with self.assertRaisesRegex(ValueError, "map_details"):
            relief_renderer.ReliefRenderer("height").render(
                self.tile(), output, map_details="unsupported"
            )
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
