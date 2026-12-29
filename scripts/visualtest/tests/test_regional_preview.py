"""Regional planning, resumption and overview contracts."""

import unittest
from pathlib import Path
from unittest.mock import patch

import visualtest.previews.bundle as bundle
from visualtest.previews.regional import identity as regional_identity
from visualtest.runtime.leases import FileLease, held
from visualtest.tests.support.regional import (
    RegionalCase,
    complete_task,
)
from visualtest.tests.test_preview import (
    reference,
    write_json,
)


class RegionalExecutionTests(RegionalCase):
    def test_staged_request_binds_controller_token_and_held_physical_lease(self):
        self.plan(layers="none")
        normal = self.runner

        def runner(path):
            ownership = bundle.read_json(path)["ownership"]
            self.assertEqual(
                str(self.output / ".controller.lock"), ownership["lockPath"]
            )
            self.assertEqual(str(self.output / ".run.lock"), ownership["path"])
            self.assertTrue(held(Path(ownership["lockPath"])))
            self.assertEqual(
                ownership["token"], bundle.read_json(Path(ownership["path"]))["token"]
            )
            return normal(path)

        self.runner = runner
        self.assertEqual(0, self.execute())
        self.assertTrue((self.output / ".controller.lock").is_file())
        self.assertFalse(held(self.output / ".controller.lock"))
        self.assertFalse((self.output / ".run.lock").exists())

    def test_controller_lease_covers_final_report_and_releases_on_report_failure(self):
        self.plan(layers="none")

        def report(*_):
            self.assertTrue(held(self.output / ".controller.lock"))
            raise OSError("Synthetic final report failure")

        with patch(
            "visualtest.previews.regional.execution._report", side_effect=report
        ) as final_report:
            with self.assertRaisesRegex(OSError, "final report failure"):
                self.execute()
        final_report.assert_called_once()
        self.assertFalse(held(self.output / ".controller.lock"))
        self.assertFalse((self.output / ".run.lock").exists())

    def test_default_budget_completes_one_then_resume_skips_verified_attempt(self):
        plan = self.plan(tile_blocks=32, spacing=8, layers="none")
        self.assertEqual(0, self.execute())
        self.assertEqual(1, len(self.calls[0]["tasks"]))
        index = bundle.read_json(self.output / "preview.json")
        self.assertEqual(1, len(index["tiles"]))
        immutable = self.output / index["tiles"][0]["workerResult"]["path"]
        original = immutable.read_bytes()
        self.assertEqual(0, self.execute(max_tiles=20, workers=4))
        self.assertEqual(
            len(plan["tiles"]),
            len(bundle.read_json(self.output / "preview.json")["tiles"]),
        )
        self.assertEqual(original, immutable.read_bytes())
        self.assertEqual(len(plan["tiles"]) - 1, len(self.calls[1]["tasks"]))
        self.assertEqual(0, self.execute(max_tiles=20))
        self.assertEqual(
            2, len(self.calls), "A complete plan must not start another JVM"
        )

    def test_strict_positive_budget_and_bounded_workers(self):
        self.plan(layers="none")
        for options in (
            {"max_tiles": 0},
            {"max_tiles": -1},
            {"max_tiles": True},
            {"workers": 0},
            {"workers": 33},
        ):
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    self.execute(**options)
        self.assertFalse(self.calls)

    def test_completed_work_is_trusted_on_resume_and_explicit_reader_verifies(self):
        self.plan(layers="none", tile_blocks=64, spacing=8)
        self.execute()
        index = bundle.read_json(self.output / "preview.json")
        worker = self.output / index["tiles"][0]["workerResult"]["path"]
        result = bundle.read_json(worker)
        attempt = worker.parent
        receipt = bundle.read_json(attempt / result["tile"]["path"])
        plane = attempt / receipt["fields"]["terrainY"]["path"]
        plane.write_bytes(b"corrupt")
        self.assertEqual(0, self.execute())
        self.assertEqual(1, len(self.calls))
        with self.assertRaisesRegex(ValueError, "SHA-256|hash"):
            bundle.read_regional_preview(self.output)

    def test_live_writer_lock_and_changed_code_refuse_before_jvm(self):
        import os
        import socket

        self.plan(layers="none")
        write_json(
            self.output / ".run.lock",
            {
                "processId": os.getpid(),
                "hostname": socket.gethostname(),
                "token": "test-owner",
            },
        )
        with FileLease(self.output / ".controller.lock"):
            with self.assertRaises(ValueError):
                self.execute()
        (self.output / ".run.lock").unlink()
        with patch.object(
            regional_identity,
            "code_identity",
            return_value={"status": "complete", "sourceTreeSha256": "b" * 64},
        ):
            with self.assertRaisesRegex(ValueError, "code|checkout|identity|Source"):
                self.execute()
        self.assertFalse(self.calls)

    def test_failed_batch_keeps_complete_tile_and_retries_in_fresh_attempts(self):
        self.plan(layers="none", tile_blocks=32, spacing=8)
        normal = self.runner

        def failed(path):
            request = bundle.read_json(path)
            self.calls.append(request)
            complete_task(Path(request["tasks"][0]["request"]))
            incomplete = bundle.read_json(Path(request["tasks"][1]["request"]))
            write_json(
                Path(incomplete["output"]) / "task-started.json", {"status": "started"}
            )
            (Path(incomplete["output"]) / "unpublished-payload.bin").write_bytes(
                b"partial"
            )
            return 1

        self.runner = failed
        self.assertNotEqual(0, self.execute(max_tiles=4))
        index = bundle.read_json(self.output / "preview.json")
        self.assertEqual(1, len(index["tiles"]))
        old_attempts = list(self.output.glob("tiles/*/attempt-*/request.json"))
        originals = {path: path.read_bytes() for path in old_attempts}
        self.runner = normal
        try:
            code = self.execute(max_tiles=4)
        except ValueError:
            pass
        else:
            self.assertNotEqual(0, code)
        self.assertEqual(
            1, len(self.calls), "Closed failed tasks require explicit retry"
        )
        self.assertEqual(0, self.execute(max_tiles=4, retry_failed=True))
        self.assertEqual(
            4, len(bundle.read_json(self.output / "preview.json")["tiles"])
        )
        for path, original in originals.items():
            self.assertEqual(original, path.read_bytes())
        self.assertTrue(list(self.output.rglob("unpublished-payload.bin")))

    def test_abandoned_owner_recovers_without_pid_or_retry_flag_and_retains_record(
        self,
    ):
        import os
        import socket

        self.plan(layers="none")
        write_json(
            self.output / ".run.lock",
            {
                "processId": os.getpid(),
                "hostname": socket.gethostname(),
                "token": "dead-owner",
            },
        )
        self.assertEqual(0, self.execute())
        self.assertTrue(list(self.output.glob(".run.lock.stale-*")))

    def test_receipt_survives_controller_termination_before_index_publication(self):
        self.plan(layers="none", tile_blocks=64, spacing=8)
        normal = self.runner

        def terminated(path):
            request = bundle.read_json(path)
            self.calls.append(request)
            complete_task(Path(request["tasks"][0]["request"]))
            raise KeyboardInterrupt

        self.runner = terminated
        try:
            self.execute()
        except KeyboardInterrupt:
            pass
        self.runner = normal
        self.assertEqual(0, self.execute())
        self.assertEqual(
            1,
            len(self.calls),
            "A verified orphan receipt must be recovered without sampling again",
        )
        self.assertEqual(
            1, len(bundle.read_json(self.output / "preview.json")["tiles"])
        )

    def test_production_trusts_settings_and_explicit_reader_audits_profile(self):
        self.plan(layers="none", tile_blocks=32, spacing=8)
        self.assertEqual(0, self.execute())
        normal = self.runner

        def changed(path):
            request = bundle.read_json(path)
            self.calls.append(request)
            for task in request["tasks"]:
                task_path = Path(task["request"])
                complete_task(task_path)
                attempt = Path(bundle.read_json(task_path)["output"])
                worker_path = attempt / "worker-result.json"
                worker = bundle.read_json(worker_path)
                settings_path = attempt / worker["inputs"]["effectiveSettings"]["path"]
                settings = bundle.read_json(settings_path)
                settings["settings"]["sea_level"] += 1
                write_json(settings_path, settings)
                worker["inputs"]["effectiveSettings"] = reference(
                    attempt, settings_path
                )
                write_json(worker_path, worker)
            return 0

        self.runner = changed
        self.assertEqual(0, self.execute())
        self.runner = normal
        self.assertEqual(
            2, len(bundle.read_json(self.output / "preview.json")["tiles"])
        )
        with self.assertRaises(ValueError):
            bundle.read_regional_preview(self.output)

    def test_production_reports_observed_sources_and_explicit_reader_audits_them(self):
        self.plan(layers="none", tile_blocks=32, spacing=8)
        self.source_version = "c"
        self.assertEqual(0, self.execute())
        first = bundle.read_json(self.output / "preview.json")
        self.assertEqual("observed-compatible", first["sourceIdentity"]["status"])
        self.source_version = "d"
        self.assertEqual(0, self.execute())
        current = bundle.read_json(self.output / "preview.json")
        self.assertEqual("observed-mixed", current["sourceIdentity"]["status"])
        self.assertEqual(2, len(current["tiles"]))
        with self.assertRaisesRegex(ValueError, "Mixed source|mixed consumed"):
            bundle.read_regional_preview(self.output)

    def test_payload_without_receipt_requires_explicit_interrupted_retry(self):
        self.plan(layers="none", tile_blocks=64, spacing=8)
        normal = self.runner

        def terminated(path):
            request = bundle.read_json(path)
            self.calls.append(request)
            task = bundle.read_json(Path(request["tasks"][0]["request"]))
            (Path(task["output"]) / "unpublished-payload.bin").write_bytes(b"partial")
            raise KeyboardInterrupt

        self.runner = terminated
        with self.assertRaises(KeyboardInterrupt):
            self.execute()
        self.runner = normal
        with self.assertRaisesRegex(ValueError, "interrupted"):
            self.execute()
        self.assertEqual(1, len(self.calls))
        self.assertEqual(0, self.execute(retry_interrupted=True))
        self.assertEqual(2, len(self.calls))
        self.assertEqual(
            2, len(list(self.output.glob("tiles/*/attempt-*/request.json")))
        )
        self.assertTrue(list(self.output.rglob("unpublished-payload.bin")))

    def test_tampered_plan_refuses_resume_before_launch(self):
        self.plan(layers="none")
        path = self.output / "plan.json"
        plan = bundle.read_json(path)
        plan["layers"] = ["water"]
        write_json(path, plan)
        with self.assertRaisesRegex(ValueError, "digest"):
            self.execute()
        self.assertFalse(self.calls)

    def test_code_drift_during_worker_does_not_publish_its_receipt(self):
        self.plan(layers="none", tile_blocks=64, spacing=8)
        original = (self.output / "preview.json").read_bytes()
        normal = self.runner

        def changed(path):
            code = normal(path)
            regional_identity.code_identity.return_value = {
                "status": "complete",
                "sourceTreeSha256": "b" * 64,
            }
            return code

        self.runner = changed
        with self.assertRaisesRegex(ValueError, "changed|identity|checkout"):
            self.execute()
        self.assertEqual(original, (self.output / "preview.json").read_bytes())
        self.assertTrue(list(self.output.glob("tiles/*/attempt-*/worker-result.json")))
        self.assertEqual(
            "failed", bundle.read_json(self.output / "progress.json")["status"]
        )

    def test_unstarted_selected_task_stays_pending_and_needs_no_retry(self):
        plan = self.plan(layers="none", tile_blocks=32, spacing=8)
        normal = self.runner

        def failed_first(path):
            request = bundle.read_json(path)
            self.calls.append(request)
            first = bundle.read_json(Path(request["tasks"][0]["request"]))
            write_json(
                Path(first["output"]) / "worker-result.json",
                {
                    "schemaVersion": 1,
                    "kind": "preview-worker-result",
                    "id": first["id"],
                    "status": "failed",
                    "error": "synthetic first-task failure",
                },
            )
            return 1

        self.runner = failed_first
        self.assertEqual(1, self.execute(max_tiles=2))
        index = bundle.read_json(self.output / "preview.json")
        self.assertEqual(1, index["coverage"]["failedTiles"])
        self.assertEqual("failed", index["tileOutcomes"][plan["tiles"][0]["id"]])
        self.assertEqual("pending", index["tileOutcomes"][plan["tiles"][1]["id"]])
        self.assertEqual(2, index["lastBatch"]["selectedTiles"])
        self.assertEqual(1, index["lastBatch"]["attemptedTiles"])
        failed_request = Path(self.calls[0]["tasks"][0]["request"])
        original = failed_request.with_name("worker-result.json").read_bytes()
        self.runner = normal
        self.assertEqual(0, self.execute(tile_ids=[plan["tiles"][1]["id"]]))
        self.assertEqual(
            original, failed_request.with_name("worker-result.json").read_bytes()
        )
        self.assertEqual(
            "failed",
            bundle.read_json(self.output / "preview.json")["tileOutcomes"][
                plan["tiles"][0]["id"]
            ],
        )

    def test_complete_noop_resume_preserves_index_and_render_generation(self):
        self.plan(layers="topography", tile_blocks=64, spacing=8)
        self.assertEqual(0, self.execute())
        original = (self.output / "preview.json").read_bytes()
        renders = {
            path: bundle.digest(path)
            for path in (self.output / "tiled").rglob("*")
            if path.is_file()
        }
        self.assertTrue(renders)
        self.assertEqual(0, self.execute())
        self.assertEqual(1, len(self.calls))
        self.assertEqual(original, (self.output / "preview.json").read_bytes())
        self.assertEqual(
            renders,
            {
                path: bundle.digest(path)
                for path in (self.output / "tiled").rglob("*")
                if path.is_file()
            },
        )

    def test_resumed_render_updates_current_tiles_and_preserves_numeric_receipts(self):
        self.plan(layers="topography", tile_blocks=32, spacing=8)
        self.assertEqual(0, self.execute())
        first = bundle.read_json(self.output / "preview.json")
        old_root = self.output / Path(first["layers"]["topography"]["image"]).parents[1]
        numeric_path = self.output / first["tiles"][0]["workerResult"]["path"]
        immutable = numeric_path.read_bytes()
        self.assertEqual(0, self.execute())
        current = bundle.read_json(self.output / "preview.json")
        current_root = (
            self.output / Path(current["layers"]["topography"]["image"]).parents[1]
        )
        self.assertEqual(old_root, current_root)
        self.assertTrue(current_root.exists())
        self.assertFalse((self.output / "renders").exists())
        self.assertEqual(immutable, numeric_path.read_bytes())

        self.assertEqual(2, current["coverage"]["completeTiles"])

    def test_failed_render_preserves_previous_overview_and_numeric_receipts(self):
        import visualtest.maps.tiled.publisher as tiled_publisher

        self.plan(layers="topography", tile_blocks=32, spacing=8)
        self.assertEqual(0, self.execute())
        first = bundle.read_json(self.output / "preview.json")
        old_root = self.output / Path(first["layers"]["topography"]["image"]).parents[1]
        files = {
            path: bundle.digest(path)
            for path in old_root.rglob("*")
            if path.is_file() and path.suffix in (".png", ".js", ".json")
        }
        numeric_path = self.output / first["tiles"][0]["workerResult"]["path"]
        immutable = numeric_path.read_bytes()
        with patch.object(
            tiled_publisher,
            "render_native",
            side_effect=ValueError("synthetic renderer failure"),
        ):
            with self.assertRaisesRegex(ValueError, "renderer failure"):
                self.execute()
        self.assertEqual(
            files,
            {
                path: bundle.digest(path)
                for path in old_root.rglob("*")
                if path.is_file() and path.suffix in (".png", ".js", ".json")
            },
        )
        self.assertEqual(immutable, numeric_path.read_bytes())

        self.assertEqual(
            "failed", bundle.read_json(self.output / "progress.json")["status"]
        )


if __name__ == "__main__":
    unittest.main()
