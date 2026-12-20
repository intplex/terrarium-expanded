"""Arithmetic boundaries and topology that can change comparison conclusions."""

from array import array
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / "lib"))
from preview_compare import (
    ComparisonBundle,
    _Accumulator,
    changed_regions,
    compare_bundles,
)  # noqa: E402


def grid(width=3, height=3, spacing=1):
    return dict(
        width=width,
        height=height,
        blocksPerPixel=spacing,
        blockBounds=dict(
            minX=-5,
            minZ=-3,
            maxXExclusive=-5 + width * spacing - (1 if spacing > 1 else 0),
            maxZExclusive=-3 + height * spacing,
        ),
        anchorX=-5,
        anchorZ=-3,
        sampleRule="clamped-cell-centre-v1",
        rowOrder="z-south-x-east",
        zoom=10,
        projection="earth-web-mercator-v1",
    )


class ComparisonMathTests(unittest.TestCase):
    def test_full_signed_int32_difference_keeps_direction_and_exact_magnitude(self):
        forward, reverse = (
            _Accumulator("terrainY", True),
            _Accumulator("terrainY", True),
        )
        point = dict(column=0, row=0, x=-5, z=-3)
        forward.add(-(1 << 31), (1 << 31) - 1, 1, 1, point)
        reverse.add((1 << 31) - 1, -(1 << 31), 1, 1, point)
        self.assertEqual([4294967295], list(forward.values))
        self.assertEqual([-4294967295], list(reverse.values))
        self.assertEqual(
            forward.summary()["meanAbsoluteChange"],
            reverse.summary()["meanAbsoluteChange"],
        )
        self.assertEqual(4294967295, forward.summary()["absolutePercentiles"]["p99"])

    def test_no_pairs_has_null_statistics_and_no_fabricated_zero_average(self):
        parent = ComparisonBundle(Path("unused"), {}, (), grid(2, 2, 4))
        fields, planes, validity, regions = compare_bundles(parent, parent)
        self.assertEqual(0, fields["terrainY"]["validPairs"])
        self.assertEqual(4, fields["terrainY"]["excludedSamples"])
        self.assertIsNone(fields["terrainY"]["signedMean"])
        self.assertIsNone(fields["terrainY"]["meanAbsoluteChange"])
        self.assertIsNone(fields["terrainY"]["changeFraction"])
        self.assertEqual([0] * 4, list(validity["terrainY"]))
        self.assertEqual([], regions["terrainY"])
        self.assertEqual([], planes["waterPresence"]["dictionary"])
        self.assertEqual(
            [{"before": "missing", "after": "missing", "count": 4}],
            fields["coverage"]["transitions"],
        )

    def test_diagonal_samples_stay_separate_and_ranking_is_stable_on_reversal(self):
        plane = dict(values=array("q", [2, 0, 0, 0, -5, 0, 0, 0, 2]), kind="numeric")
        first = changed_regions("terrainY", plane, [1] * 9, grid())
        reverse = changed_regions(
            "terrainY",
            {**plane, "values": [-v for v in plane["values"]]},
            [1] * 9,
            grid(),
        )
        self.assertEqual(3, len(first))
        self.assertEqual([1, 0, 2], [v["representative"]["row"] for v in first])
        self.assertEqual([v["id"] for v in first], [v["id"] for v in reverse])
        self.assertEqual(-5, first[0]["peak"]["value"])

    def test_missing_bridge_never_connects_regions_and_clipped_cell_bounds_are_exact(
        self,
    ):
        shape = grid(3, 1, 4)
        plane = dict(values=[1, 999, 1], kind="numeric")
        regions = changed_regions("terrainY", plane, [1, 0, 1], shape)
        self.assertEqual(2, len(regions))
        self.assertEqual(
            [[-3, -1], [5, -1]],
            [[r["representative"]["x"], r["representative"]["z"]] for r in regions],
        )
        self.assertEqual(6, regions[-1]["blockBounds"]["maxXExclusive"])
        self.assertEqual([2, 0, 1, 1], regions[-1]["sampleWindow"])

    def test_inapplicable_head_is_excluded_even_with_nonzero_payload(self):
        field = _Accumulator("mappedWaterSurfaceY", True)
        point = dict(column=0, row=0, x=-5, z=-3)
        field.add(500, 1000, 2, 1, point)
        field.add(0, 1000, 0, 1, point)
        summary = field.summary()
        self.assertEqual(0, summary["validPairs"])
        self.assertEqual(0, summary["changedSamples"])
        self.assertEqual(1, summary["coverage"]["recovered"])
        self.assertEqual([2, 0], list(field.validity))


if __name__ == "__main__":
    unittest.main()
