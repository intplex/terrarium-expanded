"""Explicit probe selection and CLI process boundaries."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import visualtest.commands.entrypoint as cli
import visualtest.verification.runner as verification
from visualtest.runtime import process
from visualtest.tests.test_inspect_cli import retained_preview


class VerificationCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="verification cli ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "parent preview"
        self.output = self.root / "verification evidence"
        self.arguments = [
            "verify",
            str(self.source),
            "--block-bounds",
            "-5",
            "-3",
            "5",
            "4",
            "--output",
            str(self.output),
        ]

    def assert_no_launch(self, arguments):
        """An unsupported request must never reach a Gradle/process boundary."""
        with (
            patch.object(process, "gradle") as gradle,
            patch.object(process, "execute") as execute,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            try:
                result = cli.main(arguments)
            except SystemExit as error:
                result = error.code
        self.assertNotEqual(0, result)
        gradle.assert_not_called()
        execute.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_empty_request_and_missing_previews_never_launch(self):
        # Every installed measurement still requires valid retained inputs.
        for options in (
            [],
            ["--water-placement"],
            ["--caves"],
            ["--aquifers"],
            ["--vegetation"],
            ["--structures"],
            ["--fluid-ticks", "100"],
            ["--water-placement", "--fluid-ticks", "100"],
        ):
            with self.subTest(options=options):
                self.assert_no_launch([*self.arguments, *options])

    def test_live_screenshots_unknown_flags_and_legacy_structure_values_reject(self):
        for options in (
            ["--screenshots"],
            ["--live"],
            ["--unknown-probe"],
            ["--structures", "on"],
            ["--structures", "off"],
            ["--structures", "scenario"],
            ["--backend", "client"],
        ):
            with self.subTest(options=options):
                self.assert_no_launch([*self.arguments, *options])

    def test_invalid_fluid_tick_values_reject_before_output_or_process_boundary(self):
        for value in ("0", "-1", "1.5", "NaN", "1201", str(1 << 63)):
            with self.subTest(value=value):
                self.assert_no_launch([*self.arguments, "--fluid-ticks", value])

    def test_fluid_tick_endpoints_select_the_installed_measurement(self):
        for value in (1, 1200):
            with (
                self.subTest(value=value),
                patch.object(
                    verification, "execute_verification", return_value=0
                ) as execute,
                patch.object(process, "gradle") as gradle,
            ):
                self.assertEqual(
                    0, cli.main([*self.arguments, "--fluid-ticks", str(value)])
                )
            self.assertEqual(["fluid-updates"], execute.call_args.kwargs["probes"])
            self.assertEqual(value, execute.call_args.kwargs["fluid_ticks"])
            gradle.assert_not_called()

    def test_fluid_interval_combines_with_existing_observers(self):
        with patch.object(
            verification, "execute_verification", return_value=0
        ) as execute:
            self.assertEqual(
                0,
                cli.main(
                    [*self.arguments, "--caves", "--aquifers", "--fluid-ticks", "10"]
                ),
            )
        self.assertEqual(
            ["caves", "aquifers", "fluid-updates"], execute.call_args.kwargs["probes"]
        )
        self.assertEqual(10, execute.call_args.kwargs["fluid_ticks"])

    def test_bounds_and_output_are_explicit_and_probe_flags_are_verify_scoped(self):
        self.assert_no_launch(
            ["verify", str(self.source), "--output", str(self.output)]
        )
        self.assert_no_launch(
            ["verify", str(self.source), "--block-bounds", "0", "0", "1", "1"]
        )
        for command in ("preview", "render", "compare", "inspect", "run"):
            with self.subTest(command=command):
                self.assert_no_launch([command, "--water-placement"])

    def test_missing_verification_stays_missing_during_offline_inspection(self):
        source = retained_preview(self.root)
        for probe in (
            "water-placement",
            "caves",
            "aquifers",
            "vegetation",
            "structures",
            "fluid-updates",
        ):
            with (
                self.subTest(probe=probe),
                patch.object(process, "gradle") as gradle,
                patch.object(process, "execute") as execute,
                patch(
                    "socket.socket",
                    side_effect=AssertionError("offline query opened network"),
                ),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(
                    0,
                    cli.main(
                        ["inspect", str(source), "--probe", probe, "--at", "-3", "-1"]
                    ),
                )
            finding = json.loads(output.getvalue())
            self.assertEqual("missing", finding["status"])
            self.assertIsNone(finding["sampled"])
            gradle.assert_not_called()
            execute.assert_not_called()
        self.assertFalse((source / "verification.json").exists())

    def test_verify_help_documents_cost_and_does_not_launch(self):
        with (
            patch.object(process, "execute") as execute,
            contextlib.redirect_stdout(io.StringIO()) as output,
            self.assertRaises(SystemExit) as stopped,
        ):
            cli.main(["verify", "--help"])
        self.assertEqual(0, stopped.exception.code)
        self.assertIn("--block-bounds", output.getvalue())
        self.assertIn("--water-placement", output.getvalue())
        execute.assert_not_called()

    def test_legacy_run_structure_values_keep_their_original_meaning(self):
        for value, expected in (("scenario", None), ("on", "true"), ("off", "false")):
            with (
                self.subTest(value=value),
                patch.object(process, "gradle", return_value=0) as gradle,
            ):
                self.assertEqual(
                    0,
                    cli.main(["run", "bundled-defaults", "--structures", value]),
                )
            self.assertEqual(
                expected, gradle.call_args.args[2].get("visualTestStructures")
            )
