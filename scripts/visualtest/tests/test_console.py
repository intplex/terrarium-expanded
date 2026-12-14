"""Console levels preserve diagnostic bytes, warnings and failing exit codes."""

import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from console import run_gradle


class ConsoleTests(unittest.TestCase):
    def run_child(self, script, level="normal"):
        with tempfile.TemporaryDirectory() as directory:
            output, errors = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                code = run_gradle(
                    [sys.executable, "-u", "-c", script],
                    cwd=directory,
                    env={**os.environ, "VISUALTEST_OUTPUT_LEVEL": level},
                )
            logs = list(Path(directory).glob("build/visual-test-config/command-logs/*"))
            self.assertEqual(1, len(logs))
            return code, output.getvalue(), errors.getvalue(), logs[0].read_text()

    def test_normal_keeps_outcomes_warnings_and_multiline_crash_details(self):
        script = "\n".join(
            [
                "print('[12:00] [main/INFO] Loading resources')",
                "print('Visual GameTest run: sample; evidence: retained/sample')",
                "print('[12:00] [main/WARN] Source unavailable')",
                "print('java.io.IOException: source unavailable')",
                "print('    at source.Reader.read(Reader.java:1)')",
                "print('[12:01] [main/INFO] Continuing')",
                "print('Deprecated Gradle features were used in this build.')",
                "print('module.py:1: DeprecationWarning: Old API')",
                "print('BUILD SUCCESSFUL in 1s')",
            ]
        )
        code, output, errors, log = self.run_child(script)
        self.assertEqual(0, code)
        self.assertNotIn("Loading resources", output)
        self.assertNotIn("Continuing", output)
        for important in (
            "Visual GameTest run:",
            "Source unavailable",
            "IOException",
            "at source.Reader",
            "BUILD SUCCESSFUL",
        ):
            self.assertIn(important, output)
        self.assertIn("Loading resources", log)
        self.assertIn("Continuing", log)
        self.assertIn("Deprecated Gradle features", output)
        self.assertIn("DeprecationWarning: Old API", output)
        self.assertEqual("", errors)

    def test_debug_streams_full_output(self):
        code, output, errors, log = self.run_child(
            "print('[12:00] [main/INFO] Resource diagnostics')", "debug"
        )
        self.assertEqual(0, code)
        self.assertIn("Resource diagnostics", output)
        self.assertIn("Full launcher log:", output)
        self.assertIn("Resource diagnostics", log)
        self.assertEqual("", errors)

    def test_failure_keeps_gradle_explanation_and_exit_status(self):
        code, output, errors, log = self.run_child(
            "print('FAILURE: Build failed'); print('* What went wrong:'); "
            "print('  Mapping setup failed'); raise SystemExit(7)"
        )
        self.assertEqual(7, code)
        self.assertIn("Mapping setup failed", output)
        self.assertIn("Full log:", errors)
        self.assertIn("Mapping setup failed", log)

    def test_unclassified_failure_shows_last_context_even_after_identity(self):
        code, output, errors, log = self.run_child(
            "print('Visual GameTest run: sample; evidence: retained/sample'); "
            "print('WARNING: earlier recoverable issue'); "
            "print('Unexpected launch interruption'); raise SystemExit(9)"
        )
        self.assertEqual(9, code)
        self.assertIn("Visual GameTest run:", output)
        self.assertIn("Unexpected launch interruption", errors)
        self.assertIn("Unexpected launch interruption", log)


if __name__ == "__main__":
    unittest.main()
