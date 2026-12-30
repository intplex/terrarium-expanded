"""Public CLI contracts: literal arguments, path resolution, and exit status."""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import visualtest.commands.entrypoint as cli
from visualtest.commands import worlds
from visualtest.runtime import paths, process


class CliTests(unittest.TestCase):
    def test_root_eula_selection_preserves_explicit_override_and_legacy_fallback(self):
        scenario = (
            paths.PROJECT_ROOT
            / "fabric/src/gametest/resources/scenarios/bundled-defaults.json"
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with (
                patch.object(paths, "PROJECT_ROOT", root),
                patch.object(process, "gradle", return_value=0) as gradle,
            ):
                self.assertEqual(0, cli.main(["run", str(scenario)]))
                self.assertEqual(
                    str(root / "build/visual-test-config/eula.txt"),
                    gradle.call_args.args[2]["visualTestEulaFile"],
                )
                local = root / "eula.txt"
                local.write_text("eula=true\n", encoding="utf-8")
                self.assertEqual(0, cli.main(["run", str(scenario)]))
                self.assertEqual(
                    str(local), gradle.call_args.args[2]["visualTestEulaFile"]
                )
                explicit = root / "explicit-eula.txt"
                self.assertEqual(
                    0, cli.main(["run", str(scenario), "--eula", str(explicit)])
                )
                self.assertEqual(
                    str(explicit), gradle.call_args.args[2]["visualTestEulaFile"]
                )

    def test_backend_routes_from_requested_operations_without_display_detection(self):
        for backend, flags, expected in (
            ("auto", [], "server"),
            ("auto", ["--screenshots"], "client"),
            ("auto", ["--live"], "client"),
            ("server", [], "server"),
            ("client", [], "client"),
        ):
            with (
                self.subTest(backend=backend, flags=flags),
                patch.object(process, "gradle", return_value=0) as gradle,
                patch.dict(
                    os.environ, {"DISPLAY": ":99", "WAYLAND_DISPLAY": "wayland-0"}
                ),
            ):
                # This catalogue scenario has captures even when none are requested.
                self.assertEqual(
                    0,
                    cli.main(["run", "bundled-defaults", "--backend", backend, *flags]),
                )
                settings = gradle.call_args.args[2]
                self.assertEqual(expected, settings["visualTestBackend"])
                self.assertEqual(backend, settings["visualTestRequestedBackend"])

    def test_explicit_server_rejects_graphical_operations_before_launch(self):
        for flag in ("--screenshots", "--live"):
            with (
                self.subTest(flag=flag),
                patch.object(process, "gradle") as gradle,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(1, cli.main(["run", "--backend", "server", flag]))
                gradle.assert_not_called()

    def test_survey_resolution_cannot_change_during_execution(self):
        with (
            patch.object(process, "gradle") as gradle,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(
                1,
                cli.main(["run", "--backend", "auto", "--resolved-backend", "client"]),
            )
            gradle.assert_not_called()

    def test_server_failure_is_propagated_without_client_retry(self):
        with patch.object(process, "gradle", return_value=17) as gradle:
            self.assertEqual(17, cli.main(["run"]))
            self.assertEqual(1, gradle.call_count)

    def test_structure_switch_is_explicit_and_defaults_to_the_scenario(self):
        for value, expected in (("scenario", None), ("on", "true"), ("off", "false")):
            with (
                self.subTest(value=value),
                patch.object(process, "gradle", return_value=0) as gradle,
            ):
                self.assertEqual(
                    0, cli.main(["run", "bundled-defaults", "--structures", value])
                )
                self.assertEqual(
                    expected, gradle.call_args.args[2].get("visualTestStructures")
                )

    def test_survey_structure_choice_is_recorded_during_planning(self):
        for value, expected in (("scenario", None), ("on", True), ("off", False)):
            planner = unittest.mock.Mock(
                return_value={
                    "surveyId": "s",
                    "mode": "contiguous",
                    "coverage": {},
                    "cost": {},
                }
            )
            with (
                self.subTest(value=value),
                patch.dict(
                    "sys.modules",
                    {"visualtest.surveys.plan": SimpleNamespace(plan_survey=planner)},
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(
                    0,
                    cli.main(
                        [
                            "survey",
                            "plan",
                            "--block-bounds",
                            "0",
                            "0",
                            "16",
                            "16",
                            "--output",
                            "unused",
                            "--structures",
                            value,
                        ]
                    ),
                )
            self.assertIs(expected, planner.call_args.kwargs["structures"])
            self.assertEqual("auto", planner.call_args.kwargs["backend"])

    def test_output_level_works_at_each_command_depth_and_is_inherited(self):
        for arguments in (
            ["--output-level", "debug", "status"],
            ["status", "--output-level", "debug"],
        ):
            with (
                self.subTest(arguments=arguments),
                patch.dict(os.environ, {"VISUALTEST_OUTPUT_LEVEL": "normal"}),
                patch.object(
                    process,
                    "gradle",
                    side_effect=lambda args, tasks: 0
                    if os.environ["VISUALTEST_OUTPUT_LEVEL"]
                    == args.output_level
                    == "debug"
                    else 1,
                ),
            ):
                self.assertEqual(0, cli.main(arguments))
                self.assertEqual("normal", os.environ["VISUALTEST_OUTPUT_LEVEL"])
        args = cli.parser().parse_args(
            ["survey", "report", "unused", "--output-level", "debug"]
        )
        self.assertEqual("debug", args.output_level)

    def test_help_names_the_workflow_without_starting_a_process(self):
        output = io.StringIO()
        with (
            patch.object(process, "execute") as execute,
            contextlib.redirect_stdout(output),
        ):
            with self.assertRaises(SystemExit) as result:
                cli.main(["--help"])
        self.assertEqual(result.exception.code, 0)
        for command in (
            "status",
            "run",
            "capture",
            "finish",
            "analyze",
            "export",
            "check",
            "survey",
        ):
            self.assertIn(command, output.getvalue())
        execute.assert_not_called()

    def test_survey_plan_defaults_to_offline_arctic_cost_estimation(self):
        plan = {
            "surveyId": "arctic",
            "mode": "sampled",
            "coverage": {"fraction": 0.1},
            "cost": {"tileCount": 6},
        }
        with (
            patch("visualtest.surveys.plan.plan_survey", return_value=plan) as planner,
            patch.object(process, "execute") as execute,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(
                0,
                cli.main(
                    [
                        "survey",
                        "plan",
                        "--preset",
                        "canadian-arctic",
                        "--output",
                        "survey evidence",
                        "--sample-grid",
                        "3",
                        "2",
                    ]
                ),
            )
            kwargs = planner.call_args.kwargs
        self.assertEqual([-141, 65, -60, 84], kwargs["bounds"])
        self.assertEqual([3, 2], kwargs["sample_grid"])
        self.assertEqual(8, kwargs["zoom"])
        self.assertEqual("maps", kwargs["evidence_mode"])
        self.assertFalse(kwargs["captures"])
        self.assertEqual(8, kwargs["blocks_per_pixel"])
        execute.assert_not_called()

    def test_initial_screenshots_are_disabled_unless_requested(self):
        for arguments, expected in [([], "false"), (["--screenshots"], "true")]:
            with (
                self.subTest(arguments=arguments),
                patch.object(process, "gradle", return_value=0) as gradle,
            ):
                self.assertEqual(
                    0, cli.main(["run", "gibraltar-z10-vanilla", *arguments])
                )
                self.assertEqual(
                    expected, gradle.call_args.args[2]["visualTestScreenshots"]
                )

    def test_map_only_conflicts_cannot_launch_a_world(self):
        for arguments in [
            ["--screenshots"],
            ["--live"],
            ["--source-provenance"],
        ]:
            with (
                self.subTest(arguments=arguments),
                patch.object(process, "gradle") as gradle,
                contextlib.redirect_stderr(io.StringIO()) as errors,
            ):
                self.assertEqual(
                    1,
                    cli.main(
                        ["run", "gibraltar-z10-vanilla", "--map-only", *arguments]
                    ),
                )
                self.assertIn("--map-only cannot be combined", errors.getvalue())
                gradle.assert_not_called()

    def test_map_only_backend_option_is_explicit(self):
        with patch.object(process, "gradle", return_value=0) as gradle:
            self.assertEqual(
                0, cli.main(["run", "gibraltar-z10-vanilla", "--map-only"])
            )
        properties = gradle.call_args.args[2]
        self.assertEqual("true", properties["visualTestMapOnly"])
        self.assertEqual("false", properties["visualTestScreenshots"])

    def test_survey_run_is_bounded_and_does_not_enable_optional_diagnostics(self):
        runner = unittest.mock.Mock(return_value=0)
        report = unittest.mock.Mock(
            return_value={"completedTiles": 1, "plannedTiles": 10, "failedTiles": 0}
        )
        with (
            patch.dict(
                "sys.modules",
                {
                    "visualtest.surveys.runner": SimpleNamespace(execute_survey=runner),
                    "visualtest.surveys.report": SimpleNamespace(
                        build_survey_report=report
                    ),
                },
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(0, cli.main(["survey", "run", "survey evidence"]))
        kwargs = runner.call_args.kwargs
        self.assertEqual(1, kwargs["max_tiles"])
        self.assertFalse(kwargs["source_provenance"])
        self.assertFalse(kwargs["geography"])
        self.assertFalse(kwargs["retry_interrupted"])
        self.assertTrue(kwargs["export"])
        report.assert_called_once()

    def test_survey_report_requires_observed_completion_only_when_requested(self):
        for summary, expected in [
            ({"completedTiles": 1, "plannedTiles": 2, "failedTiles": 0}, 2),
            ({"completedTiles": 1, "plannedTiles": 2, "failedTiles": 1}, 3),
            ({"completedTiles": 2, "plannedTiles": 2, "failedTiles": 0}, 0),
        ]:
            with (
                self.subTest(summary=summary),
                patch.dict(
                    "sys.modules",
                    {
                        "visualtest.surveys.report": SimpleNamespace(
                            build_survey_report=unittest.mock.Mock(return_value=summary)
                        )
                    },
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(
                    expected,
                    cli.main(
                        ["survey", "report", "survey evidence", "--require-complete"]
                    ),
                )

    def test_reboot_retry_is_an_explicit_survey_option(self):
        runner = unittest.mock.Mock(return_value=0)
        report = unittest.mock.Mock(return_value={})
        with (
            patch.dict(
                "sys.modules",
                {
                    "visualtest.surveys.runner": SimpleNamespace(execute_survey=runner),
                    "visualtest.surveys.report": SimpleNamespace(
                        build_survey_report=report
                    ),
                },
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(
                0,
                cli.main(["survey", "run", "survey evidence", "--retry-interrupted"]),
            )
        self.assertTrue(runner.call_args.kwargs["retry_interrupted"])

    def test_invalid_survey_input_is_explained_without_traceback(self):
        with (
            patch.dict(
                "sys.modules",
                {
                    "visualtest.surveys.plan": SimpleNamespace(
                        plan_survey=unittest.mock.Mock(
                            side_effect=ValueError(
                                "The requested region is outside Mercator latitude limits."
                            )
                        )
                    )
                },
            ),
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(
                1,
                cli.main(
                    [
                        "survey",
                        "plan",
                        "--bounds",
                        "-141",
                        "65",
                        "-60",
                        "90",
                        "--output",
                        "invalid",
                    ]
                ),
            )
        self.assertIn("Mercator latitude", errors.getvalue())
        self.assertNotIn("Traceback", errors.getvalue())

    def test_large_survey_console_stays_concise_and_points_to_lossless_report(self):
        summary = {
            "surveyId": "large-region",
            "completedTiles": 0,
            "plannedTiles": 870,
            "failedTiles": 0,
            "tiles": [{"id": str(i), "details": "x" * 500} for i in range(870)],
        }
        with (
            patch.dict(
                "sys.modules",
                {
                    "visualtest.surveys.report": SimpleNamespace(
                        build_survey_report=unittest.mock.Mock(return_value=summary)
                    )
                },
            ),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(0, cli.main(["survey", "report", "large-region"]))
        self.assertLess(len(output.getvalue()), 2000)
        self.assertIn("report.html", output.getvalue())
        self.assertNotIn('"details"', output.getvalue())

    def test_run_resolves_catalogue_without_overriding_default_policy(self):
        with patch.object(process, "gradle", return_value=0) as gradle:
            self.assertEqual(cli.main(["run", "bundled-defaults", "--live"]), 0)
        args, tasks, properties = gradle.call_args.args
        self.assertIsNone(args.visual_tests)
        self.assertEqual(tasks, [":fabric:regionReview"])
        self.assertTrue(Path(properties["regionScenario"]).is_file())
        self.assertEqual(properties["visualTestLiveReview"], "true")
        self.assertNotIn("visualTestFailureProbes", properties)
        self.assertNotIn("visualTestSourceProvenance", properties)

    def test_source_replay_is_only_enabled_explicitly(self):
        with patch.object(process, "gradle", return_value=0) as gradle:
            self.assertEqual(
                cli.main(["run", "bundled-defaults", "--source-provenance"]), 0
            )
        self.assertEqual(gradle.call_args.args[2]["visualTestSourceProvenance"], "true")

    def test_optional_diagnostics_forward_paths_and_thresholds(self):
        with patch.object(process, "execute", return_value=3) as execute:
            result = cli.main(
                [
                    "analyze",
                    "--run",
                    "retained bundle",
                    "--finding-id",
                    "investigation-001",
                    "--geography",
                    "--shoreline",
                    "land & islands.geojson",
                    "--expectations",
                    "checks.json",
                    "--shoreline-buffer-meters",
                    "1200",
                    "--min-step",
                    "6",
                    "--min-run",
                    "48",
                    "--require-conclusion",
                ]
            )
        self.assertEqual(result, 3)
        command = execute.call_args.args[0]
        self.assertEqual(command[command.index("--case") + 1], "terrain")
        self.assertEqual(
            command[command.index("--shoreline") + 1],
            str(Path("land & islands.geojson").resolve()),
        )
        self.assertEqual(command[command.index("--min-run") + 1], "48")
        self.assertIn("--geography", command)

    def test_geographic_options_cannot_silently_enable_expensive_diagnostics(self):
        with (
            patch.object(process, "execute") as execute,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(
                cli.main(
                    [
                        "analyze",
                        "--run",
                        "bundle",
                        "--finding-id",
                        "case-1",
                        "--shoreline",
                        "land.geojson",
                    ]
                ),
                1,
            )
        execute.assert_not_called()

    def test_user_paths_are_resolved_before_changing_subprocess_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            scenario = Path(directory) / "scenario & literal.json"
            scenario.write_text("{}", encoding="utf-8")
            previous = Path.cwd()
            try:
                os.chdir(directory)
                with patch.object(process, "gradle", return_value=0) as gradle:
                    self.assertEqual(
                        cli.main(
                            [
                                "run",
                                scenario.name,
                                "--eula",
                                "accepted eula.txt",
                                "--visual-tests",
                                "false",
                            ]
                        ),
                        0,
                    )
            finally:
                os.chdir(previous)
            args, _, properties = gradle.call_args.args
            self.assertEqual(args.visual_tests, "false")
            self.assertEqual(properties["regionScenario"], str(scenario))
            self.assertEqual(
                properties["visualTestEulaFile"],
                str(Path(directory) / "accepted eula.txt"),
            )

    def test_invalid_or_dangerous_run_arguments_do_not_start_gradle(self):
        with (
            patch.object(process, "gradle") as gradle,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(cli.main(["run", "missing-visualtest-scenario"]), 1)
            self.assertEqual(cli.main(["run", "--failure-probes"]), 1)
        gradle.assert_not_called()

    def test_capture_preserves_literal_native_arguments_and_failure(self):
        with (
            patch.object(process.shutil, "which", return_value="pwsh"),
            patch.object(process, "execute", return_value=7) as execute,
        ):
            result = cli.main(
                [
                    "capture",
                    "--run",
                    "run folder",
                    "--request",
                    "view & literal.json",
                    "--wait-seconds",
                    "17",
                ]
            )
        self.assertEqual(result, 7)
        command = execute.call_args.args[0]
        self.assertEqual(command[:3], ["pwsh", "-NoProfile", "-File"])
        self.assertEqual(
            command[4:],
            [
                "-RunDirectory",
                str(Path("run folder").resolve()),
                "-Request",
                str(Path("view & literal.json").resolve()),
                "-WaitSeconds",
                "17",
            ],
        )

    def test_analyzer_unresolved_exit_is_not_changed_to_success(self):
        with patch.object(process, "execute", return_value=2) as execute:
            self.assertEqual(
                cli.main(
                    [
                        "analyze",
                        "--run",
                        "bundle",
                        "--case",
                        "cave",
                        "--finding-id",
                        "cave-001",
                        "--require-conclusion",
                    ]
                ),
                2,
            )
        self.assertIn("--require-conclusion", execute.call_args.args[0])

    def test_run_status_reads_metadata_without_configuring_gradle(self):
        with (
            patch.object(process, "powershell", return_value=0) as ps,
            patch.object(process, "gradle") as gradle,
        ):
            self.assertEqual(cli.main(["status", "--run", "bundle"]), 0)
        gradle.assert_not_called()
        self.assertEqual(
            ps.call_args.args,
            (
                "commands/status.ps1",
                ["-RunDirectory", str(Path("bundle").resolve())],
            ),
        )

    def test_gradle_uses_native_arguments_and_explicit_policy(self):
        args = cli.parser().parse_args(
            [
                "status",
                "--offline",
                "--gradle-user-home",
                "cache & literal",
                "--visual-tests",
                "false",
            ]
        )
        with (
            patch.object(process, "java_launcher", return_value=("java", {})),
            patch.object(process, "execute", return_value=0) as execute,
        ):
            self.assertEqual(worlds.status(args), 0)
        command = execute.call_args.args[0]
        self.assertIn("org.gradle.wrapper.GradleWrapperMain", command)
        self.assertIn(str(Path("cache & literal").resolve()), command)
        self.assertIn("-PvisualTests=false", command)
        self.assertIn("--offline", command)

    def test_check_fails_fast_and_never_runs_worlds_or_probes(self):
        with (
            patch.object(process, "execute", return_value=3),
            patch.object(process, "powershell") as ps,
        ):
            self.assertEqual(cli.main(["check"]), 3)
        ps.assert_not_called()
        with patch.object(process, "gradle", return_value=0) as gradle:
            self.assertEqual(cli.main(["check", "--group", "gradle"]), 0)
        self.assertEqual(
            gradle.call_args.args[1:],
            (
                [":fabric:visualTestScriptTest"],
                {"visualTests": "false"},
            ),
        )

    def test_wait_bounds_are_rejected_before_dispatch(self):
        with (
            patch.object(process, "execute") as execute,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            with self.assertRaises(SystemExit) as result:
                cli.main(["finish", "--run", "bundle", "--wait-seconds", "0"])
        self.assertEqual(result.exception.code, 2)
        execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
