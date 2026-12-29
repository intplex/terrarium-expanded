"""Operational phase clocks retain overlap and failures without invented totals."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from visualtest.runtime.files import read_json
from visualtest.runtime.timing import PHASES, Timings, timing_markup
from visualtest.tests.test_preview import write_json


class PreviewTimingTests(unittest.TestCase):
    def test_nested_elapsed_scopes_are_not_subtracted_or_added_to_total(self):
        with (
            patch(
                "visualtest.runtime.timing.time.perf_counter",
                side_effect=[0.0, 1.0, 2.0, 5.0, 6.0, 7.0],
            ),
            patch("visualtest.runtime.timing.time.process_time", return_value=0.0),
            patch(
                "visualtest.runtime.timing.time.thread_time",
                side_effect=[0.0, 0.1, 0.2, 0.3],
            ),
        ):
            timing = Timings()
            with timing.phase("launcher"):
                with timing.phase("metadataIngestion", overlaps="launcher"):
                    pass
            document = timing.snapshot()
        self.assertEqual(7.0, document["elapsedSeconds"])
        self.assertEqual(5.0, document["phases"]["launcher"]["elapsedSeconds"])
        self.assertEqual(3.0, document["phases"]["metadataIngestion"]["elapsedSeconds"])
        self.assertEqual(
            "launcher", document["phases"]["metadataIngestion"]["overlaps"]
        )
        self.assertTrue(set(PHASES) <= document["phases"].keys())

    def test_failed_phase_and_missing_worker_timings_remain_visible(self):
        timing = Timings()
        with self.assertRaisesRegex(ValueError, "fixture"):
            with timing.phase("mapRendering"):
                raise ValueError("fixture")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            timing.read_worker(output, {})
            timing.write(output)
            document = read_json(output / "timings.json")
        self.assertEqual(1, document["phases"]["mapRendering"]["count"])
        self.assertEqual("unavailable", document["worker"]["status"])
        self.assertIn("missing", document["worker"]["publicationTiming"])
        self.assertIn("mapRendering", timing_markup(document))

    def test_worker_sidecar_publication_and_source_operations_are_rendered(self):
        timing = Timings()
        worker = {
            "scope": "batch",
            "elapsedSeconds": 8,
            "processCpuSeconds": 12,
            "phases": {
                "batchPublication": {"elapsedSeconds": 0.2, "processCpuSeconds": 0.1}
            },
            "policy": "Parallel phases overlap.",
        }
        result = {
            "taskPhaseTotals": {
                "sampling": {"elapsedSeconds": 7, "processCpuSeconds": 10}
            },
            "sourceIoTimings": {
                "operations": {
                    "http": {"totalSeconds": 9, "calls": 3, "failures": 1, "bytes": 200}
                },
                "policy": "Consumer waits overlap.",
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            write_json(output / "batch-timings.json", {"timings": worker})
            timing.read_worker(output, result, "batch-timings.json")
            markup = timing_markup(timing.snapshot())
        self.assertIn("batchPublication", markup)
        self.assertIn("sampling", markup)
        self.assertIn("http", markup)
        self.assertIn("JVM process CPU", markup)
        self.assertIn("Consumer waits overlap", markup)


if __name__ == "__main__":
    unittest.main()
