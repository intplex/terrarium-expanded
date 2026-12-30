"""Survey subprocess logging and failure propagation."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from visualtest.runtime import paths
from visualtest.surveys.execution import process as execution_process


class SurveyCommandOutputTests(unittest.TestCase):
    def test_warning_does_not_hide_later_unclassified_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output, errors = io.StringIO(), io.StringIO()
            with (
                patch.object(paths, "PROJECT_ROOT", root),
                patch.dict(os.environ, {"VISUALTEST_OUTPUT_LEVEL": "normal"}),
                contextlib.redirect_stdout(output),
                contextlib.redirect_stderr(errors),
            ):
                result = execution_process._command(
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
                patch.object(paths, "PROJECT_ROOT", root),
                patch.dict(os.environ, {"VISUALTEST_OUTPUT_LEVEL": "normal"}),
                contextlib.redirect_stdout(output),
                contextlib.redirect_stderr(errors),
            ):
                result = execution_process._command(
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
                    patch.object(paths, "PROJECT_ROOT", root),
                    patch.dict(os.environ, {"VISUALTEST_OUTPUT_LEVEL": level}),
                    contextlib.redirect_stdout(output),
                    contextlib.redirect_stderr(errors),
                ):
                    result = execution_process._command(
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
