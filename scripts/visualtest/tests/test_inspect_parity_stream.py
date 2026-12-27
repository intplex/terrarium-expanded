"""Retained parity JSONL remains bounded, verifiable and queryable offline."""

import contextlib
import gzip
import io
import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from visualtest.analysis.results import load_result_source
from visualtest.previews.bundle import digest, read_json
from visualtest.tests.test_preview import write_json

FIXTURE = Path(__file__).parent / "fixtures/inspection-results-v1/parity"


class InspectParityStreamTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="parity inspection ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "parity"
        shutil.copytree(FIXTURE, self.root)
        self.index = read_json(self.root / "parity.json")
        self.row = self.index["observations"][0]

    def publish(self, rows=None, *, suffix=b"", decoded_bytes=None, count=None):
        rows = [self.row] if rows is None else rows
        payload = b"".join(
            json.dumps(row, allow_nan=False).encode("utf-8") + b"\n" for row in rows
        )
        path = self.root / "observations.jsonl.gz"
        path.write_bytes(gzip.compress(payload, mtime=0) + suffix)
        self.index["observations"] = dict(
            path=path.name,
            sha256=digest(path),
            format="jsonl-gzip-v1",
            recordCount=len(rows) if count is None else count,
            decodedBytes=len(payload) if decoded_bytes is None else decoded_bytes,
        )
        write_json(self.root / "parity.json", self.index)

    def test_stream_preserves_identity_support_clocks_and_applicability(self):
        self.index["coverage"] = dict(expectedRetainedPoints=1, matchedPoints=1)
        self.index["previewSampling"] = dict(blocksPerPixel=8, anchorX=-5, anchorZ=0)
        self.index["fields"]["mappedWaterSurfaceY.reference"] = dict(units="block-y")
        self.row["clock"]["gameTime"] = None
        self.row["values"]["mappedWaterSurfaceY.reference"] = None
        self.row["validity"] = {"mappedWaterSurfaceY.reference": "inapplicable"}
        self.row["missingReasons"] = {"mappedWaterSurfaceY.reference": "observed-dry"}
        self.publish()
        source = load_result_source(self.root)
        record = source.cell(1, 0)
        self.assertEqual("model-parity", record["recordType"])
        self.assertIsNone(record["clock"]["gameTime"])
        self.assertEqual(
            "inapplicable", record["validity"]["mappedWaterSurfaceY.reference"]
        )
        self.assertEqual(
            "observed-dry", record["missingReasons"]["mappedWaterSurfaceY.reference"]
        )
        self.assertEqual(1, source.coverage["retainedSupport"]["matchedPoints"])
        self.assertEqual(8, source.coverage["previewSampling"]["blocksPerPixel"])
        self.assertIsNone(source.cell(0, 0)["sampled"])
        self.assertEqual("descriptive", source.outcomes["classification"])

    def test_stream_checks_exact_counts_and_decoded_lengths(self):
        for options in (
            dict(count=0),
            dict(count=2),
            dict(decoded_bytes=1),
            dict(decoded_bytes=1024 * 1024),
        ):
            with self.subTest(options=options):
                self.publish(**options)
                with self.assertRaises(ValueError):
                    load_result_source(self.root)

    def test_stream_rejects_multiple_members_trailing_and_truncation(self):
        for suffix in (b"trailing", gzip.compress(b"{}\n", mtime=0)):
            with self.subTest(suffix=suffix):
                self.publish(suffix=suffix)
                with self.assertRaisesRegex(ValueError, "trailing|multiple"):
                    load_result_source(self.root)
        self.publish()
        path = self.root / "observations.jsonl.gz"
        path.write_bytes(path.read_bytes()[:-5])
        self.index["observations"]["sha256"] = digest(path)
        write_json(self.root / "parity.json", self.index)
        with self.assertRaisesRegex(ValueError, "truncated"):
            load_result_source(self.root)

    def test_stream_rejects_duplicates_and_invalid_field_states(self):
        self.publish([self.row, deepcopy(self.row)])
        with self.assertRaisesRegex(ValueError, "Duplicate observation"):
            load_result_source(self.root)
        self.row["validity"] = {"effectiveSolidTopY.delta": "inapplicable"}
        self.publish()
        with self.assertRaisesRegex(ValueError, "validity"):
            load_result_source(self.root)

    def test_stream_hash_and_reference_containment_are_required(self):
        self.publish()
        self.index["observations"]["sha256"] = "0" * 64
        write_json(self.root / "parity.json", self.index)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            load_result_source(self.root)
        self.index["observations"].update(path="../outside.gz")
        write_json(self.root / "parity.json", self.index)
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            load_result_source(self.root)

    def test_delta_inapplicability_requires_known_operand_support(self):
        self.index["fields"] = {
            name: dict(units="block-y")
            for name in (
                "inlandWaterY.preview",
                "inlandWaterY.reference",
                "inlandWaterY.delta",
            )
        }
        self.row["values"] = dict.fromkeys(self.index["fields"])
        self.row["validity"] = {
            "inlandWaterY.preview": "inapplicable",
            "inlandWaterY.reference": "inapplicable",
        }
        self.publish()
        record = load_result_source(self.root).cell(1, 0)
        self.assertEqual("inapplicable", record["validity"]["inlandWaterY.delta"])
        self.assertEqual(
            "field-inapplicable", record["missingReasons"]["inlandWaterY.delta"]
        )
        self.row["validity"]["inlandWaterY.reference"] = "unobserved"
        self.publish()
        record = load_result_source(self.root).cell(1, 0)
        self.assertEqual("unobserved", record["validity"]["inlandWaterY.delta"])

    def test_stream_rejects_declared_budget_overrun_without_expansion(self):
        self.publish(decoded_bytes=512 * 1024 * 1024 + 1)
        with self.assertRaisesRegex(ValueError, "parity decoded bytes"):
            load_result_source(self.root)

    def test_actual_producer_preserves_dry_and_wet_deltas_and_retained_support(self):
        from visualtest.analysis.parity import run_parity
        from visualtest.tests.support.parity_fixture import parity_fixture

        pair = parity_fixture(self.root.parent / "real producer fixture")
        output = self.root.parent / "produced parity"
        with contextlib.redirect_stdout(io.StringIO()):
            status = run_parity(pair.preview, pair.run, output)
        self.assertEqual(0, status)
        source = load_result_source(output)
        self.assertEqual("passed", source.outcomes["status"])
        self.assertEqual(297, source.coverage["retainedSupport"]["plannedSamples"])
        self.assertEqual(297, source.outcomes["model"]["matched"])
        self.assertEqual("observed", source.outcomes["placement"]["status"])
        dry = source.cell(-6 - source.grid["blockBounds"]["minX"], 4)
        self.assertEqual("inapplicable", dry["validity"]["inlandWaterY.delta"])
        self.assertEqual("inapplicable", dry["validity"]["mappedWaterSurfaceY.delta"])
        wet = source.cell(0 - source.grid["blockBounds"]["minX"], 4)
        self.assertEqual("valid", wet["validity"]["inlandWaterY.delta"])
        self.assertEqual(0, wet["fields"]["inlandWaterY.delta"])
        self.assertEqual(0, wet["fields"]["waterTop.delta"])


if __name__ == "__main__":
    unittest.main()
