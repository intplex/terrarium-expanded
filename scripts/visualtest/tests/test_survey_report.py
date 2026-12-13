"""Survey atlas contracts using synthetic bounded scenes, never real findings."""

import copy
import gzip
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
SPEC = importlib.util.spec_from_file_location(
    "visualtest_survey_report",
    Path(__file__).resolve().parents[1] / "lib/survey_report.py",
)
report = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(report)


def png(width=16, height=16):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + b"\x30\x90\x50" * width) * height))
        + chunk(b"IEND", b"")
    )


def runtime_fingerprints():
    return [
        {
            "id": "mod",
            "canonical_id": "mod",
            "version": "1.0",
            "origin_kind": "PATH",
            "runtime_bytes_available": True,
            "original_artifacts": [
                {
                    "path": "file:///old/mod.jar",
                    "kind": "file",
                    "sha256": "a" * 64,
                    "bytes": 10,
                }
            ],
            "runtime_roots": [
                {
                    "path": "jar:file:///old/mod.jar!/",
                    "kind": "directory-tree",
                    "algorithm": "tree-v1",
                    "sha256": "b" * 64,
                    "bytes": 10,
                    "files": 1,
                }
            ],
        }
    ]


class SurveyReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.plan = {
            "schemaVersion": 1,
            "surveyId": "test-survey",
            "zoom": 8,
            "mode": "full",
            "tileBlocks": 16,
            "blockBounds": {
                "minX": -32,
                "minZ": -16,
                "maxXExclusive": 0,
                "maxZExclusive": 0,
            },
            "tiles": [
                {
                    "id": f"tile-{i}",
                    "gridX": i,
                    "gridZ": 0,
                    "bounds": {
                        "minX": -32 + i * 16,
                        "minZ": -16,
                        "maxXExclusive": -16 + i * 16,
                        "maxZExclusive": 0,
                    },
                    "scenarioSha256": str(i) * 64,
                }
                for i in range(2)
            ],
        }
        self.progress = {"schemaVersion": 1, "tiles": {}}
        self.save_plan()

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def save_plan(self):
        self.plan.pop("planDigest", None)
        self.plan["planDigest"] = report._canonical_hash(self.plan)
        self.progress["planDigest"] = self.plan["planDigest"]
        self.write(self.root / "plan.json", self.plan)
        self.write(self.root / "progress.json", self.progress)

    def bundle(
        self, index=0, *, producer="passed", launcher="success", state="complete"
    ):
        tile = self.plan["tiles"][index]
        root = self.root / "bundles" / tile["id"]
        root.mkdir(parents=True)
        b = tile["bounds"]
        manifest = {
            "runId": f"run-{index}",
            "requestedSeed": "7123456",
            "scenarioSha256": tile["scenarioSha256"],
            "runtime": {"contentFingerprints": runtime_fingerprints()},
            "mappingRecoveryAssets": {"mapping": "same-assets"},
            "serverProperties": {"generate-structures": True},
            "configurationSource": {"packs": []},
            "world": {
                "dimension_min_y": -64,
                "dimension_height": 384,
                "earth_profile": {
                    "zoom": 8,
                    "seaLevel": 63,
                    "spawnLatitude": 70 + index,
                    "spawnLongitude": -90 + index,
                },
            },
            "region": {"interior": b, "zoom": 8, "completion": {"complete": True}},
            "liveSaveCompleted": True,
            "serverClosedNormally": True,
            "artifacts": [],
            "captures": [],
        }
        columns = [
            {
                "x": x,
                "z": z,
                "groundY": 12,
                "waterTopY": None,
                "iceY": None,
                "surfaceWater": "dry-ground",
                "biomeId": "minecraft:plains",
            }
            for z in range(b["minZ"], b["maxZExclusive"])
            for x in range(b["minX"], b["maxXExclusive"])
        ]
        path = root / "data/columns.json.gz"
        path.parent.mkdir()
        with gzip.open(path, "wt") as stream:
            json.dump({"bounds": b, "columns": columns, "snapshotTick": 100}, stream)
        for relative in ["data/columns.json.gz"] + [
            relative for _, relative in report.LAYERS.values()
        ]:
            path = root / relative
            if relative.endswith(".png"):
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(
                    png(b["maxXExclusive"] - b["minX"], b["maxZExclusive"] - b["minZ"])
                )
            manifest["artifacts"].append(
                {"path": relative, "sha256": report._hash(path)}
            )
        self.write(root / "manifest.json", manifest)
        self.write(
            root / "results.json",
            {
                "runId": manifest["runId"],
                "status": producer,
                "stages": [
                    {
                        "id": "generation",
                        "status": "passed",
                        "completionEvidence": "All declared FULL chunks completed.",
                    }
                ],
            },
        )
        self.write(
            root / "launch-status.json",
            {"run_id": manifest["runId"], "status": launcher},
        )
        (root / "report.html").write_text("<html>Synthetic tile report</html>")
        self.progress["tiles"][tile["id"]] = {
            "state": state,
            "runId": manifest["runId"],
            "runDirectory": str(root.relative_to(self.root)),
            "components": {},
        }
        self.save_plan()
        return root, manifest

    def test_pending_plan_has_hatched_missing_coverage_not_ocean(self):
        before = (self.root / "plan.json").read_bytes()
        summary = report.build_survey_report(self.root)
        self.assertEqual(0, summary["coverage"]["measuredColumns"])
        self.assertEqual(0, summary["completedTiles"])
        self.assertEqual(2, summary["tileCounts"]["missing"])
        html = (self.root / "report.html").read_text(encoding="utf-8")
        self.assertIn('fill="url(#missing)"', html)
        self.assertNotIn("<image ", html)
        self.assertIn("hatching never means ocean", html)
        self.assertEqual(before, (self.root / "plan.json").read_bytes())

    def test_complete_tiles_align_and_count_scored_interiors_only(self):
        self.bundle(0)
        self.bundle(1)
        summary = report.build_survey_report(self.root)
        self.assertEqual(512, summary["coverage"]["measuredColumns"])
        self.assertEqual(512, summary["coverage"]["pipelinePassedColumns"])
        self.assertEqual(2, summary["completedTiles"])
        self.assertEqual(1, summary["coverage"]["measuredFraction"])
        self.assertEqual("matched", summary["comparability"]["status"])
        html = (self.root / "report.html").read_text(encoding="utf-8")
        self.assertIn('<image x="0" y="0" width="16" height="16"', html)
        self.assertIn('<image x="16" y="0" width="16" height="16"', html)
        self.assertIn("not square kilometres", html)

    def test_failed_producer_retains_measured_coverage_but_not_passed_coverage(self):
        self.bundle(0, producer="failed", launcher="failed", state="failed")
        summary = report.build_survey_report(self.root)
        self.assertEqual(256, summary["coverage"]["measuredColumns"])
        self.assertEqual(0, summary["coverage"]["pipelinePassedColumns"])
        self.assertEqual(1, summary["failedTiles"])
        self.assertTrue(summary["tiles"][0]["layers"])

    def test_analysis_or_export_failure_is_independent_of_passed_producer(self):
        self.bundle()
        self.progress["tiles"]["tile-0"]["components"] = {
            "export": {"status": "failed", "explanation": "Disk copy failed."}
        }
        self.save_plan()
        summary = report.build_survey_report(self.root)
        self.assertEqual(0, summary["completedTiles"])
        self.assertEqual("failed", summary["tiles"][0]["status"])
        self.assertEqual("passed", summary["tiles"][0]["pipelineStatus"])
        self.assertIn(
            "Disk copy failed", (self.root / "report.html").read_text(encoding="utf-8")
        )

    def test_missing_columns_maps_or_closure_cannot_complete_a_tile(self):
        root, manifest = self.bundle()
        (root / "data/columns.json.gz").unlink()
        (root / "images/surface.png").unlink()
        manifest["serverClosedNormally"] = False
        self.write(root / "manifest.json", manifest)
        summary = report.build_survey_report(self.root)
        tile = summary["tiles"][0]
        self.assertEqual("incomplete", tile["status"])
        self.assertEqual(0, summary["completedTiles"])
        self.assertIsNone(tile["metrics"])
        self.assertIn("normal save and closure", tile["explanation"])

    def test_changed_scenario_or_bounds_cannot_be_counted(self):
        root, manifest = self.bundle()
        manifest["scenarioSha256"] = "wrong"
        self.write(root / "manifest.json", manifest)
        summary = report.build_survey_report(self.root)
        self.assertEqual("invalid", summary["tiles"][0]["status"])
        self.assertEqual(0, summary["coverage"]["measuredColumns"])

    def test_overlapping_or_duplicate_grid_cells_are_rejected(self):
        self.plan["tiles"][1]["gridX"] = 0
        self.plan["tiles"][1]["bounds"] = copy.deepcopy(self.plan["tiles"][0]["bounds"])
        self.save_plan()
        with self.assertRaisesRegex(ValueError, "unique"):
            report.build_survey_report(self.root)

    def test_sparse_plan_reports_unplanned_gaps_separately(self):
        self.plan["blockBounds"]["maxXExclusive"] = 32
        self.plan["mode"] = "sampled"
        self.save_plan()
        self.bundle(0)
        self.bundle(1)
        summary = report.build_survey_report(self.root)
        self.assertEqual(0.5, summary["coverage"]["plannedFraction"])
        self.assertEqual(0.5, summary["coverage"]["measuredFraction"])
        self.assertEqual(2, summary["completedTiles"])

    def test_changed_runtime_is_mixed_but_per_tile_spawn_is_expected(self):
        self.bundle(0)
        root, manifest = self.bundle(1)
        manifest["runtime"]["contentFingerprints"][0]["runtime_roots"][0]["sha256"] = (
            "c" * 64
        )
        self.write(root / "manifest.json", manifest)
        self.assertEqual(
            "mixed", report.build_survey_report(self.root)["comparability"]["status"]
        )

    def test_structure_pack_and_dimension_changes_are_not_matched(self):
        _, first = self.bundle(0)
        _, second = self.bundle(1)
        expected = report._identity(first)
        self.assertIsNotNone(expected)
        self.assertEqual(expected, report._identity(second))
        changes = (
            ("serverProperties", {"generate-structures": False}),
            (
                "configurationSource",
                {"packs": [{"enabled_id": "file/height", "source_sha256": "d" * 64}]},
            ),
            ("world", {**second["world"], "dimension_height": 512}),
        )
        for key, value in changes:
            with self.subTest(key=key):
                changed = copy.deepcopy(second)
                changed[key] = value
                self.assertIsNotNone(report._identity(changed))
                self.assertNotEqual(expected, report._identity(changed))
        for key in ("serverProperties", "configurationSource", "world"):
            with self.subTest(missing=key):
                changed = copy.deepcopy(second)
                del changed[key]
                self.assertIsNone(report._identity(changed))

    def test_survey_pack_source_bytes_match_while_generated_spawn_bytes_differ(self):
        _, first = self.bundle(0)
        _, second = self.bundle(1)
        for index, manifest in enumerate((first, second)):
            manifest["configurationSource"]["packs"] = [
                {
                    "enabled_id": "file/server-earth",
                    "source_sha256": "d" * 64,
                    "sha256": str(index) * 64,
                }
            ]
        self.assertEqual(report._identity(first), report._identity(second))
        second["configurationSource"]["packs"][0]["source_sha256"] = "e" * 64
        self.assertNotEqual(report._identity(first), report._identity(second))

    def test_malformed_gzip_does_not_discard_other_tiles(self):
        root, _ = self.bundle(0)
        self.bundle(1)
        (root / "data/columns.json.gz").write_bytes(b"partial")
        summary = report.build_survey_report(self.root)
        self.assertEqual(256, summary["coverage"]["measuredColumns"])
        self.assertEqual("incomplete", summary["tiles"][0]["status"])
        self.assertTrue(summary["tiles"][0]["layers"])

    def test_cached_columns_are_reused_and_changed_input_invalidates_them(self):
        root, manifest = self.bundle()
        report.build_survey_report(self.root)
        with patch.object(
            report,
            "_column_metrics",
            side_effect=AssertionError("unchanged columns must not be reparsed"),
        ):
            report.build_survey_report(self.root)
        with gzip.open(root / "data/columns.json.gz", "rt") as stream:
            columns = json.load(stream)
        columns["columns"][0]["groundY"] = 30
        with gzip.open(root / "data/columns.json.gz", "wt") as stream:
            json.dump(columns, stream)
        for artifact in manifest["artifacts"]:
            if artifact["path"] == "data/columns.json.gz":
                artifact["sha256"] = report._hash(root / artifact["path"])
        self.write(root / "manifest.json", manifest)
        self.assertEqual(
            30, report.build_survey_report(self.root)["aggregate"]["groundMaxY"]
        )

    def test_gallery_only_uses_usable_hash_verified_views(self):
        root, manifest = self.bundle()
        (root / "captures").mkdir()
        for name, status, expected in (
            ("sky", "unusable", True),
            ("review", "needs-review", True),
            ("bad-hash", "usable", False),
            ("useful", "usable", True),
        ):
            path = root / "captures" / (name + ".png")
            path.write_bytes(png())
            manifest["captures"].append(
                {
                    "id": name,
                    "status": "complete",
                    "usefulness": {"status": status},
                    "path": "captures/" + path.name,
                    "sha256": report._hash(path) if expected else "wrong",
                }
            )
        self.write(root / "manifest.json", manifest)
        summary = report.build_survey_report(self.root)
        self.assertEqual(["useful"], [c["id"] for c in summary["gallery"]])
        self.assertEqual(
            [], report.build_survey_report(self.root, max_captures=0)["gallery"]
        )

    def test_hostile_metadata_is_escaped_and_paths_are_encoded(self):
        root, manifest = self.bundle()
        manifest["captures"] = [
            {
                "id": "hostile",
                "status": "complete",
                "usefulness": {"status": "usable"},
                "path": "javascript:alert(1)",
                "sha256": "abc",
            }
        ]
        self.write(root / "manifest.json", manifest)
        self.progress["tiles"]["tile-0"]["components"] = {
            "analysis": {
                "status": "failed",
                "explanation": "</script><img src=x onerror=alert(1)>",
            }
        }
        self.save_plan()
        report.build_survey_report(self.root)
        html = (self.root / "report.html").read_text(encoding="utf-8")
        self.assertNotIn("</script><img", html)
        self.assertNotIn('src="javascript:', html)
        self.assertIn("&lt;/script&gt;", html)

    def test_plan_or_progress_identity_changes_are_rejected(self):
        self.plan["surveyId"] = "changed"
        self.write(self.root / "plan.json", self.plan)
        with self.assertRaisesRegex(ValueError, "digest"):
            report.build_survey_report(self.root)
        self.save_plan()
        self.progress["planDigest"] = "wrong"
        self.write(self.root / "progress.json", self.progress)
        with self.assertRaisesRegex(ValueError, "different plan"):
            report.build_survey_report(self.root)

    def test_local_links_encode_literal_spaces_and_ampersands(self):
        root, _ = self.bundle()
        renamed = root.with_name("tile & literal space")
        root.rename(renamed)
        self.progress["tiles"]["tile-0"]["runDirectory"] = str(
            renamed.relative_to(self.root)
        )
        self.save_plan()
        summary = report.build_survey_report(self.root)
        self.assertIn(
            "tile%20%26%20literal%20space",
            summary["tiles"][0]["originalLayers"]["surface"],
        )
        self.assertTrue(
            summary["tiles"][0]["layers"]["surface"].startswith("thumbnails/")
        )

    def test_column_hash_mismatch_cannot_change_aggregate_counts(self):
        root, _ = self.bundle()
        with gzip.open(root / "data/columns.json.gz", "rt") as stream:
            columns = json.load(stream)
        columns["columns"][0]["groundY"] = 100
        with gzip.open(root / "data/columns.json.gz", "wt") as stream:
            json.dump(columns, stream)
        summary = report.build_survey_report(self.root)
        self.assertIsNone(summary["aggregate"]["groundMaxY"])
        self.assertEqual(0, summary["completedTiles"])
        row = next(
            row
            for row in summary["tiles"][0]["components"]
            if row["id"] == "scored-coverage"
        )
        self.assertIn("SHA-256", row["explanation"])

    def test_partial_edge_tiles_keep_their_exact_extent(self):
        self.plan["blockBounds"]["maxXExclusive"] = -8
        self.plan["tiles"][1]["bounds"]["maxXExclusive"] = -8
        self.save_plan()
        self.bundle(0)
        self.bundle(1)
        summary = report.build_survey_report(self.root)
        self.assertEqual(384, summary["coverage"]["measuredColumns"])
        self.assertIn(
            '<image x="16" y="0" width="8" height="16"',
            (self.root / "report.html").read_text(encoding="utf-8"),
        )

    def test_no_column_artifact_hash_keeps_completion_unverified(self):
        root, manifest = self.bundle()
        manifest["artifacts"] = [
            a for a in manifest["artifacts"] if a["path"] != "data/columns.json.gz"
        ]
        self.write(root / "manifest.json", manifest)
        summary = report.build_survey_report(self.root)
        self.assertEqual(256, summary["coverage"]["measuredColumns"])
        self.assertEqual(0, summary["completedTiles"])
        self.assertIn("no retained artifact hash", summary["tiles"][0]["explanation"])

    def test_retry_history_remains_linked_without_duplicate_coverage(self):
        self.bundle()
        old = self.root / "old-failed"
        old.mkdir()
        (old / "report.html").write_text("Old failed attempt", encoding="utf-8")
        self.progress["tiles"]["tile-0"]["attempts"] = [
            {
                "attemptNumber": 1,
                "state": "failed",
                "runId": "old-run",
                "runStatus": "failed",
                "launcherStatus": "failed",
                "exportDirectory": "old-failed",
                "components": {
                    "generation": {
                        "status": "failed",
                        "explanation": "The old camera capture failed.",
                    }
                },
            }
        ]
        self.save_plan()
        summary = report.build_survey_report(self.root)
        self.assertEqual(1, summary["completedTiles"])
        self.assertEqual(0, summary["failedTiles"])
        self.assertEqual(1, summary["priorFailedAttempts"])
        self.assertEqual(256, summary["coverage"]["measuredColumns"])
        html = (self.root / "report.html").read_text(encoding="utf-8")
        self.assertIn("Previous attempts (1)", html)
        self.assertIn('href="old-failed/report.html"', html)
        self.assertIn("Execution progress and attempts", html)

    def test_atlas_uses_small_previews_and_keeps_original_maps(self):
        self.plan["tileBlocks"] = 128
        self.plan["blockBounds"] = {
            "minX": -256,
            "minZ": -128,
            "maxXExclusive": 0,
            "maxZExclusive": 0,
        }
        for index, tile in enumerate(self.plan["tiles"]):
            tile["bounds"] = {
                "minX": -256 + index * 128,
                "minZ": -128,
                "maxXExclusive": -128 + index * 128,
                "maxZExclusive": 0,
            }
        self.save_plan()
        root, _ = self.bundle()
        original = (root / "images/surface.png").read_bytes()
        summary = report.build_survey_report(self.root)
        preview = self.root / summary["tiles"][0]["layers"]["surface"]
        self.assertEqual((64, 64), report._png_dimensions(preview))
        self.assertEqual(original, (root / "images/surface.png").read_bytes())
        self.assertIn(
            "Original surface map",
            (self.root / "report.html").read_text(encoding="utf-8"),
        )

    def test_active_producer_initial_metadata_is_incomplete_not_invalid(self):
        root, manifest = self.bundle(state="in_progress")
        (root / "launch-status.json").unlink()
        variants = [
            None,
            {"runId": "run-0"},
            {
                "runId": "run-0",
                "scenarioSha256": manifest["scenarioSha256"],
                "region": {"interior": {"minX": -32}},
            },
            "partial-json",
        ]
        for variant in variants:
            with self.subTest(variant=variant):
                path = root / "manifest.json"
                if variant is None:
                    path.unlink(missing_ok=True)
                elif isinstance(variant, dict):
                    self.write(path, variant)
                else:
                    path.write_text('{"runId":', encoding="utf-8")
                summary = report.build_survey_report(self.root)
                self.assertEqual("incomplete", summary["tiles"][0]["status"])
                self.assertEqual(0, summary["failedTiles"])
                self.assertEqual(0, summary["completedTiles"])
                self.assertIn("still running", summary["tiles"][0]["explanation"])

    def test_active_producer_known_identity_mismatch_remains_invalid(self):
        root, manifest = self.bundle(state="in_progress")
        (root / "launch-status.json").unlink()
        for mutation in (
            lambda m: m.update(runId="wrong-run"),
            lambda m: m.update(scenarioSha256="wrong-scenario"),
            lambda m: m["region"]["interior"].update(minX=-31),
        ):
            changed = copy.deepcopy(manifest)
            mutation(changed)
            self.write(root / "manifest.json", changed)
            summary = report.build_survey_report(self.root)
            self.assertEqual("invalid", summary["tiles"][0]["status"])
            self.assertEqual(1, summary["failedTiles"])

    def test_terminal_producer_missing_manifest_remains_invalid(self):
        root, _ = self.bundle(state="in_progress")
        (root / "manifest.json").unlink()
        summary = report.build_survey_report(self.root)
        self.assertEqual("invalid", summary["tiles"][0]["status"])

    def test_generated_common_temp_metadata_is_normalized_but_code_is_not(self):
        roots = []
        for index in range(2):
            root, manifest = self.bundle(index)
            generated = {
                "id": f"generated_{index}",
                "canonical_id": "terrarium-common-development",
                "version": "1.0.0",
                "origin_kind": "PATH",
                "runtime_bytes_available": True,
                "normalization_reason": "Verified generated marker and loaded common-code origin",
                "code_resources_sha256": "d" * 64,
                "code_resources_hash_algorithm": "terrarium-code-resources-sha256-v1: verified code/resources",
                "original_artifacts": [
                    {"path": f"file:///temp/{index}.jar", "sha256": str(index) * 64}
                ],
                "runtime_roots": [
                    {
                        "path": f"jar:file:///temp/{index}.jar!/",
                        "sha256": str(index + 1) * 64,
                    }
                ],
            }
            manifest["runtime"]["contentFingerprints"].append(generated)
            manifest["runtime"]["contentFingerprints"][0]["original_artifacts"][0][
                "path"
            ] = f"file:///installation-{index}/mod.jar"
            self.write(root / "manifest.json", manifest)
            roots.append((root, manifest))
        self.assertEqual(
            "matched", report.build_survey_report(self.root)["comparability"]["status"]
        )
        root, manifest = roots[1]
        manifest["runtime"]["contentFingerprints"][-1]["code_resources_sha256"] = (
            "e" * 64
        )
        self.write(root / "manifest.json", manifest)
        self.assertEqual(
            "mixed", report.build_survey_report(self.root)["comparability"]["status"]
        )
        del manifest["runtime"]["contentFingerprints"][-1]["code_resources_sha256"]
        self.write(root / "manifest.json", manifest)
        self.assertEqual(
            "unverified",
            report.build_survey_report(self.root)["comparability"]["status"],
        )


if __name__ == "__main__":
    unittest.main()
