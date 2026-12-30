"""Live readers cannot turn a brief Windows sharing collision into lost progress."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from visualtest.runtime.publication import atomic_json


class AtomicPublicationTests(unittest.TestCase):
    def test_sharing_collision_retries_without_exposing_partial_json(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "progress.json"
            target.write_text('{"old": true}', encoding="utf-8")
            original = Path.replace
            attempts = []

            def sharing_collision(source, destination):
                attempts.append(source)
                if len(attempts) <= 2:
                    self.assertEqual({"old": True}, json.loads(target.read_text()))
                    raise PermissionError("reader has not released the old file")
                return original(source, destination)

            with (
                patch("visualtest.runtime.publication._REPLACE_ATTEMPTS", 3),
                patch("visualtest.runtime.publication.time.sleep") as sleep,
                patch.object(Path, "replace", sharing_collision),
            ):
                atomic_json(target, {"completeTiles": 42})
            self.assertEqual(3, len(attempts))
            self.assertEqual(2, sleep.call_count)
            self.assertEqual({"completeTiles": 42}, json.loads(target.read_text()))
            self.assertEqual([], list(target.parent.glob("*.tmp")))

    def test_permanent_failure_retains_prior_json_and_removes_temporary_file(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "progress.json"
            target.write_text('{"old": true}', encoding="utf-8")
            with (
                patch("visualtest.runtime.publication._REPLACE_ATTEMPTS", 2),
                patch("visualtest.runtime.publication.time.sleep"),
                patch.object(Path, "replace", side_effect=PermissionError("locked")),
            ):
                with self.assertRaises(PermissionError):
                    atomic_json(target, {"completeTiles": 42})
            self.assertEqual({"old": True}, json.loads(target.read_text()))
            self.assertEqual([], list(target.parent.glob("*.tmp")))
