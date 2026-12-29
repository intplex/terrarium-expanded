"""Verify frozen selection, phase separation and consumed-input receipts."""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import visualtest.previews.bundle as bundle
import visualtest.previews.controller as preview
from visualtest.previews.source_quality import replay_sampling, scenario_bounds
from visualtest.tests.test_preview import make_fixture, reference, write_json


class SourceQualityProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.output = self.root / "quality"
        self.scenario = self.root / "scenario.json"
        write_json(self.scenario, {"seed": "9007199254740993"})
        with patch.object(
            preview, "code_identity", return_value={"status": "unavailable"}
        ):
            self.request, _ = preview.prepare_preview(
                self.output,
                scenario=self.scenario,
                project=self.root,
                bounds={"minX": -5, "minZ": -3, "maxXExclusive": 5, "maxZExclusive": 4},
                spacing=4,
                layers="quality",
                source_provenance=True,
            )
        self.receipt, self.tile_ref = make_fixture(self.output, self.request)
        self.quality = bundle.read_json(
            self.output / self.receipt["sourceQuality"]["path"]
        )

    def publish_mutation(self):
        quality_path = self.output / self.receipt["sourceQuality"]["path"]
        write_json(quality_path, self.quality)
        self.receipt["sourceQuality"] = reference(self.output, quality_path)
        tile_path = self.output / self.tile_ref["path"]
        write_json(tile_path, self.receipt)
        result_path = self.output / "worker-result.json"
        result = bundle.read_json(result_path)
        result["tile"] = reference(self.output, tile_path)
        inventory_path = self.output / result["inputs"]["inventory"]["path"]
        inventory = bundle.read_json(inventory_path)
        inventory["sourceQuality"] = self.receipt["sourceQuality"]
        write_json(inventory_path, inventory)
        result["inputs"]["inventory"] = reference(self.output, inventory_path)
        write_json(result_path, result)

    def test_replay_plan_retains_parent_coordinates_and_negative_clipped_edges(self):
        sampling = self.request["provenanceSampling"]
        self.assertEqual(
            sampling, bundle.read_json(self.output / "plan.json")["provenanceSampling"]
        )
        self.assertEqual(
            [(-3, -1), (1, -1), (4, -1), (-3, 3), (1, 3), (4, 3)],
            [(p["x"], p["z"]) for p in sampling["points"]],
        )
        _, tile = bundle.verify_worker_result(self.output, self.request)
        self.assertEqual(
            "preview-generation", tile.quality["generationInventory"]["phase"]
        )
        self.assertEqual("preview-replay", tile.quality["replayInventory"]["phase"])
        self.assertEqual("complete", tile.quality["provenance"]["status"])

    def test_cap_is_selected_once_for_parent_grid_and_not_per_batch(self):
        bounds = {
            "minX": -256,
            "minZ": -256,
            "maxXExclusive": 256,
            "maxZExclusive": 256,
        }
        sampling = replay_sampling(bounds, 1)
        self.assertEqual(4096, len(sampling["points"]))
        batches = [
            sampling["points"][start : start + 137] for start in range(0, 4096, 137)
        ]
        self.assertEqual(
            sampling["points"], [point for batch in batches for point in batch]
        )
        self.assertEqual(
            4096, len({point["sampleIndex"] for batch in batches for point in batch})
        )

    def test_land_recovery_retains_finer_source_and_ordinary_land_has_no_source_zoom(
        self,
    ):
        path = self.output / self.quality["provenance"]["path"]
        document = bundle.read_json(path)
        recovered, ordinary = [
            observation["provenance"] for observation in document["observations"][:2]
        ]
        recovered.update(
            targetZoom=8,
            rawMeters=0,
            effectiveMeters=896,
            configuredOverride={
                "reason": "osm-land-elevation",
                "sourceZoom": 10,
                "resultMeters": 896,
            },
            fallbackPixels=[
                {
                    "stage": "land-elevation-recovery",
                    "zoom": zoom,
                    "tileX": 328,
                    "tileZ": 97,
                    "pixelX": 60,
                    "pixelY": 130,
                    "meters": meters,
                    "pngSha256": "d" * 64,
                }
                for zoom, meters in ((9, 0), (10, 896))
            ],
        )
        ordinary.update(
            rawMeters=125,
            effectiveMeters=125,
            configuredOverride={
                "reason": "osm-land",
                "sourceZoom": None,
                "resultMeters": 125,
            },
        )
        write_json(path, document)
        self.quality["provenance"] = reference(self.output, path)
        self.publish_mutation()

        _, tile = bundle.verify_worker_result(self.output, self.request)
        observations = tile.quality["provenance"]["observations"]
        self.assertEqual(recovered, observations[0]["provenance"])
        self.assertEqual(ordinary, observations[1]["provenance"])

    def test_unrequested_replay_has_no_grid_or_replay_artifacts(self):
        output = self.root / "plain"
        with patch.object(
            preview, "code_identity", return_value={"status": "unavailable"}
        ):
            request, _ = preview.prepare_preview(
                output,
                scenario=self.scenario,
                project=self.root,
                bounds=self.receipt["blockBounds"],
                spacing=4,
                layers="none",
            )
        make_fixture(output, request)
        _, tile = bundle.verify_worker_result(output, request)
        self.assertNotIn("provenanceSampling", request)
        self.assertNotIn("provenance", tile.quality)
        self.assertEqual({"generation"}, set(tile.quality["inventory"]))
        traced = bundle.verify_tile(self.output, self.tile_ref)
        for name in self.receipt["fields"]:
            self.assertEqual(
                list(tile.planes[name].iter_values()),
                list(traced.planes[name].iter_values()),
            )

    def test_replay_phase_coordinates_and_success_claims_are_checked(self):
        path = self.output / self.quality["provenance"]["path"]
        original = bundle.read_json(path)
        for key, value in (
            ("phase", "post-generation-production-replay"),
            ("sampling", {}),
            ("status", "failed"),
        ):
            document = copy.deepcopy(original)
            document[key] = value
            write_json(path, document)
            self.quality["provenance"] = reference(self.output, path)
            self.publish_mutation()
            with self.subTest(key=key), self.assertRaises(ValueError):
                bundle.verify_worker_result(self.output, self.request)
        document = copy.deepcopy(original)
        document["observations"][0]["x"] += 1
        write_json(path, document)
        self.quality["provenance"] = reference(self.output, path)
        self.publish_mutation()
        with self.assertRaisesRegex(ValueError, "parent coordinates"):
            bundle.verify_worker_result(self.output, self.request)

    def test_input_identity_changed_bytes_missing_and_credentials(self):
        path = self.output / self.quality["inventory"]["generation"]["path"]
        wrapper = bundle.read_json(path)
        inventory = wrapper["inventory"]
        record = {
            "id": "input-0",
            "dataset": "terrain",
            "provider": "https://example.test/terrain",
            "zoom": 10,
            "resource": "1/2",
            "observations": 3,
            "versions": [
                {"sha256": "a" * 64, "bytes": 10},
                {"sha256": "b" * 64, "bytes": 20},
            ],
            "outcomes": ["decoded", "missing"],
            "origins": ["disk", "network"],
            "changedBytes": True,
        }
        inventory.update(
            records=[record],
            recordCount=1,
            changedKeys=1,
            missingKeys=1,
            stableBatchIdentity=False,
        )
        write_json(path, wrapper)
        self.quality["inventory"]["generation"] = reference(self.output, path)
        self.publish_mutation()
        _, tile = bundle.verify_worker_result(self.output, self.request)
        self.assertFalse(
            tile.quality["generationInventory"]["inventory"]["stableBatchIdentity"]
        )
        record["provider"] = "https://user:secret@example.test/terrain?token=secret"
        write_json(path, wrapper)
        self.quality["inventory"]["generation"] = reference(self.output, path)
        self.publish_mutation()
        with self.assertRaisesRegex(ValueError, "credential-free"):
            bundle.verify_worker_result(self.output, self.request)

    def test_required_inventory_missing_hash_mismatch_or_incomplete_generation_rejects(
        self,
    ):
        original = copy.deepcopy(self.quality)
        for key, value in (("generationStatus", "failed"), ("inventory", {})):
            self.quality = copy.deepcopy(original)
            self.quality[key] = value
            self.publish_mutation()
            with self.subTest(key=key), self.assertRaises(ValueError):
                bundle.verify_worker_result(self.output, self.request)
        self.quality = copy.deepcopy(original)
        self.quality["inventory"]["generation"]["sha256"] = "0" * 64
        self.publish_mutation()
        with self.assertRaises(ValueError):
            bundle.verify_worker_result(self.output, self.request)

    def test_catalogue_bounds_match_region_bounds_projection(self):
        project = Path(__file__).resolve().parents[3]
        scenario = (
            project
            / "fabric/src/gametest/resources/scenarios/gibraltar-z10-vanilla.json"
        )
        bounds = scenario_bounds(bundle.read_json(scenario), scenario, project)
        self.assertEqual(
            {
                "minX": -4048,
                "minZ": -28256,
                "maxXExclusive": -3792,
                "maxZExclusive": -28000,
            },
            bounds,
        )

    def test_malformed_trace_and_failed_replay_remain_distinct(self):
        path = self.output / self.quality["provenance"]["path"]
        original = bundle.read_json(path)
        for key, value in (
            ("rawMeters", True),
            ("sampledSurfaceWaterPixelKnown", "unknown"),
            ("configuredOverride", []),
            ("fallbackPixels", "unobserved"),
            ("targetZoom", 99),
        ):
            document = copy.deepcopy(original)
            document["observations"][0]["provenance"][key] = value
            write_json(path, document)
            self.quality["provenance"] = reference(self.output, path)
            self.publish_mutation()
            with self.subTest(key=key), self.assertRaises(ValueError):
                bundle.verify_worker_result(self.output, self.request)
        document = copy.deepcopy(original)
        for observation in document["observations"]:
            del observation["provenance"]
            observation.update(
                status="failed", error="source unavailable during replay"
            )
        document.update(
            status="failed",
            completeSamples=0,
            failedSamples=len(document["observations"]),
        )
        write_json(path, document)
        self.quality["provenance"] = reference(self.output, path)
        self.publish_mutation()
        result_path = self.output / "worker-result.json"
        result = bundle.read_json(result_path)
        result["components"]["sourceProvenance"] = "failed"
        write_json(result_path, result)
        _, tile = bundle.verify_worker_result(self.output, self.request)
        self.assertEqual("failed", tile.quality["provenance"]["status"])
        self.assertEqual("complete", tile.quality["generationStatus"])


if __name__ == "__main__":
    unittest.main()
