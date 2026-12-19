"""Survey orchestration contracts with disposable file fixtures, never Minecraft."""

import contextlib
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

SPEC = importlib.util.spec_from_file_location(
    "visualtest_survey_run", Path(__file__).resolve().parents[1] / "lib/survey_run.py"
)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


class SurveyRunTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.repo = Path(self.temporary.name)
        self.directory = self.repo / "survey"
        self.directory.mkdir()
        self.calls, self.runs = [], []
        self.unsupported, self.producer_failed = False, False
        self.interrupt, self.corrupt = False, None
        self.plan = {"schemaVersion": 1, "surveyId": "fixture", "tiles": []}
        for i in range(2):
            bounds = {
                "minX": -32 + i * 16,
                "minZ": -16,
                "maxXExclusive": -16 + i * 16,
                "maxZExclusive": 0,
            }
            scenario = {
                "id": f"tile-{i}",
                "seed": "7123456",
                "region": {"blockBounds": bounds},
            }
            path = self.directory / f"scenarios/tile-{i}.json"
            write(path, scenario)
            self.plan["tiles"].append(
                {
                    "id": f"tile-{i}",
                    "scenarioPath": f"scenarios/tile-{i}.json",
                    "scenarioSha256": runner._sha(path),
                    "bounds": bounds,
                }
            )
        self.plan["planDigest"] = hashlib.sha256(
            json.dumps(self.plan, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        write(self.directory / "plan.json", self.plan)
        self.addCleanup(patch.stopall)
        patch.object(runner, "PROJECT_ROOT", self.repo).start()
        patch.object(runner, "_command", side_effect=self.command).start()
        self.stdout = contextlib.redirect_stdout(io.StringIO())
        self.stdout.__enter__()
        self.addCleanup(self.stdout.__exit__, None, None, None)

    def progress(self):
        return json.loads((self.directory / "progress.json").read_text())

    def create_run(self, scenario_path):
        identifier = f"run-{len(self.runs) + 1}"
        run = self.repo / "build/visual-tests" / identifier
        self.runs.append(run)
        scenario = json.loads(Path(scenario_path).read_text())
        run.mkdir(parents=True)
        shutil.copyfile(scenario_path, run / "scenario.json")
        status = "failed" if self.producer_failed else "passed"
        manifest = {
            "runId": identifier,
            "scenarioId": scenario["id"],
            "scenarioSha256": runner._sha(scenario_path),
            "requestedSeed": scenario["seed"],
            "region": {
                "interior": scenario["region"]["blockBounds"],
                "completion": {"complete": True},
            },
            "runtime": {"core_only": True},
            "finishedAt": "2026-12-12T19:00:00Z",
            "serverClosedNormally": not self.producer_failed,
            "liveSaveCompleted": not self.producer_failed,
        }
        identity = {
            name: self.plan[name] for name in runner.BACKEND_FIELDS if name in self.plan
        }
        manifest.update(identity)
        if identity:
            write(run / "launch.json", {"run_id": identifier, **identity})
        if self.corrupt:
            self.corrupt(manifest)
        write(run / "manifest.json", manifest)
        write(run / "results.json", {"runId": identifier, "status": status, **identity})
        write(
            run / "launch-status.json",
            {
                "run_id": identifier,
                "finished_at": "2026-12-12T19:00:00Z",
                "status": "failed" if self.producer_failed else "success",
                **identity,
            },
        )
        for relative in (
            "images/surface.png",
            "data/columns.json.gz",
            "runtime/earth-world/level.dat",
            "report.html",
        ):
            path = run / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fixture")
        return run

    def command(self, arguments, log, on_line=None, on_start=None):
        self.calls.append(arguments)
        operation = arguments[2]
        if operation == "status":
            text = json.dumps(
                {
                    "supported": not self.unsupported,
                    "enabled": not self.unsupported,
                    "reason": "Unsupported test backend",
                }
            )
            log.write_text(text)
            return {"exitCode": 0, "tail": text, "processId": 123}
        if operation == "run":
            self.assertNotIn("--live", arguments)
            run = self.create_run(arguments[3])
            text = f"Visual GameTest run: {run.name}; evidence: {run}\n"
            log.write_text(text)
            if on_start:
                on_start(123)
            if on_line:
                on_line(text)
            if self.interrupt:
                (run / "launch-status.json").unlink()
                raise KeyboardInterrupt
            return {
                "exitCode": 1 if self.producer_failed else 0,
                "tail": text,
                "processId": 123,
            }
        if operation == "analyze":
            run = Path(arguments[arguments.index("--run") + 1])
            name = arguments[arguments.index("--finding-id") + 1]
            write(
                run / f"reviews/{name}.json",
                {
                    "runId": run.name,
                    "analysisCompleted": True,
                    "geography": {"status": "measured"},
                },
            )
            log.write_text("Analysis retained\n")
            return {"exitCode": 0, "tail": "", "processId": 123}
        if operation == "export":
            run = Path(arguments[arguments.index("--run") + 1])
            destination = (
                self.repo / "documentation/visualtest/evidence/runs" / run.name
            )
            shutil.copytree(run, destination)
            result = json.loads((run / "results.json").read_text())
            launch = json.loads((run / "launch-status.json").read_text())
            write(
                destination / "retention.json",
                {
                    "runId": run.name,
                    "status": "complete",
                    "runStatus": result["status"],
                    "launcherStatus": launch["status"],
                },
            )
            log.write_text("Export retained\n")
            return {"exitCode": 0, "tail": "", "processId": 123}
        raise AssertionError(f"Unexpected command {arguments}")

    def operations(self):
        return [command[2] for command in self.calls]

    def select_backend(self, requested="auto", resolved="server"):
        self.plan.update(
            requestedBackend=requested, resolvedBackend=resolved, screenshots=False
        )
        self.plan.pop("planDigest")
        self.plan["planDigest"] = hashlib.sha256(
            json.dumps(self.plan, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        write(self.directory / "plan.json", self.plan)

    def test_new_plan_pins_backend_and_original_request_across_failed_retry(self):
        self.select_backend()
        self.producer_failed = True
        self.assertEqual(1, runner.execute_survey(self.directory, export=False))
        self.producer_failed = False
        self.assertEqual(
            0,
            runner.execute_survey(
                self.directory, tile_ids=["tile-0"], retry_failed=True, export=False
            ),
        )
        record = self.progress()["tiles"]["tile-0"]
        for attempt in [record, *record["attempts"]]:
            self.assertEqual("auto", attempt["requestedBackend"])
            self.assertEqual("server", attempt["resolvedBackend"])
        for command in self.calls:
            if command[2] == "run":
                self.assertEqual("auto", command[command.index("--backend") + 1])
                self.assertEqual(
                    "server", command[command.index("--resolved-backend") + 1]
                )
        self.assertEqual(0, runner.execute_survey(self.directory, tile_ids=["tile-0"]))

    def test_legacy_plan_remains_client_and_plan_bytes_are_unchanged(self):
        original = (self.directory / "plan.json").read_bytes()
        self.assertEqual(0, runner.execute_survey(self.directory, export=False))
        command = next(command for command in self.calls if command[2] == "run")
        self.assertEqual("client", command[command.index("--backend") + 1])
        self.assertEqual("client", command[command.index("--resolved-backend") + 1])
        self.assertEqual(original, (self.directory / "plan.json").read_bytes())

    def test_resuming_cannot_adopt_a_producer_from_another_backend(self):
        self.select_backend()
        self.assertEqual(0, runner.execute_survey(self.directory, export=False))
        launch = self.runs[0] / "launch.json"
        document = json.loads(launch.read_text())
        document.update(requestedBackend="client", resolvedBackend="client")
        write(launch, document)
        self.calls.clear()
        with self.assertRaisesRegex(ValueError, "backend differs"):
            runner.execute_survey(self.directory)
        self.assertEqual([], self.calls)

    def test_new_plans_require_explicit_producer_backend_identity(self):
        self.select_backend()
        self.corrupt = lambda manifest: manifest.pop("resolvedBackend")
        with self.assertRaisesRegex(ValueError, "missing.*backend identity"):
            runner.execute_survey(self.directory, export=False)
        self.assertNotEqual("complete", self.progress()["tiles"]["tile-0"]["state"])
        self.assertTrue(self.runs[0].is_dir())

    def test_resume_rejects_modified_attempt_backend_before_launch(self):
        self.select_backend()
        runner.execute_survey(self.directory, export=False)
        progress = self.progress()
        progress["tiles"]["tile-0"].update(
            requestedBackend="client", resolvedBackend="client"
        )
        write(self.directory / "progress.json", progress)
        self.calls.clear()
        with self.assertRaisesRegex(ValueError, "backend differs"):
            runner.execute_survey(self.directory)
        self.assertEqual([], self.calls)

    def test_default_budget_generates_one_tile_and_does_not_claim_full_survey(self):
        self.assertEqual(0, runner.execute_survey(self.directory))
        progress = self.progress()
        self.assertEqual("partial", progress["status"])
        self.assertEqual(["status", "run", "export"], self.operations())
        self.assertEqual({"tile-0"}, set(progress["tiles"]))
        tile = progress["tiles"]["tile-0"]
        self.assertEqual("complete", tile["state"])
        self.assertEqual("passed", tile["runStatus"])
        self.assertIn("exportDirectory", tile)
        self.assertFalse((self.directory / ".run.lock").exists())

    def test_resume_skips_completed_worlds_and_selects_next_pending_tile(self):
        runner.execute_survey(self.directory)
        initial = self.runs[0] / "scenario.json"
        original = initial.read_bytes()
        self.calls.clear()
        self.assertEqual(0, runner.execute_survey(self.directory))
        self.assertEqual("complete", self.progress()["status"])
        self.assertEqual(2, len(self.runs))
        self.assertEqual(original, initial.read_bytes())
        self.calls.clear()
        self.assertEqual(0, runner.execute_survey(self.directory))
        self.assertEqual([], self.calls)

    def test_geography_and_source_flags_are_opt_in_and_recorded(self):
        runner.execute_survey(
            self.directory, geography=True, source_provenance=True, export=False
        )
        self.assertEqual(["status", "run", "analyze"], self.operations())
        self.assertIn("--source-provenance", self.calls[1])
        self.assertIn("--geography", self.calls[2])
        tile = self.progress()["tiles"]["tile-0"]
        self.assertEqual("reviews/survey-1.json", tile["findingPath"])
        self.assertEqual("not_requested", tile["components"]["export"]["status"])

    def test_failed_analysis_retry_preserves_original_work_without_repeated_flags(self):
        def fail_analysis(arguments, log, on_line=None, on_start=None):
            if arguments[2] == "analyze":
                self.calls.append(arguments)
                log.write_text("Analysis failed\n")
                return {"exitCode": 1, "tail": "Analysis failed", "processId": 123}
            return self.command(arguments, log, on_line, on_start)

        with patch.object(runner, "_command", side_effect=fail_analysis):
            self.assertEqual(
                1,
                runner.execute_survey(
                    self.directory, geography=True, source_provenance=True, export=False
                ),
            )
            self.calls.clear()
            self.assertEqual(
                1,
                runner.execute_survey(
                    self.directory, tile_ids=["tile-0"], retry_failed=True
                ),
            )
            self.assertEqual(["analyze"], self.operations())
            self.assertEqual("failed", self.progress()["tiles"]["tile-0"]["state"])
        self.calls.clear()
        self.assertEqual(
            0,
            runner.execute_survey(
                self.directory, tile_ids=["tile-0"], retry_failed=True
            ),
        )
        self.assertEqual(["analyze"], self.operations())
        self.assertEqual(1, len(self.runs))
        tile = self.progress()["tiles"]["tile-0"]
        self.assertEqual("complete", tile["state"])
        self.assertEqual("passed", tile["components"]["analysis"]["status"])
        self.assertEqual("not_requested", tile["components"]["export"]["status"])
        self.assertEqual(
            {"geography": True, "sourceProvenance": True, "export": False},
            tile["options"],
        )

    def test_successful_analysis_exit_without_finding_does_not_complete_tile(self):
        def no_finding(arguments, log, on_line=None, on_start=None):
            if arguments[2] == "analyze":
                self.calls.append(arguments)
                log.write_text("No finding retained\n")
                return {"exitCode": 0, "tail": "", "processId": 123}
            return self.command(arguments, log, on_line, on_start)

        with patch.object(runner, "_command", side_effect=no_finding):
            self.assertEqual(
                1, runner.execute_survey(self.directory, geography=True, export=False)
            )
        tile = self.progress()["tiles"]["tile-0"]
        self.assertEqual("failed", tile["state"])
        self.assertEqual("failed", tile["components"]["analysis"]["status"])

    def test_failed_generation_retry_retains_source_analysis_and_export_options(self):
        self.producer_failed = True
        self.assertEqual(
            1,
            runner.execute_survey(
                self.directory, geography=True, source_provenance=True, export=False
            ),
        )
        self.producer_failed = False
        self.calls.clear()
        self.assertEqual(
            0,
            runner.execute_survey(
                self.directory, tile_ids=["tile-0"], retry_failed=True
            ),
        )
        self.assertEqual(["status", "run", "analyze"], self.operations())
        self.assertIn("--source-provenance", self.calls[1])
        tile = self.progress()["tiles"]["tile-0"]
        self.assertEqual("complete", tile["state"])
        self.assertEqual("not_requested", tile["components"]["export"]["status"])
        self.assertTrue(tile["options"]["geography"])
        self.assertTrue(tile["options"]["sourceProvenance"])

    def test_failure_is_retained_and_retry_requires_an_explicit_new_attempt(self):
        self.producer_failed = True
        self.assertEqual(1, runner.execute_survey(self.directory, max_tiles=2))
        tile = self.progress()["tiles"]["tile-0"]
        self.assertEqual("failed", tile["state"])
        self.assertEqual("failed", tile["runStatus"])
        self.assertIn("exportDirectory", tile)
        self.assertEqual(1, len(self.runs))
        self.calls.clear()
        runner.execute_survey(self.directory, tile_ids=["tile-0"])
        self.assertEqual([], self.calls)
        self.producer_failed = False
        self.assertEqual(
            0,
            runner.execute_survey(
                self.directory, tile_ids=["tile-0"], retry_failed=True
            ),
        )
        tile = self.progress()["tiles"]["tile-0"]
        self.assertEqual("complete", tile["state"])
        self.assertEqual("run-1", tile["attempts"][0]["runId"])
        self.assertEqual("run-2", tile["runId"])

    def test_disabled_backend_never_starts_a_world(self):
        self.unsupported = True
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            runner.execute_survey(self.directory)
        self.assertEqual(["status"], self.operations())
        self.assertEqual([], self.runs)

    def test_changed_scenario_or_plan_is_rejected_before_any_process(self):
        scenario = self.directory / self.plan["tiles"][0]["scenarioPath"]
        scenario.write_text(scenario.read_text() + " ")
        with self.assertRaisesRegex(ValueError, "Scenario bytes changed"):
            runner.execute_survey(self.directory)
        self.assertEqual([], self.calls)
        self.plan["zoom"] = 12
        write(self.directory / "plan.json", self.plan)
        with self.assertRaisesRegex(ValueError, "digest differs"):
            runner.execute_survey(self.directory)

    def test_exact_producer_bounds_and_scenario_identity_must_match(self):
        self.corrupt = lambda manifest: manifest.update(scenarioSha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "scenario differs"):
            runner.execute_survey(self.directory)
        self.assertNotIn("export", self.operations())
        self.assertEqual("in_progress", self.progress()["tiles"]["tile-0"]["state"])

    def test_live_lock_refuses_concurrent_executor_without_changing_owner(self):
        lock = self.directory / ".run.lock"
        write(lock, {"processId": os.getpid(), "planDigest": self.plan["planDigest"]})
        original = lock.read_bytes()
        with self.assertRaisesRegex(ValueError, "Another survey executor"):
            runner.execute_survey(self.directory)
        self.assertEqual(original, lock.read_bytes())
        self.assertEqual([], self.calls)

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

    def test_active_or_partial_save_cannot_be_promoted_to_a_pass(self):
        self.corrupt = lambda manifest: manifest.update(serverClosedNormally=False)
        with self.assertRaisesRegex(ValueError, "normal save and closure"):
            runner.execute_survey(self.directory)
        self.assertNotIn("export", self.operations())

    def unclean_attempt(self, tile_id="tile-0"):
        self.interrupt = True
        with self.assertRaises(KeyboardInterrupt):
            runner.execute_survey(self.directory, tile_ids=[tile_id])
        self.interrupt = False
        progress = self.progress()
        progress["tiles"][tile_id]["startedAt"] = "2026-12-12T17:00:00Z"
        write(self.directory / "progress.json", progress)
        run = self.runs[-1]
        write(run / "manifest.json", {"runId": run.name, "status": "incomplete"})
        write(
            run / "results.json",
            {"runId": run.name, "status": "incomplete", "phase": "setup"},
        )
        self.calls.clear()
        return run

    def recovery_checks(self, alive=False):
        patch.object(runner, "_pid_alive", return_value=alive).start()
        patch.object(
            runner,
            "_booted_at",
            return_value=datetime(2026, 12, 12, 18, tzinfo=timezone.utc),
        ).start()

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
        receipt = runner._read(self.directory / previous["interruptionReceipt"])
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
            patch.object(runner, "_pid_alive", return_value=False),
            patch.object(runner, "_booted_at", return_value=None),
            self.assertRaisesRegex(ValueError, "Cannot verify a host restart"),
        ):
            runner.execute_survey(self.directory, retry_interrupted=True)
        self.assertEqual([], self.calls)

    def test_dead_controller_without_new_host_boot_cannot_abandon_orphan_game(self):
        self.unclean_attempt()
        self.recovery_checks()
        with (
            patch.object(
                runner,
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
            patch.object(runner, "_pid_alive", side_effect=lambda pid: pid == 456),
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
        original = runner._export
        with patch.object(
            runner, "_export", side_effect=OSError("copy sharing failed")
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
        self.assertIs(runner._export, original)

    def test_literal_options_remain_native_arguments_and_never_a_shell(self):
        path = self.repo / "accepted & eula.txt"
        runner.execute_survey(
            self.directory,
            runner_options={
                "eula": path,
                "gradle_user_home": self.repo / "cache & deps",
                "offline": True,
            },
            export=False,
        )
        command = next(call for call in self.calls if call[2] == "run")
        self.assertEqual(str(path), command[command.index("--eula") + 1])
        self.assertEqual(
            str(self.repo / "cache & deps"),
            command[command.index("--gradle-user-home") + 1],
        )
        self.assertIn("--offline", command)

    def test_invalid_budget_selection_and_progress_never_launch(self):
        for budget in (True, 0, -1, 4097):
            with self.assertRaises(ValueError):
                runner.execute_survey(self.directory, max_tiles=budget)
        for selection in (["unknown"], ["tile-0", "tile-0"], []):
            with self.assertRaises(ValueError):
                runner.execute_survey(self.directory, tile_ids=selection)
        write(
            self.directory / "progress.json",
            {"schemaVersion": 1, "planDigest": "other", "tiles": {}},
        )
        with self.assertRaisesRegex(ValueError, "another or modified"):
            runner.execute_survey(self.directory)
        self.assertEqual([], self.calls)

    def test_announced_identity_must_be_the_exact_owned_run_path(self):
        with self.assertRaisesRegex(ValueError, "unexpected run"):
            runner._identify(
                f"Visual GameTest run: run-1; evidence: {self.repo / 'player-world'}"
            )
        self.assertIsNone(runner._identify("Unrelated run-1 log output"))

    def test_preflight_failure_without_run_identity_can_be_explicitly_retried(self):
        original = self.command

        def preflight(arguments, log, *callbacks):
            if arguments[2] == "run":
                self.calls.append(arguments)
                log.write_text("The launcher rejected setup before starting a game.\n")
                return {"exitCode": 1, "tail": "Setup rejected", "processId": 123}
            return original(arguments, log, *callbacks)

        with patch.object(runner, "_command", side_effect=preflight):
            self.assertEqual(1, runner.execute_survey(self.directory))
        tile = self.progress()["tiles"]["tile-0"]
        self.assertEqual("failed", tile["state"])
        self.assertNotIn("runId", tile)
        self.assertIn(
            "before announcing", tile["components"]["generation"]["explanation"]
        )
        self.assertEqual(
            0,
            runner.execute_survey(
                self.directory, tile_ids=["tile-0"], retry_failed=True
            ),
        )
        self.assertEqual(1, len(self.runs))
        self.assertEqual(2, self.progress()["tiles"]["tile-0"]["attemptNumber"])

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


class SurveyCommandOutputTests(unittest.TestCase):
    def test_warning_does_not_hide_later_unclassified_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output, errors = io.StringIO(), io.StringIO()
            with (
                patch.object(runner, "PROJECT_ROOT", root),
                patch.dict(os.environ, {"VISUALTEST_OUTPUT_LEVEL": "normal"}),
                contextlib.redirect_stdout(output),
                contextlib.redirect_stderr(errors),
            ):
                result = runner._command(
                    [
                        sys.executable,
                        "-c",
                        "print('WARNING: harmless earlier issue'); print('Malformed archive prevented analysis'); exit(7)",
                    ],
                    root / "command.log",
                )
            self.assertEqual(7, result["exitCode"])
            self.assertIn("WARNING: harmless earlier issue", output.getvalue())
            self.assertIn("Malformed archive prevented analysis", errors.getvalue())

    def test_normal_output_keeps_warnings_crash_and_failure_log(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            log = root / "failure.log"
            output, errors = io.StringIO(), io.StringIO()
            with (
                patch.object(runner, "PROJECT_ROOT", root),
                patch.dict(os.environ, {"VISUALTEST_OUTPUT_LEVEL": "normal"}),
                contextlib.redirect_stdout(output),
                contextlib.redirect_stderr(errors),
            ):
                result = runner._command(
                    [
                        sys.executable,
                        "-c",
                        "print('Routine progress'); print('WARNING: source delayed'); "
                        "print('ERROR: capture crashed'); print('    at fixture.capture'); exit(2)",
                    ],
                    log,
                )
            self.assertEqual(2, result["exitCode"])
            self.assertNotIn("Routine progress", output.getvalue())
            self.assertIn("WARNING: source delayed", output.getvalue())
            self.assertIn("ERROR: capture crashed", output.getvalue())
            self.assertIn("at fixture.capture", output.getvalue())
            self.assertIn(str(log), errors.getvalue())
            self.assertIn("Routine progress", log.read_text())

    def test_debug_forwards_every_line_and_normal_retains_silent_failure_tail(self):
        for level, code in (("debug", 0), ("normal", 3)):
            with self.subTest(level=level), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                output, errors = io.StringIO(), io.StringIO()
                with (
                    patch.object(runner, "PROJECT_ROOT", root),
                    patch.dict(os.environ, {"VISUALTEST_OUTPUT_LEVEL": level}),
                    contextlib.redirect_stdout(output),
                    contextlib.redirect_stderr(errors),
                ):
                    result = runner._command(
                        [
                            sys.executable,
                            "-c",
                            f"print('Routine progress'); exit({code})",
                        ],
                        root / "command.log",
                    )
                self.assertEqual(code, result["exitCode"])
                self.assertIn(
                    "Routine progress",
                    output.getvalue() if level == "debug" else errors.getvalue(),
                )


if __name__ == "__main__":
    unittest.main()
