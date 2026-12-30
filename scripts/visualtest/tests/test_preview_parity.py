"""PreviewParityModelTests."""

import gzip
import json
import unittest
from copy import deepcopy

from visualtest.tests.support.parity_case import ParityCase
from visualtest.tests.support.parity_fixture import parity_fixture, rewrite_run
from visualtest.tests.support.parity_model import frozen_column, observed_column
from visualtest.tests.test_preview import (
    write_json,
)


class PreviewParityModelTests(ParityCase):
    def test_entire_grid_and_selected_spacing_eight_match_exactly(self):
        for spacing, expected in ((1, 297), (8, 10)):
            with self.subTest(spacing=spacing):
                pair = parity_fixture(
                    self.root / ("case-" + str(spacing)), spacing=spacing
                )
                record = self.assert_pass(
                    self.compare(pair, "parity-" + str(spacing)), expected
                )
                self.assertEqual(0, record["model"]["missing"])
                self.assertEqual(0, record["model"]["degraded"])

    def test_one_changed_bed_retains_location_and_both_values(self):
        pair = parity_fixture(self.root / "case")
        selected = next(
            row for row in pair.source["columns"] if (row["x"], row["z"]) == (-16, -16)
        )
        selected["effectiveSolidTopY"] += 1
        rewrite_run(pair)
        code, record, output = self.compare(pair)
        self.assertEqual(3, code, json.dumps(record, indent=2))
        self.assertEqual(1, record["model"]["mismatched"])
        self.assertEqual(
            1, record["model"]["fields"]["effectiveSolidTopY"]["mismatched"]
        )
        with gzip.open(
            output / record["mismatches"]["path"], "rt", encoding="utf-8"
        ) as stream:
            mismatches = [json.loads(line) for line in stream]
        self.assertEqual(1, len(mismatches))
        self.assertEqual((-16, -16), (mismatches[0]["x"], mismatches[0]["z"]))
        values = mismatches[0]["fields"]["effectiveSolidTopY"]
        self.assertEqual(58, values["preview"]["value"])
        self.assertEqual(59, values["reference"]["value"])

    def test_dropped_source_row_is_incomplete(self):
        pair = parity_fixture(self.root / "case")
        pair.source["columns"].pop(0)
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertEqual(1, record["model"]["missing"])
        self.assertNotEqual("passed", record["status"])

    def test_cover_only_change_keeps_model_parity(self):
        pair = parity_fixture(self.root / "case")
        selected = next(row for row in pair.columns["columns"] if row["x"] == 8)
        selected.update(
            visibleY=97, visibleBlockId="minecraft:oak_leaves", treeCover=True
        )
        rewrite_run(pair)
        self.assert_pass(self.compare(pair), 297)

    def test_no_source_rows_cannot_pass(self):
        pair = parity_fixture(self.root / "case")
        pair.source["columns"] = []
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertEqual(0, record["model"]["matched"])

    def test_nullable_fields_omitted_by_gson_remain_inapplicable(self):
        pair = parity_fixture(self.root / "case")
        for row in pair.source["columns"]:
            for field in ("inlandWaterY", "mappedWaterSurfaceY"):
                if row[field] is None:
                    del row[field]
        rewrite_run(pair)
        self.assert_pass(self.compare(pair), 297)

    def test_row_order_does_not_replace_exact_coordinate_matching(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        pair.source["columns"].reverse()
        pair.columns["columns"] = (
            pair.columns["columns"][::2] + pair.columns["columns"][1::2]
        )
        rewrite_run(pair)
        self.assert_pass(self.compare(pair), 10)

    def test_applicable_and_inapplicable_water_are_different(self):
        pair = parity_fixture(self.root / "case")
        selected = next(
            row for row in pair.source["columns"] if row["waterBodyKind"] == "LAKE"
        )
        selected["inlandWaterY"] = None
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(3, code, json.dumps(record, indent=2))
        self.assertEqual(1, record["model"]["fields"]["inlandWaterY"]["mismatched"])

    def test_missing_nonnullable_field_is_unknown(self):
        pair = parity_fixture(self.root / "case")
        del pair.source["columns"][0]["terrainY"]
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertGreater(record["model"]["missing"], 0)

    def test_duplicate_source_coordinate_rejects(self):
        pair = parity_fixture(self.root / "case")
        pair.source["columns"].append(deepcopy(pair.source["columns"][0]))
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(1, code, json.dumps(record, indent=2))

    def test_source_booleans_require_json_booleans(self):
        for field in ("oceanMask", "inlandWaterInterior", "waterDataComplete"):
            with self.subTest(field=field):
                pair = parity_fixture(self.root / field)
                pair.source["columns"][0][field] = 1
                rewrite_run(pair)
                code, record, _ = self.compare(pair, "parity-" + field)
                self.assertEqual(1, code, json.dumps(record, indent=2))

    def test_placement_boolean_type_errors_are_invalid(self):
        for field in ("unknownGround", "treeCover"):
            with self.subTest(field=field):
                pair = parity_fixture(self.root / field)
                pair.columns["columns"][0][field] = 1
                rewrite_run(pair)
                code, record, _ = self.compare(pair, "parity-" + field)
                self.assertEqual(1, code, json.dumps(record, indent=2))

    def test_diagnostic_subset_scores_only_retained_points_inside_overlap(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        subset = dict(minX=-16, minZ=-16, maxXExclusive=1, maxZExclusive=-11)
        for document in (pair.source, pair.columns):
            document["bounds"] = subset
            document["columns"] = [
                row
                for row in document["columns"]
                if subset["minX"] <= row["x"] < subset["maxXExclusive"]
                and subset["minZ"] <= row["z"] < subset["maxZExclusive"]
            ]
        pair.manifest["region"]["interior"] = subset
        write_json(pair.run / "manifest.json", pair.manifest)
        rewrite_run(pair)
        record = self.assert_pass(self.compare(pair), 6)
        self.assertEqual(4, record["support"]["previewSamplesOutsideFootprint"])

    def test_empty_overlap_cannot_pass(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        distant = dict(minX=500, minZ=500, maxXExclusive=501, maxZExclusive=501)
        pair.source["bounds"] = distant
        pair.source["columns"] = [frozen_column(500, 500)]
        pair.columns["bounds"] = distant
        pair.columns["columns"] = [observed_column(pair.source["columns"][0])]
        pair.manifest["region"]["interior"] = distant
        write_json(pair.run / "manifest.json", pair.manifest)
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code)
        self.assertEqual(0, record["model"]["matched"])

    def test_recorded_diagnostic_width_and_depth_must_equal_half_open_extents(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        original = dict(
            source=deepcopy(pair.source["bounds"]),
            columns=deepcopy(pair.columns["bounds"]),
            manifest=deepcopy(pair.manifest["region"]["interior"]),
        )
        case = 0
        for location in ("source", "columns", "manifest"):
            for field in ("width", "depth"):
                for invalid in (True, 0, 999, "33", 33.0):
                    with self.subTest(location=location, field=field, invalid=invalid):
                        pair.source["bounds"] = deepcopy(original["source"])
                        pair.columns["bounds"] = deepcopy(original["columns"])
                        pair.manifest["region"]["interior"] = deepcopy(
                            original["manifest"]
                        )
                        target = {
                            "source": pair.source["bounds"],
                            "columns": pair.columns["bounds"],
                            "manifest": pair.manifest["region"]["interior"],
                        }[location]
                        target[field] = invalid
                        rewrite_run(pair)
                        write_json(pair.run / "manifest.json", pair.manifest)
                        case += 1
                        code, record, _ = self.compare(
                            pair, "bad-dimensions-" + str(case)
                        )
                        self.assertEqual(1, code, json.dumps(record, indent=2))
                        self.assertIn(field, record["error"])

    def test_degraded_source_support_does_not_pass_numeric_equality(self):
        pair = parity_fixture(self.root / "case")
        pair.source["columns"][0]["waterDataComplete"] = False
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertEqual(1, record["model"]["degraded"])

    def test_mismatch_stays_visible_with_missing_support(self):
        pair = parity_fixture(self.root / "case")
        pair.source["columns"][0]["effectiveSolidTopY"] += 1
        pair.source["columns"].pop(1)
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertEqual(1, record["model"]["mismatched"])
        self.assertEqual(1, record["model"]["missing"])


if __name__ == "__main__":
    unittest.main()
