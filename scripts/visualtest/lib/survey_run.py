"""Bounded, sequential survey execution through the canonical visualtest CLI."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
import uuid
from typing import Any

from console import ConsoleFilter, output_level
from backends import (
    BACKEND_FIELDS,
    backend_identity,
    resolve_backend,
    verify_backend_identity,
)

SCRIPT_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = SCRIPT_ROOT.parents[1]
CLI = SCRIPT_ROOT / "cli.py"
RUN_LINE = re.compile(
    r"Visual GameTest run: ([a-z0-9][a-z0-9-]{0,79}); evidence: (.+?)\s*$"
)
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,79}\Z")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _read(path):
    with Path(path).open(encoding="utf-8-sig") as stream:
        document = json.load(stream)
    if not isinstance(document, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return document


def _sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _atomic(path, document):
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    with temporary.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(document, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    for attempt in range(20):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def _path(directory, value):
    candidate = Path(value)
    return (
        (directory / candidate).resolve()
        if not candidate.is_absolute()
        else candidate.resolve()
    )


def _relative(directory, path):
    return os.path.relpath(path, directory).replace("\\", "/")


def _pid_alive(pid):
    if type(pid) is not int or pid <= 0:
        return True
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel.GetExitCodeProcess.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() != 87
        try:
            code = wintypes.DWORD()
            return (
                not kernel.GetExitCodeProcess(handle, ctypes.byref(code))
                or code.value == 259
            )
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _claim(directory, digest):
    path = directory / ".run.lock"
    for _ in range(3):
        try:
            with path.open("x", encoding="utf-8") as stream:
                json.dump(
                    {
                        "processId": os.getpid(),
                        "createdAt": _now(),
                        "planDigest": digest,
                    },
                    stream,
                )
            return path
        except FileExistsError:
            try:
                owner = _read(path)
            except (OSError, ValueError):
                raise ValueError(
                    "Survey lock is unreadable; inspect .run.lock before retrying"
                ) from None
            if _pid_alive(owner.get("processId")):
                raise ValueError(
                    "Another survey executor owns .run.lock; no second executor was started"
                )
            try:
                path.rename(directory / f".run.lock.stale-{uuid.uuid4().hex}")
            except FileNotFoundError:
                continue
    raise ValueError(
        "Survey lock changed repeatedly; retry after the other executor stops"
    )


def _load_plan(directory):
    plan = _read(directory / "plan.json")
    if type(plan.get("schemaVersion")) is not int or plan["schemaVersion"] != 1:
        raise ValueError("Survey plan requires schemaVersion 1")
    copy = {key: value for key, value in plan.items() if key != "planDigest"}
    digest = hashlib.sha256(
        json.dumps(copy, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if plan.get("planDigest") != digest:
        raise ValueError(
            "Survey plan digest differs; create a new plan rather than modifying a resumed survey"
        )
    identity = backend_identity(plan)
    if any(name in plan for name in BACKEND_FIELDS) and identity[
        "resolvedBackend"
    ] != resolve_backend(
        identity["requestedBackend"], screenshots=plan.get("screenshots", False)
    ):
        raise ValueError("Survey operations differ from the pinned backend")
    tiles = plan.get("tiles")
    if not isinstance(tiles, list) or not 1 <= len(tiles) <= 4096:
        raise ValueError("Survey plan needs 1..4096 bounded tiles")
    ids = set()
    for tile in tiles:
        identifier = tile.get("id")
        if (
            not isinstance(identifier, str)
            or not ID.fullmatch(identifier)
            or identifier in ids
        ):
            raise ValueError("Survey tile IDs must be unique safe identifiers")
        ids.add(identifier)
        path = _path(directory, tile["scenarioPath"])
        if (
            not path.is_relative_to(directory)
            or path.is_symlink()
            or not path.is_file()
        ):
            raise ValueError(
                f"Scenario for {identifier} escaped the survey directory or is missing"
            )
        if _sha(path) != tile["scenarioSha256"]:
            raise ValueError(
                f"Scenario bytes changed for {identifier}; survey execution stopped"
            )
        if _read(path).get("region", {}).get("blockBounds") != tile["bounds"]:
            raise ValueError(f"Planned and scenario bounds differ for {identifier}")
    return plan


def _command(arguments, log, on_line=None, on_start=None):
    """Keep full logs on disk and only a bounded tail in controller memory."""
    tail = deque(maxlen=128)
    visible_tail = deque(maxlen=128)
    debug = output_level() == "debug"
    selector = ConsoleFilter()
    with log.open("x", encoding="utf-8", newline="\n") as stream:
        process = subprocess.Popen(
            arguments,
            cwd=PROJECT_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        if on_start:
            on_start(process.pid)
        assert process.stdout is not None
        try:
            for line in process.stdout:
                stream.write(line)
                stream.flush()
                tail.append(line[-8192:])
                if on_line:
                    on_line(line)
                visible = debug or selector.visible(line)
                visible_tail.append(visible)
                if visible:
                    print(line, end="", flush=True)
            code = process.wait()
        finally:
            process.stdout.close()
    if code:
        if not debug and not selector.failure:
            for line, visible in list(zip(tail, visible_tail))[-12:]:
                if not visible:
                    print(line, end="", file=sys.stderr)
        print(f"Survey command failed ({code}). Full log: {log}", file=sys.stderr)
    return {"exitCode": code, "tail": "".join(tail), "processId": process.pid}


def _options(values):
    values = dict(values or {})
    allowed = {"java_home", "gradle_user_home", "eula", "offline", "visual_tests"}
    if set(values) - allowed:
        raise ValueError("Unknown survey runner option")
    build, run = [], []
    for key in ("java_home", "gradle_user_home"):
        if values.get(key) is not None:
            build += [
                "--" + key.replace("_", "-"),
                str(Path(values[key]).expanduser().resolve()),
            ]
    if values.get("offline"):
        build.append("--offline")
    if values.get("visual_tests") is not None:
        if values["visual_tests"] not in ("auto", "true", "false"):
            raise ValueError("visual_tests must be auto, true or false")
        build += ["--visual-tests", values["visual_tests"]]
    if values.get("eula") is not None:
        run += ["--eula", str(Path(values["eula"]).expanduser().resolve())]
    return build, run


def _compatibility(log, build_options):
    outcome = _command([sys.executable, str(CLI), "status", *build_options], log)
    if outcome["exitCode"]:
        raise ValueError(f"Backend compatibility inspection failed; inspect {log}")
    text = log.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", text):
        try:
            value, _ = decoder.raw_decode(text[match.start() :])
        except ValueError:
            continue
        if isinstance(value, dict) and "supported" in value and "enabled" in value:
            if value["supported"] is True and value["enabled"] is True:
                return value
            raise ValueError(
                value.get("reason", "Visual backend is unsupported or disabled")
            )
    raise ValueError(
        "Backend status did not provide a supported/enabled result; no worlds were launched"
    )


def _identify(line):
    match = RUN_LINE.search(line)
    if not match:
        return None
    identifier, value = match.groups()
    path = Path(value).resolve()
    expected = (PROJECT_ROOT / "build/visual-tests" / identifier).resolve()
    if (
        path != expected
        or path.parent != (PROJECT_ROOT / "build/visual-tests").resolve()
    ):
        raise ValueError("Launcher output named an unexpected run directory")
    return identifier, path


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
            from map_retention import verify_map_export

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
            PROJECT_ROOT / "build/visual-tests" / record.get("runId", "")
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
            if session.get("state") not in ("stopped", "failed") or _pid_alive(
                session.get("processId")
            ):
                raise ValueError(
                    "The failed producer still has a live review owner; no retry started"
                ) from error
        if not record.get("controllerCompletedAt") and _pid_alive(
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


def _component(record, name, status, explanation, **fields):
    record.setdefault("components", {})[name] = {
        "status": status,
        "explanation": explanation,
        **fields,
    }


def _booted_at():
    """Estimate this OS boot in UTC; unknown platforms fail closed on recovery."""
    try:
        if os.name == "nt":
            import ctypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.GetTickCount64.argtypes = []
            kernel.GetTickCount64.restype = ctypes.c_ulonglong
            uptime = kernel.GetTickCount64() / 1000
        else:
            uptime = float(Path("/proc/uptime").read_text().split()[0])
        if not 0 < uptime < 100 * 366 * 24 * 3600:
            return None
        return datetime.now(timezone.utc) - timedelta(seconds=uptime)
    except (OSError, ValueError, IndexError, AttributeError):
        return None


def _unlinked_path(path):
    """Check original spelling before resolve can conceal a Windows junction."""
    path = Path(path).absolute()
    for candidate in (path, *path.parents):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(
                "Interrupted producer recovery refuses linked/reparse paths"
            )
    return path


def _record_host_interruption(directory, record, tile, plan_digest):
    """Preserve an unclean attempt without inventing a terminal launcher result."""
    identifier = record.get("runId")
    if not isinstance(identifier, str) or not ID.fullmatch(identifier):
        raise ValueError("Interrupted retry requires an exact recorded run ID")
    spelling = record.get("runDirectory")
    if not isinstance(spelling, str):
        raise ValueError("Interrupted retry requires its recorded producer directory")
    raw = Path(spelling)
    source = _unlinked_path(raw if raw.is_absolute() else directory / raw).resolve()
    expected = PROJECT_ROOT / "build/visual-tests" / identifier
    if source != _unlinked_path(expected).resolve() or not source.is_dir():
        raise ValueError("Interrupted producer escaped its exact owned run directory")
    owner = record.get("controllerProcessId")
    if _pid_alive(owner):
        raise ValueError(
            "Interrupted producer controller is alive or unknown; no retry started"
        )
    boot = _booted_at()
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
        review.get("parentRunId") != identifier or _pid_alive(review.get("processId"))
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


def _export(directory, record, log):
    run = _path(directory, record["runDirectory"])
    destination = (
        PROJECT_ROOT / "documentation/visualtest/evidence/runs" / record["runId"]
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
        outcome = _command([sys.executable, str(CLI), "export", "--run", str(run)], log)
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


def _attempt_options(previous, geography, source_provenance, export):
    """A retry completes the original requested work, including postprocessing."""
    options = {
        "geography": bool(geography),
        "sourceProvenance": bool(source_provenance),
        "export": bool(export),
    }
    if previous is None:
        return options
    retained = previous.get("options", {})
    if not isinstance(retained, dict):
        raise ValueError("Recorded tile options must be an object")
    for name in options:
        if name in retained:
            if type(retained[name]) is not bool:
                raise ValueError(f"Recorded tile option {name} must be true or false")
            options[name] = retained[name]
    # Older progress records did not retain options. Preserve requests that can
    # still be recovered from their component outcomes rather than clearing a
    # failed analysis/export because the retry used the CLI's defaults.
    if not retained:
        components = previous.get("components", {})
        for name, component in (("geography", "analysis"), ("export", "export")):
            status = components.get(component, {}).get("status")
            if status in ("passed", "failed", "unavailable"):
                options[name] = True
            elif status == "not_requested":
                options[name] = False
    return options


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
    build_options, run_options = _options(runner_options)
    by_id = {tile["id"]: tile for tile in plan["tiles"]}
    if tile_ids is not None and (
        not tile_ids
        or len(set(tile_ids)) != len(tile_ids)
        or any(value not in by_id for value in tile_ids)
    ):
        raise ValueError("Selected tile IDs must be unique IDs in this plan")
    selected = [by_id[value] for value in tile_ids] if tile_ids else plan["tiles"]
    lock = _claim(directory, plan["planDigest"])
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
                if not _inspect_run(directory, previous, tile)[1]:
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
                    run, passed = _inspect_or_closed_failure(directory, previous, tile)
                except (OSError, ValueError):
                    if not retry_interrupted or previous.get("state") not in (
                        "in_progress",
                        "interrupted",
                    ):
                        raise
                    run = _record_host_interruption(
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
                    _compatibility(
                        logs / f"compatibility-{uuid.uuid4().hex}.log", build_options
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
                    identity = _identify(line)
                    if identity:
                        if record.get("runId") and record["runId"] != identity[0]:
                            raise ValueError(
                                "One tile invocation announced multiple producer runs"
                            )
                        record["runId"] = identity[0]
                        record["runDirectory"] = _relative(directory, identity[1])
                        if maps and not record.get("scratchOwnership"):
                            from map_retention import claim_map_scratch

                            record["scratchOwnership"] = claim_map_scratch(
                                identity[1],
                                expected_run_id=identity[0],
                                owned_root=PROJECT_ROOT / "build/visual-tests",
                            )
                        save()

                def record_owner(pid):
                    record["controllerProcessId"] = pid
                    save()

                command = [
                    sys.executable,
                    str(CLI),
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
                outcome = _command(command, log, capture_identity, record_owner)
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
                run, passed = _inspect_or_closed_failure(directory, record, tile)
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
            if tile_options["geography"] and passed:
                finding_id = f"survey-{record['attemptNumber']}"
                finding = run / "reviews" / f"{finding_id}.json"
                if not finding.exists():
                    result = _command(
                        [
                            sys.executable,
                            str(CLI),
                            "analyze",
                            "--run",
                            str(run),
                            "--finding-id",
                            finding_id,
                            "--geography",
                        ],
                        logs / f"{identifier}-analysis-{uuid.uuid4().hex}.log",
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
                    "not_requested" if not tile_options["geography"] else "unavailable",
                    "No geographic analysis requested."
                    if not tile_options["geography"]
                    else "Producer failed before geographic analysis could be certified.",
                )
            save()
            if tile_options["export"]:
                destination = directory / "maps" / record["runId"]
                try:
                    if maps and passed:
                        from map_retention import export_map_run, verify_map_export

                        if destination.exists():
                            verify_map_export(destination)
                        else:
                            export_map_run(
                                run, destination, expected_run_id=record["runId"]
                            )
                        record["exportDirectory"] = _relative(directory, destination)
                        _component(
                            record,
                            "export",
                            "passed",
                            "Verified compact Squaremap evidence retained; world/cache and detailed diagnostics were not copied.",
                        )
                        save()
                    elif not maps:
                        _export(
                            directory,
                            record,
                            logs / f"{identifier}-export-{uuid.uuid4().hex}.log",
                        )
                    else:
                        _component(
                            record,
                            "export",
                            "not_requested",
                            "Failed map run remains in its original scratch directory for inspection.",
                        )
                    _inspect_run(directory, record, tile)
                except (OSError, ValueError) as error:
                    failed = True
                    _component(record, "export", "failed", str(error))
                if maps and passed and not failed and not recover and not keep_scratch:
                    from map_retention import discard_map_scratch

                    try:
                        record["scratchCleanup"] = discard_map_scratch(
                            run,
                            destination / "map-retention.json",
                            expected_run_id=record["runId"],
                            owned_root=PROJECT_ROOT / "build/visual-tests",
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
