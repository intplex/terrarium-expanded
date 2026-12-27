"""Execute one bounded resumable batch and retain every worker attempt."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from visualtest.previews.bundle import (
    entry,
    filesystem_path,
    integer,
    read_json,
    verify_reference,
    verify_worker_result,
)
from visualtest.previews.controller import _reference
from visualtest.runtime.publication import atomic_json
from visualtest.surveys.plan import MAX_PLANNED_TILES

from . import identity as checkout_identity
from .ownership import _check_workers, _claim
from .planning import load_regional_plan
from .publication import _publish
from .receipts import _check_profiles, _match_request, _source_identity
from .rendering import _render
from .requests import stage_batch


def execute_regional_preview(
    output,
    *,
    project,
    runner,
    max_tiles=1,
    workers=None,
    retry_failed=False,
    retry_interrupted=False,
    tile_ids=None,
):
    """Run at most one bounded batch, retaining every attempt and verified tile."""
    integer(max_tiles, "max_tiles", 1, MAX_PLANNED_TILES)
    output, project = (
        Path(output).resolve(strict=True),
        Path(project).resolve(strict=True),
    )
    plan = load_regional_plan(output)
    workers = plan["workers"] if workers is None else integer(workers, "workers", 1, 8)
    if (
        plan["codeIdentity"].get("status") != "complete"
        or checkout_identity.code_identity(project, output) != plan["codeIdentity"]
    ):
        raise ValueError(
            "Production checkout identity changed or is unavailable; create a new plan"
        )
    lock, owner = _claim(output, plan, retry_interrupted)
    records, verified, outcomes = [], {}, {}
    try:
        _check_workers(output)
        planned = {tile["id"]: tile for tile in plan["tiles"]}
        if tile_ids is not None and (
            not tile_ids
            or any(value not in planned for value in tile_ids)
            or len(set(tile_ids)) != len(tile_ids)
        ):
            raise ValueError("Select distinct planned tile IDs")
        from visualtest.previews.bundle import read_regional_preview

        old_index, _ = read_regional_preview(output)
        entry(old_index, "preview-regional")
        if old_index.get("id") != plan["id"] or old_index.get("plan") != _reference(
            output, output / "plan.json"
        ):
            raise ValueError("Regional index differs from the frozen plan")
        outcomes.update(old_index["tileOutcomes"])

        def accept(tile_id, request_path):
            if checkout_identity.code_identity(project, output) != plan["codeIdentity"]:
                raise ValueError("Production checkout changed before tile publication")
            request = read_json(request_path)
            _match_request(request, plan, planned[tile_id])
            _, tile = verify_worker_result(request_path.parent, request)
            candidate = {
                "id": tile_id,
                "request": _reference(output, request_path),
                "workerResult": _reference(
                    output, request_path.parent / "worker-result.json"
                ),
            }
            _check_profiles(output, records + [candidate])
            _source_identity([*verified.values(), tile])
            if checkout_identity.code_identity(project, output) != plan["codeIdentity"]:
                raise ValueError("Production checkout changed during tile verification")
            records.append(candidate)
            verified[tile_id] = tile

        for record in old_index["tiles"]:
            tile_id = record["id"]
            if tile_id not in planned or tile_id in verified:
                raise ValueError("Regional index has duplicate or unplanned tiles")
            request_path = verify_reference(output, record["request"])
            verify_reference(output, record["workerResult"])
            accept(tile_id, request_path)
            if records[-1] != record:
                raise ValueError("Regional index references another worker receipt")
        selected = []
        for tile_id in tile_ids or planned:
            if tile_id in verified:
                continue
            attempts_root = output / "tiles" / tile_id
            attempts = sorted(attempts_root.glob("attempt-*/request.json"))
            prior = None
            for request_path in attempts:
                if request_path.is_symlink() or request_path.parent.is_symlink():
                    raise ValueError("Redirected regional attempt")
                result_path = request_path.parent / "worker-result.json"
                if (
                    result_path.exists()
                    and read_json(result_path).get("status") == "complete"
                ):
                    if tile_id in verified:
                        raise ValueError(
                            "Multiple completed attempts for one regional tile"
                        )
                    accept(tile_id, request_path)
                else:
                    state_path = request_path.parent / "status.json"
                    state = (
                        read_json(state_path).get("status")
                        if state_path.exists()
                        else None
                    )
                    prior = (
                        "failed"
                        if result_path.exists() or state == "failed"
                        else None
                        if state == "pending"
                        else "interrupted"
                    )
            if tile_id in verified:
                continue
            if prior:
                outcomes[tile_id] = prior
                allowed = retry_failed if prior == "failed" else retry_interrupted
                if not allowed:
                    raise ValueError(
                        f"{tile_id} has a retained {prior} attempt; use --retry-{prior} explicitly"
                    )
            if len(selected) < max_tiles:
                selected.append(planned[tile_id])
        if not selected:
            if records == old_index["tiles"]:
                print(
                    json.dumps(
                        {
                            "preview": str(output / "preview.json"),
                            "status": old_index["status"],
                            "coverage": old_index["coverage"],
                            "skippedVerifiedTiles": len(verified),
                        }
                    )
                )
                return 0
            _render(
                output,
                plan,
                records,
                verified,
                outcomes,
                None,
                old_index.get("layers", {}),
            )
            return 0
        _publish(output, plan, records, verified, outcomes)
        batch_id, batch_root, task_paths = stage_batch(
            output, project, plan, owner, lock, selected, workers
        )
        started = time.monotonic()
        stop, watcher_errors = threading.Event(), []

        def harvest():
            for tile_id, path in task_paths:
                receipt = path.parent / "worker-result.json"
                if (
                    tile_id not in verified
                    and receipt.exists()
                    and read_json(receipt).get("status") == "complete"
                ):
                    accept(tile_id, path)
                    _publish(output, plan, records, verified, outcomes)

        def watch():
            while not stop.wait(0.25):
                try:
                    harvest()
                except Exception as error:
                    watcher_errors.append(error)
                    return

        watcher = threading.Thread(
            target=watch, name="preview-receipt-publisher", daemon=True
        )
        watcher.start()
        code = None
        try:
            code = runner(batch_root / "request.json")
        finally:
            stop.set()
            watcher.join()
            harvest()
            for tile_id, path in task_paths:
                attempted = (path.parent / "task-started.json").exists() or (
                    path.parent / "worker-result.json"
                ).exists()
                status = (
                    "complete"
                    if tile_id in verified
                    else (
                        "interrupted"
                        if code is None
                        else "failed"
                        if attempted
                        else "pending"
                    )
                )
                outcomes[tile_id] = status
                atomic_json(
                    path.parent / "status.json", {"status": status, "batch": batch_id}
                )
            _publish(output, plan, records, verified, outcomes)
        if watcher_errors:
            raise watcher_errors[0]
        if checkout_identity.code_identity(project, output) != plan["codeIdentity"]:
            raise ValueError("Production checkout changed during the regional batch")
        load_regional_plan(output)
        metrics = {
            "id": batch_id,
            "samplingAndLauncherWallTimeSeconds": time.monotonic() - started,
            "selectedTiles": len(task_paths),
            "attemptedTiles": sum(
                (path.parent / "task-started.json").exists()
                or (path.parent / "worker-result.json").exists()
                for _, path in task_paths
            ),
        }
        if (batch_root / "batch-result.json").exists():
            metrics["worker"] = read_json(batch_root / "batch-result.json")
        metrics["retainedBytesBeforeIndex"] = sum(
            path.stat().st_size
            for path in filesystem_path(output).rglob("*")
            if path.is_file()
        )
        _render(
            output,
            plan,
            records,
            verified,
            outcomes,
            metrics,
            old_index.get("layers", {}),
        )
        return code or (
            1 if any(tile["id"] not in verified for tile in selected) else 0
        )
    finally:
        if lock.exists() and read_json(lock).get("token") == owner["token"]:
            filesystem_path(lock).unlink()
