"""Operational file-sharing failures cannot discard completed producer receipts."""

import contextlib
import io
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from visualtest.previews.regional import collection


class ReceiptCollectionTests(unittest.TestCase):
    def collector(self, count=1, accept=None, window=32):
        tasks = [(f"tile-{i}", Path(str(i)) / "request.json") for i in range(count)]
        completed = {}
        state = SimpleNamespace(completed_samples=0, valid_samples=0)
        if accept is None:

            def accept(tile_id, path, result):
                self.assertNotIn(tile_id, completed)
                completed[tile_id] = result
                state.completed_samples += 1

        return collection.ReceiptCollector(
            tasks,
            accept,
            Path("output"),
            {"id": "fixture", "tiles": tasks},
            state,
            completed,
            window,
        )

    def test_watcher_keeps_harvesting_after_progress_write_fails_then_recovers(self):
        completed = threading.Event()
        accepted = []

        def accept(tile_id, path, result):
            self.assertNotIn(tile_id, accepted)
            accepted.append(tile_id)
            if len(accepted) == 2:
                completed.set()

        collector = self.collector(2, accept, window=1)
        warnings = io.StringIO()
        with (
            patch.object(Path, "exists", return_value=True),
            patch.object(collection, "read_json", return_value={"status": "complete"}),
            patch.object(
                collection,
                "atomic_json",
                side_effect=[PermissionError("shared reader"), None],
            ) as publish,
            contextlib.redirect_stderr(warnings),
        ):
            collector.start()
            try:
                self.assertTrue(
                    completed.wait(3), "Progress failure stopped receipt harvesting"
                )
            finally:
                collector.finish()
        self.assertEqual(["tile-0", "tile-1"], accepted)
        self.assertEqual([], collector.errors)
        self.assertEqual(1, collector.statistics()["progressWriteFailures"])
        self.assertIn("collection continues", warnings.getvalue())
        self.assertEqual(
            1,
            publish.call_args_list[-1].args[1]["operational"]["progressWriteFailures"],
        )

    def test_transient_metadata_read_retries_and_accepts_receipt_only_once(self):
        accept = Mock()
        collector = self.collector(accept=accept)
        with (
            patch.object(Path, "exists", return_value=True),
            patch.object(
                collection,
                "read_json",
                side_effect=[
                    PermissionError("shared metadata"),
                    {"status": "complete"},
                ],
            ),
            patch.object(collection, "atomic_json"),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            collector.poll()
            self.assertEqual(1, len(collector.pending))
            self.assertEqual([], collector.errors)
            accept.assert_not_called()
            collector.poll()
            collector.poll(final=True)
        accept.assert_called_once()
        self.assertEqual(0, len(collector.pending))
        self.assertEqual(1, collector.statistics()["metadataReadRetries"])
        self.assertEqual([], collector.errors)

    def test_metadata_existence_error_is_also_retried(self):
        accept = Mock()
        collector = self.collector(accept=accept)
        with (
            patch.object(
                Path, "exists", side_effect=[PermissionError("shared directory"), True]
            ),
            patch.object(collection, "read_json", return_value={"status": "complete"}),
            patch.object(collection, "atomic_json"),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            collector.poll()
            collector.poll(final=True)
        accept.assert_called_once()
        self.assertEqual([], collector.errors)

    def test_io_error_becomes_terminal_only_after_worker_exit(self):
        collector = self.collector()
        with (
            patch.object(Path, "exists", return_value=True),
            patch.object(
                collection,
                "read_json",
                side_effect=PermissionError("unreadable metadata"),
            ),
            patch.object(collection, "atomic_json"),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            collector.poll()
            collector.finish(worker_finished=False)
            self.assertEqual([], collector.errors)
            self.assertEqual(1, len(collector.pending))
            collector.poll(final=True)
        self.assertEqual(1, len(collector.errors))
        self.assertIsInstance(collector.errors[0], PermissionError)
        self.assertEqual({"tile-0"}, collector.failed)

    def test_format_error_stays_visible_while_other_receipts_are_collected(self):
        accept = Mock()
        collector = self.collector(2, accept)
        with (
            patch.object(Path, "exists", return_value=True),
            patch.object(
                collection,
                "read_json",
                side_effect=[ValueError("invalid JSON"), {"status": "complete"}],
            ),
            patch.object(collection, "atomic_json"),
            contextlib.redirect_stderr(io.StringIO()) as warnings,
        ):
            collector.poll(final=True)
        accept.assert_called_once()
        self.assertEqual(1, len(collector.errors))
        self.assertIsInstance(collector.errors[0], ValueError)
        self.assertIn("invalid JSON", warnings.getvalue())


if __name__ == "__main__":
    unittest.main()
