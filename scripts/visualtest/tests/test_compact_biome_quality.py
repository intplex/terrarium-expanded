"""Optional biome and source-quality inspectors leave map pixels unchanged."""

import json
import unittest
from unittest.mock import patch

import visualtest.tests.test_biome_renderer as biome_fixtures
import visualtest.tests.test_quality as quality_fixtures
from visualtest.maps.biome_renderer import SurfaceBiomeRenderer
from visualtest.maps.quality import QualityRenderer


class CompactBiomeTests(unittest.TestCase):
    setUp = biome_fixtures.BiomeRendererTests.setUp
    tile = biome_fixtures.BiomeRendererTests.tile

    def test_detail_modes_control_sidecars_and_preserve_pixels(self):
        tile = self.tile(["minecraft:river", "minecraft:frozen_river"])
        images, counts = [], []
        for mode in ("none", "json", "html", "all"):
            with self.subTest(mode=mode):
                output = self.root / mode
                result = SurfaceBiomeRenderer().render(tile, output, map_details=mode)
                images.append(result.image.read_bytes())
                counts.append(result.coverage)
                data = json.loads((output / "biomes.json").read_text())
                self.assertEqual(mode, data["mapDetails"])
                for field in ("dictionary", "indexes", "validity"):
                    self.assertEqual(mode in ("json", "all"), field in data)
                self.assertEqual(
                    mode in ("html", "all"), (output / "biomes.html").exists()
                )
                self.assertEqual(mode in ("html", "all"), "report" in result.legend)
                self.assertEqual(4, sum(row["samples"] for row in data["swatches"]))
                if mode == "html":
                    page = (output / "biomes.html").read_text()
                    self.assertIn('"indexes":', page)
                    self.assertIn("Map summary and legend", page)
                if mode == "none":
                    self.assertLess((output / "biomes.json").stat().st_size, 3000)
        self.assertTrue(all(image == images[0] for image in images))
        self.assertTrue(all(count == counts[0] for count in counts))

    def test_compact_mode_never_calls_html_builder_and_metadata_stays_bounded(self):
        tile = self.tile(["minecraft:river", "minecraft:frozen_river"])
        tile.receipt["blockBounds"].update(maxXExclusive=7, maxZExclusive=5)
        renderer = SurfaceBiomeRenderer()
        with patch(
            "visualtest.maps.biome_renderer._html",
            side_effect=AssertionError("not requested"),
        ):
            small = renderer.render(tile, self.root / "small", map_details="none")
            large = renderer.render_tiles(
                [tile],
                self.root / "large",
                dict(minX=-5, minZ=-3, maxXExclusive=251, maxZExclusive=253),
                map_details="none",
            )
        self.assertEqual(4096, large.coverage["plannedSamples"])
        self.assertEqual(4, large.coverage["validSamples"])
        small_size = (small.image.parent / "biomes.json").stat().st_size
        large_size = (large.image.parent / "biomes.json").stat().st_size
        self.assertLess(abs(large_size - small_size), 200)

    def test_invalid_detail_mode_fails_before_creating_output(self):
        tile = self.tile(["minecraft:river", "minecraft:frozen_river"])
        target = self.root / "invalid"
        with self.assertRaisesRegex(ValueError, "map_details"):
            SurfaceBiomeRenderer().render(tile, target, map_details="verbose")
        self.assertFalse(target.exists())


class CompactQualityTests(unittest.TestCase):
    setUp = quality_fixtures.QualityTests.setUp
    tile = quality_fixtures.QualityTests.tile
    plane = quality_fixtures.QualityTests.plane
    water_tile = quality_fixtures.QualityTests.water_tile
    quality_tile = quality_fixtures.QualityTests.quality_tile
    observation = quality_fixtures.QualityTests.observation

    def observed(self):
        tile = self.water_tile([{}, {"waterDataComplete": 0}], spacing=4)
        return self.quality_tile(
            tile, [self.observation(tile, 0, automatic="applied", raw=0, effective=-5)]
        )

    def test_detail_modes_preserve_coverage_and_recovery_maps(self):
        tile = self.observed()
        images, overlays, coverages = [], [], []
        for mode in ("none", "json", "html", "all"):
            with self.subTest(mode=mode):
                output = self.root / mode
                result = QualityRenderer().render(tile, output, map_details=mode)
                images.append(result.image.read_bytes())
                overlays.append((output / "quality-recovery.png").read_bytes())
                coverages.append(result.coverage)
                data = json.loads((output / "quality.json").read_text())
                self.assertEqual(mode, data["mapDetails"])
                for field in (
                    "xCoordinates",
                    "zCoordinates",
                    "values",
                    "datasets",
                    "records",
                ):
                    self.assertEqual(mode in ("json", "all"), field in data)
                for name in ("quality.html", "quality-records.html"):
                    self.assertEqual(mode in ("html", "all"), (output / name).exists())
                self.assertEqual(mode in ("html", "all"), "report" in result.legend)
                self.assertEqual(1, data["coverage"]["recoveryClassifiedSamples"])
                if mode == "json":
                    self.assertIsNone(data["datasets"][0]["record"])
                    self.assertEqual([None, None], data["values"]["replayRecord"])
                if mode == "html":
                    page = (output / "quality.html").read_text()
                    self.assertIn('"supportReasons":', page)
                    self.assertIn("Map summary and legend", page)
                if mode == "none":
                    self.assertLess((output / "quality.json").stat().st_size, 6000)
        self.assertTrue(all(image == images[0] for image in images))
        self.assertTrue(all(overlay == overlays[0] for overlay in overlays))
        self.assertTrue(all(coverage == coverages[0] for coverage in coverages))

    def test_compact_quality_omits_dense_support_and_source_records(self):
        base = self.water_tile([{}, {"waterDataComplete": 0}])
        tile = self.quality_tile(
            base, [self.observation(base, 0, automatic="applied", raw=0, effective=-5)]
        )
        renderer = QualityRenderer()
        with (
            patch(
                "visualtest.maps.quality._html",
                side_effect=AssertionError("not requested"),
            ),
            patch(
                "visualtest.maps.quality._records_html",
                side_effect=AssertionError("not requested"),
            ),
        ):
            small = renderer.render(tile, self.root / "small", map_details="none")
            large = renderer.render_tiles(
                [tile],
                self.root / "large",
                dict(minX=-5, minZ=-3, maxXExclusive=59, maxZExclusive=61),
                map_details="none",
            )
        self.assertEqual(4096, large.coverage["plannedSamples"])
        self.assertEqual(1, large.coverage["replayObservationSamples"])
        self.assertEqual(4094, large.coverage["categorySampleCounts"]["pending"])
        small_size = (small.image.parent / "quality.json").stat().st_size
        large_size = (large.image.parent / "quality.json").stat().st_size
        self.assertLess(abs(large_size - small_size), 200)

    def test_bad_replay_coordinates_still_fail_in_compact_mode(self):
        tile = self.observed()
        tile.quality["provenance"]["observations"][0]["x"] += 1
        with self.assertRaisesRegex(ValueError, "coordinates"):
            QualityRenderer().render(tile, self.root / "bad", map_details="none")

    def test_invalid_detail_mode_fails_before_creating_output(self):
        target = self.root / "invalid"
        with self.assertRaisesRegex(ValueError, "map_details"):
            QualityRenderer().render(self.observed(), target, map_details="verbose")
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
