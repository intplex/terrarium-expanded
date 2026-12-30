"""Ownership follows held locks through contention, normal exit and crashes."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from visualtest.runtime.leases import FileLease, LeaseBusy, held
from visualtest.tests.support.leases import child_lease


class FileLeaseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "worker.lock"

    def test_missing_or_abandoned_file_does_not_claim_ownership(self):
        self.assertFalse(held(self.path))
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"historical owner")
        with FileLease(self.path):
            self.assertTrue(held(self.path))
        self.assertFalse(held(self.path))
        self.assertEqual(b"historical owner", self.path.read_bytes())

    def test_another_process_blocks_until_normal_release(self):
        with child_lease(self.path) as process:
            self.assertTrue(held(self.path))
            with self.assertRaises(LeaseBusy):
                FileLease(self.path).acquire()
            process.communicate(b"x", timeout=10)
        self.assertTrue(self.path.exists())
        with FileLease(self.path):
            self.assertTrue(held(self.path))

    def test_process_crash_releases_lock_without_removing_file(self):
        with child_lease(self.path) as process:
            process.kill()
            process.communicate(timeout=10)
        self.assertTrue(self.path.exists())
        self.assertFalse(held(self.path))
        with FileLease(self.path):
            self.assertTrue(held(self.path))

    def test_second_local_open_cannot_drop_first_process_lock(self):
        with FileLease(self.path):
            with self.assertRaises(LeaseBusy):
                FileLease(self.path).acquire()
            self.assertTrue(held(self.path))
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "from pathlib import Path; from visualtest.runtime.leases import held; "
                    "import sys; sys.exit(0 if held(Path(sys.argv[1])) else 1)",
                    str(self.path),
                ],
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(held(self.path))
