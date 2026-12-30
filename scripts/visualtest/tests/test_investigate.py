"""Investigation evidence, finding publication and command integration."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import visualtest.analysis.investigate as analysis
from visualtest.analysis.investigation import bundle as bundle_reader
from visualtest.analysis.investigation import (
    comparison,
    presentation,
    surface,
)
from visualtest.tests.support.investigation import bundle


class InvestigationTests(unittest.TestCase):
    def test_live_findings_reference_immutable_metadata_after_shutdown(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "manifest.json").write_text('{"status":"incomplete"}')
            self.assertEqual(
                root / "manifest.json",
                bundle_reader.metadata_path(root, "manifest.json"),
            )
            (root / "review-baseline").mkdir()
            baseline = root / "review-baseline/manifest.json"
            baseline.write_text('{"status":"incomplete"}')
            old_hash = bundle_reader.sha256(
                bundle_reader.metadata_path(root, "manifest.json")
            )
            (root / "manifest.json").write_text('{"status":"passed"}')
            self.assertEqual(
                baseline, bundle_reader.metadata_path(root, "manifest.json")
            )
            self.assertEqual(
                old_hash,
                bundle_reader.sha256(
                    bundle_reader.metadata_path(root, "manifest.json")
                ),
            )

    def test_negative_coordinate_sequence_and_missing_columns(self):
        b = bundle()
        document = {"columns": b["columns"], "bounds": b["bounds"]}
        self.assertEqual(
            (3, 3), bundle_reader.validate_columns(document, b["bounds"])[1:]
        )
        document["columns"] = b["columns"][:-1]
        with self.assertRaisesRegex(ValueError, "coverage"):
            bundle_reader.validate_columns(document, b["bounds"])

    def test_wrong_order_rejected(self):
        b = bundle()
        b["columns"].reverse()
        with self.assertRaisesRegex(ValueError, "coordinate sequence"):
            bundle_reader.validate_columns(
                {"columns": b["columns"], "bounds": b["bounds"]}, b["bounds"]
            )

    def test_missing_ground_never_becomes_zero_relief(self):
        b = bundle()
        for c in b["columns"]:
            c["groundY"] = None
        evidence, gaps, candidate, _ = surface.coast_analysis(b)
        self.assertEqual({}, evidence["groundStepHistogram"])
        self.assertIsNone(candidate)
        self.assertIsNone(evidence["groundMinusSourceSolidTopRange"])

    def test_comparison_rejects_missing_input_proof(self):
        a, b = bundle(), bundle()
        result = comparison.compare_bundles(a, b)
        self.assertEqual("not-comparable", result["status"])
        self.assertTrue(result["reasons"])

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
        with patch.object(surface, "read_json", return_value=document):
            evidence, gaps, candidate, scored = surface.monument_analysis(b)
        self.assertEqual(2, evidence["uniqueMonumentStartsInsideScoredBounds"])
        self.assertEqual(4, evidence["uniqueMonumentStartsInSurveyedHalo"])
        self.assertEqual(2, len(evidence["nearestNeighbors"]))
        self.assertEqual(16, evidence["nearestNeighbors"][0]["nearestDistanceBlocks"])
        self.assertIsNotNone(candidate)

    def test_monument_summary_states_count_coverage_and_sample_limit(self):
        summary = presentation.measured_summary(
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
        summary = presentation.measured_summary("coast", evidence)
        self.assertIn("24 block(s)", summary)
        self.assertIn("(-17,38,-8) to (-16,62,-8)", summary)
        self.assertIn("source references are unavailable", summary)
        self.assertIn("defect attribution remain unverified", summary)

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
            presentation.publish(b, finding, svg)
            original = (b["root"] / "reviews/review-1.json").read_bytes()
            with self.assertRaises(FileExistsError):
                presentation.publish(b, finding, svg)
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
        report = presentation._finding_html(finding)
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
