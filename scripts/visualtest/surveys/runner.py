"""Bounded, sequential survey execution through the canonical visualtest CLI."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path
from typing import Any

from visualtest.runtime import paths
from visualtest.runtime.backends import (
    BACKEND_FIELDS,
    backend_identity,
    verify_backend_identity,
)
from visualtest.surveys.execution import (
    environment,
    ownership,
    process,
    producer,
    recovery,
)
from visualtest.surveys.execution.files import (
    _atomic,
    _component,
    _now,
    _path,
    _read,
    _relative,
)
from visualtest.surveys.execution.inputs import _attempt_options, _load_plan
from visualtest.surveys.execution.postprocess import analyze_run, retain_run


def execute_survey(
    directory,
    *,
    max_tiles=1,
    tile_ids=None,
    runner_options=None,
    geography=False,
    source_provenance=False,
    export=True,
    retry_failed=False,
    retry_interrupted=False,
    continue_on_failure=False,
    keep_scratch=False,
):
    """Execute a finite tile budget; zero does not claim a whole survey passed."""
    directory = Path(directory).resolve(strict=True)
    if type(max_tiles) is not int or not 1 <= max_tiles <= 4096:
        raise ValueError("max_tiles must be an integer in 1..4096")
    plan = _load_plan(directory)
    identity = backend_identity(plan)
    if plan.get("evidenceMode", "diagnostics") not in ("maps", "diagnostics"):
        raise ValueError("Survey evidence mode must be maps or diagnostics")
    maps = plan.get("evidenceMode", "diagnostics") == "maps"
    if maps and (geography or source_provenance):
        raise ValueError(
            "Geographic diagnostics/source replay require a diagnostic survey plan"
        )
    build_options, run_options = process._options(runner_options)
    by_id = {tile["id"]: tile for tile in plan["tiles"]}
    if tile_ids is not None and (
        not tile_ids
        or len(set(tile_ids)) != len(tile_ids)
        or any(value not in by_id for value in tile_ids)
    ):
        raise ValueError("Selected tile IDs must be unique IDs in this plan")
    selected = [by_id[value] for value in tile_ids] if tile_ids else plan["tiles"]
    lock = ownership._claim(directory, plan["planDigest"])
    progress_path, logs = directory / "progress.json", directory / "logs"
    progress = None
    try:
        logs.mkdir(exist_ok=True)
        progress = (
            _read(progress_path)
            if progress_path.exists()
            else {
                "schemaVersion": 1,
                "planDigest": plan["planDigest"],
                "tiles": {},
            }
        )
        if (
            type(progress.get("schemaVersion")) is not int
            or progress.get("schemaVersion") != 1
            or progress.get("planDigest") != plan["planDigest"]
            or not isinstance(progress.get("tiles"), dict)
            or set(progress["tiles"]) - set(by_id)
        ):
            raise ValueError("Progress belongs to another or modified survey plan")
        if any(
            not isinstance(record, dict)
            or record.get("state")
            not in ("in_progress", "interrupted", "failed", "complete")
            for record in progress["tiles"].values()
        ):
            raise ValueError(
                "Progress contains an unknown tile state; inspect it before launching worlds"
            )
        for record in progress["tiles"].values():
            # Compare old records as client; never rewrite immutable plan bytes.
            verify_backend_identity(plan, record)
            for attempt in record.get("attempts", []):
                verify_backend_identity(plan, attempt)

        def save():
            states = [
                progress["tiles"].get(tile["id"], {}).get("state", "pending")
                for tile in plan["tiles"]
            ]
            progress["status"] = (
                "complete"
                if all(state == "complete" for state in states)
                else "failed"
                if "failed" in states
                else "partial"
            )
            progress["updatedAt"] = _now()
            _atomic(progress_path, progress)

        completed = 0
        checked_backend = False
        for tile in selected:
            run: Path | None = None
            identifier = tile["id"]
            previous = progress["tiles"].get(identifier)
            if previous and previous.get("state") == "complete":
                if not producer._inspect_run(directory, previous, tile)[1]:
                    raise ValueError(
                        "A completed tile no longer has a passed producer outcome"
                    )
                continue
            if previous and previous.get("state") == "failed" and not retry_failed:
                continue
            if completed >= max_tiles:
                break
            tile_options = _attempt_options(
                previous, geography, source_provenance, export
            )
            if maps and (tile_options["geography"] or tile_options["sourceProvenance"]):
                raise ValueError(
                    "Recorded diagnostics/source replay require a diagnostic survey plan"
                )
            record = previous
            recover = previous and (
                previous.get("state") in ("in_progress", "interrupted")
                or previous.get("state") == "failed"
                and previous.get("runId")
            )
            if recover:
                interrupted_retry = False
                try:
                    run, passed = producer._inspect_or_closed_failure(
                        directory, previous, tile
                    )
                except (OSError, ValueError):
                    if not retry_interrupted or previous.get("state") not in (
                        "in_progress",
                        "interrupted",
                    ):
                        raise
                    run = recovery._record_host_interruption(
                        directory, previous, tile, plan["planDigest"]
                    )
                    passed, interrupted_retry = False, True
                    save()
                if not passed and not retry_failed and not interrupted_retry:
                    previous["state"] = "failed"
                    _component(
                        previous,
                        "generation",
                        "failed",
                        "Recovered a terminal failed producer; use --retry-failed for a new world.",
                    )
                    save()
                    if not continue_on_failure:
                        return 1
                    continue
                recover = passed
                if recover:
                    previous["options"] = tile_options
                    previous["state"] = "in_progress"
                    save()
            if not recover:
                if not checked_backend:
                    support = process._compatibility(
                        logs / f"compatibility-{uuid.uuid4().hex}.log", build_options
                    )
                    backend = identity["resolvedBackend"]
                    if "backends" in support and backend not in support["backends"]:
                        raise ValueError(
                            f"Survey requires the {backend} backend, which is unavailable on this checkout"
                        )
                    checked_backend = True
                attempts = list(previous.get("attempts", [])) if previous else []
                if previous:
                    attempts.append(
                        {
                            key: value
                            for key, value in previous.items()
                            if key != "attempts"
                        }
                    )
                record: dict[str, Any] = {
                    "state": "in_progress",
                    "startedAt": _now(),
                    "scenarioSha256": tile["scenarioSha256"],
                    "attempts": attempts,
                    "components": {},
                    "attemptNumber": len(attempts) + 1,
                    "evidenceMode": "maps" if maps else "diagnostics",
                    "options": tile_options,
                }
                if any(name in plan for name in BACKEND_FIELDS):
                    record.update(identity)
                progress["tiles"][identifier] = record
                log = (
                    logs
                    / f"{identifier}-attempt-{record['attemptNumber']}-{uuid.uuid4().hex}.log"
                )
                record["logPath"] = _relative(directory, log)
                save()
                print(
                    f"Survey tile {identifier}: generating a fresh bounded world ({completed + 1}/{max_tiles} this invocation).",
                    flush=True,
                )

                def capture_identity(line):
                    identity = process._identify(line)
                    if identity:
                        if record.get("runId") and record["runId"] != identity[0]:
                            raise ValueError(
                                "One tile invocation announced multiple producer runs"
                            )
                        record["runId"] = identity[0]
                        record["runDirectory"] = _relative(directory, identity[1])
                        if maps and not record.get("scratchOwnership"):
                            from visualtest.maps.map_retention import claim_map_scratch

                            record["scratchOwnership"] = claim_map_scratch(
                                identity[1],
                                expected_run_id=identity[0],
                                owned_root=paths.PROJECT_ROOT / "build/visual-tests",
                            )
                        save()

                def record_owner(pid):
                    record["controllerProcessId"] = pid
                    save()

                command = [
                    sys.executable,
                    str(environment.CLI),
                    "run",
                    str(_path(directory, tile["scenarioPath"])),
                    *build_options,
                    *run_options,
                    "--backend",
                    identity["requestedBackend"],
                    "--resolved-backend",
                    identity["resolvedBackend"],
                ]
                if tile_options["sourceProvenance"]:
                    command.append("--source-provenance")
                if maps:
                    command.append("--map-only")
                elif plan.get("screenshots", True):
                    command.append("--screenshots")
                outcome = process._command(command, log, capture_identity, record_owner)
                record["generationExitCode"] = outcome["exitCode"]
                record["controllerCompletedAt"] = _now()
                save()
                if not record.get("runId"):
                    completed += 1
                    record["state"], record["finishedAt"] = "failed", _now()
                    _component(
                        record,
                        "generation",
                        "failed",
                        "The launcher exited before announcing an owned producer run. Inspect the scoped attempt log; no world evidence was adopted.",
                        exitCode=outcome["exitCode"],
                    )
                    save()
                    if not continue_on_failure:
                        return 1
                    continue
                run, passed = producer._inspect_or_closed_failure(
                    directory, record, tile
                )
                passed = passed and outcome["exitCode"] == 0
            if run is None:
                raise ValueError("Survey tile has no inspected producer run")
            completed += 1
            _component(
                record,
                "generation",
                "passed" if passed else "failed",
                "World pipeline passed with normal save, closure, matching inputs and scored coverage."
                if passed
                else "The producer failed; its exact outcome and available evidence are retained.",
            )
            failed = not passed
            failed = analyze_run(
                run,
                record,
                requested=tile_options["geography"],
                passed=passed,
                log=logs / f"{identifier}-analysis-{uuid.uuid4().hex}.log",
            )
            save()
            failed = retain_run(
                directory,
                run,
                record,
                tile,
                requested=tile_options["export"],
                maps=maps,
                passed=passed,
                failed=failed,
                recovered=recover,
                keep_scratch=keep_scratch,
                log=logs / f"{identifier}-export-{uuid.uuid4().hex}.log",
                checkpoint=save,
            )
            record["state"], record["finishedAt"] = (
                ("failed" if failed else "complete"),
                _now(),
            )
            save()
            print(
                f"Survey tile {identifier}: {record['state']}; remaining unattempted tiles stay explicit.",
                flush=True,
            )
            if failed and not continue_on_failure:
                return 1
        save()
        return (
            1
            if any(
                value.get("state") == "failed" for value in progress["tiles"].values()
            )
            else 0
        )
    except KeyboardInterrupt:
        if progress:
            for record in progress["tiles"].values():
                if record.get("state") == "in_progress":
                    record["state"] = "interrupted"
                    record["explanation"] = (
                        "Controller interrupted; verify the recorded producer's terminal outcome before resuming. No save was reopened."
                    )
            _atomic(progress_path, progress)
        raise
    finally:
        lock.unlink()
