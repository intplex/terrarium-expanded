"""Explicit units, sample support and comparator validation for agent checks."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / "lib"))
from outcomes import conclusion_exit_code, evaluate_expectations  # noqa: E402


class InspectOutcomeTests(unittest.TestCase):
    def setUp(self):
        self.metrics = {
            "field.terrainY.maximum": dict(value=7, units="block-y", supportSamples=4)
        }
        self.document = dict(
            schemaVersion=1,
            description="Check selected terrain support.",
            checks=[
                dict(
                    id="height",
                    metric="field.terrainY.maximum",
                    max=7,
                    units="block-y",
                    minSamples=4,
                    explanation="The measured peak must respect the chosen bound.",
                )
            ],
        )

    def evaluate(self, document=None, metrics=None):
        return evaluate_expectations(
            document or self.document, metrics=metrics or self.metrics
        )

    def test_inclusive_checks_and_shared_exit_policy(self):
        result = self.evaluate()
        self.assertEqual("passed", result["status"])
        self.assertEqual(0, conclusion_exit_code(result, True))
        self.document["checks"][0]["max"] = 6
        result = self.evaluate()
        self.assertEqual("failed", result["status"])
        self.assertEqual(3, conclusion_exit_code(result, True))
        self.assertEqual(0, conclusion_exit_code(result, False))

    def test_unknown_units_comparators_metrics_and_sample_limits_reject(self):
        for edit in (
            dict(units="metres"),
            dict(op=">="),
            dict(metric="invented"),
            dict(minSamples=0),
            dict(minSamples=True),
            dict(minSamples=16777217),
        ):
            with self.subTest(edit=edit):
                document = deepcopy(self.document)
                document["checks"][0].update(edit)
                with self.assertRaises(ValueError):
                    self.evaluate(document)

    def test_missing_support_and_uncontrolled_metrics_cannot_pass(self):
        for edit in (
            dict(value=None),
            dict(supportSamples=0),
            dict(supportSamples=3),
            dict(supported=False),
        ):
            with self.subTest(edit=edit):
                metrics = deepcopy(self.metrics)
                metrics["field.terrainY.maximum"].update(edit)
                result = self.evaluate(metrics=metrics)
                self.assertEqual("incomplete", result["status"])
                self.assertEqual(2, conclusion_exit_code(result, True))

    def test_no_check_exit_is_unresolved(self):
        self.assertEqual(2, conclusion_exit_code(dict(status="not_requested"), True))


if __name__ == "__main__":
    unittest.main()
