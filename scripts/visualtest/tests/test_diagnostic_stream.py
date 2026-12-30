"""Bounded streaming of diagnostic records."""

import gzip
import json
import tempfile
import unittest
from pathlib import Path


class DiagnosticStreamTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "columns.json.gz"

    def parse(self, raw):
        from visualtest.analysis.parity import stream_columns

        self.path.write_bytes(gzip.compress(raw, mtime=0))
        metadata = {}
        return list(stream_columns(self.path, metadata)), metadata

    def test_metadata_after_array_and_unicode_across_read_boundary(self):
        columns = [dict(x=i, z=0, label="é" * 123) for i in range(500)]
        document = dict(columns=columns, schemaVersion=1, snapshotTick=14)
        rows, metadata = self.parse(json.dumps(document, ensure_ascii=False).encode())
        self.assertEqual(columns, rows)
        self.assertEqual(dict(schemaVersion=1, snapshotTick=14), metadata)

    def test_duplicate_keys_and_missing_columns_reject(self):
        for raw in (
            b'{"schemaVersion":1,"columns":[],"columns":[]}',
            b'{"schemaVersion":1,"columns":[{"x":1,"x":2}]}',
            b'{"schemaVersion":1}',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.parse(raw)

    def test_trailing_json_malformed_array_and_nonfinite_reject(self):
        for raw in (
            b'{"schemaVersion":1,"columns":[]} {}',
            b'{"schemaVersion":1,"columns":[{},]}',
            b'{"schemaVersion":1,"columns":[{"x":NaN}]}',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.parse(raw)

    def test_multiple_members_and_trailing_compressed_bytes_reject(self):
        from visualtest.analysis.parity import stream_columns

        payload = gzip.compress(b'{"schemaVersion":1,"columns":[]}', mtime=0)
        for suffix in (gzip.compress(b"{}", mtime=0), b"trailing"):
            self.path.write_bytes(payload + suffix)
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                list(stream_columns(self.path, {}))

    def test_truncated_stream_rejects(self):
        from visualtest.analysis.parity import stream_columns

        self.path.write_bytes(
            gzip.compress(b'{"schemaVersion":1,"columns":[]}', mtime=0)[:-3]
        )
        with self.assertRaises(ValueError):
            list(stream_columns(self.path, {}))

    def test_per_record_memory_limit_rejects_oversized_value(self):
        raw = json.dumps(
            dict(schemaVersion=1, columns=[dict(label="a" * (5 * 1024 * 1024))])
        ).encode()
        with self.assertRaisesRegex(ValueError, "4 MiB"):
            self.parse(raw)


if __name__ == "__main__":
    unittest.main()
