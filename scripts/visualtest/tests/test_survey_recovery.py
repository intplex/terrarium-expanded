"""Survey interruption, host ownership and retained-producer recovery."""

from datetime import datetime, timezone
from unittest.mock import patch

import visualtest.surveys.runner as runner
from visualtest.surveys.execution import exports, ownership
from visualtest.surveys.execution import files as execution_files
from visualtest.tests.support.survey import SurveyFixture, write


class SurveyRecoveryTests(SurveyFixture):
    def test_interruption_blocks_new_world_until_recorded_producer_is_closed(self):
        self.interrupt = True
        with self.assertRaises(KeyboardInterrupt):
            runner.execute_survey(self.directory)
        self.assertEqual("interrupted", self.progress()["tiles"]["tile-0"]["state"])
        self.assertFalse((self.directory / ".run.lock").exists())
        self.calls.clear()
        with self.assertRaisesRegex(ValueError, "no final launcher"):
            runner.execute_survey(self.directory, retry_failed=True)
        self.assertEqual([], self.calls)
        run = self.runs[0]
        write(run / "launch-status.json", {"run_id": run.name, "status": "success"})
        self.interrupt = False
        self.assertEqual(0, runner.execute_survey(self.directory, tile_ids=["tile-0"]))
        self.assertEqual(["export"], self.operations())
        self.assertEqual(1, len(self.runs))

    def test_explicit_reboot_retry_preserves_partial_bytes_and_starts_new_world(self):
        old = self.unclean_attempt()
        original = {
            p.relative_to(old): p.read_bytes() for p in old.rglob("*") if p.is_file()
        }
        self.recovery_checks()
        self.assertEqual(
            0, runner.execute_survey(self.directory, retry_interrupted=True)
        )
        self.assertEqual(2, len(self.runs))
        self.assertNotEqual(old.name, self.progress()["tiles"]["tile-0"]["runId"])
        self.assertEqual(
            original,
            {p.relative_to(old): p.read_bytes() for p in old.rglob("*") if p.is_file()},
        )
        previous = self.progress()["tiles"]["tile-0"]["attempts"][0]
        self.assertEqual("interrupted", previous["state"])
        receipt = execution_files._read(
            self.directory / previous["interruptionReceipt"]
        )
        self.assertEqual("verified-host-restart", receipt["reasonCode"])
        self.assertFalse(receipt["normalClosureCertified"])
        self.assertFalse(receipt["scoredMetricsAdopted"])
        self.assertFalse((old / "launch-status.json").exists())
        self.assertEqual(["status", "run", "export"], self.operations())

    def test_interrupted_retry_requires_explicit_flag_even_after_reboot(self):
        self.unclean_attempt()
        self.recovery_checks()
        with self.assertRaisesRegex(ValueError, "no final launcher"):
            runner.execute_survey(self.directory, retry_failed=True)
        self.assertEqual([], self.calls)
        self.assertFalse((self.directory / "interruptions").exists())

    def test_interrupted_retry_refuses_live_controller_and_unknown_boot(self):
        self.unclean_attempt()
        self.recovery_checks(alive=True)
        with self.assertRaisesRegex(ValueError, "controller is alive"):
            runner.execute_survey(self.directory, retry_interrupted=True)
        with (
            patch.object(ownership, "_pid_alive", return_value=False),
            patch.object(ownership, "_booted_at", return_value=None),
            self.assertRaisesRegex(ValueError, "Cannot verify a host restart"),
        ):
            runner.execute_survey(self.directory, retry_interrupted=True)
        self.assertEqual([], self.calls)

    def test_dead_controller_without_new_host_boot_cannot_abandon_orphan_game(self):
        self.unclean_attempt()
        self.recovery_checks()
        with (
            patch.object(
                ownership,
                "_booted_at",
                return_value=datetime(2026, 12, 12, 16, tzinfo=timezone.utc),
            ),
            self.assertRaisesRegex(ValueError, "Cannot verify a host restart"),
        ):
            runner.execute_survey(self.directory, retry_interrupted=True)
        self.assertEqual([], self.calls)

    def test_reboot_retry_refuses_foreign_path_and_changed_scenario(self):
        old = self.unclean_attempt()
        self.recovery_checks()
        progress = self.progress()
        original = progress["tiles"]["tile-0"]["runDirectory"]
        progress["tiles"]["tile-0"]["runDirectory"] = "../unrelated-save"
        write(self.directory / "progress.json", progress)
        with self.assertRaisesRegex(ValueError, "exact owned run directory"):
            runner.execute_survey(self.directory, retry_interrupted=True)
        progress["tiles"]["tile-0"]["runDirectory"] = original
        write(self.directory / "progress.json", progress)
        (old / "scenario.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "exact scenario bytes differ"):
            runner.execute_survey(self.directory, retry_interrupted=True)
        self.assertEqual([], self.calls)

    def test_reboot_retry_preserves_other_completed_tile(self):
        runner.execute_survey(self.directory)
        completed = self.progress()["tiles"]["tile-0"]
        self.unclean_attempt("tile-1")
        self.recovery_checks()
        self.assertEqual(
            0, runner.execute_survey(self.directory, retry_interrupted=True)
        )
        self.assertEqual(completed, self.progress()["tiles"]["tile-0"])
        self.assertEqual(3, len(self.runs))
        self.assertEqual("complete", self.progress()["status"])

    def test_reboot_retry_refuses_active_review_owner(self):
        old = self.unclean_attempt()
        write(
            old / "review-session.json",
            {"parentRunId": old.name, "processId": 456, "state": "ready"},
        )
        self.recovery_checks()
        with (
            patch.object(ownership, "_pid_alive", side_effect=lambda pid: pid == 456),
            self.assertRaisesRegex(ValueError, "active or unknown review owner"),
        ):
            runner.execute_survey(self.directory, retry_interrupted=True)
        self.assertEqual([], self.calls)

    def test_reboot_retry_refuses_unknown_review_identity(self):
        old = self.unclean_attempt()
        write(old / "review-session.json", {})
        self.recovery_checks()
        with self.assertRaisesRegex(ValueError, "active or unknown review owner"):
            runner.execute_survey(self.directory, retry_interrupted=True)
        self.assertEqual([], self.calls)

    def test_reboot_retry_refuses_mismatched_recorded_run_identity(self):
        old = self.unclean_attempt()
        write(old / "manifest.json", {"runId": "different-run", "status": "incomplete"})
        self.recovery_checks()
        with self.assertRaisesRegex(
            ValueError, "identities or exact scenario bytes differ"
        ):
            runner.execute_survey(self.directory, retry_interrupted=True)
        self.assertEqual([], self.calls)

    def test_failed_postprocessing_resumes_closed_world_without_regeneration(self):
        original = exports._export
        with patch.object(
            exports, "_export", side_effect=OSError("copy sharing failed")
        ):
            self.assertEqual(1, runner.execute_survey(self.directory))
        self.assertEqual("failed", self.progress()["tiles"]["tile-0"]["state"])
        self.calls.clear()
        self.assertEqual(
            0,
            runner.execute_survey(
                self.directory, tile_ids=["tile-0"], retry_failed=True, export=False
            ),
        )
        self.assertEqual(["export"], self.operations())
        self.assertEqual(1, len(self.runs))
        self.assertIs(exports._export, original)

    def test_closed_failed_partial_metadata_is_not_adopted_but_can_be_retried(self):
        self.producer_failed = True
        self.corrupt = lambda manifest: manifest.update(scenarioSha256="0" * 64)
        self.assertEqual(1, runner.execute_survey(self.directory))
        tile = self.progress()["tiles"]["tile-0"]
        self.assertEqual("failed", tile["state"])
        self.assertFalse(tile["identityVerified"])
        self.assertEqual("unverified", tile["runStatus"])
        self.assertIn(
            "No scored metrics are adopted",
            tile["components"]["identity"]["explanation"],
        )
        self.corrupt = None
        self.producer_failed = False
        self.assertEqual(
            0,
            runner.execute_survey(
                self.directory, tile_ids=["tile-0"], retry_failed=True
            ),
        )
        tile = self.progress()["tiles"]["tile-0"]
        self.assertEqual("run-2", tile["runId"])
        self.assertFalse(tile["attempts"][0]["identityVerified"])
