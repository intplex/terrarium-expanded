"""Historical PID reuse never bypasses a live runtime byte-range lock."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from visualtest.previews.bundle import read_json
from visualtest.previews.regional.ownership import _check_workers, _claim
from visualtest.runtime.leases import FileLease, LeaseBusy, held
from visualtest.tests.test_preview import write_json


class RegionalWorkerOwnershipTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.batch = self.output / "batches/batch-historical"
        self.batch.mkdir(parents=True)
        self.runtime = self.output / "runtime-data"
        self.runtime.mkdir()
        self.lock = self.runtime / "worker.lock"
        self.lock.touch()
        self.owner = dict(
            schemaVersion=1,
            kind="preview-batch-owner",
            id="batch-historical",
            processId=os.getpid(),
        )
        write_json(self.batch / "owner.json", self.owner)

    def terminal(self, **changes):
        result = dict(
            schemaVersion=1,
            kind="preview-batch-result",
            id=self.owner["id"],
            status="complete",
        )
        write_json(self.batch / "batch-result.json", dict(result, **changes))

    def test_completed_historical_batch_does_not_claim_unrelated_live_pid(self):
        for status in ("complete", "failed"):
            with self.subTest(status=status):
                self.terminal(status=status)
                _check_workers(self.output)

    def test_nonterminal_and_mismatched_pid_records_have_no_ownership_authority(self):
        _check_workers(self.output)
        for changes in (
            dict(id="another-batch"),
            dict(kind="another-kind"),
            dict(status="running"),
            dict(schemaVersion=2),
        ):
            with self.subTest(changes=changes):
                self.terminal(**changes)
                _check_workers(self.output)

    def test_unreadable_historical_metadata_cannot_create_worker_ownership(self):
        (self.batch / "owner.json").write_text(
            "unreadable historical marker", encoding="utf-8"
        )
        _check_workers(self.output)

    def test_unlocked_controller_record_recovers_even_with_live_pid_and_other_host(
        self,
    ):
        record = self.output / ".run.lock"
        write_json(
            record,
            dict(processId=os.getpid(), hostname="another-host", token="old-owner"),
        )
        original = record.read_bytes()
        path, owner, lease = _claim(self.output, {"planDigest": "test"})
        try:
            self.assertEqual(record, path)
            self.assertTrue(held(self.output / ".controller.lock"))
            self.assertEqual(owner, read_json(record))
            self.assertNotEqual("old-owner", owner["token"])
            archived = list(self.output.glob(".run.lock.stale-*"))
            self.assertEqual(1, len(archived))
            self.assertEqual(original, archived[0].read_bytes())
        finally:
            lease.close()
        self.assertTrue((self.output / ".controller.lock").exists())
        self.assertFalse(held(self.output / ".controller.lock"))

    def test_actual_controller_lease_blocks_without_json_record(self):
        with FileLease(self.output / ".controller.lock"):
            with self.assertRaises(LeaseBusy):
                _claim(self.output, {"planDigest": "test"})
            self.assertFalse((self.output / ".run.lock").exists())

    def test_live_runtime_preserves_existing_token_before_controller_admission(self):
        record = self.output / ".run.lock"
        write_json(
            record, dict(token="active-worker-controller", processId=os.getpid())
        )
        original = record.read_bytes()
        with FileLease(self.lock):
            with self.assertRaisesRegex(ValueError, "Java batch"):
                _claim(self.output, {"planDigest": "test"})
        self.assertEqual(original, record.read_bytes())
        self.assertFalse(list(self.output.glob(".run.lock.stale-*")))
        self.assertFalse(held(self.output / ".controller.lock"))

    def test_unreadable_abandoned_controller_record_is_preserved_without_parsing(self):
        record = self.output / ".run.lock"
        original = b"Incomplete controller metadata\xff"
        record.write_bytes(original)
        _, _, lease = _claim(self.output, {"planDigest": "test"})
        try:
            self.assertEqual(
                original, next(self.output.glob(".run.lock.stale-*")).read_bytes()
            )
        finally:
            lease.close()

    def test_terminal_receipt_cannot_bypass_real_live_worker_lock(self):
        self.terminal()
        code = """import os,sys
with open(sys.argv[1], 'r+b') as stream:
    if os.name == 'nt':
        import msvcrt
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.lockf(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB, 1)
    print('locked', flush=True)
    sys.stdin.buffer.read(1)
"""
        worker = subprocess.Popen(
            [sys.executable, "-c", code, str(self.lock)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            self.assertIsNotNone(worker.stdout)
            self.assertEqual(
                b"locked\n", worker.stdout.readline().replace(b"\r\n", b"\n")
            )
            with self.assertRaisesRegex(ValueError, "Java batch"):
                _check_workers(self.output)
        finally:
            worker.terminate()
            worker.communicate(timeout=10)
        _check_workers(self.output)
