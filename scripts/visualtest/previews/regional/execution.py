"""Bounded regional execution with producer metadata and measured lifecycle phases."""

import json
import time
from pathlib import Path
from typing import Any

from visualtest.previews.bundle import filesystem_path, integer, read_json
from visualtest.previews.cache import cleanup_source_cache
from visualtest.previews.options import execution_options, stored_workers
from visualtest.runtime.publication import atomic_json
from visualtest.runtime.timing import Timings
from visualtest.surveys.plan import MAX_PLANNED_TILES

from . import identity as checkout_identity
from .collection import ReceiptCollector
from .ownership import _check_workers, _claim
from .planning import load_regional_plan
from .publication import _report
from .requests import stage_batch
from .session import RegionalSession, selected_ids


def _finish(
    output,
    project,
    plan,
    session,
    selected,
    metrics,
    error,
    worker_finished,
    options,
    timing,
    collector=None,
):
    changed = session is not None and (
        selected or session.records != session.index["tiles"]
    )
    failure = error
    try:
        if selected:
            with timing.phase("cacheCleanup"):
                cleanup = cleanup_source_cache(
                    output,
                    keep_source_cache=options["keepSourceCache"],
                    worker_finished=worker_finished,
                )
            if metrics is not None:
                metrics["cacheCleanup"] = cleanup
        with timing.phase("checkoutIdentity"):
            current = checkout_identity.code_identity(project, output)
        if current != plan["codeIdentity"] or current.get("status") != "complete":
            raise ValueError(
                "Production checkout identity changed during the batch; receipts were retained without publication"
            )
        if changed:
            session.publish(metrics, render=error is None)
        return bool(changed)
    except BaseException as finish_error:
        failure = finish_error
        raise
    finally:
        if changed:
            status = (
                "failed"
                if failure
                else "complete"
                if len(session.verified) == len(plan["tiles"])
                else "partial"
            )
            if collector is not None:
                collector.progress(force=True, status=status, closed=True)
                if metrics is not None:
                    metrics["collection"] = collector.statistics()
            else:
                atomic_json(
                    output / "progress.json",
                    dict(
                        schemaVersion=1,
                        kind="regional-preview-progress",
                        id=plan["id"],
                        status=status,
                        plannedTiles=len(plan["tiles"]),
                        completeTiles=len(session.verified),
                        completedSamples=session.state.completed_samples,
                        validSamples=session.state.valid_samples,
                        pendingBatchTiles=0,
                    ),
                )


def execute_regional_preview(
    output,
    *,
    project,
    runner,
    max_tiles=1,
    workers=None,
    source_cache_mb=None,
    keep_source_cache=None,
    retry_failed=False,
    retry_interrupted=False,
    tile_ids=None,
    timing=None,
):
    """Read Java completion metadata once; explicit offline readers audit data."""
    timing = timing or Timings("python-regional-preview")
    integer(max_tiles, "max_tiles", 1, MAX_PLANNED_TILES)
    output, project = (
        Path(output).resolve(strict=True),
        Path(project).resolve(strict=True),
    )
    with timing.phase("resume"):
        plan = load_regional_plan(output)
    options = execution_options(
        stored_workers(plan) if workers is None else workers,
        plan.get("sourceCacheMb", 256) if source_cache_mb is None else source_cache_mb,
        plan.get("keepSourceCache", False)
        if keep_source_cache is None
        else keep_source_cache,
    )
    with timing.phase("checkoutIdentity"):
        identity = checkout_identity.code_identity(project, output)
    if identity.get("status") != "complete" or identity != plan["codeIdentity"]:
        raise ValueError(
            "Production checkout identity changed or is unavailable; create a new plan"
        )
    lock, owner, lease = _claim(output, plan, retry_interrupted)
    try:
        session = collector = noop_index = None
        tasks, selected = [], []
        code, error, worker_finished, published = None, None, False, False
        started = time.monotonic()
        metrics: dict[str, Any] | None = None
        try:
            with timing.phase("resume"):
                _check_workers(output)
                index = read_json(output / "preview.json", max_bytes=16 * 1024**2)
                requested = selected_ids(
                    {tile["id"] for tile in plan["tiles"]}, tile_ids
                )
                completed = {record["id"] for record in index["tiles"]}
                if index.get("id") != plan["id"]:
                    raise ValueError("Regional index belongs to another frozen plan")
                if set(requested) <= completed:
                    noop_index = index
                else:
                    session = RegionalSession(output, plan, timing, index)
                    selected = session.select(
                        max_tiles, tile_ids, retry_failed, retry_interrupted
                    )
            if selected and session is not None:
                with timing.phase("staging"):
                    batch_id, batch_root, tasks = stage_batch(
                        output,
                        project,
                        plan,
                        owner,
                        lock,
                        selected,
                        options["workers"],
                        options["sourceCacheMb"],
                        options["keepSourceCache"],
                    )
                collector = ReceiptCollector(
                    tasks, session.accept, output, plan, session.state, session.verified
                )
                collector.start()
                try:
                    with timing.phase("launcher"):
                        code = runner(batch_root / "request.json")
                    worker_finished = True
                except BaseException as failure:
                    error = failure
                finally:
                    with timing.phase("metadataDrain"):
                        collector.finish(worker_finished=worker_finished)
                if collector.errors and error is None:
                    error = collector.errors[0]
                attempted_count = 0
                for tile_id, path in tasks:
                    if tile_id in session.verified:
                        attempted_count += 1
                        session.outcomes[tile_id] = "complete"
                        continue
                    attempted = (path.parent / "task-started.json").exists() or (
                        path.parent / "worker-result.json"
                    ).exists()
                    attempted_count += attempted
                    status = (
                        "interrupted"
                        if code is None
                        else "failed"
                        if attempted
                        else "pending"
                    )
                    session.outcomes[tile_id] = status
                    atomic_json(
                        path.parent / "status.json", dict(status=status, batch=batch_id)
                    )
                metrics = dict(
                    id=batch_id,
                    selectedTiles=len(tasks),
                    samplingAndLauncherWallTimeSeconds=time.monotonic() - started,
                    attemptedTiles=attempted_count,
                    receiptChecks=collector.receipt_checks,
                    collection=collector.statistics(),
                )
                result_path = batch_root / "batch-result.json"
                if result_path.exists():
                    metrics["worker"] = read_json(result_path)
                timing.read_worker(
                    batch_root, metrics.get("worker", {}), "batch-timings.json"
                )
        except BaseException as failure:
            error = failure
        finally:
            try:
                published = _finish(
                    output,
                    project,
                    plan,
                    session,
                    selected,
                    metrics,
                    error,
                    worker_finished,
                    options,
                    timing,
                    collector,
                )
            finally:
                document = timing.write(output)
                if published and session is not None:
                    session.index["timings"] = document
                    if metrics is not None:
                        metrics["controllerWallTimeSeconds"] = document[
                            "elapsedSeconds"
                        ]
                    atomic_json(output / "preview.json", session.index)
                    _report(output, session.index)
        if error is not None:
            raise error
        if noop_index is not None:
            print(
                json.dumps(
                    dict(
                        preview=str(output / "preview.json"),
                        status=noop_index["status"],
                        coverage=noop_index["coverage"],
                        skippedCompletedTiles=len(requested),
                        timings=timing.summary(),
                    )
                )
            )
            return 0
        if session is None:
            raise RuntimeError("Regional session did not initialize")
        print(
            json.dumps(
                dict(
                    preview=str(output / "preview.json"),
                    status=session.index["status"],
                    coverage=session.index["coverage"],
                    lastBatch=metrics,
                    timings=timing.summary(),
                )
            )
        )
        return code or (
            1 if any(tile["id"] not in session.verified for tile in selected) else 0
        )
    finally:
        try:
            record = filesystem_path(lock)
            if record.exists() and read_json(record).get("token") == owner["token"]:
                record.unlink()
        finally:
            lease.close()
