"""Semantic outcome contracts; synthetic observations never certify terrain."""

import copy
import gzip
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "visualtest_outcomes", Path(__file__).resolve().parents[1] / "lib/outcomes.py"
)
outcomes = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(outcomes)


def coast_finding():
    return {
        "case": "coast",
        "observedSymptom": "An eight-block adjacent ground step was measured.",
        "numericEvidence": {
            "groundStepHistogram": {"0": 12, "8": 4},
            "selectedWaterColumns": 16,
        },
        "comparison": None,
        "supportingCapture": None,
    }


def expectation(metric="coast.maximumGroundStep", **limits):
    return {
        "schemaVersion": 1,
        "description": "Check a declared synthetic terrain expectation.",
        "checks": [
            {
                "id": "selected-measurement",
                "metric": metric,
                "explanation": "The selected measured value must meet this bound.",
                **(limits or {"max": 8}),
            }
        ],
    }


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.bundle = {"root": self.root, "manifest": {"runId": "sample-run"}}

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    @staticmethod
    def rows(finding):
        return {row["id"]: row for row in finding["components"]}

    def producer(self, status="passed", launcher="success"):
        self.write("results.json", {"runId": "sample-run", "status": status})
        self.write("launch-status.json", {"run_id": "sample-run", "status": launcher})

    def test_failed_pipeline_does_not_erase_measurements_or_certify_history(self):
        self.producer("failed", "failed")
        original = (self.root / "results.json").read_bytes()
        finding = outcomes.explain_finding(self.bundle, coast_finding())
        rows = self.rows(finding)
        self.assertEqual("failed", rows["results"]["status"])
        self.assertEqual("failed", rows["launch-status"]["status"])
        self.assertEqual("complete", rows["measurements"]["status"])
        self.assertIn("eight-block", rows["measurements"]["explanation"])
        self.assertEqual("unknown", rows["historical"]["status"])
        self.assertEqual("not_established", rows["cause"]["status"])
        self.assertEqual("observed", finding["status"])
        self.assertEqual(original, (self.root / "results.json").read_bytes())

    def test_terrain_failure_keeps_successful_pipeline_components(self):
        self.producer()
        finding = outcomes.explain_finding(
            self.bundle, coast_finding(), expectation(max=4)
        )
        rows = self.rows(finding)
        self.assertEqual("passed", rows["results"]["status"])
        self.assertEqual("success", rows["launch-status"]["status"])
        self.assertEqual("failed", finding["status"])
        self.assertEqual("terrain-expectation", finding["failureCategory"])
        self.assertEqual("failed", rows["check:selected-measurement"]["status"])
        self.assertIn("Measured 8", rows["check:selected-measurement"]["explanation"])
        self.assertEqual("unknown", rows["historical"]["status"])

    def test_passing_terrain_check_cannot_relabel_failed_producer(self):
        self.producer("failed", "failed")
        finding = outcomes.explain_finding(
            self.bundle, coast_finding(), expectation(min=8, max=8)
        )
        rows = self.rows(finding)
        self.assertEqual("passed", finding["expectationEvaluation"]["status"])
        self.assertEqual("failed", rows["results"]["status"])
        self.assertEqual("failed", rows["launch-status"]["status"])
        self.assertEqual("unknown", rows["historical"]["status"])
        self.assertEqual("not_established", rows["cause"]["status"])

    def test_missing_outcomes_and_optional_diagnostics_stay_explicit(self):
        finding = outcomes.explain_finding(self.bundle, coast_finding())
        rows = self.rows(finding)
        self.assertEqual("unknown", rows["results"]["status"])
        self.assertEqual("unknown", rows["launch-status"]["status"])
        self.assertEqual("not_requested", rows["geography"]["status"])
        self.assertEqual("not_requested", rows["provenance"]["status"])
        self.assertEqual("not_requested", rows["comparison"]["status"])
        self.assertEqual("not_linked", rows["capture"]["status"])
        self.assertEqual("not_requested", rows["expectations"]["status"])
        self.assertTrue(all(row["explanation"].strip() for row in rows.values()))

    def test_other_run_outcome_cannot_be_attached_to_this_finding(self):
        for name, identity in (
            ("results.json", "runId"),
            ("launch-status.json", "run_id"),
        ):
            with self.subTest(name=name):
                self.write(name, {identity: "different-run", "status": "passed"})
                with self.assertRaisesRegex(ValueError, "identity"):
                    outcomes.explain_finding(self.bundle, coast_finding())
                (self.root / name).unlink()

    def test_stage_failure_and_observed_assertion_have_readable_reasons(self):
        self.write(
            "results.json",
            {
                "runId": "sample-run",
                "status": "failed",
                "stages": [
                    {
                        "id": "map-render",
                        "status": "failed",
                        "message": "Renderer disconnected before the final tile.",
                    }
                ],
                "assertions": [
                    {
                        "id": "full-chunks",
                        "status": "failed",
                        "expected": 400,
                        "observed": 399,
                    }
                ],
            },
        )
        rows = self.rows(outcomes.explain_finding(self.bundle, coast_finding()))
        self.assertEqual("failed", rows["stage:map-render"]["status"])
        self.assertIn("disconnected", rows["stage:map-render"]["explanation"])
        self.assertIn("400", rows["assertion:full-chunks"]["explanation"])
        self.assertIn("399", rows["assertion:full-chunks"]["explanation"])

    def test_caves_disabled_is_an_explicit_unsuitable_scene(self):
        self.write(
            "data/investigation-inputs.json", {"worldgenToggles": {"caves": False}}
        )
        finding = coast_finding()
        finding["case"] = "cave"
        rows = self.rows(outcomes.explain_finding(self.bundle, finding))
        self.assertEqual("unsuitable", rows["cave_scope"]["status"])
        self.assertIn("disabled", rows["cave_scope"]["explanation"])

    def test_declared_bounds_are_inclusive_and_explain_failure(self):
        for bounds, expected in (
            ({"min": 8, "max": 8}, "passed"),
            ({"min": 9}, "failed"),
            ({"max": 7}, "failed"),
        ):
            with self.subTest(bounds=bounds):
                result = outcomes.evaluate_expectations(
                    expectation(**bounds), coast_finding()
                )
                self.assertEqual(expected, result["status"])
                self.assertEqual(8, result["checks"][0]["observed"])
                self.assertIn("Measured 8", result["checks"][0]["reason"])

    def test_empty_height_sample_is_unavailable_rather_than_a_zero_step_pass(self):
        finding = coast_finding()
        finding["numericEvidence"]["groundStepHistogram"] = {}
        result = outcomes.evaluate_expectations(expectation(max=0), finding)
        self.assertEqual("incomplete", result["status"])
        self.assertEqual("unavailable", result["checks"][0]["status"])
        self.assertIsNone(result["checks"][0]["observed"])

    def test_incomparable_control_cannot_pass_a_zero_difference_check(self):
        for comparison in (
            None,
            {"status": "not-comparable", "differentColumns": {"groundY": 0}},
        ):
            finding = coast_finding()
            finding["comparison"] = comparison
            result = outcomes.evaluate_expectations(
                expectation("comparison.changedColumns.groundY", max=0), finding
            )
            self.assertEqual("incomplete", result["status"])
            self.assertEqual("unavailable", result["checks"][0]["status"])
        finding["comparison"] = {"status": "passed", "differentColumns": {"groundY": 0}}
        self.assertEqual(
            "passed",
            outcomes.evaluate_expectations(
                expectation("comparison.changedColumns.groundY", max=0), finding
            )["status"],
        )

    def test_unavailable_shoreline_measurement_does_not_pass_as_zero_offshore_land(
        self,
    ):
        finding = coast_finding()
        finding["geography"] = {"metrics": {"dryOffshoreColumns": None}}
        result = outcomes.evaluate_expectations(
            expectation("geography.dryOffshoreColumns", max=0), finding
        )
        self.assertEqual("incomplete", result["status"])
        self.assertEqual("unavailable", result["checks"][0]["status"])

    def test_failed_check_remains_failed_with_another_unavailable_check(self):
        document = expectation(max=4)
        second = expectation("comparison.changedColumns.groundY", max=0)["checks"][0]
        second["id"] = "control-differences"
        document["checks"].append(second)
        result = outcomes.evaluate_expectations(document, coast_finding())
        self.assertEqual("failed", result["status"])
        self.assertEqual(
            ["failed", "unavailable"], [check["status"] for check in result["checks"]]
        )

    def test_unobserved_geographic_population_cannot_certify_absence(self):
        finding = coast_finding()
        finding["geography"] = {
            "metrics": {
                "measuredGroundPairs": 0,
                "unmaskedGroundColumns": 0,
                "longDiscontinuityRuns": 0,
                "longestDiscontinuityBlocks": 0,
                "mappedSeaLevelPlateauColumns": 0,
                "mappedSeaLevelPlateauDryColumns": 0,
                "referenceOffshoreColumns": 0,
                "dryOffshoreColumns": 0,
            },
            "shorelineClasses": ["outside-coverage", "uncertain"],
        }
        for metric in (
            "longDiscontinuityRuns",
            "longestDiscontinuityBlocks",
            "mappedSeaLevelPlateauColumns",
            "mappedSeaLevelPlateauDryColumns",
            "dryOffshoreColumns",
            "referenceOffshoreColumns",
        ):
            with self.subTest(metric=metric):
                result = outcomes.evaluate_expectations(
                    expectation("geography." + metric, max=0), finding
                )
                self.assertEqual("incomplete", result["status"])
                self.assertIsNone(result["checks"][0]["observed"])

    def test_measured_population_can_establish_no_qualifying_discontinuities(self):
        finding = coast_finding()
        finding["geography"] = {
            "metrics": {
                "measuredGroundPairs": 24,
                "unmaskedGroundColumns": 16,
                "longDiscontinuityRuns": 0,
                "referenceOffshoreColumns": 8,
                "dryOffshoreColumns": 0,
            }
        }
        for metric in ("longDiscontinuityRuns", "dryOffshoreColumns"):
            self.assertEqual(
                "passed",
                outcomes.evaluate_expectations(
                    expectation("geography." + metric, max=0), finding
                )["status"],
            )

    def test_unknown_metrics_and_expressions_are_never_executed(self):
        for metric in (
            "coast.typo",
            "__import__('os').system('anything')",
            "coast.maximumGroundStep + 1",
            "geography.dryOffshoreColumns",
        ):
            with self.subTest(metric=metric):
                with patch(
                    "builtins.eval",
                    side_effect=AssertionError("No expression evaluation"),
                ):
                    with self.assertRaisesRegex(
                        ValueError, "Unknown or disabled metric"
                    ):
                        outcomes.evaluate_expectations(
                            expectation(metric, max=0), coast_finding()
                        )

    def test_non_numeric_and_nonfinite_measurements_are_rejected(self):
        for value in (True, "8", float("nan"), float("inf"), -float("inf")):
            with self.subTest(value=value):
                finding = coast_finding()
                finding["numericEvidence"]["selectedWaterColumns"] = value
                with self.assertRaisesRegex(ValueError, "finite numeric measurement"):
                    outcomes.evaluate_expectations(
                        expectation("coast.selectedWaterColumns", min=0), finding
                    )

    def test_invalid_documents_reject_unknown_schema_fields_and_empty_checks(self):
        for document in (
            None,
            [],
            {},
            {**expectation(), "schemaVersion": 2},
            {**expectation(), "description": " "},
            {**expectation(), "checks": []},
            {**expectation(), "checks": "not a list"},
            {**expectation(), "checks": [expectation()["checks"][0]] * 65},
            {**expectation(), "eval": "anything"},
        ):
            with self.subTest(document=document):
                with self.assertRaises(ValueError):
                    outcomes.evaluate_expectations(document, coast_finding())

    def test_invalid_check_bounds_ids_and_fields_are_rejected(self):
        patches = (
            {"min": 9, "max": 8},
            {"min": float("nan")},
            {"max": float("inf")},
            {"max": True},
            {"max": "8"},
            {"explanation": " "},
            {"id": "Upper"},
            {"id": "../escape"},
            {"id": ""},
            {"id": "x" * 81},
            {"expression": "1"},
        )
        for changes in patches:
            with self.subTest(changes=changes):
                document = expectation()
                document["checks"][0].update(changes)
                with self.assertRaises(ValueError):
                    outcomes.evaluate_expectations(document, coast_finding())
        document = expectation()
        document["checks"][0].pop("max")
        with self.assertRaises(ValueError):
            outcomes.evaluate_expectations(document, coast_finding())

    def test_duplicate_ids_are_rejected_before_becoming_ambiguous_report_rows(self):
        document = expectation()
        document["checks"].append(copy.deepcopy(document["checks"][0]))
        with self.assertRaisesRegex(ValueError, "unique"):
            outcomes.evaluate_expectations(document, coast_finding())

    def test_boolean_schema_version_is_not_integer_schema_one(self):
        document = expectation()
        document["schemaVersion"] = True
        with self.assertRaises(ValueError):
            outcomes.evaluate_expectations(document, coast_finding())

    def test_metric_name_requires_a_string_not_a_list_or_object(self):
        for metric in ([], {}, 42, None):
            document = expectation()
            document["checks"][0]["metric"] = metric
            with self.subTest(metric=metric):
                with self.assertRaises(ValueError):
                    outcomes.evaluate_expectations(document, coast_finding())

    def test_source_file_presence_does_not_hide_failed_replays(self):
        path = self.root / "data/source-provenance.json.gz"
        path.parent.mkdir(parents=True)
        with gzip.open(path, "wt", encoding="utf-8") as stream:
            json.dump(
                {
                    "schemaVersion": 1,
                    "phase": "post-generation-production-replay",
                    "status": "failed",
                    "completedSamples": 0,
                    "failedSamples": 10,
                },
                stream,
            )
        finding = outcomes.explain_finding(self.bundle, coast_finding())
        row = self.rows(finding)["provenance"]
        self.assertEqual("failed", row["status"])
        self.assertIn("10", row["explanation"])


if __name__ == "__main__":
    unittest.main()
