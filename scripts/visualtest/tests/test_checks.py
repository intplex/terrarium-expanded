"""Maintenance checks use the active interpreter and preserve failed outcomes."""

import sys
import unittest
from unittest.mock import call, patch

from visualtest.runtime import process
from visualtest.tests.test_cli import cli


class MaintenanceChecksTests(unittest.TestCase):
    def test_lint_runs_linters_and_formatter_in_the_active_environment(self):
        with patch.object(process, "execute", return_value=0) as execute:
            self.assertEqual(0, cli.main(["check", "--group", "lint"]))
        self.assertEqual(
            [
                call([sys.executable, "-m", "ruff", "check", "scripts", "tools"]),
                call(
                    [
                        sys.executable,
                        "-m",
                        "ruff",
                        "format",
                        "--check",
                        "scripts",
                        "tools",
                    ]
                ),
                call([sys.executable, "-m", "pyright", "--project", "pyproject.toml"]),
            ],
            execute.call_args_list,
        )

    def test_failed_linter_stops_checks_and_reaches_the_caller(self):
        for results in ([7], [0, 9], [0, 0, 11]):
            with (
                self.subTest(results=results),
                patch.object(process, "execute", side_effect=results) as execute,
                patch.object(process, "powershell") as powershell,
                patch.object(process, "gradle") as gradle,
            ):
                self.assertEqual(results[-1], cli.main(["check"]))
                self.assertEqual(len(results), execute.call_count)
                powershell.assert_not_called()
                gradle.assert_not_called()


if __name__ == "__main__":
    unittest.main()
