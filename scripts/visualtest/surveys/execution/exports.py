"""Export closed diagnostic producers without replacing retained evidence."""

from __future__ import annotations

import sys

from visualtest.runtime import paths

from . import environment, process
from .files import _component, _path, _read, _relative


def _export(directory, record, log):
    run = _path(directory, record["runDirectory"])
    destination = (
        paths.PROJECT_ROOT / "documentation/visualtest/evidence/runs" / record["runId"]
    )
    if destination.exists():
        retention = _read(destination / "retention.json")
        if (
            retention.get("status") != "complete"
            or retention.get("runId") != record["runId"]
        ):
            raise ValueError(
                "Existing retained destination is incomplete or has another identity; it was preserved"
            )
    else:
        outcome = process._command(
            [sys.executable, str(environment.CLI), "export", "--run", str(run)], log
        )
        if outcome["exitCode"]:
            raise ValueError(f"Evidence export failed; inspect {log}")
        retention = _read(destination / "retention.json")
    if (
        retention.get("status") != "complete"
        or retention.get("runId") != record["runId"]
    ):
        raise ValueError("Export did not retain a complete matching bundle")
    if (
        retention.get("runStatus") != record["runStatus"]
        or retention.get("launcherStatus") != record["launcherStatus"]
    ):
        raise ValueError("Export changed the producer outcome")
    record["exportDirectory"] = _relative(directory, destination)
    _component(
        record,
        "export",
        "passed",
        "Full closed bundle retained with the producer's original outcome.",
    )
