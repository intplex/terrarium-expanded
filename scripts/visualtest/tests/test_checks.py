"""Maintenance checks use the active interpreter and preserve failed outcomes."""

import sys
import unittest
from unittest.mock import call, patch

from test_cli import cli


class MaintenanceChecksTests(unittest.TestCase):
    def test_lint_runs_both_tools_in_the_active_environment(self):
        with patch.object(cli, "execute", return_value=0) as execute:
            self.assertEqual(0, cli.main(["check", "--group", "lint"]))
        self.assertEqual(
            [
                call([sys.executable, "-m", "ruff", "check", "scripts/visualtest"]),
                call([sys.executable, "-m", "pyright", "--project", "pyproject.toml"]),
            ],
            execute.call_args_list,
        )

    def test_failed_linter_stops_checks_and_reaches_the_caller(self):
        for results in ([7], [0, 9]):
            with (
                self.subTest(results=results),
                patch.object(cli, "execute", side_effect=results) as execute,
                patch.object(cli, "powershell") as powershell,
                patch.object(cli, "gradle") as gradle,
            ):
                self.assertEqual(results[-1], cli.main(["check"]))
                self.assertEqual(len(results), execute.call_count)
                powershell.assert_not_called()
                gradle.assert_not_called()


if __name__ == "__main__":
    unittest.main()
