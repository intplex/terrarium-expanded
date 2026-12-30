"""Record interrupted host ownership without reopening a retained world."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from visualtest.runtime import paths
from visualtest.runtime.backends import verify_backend_identity

from . import environment, ownership
from .files import _component, _now, _path, _read, _relative, _sha, _unlinked_path


def _record_host_interruption(directory, record, tile, plan_digest):
    """Preserve an unclean attempt without inventing a terminal launcher result."""
    identifier = record.get("runId")
    if not isinstance(identifier, str) or not environment.ID.fullmatch(identifier):
        raise ValueError("Interrupted retry requires an exact recorded run ID")
    spelling = record.get("runDirectory")
    if not isinstance(spelling, str):
        raise ValueError("Interrupted retry requires its recorded producer directory")
    raw = Path(spelling)
    source = _unlinked_path(raw if raw.is_absolute() else directory / raw).resolve()
    expected = paths.PROJECT_ROOT / "build/visual-tests" / identifier
    if source != _unlinked_path(expected).resolve() or not source.is_dir():
        raise ValueError("Interrupted producer escaped its exact owned run directory")
    owner = record.get("controllerProcessId")
    if ownership._pid_alive(owner):
        raise ValueError(
            "Interrupted producer controller is alive or unknown; no retry started"
        )
    boot = ownership._booted_at()
    try:
        started = datetime.fromisoformat(record["startedAt"].replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError):
        started = None
    if (
        boot is None
        or started is None
        or started.tzinfo is None
        or started >= boot - timedelta(seconds=2)
    ):
        raise ValueError(
            "Cannot verify a host restart after this attempt; its launcher may still own a world"
        )
    documents, inventory = {}, []
    for name in (
        "scenario.json",
        "manifest.json",
        "results.json",
        "launch.json",
        "launch-status.json",
        "review-session.json",
        "map-scratch-owner.json",
    ):
        path = _unlinked_path(source / name)
        if not path.exists():
            continue
        if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError(
                "Interrupted producer metadata is not a bounded regular file"
            )
        raw_bytes = path.read_bytes()
        value = json.loads(raw_bytes.decode("utf-8-sig"))
        if not isinstance(value, dict):
            raise ValueError("Interrupted producer metadata must be JSON objects")
        documents[name] = value
        inventory.append(
            {
                "path": name,
                "bytes": len(raw_bytes),
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
            }
        )
    if not {"scenario.json", "manifest.json", "results.json"} <= documents.keys():
        raise ValueError(
            "Interrupted producer lacks original scenario/manifest/results evidence"
        )
    scenario, manifest, result = (
        documents[name] for name in ("scenario.json", "manifest.json", "results.json")
    )
    verify_backend_identity(record, manifest, result, documents.get("launch.json", {}))
    if (
        _sha(source / "scenario.json") != tile["scenarioSha256"]
        or scenario != _read(_path(directory, tile["scenarioPath"]))
        or manifest.get("runId") != identifier
        or result.get("runId") != identifier
    ):
        raise ValueError(
            "Interrupted producer identities or exact scenario bytes differ"
        )
    for key, value in (
        ("scenarioId", scenario["id"]),
        ("scenarioSha256", tile["scenarioSha256"]),
        ("requestedSeed", scenario["seed"]),
    ):
        if key in manifest and manifest[key] != value:
            raise ValueError("Interrupted producer scenario identity differs")
    region = manifest.get("region", {})
    if not isinstance(region, dict):
        raise ValueError("Interrupted producer region metadata is invalid")
    bounds = region.get("interior")
    if bounds is not None and (
        not isinstance(bounds, dict)
        or any(bounds.get(key) != value for key, value in tile["bounds"].items())
    ):
        raise ValueError("Interrupted producer scored bounds differ")
    launch = documents.get("launch-status.json", {})
    if "launch-status.json" in documents and (
        launch.get("run_id") != identifier
        or launch.get("status") in ("success", "failed")
    ):
        raise ValueError(
            "A terminal launcher outcome must use normal resume/retry handling"
        )
    launch_request = documents.get("launch.json", {})
    if "launch.json" in documents and (
        launch_request.get("run_id") != identifier
        or not isinstance(launch_request.get("runtime_directory"), str)
        or not isinstance(launch_request.get("scenario_source"), str)
        or Path(launch_request.get("runtime_directory", "")).resolve()
        != source / "runtime"
        or Path(launch_request.get("scenario_source", "")).resolve()
        != _path(directory, tile["scenarioPath"])
    ):
        raise ValueError("Interrupted launch request differs from its owned scenario")
    review = documents.get("review-session.json", {})
    if "review-session.json" in documents and (
        review.get("parentRunId") != identifier
        or ownership._pid_alive(review.get("processId"))
    ):
        raise ValueError("Interrupted producer has an active or unknown review owner")
    folder = _unlinked_path(directory / "interruptions")
    folder.mkdir(exist_ok=True)
    receipt_path = folder / f"{identifier}-{uuid.uuid4().hex[:12]}.json"
    receipt = {
        "schemaVersion": 1,
        "status": "interrupted",
        "reasonCode": "verified-host-restart",
        "observedAtUTC": _now(),
        "runId": identifier,
        "tileId": tile["id"],
        "sourceRunDirectory": str(source),
        "planDigest": plan_digest,
        "scenarioSha256": tile["scenarioSha256"],
        "originalState": record["state"],
        "controllerProcessId": owner,
        "controllerAlive": False,
        "attemptStartedAtUTC": started.isoformat(),
        "currentBootAtUTC": boot.isoformat(),
        "originalMetadata": inventory,
        "partialBounds": bounds,
        "normalClosureCertified": False,
        "launcherReceiptSynthesized": False,
        "scoredMetricsAdopted": False,
        "originalEvidencePreserved": True,
        "policy": "Explicit interrupted retry after a verified OS restart; original producer metadata/save remain untouched and unaccepted. A new fresh world is required.",
    }
    with receipt_path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(receipt, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    record["state"] = "interrupted"
    record["interruptedAt"] = receipt["observedAtUTC"]
    record["interruptionReceipt"] = _relative(directory, receipt_path)
    _component(
        record,
        "interruption",
        "incomplete",
        "The host restarted before a final launcher outcome. Original partial evidence is preserved; no scored pixels or normal closure are certified.",
        receipt=record["interruptionReceipt"],
    )
    return source
