"""Single-tile preview orchestration and atomic publication; no Minecraft loop."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time
import uuid

from preview_bundle import (
    SPACINGS,
    block_bounds,
    digest,
    read_json,
    verify_worker_result,
)
from preview_layers import render_layers, select_layers


def atomic_json(path: Path, document: dict) -> None:
    payload = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _reference(root: Path, path: Path) -> dict:
    return {"path": path.relative_to(root).as_posix(), "sha256": digest(path)}


def code_identity(project: Path, excluded: Path | None = None) -> dict:
    """Identify actual source bytes, including local changes and untracked code."""
    prefix = ["git", "-c", f"safe.directory={project.as_posix()}", "-C", str(project)]
    try:

        def git(arguments):
            return subprocess.run(
                prefix + arguments,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ).stdout

        commit = git(["rev-parse", "HEAD"]).decode("ascii").strip()
        paths = sorted(
            set(
                git(
                    ["ls-files", "-z", "--cached", "--others", "--exclude-standard"]
                ).split(b"\0")
            )
            - {b""}
        )
        content = hashlib.sha256()
        files = 0
        for raw in paths:
            name = raw.decode("utf-8", errors="strict")
            path = project / name
            if excluded is not None and path.resolve().is_relative_to(excluded):
                continue
            content.update(raw + b"\0")
            if path.is_file() and not path.is_symlink():
                content.update(bytes.fromhex(digest(path)))
                files += 1
            else:
                content.update(b"unavailable\0")
        untracked = git(["ls-files", "-z", "--others", "--exclude-standard"]).split(
            b"\0"
        )
        dirty = bool(
            git(["status", "--porcelain", "--untracked-files=no"]).strip()
        ) or any(
            raw
            and (
                excluded is None
                or not (project / raw.decode("utf-8"))
                .resolve()
                .is_relative_to(excluded)
            )
            for raw in untracked
        )
        return {
            "status": "complete",
            "commit": commit,
            "dirty": dirty,
            "sourceTreeSha256": content.hexdigest(),
            "filesHashed": files,
            "policy": "git tracked and nonignored untracked paths, sorted UTF-8 path plus SHA-256 of actual file bytes",
        }
    except (OSError, subprocess.CalledProcessError, UnicodeError) as error:
        return {"status": "unavailable", "reason": str(error)}


def prepare_preview(
    output: Path,
    *,
    scenario: Path,
    project: Path,
    bounds: dict | None,
    spacing: int,
    layers: str | None,
) -> tuple[dict, tuple[str, ...]]:
    names = select_layers(layers)
    if output.exists():
        raise FileExistsError(f"Preview output must be a new directory: {output}")
    if type(spacing) is not int or spacing not in SPACINGS:
        raise ValueError("Preview spacing must be one of 1,2,4,8,16,32,64")
    if bounds is not None:
        bounds = block_bounds(bounds)
    source = scenario.read_bytes()
    document = read_json(scenario)
    if scenario.read_bytes() != source:
        raise ValueError("Scenario changed while preparing preview")
    seed = document.get("seed")
    if (
        not isinstance(seed, str)
        or not re.fullmatch(r"-?\d+", seed)
        or not -(1 << 63) <= int(seed) < (1 << 63)
    ):
        raise ValueError("Scenario seed must be a signed decimal 64-bit integer string")
    if not scenario.is_file():
        raise ValueError(f"Scenario not found: {scenario}")
    identity = code_identity(project, output)
    output.mkdir(parents=True, exist_ok=False)
    inputs = output / "inputs"
    inputs.mkdir()
    (inputs / "scenario.json").write_bytes(source)
    identifier = (
        "preview-"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-")
        + uuid.uuid4().hex[:12]
    )
    request = {
        "schemaVersion": 1,
        "kind": "preview-request",
        "id": identifier,
        "projectRoot": str(project),
        "scenario": str(scenario),
        "scenarioSha256": hashlib.sha256(source).hexdigest(),
        "output": str(output),
        "dataDirectory": str(output / "runtime-data"),
        "blocksPerPixel": spacing,
        "codeIdentity": identity,
    }
    if bounds is not None:
        request["blockBounds"] = bounds
    atomic_json(output / "request.json", request)
    plan = {
        "schemaVersion": 1,
        "kind": "preview-plan",
        "id": identifier,
        "request": _reference(output, output / "request.json"),
        "scenario": _reference(output, inputs / "scenario.json"),
        "seed": seed,
        "requestedBounds": bounds,
        "blocksPerPixel": spacing,
        "samplingPolicy": "north-up row-major; min(maxExclusive-1,min+index*spacing+floor(spacing/2)); grid anchored at scored minimum",
        "tiles": ["0000"],
        "layers": list(names),
        "codeIdentity": identity,
        "components": {
            "sampling": "not-requested",
            "rendering": "not-requested",
            "minecraftExpectations": "not-requested",
            "captures": "not-requested",
        },
        "limitations": [
            "Production surface decisions; no placed blocks, carvers, structures, decoration or elapsed fluid observations",
            "Retained spacing above one leaves unsampled columns",
        ],
    }
    atomic_json(output / "plan.json", plan)
    return request, names


def execute_preview(
    output: Path,
    *,
    scenario: Path,
    project: Path,
    bounds: dict | None,
    spacing: int,
    layers: str | None,
    runner,
) -> int:
    request, names = prepare_preview(
        output,
        scenario=scenario,
        project=project,
        bounds=bounds,
        spacing=spacing,
        layers=layers,
    )
    frozen_plan = digest(output / "plan.json")
    frozen_request = digest(output / "request.json")
    started = time.monotonic()
    status = {
        "schemaVersion": 1,
        "kind": "preview-status",
        "id": request["id"],
        "status": "failed",
    }
    try:
        code = runner(output / "request.json")
        if code:
            status.update(
                exitCode=code,
                error="Java preview task failed; inspect worker-result.json and launcher log",
            )
            return code
        result, tile = verify_worker_result(output, request)
        if (
            digest(output / "plan.json") != frozen_plan
            or digest(output / "request.json") != frozen_request
        ):
            raise ValueError("Frozen preview plan or request changed during execution")
        rendered = render_layers(tile, output / "images", names) if names else {}
        if digest(scenario) != request["scenarioSha256"]:
            raise ValueError("Scenario changed during preview execution")
        if (
            request["codeIdentity"].get("status") == "complete"
            and code_identity(project, output) != request["codeIdentity"]
        ):
            raise ValueError(
                "Source checkout changed during preview execution; retain this failed attempt and run with a new output"
            )
        retained = sum(
            path.stat().st_size for path in output.rglob("*") if path.is_file()
        )
        index = {
            "schemaVersion": 1,
            "kind": "preview",
            "id": request["id"],
            "status": "complete",
            "plan": _reference(output, output / "plan.json"),
            "workerResult": _reference(output, output / "worker-result.json"),
            "tiles": [result["tile"]],
            "inputs": result["inputs"],
            "seed": read_json(output / "plan.json")["seed"],
            "blockBounds": tile.receipt["blockBounds"],
            "grid": tile.receipt["grid"],
            "statistics": tile.receipt["statistics"],
            "wallTimeSeconds": time.monotonic() - started,
            "workerWallTimeSeconds": result["wallTimeSeconds"],
            "retainedBytesBeforeIndex": retained,
            "components": {
                "sampling": "complete",
                "rendering": "complete" if rendered else "not-requested",
                "minecraftExpectations": "not-requested",
                "captures": "not-requested",
            },
            "layers": {
                name: {
                    "image": value.image.relative_to(output).as_posix(),
                    "legend": value.legend,
                    "coverage": value.coverage,
                }
                for name, value in rendered.items()
            },
        }
        atomic_json(output / "preview.json", index)
        status.update(status="complete", exitCode=0)
        print(
            json.dumps(
                {
                    "preview": str(output / "preview.json"),
                    "id": request["id"],
                    "status": "complete",
                    "statistics": tile.receipt["statistics"],
                    "wallTimeSeconds": index["wallTimeSeconds"],
                    "retainedBytesBeforeIndex": retained,
                },
                allow_nan=False,
            )
        )
        return 0
    except KeyboardInterrupt:
        status.update(
            status="failed",
            exitCode=130,
            error="Interrupted; no complete preview was published",
        )
        raise
    except Exception as error:
        status.update(error=str(error), exitCode=1)
        raise
    finally:
        status["wallTimeSeconds"] = time.monotonic() - started
        atomic_json(output / "status.json", status)
