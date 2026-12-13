"""Contract and measurement checks for the private retained-world analyzer.

Run from the repository root:

    python -m unittest discover -s scripts/visualtest/tests -p test_investigate.py

All worlds and observations here are synthetic fixtures; these checks do not
establish an empirical terrain finding.
"""

import copy
import contextlib
import io
import importlib.util
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
spec = importlib.util.spec_from_file_location(
    "visualtest_investigate", Path(__file__).resolve().parents[1] / "lib/investigate.py"
)
analysis = importlib.util.module_from_spec(spec)
spec.loader.exec_module(analysis)


def bundle(width=3, depth=3):
    bounds = {
        "minX": -1,
        "minZ": -1,
        "maxXExclusive": width - 1,
        "maxZExclusive": depth - 1,
    }
    columns = []
    for z in range(-1, depth - 1):
        for x in range(-1, width - 1):
            columns.append(
                {
                    "x": x,
                    "z": z,
                    "groundY": 10,
                    "visibleY": 10,
                    "biomeId": "minecraft:plains",
                    "waterTopY": None,
                    "waterFloorY": None,
                    "surfaceWater": "dry-ground",
                    "fluidIntervals": [],
                    "oceanMonumentBiomeEligible": False,
                    "oceanBiome": False,
                }
            )
    return {
        "bounds": bounds,
        "columns": columns,
        "width": width,
        "depth": depth,
        "sources": None,
        "snapshotTick": 100,
        "manifest": {
            "runId": "example",
            "scenarioId": "test",
            "runtime": {},
            "region": {},
        },
        "root": Path("."),
    }


def water(low, high, source=True, waterlogged=False):
    return {
        "minY": low,
        "maxYExclusive": high,
        "fluidId": "minecraft:water",
        "blockId": "minecraft:water",
        "source": source,
        "waterlogged": waterlogged,
        "amount": 8 if source else 4,
    }


def comparison_bundle():
    """A complete recorded input identity, independent of absolute locations."""
    result = bundle()
    result["sources"] = [{"effectiveSolidTopY": 10} for _ in result["columns"]]
    result["manifest"].update(
        requestedSeed="7123456",
        resolvedPresetSha256="a" * 64,
        mappingRecoveryAssets=[{"path": "recovery.geojson", "sha256": "b" * 64}],
        data={"after": [{"path": "source.png", "sha256": "c" * 64}]},
        serverProperties={"generate-structures": True},
        configurationSource={
            "packs": [
                {"enabled_id": "file/server-earth", "sha256": "d" * 64},
                {"enabled_id": "file/height", "sha256": "e" * 64},
            ]
        },
        world={"dimension_min_y": -64, "dimension_height": 384},
        diagnostics={
            "extractionPolicyVersion": "generated-columns-v1",
            "paletteVersion": "biome-v1",
            "policies": {"ground": "accepted solid"},
        },
    )
    result["manifest"]["region"]["halo"] = {
        "minX": -64,
        "minZ": -64,
        "maxXExclusive": 80,
        "maxZExclusive": 80,
    }
    result["manifest"]["runtime"].update(
        java_version="21.0.8",
        java_vendor="Example JDK",
        contentFingerprints=[
            {
                "id": "mod",
                "canonical_id": "mod",
                "version": "1.0",
                "origin_kind": "PATH",
                "runtime_bytes_available": True,
                "original_artifacts": [
                    {"path": "file:///installation/mod.jar", "sha256": "f" * 64}
                ],
                "runtime_roots": [
                    {"path": "jar:file:///installation/mod.jar!/", "sha256": "1" * 64}
                ],
            }
        ],
    )
    return result


class ComparisonTests(unittest.TestCase):
    def pair(self):
        primary = comparison_bundle()
        control = copy.deepcopy(primary)
        control["manifest"]["runId"] = "control"
        return primary, control

    def test_matching_inputs_expose_actual_column_differences(self):
        primary, control = self.pair()
        control["columns"][0]["groundY"] += 1
        result = analysis.compare_bundles(primary, control)
        self.assertEqual("passed", result["status"])
        self.assertEqual([], result["reasons"])
        self.assertEqual(1, result["differentColumns"]["groundY"])

    def test_structure_setting_mismatch_cannot_pass_a_comparison_check(self):
        primary, control = self.pair()
        control["manifest"]["serverProperties"]["generate-structures"] = False
        result = analysis.compare_bundles(primary, control)
        self.assertEqual("not-comparable", result["status"])
        self.assertTrue(any("structures" in reason for reason in result["reasons"]))
        metrics = analysis.metric_values(
            {"case": "cave", "numericEvidence": {}, "comparison": result}
        )
        self.assertIsNone(metrics["comparison.changedColumns.groundY"])

    def test_player_pack_bytes_and_priority_must_match(self):
        for change in ("bytes", "order"):
            with self.subTest(change=change):
                primary, control = self.pair()
                packs = control["manifest"]["configurationSource"]["packs"]
                if change == "bytes":
                    packs[1]["sha256"] = "2" * 64
                else:
                    packs.reverse()
                result = analysis.compare_bundles(primary, control)
                self.assertEqual("not-comparable", result["status"])
                self.assertTrue(
                    any("player-pack" in reason for reason in result["reasons"])
                )

    def test_explicitly_empty_player_packs_are_known_but_missing_metadata_is_not(self):
        primary, control = self.pair()
        for item in (primary, control):
            item["manifest"]["configurationSource"]["packs"] = []
        self.assertEqual("passed", analysis.compare_bundles(primary, control)["status"])
        del control["manifest"]["configurationSource"]
        self.assertEqual(
            "not-comparable", analysis.compare_bundles(primary, control)["status"]
        )

    def test_dimension_halo_java_and_extraction_policy_must_match(self):
        changes = (
            ("world", "dimension_height", 512),
            ("region", "halo", {"minX": -80}),
            ("runtime", "java_version", "25.0.1"),
            ("runtime", "java_vendor", "Different JDK"),
            ("diagnostics", "extractionPolicyVersion", "generated-columns-v2"),
        )
        for section, field, value in changes:
            with self.subTest(section=section, field=field):
                primary, control = self.pair()
                control["manifest"][section][field] = value
                self.assertEqual(
                    "not-comparable",
                    analysis.compare_bundles(primary, control)["status"],
                )

    def test_relocated_runtime_and_pack_paths_preserve_byte_identity(self):
        primary, control = self.pair()
        entry = control["manifest"]["runtime"]["contentFingerprints"][0]
        entry["original_artifacts"][0]["path"] = "file:///other-machine/mod.jar"
        entry["runtime_roots"][0]["path"] = "jar:file:///other-cache/mod.jar!/"
        for pack in control["manifest"]["configurationSource"]["packs"]:
            pack.update(source="C:/other-checkout/pack", path="runtime/datapacks/pack")
        self.assertEqual("passed", analysis.compare_bundles(primary, control)["status"])

    def test_generated_common_normalization_requires_verified_matching_code(self):
        primary, control = self.pair()
        for index, item in enumerate((primary, control)):
            generated = {
                "id": f"generated_{index}",
                "canonical_id": "terrarium-common-development",
                "version": "1.0",
                "origin_kind": "PATH",
                "runtime_bytes_available": True,
                "normalization_reason": "Verified generated marker and loaded common-code origin",
                "code_resources_sha256": "3" * 64,
                "code_resources_hash_algorithm": "terrarium-code-resources-sha256-v1: verified code/resources",
                "original_artifacts": [{"sha256": str(index) * 64}],
                "runtime_roots": [{"sha256": str(index + 1) * 64}],
            }
            item["manifest"]["runtime"]["contentFingerprints"].append(generated)
        control["manifest"]["runtime"]["contentFingerprints"].reverse()
        self.assertEqual("passed", analysis.compare_bundles(primary, control)["status"])
        generated = control["manifest"]["runtime"]["contentFingerprints"][0]
        generated["code_resources_sha256"] = "4" * 64
        self.assertEqual(
            "not-comparable", analysis.compare_bundles(primary, control)["status"]
        )
        generated["code_resources_sha256"] = "3" * 64
        del generated["normalization_reason"]
        self.assertEqual(
            "not-comparable", analysis.compare_bundles(primary, control)["status"]
        )

    def test_missing_retained_input_metadata_remains_unavailable(self):
        for field in ("serverProperties", "world", "diagnostics"):
            with self.subTest(field=field):
                primary, control = self.pair()
                del primary["manifest"][field]
                del control["manifest"][field]
                result = analysis.compare_bundles(primary, control)
                self.assertEqual("not-comparable", result["status"])
                self.assertTrue(result["reasons"])


class InvestigationTests(unittest.TestCase):
    def test_live_findings_reference_immutable_metadata_after_shutdown(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "manifest.json").write_text('{"status":"incomplete"}')
            self.assertEqual(
                root / "manifest.json", analysis.metadata_path(root, "manifest.json")
            )
            (root / "review-baseline").mkdir()
            baseline = root / "review-baseline/manifest.json"
            baseline.write_text('{"status":"incomplete"}')
            old_hash = analysis.sha256(analysis.metadata_path(root, "manifest.json"))
            (root / "manifest.json").write_text('{"status":"passed"}')
            self.assertEqual(baseline, analysis.metadata_path(root, "manifest.json"))
            self.assertEqual(
                old_hash, analysis.sha256(analysis.metadata_path(root, "manifest.json"))
            )

    def test_negative_coordinate_sequence_and_missing_columns(self):
        b = bundle()
        document = {"columns": b["columns"], "bounds": b["bounds"]}
        self.assertEqual((3, 3), analysis.validate_columns(document, b["bounds"])[1:])
        document["columns"] = b["columns"][:-1]
        with self.assertRaisesRegex(ValueError, "coverage"):
            analysis.validate_columns(document, b["bounds"])

    def test_wrong_order_rejected(self):
        b = bundle()
        b["columns"].reverse()
        with self.assertRaisesRegex(ValueError, "coordinate sequence"):
            analysis.validate_columns(
                {"columns": b["columns"], "bounds": b["bounds"]}, b["bounds"]
            )

    def test_water_interval_vertical_join_preserves_source_counts(self):
        b = bundle()
        b["columns"][4]["fluidIntervals"] = [water(1, 3), water(3, 5, False)]
        components = analysis.fluid_components(b)
        self.assertEqual(1, len(components))
        self.assertEqual(4, components[0]["waterVoxels"])
        self.assertEqual(2, components[0]["sourceWaterVoxels"])
        self.assertEqual(2, components[0]["flowingWaterVoxels"])
        self.assertFalse(components[0]["touchesDiagnosticEdge"])
        self.assertIn("dry-passage", components[0]["boundaryInterpretation"])

    def test_horizontal_diagonal_intervals_do_not_connect(self):
        b = bundle()
        b["columns"][3]["fluidIntervals"] = [water(1, 3)]
        b["columns"][4]["fluidIntervals"] = [water(3, 5)]
        self.assertEqual(2, len(analysis.fluid_components(b)))
        b["columns"][4]["fluidIntervals"] = [water(2, 5)]
        self.assertEqual(1, len(analysis.fluid_components(b)))

    def test_boundary_components_are_unresolved(self):
        b = bundle()
        b["columns"][0]["fluidIntervals"] = [water(1, 3)]
        c = analysis.fluid_components(b)[0]
        self.assertTrue(c["touchesDiagnosticEdge"])
        self.assertIn("unresolved", c["boundaryInterpretation"])

    def test_source_ceiling_is_separate_from_generated_water(self):
        b = bundle()
        b["columns"][4]["fluidIntervals"] = [water(2, 7)]
        b["sources"] = [{"permittedWaterCeilingY": 5} for _ in b["columns"]]
        c = analysis.fluid_components(b)[0]
        self.assertEqual(1, c["ceilingExceedanceCount"])
        self.assertEqual(6, c["ceilingExceedanceLeads"][0]["waterMaxY"])

    def test_surface_connection_is_measured_water_path(self):
        b = bundle()
        b["columns"][3]["waterTopY"] = 4
        b["columns"][3]["fluidIntervals"] = [water(2, 5)]
        b["columns"][4]["fluidIntervals"] = [water(2, 3)]
        self.assertTrue(
            analysis.fluid_components(b)[0][
                "sharesCellAdjacencyWithSelectedSurfaceWater"
            ]
        )

    def test_waterlogged_bridge_is_only_cell_adjacency(self):
        b = bundle()
        for i in (3, 4, 5):
            b["columns"][i]["fluidIntervals"] = [water(2, 4, waterlogged=i == 4)]
        c = analysis.fluid_components(b)[0]
        self.assertEqual(2, c["waterloggedVoxels"])
        self.assertIn("cannot prove a hydraulic path", c["connectivityMeaning"])
        self.assertNotIn("connectedToSelectedSurfaceWater", c)

    def test_missing_ground_never_becomes_zero_relief(self):
        b = bundle()
        for c in b["columns"]:
            c["groundY"] = None
        evidence, gaps, candidate, _ = analysis.coast_analysis(b)
        self.assertEqual({}, evidence["groundStepHistogram"])
        self.assertIsNone(candidate)
        self.assertIsNone(evidence["groundMinusSourceSolidTopRange"])

    def test_comparison_rejects_missing_input_proof(self):
        a, b = bundle(), bundle()
        result = analysis.compare_bundles(a, b)
        self.assertEqual("not-comparable", result["status"])
        self.assertTrue(result["reasons"])

    def test_measured_pose_uses_absolute_negative_coordinate(self):
        b = bundle()
        p = analysis.request_for(b, "review-1", b["columns"][0])
        self.assertEqual({"x": -0.5, "y": 22, "z": -0.5}, p["position"])
        self.assertEqual("example", p["parentRunId"])

    def test_camera_keeps_radius_four_inside_generated_halo(self):
        b = bundle(256, 256)
        b["manifest"]["region"]["halo"] = {
            "minX": -48,
            "minZ": -48,
            "maxXExclusive": 288,
            "maxZExclusive": 288,
        }
        p = analysis.request_for(b, "review-1", b["columns"][0])
        self.assertGreaterEqual(p["position"]["x"] // 16 - 4, -3)
        self.assertGreaterEqual(p["position"]["z"] // 16 - 4, -3)
        self.assertIn("target (-1,10,-1)", p["reason"])

    def test_monuments_deduplicate_and_score_start_chunks_only(self):
        b = bundle(32, 32)

        def start(cx, cz):
            return {
                "id": "minecraft:monument",
                "startChunkX": cx,
                "startChunkZ": cz,
                "bounds": {
                    "minX": cx * 16,
                    "minZ": cz * 16,
                    "maxXInclusive": cx * 16 + 58,
                    "maxZInclusive": cz * 16 + 58,
                },
            }

        document = {
            "starts": [
                start(0, 0),
                start(0, 0),
                start(1, 1),
                start(2, 0),
                start(-1, 0),
            ],
            "eligibilityContext": "sampled biome tags",
        }
        with patch.object(analysis, "read_json", return_value=document):
            evidence, gaps, candidate, scored = analysis.monument_analysis(b)
        self.assertEqual(2, evidence["uniqueMonumentStartsInsideScoredBounds"])
        self.assertEqual(4, evidence["uniqueMonumentStartsInSurveyedHalo"])
        self.assertEqual(2, len(evidence["nearestNeighbors"]))
        self.assertEqual(16, evidence["nearestNeighbors"][0]["nearestDistanceBlocks"])
        self.assertIsNotNone(candidate)

    def test_monument_summary_states_count_coverage_and_sample_limit(self):
        summary = analysis.measured_summary(
            "monuments",
            {
                "uniqueMonumentStartsInsideScoredBounds": 1,
                "sampledEligibleOceanColumns": 512,
                "scoredAreaColumns": 1024,
            },
        )
        self.assertIn("1 unique actual monument", summary)
        self.assertIn("512 columns", summary)
        self.assertIn("50.00%", summary)
        self.assertIn("Fewer than two", summary)
        self.assertIn("remain unverified", summary)

    def test_coast_summary_records_numeric_transition_and_source_limit(self):
        evidence = {
            "largestMeasuredTransitions": [
                {
                    "groundStep": 24,
                    "a": {"x": -17, "z": -8},
                    "b": {"x": -16, "z": -8},
                    "aGroundY": 38,
                    "bGroundY": 62,
                    "chunkBoundary": True,
                    "selectedWaterEdge": True,
                }
            ],
            "sourceSamplingPresent": False,
        }
        summary = analysis.measured_summary("coast", evidence)
        self.assertIn("24 block(s)", summary)
        self.assertIn("(-17,38,-8) to (-16,62,-8)", summary)
        self.assertIn("source references are unavailable", summary)
        self.assertIn("defect attribution remain unverified", summary)

    def test_cave_summary_limits_boundary_and_hydraulic_interpretation(self):
        summary = analysis.measured_summary(
            "cave",
            {
                "waterComponentCount": 211,
                "undergroundWaterComponentCount": 205,
                "undergroundWaterIntervalCount": 999,
                "diagnosticEdgeComponentCount": 17,
            },
        )
        self.assertIn("211 water-bearing-cell", summary)
        self.assertIn("205 with 999 buried-water", summary)
        self.assertIn("17 component(s) touch diagnostic edges", summary)
        self.assertIn("does not prove a hydraulic path", summary)

    def test_empty_ground_does_not_invent_camera_height(self):
        b = bundle()
        b["columns"][0].update(groundY=None, visibleY=None)
        self.assertIsNone(analysis.request_for(b, "review-1", b["columns"][0]))

    def test_cave_request_aims_at_buried_target_y(self):
        b = bundle()
        b["columns"][0]["waterTopY"] = 62
        request = analysis.request_for(b, "review-1", b["columns"][0], -31.5)
        self.assertIn("target (-1,-31.5,-1)", request["reason"])
        self.assertAlmostEqual(-31.5, request["position"]["y"] + 1.62)
        self.assertEqual(0, request["pitch"])
        self.assertEqual({"nightVision": True}, request["presentation"])

    def test_boundary_camera_prefers_room_air_and_faces_separate_measured_water(self):
        b = bundle(15, 15)
        mask = bytearray([1] * 225)
        for v in range(4, 10):
            for u in range(4, 10):
                mask[v * 15 + u] = 0
        target_index = 6 * 15 + 10
        mask[target_index] = 2
        b["columns"][target_index]["fluidIntervals"] = [water(0, 1)]
        mask[16] = 2  # Isolated water must not become the preferred camera cell.
        b["columns"][16]["fluidIntervals"] = [water(0, 1)]
        selected = analysis.select_cave_boundary(b, mask, 0)
        self.assertGreaterEqual(selected["localAirCells5x5"], 20)
        self.assertGreaterEqual(selected["distanceBlocks"], 2)
        self.assertLessEqual(selected["distanceBlocks"], 6)
        self.assertNotEqual(selected["cameraEye"], selected["target"])
        p = selected["cameraPixelBlock"]
        self.assertEqual(0, mask[p["v"] * 15 + p["u"]])
        request = analysis.request_for(
            b, "cave-boundary", b["columns"][target_index], 0.5, selected["cameraEye"]
        )
        self.assertAlmostEqual(0.5, request["position"]["y"] + 1.62)
        self.assertEqual(0, request["pitch"])
        self.assertEqual(-90, request["yaw"])
        self.assertEqual(selected["cameraEye"]["x"], request["position"]["x"])
        self.assertIn("separate measured target", request["reason"])
        b["columns"][target_index]["fluidIntervals"][0]["waterlogged"] = True
        self.assertIsNone(analysis.select_cave_boundary(b, mask, 0))

    def test_full_height_section_finds_air_eye_above_water_and_rejects_solid_roof(self):
        b = bundle(15, 15)
        policy = {"sectionMinY": -4, "sectionMaxYExclusive": 12, "sectionZ": 6}
        mask = bytearray([1] * (15 * 16))
        for row in range(4, 10):
            for u in range(4, 10):
                mask[row * 15 + u] = 0
        water_row, u = 10, 6
        mask[water_row * 15 + u] = 2
        target_column = b["columns"][(6 - b["bounds"]["minZ"]) * 15 + u]
        target_column["fluidIntervals"] = [water(1, 2)]
        selected = analysis.select_section_boundary(b, mask, policy)
        self.assertEqual("vertical-section", selected["viewSource"])
        self.assertGreaterEqual(selected["localAirCells5x5"], 20)
        self.assertEqual(1.5, selected["target"]["y"])
        self.assertGreater(selected["cameraEye"]["y"], selected["target"]["y"])
        request = analysis.request_for(
            b,
            "section-boundary",
            target_column,
            selected["target"]["y"],
            selected["cameraEye"],
        )
        self.assertEqual(90, request["pitch"])
        self.assertAlmostEqual(
            selected["cameraEye"]["y"], request["position"]["y"] + 1.62
        )
        mask[(water_row - 1) * 15 + u] = 1
        self.assertIsNone(analysis.select_section_boundary(b, mask, policy))

    def test_air_chamber_fallback_maximizes_room_without_inventing_water_boundary(self):
        b = bundle(15, 15)
        mask = bytearray([1] * 225)
        for v in range(3, 12):
            for u in range(3, 12):
                mask[v * 15 + u] = 0
        selected = analysis.select_air_chamber(b, mask, 0)
        self.assertEqual(25, selected["localAirCells5x5"])
        self.assertEqual("air-chamber-context", selected["viewKind"])
        self.assertIn("no air/water boundary", selected["linePolicy"])
        p = selected["targetPixelBlock"]
        request = analysis.request_for(
            b,
            "chamber-context",
            b["columns"][p["v"] * 15 + p["u"]],
            selected["target"]["y"],
            selected["cameraEye"],
        )
        self.assertEqual(0, request["pitch"])
        self.assertNotEqual(selected["cameraEye"], selected["target"])

    def test_receipt_requires_same_measured_pose_and_actual_capture(self):
        b = bundle()
        expected = analysis.request_for(b, "finding-2", b["columns"][0])
        with tempfile.TemporaryDirectory() as temp:
            b["root"] = Path(temp)
            directory = b["root"] / "capture-sessions/view-1"
            directory.mkdir(parents=True)
            image = directory / "view.png"
            image.write_bytes(b"test-image-bytes-hashed")
            requested = copy.deepcopy(expected)
            requested.update(requestId="view-1", captureId="view")
            actual = {
                key: copy.deepcopy(expected[key])
                for key in ("position", "yaw", "pitch", "dimension", "width", "height")
            }
            receipt = {
                "parentRunId": "example",
                "status": "passed",
                "terminal": True,
                "imageWriteComplete": True,
                "captureSessionId": "view-1",
                "requestId": "view-1",
                "captureId": "view",
                "requested": requested,
                "actual": actual,
                "imagePath": "capture-sessions/view-1/view.png",
                "sha256": analysis.sha256(image),
            }
            path = directory / "receipt.json"
            path.write_text(json.dumps(receipt), encoding="utf-8")
            self.assertEqual(
                "view-1", analysis.link_receipt(b, path, expected)["requestId"]
            )
            receipt["actual"]["position"]["x"] = 50
            path.write_text(json.dumps(receipt), encoding="utf-8")
            with self.assertRaisesRegex(
                ValueError, "selected measured finding coordinate"
            ):
                analysis.link_receipt(b, path, expected)
            receipt["actual"]["position"]["x"] = expected["position"]["x"]
            receipt["requested"]["position"]["z"] = expected["position"]["z"]
            expected["presentation"] = {"nightVision": True}
            path.write_text(json.dumps(receipt), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Capture presentation differs"):
                analysis.link_receipt(b, path, expected)
            receipt["requested"]["presentation"] = {"nightVision": True}
            receipt["actual"]["nightVision"] = True
            path.write_text(json.dumps(receipt), encoding="utf-8")
            self.assertEqual(
                "view-1", analysis.link_receipt(b, path, expected)["requestId"]
            )
            receipt["actual"]["nightVision"] = False
            path.write_text(json.dumps(receipt), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Actual night vision"):
                analysis.link_receipt(b, path, expected)
            receipt["actual"]["nightVision"] = True
            receipt["actual"]["position"]["x"] = expected["position"]["x"]
            receipt["requested"]["position"]["z"] = 50
            path.write_text(json.dumps(receipt), encoding="utf-8")
            with self.assertRaisesRegex(
                ValueError, "selected measured finding coordinate"
            ):
                analysis.link_receipt(b, path, expected)

    def test_finding_creation_refuses_replacement_and_unsafe_id(self):
        b = bundle()
        with self.assertRaises(ValueError):
            analysis.investigate(b, "coast", "../escape")
        with tempfile.TemporaryDirectory() as temp:
            b["root"] = Path(temp)
            finding, svg = analysis.investigate(b, "coast", "review-1")
            self.assertEqual("observed", finding["status"])
            self.assertEqual("unverified", finding["candidateRegression"]["status"])
            self.assertFalse(finding["candidateRegression"]["eligibleForAutomatedPass"])
            self.assertTrue(finding["candidateRegression"]["setupGaps"])
            self.assertTrue(finding["candidateRegression"]["expectationGaps"])
            self.assertIn("No known-ground transitions", finding["observedSymptom"])
            analysis.publish(b, finding, svg)
            original = (b["root"] / "reviews/review-1.json").read_bytes()
            with self.assertRaises(FileExistsError):
                analysis.publish(b, finding, svg)
            self.assertEqual(
                original, (b["root"] / "reviews/review-1.json").read_bytes()
            )

    def test_report_keeps_attention_visible_and_collapses_completed_optional_details(
        self,
    ):
        statuses = (
            ("results", "World pipeline", "passed"),
            ("expectations", "Declared checks", "not_requested"),
            ("successful-stage", "Completed stage", "passed"),
            ("optional", "Optional diagnostic", "not_requested"),
            ("failure", "Failed stage", "failed"),
            ("missing", "Missing diagnostic", "unavailable"),
            ("warning", "Visibility warning", "needs-review"),
            ("comparison", "Unmatched control", "not-comparable"),
        )
        finding = {
            "findingId": "readable-report",
            "runId": "synthetic",
            "case": "terrain",
            "status": "observed",
            "observedSymptom": "Measured terrain remains separate from acceptance.",
            "components": [
                {
                    "id": identifier,
                    "label": label,
                    "status": status,
                    "explanation": label,
                }
                for identifier, label, status in statuses
            ],
        }
        report = analysis._finding_html(finding)
        overview, details = report.split('<details id="component-details">', 1)
        details = details.split("</details>", 1)[0]
        for label in (
            "World pipeline",
            "Declared checks",
            "Failed stage",
            "Missing diagnostic",
            "Visibility warning",
            "Unmatched control",
        ):
            self.assertIn(f"<th>{label}</th>", overview)
        for label in ("Completed stage", "Optional diagnostic"):
            self.assertNotIn(f"<th>{label}</th>", overview)
            self.assertIn(f"<th>{label}</th>", details)
        self.assertIn("Detailed measurements, inputs and limitations", report)

    def test_public_backend_explains_current_checks_without_claiming_history(self):
        with tempfile.TemporaryDirectory() as directory:
            b = bundle()
            b["root"] = Path(directory)
            expectation = {
                "schemaVersion": 1,
                "description": "Synthetic flat-ground observation",
                "checks": [
                    {
                        "id": "flat",
                        "metric": "coast.maximumGroundStep",
                        "max": 0,
                        "explanation": "This fixture is flat.",
                    }
                ],
            }
            path = b["root"] / "expectations.json"
            path.write_text(json.dumps(expectation))
            base = ["--run", directory, "--finding-id"]
            cases = [
                ("observed", [], 0, "observed"),
                ("unresolved", ["--require-conclusion"], 2, "observed"),
                (
                    "checked",
                    ["--expectations", str(path), "--require-conclusion"],
                    0,
                    "passed",
                ),
            ]
            with (
                patch.object(analysis, "load_bundle", return_value=b),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                for identifier, options, code, status in cases:
                    self.assertEqual(code, analysis.main(base + [identifier] + options))
                    finding = json.loads(
                        (b["root"] / f"reviews/{identifier}.json").read_text()
                    )
                    self.assertEqual(status, finding["status"])
                    self.assertIsNone(finding["issue"])
                    report = (b["root"] / f"reviews/{identifier}.html").read_text()
                    self.assertIn("Declared terrain checks", report)
                    self.assertIn(
                        "Detailed measurements, inputs and limitations", report
                    )
                expectation["checks"][0] = {
                    "id": "step",
                    "metric": "coast.maximumGroundStep",
                    "min": 4,
                    "explanation": "A deliberately failing synthetic check.",
                }
                path.write_text(json.dumps(expectation))
                self.assertEqual(
                    3,
                    analysis.main(
                        base
                        + [
                            "failed",
                            "--expectations",
                            str(path),
                            "--require-conclusion",
                        ]
                    ),
                )
                finding = json.loads((b["root"] / "reviews/failed.json").read_text())
                self.assertEqual("failed", finding["status"])
                self.assertTrue(
                    any(
                        row["id"] == "check:step" and "Measured 0" in row["explanation"]
                        for row in finding["components"]
                    )
                )

    def test_geography_flag_emits_derived_figure_and_keeps_unknown_source_explicit(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            b = bundle()
            b["root"] = Path(directory)
            (b["root"] / "data").mkdir()
            (b["root"] / "data/structures.json").write_text('{"starts": []}')
            with (
                patch.object(analysis, "load_bundle", return_value=b),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(
                    0,
                    analysis.main(
                        [
                            "--run",
                            directory,
                            "--finding-id",
                            "geo",
                            "--geography",
                            "--min-step",
                            "2",
                            "--min-run",
                            "2",
                        ]
                    ),
                )
            finding = json.loads((b["root"] / "reviews/geo.json").read_text())
            self.assertIsNone(
                finding["availableMetrics"]["geography.mappedSeaLevelPlateauColumns"]
            )
            self.assertTrue((b["root"] / "reviews/geo.geography.svg").is_file())
            self.assertIn(
                "geo.geography.svg", (b["root"] / "reviews/geo.html").read_text()
            )


if __name__ == "__main__":
    unittest.main()
