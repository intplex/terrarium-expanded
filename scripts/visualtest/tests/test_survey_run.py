"""Bounded survey execution, backend selection and attempt options."""

import json
import os
from unittest.mock import patch

import visualtest.surveys.runner as runner
from visualtest.surveys.execution import process as execution_process
from visualtest.tests.support.survey import SurveyFixture, write


class SurveyRunTests(SurveyFixture):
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

    def test_server_only_checkout_cannot_run_or_retarget_a_client_plan(self):
        original = (self.directory / "plan.json").read_bytes()
        with (
            patch.object(
                execution_process,
                "_compatibility",
                return_value={"backends": ["server"]},
            ),
            self.assertRaisesRegex(ValueError, "client backend.*unavailable"),
        ):
            runner.execute_survey(self.directory)
        self.assertEqual([], self.calls)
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

        with patch.object(execution_process, "_command", side_effect=fail_analysis):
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

        with patch.object(execution_process, "_command", side_effect=no_finding):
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

    def test_active_or_partial_save_cannot_be_promoted_to_a_pass(self):
        self.corrupt = lambda manifest: manifest.update(serverClosedNormally=False)
        with self.assertRaisesRegex(ValueError, "normal save and closure"):
            runner.execute_survey(self.directory)
        self.assertNotIn("export", self.operations())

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
            execution_process._identify(
                f"Visual GameTest run: run-1; evidence: {self.repo / 'player-world'}"
            )
        self.assertIsNone(execution_process._identify("Unrelated run-1 log output"))

    def test_preflight_failure_without_run_identity_can_be_explicitly_retried(self):
        original = self.command

        def preflight(arguments, log, *callbacks):
            if arguments[2] == "run":
                self.calls.append(arguments)
                log.write_text("The launcher rejected setup before starting a game.\n")
                return {"exitCode": 1, "tail": "Setup rejected", "processId": 123}
            return original(arguments, log, *callbacks)

        with patch.object(execution_process, "_command", side_effect=preflight):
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
