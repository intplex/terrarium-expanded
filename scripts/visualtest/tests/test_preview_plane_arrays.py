"""Bounded bulk verification of immutable numeric tiles."""

import gc
import gzip
import hashlib
import tempfile
import unittest
import weakref
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from visualtest.previews.bundle import VerifiedPlane, verify_tile
from visualtest.tests.test_preview import make_fixture, reference, write_json


class PlaneArrayTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.receipt, self.reference = make_fixture(self.root)

    def test_statistics_reuse_each_plane_once_then_release_arrays(self):
        original = VerifiedPlane.read_array
        arrays = []
        calls = Counter()

        def tracked(plane):
            values = original(plane)
            calls[plane.path] += 1
            arrays.append(weakref.ref(values))
            return values

        with patch.object(VerifiedPlane, "read_array", tracked):
            tile = verify_tile(self.root, self.reference)
        self.assertEqual({plane.path: 1 for plane in tile.planes.values()}, calls)
        gc.collect()
        self.assertTrue(all(ref() is None for ref in arrays))

    def test_readers_check_the_current_bytes_before_returning_any_values(self):
        tile = verify_tile(self.root, self.reference)
        plane = tile.planes["terrainY"]
        values = plane.read_array()
        self.assertFalse(values.flags.writeable)
        self.assertEqual("<i4", values.dtype.str)
        self.assertEqual([-3, 0, 12, 40, -100, 999], values.tolist())
        self.assertEqual(values.tobytes(), plane.read_bytes())
        plane.path.write_bytes(gzip.compress(bytes(values.nbytes), mtime=0))
        for reader in (
            plane.read_array,
            plane.read_bytes,
            lambda: next(plane.iter_values()),
        ):
            with (
                self.subTest(reader=reader),
                self.assertRaisesRegex(ValueError, "SHA-256"),
            ):
                reader()

    def test_rehashed_corruption_is_rejected_on_direct_reads(self):
        data = gzip.compress(bytes(6), mtime=0)
        bad_crc = bytearray(data)
        bad_crc[-8] ^= 1
        for payload, error in (
            (bad_crc, "Invalid gzip"),
            (data + gzip.compress(b""), "multiple gzip"),
            (data[:-1], "Truncated"),
            (gzip.compress(bytes(7)), "declared grid"),
            (bytes(65536 + 7), "bounded payload"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                path = self.root / "test.bin.gz"
                path.write_bytes(payload)
                metadata = {
                    "type": "uint8",
                    "sha256": hashlib.sha256(payload).hexdigest(),
                }
                VerifiedPlane(path, metadata, 6).read_array()

    def test_missing_columns_have_no_height_extrema_or_water_support(self):
        mask = self.receipt["fields"]["columnValid"]
        path = self.root / mask["path"]
        path.write_bytes(gzip.compress(bytes([0, 2, 0, 0, 2, 2]), mtime=0))
        mask.update(reference(self.root, path))
        stats = self.receipt["statistics"]
        stats.update(
            validSamples=0,
            missingSamples=6,
            degradedSamples=0,
            waterDataCompleteSamples=0,
            inlandWaterEnabledSamples=0,
            terrainY={"min": None, "max": None},
            effectiveSolidTopY={"min": None, "max": None},
        )
        receipt = self.root / self.reference["path"]
        write_json(receipt, self.receipt)
        verify_tile(self.root, reference(self.root, receipt))
        stats["terrainY"]["min"] = -100
        write_json(receipt, self.receipt)
        with self.assertRaisesRegex(ValueError, "height range"):
            verify_tile(self.root, reference(self.root, receipt))
