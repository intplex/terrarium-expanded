"""Numeric, deterministic lead selection without network or game producers."""

from pathlib import Path
import contextlib
import io
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "lib"))
from inspect_ranks import MAX_RANK_SAMPLES, rank_source  # noqa: E402


class Source:
    def __init__(self, values, *, width, spacing=1, comparison=False, missing=()):
        height = len(next(iter(values.values()))) // width
        self.index = {"kind": "preview-comparison" if comparison else "preview"}
        self.grid = dict(
            width=width,
            height=height,
            blocksPerPixel=spacing,
            blockBounds=dict(
                minX=-5,
                minZ=-3,
                maxXExclusive=-5 + width * spacing,
                maxZExclusive=-3 + height * spacing,
            ),
        )
        self.fields, self.values, self.missing = (
            dict.fromkeys(values, {}),
            values,
            set(missing),
        )

    def iter_cells(self, bounds=None, fields=None):
        b, s = self.grid["blockBounds"], self.grid["blocksPerPixel"]
        for i in range(self.grid["width"] * self.grid["height"]):
            row, column = divmod(i, self.grid["width"])
            x, z = b["minX"] + column * s, b["minZ"] + row * s
            cell_bounds = dict(
                minX=x,
                minZ=z,
                maxXExclusive=min(b["maxXExclusive"], x + s),
                maxZExclusive=min(b["maxZExclusive"], z + s),
            )
            if bounds is not None and (
                cell_bounds["maxXExclusive"] <= bounds["minX"]
                or cell_bounds["maxZExclusive"] <= bounds["minZ"]
                or cell_bounds["minX"] >= bounds["maxXExclusive"]
                or cell_bounds["minZ"] >= bounds["maxZExclusive"]
            ):
                continue
            yield dict(
                cell=dict(column=column, row=row, blockBounds=cell_bounds),
                sampled=dict(
                    x=min(b["maxXExclusive"] - 1, x + s // 2),
                    z=min(b["maxZExclusive"] - 1, z + s // 2),
                ),
                fields={
                    name: self.values[name][i] if name in self.values else None
                    for name in fields
                },
                validity={
                    name: "unavailable"
                    if name not in self.values
                    else "unobserved"
                    if i in self.missing or self.values[name][i] is None
                    else "valid"
                    for name in fields
                },
                evidence=[dict(path="tile-" + str(column // 2) + ".json")],
            )


class InspectRanksTests(unittest.TestCase):
    def test_hand_computed_water_loss_regions_across_tile_seam_and_gap(self):
        # Rows: LL.L / .L.L. Five losses form sizes 3 and 2, with a gap.
        source = Source(
            {
                "waterPresence": [
                    "wet → dry",
                    "wet → dry",
                    "dry → dry",
                    "wet → dry",
                    "dry → dry",
                    "wet → dry",
                    "dry → wet",
                    "wet → dry",
                ]
            },
            width=4,
            comparison=True,
        )
        result = rank_source(source, "water-loss")
        self.assertEqual([3, 2], [record["score"] for record in result["records"]])
        self.assertEqual(
            [3, 2], [record["sampleCount"] for record in result["records"]]
        )
        self.assertEqual(8, result["records"][0]["denominatorSamples"])
        self.assertEqual(
            dict(minX=-5, minZ=-3, maxXExclusive=-3, maxZExclusive=-1),
            result["records"][0]["blockBounds"],
        )
        self.assertEqual(5, result["metrics"]["rank.selectedSamples"]["value"])
        self.assertEqual(result, rank_source(source, "water-loss"))

    def test_duplicate_scores_sort_by_z_then_x_and_keep_unique_stable_ids(self):
        source = Source(
            {"effectiveSolidTopY": [-7, 0, 7, 0, -7]},
            width=5,
            comparison=True,
        )
        result = rank_source(source, "bed-shift")["records"]
        self.assertEqual([-5, -3, -1], [record["sampled"]["x"] for record in result])
        # A large component must retain evidence for its representative peak,
        # even when the bounded supporting receipt list omits earlier tiles.
        broad = Source(
            {"effectiveSolidTopY": [1] * 39 + [9]}, width=40, comparison=True
        )
        lead = rank_source(broad, "bed-shift")["records"][0]
        self.assertEqual("tile-19.json", lead["evidence"][0]["path"])
        self.assertLessEqual(len(lead["evidence"]), 16)
        self.assertEqual([1, 2, 3], [record["rank"] for record in result])
        self.assertEqual(3, len({record["id"] for record in result}))
        self.assertEqual(
            [-7, 7, -7],
            [record["observations"]["peak"]["deltaBlockY"] for record in result],
        )

    def test_height_steps_use_actual_sample_distance_and_pair_denominator(self):
        source = Source({"effectiveSolidTopY": [10, 18, None, 30]}, width=4, spacing=4)
        result = rank_source(source, "height-step")
        self.assertEqual(1, len(result["records"]))
        lead = result["records"][0]
        self.assertEqual(8, lead["score"])
        self.assertEqual(2, lead["sampleCount"])
        self.assertEqual(1, lead["denominatorPairs"])
        self.assertEqual(4, lead["observations"]["peak"]["distanceBlocks"])
        self.assertEqual(2, lead["observations"]["peak"]["absoluteStepPerBlock"])
        self.assertEqual(4, lead["observations"]["minimumStepBlockY"])

    def test_clipped_coarse_edge_uses_shorter_actual_sample_distance(self):
        source = Source({"effectiveSolidTopY": [0, 0, 6]}, width=3, spacing=4)
        source.grid["blockBounds"]["maxXExclusive"] = 5
        lead = rank_source(source, "height-step")["records"][0]
        self.assertEqual(3, lead["observations"]["peak"]["distanceBlocks"])
        self.assertEqual(2, lead["observations"]["peak"]["absoluteStepPerBlock"])
        self.assertEqual(5, lead["blockBounds"]["maxXExclusive"])

    def test_missing_sample_does_not_join_water_plateaus(self):
        source = Source(
            {"mappedWaterSurfaceY": [62, 62, None, 62, 62, 63, 63]},
            width=7,
        )
        leads = rank_source(source, "water-plateau")["records"]
        self.assertEqual([2, 2, 2], [record["sampleCount"] for record in leads])
        self.assertEqual(
            [62, 62, 63],
            [record["observations"]["peak"]["mappedWaterSurfaceY"] for record in leads],
        )

    def test_ocean_boundary_uses_only_observed_neighbours(self):
        source = Source({"oceanMask": ["land", "ocean", None, "land"]}, width=4)
        result = rank_source(source, "ocean-boundary")
        self.assertEqual([2], [lead["sampleCount"] for lead in result["records"]])
        self.assertEqual(1, result["coverage"]["eligiblePairs"])
        self.assertEqual(1, result["records"][0]["denominatorPairs"])

    def test_directional_biomes_and_ocean_flips_do_not_mix(self):
        source = Source(
            {
                "biomeId": [
                    "minecraft:plains → minecraft:forest",
                    "minecraft:forest → minecraft:plains",
                    "minecraft:plains → minecraft:plains",
                ]
            },
            width=3,
            comparison=True,
        )
        self.assertEqual(2, len(rank_source(source, "biome-transition")["records"]))
        source = Source(
            {"oceanMask": ["land → ocean", "ocean → land"]}, width=2, comparison=True
        )
        self.assertEqual(
            [1, 1],
            [
                record["sampleCount"]
                for record in rank_source(source, "ocean-flip")["records"]
            ],
        )

    def test_unknown_transition_categories_cannot_pass_as_zero_changes(self):
        for name, field, value in (
            ("water-loss", "waterPresence", "unknown → dry"),
            ("ocean-flip", "oceanMask", "water → ocean"),
            ("biome-transition", "biomeId", "unregistered → minecraft:plains"),
        ):
            with self.subTest(rank=name):
                source = Source({field: [value]}, width=1, comparison=True)
                with self.assertRaisesRegex(
                    ValueError, "unsupported transition categories"
                ):
                    rank_source(source, name)

    def test_bounds_restrict_observations_and_comparisons(self):
        source = Source({"effectiveSolidTopY": [1, 7, 20, 10]}, width=4)
        bounds = dict(minX=-4, minZ=-3, maxXExclusive=-2, maxZExclusive=-2)
        result = rank_source(source, "height-step", bounds)
        self.assertEqual(2, result["coverage"]["scannedSamples"])
        self.assertEqual(1, result["coverage"]["eligiblePairs"])
        self.assertEqual(13, result["records"][0]["score"])
        self.assertEqual(bounds, result["records"][0]["blockBounds"])

    def test_empty_or_missing_fields_do_not_supply_zero_defect_metrics(self):
        source = Source({"effectiveSolidTopY": [None, None]}, width=2)
        result = rank_source(source, "height-step")
        self.assertEqual([], result["records"])
        self.assertIsNone(result["metrics"]["rank.maximumScore"]["value"])
        result = rank_source(source, "water-plateau")
        self.assertEqual(["mappedWaterSurfaceY"], result["coverage"]["missingFields"])
        self.assertIsNone(result["metrics"]["rank.regionCount"]["value"])

    def test_wrong_bundle_kind_and_unbounded_scan_are_rejected_before_reading(self):
        source = Source({"effectiveSolidTopY": [1]}, width=1)
        with self.assertRaisesRegex(ValueError, "comparison bundle"):
            rank_source(source, "bed-shift")
        source.grid["width"] = MAX_RANK_SAMPLES + 1
        source.grid["blockBounds"]["maxXExclusive"] = MAX_RANK_SAMPLES + 1
        with patch.object(
            source, "iter_cells", side_effect=AssertionError("must not read")
        ):
            with self.assertRaisesRegex(ValueError, "limit is"):
                rank_source(source, "height-step")

    def test_verified_comparison_reader_integrates_with_numeric_and_directional_ranks(
        self,
    ):
        from inspect_data import load_source
        from test_preview_compare import build_fixture

        with tempfile.TemporaryDirectory() as temporary:
            with contextlib.redirect_stdout(io.StringIO()):
                comparison = build_fixture(Path(temporary) / "case")
            source = load_source(comparison)
            bed = rank_source(source, "bed-shift")
            self.assertEqual([5, 2], [row["score"] for row in bed["records"]])
            self.assertEqual([2, 1], [row["sampleCount"] for row in bed["records"]])
            self.assertEqual(4, bed["coverage"]["eligibleSamples"])
            losses = rank_source(source, "water-loss")["records"]
            self.assertEqual(1, len(losses))
            self.assertEqual(dict(x=-1, z=-1), losses[0]["sampled"])
            self.assertEqual(
                dict(before="wet", after="dry"), losses[0]["observations"]["peak"]
            )


if __name__ == "__main__":
    unittest.main()
