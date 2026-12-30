"""Acceptance readers preserve legacy callbacks and bound compressed fixtures."""

import base64
import gzip
import json
import tempfile
import unittest
from pathlib import Path

from visualtest.tests.browser_viewer_data import MAX_BYTES, numeric_pack, packed_script


class BrowserNumericDataTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.record = {"id": "data-a", "path": "data.js", "window": [0, 0, 1, 1]}
        self.payload = {
            "id": "data-a",
            "window": [0, 0, 1, 1],
            "fields": {"terrainY": {"values": [-30], "validity": [1]}},
        }

    def write(self, content):
        (self.root / "data.js").write_text(content, encoding="utf-8")

    def test_legacy_and_packed_callbacks_keep_exact_native_values(self):
        legacy = f'TerrainViewerData( "data-a", {json.dumps(self.payload)} );\n'
        for content in (legacy, packed_script("data-a", self.payload)):
            with self.subTest(callback=content.split("(")[0]):
                self.write(content)
                self.assertEqual(self.payload, numeric_pack(self.root, self.record))

    def test_packed_fixture_gzip_has_no_wall_clock_timestamp(self):
        script = packed_script("data-a", self.payload)
        encoded = json.loads(script[script.index(",") + 1 : script.rindex(")")])
        header = base64.b64decode(encoded, validate=True)
        self.assertEqual(0, int.from_bytes(header[4:8], "little"))

    def test_inflated_gzip_limit_rejects_compressible_oversize_payload(self):
        encoded = base64.b64encode(
            gzip.compress(b" " * (MAX_BYTES + 1), mtime=0)
        ).decode("ascii")
        self.write(f'TerrainViewerPackedData("data-a",{json.dumps(encoded)});\n')
        with self.assertRaisesRegex(ValueError, "Inflated numeric data"):
            numeric_pack(self.root, self.record)

    def test_data_script_rejects_other_code_and_manifest_mismatch(self):
        cases = (
            'someOtherFunction("data-a",{});',
            packed_script("data-a", self.payload) + "alert(1);",
            packed_script("data-a", {**self.payload, "window": [1, 0, 1, 1]}),
        )
        for content in cases:
            with self.subTest(content=content[:50]):
                self.write(content)
                with self.assertRaises(ValueError):
                    numeric_pack(self.root, self.record)


if __name__ == "__main__":
    unittest.main()
