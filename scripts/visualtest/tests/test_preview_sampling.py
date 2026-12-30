"""Selection percentages are frozen inputs, never tied to map display resolution."""

import math
import unittest

from visualtest.previews.regional.planning import load_regional_plan
from visualtest.previews.sampling import (
    expected_chunk_visits,
    sample_percent,
    selection_options,
)
from visualtest.tests.support.regional import RegionalCase, bounds


class SelectionOptionTests(unittest.TestCase):
    def test_accepts_full_and_fractional_percentage_and_signed_world_seed(self):
        self.assertEqual(
            {"samplePercent": 12.5, "samplingSeed": "-17"},
            selection_options(12.5, "-17"),
        )
        self.assertEqual(100.0, sample_percent(100))
        self.assertEqual(0.01, sample_percent(0.01))

    def test_rejects_zero_nonfinite_and_non_numeric_percentages(self):
        for value in (0, -1, 100.01, math.nan, math.inf, True, "10", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                sample_percent(value)

    def test_only_empty_selected_chunks_can_be_skipped(self):
        area = bounds(0, 0, 16, 16)
        self.assertEqual(1.0, expected_chunk_visits(area, 100))
        self.assertAlmostEqual(1 - 0.99**256, expected_chunk_visits(area, 1))
        self.assertGreater(expected_chunk_visits(area, 50), 0.999999)
        self.assertLess(expected_chunk_visits(area, 0.1), 0.23)
        self.assertAlmostEqual(0.04, expected_chunk_visits(bounds(-1, -1, 1, 1), 1))


class FrozenSelectionPlanTests(RegionalCase):
    def test_percentage_changes_observations_not_the_native_block_grid(self):
        full = self.plan("full", spacing=32, sample_percent=100)
        sampled = self.plan("sampled", spacing=32, sample_percent=5)
        self.assertEqual(full["globalGrid"], sampled["globalGrid"])
        self.assertEqual(full["tiles"], sampled["tiles"])
        self.assertEqual(
            "world-coordinate-chunk-bernoulli-v1", sampled["samplingPolicy"]
        )
        self.assertEqual(self.document["seed"], sampled["samplingSeed"])
        self.assertEqual(sampled, load_regional_plan(self.root / "sampled"))
        self.assertEqual(
            full["cost"]["retainedSamples"] / 20,
            sampled["cost"]["expectedSelectedColumns"],
        )

    def test_invalid_percentage_does_not_create_an_output(self):
        for index, value in enumerate((0, -1, 101, math.nan, True)):
            name = f"invalid-selection-{index}"
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.plan(name, sample_percent=value)
            self.assertFalse((self.root / name).exists())


if __name__ == "__main__":
    unittest.main()
