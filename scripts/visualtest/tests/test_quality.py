"""Coverage, recovery and exact-record links from frozen offline source evidence."""

import copy
import json
import unittest
from types import SimpleNamespace

import visualtest.tests.test_relief as test_relief
import visualtest.tests.test_water_renderer as test_water_renderer
from visualtest.maps.quality import QualityRenderer
from visualtest.maps.quality_policy import COVERAGE_STOPS, recovery_category
from visualtest.maps.survey_png import _decode

bounds = test_relief.bounds


class QualityTests(unittest.TestCase):
    setUp = test_relief.ReliefTests.setUp
    tile = test_relief.ReliefTests.tile
    plane = test_water_renderer.WaterRendererTests.plane
    water_tile = test_water_renderer.WaterRendererTests.water_tile

    def render(self, tile, name="quality"):
        directory = self.root / name
        result = QualityRenderer().render(tile, directory)
        document = json.loads((directory / "quality.json").read_text())
        return result, document, _decode(result.image.read_bytes())[2]

    def quality_tile(self, tile, observations=(), **extra):
        inventory = {
            "schemaVersion": 1,
            "kind": "preview-source-inventory",
            "id": "fixture",
            "inventory": {
                "scope": "conservative-batch",
                "records": [
                    {
                        "dataset": "terrain",
                        "provider": "https://example.test/terrain",
                        "zoom": 10,
                        "resource": "1024/511/512.png",
                        "outcomes": ["decoded"],
                        "versions": [{"sha256": "a" * 64, "bytes": 1024}],
                        "origins": ["memory"],
                        "changedBytes": False,
                    }
                ],
            },
        }
        quality = {
            "scope": "conservative-batch",
            "inventory": {
                "generation": {
                    "path": "inputs/generation-source-inventory.json",
                    "sha256": "b" * 64,
                }
            },
            "generationInventory": inventory,
            "provenanceReference": {
                "path": "inputs/source-provenance.json",
                "sha256": "c" * 64,
            },
            "provenance": {
                "phase": "preview-replay",
                "algorithmStage": "pre-snapshot-refinement",
                "status": "complete",
                "observations": list(observations),
            },
            **extra,
        }
        return SimpleNamespace(
            receipt=tile.receipt,
            planes=tile.planes,
            settings=tile.settings,
            quality=quality,
        )

    def observation(
        self,
        tile,
        index,
        configured="not-configured",
        automatic="nonzero-input",
        raw=12.0,
        effective=12.0,
        status="complete",
    ):
        x, z = list(tile.sample_coordinates())[index]
        return {
            "sampleIndex": index,
            "u": index % tile.receipt["grid"]["width"],
            "v": index // tile.receipt["grid"]["width"],
            "x": x,
            "z": z,
            "status": status,
            "provenance": {
                "phase": "preview-replay",
                "inBounds": True,
                "rawMeters": raw,
                "effectiveMeters": effective,
                "configuredOverride": {"reason": configured},
                "automaticRecovery": {"reason": automatic},
            },
        }

    def test_original_coverage_keeps_degraded_unknown_and_disabled_separate(self):
        tile = self.water_tile(
            [
                {},
                {"sourceWaterPixelKnown": 0},
                {"sourceWaterDataAvailable": 0},
                {"waterDataComplete": 0},
                {
                    "inlandWaterEnabled": 0,
                    "waterDataComplete": 0,
                    "sourceWaterDataAvailable": 0,
                    "sourceWaterPixelKnown": 0,
                },
            ]
        )
        before = {
            name: list(plane.iter_values()) for name, plane in tile.planes.items()
        }
        result, document, pixels = self.render(tile)
        self.assertEqual(
            ["valid", "degraded", "degraded", "degraded", "valid"],
            document["values"]["coverageCategory"],
        )
        self.assertEqual(5, result.coverage["validSamples"])
        self.assertEqual(2, result.coverage["supportValidSamples"])
        self.assertEqual(3, result.coverage["degradedSamples"])
        self.assertEqual(1, result.coverage["inlandWaterDisabledSamples"])
        colors = {
            stop["category"]: bytes.fromhex(stop["color"][1:]) + b"\xff"
            for stop in COVERAGE_STOPS
        }
        self.assertEqual(colors["valid"], pixels[:4])
        self.assertEqual(colors["degraded"], pixels[4:8])
        self.assertEqual(
            before,
            {name: list(plane.iter_values()) for name, plane in tile.planes.items()},
        )
        self.assertIn(
            "source-water pixel unknown", document["values"]["supportReasons"][1]
        )
        self.assertIn(
            "including halo/lake lookups",
            " ".join(document["values"]["supportReasons"][3]),
        )

    def test_pending_unavailable_and_observed_outside_coverage_have_distinct_pixels(
        self,
    ):
        tile = self.water_tile([{}, {}, {}])
        self.plane(tile, "columnValid", [1, 0, 2])
        directory = self.root / "regional"
        result = QualityRenderer().render_tiles(
            [tile], directory, bounds(-5, -3, 0, -2)
        )
        document = json.loads((directory / "quality.json").read_text())
        self.assertEqual(
            ["valid", "unavailable", "outside-coverage", "pending", "pending"],
            document["values"]["coverageCategory"],
        )
        self.assertEqual(
            {
                "valid": 1,
                "degraded": 0,
                "unavailable": 1,
                "outside-coverage": 1,
                "pending": 2,
            },
            result.coverage["categorySampleCounts"],
        )
        _, _, pixels = _decode(result.image.read_bytes())
        self.assertEqual(4, len({pixels[i : i + 4] for i in range(0, len(pixels), 4)}))

    def test_historical_missing_support_is_degraded_and_identity_remains_unobserved(
        self,
    ):
        tile = self.tile(bounds(-5, -3, 5, 4), spacing=4)
        result, document, _ = self.render(tile)
        self.assertEqual([-3, 1, 4], document["xCoordinates"])
        self.assertEqual([-1, 3], document["zCoordinates"])
        self.assertEqual(["degraded"] * 6, document["values"]["coverageCategory"])
        self.assertIn("historical", result.coverage["sourceIdentity"])
        self.assertIsNone(result.legend["recoveryOverlay"])
        self.assertFalse((result.image.parent / "quality-recovery.png").exists())

    def test_numeric_fields_and_configured_rules_cannot_infer_a_recovery(self):
        tile = self.water_tile([{"bed": 0, "oceanMask": 1, "mappedWaterSurfaceY": 62}])
        wrapped = self.quality_tile(tile, configuredRules=[{"enabled": True}])
        result, document, _ = self.render(wrapped)
        self.assertEqual(["unclassified"], document["values"]["recoveryCategory"])
        self.assertEqual(0, result.coverage["replayObservationSamples"])
        self.assertIsNone(result.legend["recoveryOverlay"])

    def test_replay_preserved_shallow_and_actual_replacement_are_distinct(self):
        tile = self.water_tile([{}] * 6)
        observations = [
            self.observation(tile, 0, configured="positive-input-preserved"),
            self.observation(
                tile,
                1,
                configured="osm-shallow",
                automatic="osm-coastline-resolved",
                raw=0,
                effective=0,
            ),
            self.observation(tile, 2, automatic="applied", raw=0, effective=-31.5),
            self.observation(tile, 3, configured="applied"),
            self.observation(tile, 4),
        ]
        result, document, _ = self.render(self.quality_tile(tile, observations))
        self.assertEqual(
            [
                "configured-preserved",
                "osm-shallow",
                "actual-replacement",
                "applied-preserved",
                "observed-no-replacement",
                "unclassified",
            ],
            document["values"]["recoveryCategory"],
        )
        self.assertEqual(["valid"] * 6, document["values"]["coverageCategory"])
        self.assertEqual(5, result.coverage["recoveryClassifiedSamples"])
        overlay = result.image.parent / result.legend["recoveryOverlay"]["image"]
        _, _, pixels = _decode(overlay.read_bytes())
        self.assertEqual(bytes(4), pixels[-4:])
        self.assertTrue(all(pixels[i + 3] == 210 for i in range(0, 20, 4)))
        self.assertEqual(5, len({pixels[i : i + 4] for i in range(0, 20, 4)}))

    def test_failed_replay_stays_unclassified_even_with_stale_decision_payload(self):
        tile = self.water_tile([{}])
        observation = self.observation(
            tile, 0, automatic="applied", raw=0, effective=-100, status="failed"
        )
        wrapped = self.quality_tile(tile, [observation])
        wrapped.quality["provenance"]["status"] = "failed"
        result, document, _ = self.render(wrapped)
        self.assertEqual(1, result.coverage["replayFailedSamples"])
        self.assertEqual(0, result.coverage["recoveryClassifiedSamples"])
        self.assertEqual(["valid"], document["values"]["coverageCategory"])
        self.assertFalse((result.image.parent / "quality-recovery.png").exists())

    def test_land_elevation_recovery_overlay_does_not_change_source_coverage(self):
        tile = self.water_tile([{}, {}])
        observations = [
            self.observation(
                tile,
                0,
                configured="osm-land-elevation",
                automatic="osm-coastline-resolved",
                raw=0,
                effective=896,
            ),
            self.observation(
                tile,
                1,
                configured="osm-land",
                automatic="osm-coastline-resolved",
                raw=125,
                effective=125,
            ),
        ]
        observations[0]["provenance"]["configuredOverride"]["sourceZoom"] = 10
        observations[1]["provenance"]["configuredOverride"]["sourceZoom"] = None
        result, document, _ = self.render(self.quality_tile(tile, observations))

        self.assertEqual(
            ["actual-replacement", "osm-decision"],
            document["values"]["recoveryCategory"],
        )
        self.assertEqual(["valid", "valid"], document["values"]["coverageCategory"])
        self.assertEqual(2, result.coverage["recoveryClassifiedSamples"])
        overlay = result.image.parent / result.legend["recoveryOverlay"]["image"]
        self.assertEqual(
            bytes.fromhex("ec694bd2a17bdfd2"), _decode(overlay.read_bytes())[2]
        )

    def test_records_and_coordinate_inspector_link_exact_observation_and_dataset(self):
        tile = self.water_tile([{}, {}], spacing=4)
        observation = self.observation(
            tile, 1, configured="osm-primary-depth", automatic="osm-coastline-resolved"
        )
        wrapped = self.quality_tile(tile, [observation])
        result, document, _ = self.render(wrapped)
        self.assertEqual("terrain", document["datasets"][0]["dataset"])
        self.assertEqual("conservative-batch", document["datasets"][0]["scope"])
        page = (result.image.parent / "quality.html").read_text(encoding="utf-8")
        records = (result.image.parent / "quality-records.html").read_text(
            encoding="utf-8"
        )
        for link in (
            document["datasets"][0]["record"],
            document["values"]["replayRecord"][1],
        ):
            target, anchor = link.split("#")
            self.assertEqual("quality-records.html", target)
            self.assertIn('id="' + anchor + '"', records)
        self.assertIn("c" * 64, records)
        self.assertIn("source-provenance.json", records)
        self.assertIn("terrain", page)
        self.assertIn(r"rows.join('\n')", page)
        self.assertNotIn("rows.join('\n')", page)
        self.assertIn("before snapshot-level refinement", page)
        self.assertIn("Code and source hashes are separate", page)

    def test_corrupt_replay_coordinates_and_duplicate_observations_are_rejected(self):
        tile = self.water_tile([{}])
        observation = self.observation(tile, 0)
        wrong = copy.deepcopy(observation)
        wrong["x"] += 1
        with self.assertRaisesRegex(ValueError, "coordinates"):
            self.render(self.quality_tile(tile, [wrong]), "wrong")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.render(
                self.quality_tile(tile, [observation, observation]), "duplicate"
            )

    def test_unknown_or_historical_phase_is_not_promoted_to_recovery(self):
        tile = self.water_tile([{}])
        observation = self.observation(
            tile,
            0,
            configured="unknown-future-decision",
            automatic="unknown-future-decision",
        )
        self.assertEqual("unclassified", recovery_category(observation))
        observation["provenance"]["phase"] = "post-generation-production-replay"
        observation["provenance"]["automaticRecovery"]["reason"] = "applied"
        self.assertEqual("unclassified", recovery_category(observation))
        observation["provenance"]["phase"] = "preview-replay"
        observation["provenance"]["rawMeters"] = None
        self.assertEqual("unclassified", recovery_category(observation))

    def test_html_escapes_dataset_and_record_data(self):
        tile = self.water_tile([{}])
        wrapped = self.quality_tile(tile)
        attack = "</script><script>alert('dataset')</script>"
        wrapped.quality["generationInventory"]["inventory"]["records"][0]["dataset"] = (
            attack
        )
        result, _, _ = self.render(wrapped)
        for name in ("quality.html", "quality-records.html"):
            page = (result.image.parent / name).read_text(encoding="utf-8")
            self.assertNotIn(attack, page)
            self.assertIn("&lt;/script&gt;", page)


if __name__ == "__main__":
    unittest.main()
