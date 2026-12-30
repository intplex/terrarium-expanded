"""Analyze and retain one closed survey producer before eligible scratch cleanup."""

import sys

from visualtest.runtime import paths

from . import environment, exports, process, producer
from .files import _component, _read, _relative


def analyze_run(run, record, *, requested, passed, log):
    """Retain an optional geographic finding without changing generation outcomes."""
    failed = not passed
    if requested and passed:
        finding_id = f"survey-{record['attemptNumber']}"
        finding = run / "reviews" / f"{finding_id}.json"
        if not finding.exists():
            result = process._command(
                [
                    sys.executable,
                    str(environment.CLI),
                    "analyze",
                    "--run",
                    str(run),
                    "--finding-id",
                    finding_id,
                    "--geography",
                ],
                log,
            )
            if result["exitCode"]:
                failed = True
                _component(
                    record,
                    "analysis",
                    "failed",
                    "Geographic analysis did not complete; inspect the analysis log.",
                )
        if finding.exists():
            data = _read(finding)
            if (
                data.get("runId") != record["runId"]
                or data.get("analysisCompleted") is not True
                or not data.get("geography")
            ):
                raise ValueError(
                    "Geographic finding is incomplete or belongs to another producer"
                )
            record["findingPath"] = f"reviews/{finding_id}.json"
            _component(
                record,
                "analysis",
                "passed",
                "Optional geography was measured; no terrain correctness expectation was implied.",
            )
        else:
            failed = True
            _component(
                record,
                "analysis",
                "failed",
                "Geographic analysis did not retain its required finding; inspect the analysis log.",
            )
    else:
        _component(
            record,
            "analysis",
            "not_requested" if not requested else "unavailable",
            "No geographic analysis requested."
            if not requested
            else "Producer failed before geographic analysis could be certified.",
        )
    return failed


def retain_run(
    directory,
    run,
    record,
    tile,
    *,
    requested,
    maps,
    passed,
    failed,
    recovered,
    keep_scratch,
    log,
    checkpoint,
):
    """Publish evidence before releasing only this invocation's owned scratch world."""
    if requested:
        destination = directory / "maps" / record["runId"]
        try:
            if maps and passed:
                from visualtest.maps.map_retention import (
                    export_map_run,
                    verify_map_export,
                )

                if destination.exists():
                    verify_map_export(destination)
                else:
                    export_map_run(run, destination, expected_run_id=record["runId"])
                record["exportDirectory"] = _relative(directory, destination)
                _component(
                    record,
                    "export",
                    "passed",
                    "Verified compact Squaremap evidence retained; world/cache and detailed diagnostics were not copied.",
                )
                checkpoint()
            elif not maps:
                exports._export(
                    directory,
                    record,
                    log,
                )
            else:
                _component(
                    record,
                    "export",
                    "not_requested",
                    "Failed map run remains in its original scratch directory for inspection.",
                )
            producer._inspect_run(directory, record, tile)
        except (OSError, ValueError) as error:
            failed = True
            _component(record, "export", "failed", str(error))
        if maps and passed and not failed and not recovered and not keep_scratch:
            from visualtest.maps.map_retention import discard_map_scratch

            try:
                record["scratchCleanup"] = discard_map_scratch(
                    run,
                    destination / "map-retention.json",
                    expected_run_id=record["runId"],
                    owned_root=paths.PROJECT_ROOT / "build/visual-tests",
                )
                _component(
                    record,
                    "scratch-cleanup",
                    "passed",
                    "Only this invocation's successfully closed and verified owned temporary world was discarded.",
                )
            except (OSError, ValueError) as error:
                failed = True
                _component(
                    record,
                    "scratch-cleanup",
                    "failed",
                    "Compact export remains verified; temporary-world cleanup did not finish: "
                    + str(error),
                )
        elif maps:
            _component(
                record,
                "scratch-cleanup",
                "not_requested",
                "Scratch was preserved because the run failed, was recovered, or world retention was requested.",
            )
    else:
        _component(
            record,
            "export",
            "not_requested",
            "Raw bundle remains under build/visual-tests and will be removed by Gradle clean.",
        )
    return failed
