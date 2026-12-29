"""Single-tile preview orchestration and atomic publication; no Minecraft loop."""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from visualtest.maps.map_presentation import STYLE, map_cards, render_options
from visualtest.maps.map_viewer import viewer_markup, write_viewer
from visualtest.maps.preview_layers import render_layers, select_layers
from visualtest.previews.bundle import (
    SPACINGS,
    block_bounds,
    digest,
    read_json,
    read_preview,
)
from visualtest.previews.bundle.constants import DENSE_GENERATION
from visualtest.runtime.files import integer
from visualtest.runtime.publication import atomic_json
from visualtest.runtime.timing import Timings, timing_markup

from .cache import cleanup_source_cache
from .options import (
    DEFAULT_SOURCE_CACHE_MB,
    MAX_WORKERS,
    execution_options,
)
from .produced import load_produced_tile
from .sampling import RANDOM_BLOCK_SAMPLING, selection_options
from .source_identity import code_identity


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


def _write_report(
    output: Path,
    identifier: str,
    layers: dict,
    viewer=None,
    timings=None,
    *,
    block_columns=False,
    sample_percent: float = 100,
) -> None:
    sampling_note = (
        f"Estimated from a frozen {sample_percent:g}% block sample; unselected columns are unobserved. "
        if sample_percent < 100
        else "Every surface column in the virtual chunk preview is retained. "
        if block_columns
        else "Coarse spacing leaves unsampled columns. "
    )
    (output / "report.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Terrain preview</title>'
        "<style>body{font:16px system-ui;margin:2rem;background:#172029;color:#eee}"
        "a{color:#9ddaff}img{image-rendering:pixelated;max-width:100%;min-width:256px}"
        + STYLE
        + "</style>"
        + f"<h1>Terrain preview</h1><p>{html.escape(identifier)}</p>"
        "<p>Production surface source samples. Generated chunks may differ at a particular "
        "height or blended boundary. "
        + sampling_note
        + "North is up; X east, Z south. Legends and scale bars are outside raw aligned images.</p>"
        + (viewer_markup(output, viewer) if viewer else "")
        + timing_markup(timings)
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
        from visualtest.previews.regional import execute_regional_render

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
            overview_minimum_spacing=index.get("renderOptions", {}).get(
                "overviewMinimumSpacing", 1
            ),
        )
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
        _write_report(
            output,
            identifier,
            rendered,
            viewer,
            block_columns=tile.receipt["grid"]["blocksPerPixel"] == 1,
            sample_percent=index.get("samplePercent", 100),
        )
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
    workers=1,
    source_cache_mb=DEFAULT_SOURCE_CACHE_MB,
    keep_source_cache=False,
    timing=None,
    generation_mode=None,
    sample_percent: float = 100,
    overview_minimum_spacing=1,
) -> tuple[dict, tuple[str, ...]]:
    names = select_layers(layers)
    integer(workers, "workers", 1, MAX_WORKERS)
    execution = execution_options(workers, source_cache_mb, keep_source_cache)
    render_options(map_details, uncertainty_overlay)
    if output.exists():
        raise FileExistsError(f"Preview output must be a new directory: {output}")
    if type(spacing) is not int or spacing not in SPACINGS:
        raise ValueError("Preview spacing must be one of 1,2,4,8,16,32,64")
    if (
        type(overview_minimum_spacing) is not int
        or overview_minimum_spacing not in SPACINGS
    ):
        raise ValueError("Overview spacing must be one of 1,2,4,8,16,32,64")
    if (
        generation_mode not in (None, DENSE_GENERATION)
        or generation_mode is not None
        and spacing != 1
    ):
        raise ValueError("Dense block generation requires one native column per block")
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
    selection = selection_options(sample_percent, seed)
    if sample_percent != 100 and generation_mode is None:
        raise ValueError("Random block selection requires native block generation")
    if not scenario.is_file():
        raise ValueError(f"Scenario not found: {scenario}")
    if type(source_provenance) is not bool:
        raise ValueError("source_provenance must be a boolean")
    provenance_sampling = None
    replay_bounds_source = "explicit-block-bounds" if bounds else "scenario-region"
    if source_provenance:
        from visualtest.previews.source_quality import replay_sampling, scenario_bounds

        bounds = bounds or scenario_bounds(document, scenario, project)
        provenance_sampling = replay_sampling(bounds, spacing)
    timing = timing or Timings()
    with timing.phase("checkoutIdentity"):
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
        "workers": workers,
        **execution,
        "blocksPerPixel": spacing,
        "layers": list(names),
        "codeIdentity": identity,
        "sourceProvenance": source_provenance,
        "renderOptions": {
            "mapDetails": map_details,
            "uncertaintyOverlay": uncertainty_overlay,
            "overviewMinimumSpacing": overview_minimum_spacing,
        },
    }
    if provenance_sampling is not None:
        request["provenanceSampling"] = provenance_sampling
        request["replayBoundsSource"] = replay_bounds_source
    if bounds is not None:
        request["blockBounds"] = bounds
    if generation_mode is not None:
        request["generationMode"] = generation_mode
        request.update(selection)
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
        "workers": workers,
        "layers": list(names),
        "codeIdentity": identity,
        "sourceProvenance": source_provenance,
        **execution,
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
    if generation_mode is not None:
        plan["generationMode"] = generation_mode
        plan.update(selection)
        plan["samplingPolicy"] = (
            "virtual-block-columns-v1"
            if sample_percent == 100
            else RANDOM_BLOCK_SAMPLING
        )
        plan["limitations"] = plan["limitations"][:1]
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
    source_provenance=False,
    map_details="all",
    uncertainty_overlay=True,
    workers=1,
    source_cache_mb=DEFAULT_SOURCE_CACHE_MB,
    keep_source_cache=False,
    generation_mode=None,
    sample_percent: float = 100,
    overview_minimum_spacing=1,
) -> int:
    timing = Timings("python-preview")
    with timing.phase("planning"):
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
            workers=workers,
            source_cache_mb=source_cache_mb,
            keep_source_cache=keep_source_cache,
            timing=timing,
            generation_mode=generation_mode,
            sample_percent=sample_percent,
            overview_minimum_spacing=overview_minimum_spacing,
        )
    status = {
        "schemaVersion": 1,
        "kind": "preview-status",
        "id": request["id"],
        "status": "failed",
    }
    worker_finished, index, code = False, None, 1
    try:
        with timing.phase("launcher"):
            code = runner(output / "request.json")
        worker_finished = True
        worker_result = (
            read_json(output / "worker-result.json")
            if (output / "worker-result.json").exists()
            else {}
        )
        timing.read_worker(output, worker_result)
        if code:
            status.update(
                exitCode=code,
                error="Java preview task failed; inspect worker-result.json and launcher log",
            )
        else:
            with timing.phase("metadataIngestion"):
                result, tile = load_produced_tile(output, worker_result, timing=timing)
            if request["codeIdentity"].get("status") == "complete":
                with timing.phase("checkoutIdentity"):
                    current_identity = code_identity(project, output)
                if current_identity != request["codeIdentity"]:
                    raise ValueError(
                        "Source checkout changed during preview execution; retain this attempt and run with a new output"
                    )
            rendered = {}
            with timing.phase("mapRendering"):
                for name in names:
                    with timing.phase("map." + name):
                        rendered.update(
                            render_layers(
                                tile,
                                output / "images",
                                (name,),
                                map_details=map_details,
                                uncertainty_overlay=uncertainty_overlay,
                            )
                        )
            layer_records = _layer_records(rendered, output)
            viewer = None
            if rendered:
                with timing.phase("viewer"):
                    viewer = write_viewer(
                        output,
                        request["id"],
                        [tile],
                        layer_records,
                        bounds=tile.receipt["blockBounds"],
                        grid=tile.receipt["grid"],
                        evidence_root=output,
                        overview_minimum_spacing=overview_minimum_spacing,
                    )
            with timing.phase("publication"):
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
                    "wallTimeSeconds": timing.snapshot()["elapsedSeconds"],
                    "workerWallTimeSeconds": result["wallTimeSeconds"],
                    "components": {
                        "sampling": "complete",
                        "surfaceBiomes": "complete"
                        if "biomeId" in tile.planes
                        else "not-requested",
                        "rendering": "complete" if rendered else "not-requested",
                        "sourceQuality": "complete"
                        if tile.quality
                        else "not-requested",
                        "sourceProvenance": result.get("components", {}).get(
                            "sourceProvenance", "not-requested"
                        ),
                        "minecraftExpectations": "not-requested",
                        "captures": "not-requested",
                    },
                    "layers": layer_records,
                    "renderOptions": request["renderOptions"],
                }
                if viewer:
                    index["viewer"] = viewer
                if request.get("generationMode"):
                    index["generationMode"] = request["generationMode"]
                    index["samplePercent"] = request["samplePercent"]
                    index["samplingSeed"] = request["samplingSeed"]
                atomic_json(output / "preview.json", index)
                if rendered:
                    _write_report(
                        output,
                        request["id"],
                        layer_records,
                        viewer,
                        timing.snapshot(),
                        block_columns=index["grid"]["blocksPerPixel"] == 1,
                        sample_percent=index.get("samplePercent", 100),
                    )
            status.update(status="complete", exitCode=0)
    except KeyboardInterrupt:
        status.update(
            status="failed",
            exitCode=130,
            error="Interrupted; no complete preview was published",
        )
        raise
    except Exception as error:
        status.update(error=str(error), exitCode=1)
        if isinstance(error, (KeyError, TypeError)):
            raise ValueError(f"Incomplete worker display metadata: {error}") from error
        raise
    finally:
        with timing.phase("cacheCleanup"):
            status["sourceCache"] = cleanup_source_cache(
                output,
                keep_source_cache=keep_source_cache,
                worker_finished=worker_finished,
            )
        document = timing.write(output)
        status["wallTimeSeconds"], status["timings"] = (
            document["elapsedSeconds"],
            document,
        )
        atomic_json(output / "status.json", status)
        if index is not None and status["status"] == "complete":
            index["timings"] = document
            index["wallTimeSeconds"] = document["elapsedSeconds"]
            atomic_json(output / "preview.json", index)
            if index["layers"]:
                _write_report(
                    output,
                    request["id"],
                    index["layers"],
                    index.get("viewer"),
                    document,
                    block_columns=index["grid"]["blocksPerPixel"] == 1,
                    sample_percent=index.get("samplePercent", 100),
                )
    if code == 0 and index is not None:
        print(
            json.dumps(
                {
                    "preview": str(output / "preview.json"),
                    "id": request["id"],
                    "status": status["status"],
                    "statistics": index["statistics"],
                    "timings": timing.summary(),
                },
                allow_nan=False,
            )
        )
    return code
