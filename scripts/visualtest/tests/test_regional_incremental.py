"""Producer metadata is loaded once; offline consumers perform explicit audits."""

import gzip
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import visualtest.previews.bundle as bundle
from visualtest.previews import numeric
from visualtest.previews.regional import collection, identity, rendering, session
from visualtest.previews.regional.receipts import ReceiptState
from visualtest.runtime.timing import Timings
from visualtest.tests.support.regional import RegionalCase
from visualtest.tests.test_preview import write_json


class IncrementalExecutionTests(RegionalCase):
    def test_production_never_audits_receipts_or_reads_planes_with_no_maps(self):
        self.plan(layers="none", tile_blocks=32, spacing=8)
        identity.code_identity.reset_mock()
        with (
            patch(
                "visualtest.previews.bundle.readers.verify_worker_result",
                side_effect=AssertionError("automatic audit"),
            ) as audit,
            patch.object(
                numeric.gzip, "open", side_effect=AssertionError("automatic plane read")
            ),
        ):
            self.assertEqual(0, self.execute(max_tiles=20))
            self.assertEqual(2, identity.code_identity.call_count)
            original = (self.output / "preview.json").read_bytes()
            identity.code_identity.reset_mock()
            with (
                patch(
                    "visualtest.previews.regional.execution.cleanup_source_cache"
                ) as cleanup,
                patch.object(session, "load_produced_tile") as old_metadata,
            ):
                self.assertEqual(0, self.execute(max_tiles=20))
            old_metadata.assert_not_called()
            audit.assert_not_called()
            cleanup.assert_not_called()
            self.assertEqual(2, identity.code_identity.call_count)
            self.assertEqual(original, (self.output / "preview.json").read_bytes())
        self.assertFalse((self.output / "verified").exists())
        self.assertEqual(
            "complete", bundle.read_json(self.output / "progress.json")["status"]
        )
        timing = bundle.read_json(self.output / "timings.json")
        self.assertIn("resume", timing["phases"])

    def test_atomic_java_receipt_recovers_termination_before_index_without_resampling(
        self,
    ):
        self.plan(layers="none", tile_blocks=64, spacing=8)
        with (
            patch.object(session, "_publish", side_effect=KeyboardInterrupt),
            patch.object(rendering, "_publish", side_effect=KeyboardInterrupt),
        ):
            with self.assertRaises(KeyboardInterrupt):
                self.execute()
        self.assertFalse((self.output / ".run.lock").exists())
        self.assertEqual([], bundle.read_json(self.output / "preview.json")["tiles"])
        with patch(
            "visualtest.previews.bundle.readers.verify_worker_result",
            side_effect=AssertionError("automatic audit"),
        ):
            self.assertEqual(0, self.execute())
        self.assertEqual(1, len(self.calls))
        self.assertEqual(
            1,
            bundle.read_json(self.output / "preview.json")["coverage"]["completeTiles"],
        )

    def test_production_does_not_check_worker_hashes_but_explicit_reader_does(self):
        self.plan(layers="none", tile_blocks=64, spacing=8)
        normal = self.runner

        def changed(path):
            code = normal(path)
            request = bundle.read_json(path)
            worker_path = (
                Path(request["tasks"][0]["request"]).parent / "worker-result.json"
            )
            worker = bundle.read_json(worker_path)
            worker["tile"]["sha256"] = "0" * 64
            write_json(worker_path, worker)
            return code

        self.runner = changed
        self.assertEqual(0, self.execute())
        with self.assertRaisesRegex(ValueError, "SHA-256|hash"):
            bundle.read_regional_preview(self.output)

    def test_final_timings_include_phase_counts_and_worker_sidecar(self):
        self.plan(layers="topography,water", tile_blocks=64, spacing=8)
        normal = self.runner

        def measured(path):
            code = normal(path)
            write_json(
                path.parent / "batch-timings.json",
                {
                    "timings": {
                        "scope": "fixture-worker",
                        "elapsedSeconds": 2.5,
                        "processCpuSeconds": 4.0,
                        "policy": "Parallel phases overlap.",
                        "phases": {
                            "batchPublication": {
                                "elapsedSeconds": 0.25,
                                "processCpuSeconds": 0.1,
                                "count": 1,
                            }
                        },
                    }
                },
            )
            write_json(
                path.parent / "batch-result.json",
                {
                    "status": "complete",
                    "taskPhaseTotals": {
                        "sampling": {
                            "elapsedSeconds": 1.5,
                            "processCpuSeconds": 3.0,
                            "count": 1,
                        }
                    },
                    "sourceIoTimings": {
                        "operations": {
                            "download": {
                                "totalSeconds": 1.0,
                                "calls": 2,
                                "failures": 0,
                                "bytes": 100,
                            }
                        },
                        "policy": "I/O calls overlap.",
                    },
                },
            )
            return code

        self.runner = measured
        self.assertEqual(0, self.execute())
        timing = bundle.read_json(self.output / "timings.json")
        for name in (
            "resume",
            "staging",
            "launcher",
            "metadataIngestion",
            "cacheCleanup",
            "mapRendering",
            "viewer",
            "publication",
        ):
            self.assertGreater(timing["phases"][name]["count"], 0, name)
            self.assertGreaterEqual(timing["phases"][name]["elapsedSeconds"], 0)
        self.assertEqual("launcher", timing["phases"]["metadataIngestion"]["overlaps"])
        self.assertEqual(
            0.25, timing["worker"]["phases"]["batchPublication"]["elapsedSeconds"]
        )
        report = (self.output / "report.html").read_text()
        for label in (
            "Java phases",
            "Completed Java task phases",
            "Java source operations",
            "JVM process CPU",
            "sampling",
            "download",
        ):
            self.assertIn(label, report)


def synthetic_tile():
    return bundle.VerifiedTile(
        {"statistics": {"plannedSamples": 1, "validSamples": 1}},
        {},
        {},
        {
            "generationInventory": {
                "inventory": {
                    "stableBatchIdentity": True,
                    "records": [
                        {
                            "dataset": "elevation",
                            "provider": "fixture",
                            "zoom": 8,
                            "resource": "shared",
                            "versions": [{"sha256": "a" * 64, "bytes": 10}],
                        }
                    ],
                }
            }
        },
    )


class IncrementalWorkTests(unittest.TestCase):
    def test_thousand_new_receipts_are_loaded_once_without_python_checkpoints(self):
        tile = synthetic_tile()
        engine = session.RegionalSession.__new__(session.RegionalSession)
        engine.output, engine.plan, engine.timing = Path("preview"), {}, Timings()
        engine.planned = {f"tile-{i}": {} for i in range(1024)}
        engine.state, engine.records, engine.verified = ReceiptState(), [], {}
        with (
            patch.object(
                session, "load_produced_tile", return_value=({}, tile)
            ) as load,
            patch.object(session, "_reference", return_value={"path": "receipt"}),
        ):
            for tile_id in engine.planned:
                engine.accept(tile_id, Path(tile_id) / "request.json")
                engine.accept(tile_id, Path(tile_id) / "request.json")
        self.assertEqual(1024, load.call_count)
        self.assertEqual(1024, engine.state.completed_samples)
        self.assertEqual(1, engine.state.source_identity()["observedKeys"])

    def test_receipt_polling_is_bounded_and_drops_completed_tasks(self):
        tasks = [(f"tile-{i}", Path(str(i)) / "request.json") for i in range(1024)]
        state = SimpleNamespace(completed_samples=0, valid_samples=0)
        completed = {}

        def accept(tile_id, path, result):
            self.assertNotIn(tile_id, completed)
            self.assertEqual("complete", result["status"])
            completed[tile_id] = path

        collector = collection.ReceiptCollector(
            tasks,
            accept,
            Path("output"),
            {"id": "test", "tiles": tasks},
            state,
            completed,
        )
        with (
            patch.object(collection, "atomic_json"),
            patch.object(Path, "exists", return_value=False) as exists,
        ):
            for _ in range(20):
                collector.poll()
            self.assertEqual(20 * 32, exists.call_count)
        with (
            patch.object(collection, "atomic_json"),
            patch.object(Path, "exists", return_value=True) as exists,
            patch.object(collection, "read_json", return_value={"status": "complete"}),
        ):
            while collector.pending:
                collector.poll()
            collector.poll(final=True)
            self.assertEqual(1024, exists.call_count)
        self.assertEqual(1024, len(completed))

    def test_maps_reuse_one_numeric_decode_without_rehashing_completed_planes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "plane.bin.gz"
            path.write_bytes(gzip.compress(bytes((1, 2, 3))))
            plane = numeric.CachedPlane(path, {"type": "uint8"}, 3)
            with patch.object(numeric.gzip, "open", wraps=numeric.gzip.open) as decode:
                self.assertEqual([1, 2, 3], list(plane.iter_values()))
                self.assertEqual([1, 2, 3], list(plane.iter_values()))
                self.assertEqual(1, decode.call_count)


if __name__ == "__main__":
    unittest.main()
