"""Resolve the CLI and owned project runtime locations."""

from __future__ import annotations

import re

from visualtest.runtime import paths

CLI = paths.SCRIPT_ROOT / "cli.py"


RUN_LINE = re.compile(
    r"Visual GameTest run: ([a-z0-9][a-z0-9-]{0,79}); evidence: (.+?)\s*$"
)


ID = re.compile(r"[a-z0-9][a-z0-9-]{0,79}\Z")
