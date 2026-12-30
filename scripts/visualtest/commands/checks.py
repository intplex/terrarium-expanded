"""Command adapters for checks."""

from __future__ import annotations

import argparse
import sys

from ..runtime import paths, process


def check(args: argparse.Namespace) -> int:
    """Run local maintenance checks without creating a Minecraft world."""
    if args.group in ("all", "lint"):
        for command in (
            [sys.executable, "-m", "ruff", "check", "scripts", "tools"],
            [sys.executable, "-m", "ruff", "format", "--check", "scripts", "tools"],
            [sys.executable, "-m", "pyright", "--project", "pyproject.toml"],
        ):
            result = process.execute(command)
            if result:
                return result
    if args.group in ("all", "python"):
        result = process.execute(
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                str(paths.SCRIPT_ROOT / "tests"),
                "-t",
                str(paths.SCRIPT_ROOT.parent),
                "-p",
                "test_*.py",
            ]
        )
        if result:
            return result
    if args.group in ("all", "powershell"):
        for script in ("test_commands.ps1", "test_export.ps1", "test_status.ps1"):
            result = process.powershell("tests/" + script, [])
            if result:
                return result
    if args.group in ("all", "gradle"):
        return process.gradle(
            args, [":fabric:visualTestScriptTest"], {"visualTests": "false"}
        )
    return 0
