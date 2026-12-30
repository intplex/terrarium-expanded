"""Validate terminal producer identity, closure and required evidence."""

from __future__ import annotations

from visualtest.runtime import paths
from visualtest.runtime.backends import BACKEND_FIELDS, verify_backend_identity

from . import ownership
from .files import _component, _path, _read, _sha


def _inspect_run(directory, record, tile):
    value = record.get("exportDirectory") or record.get("runDirectory")
    if not value:
        raise ValueError(
            "No producer identity is recorded; inspect the attempt log before retrying"
        )
    run = _path(directory, value)
    if run.name != record.get("runId"):
        raise ValueError("Recorded run directory differs from its run ID")
    manifest, result = _read(run / "manifest.json"), _read(run / "results.json")
    launch_path = run / "launch-status.json"
    if not launch_path.is_file():
        raise ValueError(
            "The recorded producer has no final launcher result; it may still own a world"
        )
    launch = _read(launch_path)
    verify_backend_identity(record, manifest, result, launch)
    launch_request = run / "launch.json"
    if any(name in record for name in BACKEND_FIELDS) or launch_request.is_file():
        verify_backend_identity(record, _read(launch_request))
    identifier = record["runId"]
    if (
        manifest.get("runId") != identifier
        or result.get("runId") != identifier
        or launch.get("run_id") != identifier
    ):
        raise ValueError("Producer identities do not match the recorded survey attempt")
    scenario = _read(_path(directory, tile["scenarioPath"]))
    if (
        manifest.get("scenarioId") != scenario["id"]
        or manifest.get("scenarioSha256") != tile["scenarioSha256"]
        or _sha(run / "scenario.json") != tile["scenarioSha256"]
    ):
        raise ValueError("Producer scenario differs from the exact planned tile bytes")
    actual = manifest.get("region", {}).get("interior", {})
    if any(actual.get(key) != value for key, value in tile["bounds"].items()):
        raise ValueError("Producer scored bounds differ from the planned tile")
    if manifest.get("requestedSeed") != scenario["seed"]:
        raise ValueError("Producer seed differs from the planned tile")
    if (
        result.get("status") not in ("passed", "failed")
        or launch.get("status") not in ("success", "failed")
        or not manifest.get("finishedAt")
    ):
        raise ValueError("Producer is not terminal; no save is reopened or replaced")
    record["runStatus"], record["launcherStatus"] = (
        result.get("status"),
        launch.get("status"),
    )
    passed = result.get("status") == "passed" and launch.get("status") == "success"
    if passed:
        maps = record.get("evidenceMode") == "maps"
        compact = maps and (run / "map-retention.json").is_file()
        if maps and manifest.get("evidenceMode") != "maps":
            raise ValueError("Map survey producer did not use map-only evidence mode")
        if compact:
            from visualtest.maps.map_retention import verify_map_export

            verify_map_export(run)
        if (
            manifest.get("serverClosedNormally") is not True
            or manifest.get("liveSaveCompleted") is not True
        ):
            raise ValueError(
                "A passed producer did not certify normal save and closure"
            )
        if not manifest.get("region", {}).get("completion", {}).get("complete"):
            raise ValueError(
                "A passed producer did not complete its requested FULL chunks"
            )
        if not manifest.get("runtime", {}).get("core_only"):
            raise ValueError(
                "Survey producer did not record the vanilla/core-only runtime"
            )
        required = ["images/surface.png", "report.html"]
        if not maps:
            required.append("data/columns.json.gz")
        if not compact:
            required.append("runtime/earth-world/level.dat")
        if maps:
            required.append("configuration/squaremap/render.json")
            render = _read(run / "configuration/squaremap/render.json")
            raster = render.get("raster", {})
            if (
                render.get("status") != "complete"
                or render.get("renderCompleted") is not True
                or manifest.get("squaremap") != render
                or any(
                    render.get("bounds", {}).get(key) != value
                    for key, value in tile["bounds"].items()
                )
                or raster.get("complete") is not True
                or raster.get("coveredColumns") != tile["scoredColumns"]
                or raster.get("sha256") != _sha(run / "images/surface.png")
            ):
                raise ValueError(
                    "Map renderer did not certify complete matching surface pixels"
                )
        for relative in required:
            if not (run / relative).is_file():
                raise ValueError(f"A passed producer is missing {relative}")
    return run, passed


def _inspect_or_closed_failure(directory, record, tile):
    """A closed failed producer may be retried without adopting partial metrics."""
    try:
        outcome = _inspect_run(directory, record, tile)
        record["identityVerified"] = True
        return outcome
    except (OSError, ValueError) as error:
        value = record.get("runDirectory")
        if not value:
            raise
        run = _path(directory, value)
        expected = (
            paths.PROJECT_ROOT / "build/visual-tests" / record.get("runId", "")
        ).resolve()
        if run != expected:
            raise
        launch_path = run / "launch-status.json"
        if not launch_path.is_file():
            raise error
        launch = _read(launch_path)
        if (
            launch.get("run_id") != record.get("runId")
            or launch.get("status") != "failed"
            or not launch.get("finished_at")
        ):
            raise error
        session_path = run / "review-session.json"
        if session_path.exists():
            session = _read(session_path)
            if session.get("state") not in (
                "stopped",
                "failed",
            ) or ownership._pid_alive(session.get("processId")):
                raise ValueError(
                    "The failed producer still has a live review owner; no retry started"
                ) from error
        if not record.get("controllerCompletedAt") and ownership._pid_alive(
            record.get("controllerProcessId")
        ):
            raise ValueError(
                "The failed producer's controller is still alive; no retry started"
            ) from error
        record["identityVerified"] = False
        record["validationFailure"] = str(error)
        record["launcherStatus"] = "failed"
        record["runStatus"] = "unverified"
        _component(
            record,
            "identity",
            "unavailable",
            "The launcher finished unsuccessfully, but tile metadata could not be verified. No scored metrics are adopted: "
            + str(error),
        )
        return run, False
