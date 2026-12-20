"""Single-tile preview orchestration and atomic publication; no Minecraft loop."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import time
import uuid

from preview_bundle import (
    SPACINGS,
    block_bounds,
    digest,
    filesystem_path,
    read_json,
    read_preview,
    verify_worker_result,
)
from preview_layers import render_layers, select_layers
from map_presentation import STYLE, map_cards, render_options
from map_viewer import viewer_markup, write_viewer


def atomic_json(path: Path, document: dict) -> None:
    payload = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with filesystem_path(temporary).open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        filesystem_path(temporary).replace(filesystem_path(path))
    finally:
        filesystem_path(temporary).unlink(missing_ok=True)


def _reference(root: Path, path: Path) -> dict:
    return {"path": path.relative_to(root).as_posix(), "sha256": digest(path)}


def _layer_records(rendered: dict, output: Path) -> dict:
    return {
        name: {
            "image": value.image.relative_to(output).as_posix(),
            "legend": value.legend,
            "coverage": value.coverage,
        }
        for name, value in rendered.items()
    }


def _write_report(output: Path, identifier: str, layers: dict, viewer=None) -> None:
    (output / "report.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Terrain preview</title>'
        "<style>body{font:16px system-ui;margin:2rem;background:#172029;color:#eee}"
        "a{color:#9ddaff}img{image-rendering:pixelated;max-width:100%;min-width:256px}"
        + STYLE
        + "</style>"
        + f"<h1>Terrain preview</h1><p>{html.escape(identifier)}</p>"
        "<p>Production surface source samples. Generated chunks may differ at a particular "
        "height or blended boundary. Coarse spacing leaves unsampled columns. "
        "North is up; X east, Z south. Legends and scale bars are outside raw aligned images.</p>"
        + (viewer_markup(output, viewer) if viewer else "")
        + "<details open><summary>Static maps and evidence</summary>"
        + map_cards(layers)
        + "</details></html>",
        encoding="utf-8",
    )


def execute_render(
    source: Path,
    output: Path,
    layers: str,
    *,
    map_details="all",
    uncertainty_overlay=True,
) -> int:
    """Redraw verified retained planes without invoking Java or a producer."""
    if read_json(source / "preview.json").get("kind") == "preview-regional":
        from regional_preview import execute_regional_render

        return execute_regional_render(
            source,
            output,
            layers,
            map_details=map_details,
            uncertainty_overlay=uncertainty_overlay,
        )
    render_options(map_details, uncertainty_overlay)
    names = select_layers(layers)
    if not names:
        raise ValueError(
            "Render requires at least one map layer; --layers none is for preview"
        )
    if output.exists():
        raise FileExistsError(f"Render output must be a new directory: {output}")
    source = source.resolve(strict=True)
    frozen_index = digest(source / "preview.json")
    index, tile = read_preview(source)
    if "biomes" in names and "biomeId" not in tile.planes:
        raise ValueError(
            "Surface biome source requires retained biomeId; create a new preview with --layers biomes"
        )
    output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    identifier = "render-" + uuid.uuid4().hex
    status = {
        "schemaVersion": 1,
        "kind": "preview-render-status",
        "id": identifier,
        "status": "failed",
    }
    try:
        rendered = _layer_records(
            render_layers(
                tile,
                output / "images",
                names,
                map_details=map_details,
                uncertainty_overlay=uncertainty_overlay,
            ),
            output,
        )
        viewer = write_viewer(
            output,
            identifier,
            [tile],
            rendered,
            bounds=tile.receipt["blockBounds"],
            grid=tile.receipt["grid"],
            evidence_root=source,
        )
        read_preview(source)
        if digest(source / "preview.json") != frozen_index:
            raise ValueError("Parent preview changed during rendering")
        result = {
            "schemaVersion": 1,
            "kind": "preview-render",
            "id": identifier,
            "status": "complete",
            "parent": {
                "id": index["id"],
                "path": str(source),
                "indexSha256": frozen_index,
            },
            "blockBounds": tile.receipt["blockBounds"],
            "grid": tile.receipt["grid"],
            "layers": rendered,
            "viewer": viewer,
            "renderOptions": {
                "mapDetails": map_details,
                "uncertaintyOverlay": uncertainty_overlay,
            },
            "components": {"rendering": "complete", "surfaceBiomes": "not-requested"},
            "wallTimeSeconds": time.monotonic() - started,
            "worldCreated": False,
        }
        _write_report(output, identifier, rendered, viewer)
        atomic_json(output / "render.json", result)
        status["status"] = "complete"
        print(
            json.dumps(
                {
                    "render": str(output / "render.json"),
                    "status": "complete",
                    "layers": list(rendered),
                }
            )
        )
        return 0
    except Exception as error:
        status["error"] = str(error)
        raise
    finally:
        status["wallTimeSeconds"] = time.monotonic() - started
        atomic_json(output / "status.json", status)


def code_identity(
    project: Path, excluded: Path | None = None, *, production_only=False
) -> dict:
    """Identify actual source bytes, including local changes and untracked code."""
    prefix = ["git", "-c", f"safe.directory={project.as_posix()}", "-C", str(project)]
    try:

        def included(name):
            if not production_only:
                return True
            return (
                name.startswith(
                    (
                        "common/src/main/",
                        "common/src/preview/",
                        "common/gradle/",
                        "buildSrc/",
                        "datapacks/",
                        "gradle/",
                        "scripts/visualtest/lib/",
                        "scripts/visualtest/java/",
                        "scripts/visualtest/gradle/",
                    )
                )
                or name
                in (
                    "scripts/visualtest/cli.py",
                    "fabric/src/gametest/resources/scenario.schema.json",
                    "gradlew",
                    "gradlew.bat",
                )
                or name.endswith(
                    (
                        "build.gradle",
                        "settings.gradle",
                        "gradle.properties",
                        "gradle.lockfile",
                        "gradle-wrapper.jar",
                    )
                )
            )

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
            if not included(name):
                continue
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
        dirty = any(
            raw and included(raw.decode("utf-8"))
            for raw in git(["diff", "--name-only", "HEAD", "-z"]).split(b"\0")
        ) or any(
            raw
            and included(raw.decode("utf-8"))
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
            **(
                {
                    "scope": "preview-production-v1",
                    "scopePolicy": "Production/common preview sources, datapacks, visualtest executables, Gradle configuration and wrapper; excludes docs and test fixtures",
                }
                if production_only
                else {}
            ),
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
    source_provenance: bool = False,
    map_details="all",
    uncertainty_overlay=True,
) -> tuple[dict, tuple[str, ...]]:
    names = select_layers(layers)
    render_options(map_details, uncertainty_overlay)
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
    if type(source_provenance) is not bool:
        raise ValueError("source_provenance must be a boolean")
    provenance_sampling = None
    replay_bounds_source = "explicit-block-bounds" if bounds else "scenario-region"
    if source_provenance:
        from source_quality import replay_sampling, scenario_bounds

        bounds = bounds or scenario_bounds(document, scenario, project)
        provenance_sampling = replay_sampling(bounds, spacing)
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
        "layers": list(names),
        "codeIdentity": identity,
        "sourceProvenance": source_provenance,
        "renderOptions": {
            "mapDetails": map_details,
            "uncertaintyOverlay": uncertainty_overlay,
        },
    }
    if provenance_sampling is not None:
        request["provenanceSampling"] = provenance_sampling
        request["replayBoundsSource"] = replay_bounds_source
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
        "sourceProvenance": source_provenance,
        "renderOptions": request["renderOptions"],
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
    if provenance_sampling is not None:
        plan["provenanceSampling"] = provenance_sampling
        plan["replayBoundsSource"] = replay_bounds_source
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
    source_provenance: bool = False,
    map_details="all",
    uncertainty_overlay=True,
) -> int:
    request, names = prepare_preview(
        output,
        scenario=scenario,
        project=project,
        bounds=bounds,
        spacing=spacing,
        layers=layers,
        source_provenance=source_provenance,
        map_details=map_details,
        uncertainty_overlay=uncertainty_overlay,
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
        rendered = (
            render_layers(
                tile,
                output / "images",
                names,
                map_details=map_details,
                uncertainty_overlay=uncertainty_overlay,
            )
            if names
            else {}
        )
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
            path.stat().st_size
            for path in filesystem_path(output).rglob("*")
            if path.is_file()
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
                "surfaceBiomes": (
                    "complete" if "biomeId" in tile.planes else "not-requested"
                ),
                "rendering": "complete" if rendered else "not-requested",
                "sourceQuality": "complete" if tile.quality else "not-requested",
                "sourceProvenance": result.get("components", {}).get(
                    "sourceProvenance", "not-requested"
                ),
                "minecraftExpectations": "not-requested",
                "captures": "not-requested",
            },
            "layers": _layer_records(rendered, output),
            "renderOptions": request["renderOptions"],
        }
        if rendered:
            index["viewer"] = write_viewer(
                output,
                request["id"],
                [tile],
                index["layers"],
                bounds=tile.receipt["blockBounds"],
                grid=tile.receipt["grid"],
                evidence_root=output,
            )
            _write_report(output, request["id"], index["layers"], index["viewer"])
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
