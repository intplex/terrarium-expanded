"""Shared parity result assertions."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import visualtest.previews.bundle as bundle
from visualtest.tests.support.parity_model import (
    MODEL_FIELDS,
)


class ParityCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="offline parity with spaces ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def compare(self, pair, name="parity"):
        from visualtest.analysis.parity import run_parity

        output = self.root / name
        with contextlib.redirect_stdout(io.StringIO()):
            code = run_parity(pair.preview, pair.run, output)
        return code, bundle.read_json(output / "parity.json"), output

    def assert_pass(self, result, expected):
        code, record, output = result
        self.assertEqual(0, code, json.dumps(record, indent=2))
        self.assertEqual("passed", record["status"])
        self.assertEqual(expected, record["model"]["matched"])
        self.assertEqual(0, record["model"]["mismatched"])
        self.assertEqual(set(MODEL_FIELDS), set(record["model"]["fields"]))
        self.assertTrue((output / "report.md").is_file())
        for field in MODEL_FIELDS:
            self.assertEqual(0, record["model"]["fields"][field]["mismatched"])
        return record
