"""Verified pair publication operations for verification aquifers."""

from __future__ import annotations

import time
from copy import deepcopy
from pathlib import Path
from typing import Any

from visualtest.previews.bundle import filesystem_path, read_json, verify_reference
from visualtest.runtime.publication import atomic_json
from visualtest.verification.aquifer.identity import effective_mode
from visualtest.verification.aquifer_report import write_analysis

from .control import derive_control
from .paths import _reference
from .policy import PHASE
from .publication import _write_report


def _rebase(reference, prefix):
    return dict(reference, path=(Path(prefix) / reference["path"]).as_posix())


def _publish_analysis(output, index, primary, captures):
    probe_dir = output / "probes/aquifers"
    filesystem_path(probe_dir).mkdir(parents=True)
    analysis = write_analysis(
        captures[0][0],
        captures[1][0],
        probe_dir,
        primary_identity=captures[0][1],
        control_identity=captures[1][1],
    )
    links = [captures[0][2], captures[1][2]] + [
        _rebase(ref, "probes/aquifers") for ref in analysis.get("evidence", [])
    ]
    clock = {key: captures[0][0][key] for key in ("tick", "gameTime")}
    result: dict[str, Any] = dict(
        analysis,
        schemaVersion=1,
        kind="terrain-probe-result",
        id=index["id"] + ":aquifers",
        probe="aquifers",
        worldId=index["worlds"][0]["id"],
        worlds=[world["id"] for world in index["worlds"]],
        blockBounds=primary["blockBounds"],
        phase=PHASE,
        clock=clock,
        inputHashes=primary["inputHashes"],
        evidence=links,
        configuredGeneration={
            "primary": primary["settings"]["generation"],
            "control": derive_control(primary)[0]["settings"]["generation"],
        },
    )
    fields = result.get("fields", {})
    result["observations"] = [
        dict(
            x=row["x"],
            z=row["z"],
            recordType="aquifer-observation",
            worldId=index["worlds"][0]["id"],
            phase=PHASE,
            clock=clock,
            values={name: row.get(name) for name in fields},
            evidence=links[:4],
            details={
                "controlWorldId": index["worlds"][1]["id"],
                "controlClock": {
                    key: captures[1][0][key] for key in ("tick", "gameTime")
                },
                "validCells": row["validCells"],
                "excludedCells": row["excludedCells"],
            },
        )
        for row in analysis.get("observations", [])
    ]
    atomic_json(probe_dir / "result.json", result)
    index["probes"]["aquifers"] = {
        "status": result["status"],
        "result": _reference(output, probe_dir / "result.json"),
        "evidence": links,
    }


def _finalize(output, index, primary, probes, patch, started):
    if "result" not in index["probes"]["aquifers"]:
        probe_dir = output / "probes/aquifers"
        filesystem_path(probe_dir).mkdir(parents=True, exist_ok=True)
        atomic_json(
            probe_dir / "result.json",
            dict(
                schemaVersion=1,
                kind="terrain-probe-result",
                id=index["id"] + ":aquifers",
                probe="aquifers",
                status="failed",
                controlled=False,
                worlds=[world["id"] for world in index["worlds"]],
                blockBounds=primary["blockBounds"],
                direction="enabled-minus-disabled",
                expectedPatch=patch,
                modes={
                    "primary": effective_mode(primary["preset"]),
                    "control": effective_mode(derive_control(primary)[0]["preset"]),
                },
                configuredGeneration={
                    "primary": primary["settings"]["generation"],
                    "control": derive_control(primary)[0]["settings"]["generation"],
                },
                fields={},
                observations=[],
                counts={
                    "valid": 0,
                    "excluded": primary["cost"]["scoredColumns"],
                    "denominator": "requested columns; paired observation unavailable",
                },
                error="; ".join(index["failures"]),
            ),
        )
        index["probes"]["aquifers"]["result"] = _reference(
            output, probe_dir / "result.json"
        )
    index["components"] = {
        "worldLifecycle": (
            "complete"
            if all(world["status"] == "complete" for world in index["worlds"])
            else "failed"
        ),
        "measurements": (
            "complete"
            if all(index["probes"][name]["status"] == "complete" for name in probes)
            else "failed"
        ),
    }
    index["wallTimeSeconds"] = time.monotonic() - started
    _write_report(output, index)
    atomic_json(output / "verification.json", index)
    atomic_json(
        output / "status.json",
        dict(
            schemaVersion=1,
            kind="verification-attempt-status",
            id=index["id"],
            status=index["status"],
            worlds=index["worlds"],
            failures=index["failures"],
        ),
    )


def _publish_primary_probe(output, attempt, name, record):
    """Publish derived links at the experiment root; preserve original attempts."""

    record = deepcopy(record)
    if "result" not in record:
        return record
    original = read_json(
        verify_reference(attempt, record["result"]), max_bytes=32 * 1024 * 1024
    )
    destination = output / "probes" / name / "result.json"
    filesystem_path(destination.parent).mkdir(parents=True, exist_ok=True)
    replacements = {}
    if name == "caves":
        for ref in original.get("evidence", []):
            if ref["path"] != "probes/caves/paths.json":
                continue
            paths = read_json(
                verify_reference(attempt, ref), max_bytes=32 * 1024 * 1024
            )
            if "volume" in paths:
                verify_reference(attempt, paths["volume"])
                paths["volume"] = _rebase(paths["volume"], "attempts/primary")
            target = destination.parent / "paths.json"
            atomic_json(target, paths)
            replacements[ref["path"]] = _reference(output, target)

    def relocate(ref):
        return replacements.get(ref["path"], _rebase(ref, "attempts/primary"))

    original["evidence"] = [relocate(ref) for ref in original.get("evidence", [])]
    if name == "vegetation":
        if "columns" in original:
            original["columns"] = relocate(original["columns"])
        if "maps" in original:
            original["maps"] = [relocate(ref) for ref in original["maps"]]
    if name == "structures":
        for key in ("startRecords", "monumentConfiguration"):
            if key in original:
                original[key] = relocate(original[key])
        if "maps" in original:
            original["maps"] = [relocate(ref) for ref in original["maps"]]
    if name == "fluid-updates":
        if "snapshots" in original:
            original["snapshots"] = {
                label: relocate(ref) for label, ref in original["snapshots"].items()
            }
        for key in ("changes", "map"):
            if key in original:
                original[key] = relocate(original[key])
        if "maps" in original:
            original["maps"] = [relocate(ref) for ref in original["maps"]]
    for observation in original.get("observations", []):
        observation["evidence"] = [
            relocate(ref) for ref in observation.get("evidence", [])
        ]
    atomic_json(destination, original)
    record["result"] = _reference(output, destination)
    if "evidence" in record:
        record["evidence"] = [relocate(ref) for ref in record["evidence"]]
    return record
